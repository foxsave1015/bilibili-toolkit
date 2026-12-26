#!/usr/bin/env python3
"""Offline test suite for the autonomous feed loop (`assets/bili-feed/scripts/bili_feed.py`).

No network, no account: the transport is always the fake one, so the round logic, scoring, state
persistence, the daily cap, the captcha stop, the risk-control abort and the comment read-back are
all exercised against canned payloads.

Run through the combined suite (`python tests/bili_offline_test.py`) or on its own:
    python tests/bili_feed_offline_test.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bili_fake_net  # noqa: E402
from bili_fake_net import FakeNetwork, Sleeper, comment_row, flat_feed, load_script, nav, reply_feed, run, view  # noqa: E402

FEED_SCRIPT = bili_fake_net.BUNDLE_DIR / "assets" / "bili-feed" / "scripts" / "bili_feed.py"
bili_feed = load_script(FEED_SCRIPT, "bili_feed_client")

EXIT_OK, EXIT_CONFIG, EXIT_API, EXIT_NEEDS = 0, 2, 3, 4
EXIT_CAPTCHA, EXIT_UNVERIFIED, EXIT_RISK, EXIT_CAP = 5, 6, 8, 9

NAV_PATH = "/x/web-interface/nav"
FEED_PATH = "/x/polymer/web-dynamic/v1/feed/all"
VIEW_PATH = "/x/web-interface/view"
ADD_PATH = "/x/v2/reply/add"
FLAT_PATH = "/x/v2/reply"
WBI_MAIN = "/x/v2/reply/wbi/main"
MAIN_PATH = "/x/v2/reply/main"
REPLY_PATH = "/x/v2/reply/reply"

COOKIE_TEXT = "SESSDATA=SECRETTOKENvalue1234567890; bili_jct=SECRETJCTvalue0987654321"


def setUpModule():
    bili_fake_net.block_network()
    bili_fake_net.isolate_environment()


def tearDownModule():
    bili_fake_net.restore_environment()
    bili_fake_net.restore_network()


def archive_item(index: int, title: str, author: str = "某UP") -> dict:
    bvid = f"BV1feed{index:04d}"
    # live shape (2026-12-19): modules is a dict keyed by module name, author in module_author
    return {"type": "DYNAMIC_TYPE_AV",
            "modules": {"module_author": {"name": author},
                        "module_dynamic": {
                            "major": {"type": "MAJOR_TYPE_ARCHIVE",
                                      "archive": {"bvid": bvid, "title": title, "aid": 500 + index,
                                                  "stat": {"view": f"{index}万"}}}}}}


def feed_page(titles) -> dict:
    return {"code": 0, "message": "0", "data": {
        "has_more": False, "offset": "0",
        "items": [archive_item(index + 1, title) for index, title in enumerate(titles)]}}


def cookie_file(directory: str) -> str:
    path = os.path.join(directory, "cookie.txt")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(COOKIE_TEXT)
    return path


class FeedCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "state.json")
        self.cookie = cookie_file(self.tmp.name)

    def base_routes(self, titles=("AI 量化入门", "普通视频"), views=None):
        net = FakeNetwork({NAV_PATH: nav(), FEED_PATH: feed_page(titles)})
        net.route(VIEW_PATH, views if views is not None else view())
        return net

    def run_feed(self, net, argv):
        return run(bili_feed, argv + ["--state", self.state],
                   opener=net, sleeper=Sleeper(), clock=lambda: 1700000000)

    def load_state(self):
        with open(self.state, encoding="utf-8") as handle:
            return json.load(handle)


class TestRiskCooldown(FeedCase):
    """The wait the platform asked for has to outlive the process that heard it.

    bili_feed already stops the current run on a risk code. The hole was the next command: a fresh
    process had no memory of the refusal and would walk straight back into a cooling-down endpoint,
    which is exactly how a warning becomes a restriction. These tests pin the memory, and pin that the
    hold happens **before** the first request.
    """

    def cooldown(self):
        return os.path.join(self.tmp.name, "cooldown.json")

    def seed(self, record):
        with open(self.cooldown(), "w", encoding="utf-8") as handle:
            json.dump(record, handle)

    def run_with(self, net, argv):
        return run(bili_feed, argv + ["--state", self.state, "--cooldown-file", self.cooldown()],
                   opener=net, sleeper=Sleeper(), clock=lambda: 1700000000)

    def test_a_risk_answer_records_the_wait(self):
        net = self.base_routes()
        net.route(FEED_PATH, {"code": -412, "message": "request blocked"})
        result = self.run_with(net, ["run", "--cookie-file", self.cookie])
        self.assertEqual(result.code, bili_feed.EXIT_RISK)
        with open(self.cooldown(), encoding="utf-8") as handle:
            record = json.load(handle)
        self.assertEqual(record["strikes"], 1)
        self.assertEqual(record["code"], -412)
        self.assertEqual(record["until"], 1700000000 + bili_feed.COOLDOWN_BASE_S,
                         "the recorded window must be derived from the refusal, not written ad hoc")

    def test_the_next_start_is_held_back_before_any_request(self):
        self.seed({"strikes": 1, "code": -352, "since": 1699999000,
                   "until": 1700000000 + 600, "window_seconds": 900})
        net = self.base_routes()
        result = self.run_with(net, ["run", "--cookie-file", self.cookie])
        self.assertEqual(net.paths(), [], "the wait must stop the run before the first byte leaves")
        self.assertEqual(result.code, bili_feed.EXIT_RISK)
        self.assertIn("holding off", result.combined)

    def test_an_expired_wait_does_not_block(self):
        self.seed({"strikes": 1, "code": -352, "since": 1699990000, "until": 1699990900,
                   "window_seconds": 900})
        net = self.base_routes()
        self.run_with(net, ["run", "--cookie-file", self.cookie])
        self.assertNotEqual(net.paths(), [], "an expired record must not hold the operator hostage")

    def test_repeated_refusals_widen_the_wait(self):
        self.assertEqual(bili_feed.cooldown_window(1), bili_feed.COOLDOWN_BASE_S)
        self.assertEqual(bili_feed.cooldown_window(2), bili_feed.COOLDOWN_BASE_S * 2)
        self.assertEqual(bili_feed.cooldown_window(3), bili_feed.COOLDOWN_BASE_S * 4)

    def test_the_window_is_capped(self):
        self.assertEqual(bili_feed.cooldown_window(40), bili_feed.COOLDOWN_MAX_S)
        self.assertLessEqual(bili_feed.cooldown_window(0), bili_feed.COOLDOWN_BASE_S)

    def test_zero_strikes_record_reads_as_clear(self):
        self.assertEqual(bili_feed.cooldown_remaining(os.path.join(self.tmp.name, "absent.json"),
                                                      1700000000), (0, {}))

    def test_ignore_cooldown_sends_anyway(self):
        self.seed({"strikes": 1, "code": -352, "since": 1699999000,
                   "until": 1700000000 + 600, "window_seconds": 900})
        net = self.base_routes()
        result = self.run_with(net, ["run", "--cookie-file", self.cookie, "--ignore-cooldown"])
        self.assertNotEqual(net.paths(), [], "--ignore-cooldown is the explicit override")
        self.assertNotEqual(result.code, bili_feed.EXIT_RISK,
                            "the override must not be reported as a refusal by the wait")

    def test_reset_lifts_the_wait(self):
        self.seed({"strikes": 3, "code": -412, "since": 1699999000,
                   "until": 1700000000 + 7200, "window_seconds": 7200})
        net = self.base_routes()
        self.run_with(net, ["run", "--cookie-file", self.cookie, "--reset-cooldown"])
        self.assertNotEqual(net.paths(), [], "--reset-cooldown must actually lift the block")
        with open(self.cooldown(), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {})

    def test_the_default_wait_travels_with_the_state_file(self):
        """A bare working-tree default would collide between accounts and appear in a repo.

        This was the first version's bug: the record landed in the current directory, so one test's
        refusal held every later test in the suite hostage.
        """
        net = self.base_routes()
        net.route(FEED_PATH, {"code": -509, "message": "over the limit"})
        result = run(bili_feed, ["run", "--state", self.state, "--cookie-file", self.cookie],
                     opener=net, sleeper=Sleeper(), clock=lambda: 1700000000)
        self.assertEqual(result.code, bili_feed.EXIT_RISK)
        self.assertTrue(os.path.exists(self.state + ".cooldown"),
                        "the wait belongs beside the account it was recorded for")
        self.assertFalse(os.path.exists("bili-feed-cooldown.json"),
                         "nothing may be written into the working tree by default")

    def test_status_shows_the_wait(self):
        self.seed({"strikes": 2, "code": -509, "since": 1699999000,
                   "until": 1700000000 + 1800, "window_seconds": 1800})
        net = self.base_routes()
        result = self.run_with(net, ["status", "--cookie-file", self.cookie])
        self.assertIn("risk cooldown", result.combined)
        self.assertIn("1800s still held back", result.combined)


class TestRun(FeedCase):
    def test_run_without_cookie_exits_needs(self):
        net = self.base_routes()
        result = run(bili_feed, ["run", "--state", self.state],
                     opener=net, sleeper=Sleeper(), clock=lambda: 1700000000)
        self.assertEqual(result.code, EXIT_NEEDS)
        self.assertIn("SESSDATA", result.combined)
        self.assertEqual(net.paths(), [], "no request may leave before the cookie check")

    def test_run_watches_scored_and_skips_plain(self):
        config_path = os.path.join(self.tmp.name, "cfg.json")
        with open(config_path, "w", encoding="utf-8") as handle:
            json.dump({"keywords": {"AI": 2.0, "量化": 1.0}}, handle)
        net = self.base_routes()
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie, "--config", config_path,
                                     "--format", "json"])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        payload = result.json()
        by_bvid = {row["bvid"]: row for row in payload["decisions"]}
        watched = [row for row in payload["decisions"] if row["action"] == "watched"]
        # after watching, the record carries the view endpoint's title, not the feed snippet
        self.assertEqual([row["title"] for row in watched], ["测试视频 title"])
        self.assertEqual(watched[0]["bvid"], "BV1feed0001")
        self.assertEqual(by_bvid["BV1feed0002"]["action"], "skip")
        state = self.load_state()
        self.assertEqual(state["seen"]["BV1feed0001"]["action"], "watched")
        self.assertEqual(state["seen"]["BV1feed0002"]["action"], "skip")

    def test_second_run_skips_seen(self):
        net = self.base_routes()
        self.run_feed(net, ["run", "--cookie-file", self.cookie])
        views_before = net.exact_hits(VIEW_PATH)
        net2 = self.base_routes()
        result = self.run_feed(net2, ["run", "--cookie-file", self.cookie, "--format", "json"])
        payload = result.json()
        self.assertEqual(payload["stats"]["fresh"], 0)
        self.assertTrue(all(row["action"] == "skip" for row in payload["decisions"]))

    def test_watch_budget_defers_rest(self):
        titles = ["AI 视频一", "AI 视频二", "AI 视频三"]
        net = self.base_routes(titles)
        config_path = os.path.join(self.tmp.name, "cfg.json")
        with open(config_path, "w", encoding="utf-8") as handle:
            json.dump({"keywords": {"AI": 2.0}, "min_score": 1.0, "max_watch": 2,
                       "max_decisions": 10}, handle)
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie,
                                     "--config", config_path, "--format", "json"])
        payload = result.json()
        actions = {row["action"] for row in payload["decisions"]}
        self.assertIn("defer", actions)
        self.assertEqual(payload["stats"]["watched"], 2)

    def test_risk_on_feed_aborts_round(self):
        net = FakeNetwork({NAV_PATH: nav(),
                           FEED_PATH: {"code": -412, "message": "request blocked", "data": None}})
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_RISK)
        self.assertIn("cooling down", result.combined)
        self.assertEqual(net.exact_hits(VIEW_PATH), 0, "abort means no further fetching")

    def test_v_voucher_is_a_refusal_not_empty(self):
        net = FakeNetwork({NAV_PATH: nav(),
                           FEED_PATH: {"code": 0, "message": "0", "data": {"v_voucher": "voucher_x"}}})
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_RISK)
        self.assertIn("v_voucher", result.combined)

    def test_missing_config_file_is_config_error(self):
        net = self.base_routes()
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie,
                                     "--config", os.path.join(self.tmp.name, "nope.json")])
        self.assertEqual(result.code, EXIT_CONFIG)
        self.assertEqual(net.paths(), [])

    def test_bad_state_file_reports_not_json(self):
        with open(self.state, "w", encoding="utf-8") as handle:
            handle.write("this is not json")
        net = self.base_routes()
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_CONFIG)
        self.assertIn("not valid JSON", result.combined)


class TestLearnProfileStatus(FeedCase):
    def test_learn_weight_and_bump(self):
        net = FakeNetwork()
        first = self.run_feed(net, ["learn", "--set", "量化=2.5"])
        self.assertEqual(first.code, EXIT_OK, first.combined)
        second = self.run_feed(net, ["learn", "--set", "量化", "--bump", "-0.5"])
        self.assertEqual(second.code, EXIT_OK)
        state = self.load_state()
        self.assertEqual(state["profile"]["keywords"]["量化"], 2.0)

    def test_learn_author_goes_to_author_table(self):
        net = FakeNetwork()
        result = self.run_feed(net, ["learn", "--set", "某UP=3", "--author"])
        self.assertEqual(result.code, EXIT_OK)
        state = self.load_state()
        self.assertEqual(state["profile"]["authors"]["某UP"], 3.0)
        self.assertEqual(state["profile"]["keywords"], {})

    def test_learn_rejects_conflicting_and_missing_weight(self):
        net = FakeNetwork()
        conflict = self.run_feed(net, ["learn", "--set", "x=2", "--bump", "1"])
        self.assertEqual(conflict.code, EXIT_CONFIG)
        bare = self.run_feed(net, ["learn", "--set", "x"])
        self.assertEqual(bare.code, EXIT_CONFIG)
        self.assertFalse(os.path.exists(self.state), "a rejected learn must not save")

    def test_profile_merges_config_seed_with_learned(self):
        config_path = os.path.join(self.tmp.name, "cfg.json")
        with open(config_path, "w", encoding="utf-8") as handle:
            json.dump({"keywords": {"AI": 2.0, "量化": 1.5}}, handle)
        net = FakeNetwork()
        self.run_feed(net, ["learn", "--set", "AI=3.0", "--config", config_path])
        result = self.run_feed(net, ["profile", "--config", config_path])
        self.assertEqual(result.code, EXIT_OK)
        self.assertIn("AI:+3", result.stdout)
        self.assertIn("量化:+1.5", result.stdout)

    def test_status_reports_budget(self):
        net = FakeNetwork()
        result = self.run_feed(net, ["status"])
        self.assertEqual(result.code, EXIT_OK)
        self.assertIn("budget left: 3", result.stdout)


class TestComment(FeedCase):
    def cookie_net(self, add=None, rows=None, wbi=None, main=None):
        """Route all three read-back channels. wbi/main and main want the paginated reply_feed
        shape, the flat one wants flat_feed; pass wbi/main as a dict to make a channel refuse."""
        net = FakeNetwork({NAV_PATH: nav(), VIEW_PATH: view(aid=4321)})
        net.route(ADD_PATH, add if add is not None else
                  {"code": 0, "message": "0", "data": {"rpid": 777, "check": 1, "success": True}})
        rows = rows if rows is not None else []
        net.route(WBI_MAIN, reply_feed(rows) if wbi is None else wbi)
        net.route(MAIN_PATH, reply_feed(rows) if main is None else main)
        net.route(FLAT_PATH, flat_feed(rows))
        return net

    def test_dry_run_sends_nothing(self):
        net = self.cookie_net()
        result = self.run_feed(net, ["comment", "--bvid", "BV1x", "--message", "好家伙",
                                     "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_OK)
        self.assertIn("DRY RUN", result.stdout)
        self.assertEqual(net.exact_hits(ADD_PATH), 0)
        self.assertFalse(os.path.exists(self.state), "a dry run must not touch the state file")

    def test_real_send_without_cookie_refused(self):
        net = self.cookie_net()
        result = self.run_feed(net, ["comment", "--bvid", "BV1x", "--message", "好家伙", "--yes"])
        self.assertEqual(result.code, EXIT_CONFIG)
        self.assertIn("SESSDATA", result.combined)

    def test_message_length_and_empty(self):
        net = self.cookie_net()
        long = self.run_feed(net, ["comment", "--bvid", "BV1x", "--message", "字" * 1001, "--yes"])
        self.assertEqual(long.code, EXIT_CONFIG)
        empty = self.run_feed(net, ["comment", "--bvid", "BV1x", "--message", "   ", "--yes"])
        self.assertEqual(empty.code, EXIT_CONFIG)

    def test_send_verified(self):
        net = self.cookie_net(rows=[{"rpid": 777, "content": {"message": "好家伙"}}])
        result = self.run_feed(net, ["comment", "--bvid", "BV1feed0001", "--message", "好家伙",
                                     "--yes", "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertIn("Verified", result.stdout)
        state = self.load_state()
        self.assertEqual(list(state["sends"].values()), [1])
        self.assertEqual(state["seen"]["BV1feed0001"]["action"], "commented")

    def test_send_not_visible_is_unverified(self):
        net = self.cookie_net(rows=[])
        result = self.run_feed(net, ["comment", "--bvid", "BV1feed0001", "--message", "好家伙",
                                     "--yes", "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_UNVERIFIED)
        self.assertIn("NOT verified", result.stdout)
        state = self.load_state()
        self.assertEqual(list(state["sends"].values()), [1], "a shadowed send still spends budget")

    def test_read_back_prefers_signed_channel(self):
        # The 2026-12-20 live incident: the flat endpoint answered -400 while the signed feed had
        # the comment. If the signed channel finds it, the chain must stop there.
        net = self.cookie_net(rows=[{"rpid": 777, "content": {"message": "好家伙"}}],
                              main={"code": -400, "message": "ps out of bounds"})
        result = self.run_feed(net, ["comment", "--bvid", "BV1feed0001", "--message", "好家伙",
                                     "--yes", "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertIn("Verified", result.stdout)
        self.assertEqual(net.exact_hits(WBI_MAIN), 1)
        self.assertEqual(net.exact_hits(MAIN_PATH), 0, "a found comment must not probe the fallbacks")
        self.assertEqual(net.exact_hits(FLAT_PATH), 0, "a found comment must not probe the fallbacks")
        signed = net.calls_for(WBI_MAIN)[0]["params"]
        self.assertIn("w_rid", signed, "the first channel goes out WBI-signed")
        self.assertEqual(signed.get("mode"), "2")

    def test_read_back_walks_to_flat_when_feeds_refuse(self):
        # Live shape: wbi/main and main can both refuse a fresh account; the flat fallback that
        # answers with rows still counts as verified.
        net = self.cookie_net(rows=[{"rpid": 777, "content": {"message": "好家伙"}}],
                              wbi={"code": -400, "message": "ps out of bounds"},
                              main={"code": -400, "message": "ps out of bounds"})
        result = self.run_feed(net, ["comment", "--bvid", "BV1feed0001", "--message", "好家伙",
                                     "--yes", "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertIn("Verified", result.stdout)
        self.assertEqual(net.exact_hits(FLAT_PATH), 1)

    def test_read_back_risk_control_aborts_chain(self):
        # A risk-control code on the first channel stops everything: hammering sibling feeds
        # while cooling down widens the block. Budget stays spent, exit is RISK not UNVERIFIED.
        net = self.cookie_net(rows=[{"rpid": 777, "content": {"message": "好家伙"}}],
                              wbi={"code": -352, "message": "risk"})
        result = self.run_feed(net, ["comment", "--bvid", "BV1feed0001", "--message", "好家伙",
                                     "--yes", "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_RISK, result.combined)
        self.assertIn("risk control", result.combined.lower())
        self.assertEqual(net.exact_hits(MAIN_PATH), 0, "risk control ends the chain")
        self.assertEqual(net.exact_hits(FLAT_PATH), 0, "risk control ends the chain")
        state = self.load_state()
        self.assertEqual(list(state["sends"].values()), [1], "an accepted send spends budget regardless")

    def test_captcha_stops_run(self):
        net = self.cookie_net(add={"code": 12015, "message": "need captcha", "data": None})
        result = self.run_feed(net, ["comment", "--bvid", "BV1x", "--message", "好家伙",
                                     "--yes", "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_CAPTCHA)
        self.assertIn("captcha", result.combined.lower())
        self.assertEqual(net.exact_hits(FLAT_PATH), 0, "nothing was sent, nothing to read back")
        self.assertEqual(net.exact_hits(WBI_MAIN), 0, "nothing was sent, nothing to read back")

    def test_risk_on_send(self):
        net = self.cookie_net(add={"code": -352, "message": "risk", "data": None})
        result = self.run_feed(net, ["comment", "--bvid", "BV1x", "--message", "好家伙",
                                     "--yes", "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_RISK)

    def test_daily_cap_blocks_before_request(self):
        config_path = os.path.join(self.tmp.name, "cfg.json")
        with open(config_path, "w", encoding="utf-8") as handle:
            json.dump({"daily_comment_cap": 1}, handle)
        net = self.cookie_net(rows=[{"rpid": 777, "content": {"message": "一条"}}])
        first = self.run_feed(net, ["comment", "--bvid", "BV1feed0001", "--message", "一条",
                                    "--yes", "--cookie-file", self.cookie, "--config", config_path])
        self.assertEqual(first.code, EXIT_OK, first.combined)
        before = len(net.calls)
        second = self.run_feed(net, ["comment", "--bvid", "BV1feed0002", "--message", "又一条",
                                     "--yes", "--cookie-file", self.cookie, "--config", config_path])
        self.assertEqual(second.code, EXIT_CAP)
        self.assertIn("cap", second.combined)
        self.assertEqual(len(net.calls), before, "the cap must stop the run before any request")


class TestPaginationAndFilters(FeedCase):
    """max_pages walks the feed with the returned offset; the three hard filters act on view detail."""

    def pages(self, page_map, has_more_map=None, offset_map=None):
        """Route the feed path by the requested page number."""
        def answer(record):
            page = int(record["params"].get("page", "1"))
            data = {"code": 0, "message": "0", "data": {
                "has_more": bool((has_more_map or {}).get(page, False)),
                "offset": (offset_map or {}).get(page),
                "items": [archive_item((page - 1) * 10 + index + 1, title)
                          for index, title in enumerate(page_map.get(page, []))]}}
            return data
        net = FakeNetwork({NAV_PATH: nav(), FEED_PATH: answer})
        net.route(VIEW_PATH, view())
        return net

    def write_config(self, values):
        path = os.path.join(self.tmp.name, "cfg.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(values, handle)
        return path

    def test_second_page_follows_offset(self):
        net = self.pages({1: ["AI 一页"], 2: ["AI 二页"]}, has_more_map={1: True},
                         offset_map={1: "off-42"})
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie,
                                     "--config", self.write_config({"keywords": {"AI": 2.0},
                                                                    "max_pages": 2}),
                                     "--format", "json"])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        payload = result.json()
        self.assertEqual(payload["stats"]["pages"], 2)
        self.assertEqual(payload["stats"]["total"], 2)
        second = [call for call in net.calls_for(FEED_PATH) if call["params"].get("page") == "2"]
        self.assertEqual(len(second), 1, "page 2 fetched exactly once")
        self.assertEqual(second[0]["params"].get("offset"), "off-42",
                         "has_more page must pass the returned offset, not guess one")

    def test_has_more_without_offset_stops(self):
        net = self.pages({1: ["AI 一页"], 2: ["AI 二页"]}, has_more_map={1: True})
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie,
                                     "--config", self.write_config({"max_pages": 3})])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertEqual(net.exact_hits(FEED_PATH), 1,
                         "offset missing is a shape change, not permission to guess parameters")
        self.assertIn("no offset", result.stderr)

    def test_duplicate_bvid_across_pages_counted_once(self):
        def answer(record):
            item = archive_item(7, "AI 同一条")
            return {"code": 0, "message": "0", "data": {"has_more": int(record["params"].get("page", "1")) < 2,
                                                        "offset": "o", "items": [item]}}
        net = FakeNetwork({NAV_PATH: nav(), FEED_PATH: answer, VIEW_PATH: view()})
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie,
                                     "--config", self.write_config({"keywords": {"AI": 2.0}, "max_pages": 2}),
                                     "--format", "json"])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        payload = result.json()
        self.assertEqual(payload["stats"]["total"], 1, "the same bvid on two pages is one item")

    def test_duration_cap_filters_after_view(self):
        # canned view has duration 200; a cap of 100 must filter it out
        net = self.pages({1: ["AI 长视频"]})
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie,
                                     "--config", self.write_config({"keywords": {"AI": 2.0},
                                                                    "max_duration": 100}),
                                     "--format", "json"])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        payload = result.json()
        actions = [row["action"] for row in payload["decisions"]]
        self.assertEqual(actions, ["filtered"])
        self.assertEqual(payload["stats"]["watched"], 0)
        self.assertEqual(payload["stats"]["filtered"], 1)
        why = payload["decisions"][0]["why"]
        self.assertIn("keyword:AI(+2)", why, "the profile reasons still ride along")
        self.assertTrue(any("over cap 100s" in note for note in why), why)
        self.assertEqual(self.load_state()["seen"]["BV1feed0001"]["action"], "filtered")

    def test_min_views_floor(self):
        net = self.pages({1: ["AI 冷启动"]})
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie,
                                     "--config", self.write_config({"keywords": {"AI": 2.0},
                                                                    "min_views": 101}),
                                     "--format", "json"])
        payload = result.json()
        self.assertEqual([row["action"] for row in payload["decisions"]], ["filtered"])
        self.assertIn("below floor", " ".join(payload["decisions"][0]["why"]))

    def test_per_author_cap_defers_extras(self):
        net = self.pages({1: ["AI 一", "AI 二", "AI 三"]})
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie,
                                     "--config", self.write_config({"keywords": {"AI": 2.0},
                                                                    "max_per_author": 1,
                                                                    "max_watch": 5}),
                                     "--format", "json"])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        payload = result.json()
        by_action = {}
        for row in payload["decisions"]:
            by_action.setdefault(row["action"], []).append(row)
        self.assertEqual(len(by_action.get("watched", [])), 1)
        self.assertEqual(len(by_action.get("defer", [])), 2)
        self.assertIn("author cap", " ".join(by_action["defer"][0]["why"]))

    def test_default_single_page(self):
        # page 1 explicitly asks for more; without max_pages in config the round must still stop
        net = self.pages({1: ["普通视频"], 2: ["普通视频二"]}, has_more_map={1: True},
                         offset_map={1: "off-1"})
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertEqual(net.exact_hits(FEED_PATH), 1,
                         "one page per round unless config asks for more")


class TestTransportSeams(unittest.TestCase):
    def test_client_sleep_floor(self):
        net = FakeNetwork({NAV_PATH: nav()})
        sleeper = Sleeper()
        client = bili_feed.Client({"SESSDATA": "x"}, sleep=0.0, opener=net, sleeper=sleeper)
        self.assertGreaterEqual(client.sleep, bili_feed.MIN_SLEEP)

    def test_cookie_names_loaded_values_not_printed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = cookie_file(tmp)
            captured = __import__("io").StringIO()
            with __import__("contextlib").redirect_stderr(captured):
                cookie = bili_feed.load_cookie(path)
            self.assertEqual(sorted(cookie), ["SESSDATA", "bili_jct"])
            for value in cookie.values():
                self.assertNotIn(value, captured.getvalue())


class TestReflect(FeedCase):
    """reflect learns from the loop's own outcomes; the bounds are the point, so test the bounds."""

    def seed_state(self, seen, profile=None):
        with open(self.state, "w", encoding="utf-8") as handle:
            json.dump({"seen": seen, "profile": profile or {"keywords": {}, "authors": {}},
                       "sends": {}, "log": []}, handle)

    def write_config(self, **keys):
        path = os.path.join(self.tmp.name, "cfg.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(keys, handle)
        return path

    NOW = 1700000000
    OLD = NOW - 10 * 86400

    def test_commented_promotes_hit(self):
        self.seed_state({"BV1a": {"ts": self.OLD, "action": "commented",
                                  "hits": [["keywords", "AI"]]}})
        cfg = self.write_config(keywords={"AI": 2.0})
        result = self.run_feed(self.base_routes(),
                               ["reflect", "--config", cfg])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        profile = self.load_state()["profile"]
        self.assertEqual(profile["keywords"]["AI"], 2.5, "commenting validates the keyword by one step")
        events = [e for e in self.load_state()["log"] if e["event"] == "reflect"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["delta"], 0.5)

    def test_stale_unmentioned_demotes_toward_seed_and_stops_there(self):
        # learned above the seeds: 某UP 2.1 over seed 1.6, 量化 already back at its seed
        self.seed_state({"BV1a": {"ts": self.OLD, "action": "watched",
                                  "hits": [["keywords", "量化"], ["authors", "某UP"]]}},
                        profile={"keywords": {"量化": 1.0}, "authors": {"某UP": 2.1}})
        cfg = self.write_config(keywords={"量化": 1.0}, authors={"某UP": 1.6})
        result = self.run_feed(self.base_routes(), ["reflect", "--config", cfg])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        profile = self.load_state()["profile"]
        # 量化 sits at its seed already -> untouched; 某UP was learned up -> demoted one step to the seed
        self.assertEqual(profile["keywords"]["量化"], 1.0)
        self.assertEqual(profile["authors"]["某UP"], 1.6)

    def test_fresh_watched_is_left_alone(self):
        self.seed_state({"BV1a": {"ts": self.NOW - 3600, "action": "watched",
                                  "hits": [["keywords", "AI"]]}})
        cfg = self.write_config(keywords={"AI": 2.0})
        result = self.run_feed(self.base_routes(), ["reflect", "--config", cfg])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertIn("nothing to learn", result.combined)
        self.assertEqual(self.load_state()["profile"]["keywords"], {})

    def test_repeated_signals_move_at_most_one_step_per_pass(self):
        self.seed_state({f"BV{i}": {"ts": self.OLD, "action": "commented",
                                    "hits": [["keywords", "AI"]]} for i in (1, 2, 3)})
        cfg = self.write_config(keywords={"AI": 2.0})
        self.run_feed(self.base_routes(), ["reflect", "--config", cfg])
        got = self.load_state()["profile"]["keywords"]["AI"]
        self.assertEqual(got, 2.5, "three comments still mean one bounded step; no runaway self-edit")

    def test_demote_clamps_at_seed(self):
        self.seed_state({"BV1a": {"ts": self.OLD, "action": "watched",
                                  "hits": [["keywords", "量化"]]}})
        cfg = self.write_config(keywords={"量化": 1.3}, reflect_step=0.5)
        # state learned it at 1.5, above a 1.3 seed: one demotion lands on 1.0? no - clamps to 1.3
        self.seed_state({"BV1a": {"ts": self.OLD, "action": "watched",
                                  "hits": [["keywords", "量化"]]}},
                        profile={"keywords": {"量化": 1.5}, "authors": {}})
        result = self.run_feed(self.base_routes(), ["reflect", "--config", cfg])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertEqual(self.load_state()["profile"]["keywords"]["量化"], 1.3)

    def test_no_network_and_state_untouched_without_signals(self):
        self.seed_state({"BV1a": {"ts": self.OLD, "action": "error", "hits": []}})
        net = self.base_routes()
        result = self.run_feed(net, ["reflect"])
        self.assertEqual(net.paths(), [], "reflect is purely local")
        self.assertEqual(result.code, EXIT_OK, result.combined)
        with open(self.state, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["profile"], {"keywords": {}, "authors": {}})


class TestRunRecordsHits(FeedCase):
    def test_watched_entry_carries_hits_for_reflect(self):
        config_path = os.path.join(self.tmp.name, "cfg.json")
        with open(config_path, "w", encoding="utf-8") as handle:
            json.dump({"keywords": {"AI": 2.0}}, handle)
        net = self.base_routes()
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie, "--config", config_path])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        entry = self.load_state()["seen"]["BV1feed0001"]
        self.assertEqual(entry["action"], "watched")
        self.assertEqual(entry["hits"], [["keywords", "AI"]],
                         "without hits recorded, reflect cannot attribute outcomes")

class TestReplies(FeedCase):
    """replies reads a thread under one of our own comments: capped, read-only, honest exit codes."""

    def test_reads_thread_and_caps_at_max_replies(self):
        config_path = os.path.join(self.tmp.name, "cfg.json")
        with open(config_path, "w", encoding="utf-8") as handle:
            json.dump({"max_replies": 4}, handle)
        net = self.base_routes()
        net.route(REPLY_PATH, reply_feed([comment_row(i, likes=i) for i in range(10)]))
        result = self.run_feed(net, ["replies", "--bvid", "BV1xx411c7mD", "--rpid", "1001",
                                     "--config", config_path])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertIn("- user0 (like 0): comment number 0", result.stdout)
        self.assertIn("capped by max_replies", result.stdout)
        self.assertEqual(result.stdout.count("\n- user"), 4, "hard cap, whatever the API returned")
        event = self.load_state()["log"][-1]
        self.assertEqual(event["event"], "replies")
        self.assertEqual(event["count"], 4)

    def test_empty_thread_is_normal(self):
        net = self.base_routes()
        net.route(REPLY_PATH, reply_feed([]))
        result = self.run_feed(net, ["replies", "--bvid", "BV1xx411c7mD", "--rpid", "1001"])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertIn("empty thread is normal", result.combined)

    def test_missing_args_exit_config(self):
        net = self.base_routes()
        result = self.run_feed(net, ["replies", "--bvid", "BV1xx411c7mD"])
        self.assertEqual(result.code, EXIT_CONFIG)
        self.assertEqual(net.paths(), [], "no traffic before the args are checked")

    def test_view_without_aid_exit_api(self):
        net = self.base_routes()
        net.route(VIEW_PATH, {"code": 0, "message": "0", "data": {}})
        result = self.run_feed(net, ["replies", "--bvid", "BV1xx411c7mD", "--rpid", "1001"])
        self.assertEqual(result.code, EXIT_API)
        self.assertEqual(net.exact_hits(REPLY_PATH), 0, "no point paging without an oid")

    def test_risk_mid_thread_keeps_rows_and_exits_risk(self):
        net = self.base_routes()
        seen = {"n": 0}

        def first_page_ok(record):
            seen["n"] += 1
            if seen["n"] == 1:
                return reply_feed([comment_row(i) for i in range(10)])
            return {"code": -412, "message": "frozen"}

        net.route(REPLY_PATH, first_page_ok)
        result = self.run_feed(net, ["replies", "--bvid", "BV1xx411c7mD", "--rpid", "1001"])
        self.assertEqual(result.code, EXIT_RISK, "risk mid-read must still escalate, rows or no rows")
        self.assertIn("10 row(s) already read", result.combined)
        self.assertEqual(result.stdout.count("\n- user"), 10, "read rows are not thrown away")
        self.assertEqual(self.load_state()["log"][-1]["count"], 10)


class TestLiveFeedShape(FeedCase):
    """Regression for the 2026-12-19 live crash: modules is a dict, not a list.

    The old parser iterated the dict's string keys and died on .get; an opus-only page
    must read as "no videos", and a video mixed into text posts must still be found.
    """

    def test_opus_only_page_is_no_videos_not_crash(self):
        opus = {"type": "DYNAMIC_TYPE_WORD",
                "modules": {"module_author": {"name": "某UP"},
                            "module_dynamic": {"major": {"type": "MAJOR_TYPE_OPUS",
                                                         "archive": None,
                                                         "opus": {"summary": {"text": "hi"}}}}}}
        net = FakeNetwork({NAV_PATH: nav(),
                           FEED_PATH: {"code": 0, "message": "0",
                                       "data": {"has_more": False, "offset": "0", "items": [opus]}}})
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie, "--format", "json"])
        self.assertEqual(result.code, EXIT_OK)
        self.assertEqual(result.json()["stats"]["total"], 0)
        self.assertEqual(net.exact_hits(VIEW_PATH), 0)

    def test_video_between_text_posts_still_found(self):
        opus = {"type": "DYNAMIC_TYPE_WORD",
                "modules": {"module_author": {"name": "某UP"},
                            "module_dynamic": {"major": {"archive": None}}}}
        page = feed_page(["AI 视频"])
        page["data"]["items"] = [opus, page["data"]["items"][0], opus]
        net = FakeNetwork({NAV_PATH: nav(), FEED_PATH: page})
        net.route(VIEW_PATH, view())
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie, "--format", "json"])
        self.assertEqual(result.code, EXIT_OK)
        payload = result.json()
        self.assertEqual(payload["stats"]["total"], 1)
        self.assertEqual(payload["decisions"][0]["bvid"], "BV1feed0001")
        self.assertEqual(payload["decisions"][0]["author"], "某UP")

    def test_string_modules_skipped_not_crash(self):
        weird = {"type": "DYNAMIC_TYPE_AV", "modules": "not-a-dict"}
        net = FakeNetwork({NAV_PATH: nav(),
                           FEED_PATH: {"code": 0, "message": "0",
                                       "data": {"has_more": False, "offset": "0", "items": [weird]}}})
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie, "--format", "json"])
        self.assertEqual(result.code, EXIT_OK)
        self.assertEqual(result.json()["stats"]["total"], 0)


class TestAccountBinding(FeedCase):
    """One state file belongs to one account. Two accounts sharing a file would mix daily budgets
    and interest memory; the binding refuses that instead of letting the second account inherit
    the first one's history."""

    MID_A = "3700000000000001"
    MID_B = "3700000000000002"

    def cookie_with_mid(self, mid):
        path = os.path.join(self.tmp.name, f"cookie-{mid}.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"{COOKIE_TEXT}; DedeUserID={mid}")
        return path

    def nav_net(self, mid, is_login=True):
        return FakeNetwork({NAV_PATH: nav(is_login=is_login, mid=int(mid)),
                            FEED_PATH: feed_page(("AI 视频",)), VIEW_PATH: view()})

    def test_first_run_binds_state_to_cookie_mid(self):
        net = self.nav_net(self.MID_A)
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie_with_mid(self.MID_A)])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertEqual(self.load_state()["identity"], {"mid": self.MID_A})
        # one nav for the binding, one for the wbi keys the run itself needs
        self.assertEqual(net.exact_hits(NAV_PATH), 2)

    def test_bound_state_rejects_other_account(self):
        net = self.nav_net(self.MID_A)
        self.run_feed(net, ["run", "--cookie-file", self.cookie_with_mid(self.MID_A)])
        other = self.nav_net(self.MID_B)
        result = self.run_feed(other, ["run", "--cookie-file", self.cookie_with_mid(self.MID_B)])
        self.assertEqual(result.code, EXIT_CONFIG)
        self.assertIn(f"belongs to mid {self.MID_A}", result.combined)
        self.assertIn("separate --state", result.combined)
        self.assertEqual(other.paths(), [], "the refusal must happen before any traffic")
        self.assertEqual(self.load_state()["identity"], {"mid": self.MID_A})

    def test_legacy_state_adopts_claim_and_verifies_live(self):
        with open(self.state, "w", encoding="utf-8") as handle:
            json.dump({"seen": {"BV1old": {"action": "watched"}}, "profile": {},
                       "sends": {}, "log": []}, handle)
        net = self.nav_net(self.MID_A)
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie_with_mid(self.MID_A)])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        state = self.load_state()
        self.assertEqual(state["identity"], {"mid": self.MID_A})
        self.assertIn("BV1old", state["seen"], "adopting must not wipe the account's history")
        self.assertEqual(net.exact_hits(NAV_PATH), 2)  # binding + wbi keys

    def test_dead_session_refuses_binding(self):
        net = self.nav_net(self.MID_A, is_login=False)
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie_with_mid(self.MID_A)])
        self.assertEqual(result.code, EXIT_CONFIG)
        self.assertIn("not logged in", result.combined)
        self.assertFalse(os.path.exists(self.state), "a refused bind must not create the state file")

    def test_nav_disagreeing_with_cookie_refuses_binding(self):
        net = FakeNetwork({NAV_PATH: nav(mid=int(self.MID_B)),
                           FEED_PATH: feed_page(("x",)), VIEW_PATH: view()})
        result = self.run_feed(net, ["run", "--cookie-file", self.cookie_with_mid(self.MID_A)])
        self.assertEqual(result.code, EXIT_CONFIG)
        self.assertIn("disagree", result.combined)
        self.assertFalse(os.path.exists(self.state))

    def test_cookie_without_mid_stays_unbound(self):
        net = self.base_routes()
        result = self.run_feed(net, ["status", "--cookie-file", self.cookie])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertIn("account: unbound", result.stdout)
        self.assertEqual(net.exact_hits(NAV_PATH), 0, "no claim, no extra request")

    def test_garbage_dedeuserid_is_not_a_claim(self):
        path = os.path.join(self.tmp.name, "cookie-garbage.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"{COOKIE_TEXT}; DedeUserID=not-a-number")
        net = self.base_routes()
        result = self.run_feed(net, ["status", "--cookie-file", path])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertIn("account: unbound", result.stdout)
        self.assertEqual(net.exact_hits(NAV_PATH), 0)

    def test_status_reports_bound_mid(self):
        net = self.nav_net(self.MID_A)
        self.run_feed(net, ["run", "--cookie-file", self.cookie_with_mid(self.MID_A)])
        net2 = self.nav_net(self.MID_A)
        result = self.run_feed(net2, ["status", "--cookie-file", self.cookie_with_mid(self.MID_A)])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertIn(f"account: mid {self.MID_A}", result.stdout)
        self.assertEqual(net2.exact_hits(NAV_PATH), 0, "a bound state needs no re-check")

    def test_status_alone_persists_the_first_bind(self):
        # caught live: status never writes state, so the bind used to evaporate with the process
        net = self.nav_net(self.MID_A)
        result = self.run_feed(net, ["status", "--cookie-file", self.cookie_with_mid(self.MID_A)])
        self.assertEqual(result.code, EXIT_OK, result.combined)
        self.assertIn(f"account: mid {self.MID_A}", result.stdout)
        self.assertEqual(self.load_state()["identity"], {"mid": self.MID_A})
        other = self.nav_net(self.MID_B)
        refused = self.run_feed(other, ["status", "--cookie-file", self.cookie_with_mid(self.MID_B)])
        self.assertEqual(refused.code, EXIT_CONFIG)
        self.assertEqual(other.paths(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
