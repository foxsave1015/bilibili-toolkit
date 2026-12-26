# Bilibili Toolkit

A DeepSeek Harness bundle with six skills: reading Bilibili data with bounded output, logging in by QR code,
writing (comment, reply, like, coin, favourite, dynamic, danmaku) behind an explicit confirmation, watching
a live room, and an autonomous feed loop that lets an agent browse, learn what you like, and comment on its
own judgement (dry run unless you pass `--yes`).

It exists because the useful Bilibili endpoints are awkward from a script: comment feeds are signed, some
signed endpoints work per-IP and some do not, danmaku are capped, and a rejected signature does not return
an error code. This toolkit encodes what was measured on a real network, and refuses to pretend about the
rest.

[![CI](https://github.com/foxsave1015/bilibili-toolkit/actions/workflows/ci.yml/badge.svg)](https://github.com/foxsave1015/bilibili-toolkit/actions/workflows/ci.yml)

> **EXPERIMENTAL · RESEARCH AND PERSONAL USE ONLY · NOT FOR PRODUCTION**
>
> Automated access to Bilibili, and posting from a real account, sit outside what the platform
> permits. The documentation this code learned the signing scheme from was itself taken down
> after a legal letter. Read [DISCLAIMER.md](DISCLAIMER.md) and
> [SECURITY.md](SECURITY.md) before you point an account at any endpoint here.

## Skills

| Skill | What it does |
|---|---|
| `bili-read` | video metadata and stats, part list, subtitle availability, danmaku timing distribution and repeated lines, hot comments, keyword search, an uploader's video list, and transcripts when a cookie is supplied |
| `bili-post` | compose one comment, show it to you, and only send it with `--yes`; then re-read the thread to check the comment actually landed |
| `bili-write` | comment, reply in a thread, like a video or a comment, coin, add/remove from a favourites folder, publish a text dynamic, send a private message, change the profile signature — every one dry-runs until you pass `--yes` |
| `bili-live` | resolve a room id (the short/long distinction the API itself gets wrong), read the room card and the recent danmaku the HTTP endpoint serves, join the room's WebSocket feed and print packets, check which colours you may use, and send one danmaku with `--yes` |
| `bili-login` | get cookies the documented way — print a QR code, the user scans it with the app, cookies are written to a file that is never echoed; check whether a stored session still authenticates; end a session |
| `bili-feed` | the autonomous loop: pull the following feed, score videos against an interest profile kept in a state file, watch what passes, log what happened, and post comments the calling agent wrote itself — capped per day, read back after every send, aborts the round on risk control |
## Requirements

Python 3.12 or newer, standard library only. No `requests`, no `httpx`, nothing to install.

## Installing it in DeepSeek Harness

Three routes, all of which end in the same bundle:

```sh
# 1. from npm, once published
dsh plugin --profile <name> add dsh-bilibili-toolkit

# 2. straight from the repository
dsh plugin --profile <name> add github:foxsave1015/bilibili-toolkit

# 3. a local checkout
dsh plugin --profile <name> add link:/path/to/bilibili-toolkit
```

`dsh plugin` forwards its arguments to pnpm inside the profile directory, so anything pnpm accepts as a spec
works. After installing, restart Harness so the profile reloads.

### From the plugin market (browse and install)

Enable **自定义插件索引 / Custom plugin indexes** under 插件 → 实验性插件, open the **发现 (Discover)** tab,
**添加索引源 (Add index source)**, and paste:

```text
https://foxsave1015.github.io/bilibili-toolkit/market/index.json
```

The index entry installs from a pinned Git commit, so it points at an exact tree rather than "latest". CI
runs `scripts/market-check.mjs`, which parses the index with the official DSH parser, rejects five malformed
documents as controls, **fetches the pinned commit and compares its `package.json` against the index entry** —
the first version of this file shipped an entry naming `dsh-bilibili-toolkit` while pointing at a commit whose
manifest still said `@local/dsh-bilibili-toolkit` and `private: true`, which would have failed every install.

The manifest name is only half the contract. `cordis.patch.yml` inserts the plugin row under the same name, and a
row named differently installs the package while mounting no skills at all — which is what had happened here.
`tests/bundle_check.py` checks that the patch names the package exactly now; see `[Unreleased]` in
[CHANGELOG.md](CHANGELOG.md).

## Usage

```sh
python assets/bili-read/scripts/bili.py view     --bvid BV1GJ411x7h7
python assets/bili-read/scripts/bili.py danmaku  --bvid BV1GJ411x7h7 --top 10
python assets/bili-read/scripts/bili.py comments --bvid BV1GJ411x7h7 --pages 2
python assets/bili-read/scripts/bili.py search   --keyword "LLM agent" --format json
python assets/bili-read/scripts/bili.py user-videos --mid 486906719    # known high risk-control
python assets/bili-read/scripts/bili.py subtitles --bvid BV1GJ411x7h7 --cookie-file <path>

python assets/bili-post/scripts/bili_post.py --bvid BV1GJ411x7h7 --message "text"   # dry run
python assets/bili-post/scripts/bili_post.py --bvid BV1GJ411x7h7 --message "text" --yes --cookie-file <path>

# writes as yourself (all dry-run until --yes)
python assets/bili-write/scripts/bili_write.py like  --bvid BV1GJ411x7h7
python assets/bili-write/scripts/bili_write.py coin  --bvid BV1GJ411x7h7 --multiply 2
python assets/bili-write/scripts/bili_write.py fav   --bvid BV1GJ411x7h7 --list-folders
```

## What was measured, not remembered

These came from live probes on this network and are pinned by tests. Do not re-derive them:

- Danmaku: `comment.bilibili.com/{cid}.xml`, anonymous, deflate-compressed, returns roughly **1200** items
  out of a much larger real total. At or above that count the tool says so instead of presenting a sample as
  the whole feed.
- Comments: unsigned returns only about **3 hot comments** (`sort=0` and `pn=2` come back empty). With a WBI
  signature it is 20 per page and pages continue. Nested replies (`x/v2/reply/reply`) read anonymously; one
  thread with 2331 replies was measured.
- The two signed comment feeds differ in availability **per source IP**: one returned `-403`, the other
  `code 0`. The client therefore tries both rather than hardcoding one.
- A rejected signature does **not** come back as an error code. It returns `code 0` plus `data.v_voucher`,
  which looks like success with empty data. The tool classifies it as refusal, with its own exit code, and
  does not retry unsigned.
- Subtitle bodies require `SESSDATA`: anonymously, `player/wbi/v2` returns 0 subtitles and `view` leaves
  every `subtitle_url` empty.
- After a `-352`/`-412` the whole IP/fingerprint cools down, so the default inter-request sleep is `1.5 s`.
  `user-videos` (`x/space/wbi/arc/search`) is a known high risk-control endpoint: it defaults to one request,
  never retries a risk code, and its real availability is **unverified**.
- The WBI mixin table (64 entries) came from a snapshot of `bilibili-API-collect`, a repository taken down on
  2026-01-28 after a Bilibili legal letter.

## Exit codes

The code tells you what kind of failure happened, which matters when a script decides whether to retry:

| Code | Meaning |
|---|---|
| 0 | success (including a genuinely empty result, which is reported as empty, not as failure) |
| 2 | usage or configuration error; no request was sent |
| 3 | request transport failure or malformed response |
| 4 | a cookie was required and none was usable |
| 5 | signature refused (`v_voucher`) |
| 6 | HTTP status, or an accepted-but-unreadable send |
| 7 | unexpected internal error (set `BILI_DEBUG=1` for the traceback) |
| 8 | risk control on the posting path |
| 130 | interrupted |

## Cookies

If you need transcripts or you want to post, point the tool at a **file path**. Never paste a cookie into a
chat, a bug report, or a shell history you intend to share. Cookies are also the one thing this toolkit's
error output is careful about: messages carry host and path only, never a query string, because subtitle
URLs contain a signed `auth_key`.

## Tests

359 offline tests across six suites, no network and no account required.

```sh
python -B tests/bili_offline_test.py      # 133 tests: reading, signing, classification, cookie safety, portability, gitignore guard
python -B tests/bili_write_offline_test.py  # 71 tests: refusals, pacing, redaction, read-back chain, folder shape, sign cross-check, delete guards
python -B tests/bili_login_offline_test.py  # 33 tests: header capture, two-layer status, no credential in output
python -B tests/bili_live_offline_test.py   # 25 tests: 16-byte framing, zlib, id kinds, auth timing
python -B tests/bili_post_offline_test.py   # 30 tests: the poster, its dry-run default and read-back
python -B tests/bili_feed_offline_test.py   # 67 tests: scoring, seen-memory, caps, risk abort, read-back channels, paging, reflect, replies, live shape, account binding, cross-run cooldown
python -B scripts/count-checks.py     # measures the totals above; README must match
python tests/bundle_check.py .
```

The suite is offline by design: it drives the scripts through an injected fake network, and any unrouted
request raises rather than silently returning empty. It also pins contract facts — every documented example
in `SKILL.md` must still parse, the exit-code table in the docs must match the constants in the code, and no
credential value may appear in output.

## Layout

```
index.js            Harness bundle entry
assets/
  bili-read/        SKILL.md + scripts/bili.py
  bili-post/        SKILL.md + scripts/bili_post.py
  bili-feed/        SKILL.md + scripts/bili_feed.py
locale/             en / zh bundle strings
tests/              offline suites (injected network, no account)
```

## Relationship to the QQ bridge

This repository has **no dependency on, and no shared code with**, [`qq-bridge-toolkit`](https://github.com/foxsave1015/qq-bridge-toolkit). They were split apart deliberately: different platform, different risk profile, different license surface. If you run both inside one DeepSeek Harness profile, install both bundles; nothing else is required.

## License

MIT — see [LICENSE](LICENSE). Covers only this code, not the platform you are querying.
