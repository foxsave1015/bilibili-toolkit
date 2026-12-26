#!/usr/bin/env python3
"""Offline suite for bili_write.py: refusal paths, pacing, redaction, read-back and the kill switch.

    python -B tests/bili_write_offline_test.py

Nothing here talks to Bilibili. The client is driven through an injected opener, so every request that
should NOT happen is provable: an unrouted call raises instead of returning empty. Write paths against the
live platform remain unverified by design - this suite pins the client's behaviour, not the site's.
"""
from __future__ import annotations

import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from urllib import parse

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "assets" / "bili-write" / "scripts"))

import bili_write as bw  # noqa: E402

CSRF = "b2a5f0e1d9c847a6935e1d0f7b6a5c4d"
SESS = "sess%2Aabcdef1234567890"
COOKIE = {"SESSDATA": SESS, "bili_jct": CSRF, "DedeUserID": "111", "buvid3": "ABCdef"}


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body


class Net:
    """Routes (method, path) to a responder and records what was actually sent."""

    def __init__(self, routes: dict[str, dict]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, dict]] = []
        self.unrouted: list[str] = []

    def __call__(self, request, timeout=None) -> FakeResponse:
        path = parse.urlparse(request.full_url).path
        method = request.get_method()
        body = {}
        if request.data:
            body = dict(parse.parse_qsl(request.data.decode("utf-8"), keep_blank_values=True))
        self.calls.append((path, body))
        if path not in self.routes:
            self.unrouted.append(path)
            raise AssertionError(f"unrouted request: {method} {path}")
        return FakeResponse(self.routes[path])


def run(argv, routes, sleeper=None, clock=None):
    """Invoke the CLI and return (exit code, stdout, stderr, net, sleeps).

    A cookie file is supplied unless the caller passes one deliberately, so the send path is exercised with
    the credentials it needs and the cookie tests can opt out to test their own refusal. The clock is
    injectable for the same reason the gate takes one: timing assertions against a real monotonic clock are
    flaky by construction.
    """
    if not any(arg.startswith("--cookie-file") for arg in argv):
        argv = argv + ["--cookie-file", COOKIE_FILE]
    net = Net(routes)
    out, err = io.StringIO(), io.StringIO()
    slept = []
    with redirect_stdout(out), redirect_stderr(err):
        code = bw.main(argv, opener=net, sleeper=(sleeper or slept.append), clock=clock)
    return code, out.getvalue(), err.getvalue(), net, slept


VIEW = {"/x/web-interface/view": {"code": 0, "data": {"aid": 999, "bvid": "BV1"}}}

# The read-back chain starts with the WBI-signed feed, so every comment send route needs the nav
# keys and the signed feed. Keys are 32 hex chars each; the mixin is derived from their concatenation.
NAV = {"/x/web-interface/nav": {"code": 0, "data": {"wbi_img": {
    "img_url": "https://i0.hdslb.com/bfs/wbi/0123456789abcdef0123456789abcdef.png",
    "sub_url": "https://i0.hdslb.com/bfs/wbi/fedcba9876543210fedcba9876543210.png"}}}}


def comment_routes(rpid, replies=None, extra=None):
    routes = dict(VIEW)
    routes.update(NAV)
    routes["/x/v2/reply/add"] = {"code": 0, "data": {"rpid": rpid}}
    routes["/x/v2/reply/wbi/main"] = {"code": 0, "data": {"replies": [{"rpid": item} for item in (replies if replies is not None else [rpid])]}}
    routes.update(extra or {})
    return routes

# One throwaway cookie file for the whole module; its values are the sentinels the redaction tests grep for.
# A scratch cookie file inside the repository is a leak waiting to happen: a wide `git add` would stage it,
# and during development of this suite it did. It now lives in a unique temp dir and is removed at exit.
_TMP = tempfile.mkdtemp(prefix='bili-write-suite-')
COOKIE_FILE = str(Path(_TMP) / 'cookies.txt')
Path(COOKIE_FILE).write_text(f"SESSDATA={SESS}\nbili_jct={CSRF}\nDedeUserID=111\nbuvid3=ABCdef\n", encoding="utf-8")


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


class TestDryRunIsTheDefault(unittest.TestCase):
    def test_nothing_is_sent_without_yes(self):
        code, out, _, net, _ = run(["comment", "--bvid", "BV1", "--message", "你好"], VIEW)
        self.assertEqual(code, bw.EXIT_OK)
        self.assertEqual(net.calls, [], "a dry run must not issue any request, not even to resolve the aid")
        self.assertIn("DRY RUN", out)

    def test_dry_run_prints_the_body_but_never_the_secrets(self):
        code, out, _, _, _ = run(["comment", "--bvid", "BV1", "--message", "你好"], VIEW)
        self.assertEqual(code, bw.EXIT_OK)
        for secret in (CSRF, SESS):
            self.assertNotIn(secret, out, f"{secret[:6]}… leaked into the dry-run output")
        self.assertIn("<redacted>", out)
        self.assertIn("csrf", out, "the parameter name should still be visible")

    def test_dry_run_without_a_cookie_says_what_would_be_needed(self):
        code, out, err, _, _ = run(["coin", "--bvid", "BV1", "--cookie-file", "/nonexistent/cookies.txt"], {})
        self.assertEqual(code, bw.EXIT_COOKIE)
        self.assertIn("cookies.txt", err)


class TestRequiredFields(unittest.TestCase):
    def test_missing_csrf_is_a_cookie_error_before_any_request(self):
        code, _, err, net, _ = run(["comment", "--bvid", "BV1", "--message", "x", "--cookie-file", "nope.txt"], VIEW)
        self.assertEqual(code, bw.EXIT_COOKIE)
        self.assertIn("nope.txt", err)

    def test_bili_jct_absent_is_reported_by_name_not_value(self):
        client = bw.Client({"SESSDATA": SESS}, bw.Gate(sleeper=lambda _s: None))
        with self.assertRaises(bw.WriteError) as ctx:
            bw.need_csrf(client.cookie)
        self.assertIn("bili_jct", str(ctx.exception))
        self.assertNotIn(SESS, str(ctx.exception))

    def test_bvid_is_resolved_to_an_aid_because_reply_add_wants_an_avid(self):
        routes = comment_routes(777)
        code, out, _, net, _ = run(["comment", "--bvid", "BV1", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        sent = dict(net.calls[1][1])
        self.assertEqual(sent["oid"], "999", "the write must use the avid, not the bvid")
        self.assertEqual(sent["type"], "1")

    def test_reply_sets_root_and_parent_to_the_same_rpid(self):
        routes = comment_routes(888)
        code, _, _, net, _ = run(["reply", "--bvid", "BV1", "--rpid", "555", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        sent = dict(net.calls[1][1])
        self.assertEqual((sent["root"], sent["parent"]), ("555", "555"))


class TestDeleteComment(unittest.TestCase):
    """x/v2/reply/del: the documented parameter shape, and a read-back that inverts the posting one.

    Each case is written so it can fail: an unrouted call raises, a missing `answered` distinction would
    turn a blocked read into a reported deletion, and the body assertions name fields that must NOT appear.
    """

    def _routes(self, rpid=9001, still_present=False, feeds_readable=True):
        routes = dict(VIEW)
        routes.update(NAV)
        routes["/x/v2/reply/del"] = {"code": 0, "message": "0", "ttl": 1}
        replies = [{"rpid": rpid}] if still_present else []
        if feeds_readable:
            routes["/x/v2/reply/wbi/main"] = {"code": 0, "data": {"replies": replies}}
            routes["/x/v2/reply/main"] = {"code": 0, "data": {"replies": replies}}
            routes["/x/v2/reply"] = {"code": 0, "data": {"replies": replies}}
        else:
            for path in ("/x/v2/reply/wbi/main", "/x/v2/reply/main", "/x/v2/reply"):
                routes[path] = {"code": -400, "message": "ps out of bounds"}
        return routes

    def test_dry_run_sends_nothing_at_all(self):
        code, out, _, net, _ = run(["del-comment", "--bvid", "BV1", "--rpid", "9001"], self._routes())
        self.assertEqual(code, bw.EXIT_OK)
        self.assertEqual(net.calls, [], "a dry run must not resolve the aid, let alone delete")
        self.assertIn("DRY RUN", out)

    def test_body_carries_exactly_the_documented_fields(self):
        code, _, _, net, _ = run(["del-comment", "--bvid", "BV1", "--rpid", "9001", "--yes"], self._routes())
        self.assertEqual(code, bw.EXIT_OK)
        posts = [body for path, body in net.calls if path == "/x/v2/reply/del"]
        self.assertEqual(len(posts), 1, f"expected one delete call, got {len(posts)}")
        body = posts[0]
        self.assertEqual(body["type"], "1")
        self.assertEqual(body["oid"], "999", "the aid resolved from the bvid, not the bvid itself")
        self.assertEqual(body["rpid"], "9001")
        self.assertEqual(body["csrf"], CSRF)
        self.assertNotIn("root", body, "del takes no root; carrying one is how this call starts answering -404")
        self.assertEqual(set(body), {"type", "oid", "rpid", "csrf"}, f"extra fields: {sorted(set(body) - {'type', 'oid', 'rpid', 'csrf'})}")

    def test_secrets_never_reach_the_printed_output(self):
        code, out, err, _, _ = run(["del-comment", "--bvid", "BV1", "--rpid", "9001", "--yes"], self._routes())
        for stream in (out, err):
            self.assertNotIn(CSRF, stream, "csrf value leaked")
            self.assertNotIn(SESS, stream, "SESSDATA value leaked")
        self.assertIn("<redacted>", out)

    def test_gone_is_confirmed_only_after_a_feed_answered(self):
        code, out, _, _, _ = run(["del-comment", "--bvid", "BV1", "--rpid", "9001", "--yes"], self._routes())
        self.assertEqual(code, bw.EXIT_OK)
        self.assertIn("no longer appears", out)
        self.assertIn("feed(s) that answered", out, "the confirmation must state its own scope")

    def test_accepted_but_still_visible_is_unverified(self):
        code, out, _, _, _ = run(["del-comment", "--bvid", "BV1", "--rpid", "9001", "--yes"],
                                 self._routes(still_present=True))
        self.assertEqual(code, bw.EXIT_UNVERIFIED)
        self.assertIn("STILL present", out)

    def test_unreadable_feeds_are_not_reported_as_a_delete(self):
        code, out, _, _, _ = run(["del-comment", "--bvid", "BV1", "--rpid", "9001", "--yes"],
                                 self._routes(feeds_readable=False))
        self.assertEqual(code, bw.EXIT_UNVERIFIED,
                         "a blocked read must never be dressed up as a confirmed removal")
        self.assertIn("cannot tell", out)

    def test_already_deleted_is_named_not_swallowed(self):
        routes = self._routes()
        routes["/x/v2/reply/del"] = {"code": 12022, "message": "已经被删除了"}
        code, _, err, _, _ = run(["del-comment", "--bvid", "BV1", "--rpid", "9001", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_REFUSED)
        self.assertIn("12022", err)
        self.assertIn("already deleted", err)

    def test_permission_denial_states_the_rule(self):
        routes = self._routes()
        routes["/x/v2/reply/del"] = {"code": -403, "message": "权限不足"}
        code, _, err, _, _ = run(["del-comment", "--bvid", "BV1", "--rpid", "9001", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_REFUSED)
        self.assertIn("not your comment", err, "the refusal should tell the operator which rule bit")

    def test_undo_is_refused(self):
        code, _, err, net, _ = run(["del-comment", "--bvid", "BV1", "--rpid", "9001", "--undo", "--yes"],
                                   self._routes())
        self.assertEqual(code, bw.EXIT_USAGE)
        self.assertIn("no --undo", err)
        self.assertEqual(net.calls, [], "a refusal must happen before any request")

    def test_missing_rpid_is_a_usage_error(self):
        code, _, err, net, _ = run(["del-comment", "--bvid", "BV1", "--yes"], self._routes())
        self.assertEqual(code, bw.EXIT_USAGE)
        self.assertIn("--rpid", err)
        self.assertEqual(net.calls, [])

    def test_delete_has_its_own_pacing_floor(self):
        self.assertIn("del-comment", bw.MIN_INTERVALS)
        self.assertGreaterEqual(bw.MIN_INTERVALS["del-comment"], 3.0)

    def test_risk_code_during_read_back_stops_the_run(self):
        routes = self._routes()
        routes["/x/v2/reply/wbi/main"] = {"code": -352, "message": "risk"}
        code, out, err, net, _ = run(["del-comment", "--bvid", "BV1", "--rpid", "9001", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_RISK, "a risk code in the read-back is still risk control")
        self.assertTrue(any(path == "/x/v2/reply/del" for path, _ in net.calls))


class TestDeleteDynamic(unittest.TestCase):
    """rm_dynamic: the legacy delete that pairs with the create this bundle already ships."""

    def _routes(self, code=0, feed_ids=()):
        # No `/x` prefix on the delete: the legacy dynamic endpoints live on api.vc.bilibili.com under
        # /dynamic_svr/v1/dynamic_svr/…, the same family this bundle's `create` already posts to.
        return {"/dynamic_svr/v1/dynamic_svr/rm_dynamic": {"code": code, "msg": "", "message": "",
                                                           "data": {"_gt_": 0}},
                "/x/polymer/web-dynamic/v1/feed/space": {"code": 0, "message": "0", "data": {
                    "items": [{"id_str": str(i), "type": "DYNAMIC_TYPE_WORD"} for i in feed_ids],
                    "has_more": False}}}

    def test_dry_run_sends_nothing(self):
        code, out, _, net, _ = run(["del-dynamic", "--dynamic-id", "1285959508177190920"], self._routes())
        self.assertEqual(code, bw.EXIT_OK)
        self.assertEqual(net.calls, [])
        self.assertIn("del-dynamic", out)

    def test_body_is_the_documented_triple_and_nothing_else(self):
        code, _, _, net, _ = run(["del-dynamic", "--dynamic-id", "1285959508177190920", "--yes"], self._routes())
        self.assertEqual(code, bw.EXIT_OK)
        body = [b for p, b in net.calls if p == "/dynamic_svr/v1/dynamic_svr/rm_dynamic"][0]
        self.assertEqual(body["dynamic_id"], "1285959508177190920")
        self.assertEqual(body["csrf"], CSRF)
        self.assertEqual(body["csrf_token"], CSRF)
        self.assertEqual(set(body), {"dynamic_id", "csrf", "csrf_token"}, f"extra fields: {sorted(set(body) - {'dynamic_id', 'csrf', 'csrf_token'})}")

    def test_already_deleted_is_named(self):
        code, _, err, _, _ = run(["del-dynamic", "--dynamic-id", "1", "--yes"], self._routes(500404))
        self.assertEqual(code, bw.EXIT_REFUSED)
        self.assertIn("500404", err)
        self.assertIn("already deleted", err)

    def test_not_yours_is_named(self):
        code, _, err, _, _ = run(["del-dynamic", "--dynamic-id", "1", "--yes"], self._routes(500406))
        self.assertEqual(code, bw.EXIT_REFUSED)
        self.assertIn("not yours", err)

    def test_missing_id_is_a_usage_error_before_any_request(self):
        code, _, err, net, _ = run(["del-dynamic", "--yes"], self._routes())
        self.assertEqual(code, bw.EXIT_USAGE)
        self.assertIn("--dynamic-id", err)
        self.assertEqual(net.calls, [])

    def test_no_undo_on_either_delete(self):
        for op, extra in (("del-comment", ["--bvid", "BV1", "--rpid", "9"]), ("del-dynamic", ["--dynamic-id", "9"])):
            code, _, err, net, _ = run([op] + extra + ["--undo", "--yes"], self._routes())
            self.assertEqual(code, bw.EXIT_USAGE, op)
            self.assertIn("no --undo", err)
            self.assertEqual(net.calls, [], f"{op} must refuse before sending")

    def test_read_back_confirms_absence_from_the_space_feed(self):
        code, out, _, net, _ = run(["del-dynamic", "--dynamic-id", "9", "--yes"],
                                   self._routes(feed_ids=[111, 222]))
        self.assertEqual(code, bw.EXIT_OK)
        self.assertIn("is absent from your space feed", out)
        self.assertIn("has_more=False", out, "the note must state the scope it actually read")
        feeds = [p for p, _ in net.calls if "feed/space" in p]
        self.assertEqual(len(feeds), 1, "exactly one read-back request, no paging loop")

    def test_still_in_the_feed_is_unverified_not_success(self):
        code, out, _, _, _ = run(["del-dynamic", "--dynamic-id", "9", "--yes"],
                                 self._routes(feed_ids=[9, 222]))
        self.assertEqual(code, bw.EXIT_UNVERIFIED)
        self.assertIn("STILL in your space feed", out)

    def test_an_empty_feed_answer_is_not_read_as_a_deletion(self):
        routes = self._routes()
        routes["/x/polymer/web-dynamic/v1/feed/space"] = {"code": -352, "message": "risk"}
        code, out, err, _, _ = run(["del-dynamic", "--dynamic-id", "9", "--yes"], routes)
        self.assertIn(code, (bw.EXIT_RISK, bw.EXIT_UNVERIFIED))
        self.assertNotIn("is absent", out, "a refused read must never print as confirmation")

    def test_read_back_without_data_object_is_unverified(self):
        routes = self._routes()
        routes["/x/polymer/web-dynamic/v1/feed/space"] = {"code": 0, "message": "0", "data": None}
        code, out, _, _, _ = run(["del-dynamic", "--dynamic-id", "9", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_UNVERIFIED)
        self.assertIn("no data object", out)

    def test_del_dynamic_has_a_pacing_floor(self):
        self.assertIn("del-dynamic", bw.MIN_INTERVALS)
        self.assertGreaterEqual(bw.MIN_INTERVALS["del-dynamic"], 3.0)


class TestRiskAndCaptchaHandling(unittest.TestCase):
    def test_a_risk_code_aborts_and_later_calls_are_never_attempted(self):
        routes = {"/x/web-interface/archive/like": {"code": -412, "message": "request blocked"}}
        code, out, err, net, _ = run(["like", "--bvid", "BV1", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_RISK)
        self.assertEqual(len(net.calls), 1)
        self.assertIn("aborting the run", err, "the risk message must reach stderr and name the decision")

    def test_the_kill_switch_survives_a_second_call_on_the_same_client(self):
        routes = {"/x/web-interface/archive/like": {"code": -509}}
        code1, _, _, net1, _ = run(["like", "--bvid", "BV1", "--yes"], routes)
        self.assertEqual(code1, bw.EXIT_RISK)
        gate = bw.Gate(sleeper=lambda _s: None)
        client = bw.Client(COOKIE, gate, opener=Net({}))
        client.aborted = "code -509"
        with self.assertRaises(bw.Abort):
            client.post(bw.API, "/x/member/web/sign/update", {"csrf": CSRF}, "sign")

    def test_captcha_is_exit_5_and_says_to_use_a_browser(self):
        routes = dict(VIEW)
        routes["/x/v2/reply/add"] = {"code": 12015, "message": "captcha required"}
        code, _, err, net, _ = run(["comment", "--bvid", "BV1", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_CAPTCHA)
        self.assertIn("browser", err)
        self.assertNotIn(CSRF, err)

    def test_need_captcha_in_data_is_treated_the_same_way(self):
        routes = dict(VIEW)
        routes["/x/v2/reply/add"] = {"code": 0, "data": {"need_captcha": True}}
        code, _, err, _, _ = run(["comment", "--bvid", "BV1", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_CAPTCHA)
        self.assertIn("captcha", err)

    def test_not_logged_in_is_a_cookie_failure_not_a_generic_request_error(self):
        routes = {"/x/web-interface/archive/like": {"code": -101}}
        code, _, err, _, _ = run(["like", "--bvid", "BV1", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_COOKIE)
        self.assertIn("not logged in", err.lower())
    def test_business_refusals_are_exit_10_with_the_server_message(self):
        routes = {"/x/web-interface/archive/like": {"code": 65006, "message": "duplicate like"}}
        code, _, err, _, _ = run(["like", "--bvid", "BV1", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_REFUSED)
        self.assertIn("65006", err)

    def test_the_documented_retraction_shape_is_a_flag_not_a_new_path(self):
        """There is no /unaction and no like/cancel; retraction is action=0 / like=2 on the same endpoint."""
        routes = {"/x/web-interface/archive/like": {"code": 0, "data": {}}}
        code, _, _, net, _ = run(["like", "--bvid", "BV1", "--undo", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        self.assertEqual(net.calls[0][0], "/x/web-interface/archive/like")
        self.assertEqual(dict(net.calls[0][1])["like"], "2")

        routes = dict(VIEW)
        routes["/x/v2/reply/action"] = {"code": 0, "data": {}}
        code, _, _, net, _ = run(["like-comment", "--bvid", "BV1", "--rpid", "12", "--undo", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        self.assertEqual(net.calls[-1][0], "/x/v2/reply/action")
        self.assertEqual(dict(net.calls[-1][1])["action"], "0")


class TestReadBack(unittest.TestCase):
    def test_coin_is_verified_against_the_server_coin_count(self):
        routes = {"/x/web-interface/coin/add": {"code": 0, "data": {"like": False}},
                  "/x/web-interface/archive/coins": {"code": 0, "data": {"multiply": 2}}}
        code, out, _, _, _ = run(["coin", "--bvid", "BV1", "--multiply", "2", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        self.assertIn("multiply=2", out)

    def test_an_accepted_coin_that_did_not_land_is_reported_not_passable(self):
        routes = {"/x/web-interface/coin/add": {"code": 0, "data": {}},
                  "/x/web-interface/archive/coins": {"code": 0, "data": {"multiply": 0}}}
        code, out, _, _, _ = run(["coin", "--bvid", "BV1", "--multiply", "2", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_UNVERIFIED)
        self.assertIn("accepted but not visible", out)

    def test_a_comment_the_feed_does_not_show_is_exit_6(self):
        routes = comment_routes(4242, replies=[1], extra={
            "/x/v2/reply/main": {"code": 0, "data": {"replies": [{"rpid": 1}]}},
            "/x/v2/reply": {"code": 0, "data": {"replies": [{"rpid": 2}]}}})
        code, out, _, _, _ = run(["comment", "--bvid", "BV1", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_UNVERIFIED)
        self.assertIn("NOT visible", out)

    def test_fav_is_verified_through_the_favoured_endpoint(self):
        routes = dict(VIEW)
        routes["/x/v3/fav/resource/deal"] = {"code": 0, "data": {}}
        routes["/x/v2/fav/video/favoured"] = {"code": 0, "data": {"favoured": True}}
        code, out, _, net, _ = run(["fav", "--bvid", "BV1", "--folder", "4321", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        sent = dict(net.calls[-2][1])
        self.assertEqual(sent["add_media_ids"], "4321")
        self.assertEqual(sent["type"], "2")
        self.assertIn("favoured=True", out)

    def test_video_like_states_why_it_is_not_read_back(self):
        routes = {"/x/web-interface/archive/like": {"code": 0, "data": {}}}
        code, out, _, _, _ = run(["like", "--bvid", "BV1", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        self.assertIn("has/like", out, "the tool must explain that it deliberately skips this verification")


class TestPacing(unittest.TestCase):
    """Timing, asserted against a fake clock.

    The original version of these tests compared a real monotonic measurement to the documented floor and
    failed as often as it passed: the gate asks for `floor - gap`, so any nonzero gap makes the requested
    sleep strictly less than the floor. Asserting against an injected clock tests the rule, not the OS timer.
    """

    class Clock:
        def __init__(self, start=1000.0):
            self.now = start

        def __call__(self):
            return self.now

        def advance(self, seconds):
            self.now += seconds

    def test_the_first_write_of_an_operation_has_nothing_to_space_from(self):
        routes = {"/x/web-interface/archive/like": {"code": 0, "data": {}}}
        code, _, _, _, slept = run(["like", "--bvid", "BV1", "--yes"], routes, clock=self.Clock(start=1000.0))
        self.assertEqual(code, bw.EXIT_OK)
        self.assertEqual(slept, [], "a lone write should not be delayed by a pacing floor")

    def test_two_writes_apart_are_spaced_by_exactly_the_documented_floor(self):
        clock = self.Clock(start=1000.0)
        gate = bw.Gate(sleeper=lambda seconds: slept.append(seconds), clock=clock)
        slept: list[float] = []
        gate.wait("comment", "api.bilibili.com")
        clock.advance(5.0)
        gate.wait("comment", "api.bilibili.com")
        self.assertEqual(slept, [bw.MIN_INTERVALS["comment"] - 5.0])
        self.assertGreater(slept[0], 0)

    def test_a_write_that_is_already_far_enough_apart_does_not_wait(self):
        clock = self.Clock(start=1000.0)
        slept: list[float] = []
        gate = bw.Gate(sleeper=lambda seconds: slept.append(seconds), clock=clock)
        gate.wait("coin", "api.bilibili.com")
        clock.advance(bw.MIN_INTERVALS["coin"] + 1.0)
        gate.wait("coin", "api.bilibili.com")
        self.assertEqual(slept, [])

    def test_the_floor_can_be_lowered_explicitly_but_not_silently(self):
        routes = {"/x/web-interface/archive/like": {"code": 0, "data": {}}}
        clock = self.Clock(start=1000.0)
        code, out, _, _, slept = run(["like", "--bvid", "BV1", "--yes", "--min-interval", "0"], routes, clock=clock)
        self.assertEqual(code, bw.EXIT_OK)
        self.assertEqual(slept, [])
        self.assertNotIn("waited", out)

    def test_the_host_bucket_serialises_different_operations(self):
        clock = self.Clock(start=1000.0)
        slept: list[float] = []
        gate = bw.Gate(sleeper=lambda seconds: slept.append(seconds), clock=clock)
        gate.wait("like", "api.bilibili.com")
        gate.wait("coin", "api.bilibili.com")
        self.assertEqual(slept, [bw.MIN_INTERVALS["coin"]])

    def test_a_short_sleep_still_reserves_the_full_slot(self):
        """If the OS wakes early, the next interval must absorb the deficit, not shrink.

        The clock starts well above zero because a real monotonic clock always does: starting at 0 makes the
        very first write look like an immediate repeat, which is not the behaviour under test.
        """
        clock = self.Clock(start=1000.0)
        slept: list[float] = []

        def impatient(seconds):
            slept.append(seconds)
            clock.advance(seconds - 0.25)  # the real world wakes up early

        gate = bw.Gate(sleeper=impatient, clock=clock)
        gate.wait("comment", "api.bilibili.com")   # nothing to space from: no sleep
        gate.wait("comment", "api.bilibili.com")   # sleeps the floor, wakes 0.25 early
        gate.wait("comment", "api.bilibili.com")   # must make up the deficit
        self.assertEqual(len(slept), 2, f"expected two waits, got {slept}")
        self.assertAlmostEqual(slept[0], 30.0, places=6)
        self.assertAlmostEqual(slept[1], 30.25, places=6, msg=f"early wake not compensated: {slept}")

    def test_a_spaced_write_announces_the_wait_it_performed(self):
        """One client, two writes: the wait line has to reflect the real pacing, not a promise."""
        clock = self.Clock(start=1000.0)
        slept: list[float] = []
        gate = bw.Gate(sleeper=slept.append, clock=clock)
        client = bw.Client(COOKIE, gate, opener=Net({"/x/web-interface/archive/like": {"code": 0, "data": {}}}))
        out = io.StringIO()
        with redirect_stdout(out):
            client.post(bw.API, "/x/web-interface/archive/like", {"bvid": "BV1", "like": 1, "csrf": CSRF}, "like")
            client.post(bw.API, "/x/web-interface/archive/like", {"bvid": "BV1", "like": 1, "csrf": CSRF}, "like")
        text = out.getvalue()
        self.assertEqual(slept, [bw.MIN_INTERVALS["like"]], f"only the second write should have waited: {slept}")
        self.assertIn("waited 3.0s", text, text)


class TestUsageGuards(unittest.TestCase):
    def test_coin_above_the_documented_cap_is_refused_locally(self):
        code, _, err, net, _ = run(["coin", "--bvid", "BV1", "--multiply", "3", "--yes"], {})
        self.assertEqual(code, bw.EXIT_USAGE)
        self.assertIn("capped at 2", err)
        self.assertEqual(net.calls, [])

    def test_signature_length_is_checked_before_sending(self):
        code, _, err, _, _ = run(["sign", "--text", "字" * 71, "--cookie-file", str(self.cookie_path)], {})
        self.assertEqual(code, bw.EXIT_USAGE)
        self.assertIn("70", err)

    def test_dm_refuses_to_message_yourself(self):
        code, _, err, _, _ = run(["dm", "--to", "111", "--message", "hi", "--cookie-file", self.cookie_path, "--yes"], {})
        self.assertEqual(code, bw.EXIT_USAGE)
        self.assertIn("yourself", err)

    def test_dm_content_size_is_enforced_before_sending(self):
        code, _, err, _, _ = run(["dm", "--to", "999", "--message", "x" * 2100, "--cookie-file", self.cookie_path, "--yes"], {})
        self.assertEqual(code, bw.EXIT_USAGE)
        self.assertIn("2000", err)

    def test_missing_target_is_a_usage_error(self):
        code, _, err, _, _ = run(["like", "--yes"], {})
        self.assertEqual(code, bw.EXIT_USAGE)
        self.assertIn("--bvid", err)

    @classmethod
    def setUpClass(cls):
        path = Path(".tmp-write-cookie.txt")
        path.write_text(f"SESSDATA={SESS}\nbili_jct={CSRF}\nDedeUserID=111\n", encoding="utf-8")
        cls.cookie_path = str(path)

    @classmethod
    def tearDownClass(cls):
        Path(".tmp-write-cookie.txt").unlink(missing_ok=True)


class TestCookieSafety(unittest.TestCase):
    def test_a_bom_prefixed_file_still_yields_the_first_cookie(self):
        path = Path(".tmp-bom.txt")
        path.write_text("﻿SESSDATA=abc;bili_jct=def\n", encoding="utf-8")
        try:
            jar = bw.load_cookie(str(path))
            self.assertEqual(jar.get("SESSDATA"), "abc")
        finally:
            path.unlink(missing_ok=True)

    def test_scrub_covers_every_secret_name_the_docs_warn_about(self):
        body = {"csrf": CSRF, "csrf_token": CSRF, "msg_key": "123", "access_key": "k", "w_rid": "x", "message": "hi"}
        clean = bw.scrub(body)
        self.assertEqual(clean["message"], "hi")
        for key in ("csrf", "csrf_token", "msg_key", "access_key", "w_rid"):
            self.assertEqual(clean[key], "<redacted>", key)

    def test_no_response_field_named_like_a_secret_is_printed(self):
        routes = comment_routes(5, extra={"/x/v2/reply/add": {"code": 0, "data": {"rpid": 5, "msg_key": "TOPSECRET", "csrf": CSRF}}})
        code, out, _, _, _ = run(["comment", "--bvid", "BV1", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        self.assertNotIn("TOPSECRET", out)
        self.assertNotIn(CSRF, out)


class TestContractsMatchTheDocs(unittest.TestCase):
    SKILL = (Path(__file__).resolve().parents[1] / "assets" / "bili-write" / "SKILL.md").read_text(encoding="utf-8")

    def test_frontmatter_name_matches_the_directory(self):
        match = re.search(r"^name:\s*(\S+)", self.SKILL, re.M)
        self.assertEqual(match and match.group(1), "bili-write")

    def test_every_documented_command_parses(self):
        code_blocks = re.findall(r"```sh\n(.*?)```", self.SKILL, re.S)
        lines = [line.strip() for block in code_blocks for line in block.splitlines() if "bili_write.py" in line]
        self.assertTrue(lines, "no runnable examples found in SKILL.md")
        for line in lines:
            line = line.split("#", 1)[0]  # a trailing comment is prose, not an argument
            tokens = [part for part in line.split() if not part.startswith("<")]
            index = next(i for i, token in enumerate(tokens) if token.endswith("bili_write.py"))
            argv = tokens[index + 1:]
            parser = bw.build_parser()
            try:
                parser.parse_args(argv)
            except SystemExit as exc:
                self.fail(f"SKILL.md example failed to parse: {line!r} ({exc})")

    def test_the_exit_code_table_matches_the_constants(self):
        declared = {int(num): label for num, label in re.findall(r"^\|\s*(\d+)\s*\|\s*(.+?)\|$", self.SKILL, re.M)}
        self.assertTrue(declared, "no exit-code rows found in SKILL.md")
        constants = {value: name for name, value in vars(bw).items() if name.startswith("EXIT_")}
        for code, label in declared.items():
            self.assertIn(code, constants, f"SKILL.md documents exit {code} but the code never returns it")
        for code in constants:
            self.assertIn(code, declared, f"exit {code} ({constants[code]}) is returned but undocumented")

    def test_operations_advertised_in_the_docs_all_exist(self):
        code_blocks = re.findall(r"```sh\n(.*?)```", self.SKILL, re.S)
        advertised = set()
        for block in code_blocks:
            for line in block.splitlines():
                match = re.search(r"bili_write\.py\s+(\S+)", line)
                if match and not match.group(1).startswith("<"):
                    advertised.add(match.group(1))
        self.assertTrue(advertised, "no operations advertised in SKILL.md examples")
        for operation in advertised:
            self.assertIn(operation, bw.HANDLERS, f"{operation} is shown as a command but is not implemented")

    def test_the_undocumented_endpoints_are_never_invented(self):
        """These paths do not exist in the source docs; adding them would be guessing."""
        source = Path(__file__).resolve().parents[1] / "assets" / "bili-write" / "scripts" / "bili_write.py"
        text = source.read_text(encoding="utf-8")
        for forbidden in ("/x/v2/reply/unaction", "archive/like/cancel", "archive/unlike",
                          "web-dynamic/v1/submit", "message/send_msg", "webuinfo", "uinfo/edit"):
            self.assertNotIn(forbidden, text, f"{forbidden} is not documented anywhere; do not send it")

    def test_uploads_are_not_claimed(self):
        self.assertNotIn("upload", bw.HANDLERS)
        self.assertIn("not implemented", self.SKILL)


class TestFavFolderShape(unittest.TestCase):
    """list-all answers data.list, not data.lists. Reading the wrong key printed nothing and broke
    the default-folder lookup; the live run on 2026-12-20 is what caught it."""

    # attr semantics are the transcribed bitmap (bit0 private, bit1 non-default); only the default
    # folder's attr=0 was observed live. 3 = private + non-default, so it must never be auto-chosen.
    FOLDERS = {"code": 0, "data": {"count": 2, "list": [
        {"id": 3976746393, "title": "默认收藏夹", "attr": 0},
        {"id": 222, "title": "私密夹", "attr": 3}]}}

    def test_list_folders_prints_the_live_field(self):
        routes = {"/x/v3/fav/folder/created/list-all": self.FOLDERS}
        code, out, _, net, _ = run(["fav", "--bvid", "BV1", "--list-folders", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        self.assertIn("mlid=3976746393", out)
        self.assertIn("default=yes", out)
        self.assertIn("private=yes", out)
        self.assertEqual(len(net.calls), 1)

    def test_default_folder_is_chosen_from_the_live_field(self):
        routes = dict(VIEW)
        routes["/x/v3/fav/folder/created/list-all"] = self.FOLDERS
        routes["/x/v3/fav/resource/deal"] = {"code": 0, "data": {}}
        routes["/x/v2/fav/video/favoured"] = {"code": 0, "data": {"favoured": True}}
        code, out, _, net, _ = run(["fav", "--bvid", "BV1", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        deal = [body for path, body in net.calls if path == "/x/v3/fav/resource/deal"]
        self.assertEqual(deal[0]["add_media_ids"], "3976746393", "the private folder must not be chosen")
        self.assertIn("favoured=True", out)

    def test_all_private_folders_is_a_refusal_with_advice(self):
        routes = dict(VIEW)
        routes["/x/v3/fav/folder/created/list-all"] = {"code": 0, "data": {"count": 1, "list": [
            {"id": 222, "title": "私密夹", "attr": 22}]}}
        code, _, err, net, _ = run(["fav", "--bvid", "BV1", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_COOKIE)
        self.assertIn("--folder", err)
        self.assertFalse(any(path == "/x/v3/fav/resource/deal" for path, _ in net.calls))


class TestCommentReadBackChain(unittest.TestCase):
    def test_the_signed_feed_is_tried_first_and_named_on_success(self):
        routes = comment_routes(777)
        code, out, _, net, _ = run(["comment", "--bvid", "BV1", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        self.assertIn("is visible in x/v2/reply/wbi/main", out)
        reads = [path for path, _ in net.calls if path.startswith("/x/v2/reply/") and path != "/x/v2/reply/add"]
        self.assertEqual(reads, ["/x/v2/reply/wbi/main"], "a found comment must not probe the other feeds")

    def test_the_signed_query_carries_wts_and_w_rid(self):
        routes = comment_routes(777)
        code, _, _, net, _ = run(["comment", "--bvid", "BV1", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        # Net records the form body for POSTs; the signed GET params live in the URL, so re-check
        # through the client directly instead.
        gate = bw.Gate(sleeper=lambda _s: None)
        client = bw.Client(COOKIE, gate, opener=Net(dict(NAV)))
        signed = client.signed({"type": 1, "oid": 999, "mode": 2})
        self.assertIn("wts", signed)
        self.assertRegex(signed["w_rid"], r"^[0-9a-f]{32}$")

    def test_a_plain_refusal_falls_back_to_the_unsigned_feed(self):
        routes = comment_routes(777, extra={
            "/x/v2/reply/wbi/main": {"code": -403, "message": "access denied"},
            "/x/v2/reply/main": {"code": 0, "data": {"replies": [{"rpid": 777}]}}})
        code, out, _, _, _ = run(["comment", "--bvid", "BV1", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        self.assertIn("is visible in x/v2/reply/main", out)

    def test_nav_without_keys_falls_back_to_the_unsigned_feed(self):
        routes = comment_routes(777, extra={
            "/x/web-interface/nav": {"code": 0, "data": {}},
            "/x/v2/reply/main": {"code": 0, "data": {"replies": [{"rpid": 777}]}}})
        code, out, _, _, _ = run(["comment", "--bvid", "BV1", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_OK)
        self.assertIn("is visible in x/v2/reply/main", out)

    def test_a_risk_code_in_the_signed_feed_stops_the_chain(self):
        routes = comment_routes(777, extra={
            "/x/v2/reply/wbi/main": {"code": -352, "message": "risk control"}})
        code, _, err, net, _ = run(["comment", "--bvid", "BV1", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_RISK)
        self.assertIn("risk control", err.lower())
        self.assertFalse(any(path == "/x/v2/reply/main" for path, _ in net.calls),
                         "a risk stop must not probe the sibling feed")

    def test_a_voucher_challenge_is_risk_not_success(self):
        routes = comment_routes(777, extra={
            "/x/v2/reply/wbi/main": {"code": 0, "data": {"v_voucher": "voucher_x", "replies": []}}})
        code, _, err, _, _ = run(["comment", "--bvid", "BV1", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_RISK)
        self.assertIn("v_voucher", err)

    def test_missing_from_every_feed_is_exit_6_with_the_attempts_listed(self):
        routes = comment_routes(4242, replies=[], extra={
            "/x/v2/reply/main": {"code": 0, "data": {"replies": [{"rpid": 1}]}},
            "/x/v2/reply": {"code": 0, "data": {"replies": [{"rpid": 2}]}}})
        code, out, _, net, _ = run(["comment", "--bvid", "BV1", "--message", "hi", "--yes"], routes)
        self.assertEqual(code, bw.EXIT_UNVERIFIED)
        self.assertIn("NOT visible", out)
        reads = [path for path, _ in net.calls if path in ("/x/v2/reply/wbi/main", "/x/v2/reply/main", "/x/v2/reply")]
        self.assertEqual(reads, ["/x/v2/reply/wbi/main", "/x/v2/reply/main", "/x/v2/reply"])


class TestSignCrossCheck(unittest.TestCase):
    def test_sign_params_matches_bili_read_byte_for_byte(self):
        """The two assets duplicate the scheme on purpose; this pins them to the same output."""
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "assets" / "bili-read" / "scripts"))
        try:
            import bili as reader  # noqa: E402
        finally:
            sys.path.pop(0)
        params = {"type": 1, "oid": 999, "mode": 2, "note": "a b'c*d(e)!f"}
        mixin = "0123456789abcdef0123456789abcdef"
        self.assertEqual(bw.sign_params(params, mixin, 1797680000),
                         reader.sign_params(params, mixin, 1797680000))
        self.assertEqual(bw.MIXIN_KEY_TAB, reader.MIXIN_KEY_TAB)


if __name__ == "__main__":
    unittest.main(verbosity=2)
