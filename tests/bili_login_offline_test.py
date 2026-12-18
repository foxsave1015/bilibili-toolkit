#!/usr/bin/env python3
"""Offline suite for bili_login.py: header-based capture, two-layer status, and no credential in output.

    python -B tests/bili_login_offline_test.py

No request is ever sent to Bilibili. The transport is injected, and an unrouted URL raises instead of
returning empty, so "it passed" cannot mean "the fake happened to answer nothing". The live scan-login flow
remains unverified by design: there is no account in this environment.
"""
from __future__ import annotations

import io
import json
import re
import sys
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from urllib import parse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "assets" / "bili-login" / "scripts"))

import bili_login as bl  # noqa: E402

SESS = "SESSDATA-VALUE-6f3a9c"
JCT = "b2a5f0e1d9c847a6935e1d0f7b6a5c4d"
KEY = "c0ffeebabe1234567890abcdef123456"


class Resp:
    def __init__(self, payload: dict, cookies: list[str] | None = None) -> None:
        self._body = json.dumps(payload).encode("utf-8")
        store = {"Set-Cookie": cookies or []}

        self.headers = SimpleNamespace(get_all=lambda name, _s=store: list(_s.get(name, [])))

    def read(self) -> bytes:
        return self._body


class Net:
    """Injected network. Values may be a payload, a (payload, cookies) tuple, or a list of either."""

    def __init__(self, routes: dict) -> None:
        self.routes: dict[str, list] = {}
        for path, value in routes.items():
            if isinstance(value, list):
                self.routes[path] = list(value)
            else:
                self.routes[path] = [value]
        self.seen: list[str] = []

    def __call__(self, request, timeout=None):
        path = parse.urlparse(request.full_url).path
        self.seen.append(path)
        if path not in self.routes:
            raise AssertionError(f"unrouted request: {path}")
        queue = self.routes[path]
        payload = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(payload, tuple):
            body, cookies = payload
            return Resp(body, cookies)
        return Resp(payload)


class FakeClock:
    def __init__(self, start=0.0, step=1.0) -> None:
        self.now = start
        self.step = step

    def __call__(self):
        self.now += self.step
        return self.now


def run(argv, routes, clock=None, sleeper=None):
    net = Net(routes)
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = bl.main(argv, net=bl.Transport(opener=net), clock=clock or FakeClock(), sleeper=sleeper or (lambda _s: None))
    return code, out.getvalue(), err.getvalue(), net


GEN = {"/x/passport-login/web/qrcode/generate": {"code": 0, "data": {"url": f"https://passport.bilibili.com/h5-webapp/qrcode/login.html?key={KEY}", "qrcode_key": KEY}}}
GOOD_COOKIES = [f"SESSDATA={SESS}; Path=/; HttpOnly; Secure",
                f"bili_jct={JCT}; Path=/",
                f"DedeUserID=111; Path=/",
                f"DedeUserID__ckMd5=aa; Path=/"]
NAV_OK = {"/x/web-interface/nav": {"code": 0, "data": {"isLogin": True, "mid": 111, "uname": "someone"}}}


class TestHappyPath(unittest.TestCase):
    def setUp(self):
        self.out_file = Path(".tmp-login-store.txt")
        self.out_file.unlink(missing_ok=True)

    def tearDown(self):
        for p in (self.out_file, Path(str(self.out_file) + ".refresh")):
            p.unlink(missing_ok=True)

    def test_a_scan_confirms_and_the_session_is_verified(self):
        routes = dict(GEN)
        routes["/x/passport-login/web/qrcode/poll"] = [({"code": 0, "data": {"code": 0, "refresh_token": "rt-1"}}, GOOD_COOKIES)]
        routes.update(NAV_OK)
        code, out, err, net = run(["login", "--out", str(self.out_file)], routes)
        self.assertEqual(code, bl.EXIT_OK, out + err)
        self.assertIn(str(self.out_file), out)
        self.assertIn("mid 111", out, "the tool should say who got in")
        self.assertIn("/x/web-interface/nav", net.seen, "a stored session must be verified, not assumed")

    def test_cookie_values_never_appear_in_any_output(self):
        routes = dict(GEN)
        routes["/x/passport-login/web/qrcode/poll"] = [({"code": 0, "data": {"code": 0}}, GOOD_COOKIES)]
        routes.update(NAV_OK)
        code, out, err, _ = run(["login", "--out", str(self.out_file)], routes)
        self.assertEqual(code, bl.EXIT_OK)
        for secret in (SESS, JCT, "rt-1"):
            self.assertNotIn(secret, out + err, f"a credential reached the terminal: {secret[:12]}…")
        self.assertIn("SESSDATA", out, "cookie names may be reported")

    def test_the_store_file_holds_the_values_and_is_a_named_format(self):
        routes = dict(GEN)
        routes["/x/passport-login/web/qrcode/poll"] = [({"code": 0, "data": {"code": 0, "refresh_token": "rt-1"}}, GOOD_COOKIES)]
        routes.update(NAV_OK)
        run(["login", "--out", str(self.out_file)], routes)
        text = self.out_file.read_text(encoding="utf-8")
        self.assertIn(f"SESSDATA={SESS}", text)
        self.assertIn("treat this file as a password", text.lower())
        self.assertEqual(Path(str(self.out_file) + ".refresh").read_text(encoding="utf-8").strip(), "rt-1")


class TestStatusParsing(unittest.TestCase):
    def test_envelope_code_zero_is_not_success_when_the_poll_says_unscanned(self):
        routes = dict(GEN)
        routes["/x/passport-login/web/qrcode/poll"] = [{"code": 0, "data": {"code": bl.POLL_NOT_SCANNED}}]
        routes.update(NAV_OK)
        code, out, err, net = run(["login", "--out", ".tmp-never.txt", "--timeout", "3"], routes, clock=FakeClock(step=2.0))
        self.assertEqual(code, bl.EXIT_TIMEOUT)
        self.assertIn("not scanned yet", out)
        self.assertNotIn("/x/web-interface/nav", net.seen, "an unscanned code must not be treated as a login")
        self.assertFalse(Path(".tmp-never.txt").exists())

    def test_scanned_but_unconfirmed_is_reported_once_not_spammed(self):
        routes = dict(GEN)
        routes["/x/passport-login/web/qrcode/poll"] = [{"code": 0, "data": {"code": bl.POLL_SCANNED_WAITING}}]
        code, out, _, _ = run(["login", "--out", ".tmp-never.txt", "--timeout", "12"], routes, clock=FakeClock(step=3.0))
        self.assertEqual(code, bl.EXIT_TIMEOUT)
        self.assertEqual(out.count("waiting for confirmation"), 1, out)

    def test_the_qr_url_is_printed_because_the_user_must_scan_it(self):
        routes = dict(GEN)
        routes["/x/passport-login/web/qrcode/poll"] = [{"code": 0, "data": {"code": bl.POLL_NOT_SCANNED}}]
        code, out, _, _ = run(["login", "--out", ".tmp-never.txt", "--timeout", "1"], routes, clock=FakeClock(step=5.0))
        self.assertIn(KEY, out, "hiding the QR payload would make the command useless")


class TestRefusalPaths(unittest.TestCase):
    # These cases write into the working tree, so leftovers from an earlier case were making a later one hit
    # the "refuse to overwrite an existing store" guard and exit 2 instead of the code under test.
    TEMP = (Path(".tmp-never.txt"), Path(".tmp-bad.txt"), Path(".tmp-existing.txt"))

    def setUp(self):
        for path in self.TEMP:
            path.unlink(missing_ok=True)

    def tearDown(self):
        for path in self.TEMP:
            path.unlink(missing_ok=True)

    def test_expired_qr_exits_and_does_not_reissue_a_code(self):
        routes = dict(GEN)
        routes["/x/passport-login/web/qrcode/poll"] = [{"code": 0, "data": {"code": bl.POLL_EXPIRED}}]
        code, _, err, net = run(["login", "--out", ".tmp-never.txt"], routes)
        self.assertEqual(code, bl.EXIT_TIMEOUT)
        self.assertIn("expired", err)
        self.assertEqual(net.seen.count("/x/passport-login/web/qrcode/generate"), 1,
                         "the helper must not leave a fresh login surface open on its own")

    def test_success_without_cookies_in_headers_is_unverified_not_saved(self):
        routes = dict(GEN)
        # the body looks like a login; the docs say the credentials are in the headers, and here they are absent
        routes["/x/passport-login/web/qrcode/poll"] = [({"code": 0, "data": {"code": 0, "message": "login success"}}, [])]
        code, _, err, net = run(["login", "--out", ".tmp-never.txt"], routes)
        self.assertEqual(code, bl.EXIT_UNVERIFIED)
        self.assertIn("SESSDATA", err)
        self.assertFalse(Path(".tmp-never.txt").exists())
        self.assertNotIn("/x/web-interface/nav", net.seen)

    def test_an_existing_store_is_not_overwritten_and_no_request_is_made(self):
        Path(".tmp-existing.txt").write_text("SESSDATA=old\n", encoding="utf-8")
        code, _, err, net = run(["login", "--out", ".tmp-existing.txt"], GEN)
        self.assertEqual(code, bl.EXIT_USAGE)
        self.assertIn("existing store", err)
        self.assertEqual(net.seen, [], "a refusal should not touch the network at all")
        self.assertIn("SESSDATA=old", Path(".tmp-existing.txt").read_text(encoding="utf-8"))

    def test_a_refused_poll_code_stops_instead_of_retrying(self):
        routes = dict(GEN)
        routes["/x/passport-login/web/qrcode/poll"] = [{"code": 0, "data": {"code": -352}}]
        code, _, err, net = run(["login", "--out", ".tmp-never.txt"], routes)
        self.assertEqual(code, bl.EXIT_RISK)
        self.assertIn("not retrying", err)
        self.assertEqual(net.seen.count("/x/passport-login/web/qrcode/poll"), 1)

    def test_a_store_that_cannot_authenticate_is_removed_rather_than_left_behind(self):
        routes = dict(GEN)
        routes["/x/passport-login/web/qrcode/poll"] = [({"code": 0, "data": {"code": 0}}, GOOD_COOKIES)]
        routes["/x/web-interface/nav"] = {"code": 0, "data": {"isLogin": False}}
        code, _, err, _ = run(["login", "--out", ".tmp-bad.txt"], routes)
        self.assertEqual(code, bl.EXIT_UNVERIFIED)
        self.assertIn("not logged in", err)
        self.assertFalse(Path(".tmp-bad.txt").exists(),
                         "a dead store looks like a working session and will be retried by every other skill")
        self.assertFalse(Path(".tmp-bad.txt.refresh").exists())


class TestHeaderParsing(unittest.TestCase):
    def test_cookies_come_from_headers_and_ignore_other_names(self):
        jar = bl.parse_set_cookie({"Set-Cookie": [f"a=1; Path=/", f"SESSDATA={SESS}; Path=/; HttpOnly", f"bili_jct={JCT}; Path=/"]})
        self.assertEqual(jar["SESSDATA"], SESS)
        self.assertEqual(jar["bili_jct"], JCT)
        self.assertNotIn("a", jar)

    def test_an_expiry_attribute_is_kept_as_metadata_not_a_cookie(self):
        jar = bl.parse_set_cookie({"Set-Cookie": [f"sid=abc; Expires=Wed, 09 Jun 2027 10:00:00 GMT; Path=/"]})
        self.assertEqual(jar["sid"], "abc")
        self.assertIn("2027", jar["_expires_sid"])

    def test_get_all_style_headers_are_supported_because_that_is_what_urllib_returns(self):
        holder = {"Set-Cookie": [f"DedeUserID=42; Path=/"]}
        headers = SimpleNamespace(get_all=lambda name: list(holder.get(name, [])))
        self.assertEqual(bl.parse_set_cookie(headers)["DedeUserID"], "42")

    def test_scrub_removes_query_embedded_credentials_from_error_text(self):
        # the documented success data.url carries SESSDATA and bili_jct as query parameters
        leaked = f"https://passport.bilibili.com/?SESSDATA={SESS}&bili_jct={JCT}&access_key=zzz"
        text = bl.scrub(leaked)
        for secret in (SESS, JCT, "zzz"):
            self.assertNotIn(secret, text)
        self.assertIn("SESSDATA=<redacted>", text)

    def test_error_paths_are_scrubbed_as_a_backstop(self):
        routes = dict(GEN)
        routes["/x/passport-login/web/qrcode/poll"] = [({"code": 0, "data": {"code": 0, "url": f"https://x/?SESSDATA={SESS}"}}, [])]
        _, _, err, _ = run(["login", "--out", ".tmp-never.txt"], routes)
        self.assertNotIn(SESS, err)
        Path(".tmp-never.txt").unlink(missing_ok=True)


class TestStatusAndLogout(unittest.TestCase):
    def setUp(self):
        self.store = Path(".tmp-status.txt")
        self.store.write_text(f"# note\nSESSDATA={SESS}\nbili_jct={JCT}\nDedeUserID=111\n", encoding="utf-8")

    def tearDown(self):
        self.store.unlink(missing_ok=True)

    def test_status_reports_login_without_printing_the_cookie(self):
        code, out, err, net = run(["status", "--cookie-file", str(self.store)], dict(NAV_OK))
        self.assertEqual(code, bl.EXIT_OK)
        self.assertIn("mid 111", out)
        self.assertNotIn(SESS, out + err)

    def test_status_sends_the_cookie_header_it_read_from_disk(self):
        seen = {}

        def opener(request, timeout=None):
            seen["cookie"] = request.get_header("Cookie")
            return Resp(NAV_OK["/x/web-interface/nav"])

        code = bl.main(["status", "--cookie-file", str(self.store)], net=bl.Transport(opener=opener))
        self.assertEqual(code, bl.EXIT_OK)
        self.assertIn(f"SESSDATA={SESS}", seen["cookie"])

    def test_logout_requires_the_csrf_cookies_and_refuses_without_a_request(self):
        bare = Path(".tmp-bare.txt")
        bare.write_text("SESSDATA=x\n", encoding="utf-8")
        try:
            code, _, err, net = run(["logout", "--cookie-file", str(bare)], {})
            self.assertEqual(code, bl.EXIT_USAGE)
            self.assertIn("bili_jct", err)
            self.assertEqual(net.seen, [])
        finally:
            bare.unlink(missing_ok=True)

    def test_logout_posts_the_session_end_and_does_not_delete_the_file_for_me(self):
        routes = {"/x/passport-login/web/exit": {"code": 0, "data": {}}}
        code, out, _, net = run(["logout", "--cookie-file", str(self.store)], routes)
        self.assertEqual(code, bl.EXIT_OK)
        self.assertIn("delete it yourself", out)
        self.assertTrue(self.store.exists(), "silently deleting a user file is not this tool's call")


class TestContractsMatchTheDocs(unittest.TestCase):
    SKILL = (Path(__file__).resolve().parents[1] / "assets" / "bili-login" / "SKILL.md").read_text(encoding="utf-8")

    def test_frontmatter_name_matches_the_directory(self):
        self.assertEqual(re.search(r"^name:\s*(\S+)", self.SKILL, re.M).group(1), "bili-login")

    def test_every_documented_command_parses(self):
        blocks = re.findall(r"```sh\n(.*?)```", self.SKILL, re.S)
        lines = [line.strip() for block in blocks for line in block.splitlines() if "bili_login.py" in line]
        self.assertEqual(len(lines), 3, f"expected three examples, found {lines}")
        for line in lines:
            tokens = [t for t in line.split() if not t.startswith("<")]
            argv = tokens[next(i for i, t in enumerate(tokens) if t.endswith("bili_login.py")) + 1:]
            try:
                bl.build_parser().parse_args(argv)
            except SystemExit as exc:
                self.fail(f"SKILL.md example failed to parse: {line!r} ({exc})")

    def test_the_exit_code_table_matches_the_constants(self):
        declared = {int(num) for num, _ in re.findall(r"^\|\s*(\d+)\s*\|\s*(.+?)\|$", self.SKILL, re.M)}
        returned = {value for name, value in vars(bl).items() if name.startswith("EXIT_")}
        self.assertTrue(declared)
        self.assertFalse(returned - declared, f"undocumented exit codes: {sorted(returned - declared)}")

    def test_the_poll_codes_are_the_documented_set(self):
        self.assertEqual({bl.POLL_OK, bl.POLL_EXPIRED, bl.POLL_SCANNED_WAITING, bl.POLL_NOT_SCANNED},
                         {0, 86038, 86090, 86101})

    def test_it_never_invents_undocumented_endpoints(self):
        source = (Path(__file__).resolve().parents[1] / "assets" / "bili-login" / "scripts" / "bili_login.py").read_text(encoding="utf-8")
        for forbidden in ("/qrcode/getLoginUrl", "/qrcode/getLoginInfo", "app.qrcode", "passport-tv-login"):
            self.assertNotIn(forbidden, source, f"{forbidden} is legacy, dead or a different product surface")

    def test_cookie_renewal_is_declared_unimplemented_rather_than_half_done(self):
        source = (Path(__file__).resolve().parents[1] / "assets" / "bili-login" / "scripts" / "bili_login.py").read_text(encoding="utf-8")
        self.assertNotIn("cookie/refresh", source)
        self.assertIn("not implemented", self.SKILL)



class CookieFileShapes(unittest.TestCase):
    """The parser must accept what people paste, and say which key it missed when it does not."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bili-cookie-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, text: str) -> str:
        path = os.path.join(self.tmp, "cookies.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_header_one_line(self):
        path = self._write("buvid3=ABC; SESSDATA=5cc6%2Cx%2Cy; bili_jct=deadbeef; DedeUserID=12345; sid=abc\n")
        jar = bl.read_store(path)
        self.assertEqual(jar["SESSDATA"], "5cc6%2Cx%2Cy")
        self.assertEqual(jar["bili_jct"], "deadbeef")
        self.assertEqual(jar["DedeUserID"], "12345")
        self.assertEqual(jar["buvid3"], "ABC")

    def test_store_one_pair_per_line(self):
        path = self._write("SESSDATA=aaa\nbili_jct=bbb\nDedeUserID=123\n# a comment\n")
        jar = bl.read_store(path)
        self.assertEqual({"SESSDATA", "bili_jct", "DedeUserID"} - set(jar), set())

    def test_mixed_lines_and_bom(self):
        path = self._write("\ufeffSESSDATA=aaa; bili_jct=bbb\nDedeUserID=123\n")
        jar = bl.read_store(path)
        self.assertEqual(jar["SESSDATA"], "aaa")
        self.assertEqual(jar["DedeUserID"], "123")

    def test_base64_values_keep_equals_and_slashes(self):
        path = self._write("SESSDATA=aaa\nbili_ticket=eyJhbGciOiJIUzI1NiJ9.abc/def==; bili_jct=bbb\n")
        jar = bl.read_store(path)
        self.assertEqual(jar["bili_ticket"], "eyJhbGciOiJIUzI1NiJ9.abc/def==")

    def test_unrecognised_file_names_the_keys_it_needed(self):
        path = self._write("foo=1; bar=2\n")
        with self.assertRaises(bl.LoginError) as caught:
            bl.read_store(path)
        self.assertIn("SESSDATA", str(caught.exception))

    def test_partial_file_names_the_missing_cookie(self):
        path = self._write("buvid3=ABC; sid=xyz\n")
        with self.assertRaises(bl.LoginError) as caught:
            bl.read_store(path)
        self.assertIn("none of them is SESSDATA", str(caught.exception))

    def test_device_cookies_reach_the_wire(self):
        jar = bl.read_store(self._write("SESSDATA=aaa; bili_jct=bbb; DedeUserID=123; buvid3=XYZ\n"))
        header = bl.cookie_header(jar)
        self.assertIn("buvid3=XYZ", header)

if __name__ == "__main__":
    unittest.main(verbosity=2)
