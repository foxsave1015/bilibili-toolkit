---
name: bili-live
description: Bilibili Live — resolve a room (short or long id), read its card and status, read the recent danmaku the HTTP endpoint serves, join the room's WebSocket feed and print packets, check which danmaku colours and modes your account may use, and send one danmaku only with an explicit --yes. Use when the user asks to watch, summarise, or interact with a live stream.
---

# Bilibili Live

```sh
python assets/bili-live/scripts/bili_live.py room    76
python assets/bili-live/scripts/bili_live.py history 76 --limit 20
python assets/bili-live/scripts/bili_live.py config  76 --cookie-file <path>
python assets/bili-live/scripts/bili_live.py watch   76 --minutes 3 --limit 40 --cmd DANMU_MSG
python assets/bili-live/scripts/bili_live.py send    76 --text "晚上好" --cookie-file <path>          # dry run
python assets/bili-live/scripts/bili_live.py send    76 --text "晚上好" --cookie-file <path> --yes    # sends
```

Add `--cookie-file <path>` — a **file path**, never a pasted cookie. Values are not printed anywhere.

## Read this first

- **Nothing in this skill has been executed against the live site from this repository.** No room has been
  joined, no danmaku sent. Every endpoint, parameter, opcode and error code is transcribed from
  `docs/api-notes-live.md`, which cites `pskdje/bilibili-API-collect@master` — the upstream documentation
  repository was taken down after a legal letter. The offline suite pins the client's handling; the platform's
  answer is **unverified**.
- Automating a live room with a real account is against Bilibili's terms and live chat is moderated more
  aggressively than the main site. One danmaku to a room you are watching is one thing; scripting a stream of
  them is another, and this tool is written to make the second awkward: dry run by default, no loops, bounded
  watches, and it stops on the first risk code.

## The room-id trap

The documentation itself is inconsistent, so the client resolves once and then uses the right kind per
endpoint (api-notes-live §0):

| Endpoint | Id it wants |
|---|---|
| `room/v1/Room/room_init?id=` | short (accepts long too), and it **returns** the real one |
| `xlive/web-room/v1/dM/gethistory?roomid=` | **short** |
| `xlive/web-room/v1/index/getDanmuInfo?id=` | **real** (long), Wbi-signed |
| WebSocket auth packet `roomid` | **real** (long) |
| `msg/send` `roomid` | **real** (long) |
| `getRoomBaseInfo?room_ids=` | short, keyed by long in the reply |

Fields named `rid`, `brid`, `short_roomid` do **not** exist in the archive at all, however common they are in
third-party libraries.

## What the client does

- **`room`** resolves the pair, prints title/anchor/area/status/numbers. `online` is labelled as the archive
  describes it — a popularity figure refreshed at some earlier point, not a live viewer count.
- **`history`** returns what the HTTP endpoint gives: roughly the latest 10 admin plus 10 user danmaku, with
  **no pagination and no time window**. Empty output is reported as "the endpoint served nothing", not as
  "nobody typed anything".
- **`config`** lists the colours and modes your account may actually use; logged out, the archive says only
  white and scrolling are available.
- **`watch`** opens the socket, sends the auth packet inside the documented 5-second window, heartbeats every
  30 s (idle beyond 60 s gets you kicked), decodes the 16-byte framing including zlib-compressed (protover 2)
  packets, and prints `DANMU_MSG` lines plus a small allow-list of state changes. It stops at `--minutes` or
  `--limit`, whichever comes first.
- **`send`** dry-runs: it prints the resolved body with `csrf` redacted and sends nothing. With `--yes` it
  posts once, and it does **not** claim verification — the archive offers no reliable read-back for your own
  danmaku, so the tool says so instead of inventing a check.

## Constraints worth knowing

- **Brotli (protover 3) is not supported**: the compression library is not in the Python standard library, and this
  bundle promises standard-library-only scripts. The client requests protover 2 (zlib) and refuses a protover 3 frame
  by name rather than mangling it.
- **No WebSocket dependency either**: the client implements the RFC6455 handshake and framing directly over
  `ssl` + `socket`, and requires `wss://` — the auth token must not travel over plaintext `ws`.
- Some documented packet fields leave the room id **unknown short-or-long** (`PREPARING`,
  `ROOM_REAL_TIME_MESSAGE_UPDATE`); the client does not guess.
- `gethistory`'s shape is annotated in the archive itself as "部分返回信息不明, 仅供参考".

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success, or a completed dry run |
| 2 | usage error (e.g. a `ws://` URL, or an unsupported protover frame) |
| 3 | transport failure, malformed JSON, or a framing desync |
| 4 | cookie missing/rejected, or no `getDanmuInfo` token |
| 5 | risk control or a rejected WebSocket auth packet; the run stops |
| 6 | the endpoint refused with a business code (`10031` too fast, `1003212` too long, `60004` no such room) |
| 7 | unexpected internal error |

`10030` appears in the code table as a *possible* risk answer, but note that **that code is not in the
archive** — it is kept only so a real response would be recognised, and it is labelled as such in the source.
