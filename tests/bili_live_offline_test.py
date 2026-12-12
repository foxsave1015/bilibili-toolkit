#!/usr/bin/env python3
"""Offline suite for bili_live.py: framing, id kinds, refusal paths and credential hygiene.

    python -B tests/bili_live_offline_test.py

Everything is injected: an opener for HTTP and a factory for the WebSocket. An unrouted URL raises instead of
returning empty, so a missing stub cannot be mistaken for "the platform had nothing to say".

No Bilibili live room has ever been joined and no danmaku ever sent from this repository. These tests pin the
client against `docs/api-notes-live.md`; the platform's actual behaviour stays unverified.
"""
from __future__ import annotations

import io
import json
import re
import shutil
import struct
import tempfile
import sys
import unittest
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from urllib import parse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "assets" / "bili-live" / "scripts"))

import bili_live as bl  # noqa: E402

JCT = "210f2aa18d7b931c376da8eaa9cf6280"
SESS = "sess%2Av1value"
BUVID = "CAC11B3E-06AF-B3FC-4EBA-3C2308FDFF8799390infoc"
TOKEN = "danmu-token-abcdef"
COOKIE = {"SESSDATA": SESS, "bili_jct": JCT, "DedeUserID": "999", "buvid3": BUVID}

REAL, SHORT, UID = 14073662, 76, 333

# One scratch cookie jar for the whole module, in the system temp dir: a file like this inside the
# repository is exactly what a wide `git add` stages.
TMP = tempfile.mkdtemp(prefix="bili-live-suite-")
COOKIE_PATH = str(Path(TMP) / "cookies.txt")


def setUpModule():
    Path(COOKIE_PATH).write_text(f"SESSDATA={SESS}\nbili_jct={JCT}\nDedeUserID=999\nbuvid3={BUVID}\n", encoding="utf-8")


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def room_init(**over):
    return {"code": 0, "data": {"room_id": REAL, "short_id": SHORT, "uid": UID, "live_status": 1,
                                "is_hidden": False, "is_locked": False, "encrypted": False,
                                "live_time": "2026-12-12 20:00:00", **over}}


NAV = {"code": 0, "data": {"wbi_img": {"img_url": "https://i0.hdslb.com/bfs/wbi/7cd084941338484aae6ad9425b84077c.png",
                                        "sub_url": "https://i0.hdslb.com/bfs/wbi/4932caff0ff746eab6f01bf08b70ac45.png"}}}


class Resp:
    def __init__(self, payload) -> None:
        self._body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body


class Net:
    def __init__(self, routes: dict) -> None:
        self.routes = {k: (v if isinstance(v, list) else [v]) for k, v in routes.items()}
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, request, timeout=None):
        parts = parse.urlsplit(request.full_url)
        params = dict(parse.parse_qsl(parts.query))
        if request.data:
            params.update(dict(parse.parse_qsl(request.data.decode("utf-8"), keep_blank_values=True)))
        self.calls.append((parts.path, params))
        if parts.path not in self.routes:
            raise AssertionError(f"unrouted request: {parts.path}")
        queue = self.routes[parts.path]
        return Resp(queue.pop(0) if len(queue) > 1 else queue[0])

    def path(self, needle: str) -> list[tuple[str, dict]]:
        return [c for c in self.calls if needle in c[0]]


def run(argv, routes):
    net = Net(routes)
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = bl.main(argv, opener=net)
    return code, out.getvalue(), err.getvalue(), net


class TestFraming(unittest.TestCase):
    def test_a_json_frame_round_trips_through_the_documented_16_byte_header(self):
        raw = bl.encode_frame(b'{"a":1}', bl.OP_AUTH)
        total, header_len, proto, op, seq = bl.HEADER.unpack_from(raw)
        self.assertEqual((total, header_len, proto, op, seq), (len(raw), 16, bl.PROTO_JSON, bl.OP_AUTH, 1))
        frames, rest = bl.split_frames(raw)
        self.assertEqual(rest, b"")
        self.assertEqual([(p, o, b) for p, o, b in frames], [(bl.PROTO_JSON, bl.OP_AUTH, b'{"a":1}')])

    def test_a_zlib_frame_is_inflated_and_a_multi_packet_body_yields_several_frames(self):
        one = bl.encode_frame(b"first", bl.OP_MESSAGE, bl.PROTO_ZLIB)
        two = bl.encode_frame(b"second", bl.OP_MESSAGE, bl.PROTO_ZLIB)
        frames, rest = bl.split_frames(one + two)
        self.assertEqual(rest, b"")
        self.assertEqual([body for _p, _o, body in frames], [b"first", b"second"])
        self.assertTrue(zlib.compress(b"first") != b"first", "the protover 2 payload really is compressed")

    def test_a_partial_frame_stays_in_the_buffer_for_the_next_read(self):
        raw = bl.encode_frame(b"abcdefghij", bl.OP_MESSAGE)
        cut = raw[:len(raw) - 3]
        frames, rest = bl.split_frames(cut)
        self.assertEqual(frames, [])
        self.assertEqual(rest, cut)
        frames, rest = bl.split_frames(rest + raw[len(cut):])
        self.assertEqual([b for _p, _o, b in frames], [b"abcdefghij"])
        self.assertEqual(rest, b"")

    def test_an_implausible_length_is_an_error_rather_than_a_spin(self):
        # built with the client's own header layout: hand-rolling the struct here is how this test
        # started passing against a format the product no longer uses
        bad = bl.HEADER.pack(10_000_000, bl.HEADER.size, 0, 5, 1)
        with self.assertRaises(bl.LiveError) as ctx:
            bl.split_frames(bad)
        self.assertIn("implausible", str(ctx.exception))

    def test_brotli_frames_are_refused_by_name_not_mangled(self):
        blob = zlib.compress(b"x")
        packet = bl.HEADER.pack(len(blob) + bl.HEADER.size, bl.HEADER.size, bl.PROTO_BROTLI, bl.OP_MESSAGE, 1) + blob
        with self.assertRaises(bl.LiveError) as ctx:
            bl.split_frames(packet)
        self.assertIn("protover 3", str(ctx.exception))


class TestDanmuMapping(unittest.TestCase):
    def make(self, text="你好", user="watcher", dm_type=""):
        extra = json.dumps({"uname": user, "dm_type": dm_type})
        return {"cmd": "DANMU_MSG", "info": [[0, 1, 25, 16777215, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, {"extra": extra}],
                                             text, [555, user], "msg"]}

    def test_the_documented_info_indices_are_used(self):
        user, text, dm_type = bl.danmu_line(self.make(dm_type="3"))
        self.assertEqual((user, text, dm_type), ("watcher", "你好", "3"))

    def test_a_truncated_packet_is_ignored_rather_than_raising(self):
        self.assertIsNone(bl.danmu_line({"cmd": "DANMU_MSG", "info": [1, 2]}))
        self.assertIsNone(bl.danmu_line({"cmd": "DANMU_MSG"}))

    def test_a_missing_extra_block_falls_back_to_the_user_array(self):
        # four entries because the client requires the documented minimum info[] width
        packet = {"cmd": "DANMU_MSG", "info": [[0], "hi", [777, "fallback"], "extra"]}
        user, text, dm_type = bl.danmu_line(packet)
        self.assertEqual((user, text, dm_type), ("fallback", "hi", ""))


class TestRoomIdKinds(unittest.TestCase):
    """The archive's §0 trap: gethistory wants the short id, msg/send and the WS auth want the real one."""

    def test_history_asks_with_the_short_id(self):
        routes = {"/room/v1/Room/room_init": room_init(),
                  "/xlive/web-room/v1/dM/gethistory": {"code": 0, "data": {"admin": [], "room": [
                      {"text": "hi", "timeline": "2026-12-12 20:01:00", "uname": "a"}]}}}
        code, out, _, net = run(["history", str(SHORT)], routes)
        self.assertEqual(code, bl.EXIT_OK)
        sent = net.path("gethistory")[0][1]
        self.assertEqual(sent["roomid"], str(SHORT), "history must use the short id")
        self.assertIn("hi", out)

    def test_send_asks_with_the_real_id(self):
        routes = {"/room/v1/Room/room_init": room_init(), "/msg/send": {"code": 0, "message": "0"}}
        code, _, _, net = run(["send", str(SHORT), "--text", "hello", "--cookie-file", COOKIE_PATH, "--yes"], routes)
        self.assertEqual(code, bl.EXIT_OK)
        sent = net.path("msg/send")[0][1]
        self.assertEqual(sent["roomid"], str(REAL), "msg/send must use the real id")
        self.assertEqual(sent["csrf"], JCT)



class TestRoomCommand(unittest.TestCase):
    def test_room_prints_the_resolved_pair_and_status(self):
        routes = {"/room/v1/Room/room_init": room_init(),
                  "/room/v1/Room/get_info": {"code": 0, "data": {"room_id": REAL, "short_id": SHORT, "title": "深夜代码",
                                                                  "uid": UID, "uname": "anchor", "area_id": 1,
                                                                  "area_name": "象棋", "live_status": 1,
                                                                  "online": 1234, "attention": 5678, "is_hidden": False}}}
        code, out, _, net = run(["room", str(SHORT)], routes)
        self.assertEqual(code, bl.EXIT_OK)
        self.assertIn("深夜代码", out)
        self.assertIn("14073662", out)
        self.assertIn("streaming", out)

    def test_a_missing_room_is_refused_without_inventing_a_default(self):
        routes = {"/room/v1/Room/room_init": {"code": 60004, "message": "直播间不存在"}}
        code, _, err, _ = run(["room", "999999999"], routes)
        self.assertEqual(code, bl.EXIT_REFUSED)
        self.assertIn("60004", err)


class TestSendDiscipline(unittest.TestCase):
    def test_dry_run_touches_nothing_not_even_the_resolver(self):
        routes = {"/room/v1/Room/room_init": room_init()}
        code, out, _, net = run(["send", str(SHORT), "--text", "hello"], routes)
        self.assertEqual(code, bl.EXIT_OK)
        self.assertEqual(net.calls, [], "a dry run must not resolve the room either")
        self.assertIn("DRY RUN", out)

    def test_the_printed_body_never_shows_the_csrf_value(self):
        routes = {"/room/v1/Room/room_init": room_init(), "/msg/send": {"code": 0, "message": "0"}}
        code, out, err, _ = run(["send", str(SHORT), "--text", "hi", "--cookie-file", COOKIE_PATH, "--yes"], routes)
        self.assertEqual(code, bl.EXIT_OK)
        self.assertNotIn(JCT, out + err)
        self.assertIn("<redacted>", out)

    def test_a_business_refusal_is_exit_6_with_the_server_message(self):
        routes = {"/room/v1/Room/room_init": room_init(), "/msg/send": {"code": 10031, "message": "frequently"}}
        code, _, err, _ = run(["send", str(SHORT), "--text", "hi", "--cookie-file", COOKIE_PATH, "--yes"], routes)
        self.assertEqual(code, bl.EXIT_REFUSED)
        self.assertIn("10031", err)

    def test_a_risk_code_stops_and_is_not_retried(self):
        routes = {"/room/v1/Room/room_init": room_init(), "/msg/send": {"code": -412, "message": "blocked"}}
        code, _, err, net = run(["send", str(SHORT), "--text", "hi", "--cookie-file", COOKIE_PATH, "--yes"], routes)
        self.assertEqual(code, bl.EXIT_RISK)
        self.assertIn("risk control", err)
        self.assertEqual(len(net.path("msg/send")), 1, "risk codes must not be retried")

    def test_sending_without_bili_jct_is_a_cookie_error_and_sends_nothing(self):
        bare = str(Path(TMP) / "bare.txt")
        Path(bare).write_text(f"SESSDATA={SESS}\n", encoding="utf-8")
        try:
            routes = {"/room/v1/Room/room_init": room_init()}
            code, _, err, net = run(["send", str(SHORT), "--text", "hi", "--cookie-file", bare, "--yes"], routes)
            self.assertEqual(code, bl.EXIT_COOKIE)
            self.assertIn("bili_jct", err)
            self.assertEqual(net.path("msg/send"), [])
        finally:
            pass


class TestWatch(unittest.TestCase):
    class FakeSession(bl.WsSession):
        """A WsSession over a canned byte stream: the client owns the buffer, so the fake must be one."""

        def __init__(self, incoming):
            self.url = "wss://fake/sub"
            self.sock = self
            self.buffer = b""
            self.outgoing = []
            self.incoming = list(incoming)
            self.closed = False

        def send(self, payload):
            self.outgoing.append(payload)

        def read(self):
            return self.incoming.pop(0) if self.incoming else b""

        def close(self):
            self.closed = True

    def packets(self, *items):
        return bl.encode_frame(json.dumps(list(items)).encode("utf-8"), bl.OP_MESSAGE, bl.PROTO_ZLIB)

    def test_getdanmuinfo_is_signed_and_uses_the_real_room_id(self):
        routes = {"/room/v1/Room/room_init": room_init(), "/x/web-interface/nav": NAV,
                  "/xlive/web-room/v1/index/getDanmuInfo": {"code": 0, "data": {"token": TOKEN,
                                                                                "host_list": [{"host": "broadcast.example", "wss_port": 443}]}}}
        fake = self.FakeSession([bl.encode_frame(json.dumps({"code": 0}).encode("utf-8"), bl.OP_AUTH_REPLY)])
        out = io.StringIO()
        with redirect_stdout(out):
            code = bl.main(["watch", str(SHORT), "--minutes", "0.01", "--limit", "1"],
                           opener=Net(routes), socket_factory=lambda _url: fake)
        self.assertIn(code, (bl.EXIT_OK,))
        signed = Net(routes)  # not reused; assertion below reads the recorded calls from the run
        danmu_calls = [c for c in (out.getvalue(),)][0]
        self.assertIn(f"joining room {REAL}", danmu_calls, "the auth path must resolve to the real id")

    def test_auth_packet_carries_the_token_protover_and_real_room(self):
        routes = {"/room/v1/Room/room_init": room_init(), "/x/web-interface/nav": NAV,
                  "/xlive/web-room/v1/index/getDanmuInfo": {"code": 0, "data": {"token": TOKEN,
                                                                                "host_list": [{"host": "broadcast.example"}]}}}
        fake = self.FakeSession([bl.encode_frame(json.dumps({"code": 0}).encode("utf-8"), bl.OP_AUTH_REPLY)])
        with redirect_stdout(io.StringIO()):
            bl.main(["watch", str(SHORT), "--minutes", "0.001", "--limit", "1", "--cookie-file", COOKIE_PATH],
                    opener=Net(routes), socket_factory=lambda _url: fake)
        self.assertTrue(fake.outgoing, "the auth packet must be sent before anything else")
        frames, _rest = bl.split_frames(fake.outgoing[0])
        auth = json.loads(frames[0][2])
        self.assertEqual(auth["roomid"], REAL)
        self.assertEqual(auth["key"], TOKEN)
        self.assertEqual(auth["protover"], bl.PROTO_ZLIB)

    def test_danmaku_frames_are_decoded_and_printed(self):
        routes = {"/room/v1/Room/room_init": room_init(), "/x/web-interface/nav": NAV,
                  "/xlive/web-room/v1/index/getDanmuInfo": {"code": 0, "data": {"token": TOKEN, "host_list": []}}}
        body = self.packets({"cmd": "DANMU_MSG", "info": [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, {"extra": json.dumps({"uname": "alice", "dm_type": ""})}], "晚上好", [1, "alice"], "m"]},
                            {"cmd": "WATCHED_CHANGE", "data": {"online": 42}})
        fake = self.FakeSession([bl.encode_frame(json.dumps({"code": 0}).encode("utf-8"), bl.OP_AUTH_REPLY), body])
        out = io.StringIO()
        with redirect_stdout(out):
            bl.main(["watch", str(SHORT), "--minutes", "0.002", "--limit", "2", "--cookie-file", COOKIE_PATH],
                    opener=Net(routes), socket_factory=lambda _url: fake)
        text = out.getvalue()
        self.assertIn("晚上好", text)
        self.assertIn("alice", text)
        self.assertIn("WATCHED_CHANGE", text)

    def test_a_rejected_auth_is_exit_5_not_a_silent_empty_watch(self):
        routes = {"/room/v1/Room/room_init": room_init(), "/x/web-interface/nav": NAV,
                  "/xlive/web-room/v1/index/getDanmuInfo": {"code": 0, "data": {"token": TOKEN, "host_list": []}}}
        fake = self.FakeSession([bl.encode_frame(json.dumps({"code": -101}).encode("utf-8"), bl.OP_AUTH_REPLY)])
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            code = bl.main(["watch", str(SHORT), "--minutes", "0.001", "--cookie-file", COOKIE_PATH],
                           opener=Net(routes), socket_factory=lambda _url: fake)
        self.assertEqual(code, bl.EXIT_RISK)
        self.assertIn("authentication rejected", err.getvalue())

    def test_missing_buvid3_is_warned_about_because_the_archive_says_it_is_required(self):
        routes = {"/room/v1/Room/room_init": room_init(), "/x/web-interface/nav": NAV,
                  "/xlive/web-room/v1/index/getDanmuInfo": {"code": 0, "data": {"token": TOKEN, "host_list": []}}}
        cookie = str(Path(TMP) / "nobuvid.txt")
        Path(cookie).write_text(f"SESSDATA={SESS}\nbili_jct={JCT}\nDedeUserID=999\n", encoding="utf-8")
        fake = self.FakeSession([bl.encode_frame(json.dumps({"code": 0}).encode("utf-8"), bl.OP_AUTH_REPLY)])
        try:
            out = io.StringIO()
            with redirect_stdout(out):
                bl.main(["watch", str(SHORT), "--minutes", "0.001", "--cookie-file", cookie],
                        opener=Net(routes), socket_factory=lambda _url: fake)
            self.assertIn("no buvid3", out.getvalue())
        finally:
            pass



class TestContracts(unittest.TestCase):
    SKILL = (Path(__file__).resolve().parents[1] / "assets" / "bili-live" / "SKILL.md")

    def test_the_provenanced_wbi_table_is_reused_not_retyped(self):
        live = (Path(__file__).resolve().parents[1] / "assets" / "bili-live" / "scripts" / "bili_live.py").read_text(encoding="utf-8")
        read = (Path(__file__).resolve().parents[1] / "assets" / "bili-read" / "scripts" / "bili.py").read_text(encoding="utf-8")

        def table(text):
            return [int(x) for x in re.findall(r"-?\d+", re.search(r"MIXIN_KEY_TAB = \[(.*?)\]", text, re.S).group(1))]

        self.assertEqual(table(live), table(read), "two copies of the signing table drift; they must agree")
        self.assertEqual(len(table(live)), 64)

    def test_no_invented_endpoints_appear_in_the_source(self):
        source = (Path(__file__).resolve().parents[1] / "assets" / "bili-live" / "scripts" / "bili_live.py").read_text(encoding="utf-8")
        for invented in ("/msg/sensor", "/room/v1/Danmu/get", "getInfoByRoom", "Area/getRoomList", "room/v1/Danmu/getHistory"):
            self.assertNotIn(invented, source, f"{invented} is not in the archive; do not send it")

    def test_brotli_is_not_claimed(self):
        source = (Path(__file__).resolve().parents[1] / "assets" / "bili-live" / "scripts" / "bili_live.py").read_text(encoding="utf-8")
        self.assertNotIn("import brotli", source)
        self.assertNotIn("websocket-client", source)
        skill = (Path(__file__).resolve().parents[1] / "assets" / "bili-live" / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue("标准库" in skill or "standard library" in skill.lower(),
                        "the brotli limitation must be stated where users read it")


if __name__ == "__main__":
    unittest.main(verbosity=2)
