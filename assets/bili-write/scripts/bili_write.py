#!/usr/bin/env python3
"""Write operations against Bilibili's web endpoints. **Dry-run unless you pass --yes.**

    bili_write.py comment   --bvid BV... --message "text"
    bili_write.py reply     --bvid BV... --rpid 123 --message "text"
    bili_write.py like      --bvid BV... [--undo]
    bili_write.py like-comment --bvid BV... --rpid 123 [--undo]
    bili_write.py coin      --bvid BV... [--multiply 2] [--like]
    bili_write.py fav       --bvid BV... [--folder mlid] | --list-folders
    bili_write.py dynamic   --message "text"
    bili_write.py dm        --to MID --message "text"
    bili_write.py sign      --text "new signature"

Every parameter name, endpoint and error code here is transcribed from
`docs/api-notes.md`, which in turn cites `pskdje/bilibili-API-collect@master` (a snapshot of the
upstream documentation taken down in 2026-01). The comment, favourites and read-back paths were exercised
against the live site on 2026-12-20 with the operator's own account; dm, sign and coin remain
transcription-only.

Exit codes (also the contract in SKILL.md):
    0 success, or a successful dry run
    2 usage or configuration error; no request was sent
    3 request transport failure
    4 a cookie was required and one needed field was missing
    5 the platform asked for a captcha; stop and use a browser
    6 accepted but not visible on read-back
    7 unexpected internal error (set BILI_DEBUG=1 for a traceback)
    8 risk control (-352 / -412 / -509 / -799); the run is aborted, not retried
   10 the operation refused for a documented business reason (already coined, own video, too fast)

Standard library only. Cookie values, csrf tokens and msg_key are never printed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

EXIT_OK, EXIT_USAGE, EXIT_REQUEST, EXIT_COOKIE, EXIT_CAPTCHA = 0, 2, 3, 4, 5
EXIT_UNVERIFIED, EXIT_UNEXPECTED, EXIT_RISK, EXIT_REFUSED = 6, 7, 8, 10

API = "https://api.bilibili.com"
VC_API = "https://api.vc.bilibili.com"

# Endpoints, each as (host, path) — see docs/api-notes.md sections 1-9.
COMMENT_ADD = ("/x/v2/reply/add", "comment")
COMMENT_LIKE = ("/x/v2/reply/action", "like-comment")
COMMENT_DEL = ("/x/v2/reply/del", "del-comment")
VIDEO_LIKE = ("/x/web-interface/archive/like", "like")
COIN_ADD = ("/x/web-interface/coin/add", "coin")
FAV_DEAL = ("/x/v3/fav/resource/deal", "fav")
FAV_FOLDERS = ("/x/v3/fav/folder/created/list-all", "list-folders")
FAVED_CHECK = ("/x/v2/fav/video/favoured", "favoured")
COINS_CHECK = ("/x/web-interface/archive/coins", "coins")
DYNAMIC_CREATE = ("/dynamic_svr/v1/dynamic_svr/create", "dynamic")
DYNAMIC_REMOVE = ("/dynamic_svr/v1/dynamic_svr/rm_dynamic", "del-dynamic")
DM_SEND = ("/web_im/v1/web_im/send_msg", "dm")
SIGN_UPDATE = ("/x/member/web/sign/update", "sign")
ACCOUNT_READ = ("/x/member/web/account", "account")
REPLY_READ = ("/x/v2/reply/main", "replies")
SPACE_FEED = ("/x/polymer/web-dynamic/v1/feed/space", "space-feed")

# Documented risk-control codes: one of these ends the whole run (api-notes.md §Risk controls 3).
RISK_CODES = {-352: "risk control (may require a voucher that only redeems once)",
              -412: "request blocked (IP/fingerprint flagged)",
              -509: "rate limited",
              -799: "too many requests"}
CAPTCHA_CODES = {12015: "captcha required for this comment"}
CREDIT_CODES = {-101: "not logged in (cookie rejected)", -102: "account banned",
                -111: "csrf (bili_jct) missing or wrong"}
# Comment-state codes around x/v2/reply/del (api-notes.md §3 and the community action.md): naming them
# keeps "the server said no" from being reported as a bare integer.
COMMENT_STATE_CODES = {-403: "not your comment, and not a thread you moderate",
                       -404: "no such comment",
                       12002: "comments closed on this item",
                       12006: "no such comment",
                       12009: "bad comment-area type",
                       12022: "already deleted"}
# api-notes.md §Delete/drafts/like: the legacy rm_dynamic codes.
DYNAMIC_STATE_CODES = {4101001: "parameter error",
                       4101144: "you can only delete your own dynamic",
                       500404: "already deleted",
                       500406: "that dynamic is not yours"}

MIN_INTERVALS = {"comment": 30.0, "reply": 30.0, "dynamic": 20.0, "dm": 10.0,
                 "like": 3.0, "like-comment": 3.0, "coin": 3.0, "fav": 3.0, "sign": 10.0,
                 # No documented floor for del. Chosen to match the comment family it operates on, and
                 # labelled as a choice rather than a citation.
                 "del-comment": 10.0, "del-dynamic": 10.0}

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0.0.0 Safari/537.36")
SECRET_KEYS = ("csrf", "csrf_token", "bili_jct", "SESSDATA", "access_key", "msg_key", "v_voucher",
               "gaia_vtoken", "w_rid", "wts")

# WBI mixin table, same 64 entries bili-read ships (bilibili-API-collect docs/misc/sign/wbi.md).
# Duplicated on purpose: each asset stays copy-runnable on its own, no import across assets.
MIXIN_KEY_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]


def sign_params(params: dict, mixin: str, wts: int) -> dict:
    """Deterministic half of the WBI scheme: sorted, filtered, percent-encoded, then md5.
    Same function bili-read ships; pinned against its output by a cross-check in the suite."""
    payload = dict(params)
    payload["wts"] = wts
    clean = {key: value for key, value in payload.items() if key != "rid"}
    clean = {key: re.sub(r"[!'()*]", "", str(value)) for key, value in clean.items()}
    text = urllib.parse.urlencode(dict(sorted(clean.items())), quote_via=urllib.parse.quote)
    payload["w_rid"] = hashlib.md5((text + mixin).encode("utf-8")).hexdigest()
    return payload


class WriteError(Exception):
    def __init__(self, message: str, exit_code: int = EXIT_REQUEST) -> None:
        super().__init__(message)
        self.exit_code = exit_code


class Abort(RuntimeError):
    """Raised once a risk code is seen; the caller must not continue the run."""


def load_cookie(path: str) -> dict:
    """Read a Netscape-ish or `k=v; k=v` cookie file. Values are returned, never printed."""
    try:
        with open(path, encoding="utf-8-sig") as handle:
            raw = handle.read()
    except OSError as exc:
        raise WriteError(f"cookie file {path!r} could not be read: {exc.strerror or exc}", EXIT_COOKIE) from exc
    jar: dict[str, str] = {}
    for chunk in raw.replace("\n", ";").split(";"):
        chunk = chunk.strip()
        if not chunk or chunk.startswith("#") or "=" not in chunk:
            continue
        name, _, value = chunk.partition("=")
        name, value = name.strip(), value.strip()
        # a curl-style `# Netscape HTTP Cookie File` row: domain \t flag \t path \t secure \t expiry \t name \t value
        if "\t" in chunk:
            fields = chunk.split("\t")
            if len(fields) >= 7:
                name, value = fields[5].strip(), fields[6].strip()
        if name and value:
            jar[name] = value
    return jar


def scrub(body: dict) -> dict:
    """A printable copy of a request body: names kept, secret values replaced."""
    out = {}
    for key, value in body.items():
        out[key] = "<redacted>" if any(token in key.lower() for token in SECRET_KEYS) else value
    return out


class Gate:
    """One shared pacing gate: per-operation minimum spacing plus a host token bucket.

    The clock is injectable. Without that, every timing assertion in the suite is at the mercy of the
    monotonic clock's resolution: the gate asks for `floor - gap`, so with a nonzero gap the requested sleep
    is always slightly below the floor, and `sleep >= 20` becomes a coin flip that passed on one machine and
    failed on another.
    """

    def __init__(self, sleeper=time.sleep, override: float | None = None, clock=time.monotonic) -> None:
        self.sleeper = sleeper
        self.override = override
        self.clock = clock
        self.last: dict[str, float] = {}
        self.host_last: dict[str, float] = {}

    def wait(self, operation: str, host: str) -> float:
        floor = self.override if self.override is not None else MIN_INTERVALS.get(operation, 2.0)
        now = self.clock()
        gap = now - max(self.last.get(operation, 0.0), self.host_last.get(host, 0.0))
        delay = max(0.0, floor - gap)
        if delay:
            self.sleeper(delay)
        # Record the slot we reserved, not the instant we woke up: using the wake time lets a slightly short
        # sleep silently shift the next interval instead of enforcing the documented floor.
        stamp = now + delay
        self.last[operation] = stamp
        self.host_last[host] = stamp
        return delay


class Client:
    """Form POST / GET with cookies, Referer and a browser UA; classifies Bilibili's codes."""

    def __init__(self, cookie: dict, gate: Gate, opener=None, clock=time.monotonic) -> None:
        self.cookie = cookie
        self.gate = gate
        self.opener = opener or urllib.request.urlopen
        self.clock = clock
        self.aborted: str | None = None
        self._wbi_keys: tuple[str, str] | None = None

    def _headers(self, base: str, referer: str | None) -> dict:
        pairs = "; ".join(f"{k}={v}" for k, v in self.cookie.items())
        headers = {"User-Agent": USER_AGENT, "Cookie": pairs, "Accept": "application/json"}
        headers["Referer"] = referer or f"{base}/"
        return headers

    def post(self, base: str, path: str, body: dict, operation: str, referer: str | None = None) -> dict:
        if self.aborted:
            raise Abort(f"run stopped after an earlier risk-control response ({self.aborted}); {path} was not attempted")
        delay = self.gate.wait(operation, urllib.parse.urlparse(base).netloc)
        data = urllib.parse.urlencode(body).encode("utf-8")
        request = urllib.request.Request(base + path, data=data, headers=self._headers(base, referer), method="POST")
        return self._send(request, path, delay)

    def get(self, base: str, path: str, params: dict, operation: str) -> dict:
        if self.aborted:
            raise Abort(f"run stopped after an earlier risk-control response ({self.aborted}); {path} was not attempted")
        self.gate.wait(operation, urllib.parse.urlparse(base).netloc)
        url = f"{base}{path}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(url, headers=self._headers(base, None), method="GET")
        return self._send(request, path, 0.0)

    def wbi_keys(self) -> tuple[str, str]:
        if self._wbi_keys is None:
            # nav answers -101 for an anonymous caller but still publishes the rotating keys.
            payload = self.get(API, "/x/web-interface/nav", {}, "wbi-keys")
            image = (payload.get("data") or {}).get("wbi_img") or {}
            keys = (image.get("img_url", "").rsplit("/", 1)[-1].split(".", 1)[0],
                    image.get("sub_url", "").rsplit("/", 1)[-1].split(".", 1)[0])
            if not all(keys):
                raise WriteError("nav carried no wbi_img URLs; the rotating keys could not be derived",
                                 EXIT_REQUEST)
            self._wbi_keys = keys
        return self._wbi_keys

    def signed(self, params: dict) -> dict:
        """Append wts and w_rid per the WBI scheme. Keys rotate, so fetch once per run."""
        img_key, sub_key = self.wbi_keys()
        raw = img_key + sub_key
        if len(raw) < max(MIXIN_KEY_TAB) + 1:
            raise WriteError(f"WBI keys too short ({len(raw)} chars); cannot build a mixin key", EXIT_REQUEST)
        mixin = "".join(raw[index] for index in MIXIN_KEY_TAB)[:32]
        return sign_params(params, mixin, wts=int(time.time()))

    def _send(self, request, path: str, waited: float) -> dict:
        try:
            response = self.opener(request, timeout=20)
            payload = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            raise WriteError(f"{path}: http {exc.code}", EXIT_REQUEST) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise WriteError(f"{path}: transport failure ({reason})", EXIT_REQUEST) from exc
        try:
            body = json.loads(payload)
        except ValueError as exc:
            raise WriteError(f"{path}: response was not JSON", EXIT_REQUEST) from exc
        code = body.get("code")
        if waited:
            print(f"(waited {waited:.1f}s before this request: documented pacing for this endpoint)")
        if code in RISK_CODES:
            self.aborted = f"code {code}"
            raise WriteError(f"{path}: {RISK_CODES[code]}; aborting the run rather than retrying", EXIT_RISK)
        # A rejected WBI signature comes back as code 0 plus a v_voucher challenge, not an error
        # code (bili-read learned this the hard way). Reading it as success is how a block gets
        # misreported as an empty result.
        data = body.get("data")
        voucher = body.get("v_voucher") or (data.get("v_voucher") if isinstance(data, dict) else None)
        if voucher:
            self.aborted = "v_voucher challenge"
            raise WriteError(f"{path}: code 0 with a v_voucher challenge - the signature was rejected "
                             "or a device fingerprint is expected; treating it as risk control", EXIT_RISK)
        if code in CAPTCHA_CODES or (isinstance(body.get("data"), dict) and body["data"].get("need_captcha")):
            raise WriteError(f"{path}: captcha required - finish this in a browser; this tool will not solve it", EXIT_CAPTCHA)
        if code in CREDIT_CODES:
            raise WriteError(f"{path}: {CREDIT_CODES[code]}", EXIT_COOKIE if code == -101 else EXIT_REFUSED)
        if code != 0:
            detail = (COMMENT_STATE_CODES.get(code) or DYNAMIC_STATE_CODES.get(code)
                      or body.get("message") or "no message")
            raise WriteError(f"{path}: refused with code {code} ({detail})", EXIT_REFUSED)
        return body


def need_csrf(cookie: dict) -> str:
    token = cookie.get("bili_jct") or ""
    if not token:
        raise WriteError("cookie file has no bili_jct, which every write endpoint needs as csrf", EXIT_COOKIE)
    return token


def cookie_field(cookie: dict, name: str, sending: bool) -> str:
    """A cookie value, required only when actually sending.

    Credential strictness belongs to the send path. Refusing a dry run means an operator cannot preview
    what a command would do - or see which field they are missing - until they have already handed over
    an account, which is the wrong order.
    """
    value = cookie.get(name) or ""
    if not value and sending:
        raise WriteError(f"cookie file has no {name}; this endpoint needs it to send", EXIT_COOKIE)
    return value or f"<{name} not set>"


def need_sessdata(cookie: dict) -> None:
    if not cookie.get("SESSDATA"):
        raise WriteError("cookie file has no SESSDATA; these endpoints authenticate with the session cookie", EXIT_COOKIE)


def resolve_bvid(client: Client, args, do_send: bool = True):
    """`reply/add` wants an avid, not a bvid: get it from the public view endpoint.

    With do_send=False it returns a placeholder instead: resolving would make a dry run hit the network, and
    the contract (asserted in the suite and stated in SKILL.md) is that a dry run sends nothing at all.
    """
    if not do_send:
        return "<aid resolved from the bvid at send time>"
    if getattr(args, "aid", None):
        return int(args.aid)
    body = client.get(API, "/x/web-interface/view", {"bvid": args.bvid}, "resolve")
    data = body.get("data") or {}
    if not data.get("aid"):
        raise WriteError(f"could not resolve an aid for {args.bvid} (code {body.get('code')})", EXIT_REQUEST)
    return int(data["aid"])


def read_back_comment(client: Client, aid: int, rpid: str) -> tuple[bool, str, int]:
    """Locate the new rpid in the comment feeds; returns (found, note, channels_that_answered).

    The live check on 2026-12-20 found the unsigned hot feed answering -352 while the WBI-signed
    feed served the comment, so the signed channel goes first and the unsigned ones are fallbacks.
    A risk code aborts the whole chain; a plain refusal (-403, a nav that carries no keys) only
    skips to the next feed.

    The channel count is what makes an inverted read-back honest. "The feeds did not answer" and
    "the feeds answered and the comment was not in them" are different findings, and collapsing them
    would let a delete look confirmed when nothing was actually read.
    """
    base = {"type": 1, "oid": aid, "mode": 2}
    channels = (
        ("x/v2/reply/wbi/main", "/x/v2/reply/wbi/main", lambda: client.signed(base)),
        ("x/v2/reply/main", REPLY_READ[0], lambda: dict(base, next=0)),
        ("x/v2/reply (flat)", "/x/v2/reply", lambda: {"type": 1, "oid": aid, "pn": 1, "ps": 49, "sort": 2}),
    )
    failures = []
    answered = 0
    for label, path, build in channels:
        try:
            body = client.get(API, path, build(), "reply-read")
        except WriteError as exc:
            if client.aborted:
                raise  # risk control ends the run; do not probe the sibling feeds
            failures.append(f"{label}: {exc}")
            continue
        answered += 1
        replies = (body.get("data") or {}).get("replies") or []
        if any(str(item.get("rpid")) == str(rpid) for item in replies):
            return True, label, answered
        failures.append(f"{label}: {len(replies)} replies, none with rpid={rpid}")
    return False, "; ".join(failures), answered


def cmd_comment(client: Client, cookie: dict, args, do_send: bool) -> int:
    cookie_field(cookie, "SESSDATA", do_send)
    csrf = cookie_field(cookie, "bili_jct", do_send)
    aid = resolve_bvid(client, args, do_send)
    body = {"type": 1, "oid": aid, "message": args.message, "plat": 1, "csrf": csrf}
    if args.rpid:
        # api-notes §2: level 2 uses root, and parent equals root at that level.
        body["root"] = args.rpid
        body["parent"] = args.rpid
    return perform(client, API, COMMENT_ADD, body, args.operation, do_send,
                   verify=lambda: _verify_comment(client, aid, args))


def _verify_comment(client: Client, aid: int, args) -> tuple[bool, str]:
    body = client.last_payload or {}
    rpid = str(((body.get("data") or {}).get("rpid")) or "")
    if not rpid:
        return False, "the server returned no rpid, so the comment cannot be located"
    found, note, _ = read_back_comment(client, aid, rpid)
    if found:
        return True, f"rpid={rpid} is visible in {note}"
    return False, f"rpid={rpid} is NOT visible: {note}"


def _verify_comment_gone(client: Client, aid: int, rpid: str) -> tuple[bool, str]:
    """The delete read-back: the comment must stop appearing in the feeds that carried it.

    This reuses the three-channel chain that posting uses, inverted. It is a scoped claim, not proof:
    a comment pushed below the pages these channels serve would read absent too, so the note says which
    feeds were checked instead of asserting the thread is clean.
    """
    found, note, answered = read_back_comment(client, aid, rpid)
    if found:
        return False, (f"rpid={rpid} is STILL present in {note} - the delete was accepted but the comment "
                       "did not go away")
    if answered == 0:
        return False, (f"no reply feed could be read after the delete ({note}) - cannot tell a confirmed "
                       "removal from a blocked read, so this is reported as unverified")
    return True, f"rpid={rpid} no longer appears in {answered} feed(s) that answered (scope: their first page)"


def cmd_del_comment(client: Client, cookie: dict, args, do_send: bool) -> int:
    cookie_field(cookie, "SESSDATA", do_send)
    csrf = cookie_field(cookie, "bili_jct", do_send)
    aid = resolve_bvid(client, args, do_send)
    # api-notes §3 / community action.md: del takes type, oid, rpid, csrf and nothing else. A `root`
    # field is not part of that contract, and carrying one is how the call starts answering -404.
    # Only your own comment, or a comment in a thread you moderate, can be deleted.
    body = {"type": 1, "oid": aid, "rpid": int(args.rpid), "csrf": csrf}
    return perform(client, API, COMMENT_DEL, body, args.operation, do_send,
                   verify=lambda: _verify_comment_gone(client, aid, args.rpid),
                   quiet_note="irreversible: this removes the comment for everyone. There is no undo flag "
                              "on this endpoint, so re-running the command does not bring it back.")


def perform(client: Client, base: str, endpoint: tuple[str, str], body: dict, operation: str, do_send: bool,
            verify=None, quiet_note: str | None = None) -> int:
    path, label = endpoint
    print(f"operation : {label} -> {urllib.parse.urlparse(base).netloc}{path}")
    print("body      :", json.dumps(scrub(body), ensure_ascii=False, sort_keys=True))
    if not do_send:
        print("\nDRY RUN: nothing was sent. Re-run with --yes to perform this with your own account.")
        return EXIT_OK
    payload = client.post(base, path, body, operation)
    client.last_payload = payload
    data = payload.get("data")
    if isinstance(data, dict):
        keep = {k: v for k, v in data.items() if not any(s in k.lower() for s in SECRET_KEYS)}
        print("data      :", json.dumps(keep, ensure_ascii=False)[:400])
    if verify is not None:
        try:
            ok, note = verify()
        except WriteError as exc:
            if exc.exit_code in (EXIT_RISK, EXIT_CAPTCHA):
                raise  # a risk stop during read-back is still a risk stop, not "unverified"
            print(f"read-back : could not verify ({exc})")
            return EXIT_UNVERIFIED
        print(f"read-back : {note}")
        if not ok:
            print("            accepted but not visible. Bilibili can hide fresh comments (state 17) or\n"
                  "            filter them for other viewers, so this is reported as unverified, not success.")
            return EXIT_UNVERIFIED
    if quiet_note:
        print("note      :", quiet_note)
    return EXIT_OK


def cmd_like(client: Client, cookie: dict, args, do_send: bool) -> int:
    cookie_field(cookie, "SESSDATA", do_send)
    body = {"bvid": args.bvid, "like": 2 if args.undo else 1, "csrf": cookie_field(cookie, "bili_jct", do_send)}
    note = ("verification by read-back is deliberately not attempted: x/web-interface/archive/has/like "
            "is documented as only reflecting a recent like, so it would be a false assurance.")
    return perform(client, API, VIDEO_LIKE, body, "like", do_send, quiet_note=note)


def cmd_like_comment(client: Client, cookie: dict, args, do_send: bool) -> int:
    cookie_field(cookie, "SESSDATA", do_send)
    aid = resolve_bvid(client, args, do_send)
    # api-notes §3: unlike is action=0 on the same endpoint; there is no /unaction.
    body = {"type": 1, "oid": aid, "rpid": args.rpid, "action": 0 if args.undo else 1,
            "csrf": cookie_field(cookie, "bili_jct", do_send)}
    return perform(client, API, COMMENT_LIKE, body, "like-comment", do_send)


def cmd_coin(client: Client, cookie: dict, args, do_send: bool) -> int:
    cookie_field(cookie, "SESSDATA", do_send)
    if not 1 <= int(args.multiply) <= 2:
        raise WriteError("--multiply is documented as capped at 2", EXIT_USAGE)
    body = {"bvid": args.bvid, "multiply": int(args.multiply), "select_like": 1 if args.like else 0,
            "csrf": cookie_field(cookie, "bili_jct", do_send)}
    def verify() -> tuple[bool, str]:
        payload = client.get(API, COINS_CHECK[0], {"bvid": args.bvid}, "coins-check")
        multiply = ((payload.get("data") or {}).get("multiply")) or 0
        return multiply >= int(args.multiply), f"server now reports multiply={multiply} for this archive"
    return perform(client, API, COIN_ADD, body, "coin", do_send, verify=verify)


def cmd_fav(client: Client, cookie: dict, args, do_send: bool) -> int:
    cookie_field(cookie, "SESSDATA", do_send)
    csrf = cookie_field(cookie, "bili_jct", do_send)
    if args.list_folders:
        mid = cookie.get("DedeUserID")
        if not mid:
            raise WriteError("cookie file has no DedeUserID, needed to list your folders", EXIT_COOKIE)
        payload = client.get(API, FAV_FOLDERS[0], {"up_mid": mid, "type": 2}, "list-folders")
        # The live response carries data.list (checked 2026-12-20). Reading "lists" printed nothing
        # here and silently broke the default-folder lookup below.
        for folder in ((payload.get("data") or {}).get("list") or []):
            attr = int(folder.get("attr") or 0)
            print(f"folder mlid={folder.get('id')} title={folder.get('title')!r} "
                  f"private={'yes' if attr & 1 else 'no'} default={'yes' if not attr & 2 else 'no'}")
        return EXIT_OK
    aid = resolve_bvid(client, args, do_send)
    folders = args.folder or ["<default folder mlid, read at send time>"]
    # With no explicit folder the web client writes to the default folder, whose mlid must be read first.
    if not args.folder and do_send:
        mid = cookie.get("DedeUserID")
        if not mid:
            raise WriteError("cookie file has no DedeUserID, needed to find your default folder", EXIT_COOKIE)
        payload = client.get(API, FAV_FOLDERS[0], {"up_mid": mid, "type": 2, "rid": aid}, "list-folders")
        chosen = [f for f in ((payload.get("data") or {}).get("list") or []) if not int(f.get("attr") or 0) & 2]
        if not chosen:
            raise WriteError("no default (non-private) folder was found; pass --folder <mlid>", EXIT_COOKIE)
        folders = [str(chosen[0]["id"])]
    key = "add_media_ids" if not args.undo else "del_media_ids"
    body = {"rid": aid, "type": 2, key: ",".join(folders), "csrf": csrf}
    def verify() -> tuple[bool, str]:
        payload = client.get(API, FAVED_CHECK[0], {"aid": aid}, "favoured-check")
        favoured = bool(((payload.get("data") or {}).get("favoured")))
        want = not args.undo
        return favoured == want, f"server now reports favoured={favoured} (wanted {want})"
    return perform(client, API, FAV_DEAL, body, "fav", do_send, verify=verify)


def cmd_dynamic(client: Client, cookie: dict, args, do_send: bool) -> int:
    cookie_field(cookie, "SESSDATA", do_send)
    # api-notes §8: there is no polymer submit; text-only uses dynamic_svr/create with type=4.
    csrf = cookie_field(cookie, "bili_jct", do_send)
    body = {"dynamic_id": 0, "type": 4, "rid": 0, "content": args.message,
            "up_choose_comment": 0, "up_close_comment": 0, "csrf": csrf, "csrf_token": csrf}
    return perform(client, VC_API, DYNAMIC_CREATE, body, "dynamic", do_send,
                   quiet_note="the docs publish no captcha path and no code table beyond 0 for this endpoint, "
                              "so a non-zero code here is reported as a refusal with the server message")


def read_back_dynamic_absent(client: Client, mid: str, dynamic_id: str) -> tuple[bool, str]:
    """Confirm the dynamic left the account's own space feed.

    Live measurement 2026-12-26 established this channel: the endpoint answers with a logged-in cookie
    and no WBI signature, where an unauthenticated call needs WBI plus a risk-control parameter set
    (docs/api-notes.md §用户空间动态). One page is enough for what this command does — the id under test
    is the one `create` just returned, so it would head the feed — and the note states how many items
    were read and whether more pages exist, because "absent from page 1" is only evidence when the item
    could not be on page 2.
    """
    body = client.get(API, SPACE_FEED[0], {"host_mid": mid, "timezone_offset": -480,
                                          "features": "itemOpusStyle"}, "space-feed")
    data = body.get("data")
    if not isinstance(data, dict):
        return False, (f"space feed answered code {body.get('code')} with no data object - cannot tell "
                       "absence from an empty or refused answer")
    items = data.get("items") or []
    ids = [str(item.get("id_str") or item.get("id") or "") for item in items]
    if str(dynamic_id) in ids:
        return False, (f"dynamic {dynamic_id} is STILL in your space feed "
                       f"({len(ids)} item(s) on the page that was read)")
    return True, (f"dynamic {dynamic_id} is absent from your space feed "
                  f"({len(ids)} item(s) read, has_more={data.get('has_more')})")


def cmd_del_dynamic(client: Client, cookie: dict, args, do_send: bool) -> int:
    cookie_field(cookie, "SESSDATA", do_send)
    csrf = cookie_field(cookie, "bili_jct", do_send)
    mid = cookie.get("DedeUserID")
    if do_send and not mid:
        raise WriteError("cookie file has no DedeUserID, needed to read your own space feed back", EXIT_COOKIE)
    # api-notes §Delete/drafts/like: the legacy endpoint this bundle's own `create` pairs with.
    # Measured idempotent: a repeat delete answers code 0 / data {} rather than 500404, so the code alone
    # proves acceptance only - which is why the read-back below is not optional decoration.
    body = {"dynamic_id": str(args.dynamic_id), "csrf": csrf, "csrf_token": csrf}
    return perform(client, VC_API, DYNAMIC_REMOVE, body, args.operation, do_send,
                   verify=lambda: read_back_dynamic_absent(client, mid, args.dynamic_id))


def cmd_dm(client: Client, cookie: dict, args, do_send: bool) -> int:
    cookie_field(cookie, "SESSDATA", do_send)
    mid = cookie.get("DedeUserID")
    if do_send and not mid:
        raise WriteError("cookie file has no DedeUserID; send_msg needs your own mid as msg[sender_uid]", EXIT_COOKIE)
    if str(args.to) == str(mid):
        raise WriteError("21026 class: this tool refuses to message yourself locally", EXIT_USAGE)
    csrf = cookie_field(cookie, "bili_jct", do_send)
    content = json.dumps({"content": args.message}, ensure_ascii=False)
    if len(content.encode("utf-8")) > 2000:
        raise WriteError("msg[content] is documented as capped at 2000 bytes", EXIT_USAGE)
    dev = str(uuid.uuid4())
    body = {"msg[sender_uid]": mid, "msg[receiver_id]": args.to, "msg[receiver_type]": 1,
            "msg[msg_type]": 1, "msg[content]": content, "msg[msg_status]": 0, "msg[dev_id]": dev,
            "msg[timestamp]": int(time.time()), "csrf": csrf, "csrf_token": csrf, "mobi_app": "web"}
    note = ("not signed with Wbi. api-notes §7 records the endpoint as documented-Wbi while also marking "
            "w_rid/wts non-essential, which the source contradicts itself on; no read-back is attempted "
            "either, because the session endpoints were never exercised here. Treat a code 0 as unverified.")
    return perform(client, VC_API, DM_SEND, body, "dm", do_send, quiet_note=note)


def cmd_sign(client: Client, cookie: dict, args, do_send: bool) -> int:
    cookie_field(cookie, "SESSDATA", do_send)
    if args.text and len(args.text) > 70:
        raise WriteError("user_sign is documented as capped at 70 characters (40022)", EXIT_USAGE)
    body = {"user_sign": args.text or "", "csrf": cookie_field(cookie, "bili_jct", do_send)}
    note = ("the docs state the change is queued for review, so this reports the accepted request, not an\n"
            "            applied profile. Read your own signature with bili.py if you want to confirm later.")
    return perform(client, API, SIGN_UPDATE, body, "sign", do_send, quiet_note=note)


HANDLERS = {"comment": cmd_comment, "reply": cmd_comment, "like": cmd_like, "like-comment": cmd_like_comment,
            "coin": cmd_coin, "fav": cmd_fav, "dynamic": cmd_dynamic, "del-dynamic": cmd_del_dynamic,
            "dm": cmd_dm, "sign": cmd_sign, "del-comment": cmd_del_comment}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bili_write.py", description="Bilibili writes; dry-run unless --yes.")
    parser.add_argument("--cookie-file", help="path to a cookie file; values are never printed")
    parser.add_argument("--yes", action="store_true", help="actually perform the write (default: dry run)")
    parser.add_argument("--min-interval", type=float, help="override the documented per-operation pacing floor")
    parser.add_argument("operation", choices=sorted(HANDLERS))
    parser.add_argument("--bvid", help="BV id (resolved to an aid where the endpoint needs one)")
    parser.add_argument("--aid", type=int, help="avid, if you already have one")
    parser.add_argument("--rpid", help="comment id, for reply, like-comment and del-comment")
    parser.add_argument("--message", help="text to send")
    parser.add_argument("--to", help="recipient mid, for dm")
    parser.add_argument("--dynamic-id", help="dynamic id, for del-dynamic (the value create printed)")
    parser.add_argument("--folder", action="append", help="favourites folder mlid (repeatable)")
    parser.add_argument("--list-folders", action="store_true", help="print your folders and exit")
    parser.add_argument("--undo", action="store_true", help="reverse the operation (documented as a flag on the same endpoint)")
    parser.add_argument("--multiply", default="2", help="coins, 1 or 2 (documented cap)")
    parser.add_argument("--like", action="store_true", help="with coin: also like it (select_like=1)")
    parser.add_argument("--text", help="signature text for sign (empty deletes it)")
    return parser


def main(argv: list, opener=None, sleeper=None, clock=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        handler = HANDLERS.get(args.operation)
        if handler is None:
            parser.print_help()
            return EXIT_USAGE
        if args.operation in ("comment", "reply", "dynamic") and not args.message:
            raise WriteError("--message is required", EXIT_USAGE)
        if args.operation == "dm" and not (args.to and args.message):
            raise WriteError("dm needs --to <mid> and --message", EXIT_USAGE)
        if args.operation in ("like", "coin", "fav") and not (args.bvid or args.aid):
            raise WriteError("--bvid (or --aid) is required", EXIT_USAGE)
        if args.operation in ("like-comment", "del-comment") and not (args.rpid and (args.bvid or args.aid)):
            raise WriteError(f"{args.operation} needs --rpid and --bvid/--aid", EXIT_USAGE)
        if args.operation == "del-dynamic" and not args.dynamic_id:
            raise WriteError("del-dynamic needs --dynamic-id <the id create printed>", EXIT_USAGE)
        if args.operation in ("del-comment", "del-dynamic") and args.undo:
            raise WriteError(f"{args.operation} has no --undo: neither endpoint offers a retraction, "
                             "the removal is final", EXIT_USAGE)
        cookie = load_cookie(args.cookie_file) if args.cookie_file else {}
        if not args.yes and not cookie:
            print("(dry run: no cookie supplied; a real send would need SESSDATA and bili_jct)")
        gate = Gate(sleeper=sleeper or time.sleep, override=args.min_interval, clock=clock or time.monotonic)
        client = Client(cookie, gate, opener=opener)
        client.last_payload = None
        return handler(client, cookie, args, bool(args.yes))
    except Abort as exc:
        print(f"run aborted: {exc}")
        return EXIT_RISK
    except WriteError as exc:
        # Every validation path has to land here: an early raise outside the try escaped as a traceback
        # and turned a clean usage error into an uncaught exception.
        print(f"error: {exc}", file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as exc:  # noqa: BLE001 - a crash should not print a cookie-bearing traceback by default
        if os.environ.get("BILI_DEBUG"):
            raise
        print(f"unexpected error ({type(exc).__name__}): {exc}", file=sys.stderr)
        raise SystemExit(EXIT_UNEXPECTED)
