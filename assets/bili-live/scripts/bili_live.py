#!/usr/bin/env python3
"""Bilibili Live: room info, recent danmaku, the WebSocket feed, and (explicitly) sending one danmaku.

    bili_live.py room    76                      # resolve a short id, print the room card
    bili_live.py history 76 [--limit 20]         # the 10+10 recent danmaku the HTTP endpoint serves
    bili_live.py config  14073662 --cookie-file f
    bili_live.py watch   76 --minutes 3 [--cmd DANMU_MSG]
    bili_live.py send    76 --text "hello" --cookie-file f     # dry run unless --yes

Every endpoint, parameter and error code is transcribed from `docs/api-notes-live.md`, which cites
`pskdje/bilibili-API-collect@master` (the upstream documentation repository was taken down after a legal
letter). **No live room has ever been joined and no danmaku has ever been sent from this repository**: there
is no account. The offline suite drives an injected socket and an injected opener, so it pins the framing,
the id rules and the refusal paths - not the platform's behaviour.

The room-id trap, spelled out because the documentation itself is inconsistent
(api-notes-live §0): `room_init?id=` takes the short id and returns the real one; `gethistory?roomid=` takes
the **short** id; `msg/send` `roomid` and the WS auth packet take the **real** (long) id. This client
resolves once and then passes the right kind to each endpoint.

Standard library only. Python 3.12+. Cookie values are never printed.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import ssl
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

LIVE = "https://api.live.bilibili.com"
API = "https://api.bilibili.com"

ROOM_INIT = "/room/v1/Room/room_init"
GET_INFO = "/room/v1/Room/get_info"
GET_HISTORY = "/xlive/web-room/v1/dM/gethistory"
DM_CONFIG = "/xlive/web-room/v1/dM/GetDMConfigByGroup"
DANMU_INFO = "/xlive/web-room/v1/index/getDanmuInfo"
DM_SEND = "/msg/send"
NAV = "/x/web-interface/nav"

EXIT_OK, EXIT_USAGE, EXIT_REQUEST, EXIT_COOKIE, EXIT_RISK, EXIT_REFUSED, EXIT_UNEXPECTED = 0, 2, 3, 4, 5, 6, 7

# Framing (api-notes-live §3.3, message_stream.md L146-L166): 16-byte big-endian header
# total_length | header_length | proto_ver | operation, then the payload.
# The documented header is 16 bytes: total_length(4) header_length(2) proto_ver(2) operation(4) sequence(4).
# A ">IHII" layout silently produces a 14-byte header, which reads back as a corrupt stream against the real
# server. The size is asserted at import so it can never drift again.
HEADER = struct.Struct(">IHHII")
PROTO_JSON = 0
PROTO_HEARTBEAT = 1
PROTO_ZLIB = 2
PROTO_BROTLI = 3
OP_AUTH_REPLY = 8
OP_MESSAGE = 5
OP_HEARTBEAT = 2
OP_HEARTBEAT_REPLY = 3
OP_AUTH = 7
# brotli is not in the standard library; protover 3 would need a third-party module, so the client asks
# for 2 (zlib) and stays dependency-free.
SUPPORTED_PROTOVER = PROTO_ZLIB
assert HEADER.size == 16, f"live framing header must be 16 bytes, got {HEADER.size}"

SEND_CODES = {
    0: "sent",
    -101: "not logged in",
    -111: "csrf (bili_jct) wrong",
    -400: "bad parameter",
    10030: "risk control (this code is NOT in the archive; kept only so a real answer is recognised)",
    10031: "sending too fast",
    1003212: "danmaku text too long",
    1002003: "room does not exist (observed shape; unverified)",
}
RISK_CODES = {-412, -352, -509, -799}

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0.0.0 Safari/537.36")

# WBI mixin table, per docs/misc/sign/wbi.md (64 entries, indices 0..63).
MIXIN_KEY_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
]


class LiveError(Exception):
    def __init__(self, message: str, exit_code: int = EXIT_REQUEST) -> None:
        super().__init__(message)
        self.exit_code = exit_code


def load_cookie(path: str) -> dict:
    try:
        with open(path, encoding="utf-8-sig") as handle:
            raw = handle.read()
    except OSError as exc:
        raise LiveError(f"cookie file {path!r} could not be read: {exc.strerror or exc}", EXIT_COOKIE) from exc
    jar: dict[str, str] = {}
    for chunk in raw.replace("\n", ";").split(";"):
        chunk = chunk.strip()
        if not chunk or chunk.startswith("#") or "=" not in chunk:
            continue
        name, _, value = chunk.partition("=")
        jar[name.strip()] = value.strip()
    return jar


class Client:
    """Signed and unsigned GET/POST against the live endpoints."""

    def __init__(self, cookie: dict, opener=None, clock=time.time) -> None:
        self.cookie = cookie
        self.opener = opener or urllib.request.urlopen
        self.clock = clock
        self._keys: tuple[str, str] | None = None

    def headers(self, referer: str) -> dict:
        out = {"User-Agent": USER_AGENT, "Accept": "application/json", "Referer": referer}
        if self.cookie:
            out["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookie.items())
        return out

    def call(self, base: str, path: str, params: dict | None = None, method: str = "GET", form: dict | None = None) -> dict:
        referer = "https://live.bilibili.com/"
        url = base + path
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        body = urllib.parse.urlencode(form).encode("utf-8") if form else None
        request = urllib.request.Request(url, data=body, method=method, headers=self.headers(referer))
        try:
            response = self.opener(request, timeout=20)
            payload = json.loads(response.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            raise LiveError(f"{path}: http {exc.code}", EXIT_REQUEST) from exc
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise LiveError(f"{path}: transport or parse failure ({getattr(exc, 'reason', exc)})", EXIT_REQUEST) from exc
        code = payload.get("code")
        if code in RISK_CODES:
            raise LiveError(f"{path}: risk control {code}; the run stops rather than retrying", EXIT_RISK)
        if code != 0:
            raise LiveError(f"{path}: refused with code {code} ({payload.get('message', 'no message')})", EXIT_REFUSED)
        return payload.get("data") or {}

    def wbi_keys(self) -> tuple[str, str]:
        """img_key/sub_key come from nav's wbi_img file names (api-notes §signing usage)."""
        if self._keys:
            return self._keys
        data = self.call(API, NAV)
        img = str(((data.get("wbi_img") or {}).get("img_url")) or "")
        sub = str(((data.get("wbi_img") or {}).get("sub_url")) or "")
        def leaf(url: str) -> str:
            return url.rsplit("/", 1)[-1].split(".", 1)[0]
        img_key, sub_key = leaf(img), leaf(sub)
        if len(img_key) < 16 or len(sub_key) < 16:
            raise LiveError("nav returned unusable wbi_img keys", EXIT_REQUEST)
        self._keys = (img_key, sub_key)
        return self._keys

    def signed(self, params: dict) -> dict:
        import hashlib
        img_key, sub_key = self.wbi_keys()
        raw = img_key + sub_key
        if len(raw) < max(MIXIN_KEY_TAB) + 1:
            raise LiveError(f"WBI keys too short ({len(raw)} chars)", EXIT_REQUEST)
        mixin = "".join(raw[i] for i in MIXIN_KEY_TAB)[:32]
        payload = dict(params)
        payload["wts"] = int(self.clock())
        text = urllib.parse.urlencode(sorted(payload.items()))
        cleaned = {k: "".join(c for c in str(v) if c not in "!'()*") for k, v in payload.items()}
        text = urllib.parse.urlencode(sorted(cleaned.items()))
        clean = {k: "".join(c for c in str(v) if c not in "!'()*") for k, v in payload.items()}
        clean["w_rid"] = hashlib.md5((text + mixin).encode("utf-8")).hexdigest()
        return clean


def resolve_room(client: Client, room_ref: str) -> dict:
    """One lookup that turns anything the user typed into both ids. api-notes-live §0 hard rule."""
    data = client.call(LIVE, ROOM_INIT, {"id": room_ref})
    if not data.get("room_id"):
        raise LiveError(f"room {room_ref} resolved to nothing (code path: room_init)", EXIT_REFUSED)
    return {"real": int(data["room_id"]), "short": int(data.get("short_id") or 0),
            "uid": int(data.get("uid") or 0), "live_status": int(data.get("live_status") or 0),
            "is_hidden": bool(data.get("is_hidden")), "is_locked": bool(data.get("is_locked")),
            "encrypted": bool(data.get("encrypted")), "live_time": data.get("live_time")}


def cmd_room(client: Client, args) -> int:
    ids = resolve_room(client, args.room)
    info = client.call(LIVE, GET_INFO, {"room_id": ids["short"] or ids["real"]})
    print(f"room {info.get('room_id', ids['real'])} (short id {info.get('short_id', ids['short']) or 'none'})")
    print(f"title     : {info.get('title', '')}")
    print(f"anchor    : {info.get('uname', '')} (mid {info.get('uid', ids['uid'])})")
    print(f"area      : {info.get('area_name', '')} (tid {info.get('area_id', '')})")
    status = {0: "not streaming", 1: "streaming", 2: "rounding/replay"}.get(info.get("live_status", ids["live_status"]), "unknown")
    flags = [name for name, on in (("hidden", info.get("is_hidden", ids["is_hidden"])), ("locked", info.get("is_locked", ids["is_locked"])), ("encrypted", info.get("encrypted", ids["encrypted"]))) if on]
    print(f"status    : {status}" + (f"  [{', '.join(flags)}]" if flags else ""))
    print(f"viewers   : online {info.get('online', '?')}  attention {info.get('attention', '?')}")
    if ids["live_time"] not in (None, "", -62170012800):
        print(f"live_time : {ids['live_time']}")
    print("\nnote: the archive documents `online` as a popularity number refreshed at the last check, not a live count.")
    return EXIT_OK


def cmd_history(client: Client, args) -> int:
    ids = resolve_room(client, args.room)
    # documented as taking the SHORT id, unlike msg/send (api-notes-live §3.1 L326)
    short = ids["short"] or ids["real"]
    data = client.call(LIVE, GET_HISTORY, {"roomid": short})
    rows = []
    for bucket in ("admin", "room"):
        for item in data.get(bucket) or []:
            rows.append((str(item.get("timeline", "")), item.get("uname") or item.get("nickname") or "?", str(item.get("text", ""))))
    rows.sort(key=lambda row: row[0])
    if not rows:
        print("no recent danmaku returned. This endpoint serves only the latest ~10 per bucket and has no "
              "pagination or time window; emptiness is not evidence that nobody typed anything.")
        return EXIT_OK
    shown = 0
    for when, who, text in rows[-args.limit:]:
        print(f"{when}  {who}: {text[:80]}")
        shown += 1
    print(f"\n{shown} of {len(rows)} available; the endpoint caps at ~10 admin + ~10 user rows (api-notes-live §3.1)")
    return EXIT_OK


def cmd_config(client: Client, args) -> int:
    ids = resolve_room(client, args.room)
    if not client.cookie.get("SESSDATA"):
        print("(no SESSDATA: the archive says colours collapse to white and modes to scrolling when logged out)")
    data = client.call(LIVE, DM_CONFIG, {"room_id": ids["real"]})
    colours = [c for group in (data.get("group") or []) for c in (group.get("color") or []) if c.get("status") == 1]
    modes = [m for m in (data.get("mode") or []) if m.get("status") == 1]
    print(f"colours usable: {len(colours)} " + ", ".join(sorted({c.get('color_hex', '?') for c in colours})[:12]))
    print(f"modes usable  : {', '.join(str(m.get('mode')) for m in modes) or 'scrolling only'}")
    return EXIT_OK


def encode_frame(payload: bytes, operation: int, proto_ver: int = PROTO_JSON) -> bytes:
    if proto_ver == PROTO_ZLIB:
        blob = zlib.compress(payload)
    else:
        blob = payload
    return HEADER.pack(len(blob) + HEADER.size, HEADER.size, proto_ver, operation, 1) + blob


def split_frames(buffer: bytes) -> tuple[list[tuple[int, int, bytes]], bytes]:
    """Pull every complete frame out of the stream; keep the remainder for the next read."""
    frames: list[tuple[int, int, bytes]] = []
    offset = 0
    while len(buffer) - offset >= HEADER.size:
        total, header_len, proto_ver, operation, _seq = HEADER.unpack_from(buffer, offset)
        if total < HEADER.size or total > 1 << 20:
            # A nonsense length means the stream is out of sync. Discard rather than spin.
            raise LiveError("framing error: implausible packet length", EXIT_REQUEST)
        if len(buffer) - offset < total:
            break
        body = buffer[offset + header_len:offset + total]
        if proto_ver == PROTO_ZLIB:
            try:
                body = zlib.decompress(body)
            except zlib.error as exc:
                raise LiveError(f"zlib frame could not be inflated: {exc}", EXIT_REQUEST) from exc
        elif proto_ver == PROTO_BROTLI:
            raise LiveError("brotli frames (protover 3) need a third-party module; this client requests protover 2", EXIT_USAGE)
        frames.append((proto_ver, operation, body))
        offset += total
    return frames, buffer[offset:]


def danmu_line(packet: dict) -> tuple[str, str, str] | None:
    """Map a DANMU_MSG packet onto (user, text, extra) using the documented info[] indices
    (api-notes-live §3.3, message_stream.md L349-L554)."""
    info = packet.get("info")
    if not isinstance(info, list) or len(info) < 4:
        return None
    meta = info[0] if isinstance(info[0], list) else []
    payload = {}
    if len(meta) > 15 and isinstance(meta[15], dict):
        try:
            payload = json.loads(meta[15].get("extra") or "{}")
        except ValueError:
            payload = {}
    user = str(info[2][1]) if isinstance(info[2], list) and len(info[2]) > 1 else (str(payload.get("uname") or "?"))
    return user, str(info[1]), str(payload.get("dm_type", ""))


class WsSession:
    """Minimal RFC6455 client: the standard library has no WebSocket, and a dependency would break the
    bundle's promise. Only what the live feed needs: binary frames, client-side masking, no extensions."""

    def __init__(self, url: str, sock) -> None:
        self.url = url
        self.sock = sock
        self.buffer = b""

    @classmethod
    def open(cls, url: str, timeout: float = 15.0) -> "WsSession":
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "wss":
            raise LiveError("the live feed must be wss://; plain ws would put the auth token on the wire", EXIT_USAGE)
        host, port = parts.hostname, parts.port or 443
        context = ssl.create_default_context()
        raw = socket.create_connection((host, port), timeout=timeout)
        sock = context.wrap_socket(raw, server_hostname=host)
        path = parts.path or "/sub"
        import base64
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nOrigin: https://live.bilibili.com\r\n\r\n")
        sock.sendall(request.encode("ascii"))
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = sock.recv(4096)
            if not chunk:
                raise LiveError("the WebSocket handshake closed early", EXIT_REQUEST)
            response += chunk
            if len(response) > 65536:
                raise LiveError("the WebSocket handshake response was implausibly large", EXIT_REQUEST)
        head, _, rest = response.partition(b"\r\n\r\n")
        status = head.split(b"\r\n", 1)[0].decode("latin-1", errors="replace")
        if "101" not in status:
            raise LiveError(f"WebSocket handshake refused: {status}", EXIT_RISK)
        session = cls(url, sock)
        session.buffer = rest
        return session

    def send(self, payload: bytes) -> None:
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        length = len(payload)
        header = bytearray([0x82, 0x80])
        if length < 126:
            header.append(length)
        elif length < 1 << 16:
            header.append(126)
            header += struct.pack(">H", length)
        else:
            header.append(127)
            header += struct.pack(">Q", length)
        self.sock.sendall(bytes(header) + mask + masked)

    def read(self) -> bytes:
        def need(count: int) -> bytes:
            while len(self.buffer) < count:
                chunk = self.sock.recv(65536)
                if not chunk:
                    raise LiveError("the live socket closed", EXIT_REQUEST)
                self.buffer += chunk
            out, self.buffer = self.buffer[:count], self.buffer[count:]
            return out

        first = need(2)
        opcode = first[0] & 0x0F
        masked = first[1] & 0x80
        length = first[1] & 0x7F
        if length == 126:
            length = struct.unpack(">H", need(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", need(8))[0]
        key = need(4) if masked else b""
        data = need(length)
        if masked:
            data = bytes(b ^ key[i % 4] for i, b in enumerate(data))
        if opcode == 0x8:
            raise LiveError("the server closed the live socket", EXIT_REQUEST)
        if opcode == 0x9:  # ping: answer it, or the 60 s idle rule kicks us
            self.send(bytes([0x8A, 0x80]) + os.urandom(4))
            return b""
        return data


def cmd_watch(client: Client, args, socket_factory=None, clock=time.monotonic, sleeper=time.sleep) -> int:
    ids = resolve_room(client, args.room)
    # getDanmuInfo wants the REAL id and, per the archive, Wbi since 2025-05-26 plus buvid3 since 2025-06-27
    params = client.signed({"id": ids["real"], "platform": "web"})
    data = client.call(LIVE, DANMU_INFO, params)
    token = str(data.get("token") or "")
    if not token:
        raise LiveError("getDanmuInfo returned no token; the feed cannot be opened", EXIT_COOKIE)
    hosts = data.get("host_list") or []
    host = next((h.get("host") for h in hosts if h.get("host")), "broadcast.rtmp.hdslb.com")
    url = f"wss://{host}/sub"
    if not client.cookie.get("buvid3"):
        print("(warning: no buvid3 in the cookie jar; the archive says getDanmuInfo has required it since 2025-06-27)")
    print(f"joining room {ids['real']} via {host} (protover {SUPPORTED_PROTOVER}, heartbeats every 30 s)")
    auth = {"uid": int(client.cookie.get("DedeUserID") or 0), "roomid": ids["real"], "protover": SUPPORTED_PROTOVER,
            "platform": "web", "type": 2, "key": token}
    connect = socket_factory or (lambda target: WsSession.open(target))
    session = connect(url)
    try:
        # the archive requires the auth packet within 5 seconds of connecting, and the uid must match the
        # token's owner or the server disconnects (message_stream.md L174-L176)
        session.send(encode_frame(json.dumps(auth).encode("utf-8"), OP_AUTH))
        deadline = clock() + args.minutes * 60.0
        next_beat = clock() + 30.0
        seen = 0
        shown = 0
        while clock() < deadline and shown < args.limit:
            while True:
                raw = session.read()
                if not raw:
                    break
                frames, session.buffer = split_frames(session.buffer + raw)
                for _proto, operation, body in frames:
                    if operation == OP_AUTH_REPLY:
                        code = 0
                        try:
                            code = int(json.loads(body.decode("utf-8", errors="replace")).get("code", 0))
                        except ValueError:
                            pass
                        if code:
                            raise LiveError(f"authentication rejected (code {code}); the token or uid does not match", EXIT_RISK)
                        continue
                    if operation == OP_HEARTBEAT_REPLY:
                        continue
                    if operation != OP_MESSAGE:
                        continue
                    for packet in json.loads(body.decode("utf-8", errors="replace")) if body[:1] == b"[" else [json.loads(body.decode("utf-8", errors="replace"))]:
                        if not isinstance(packet, dict):
                            continue
                        seen += 1
                        cmd = str(packet.get("cmd") or "")
                        if args.cmd and cmd != args.cmd:
                            continue
                        if cmd == "DANMU_MSG":
                            line = danmu_line(packet)
                            if line:
                                user, text, dm_type = line
                                print(f"[danmaku{' ' + dm_type if dm_type else ''}] {user}: {text[:100]}")
                                shown += 1
                        elif cmd in {"LIVE", "PREPARING", "ROOM_CHANGE", "WATCHED_CHANGE", "INTERACT_WORD", "SEND_GIFT", "WARNING", "CUT_OFF"}:
                            brief = json.dumps(packet.get("data") or {}, ensure_ascii=False)[:120]
                            print(f"[{cmd}] {brief}")
                            shown += 1
            if clock() >= next_beat:
                session.send(encode_frame(b"[ HeartBeat]", OP_HEARTBEAT))
                next_beat = clock() + 30.0
        print(f"\n{seen} packet(s) observed, {shown} shown; the feed is bounded by --minutes/--limit on purpose")
    finally:
        try:
            session.sock.close()
        except OSError:
            pass
    return EXIT_OK


def cmd_send(client: Client, args) -> int:
    # A dry run must not touch the network at all, so the room id is only resolved when --yes is present.
    # The body still shows what *would* be sent, with the id marked as pending resolution.
    ids = resolve_room(client, args.room) if args.yes else {"real": f"<resolved from {args.room}>", "short": args.room}
    if len(args.text) > 40:
        # the archive lists 1003212 for an over-long danmaku but never states the numeric limit; 40 characters
        # is the conservative web-client value, and exceeding it is a documented refusal either way.
        print(f"note: {len(args.text)} characters may exceed the room limit (code 1003212); the archive does not state the number")
    csrf = client.cookie.get("bili_jct") or ""
    form = {"msg": args.text, "color": str(args.color), "fontsize": "25", "mode": str(args.mode),
            "roomid": str(ids["real"]), "rnd": str(int(time.time())), "csrf": csrf, "flow_cross_device": -1}
    print("operation : POST api.live.bilibili.com/msg/send")
    print("body      :", json.dumps({k: ("<redacted>" if k in {"csrf", "bili_jct"} else v) for k, v in form.items()}, ensure_ascii=False))
    if not args.yes:
        print("\nDRY RUN: nothing was sent. Re-run with --yes to post this into a live room as your account.")
        return EXIT_OK
    if not client.cookie.get("SESSDATA"):
        raise LiveError("sending needs SESSDATA and bili_jct in the cookie file", EXIT_COOKIE)
    if not csrf:
        raise LiveError("cookie file has no bili_jct, which msg/send requires as csrf", EXIT_COOKIE)
    data = client.call(LIVE, DM_SEND, method="POST", form=form)
    print("response  :", json.dumps(data, ensure_ascii=False)[:200])
    print("\nsent. This tool cannot confirm visibility: the archive documents no read-back that lists your own "
          "danmaku reliably, and the HTTP history endpoint caps at ~20 recent rows.")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bili_live.py", description="Bilibili Live reader and (explicit) danmaku sender.")
    # argparse puts global options before subcommands, but people type `send 76 --cookie-file f`.
    # Defining them on a parent parser and on the top level accepts either order.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--cookie-file", help="path to a cookie file; values are never printed")
    common.add_argument("--min-interval", type=float, default=1.5, help="floor between requests to one host")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("room", "history", "config", "watch", "send"):
        node = sub.add_parser(name, parents=[common])
        node.add_argument("room", help="room number: short or long; it is resolved through room_init")
        if name == "history":
            node.add_argument("--limit", type=int, default=20)
        if name == "watch":
            node.add_argument("--minutes", type=float, default=3.0)
            node.add_argument("--limit", type=int, default=40, help="how many packets to print before stopping")
            node.add_argument("--cmd", help="print only this cmd, e.g. DANMU_MSG")
        if name == "send":
            node.add_argument("--text", required=True)
            node.add_argument("--color", type=int, default=16777215)
            node.add_argument("--mode", type=int, default=1)
            node.add_argument("--yes", action="store_true", help="actually send; without this nothing is posted")
    return parser


def main(argv: list, opener=None, socket_factory=None, clock=time.monotonic, sleeper=time.sleep) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        cookie = load_cookie(args.cookie_file) if getattr(args, "cookie_file", None) else {}
        client = Client(cookie, opener=opener)
        if args.command in {"room", "history", "config"}:
            return {"room": cmd_room, "history": cmd_history, "config": cmd_config}[args.command](client, args)
        if args.command == "watch":
            return cmd_watch(client, args, socket_factory=socket_factory, clock=clock, sleeper=sleeper)
        if args.command == "send":
            return cmd_send(client, args)
        parser.print_help()
        return EXIT_USAGE
    except LiveError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as exc:  # noqa: BLE001
        if os.environ.get("BILI_DEBUG"):
            raise
        print(f"unexpected error ({type(exc).__name__})", file=sys.stderr)
        raise SystemExit(EXIT_UNEXPECTED)
