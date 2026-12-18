#!/usr/bin/env python3
"""Scan-to-log-in helper: obtain a Bilibili QR code, poll it, save the resulting cookies to a file.

    bili_login.py login  [--out bili-cookies.txt] [--timeout 180]
    bili_login.py status --cookie-file bili-cookies.txt
    bili_login.py logout --cookie-file bili-cookies.txt

Why this exists: every read and write feature in this bundle needs cookies, and obtaining them is the step
people get wrong - usually by pasting a live cookie into a chat, a shell history or a bug report. This takes
them from the platform's own documented scan-login flow and writes them to a file, never to the console.

Endpoints, status codes and cookie names are transcribed from `docs/api-notes-login.md`, which cites
`pskdje/bilibili-API-collect@master` → `docs/login/login_action/QR.md`. **No call to passport.bilibili.com
has ever been made from this repository**: there is no account here. The offline suite pins the client's
handling of the documented contract; the live flow is unverified.

Security properties, each pinned by a test:
  * cookie values and the success `data.url` (which carries SESSDATA and bili_jct as query parameters) are
    never printed, including inside error text;
  * cookies are read from `Set-Cookie` headers, because the JSON body does not contain them - parsing only
    the body yields a "successful login" holding nothing;
  * an expired QR code is reported, not silently re-issued: scanning is a human decision;
  * the poll deadline matches the documented 180-second key lifetime, and never sends more than one request
    per interval with a capped backoff.

Exit codes: 0 ok · 2 usage · 3 transport · 4 timeout or expired · 5 refused by the platform ·
6 confirmed but unusable / login could not be verified · 7 unexpected.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PASSPORT = "https://passport.bilibili.com"
API = "https://api.bilibili.com"
QR_GENERATE = "/x/passport-login/web/qrcode/generate"
QR_POLL = "/x/passport-login/web/qrcode/poll"
NAV = "/x/web-interface/nav"
LOGOUT = "/x/passport-login/web/exit"

# data.code values of the poll endpoint (QR.md:116). The envelope code stays 0 for all of them, which is the
# trap this client must not fall into: checking only the envelope would report success on an unscanned code.
POLL_OK = 0
POLL_EXPIRED = 86038
POLL_SCANNED_WAITING = 86090
POLL_NOT_SCANNED = 86101
POLL_LABEL = {
    POLL_OK: "confirmed",
    POLL_EXPIRED: "QR code expired",
    POLL_SCANNED_WAITING: "scanned; waiting for confirmation on the phone",
    POLL_NOT_SCANNED: "not scanned yet",
}

COOKIE_NAMES = ("SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5", "sid")
# Device-fingerprint cookies the platform expects alongside a logged-in session. bili-read keeps every pair;
# bili-login used to keep only five names, so the same pasted file behaved differently depending on which
# skill read it - and a session with no buvid is answered worse by risk control.
DEVICE_NAMES = ("buvid3", "buvid4", "buvid_fp", "bili_ticket", "bili_ticket_expires", "b_nut", "_uuid")
STORE_NAMES = COOKIE_NAMES + tuple(name for name in DEVICE_NAMES if name not in COOKIE_NAMES)
REQUIRED_COOKIES = ("SESSDATA", "bili_jct", "DedeUserID")
RISK_POLL_CODES = {-101, -111, -352, -412}

EXIT_OK, EXIT_USAGE, EXIT_REQUEST, EXIT_TIMEOUT, EXIT_RISK, EXIT_UNVERIFIED, EXIT_UNEXPECTED = 0, 2, 3, 4, 5, 6, 7

# A redirected stdout is block-buffered, so the QR URL sat inside the process while the caller waited for
# output that never came: the login helper looked hung and was unusable through a pipe. Line buffering fixes
# every print at once, which is better than scattering flush=True and forgetting one.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):  # pragma: no cover - a stream without reconfigure
        pass

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0.0.0 Safari/537.36")


class LoginError(Exception):
    def __init__(self, message: str, exit_code: int = EXIT_REQUEST) -> None:
        super().__init__(message)
        self.exit_code = exit_code


# A name-only replacement leaves the value standing on its own: "?SESSDATA=<redacted><value>" was the actual
# output of the first version of scrub(), which is a credential leak dressed up as a fix. Match the pair.
_SECRET_PAIR = re.compile(
    "(?P<name>SESSDATA|bili_jct|DedeUserID__ckMd5|DedeUserID|sid|access_key|refresh_token|qrcode_key)"
    "(?P<sep>=|%3D)"
    r"(?P<value>[^;&,'\"<>\s]*)"
)

# Values handed to the client this run, so a bare cookie in a message (with no NAME= prefix) is still caught.
_SEEN_SECRETS: list[str] = []


def remember_secret(value) -> None:
    text = str(value or "")
    if len(text) >= 8:
        _SEEN_SECRETS.append(text)
        del _SEEN_SECRETS[:-12]


def scrub(text) -> str:
    """Remove credential material from anything destined for a terminal."""
    out = str(text)
    for secret in _SEEN_SECRETS:
        out = out.replace(secret, "<redacted>")
    return _SECRET_PAIR.sub(lambda match: f"{match.group('name')}{match.group('sep')}<redacted>", out)


def parse_set_cookie(headers) -> dict:
    """Read our cookies out of Set-Cookie response headers.

    The documented success response carries the credentials only in these headers.
    """
    jar: dict[str, str] = {}
    lines: list[str] = []
    get_all = getattr(headers, "get_all", None)
    if callable(get_all):
        lines = [str(item) for item in (get_all("Set-Cookie") or get_all("set-cookie") or [])]
    elif isinstance(headers, dict):
        value = headers.get("Set-Cookie") or headers.get("set-cookie") or []
        lines = [str(item) for item in (value if isinstance(value, list) else [value])]
    for line in lines:
        name, _, rest = line.partition("=")
        value, _, attributes = rest.partition(";")
        name, value = name.strip(), value.strip()
        if name in COOKIE_NAMES and value:
            jar[name] = value
            for attribute in attributes.split(";"):
                key, _, extra = attribute.strip().partition("=")
                if key.lower() == "expires":
                    jar["_expires_" + name] = extra.strip()
    return jar


class Transport:
    """GET/POST with the headers the docs ask for; returns (payload, headers)."""

    def __init__(self, opener=None) -> None:
        self.opener = opener or urllib.request.urlopen

    @staticmethod
    def _path(url: str) -> str:
        # host+path only: the poll response's data.url embeds live cookies in its query string
        parts = urllib.parse.urlsplit(url)
        return f"{parts.netloc}{parts.path}"

    def request(self, url: str, method: str = "GET", data: dict | None = None, headers: dict | None = None):
        body = urllib.parse.urlencode(data).encode("utf-8") if data is not None else None
        merged = {"User-Agent": USER_AGENT, "Accept": "application/json",
                  "Referer": f"{PASSPORT}/", **(headers or {})}
        request = urllib.request.Request(url, data=body, method=method, headers=merged)
        try:
            response = self.opener(request, timeout=20)
        except urllib.error.HTTPError as exc:
            raise LoginError(f"{self._path(url)}: http {exc.code}", EXIT_REQUEST) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LoginError(f"{self._path(url)}: transport failure ({getattr(exc, 'reason', exc)})", EXIT_REQUEST) from exc
        text = response.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(text)
        except ValueError as exc:
            raise LoginError(f"{self._path(url)}: response was not JSON", EXIT_REQUEST) from exc
        return payload, getattr(response, "headers", {})


def request_qr(net: Transport) -> tuple[str, str]:
    payload, _ = net.request(f"{PASSPORT}{QR_GENERATE}")
    if payload.get("code") != 0:
        raise LoginError(f"could not obtain a QR code (code {payload.get('code')})", EXIT_REQUEST)
    data = payload.get("data") or {}
    url, key = str(data.get("url") or ""), str(data.get("qrcode_key") or "")
    if not url or len(key) < 16:
        raise LoginError("the QR response carried no usable url/qrcode_key", EXIT_REQUEST)
    return url, key


def poll_once(net: Transport, key: str) -> tuple[int, dict, dict]:
    payload, headers = net.request(f"{PASSPORT}{QR_POLL}?{urllib.parse.urlencode({'qrcode_key': key})}")
    data = payload.get("data") or {}
    code = data.get("code", payload.get("code"))
    try:
        return int(code), data, headers
    except (TypeError, ValueError):
        raise LoginError("the poll response had a non-numeric status code", EXIT_REQUEST)


def write_store(path: str, jar: dict, refresh_token: str) -> None:
    """Persist the cookie jar to a file. Values go to disk, never to stdout."""
    lines = ["# Bilibili cookie store written by bili_login.py.",
             "# Treat this file as a password: it grants the account, not just the data.",
             "# Do not paste its contents into a chat, an issue, or a screenshot."]
    for name in COOKIE_NAMES:
        if jar.get(name):
            lines.append(f"{name}={jar[name]}")
    try:
        existed = os.path.exists(path)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        if not existed:
            # 0600 is the intent; Windows ignores the mode bits, so the note below is what actually warns.
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError as exc:
        raise LoginError(f"could not write {path!r}: {exc.strerror or exc}", EXIT_USAGE) from exc
    if refresh_token:
        side = path + ".refresh"
        try:
            with open(side, "w", encoding="utf-8") as handle:
                handle.write(refresh_token + "\n")
            os.chmod(side, stat.S_IRUSR | stat.S_IWUSR)
        except OSError as exc:
            print(f"note: the refresh token could not be stored ({exc.strerror or exc}); cookie renewal will not work", file=sys.stderr)
    if os.name == "nt":
        print(f"note: file permissions on Windows do not restrict this file; keep it out of synced folders and repos ({path})")


def read_store(path: str) -> dict:
    """Read a cookie file in either shape people actually have.

    Two formats show up in practice and the old parser understood only one:
      - the store this tool writes: one `name=value` pair per line
      - a Cookie header pasted out of a browser's dev tools: one line, pairs separated by `; `

    A pasted header used to parse as a single pair whose value swallowed the rest of the line, so SESSDATA
    never entered the jar and `status` printed "the platform reports this session is not logged in" about a
    bug in our own reader. Verified against the live platform with the same string: parsed correctly it
    answers isLogin true; and nav returns 412 Precondition Failed with no User-Agent at all. So the old
    message was wrong twice over.
    """
    try:
        with open(path, encoding="utf-8-sig") as handle:
            raw = handle.read()
    except OSError as exc:
        raise LoginError(f"cookie file {path!r} could not be read: {exc.strerror or exc}", EXIT_USAGE) from exc
    jar: dict[str, str] = {}
    other = 0
    for chunk in re.split(r"[\r\n;]+", raw):
        chunk = chunk.strip()
        if not chunk or chunk.startswith("#") or "=" not in chunk:
            continue
        name, _, value = chunk.partition("=")
        name = name.strip()
        if name in STORE_NAMES:
            jar[name] = value.strip()
        else:
            other += 1
    if not jar:
        raise LoginError(
            f"cookie file {path!r} holds none of the names this tool needs "
            f"({', '.join(sorted(STORE_NAMES))}); {other} other name(s) were present",
            EXIT_USAGE,
        )
    if "SESSDATA" not in jar:
        raise LoginError(
            f"cookie file {path!r} parsed {len(jar)} cookie(s) but none of them is SESSDATA, which is what "
            "authenticates; check that you copied the whole header",
            EXIT_USAGE,
        )
    return jar


def cookie_header(jar: dict) -> str:
    # auth cookies first, device cookies after: the order matches a browser and keeps the
    # security-critical values easy to spot in a debug capture
    return "; ".join(f"{name}={jar[name]}" for name in STORE_NAMES if jar.get(name))


def verify_login(store: str, net: Transport) -> int:
    """Confirm the saved file actually authenticates, rather than trusting the poll's code 0."""
    jar = read_store(store)
    payload, _ = net.request(f"{API}{NAV}", headers={"Cookie": cookie_header(jar)})
    data = payload.get("data") or {}
    if not data.get("isLogin"):
        print("login could not be confirmed: the platform reports this session is not logged in", file=sys.stderr)
        return EXIT_UNVERIFIED
    # mid is an identifier, not a secret: it is the one thing worth echoing so the operator knows who got in.
    print(f"logged in as mid {data.get('mid', '?')} (uname not printed)")
    return EXIT_OK


def cmd_login(args, net: Transport, clock=time.monotonic, sleeper=time.sleep) -> int:
    url, key = request_qr(net)
    print("scan this with the Bilibili mobile app (this key is good for 180 s):")
    print(scrub(url))
    print("\nwaiting for the scan...")
    deadline = clock() + float(args.timeout)
    delay = 2.0
    shown: set[int] = set()
    while clock() < deadline:
        code, data, headers = poll_once(net, key)
        if code == POLL_OK:
            jar = parse_set_cookie(headers)
            for name in STORE_NAMES:
                if jar.get(name):
                    remember_secret(jar[name])
            refresh = str(data.get("refresh_token") or "")
            if refresh:
                remember_secret(refresh)
            missing = [name for name in REQUIRED_COOKIES if not jar.get(name)]
            if missing:
                print(f"the platform confirmed the scan but sent no {', '.join(missing)} cookie; nothing was saved",
                      file=sys.stderr)
                return EXIT_UNVERIFIED
            write_store(args.out, jar, refresh)
            print(f"stored {', '.join(name for name in COOKIE_NAMES if jar.get(name))} in {args.out}")
            verdict = verify_login(args.out, net)
            if verdict != EXIT_OK:
                # A store that does not authenticate is worse than no store: it looks like a working session
                # and will be retried by every other skill. Remove it and say so.
                for orphan in (args.out, args.out + ".refresh"):
                    try:
                        os.unlink(orphan)
                    except OSError:
                        pass
                print(f"the saved session failed verification, so {args.out} was removed", file=sys.stderr)
            return verdict
        if code in RISK_POLL_CODES:
            print(f"the platform refused the poll (code {code}); not retrying", file=sys.stderr)
            return EXIT_RISK
        if code == POLL_EXPIRED:
            # No silent re-issue: leaving a fresh auth surface open unattended is exactly what a login helper
            # must not do.
            print("the QR code expired with no scan. Run the command again when you are ready to scan.", file=sys.stderr)
            return EXIT_TIMEOUT
        if code not in shown:
            print(f"  {POLL_LABEL.get(code, f'status {code}')}")
            shown.add(code)
        delay = min(8.0, delay * 1.25)
        sleeper(delay)
    print(f"no confirmation within {args.timeout} s; the documented key lifetime is 180 s", file=sys.stderr)
    return EXIT_TIMEOUT


def cmd_status(args, net: Transport) -> int:
    return verify_login(args.cookie_file, net)


def cmd_logout(args, net: Transport) -> int:
    jar = read_store(args.cookie_file)
    if not jar.get("bili_jct") or not jar.get("DedeUserID"):
        raise LoginError("logout needs bili_jct and DedeUserID from the cookie file", EXIT_USAGE)
    payload, _ = net.request(f"{PASSPORT}{LOGOUT}", method="POST",
                             data={"csrf": jar["bili_jct"], "biliCSRF": jar["bili_jct"]},
                             headers={"Cookie": cookie_header(jar)})
    if payload.get("code") != 0:
        print(f"the platform did not accept the logout (code {payload.get('code')})", file=sys.stderr)
        return EXIT_RISK
    print("logged out server-side. The local cookie file is now dead; delete it yourself if you want it gone.")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bili_login.py", description="Bilibili scan-login helper; cookies go to a file, never to the console.")
    sub = parser.add_subparsers(dest="command", required=True)
    login = sub.add_parser("login", help="fetch a QR code, poll until confirmed, store the cookies")
    login.add_argument("--out", default="bili-cookies.txt", help="where to write the cookie store")
    login.add_argument("--timeout", type=float, default=180.0, help="seconds to wait for a scan (docs: the key lasts 180 s)")
    status = sub.add_parser("status", help="check whether a stored cookie file still authenticates")
    status.add_argument("--cookie-file", required=True)
    logout = sub.add_parser("logout", help="end the server-side session for a stored cookie file")
    logout.add_argument("--cookie-file", required=True)
    return parser


def main(argv: list, net: Transport | None = None, clock=time.monotonic, sleeper=time.sleep) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    transport = net or Transport()
    try:
        if args.command == "login":
            if os.path.exists(args.out):
                print(f"refusing to overwrite an existing store: {args.out}\n"
                      f"                    delete it or pass --out a different path", file=sys.stderr)
                return EXIT_USAGE
            return cmd_login(args, transport, clock, sleeper)
        if args.command == "status":
            return cmd_status(args, transport)
        if args.command == "logout":
            return cmd_logout(args, transport)
        parser.print_help()
        return EXIT_USAGE
    except LoginError as exc:
        # scrub as a backstop: an exception message built from a response could otherwise carry a cookie
        print(f"error: {scrub(exc)}", file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as exc:  # noqa: BLE001 - never print a bare traceback that might hold cookie material
        if os.environ.get("BILI_DEBUG"):
            raise
        print(f"unexpected error ({type(exc).__name__}): {scrub(exc)}", file=sys.stderr)
        raise SystemExit(EXIT_UNEXPECTED)
