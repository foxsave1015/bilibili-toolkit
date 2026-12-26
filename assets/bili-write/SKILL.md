---
name: bili-write
description: Write to Bilibili with the user's own logged-in account — comment, reply in a thread, like a video or comment, coin, add/remove from a favourites folder, publish a text dynamic, send a private message, change the profile signature. Every operation dry-runs first and requires an explicit --yes. Use when the user asks to post or interact on Bilibili as themselves.
---

# Bilibili writes

Ten interactions, all against the web endpoints, all **dry-run unless you pass `--yes`**.

```sh
python assets/bili-write/scripts/bili_write.py comment       --bvid BV1GJ411x7h7 --message "写得好"
python assets/bili-write/scripts/bili_write.py reply         --bvid BV1GJ411x7h7 --rpid 123456 --message "同意"
python assets/bili-write/scripts/bili_write.py like          --bvid BV1GJ411x7h7            # --undo to retract
python assets/bili-write/scripts/bili_write.py like-comment  --bvid BV1GJ411x7h7 --rpid 123456 # --undo to retract
python assets/bili-write/scripts/bili_write.py del-comment   --bvid BV1GJ411x7h7 --rpid 123456
python assets/bili-write/scripts/bili_write.py coin          --bvid BV1GJ411x7h7 --multiply 2 --like
python assets/bili-write/scripts/bili_write.py fav           --bvid BV1GJ411x7h7 --list-folders
python assets/bili-write/scripts/bili_write.py fav           --bvid BV1GJ411x7h7 --folder 12345678
python assets/bili-write/scripts/bili_write.py dynamic       --message "今天跑了个新实验"
python assets/bili-write/scripts/bili_write.py del-dynamic   --dynamic-id 1285959508177190920
python assets/bili-write/scripts/bili_write.py dm            --to 486906719 --message "hello"
python assets/bili-write/scripts/bili_write.py sign          --text "新签名"
```

`del-comment` needs `type`, `oid`, `rpid` and `csrf` and nothing else — sending a `root` field is how the
call starts answering `-404`. It only removes **your own** comment, or a comment in a thread you moderate.
There is no retraction on that endpoint, so `--undo` is refused locally and the delete is permanent.

`del-dynamic` takes `--dynamic-id <the id create printed>` and posts `dynamic_id`, `csrf`, `csrf_token` to
the legacy `rm_dynamic` endpoint that this bundle's own `create` pairs with. `500406` means it is not your
dynamic.

It **is** read back, against your own space feed (`x/polymer/web-dynamic/v1/feed/space`). Measured live on
2026-12-26: that endpoint answers a logged-in cookie without needing a WBI signature, which is what turns
this delete from trusted into checked. The note reports how many items were read and whether more pages
exist, because "absent from page 1" is only evidence when the item could not be sitting on page 2 — it is
enough here, since the id under test is the one `create` just returned.

Two further things that measurement settled, both written into the tool rather than left in a comment:

- `rm_dynamic` is **idempotent**. A repeat delete of the same id answers `code 0` / `data: {}`, not the
  documented `500404`. So `code 0` proves acceptance only, and calling the endpoint twice is not a
  confirmation of anything.
- Fetching `https://t.bilibili.com/<id>` with an authenticated cookie returns a ~4 KB SPA shell with no
  server-rendered verdict. It is not evidence; do not reach for it as a check.

### Cleaning up after a live test is only partly possible

Plan for this before you write to a real account, because the gap is asymmetric:

| operation | can it be undone |
|---|---|
| `comment` / `reply` | yes — `del-comment` (added here) |
| `like`, `like-comment`, `fav` | yes — `--undo` on the same endpoint |
| `sign` | yes — set it back; the docs say the change enters a review queue, so it may not apply instantly |
| `dynamic` → `del-dynamic` | yes — and the removal is verified against your own space feed |
| `coin` | **no** — there is no un-coin endpoint; coins spent are spent |
| `dm` | **almost never** — recall is `msg_type=5` carrying the target's `msg_key`, and the documented window is **120 seconds**; and `docs/api-notes.md` §7 records that the session endpoint still returns recalled bodies (`msg_status=1`), so recall is not a cleanup mechanism |

So a private message and a coin are the two writes that leave a mark you cannot take back with this tool.
Send them deliberately, to your own second account if you want a live test at all.

Add `--cookie-file <path>` to perform anything real. **Point at a file path; never paste a cookie into
the conversation.** `SESSDATA`, `bili_jct` and `DedeUserID` are all required for various operations and
the tool tells you which one is missing rather than printing what it found.

## Before you run any of this

- This automates interactions on a real account. That is outside what Bilibili's terms permit; expect
  rate limits, captcha, or account restrictions. Use an account you can afford to lose. See
  [DISCLAIMER.md](../../DISCLAIMER.md).
- **Comment, favourites and their read-backs were exercised live on 2026-12-20** with the operator's
  own account: a comment posted and read back through the WBI-signed feed, a video added to the
  default folder and confirmed via `favoured`. That run also caught two real bugs (the folder list
  field, the unsigned read-back channel), fixed in 1.6.5. `dm`, `sign` and `coin` remain
  transcription-only: endpoints, parameter names and error codes come from community documentation
  (`docs/api-notes.md`, citing `pskdje/bilibili-API-collect@master`, a snapshot of the upstream docs
  taken down in 2026-01). For those, the offline suite proves the client *classifies and paces
  correctly*; it does not prove the platform accepts the request.
- If a call returns something unexpected, that is a documentation gap, not something to brute force.
  Report the code; do not loop.

## What the tool refuses to do

| Situation | Behaviour |
|---|---|
| The platform asks for a captcha (`12015`, `need_captcha`) | Stops with exit 5 and says to finish it in a browser. It does not attempt to solve or bypass verification. |
| Risk control (`-352`, `-412`, `-509`, `-799`) | Stops the whole run with exit 8. Retrying makes these worse. |
| Pacing | A per-operation floor taken from the docs (comment 30 s, dynamic 20 s, like/coin/fav 3 s …) shared with a per-host bucket. `--min-interval` overrides it only if you insist. |
| Read-back | After a write, the tool re-reads state (`archive/coins`, `fav/video/favoured`, the reply feeds) and reports **exit 6** if the change is not visible. Comments are looked up in the WBI-signed feed first, then the unsigned hot feed, then the flat feed — the live check found the unsigned one answering `-352` while the signed one served the comment. A risk code anywhere in the chain stops the run (exit 8); it is never downgraded to "unverified". `code 0` is not treated as proof. |
| Video like | Deliberately *not* verified: `archive/has/like` is documented as only reflecting a recent like, so it would be false assurance. The tool says so instead of pretending. |
| Comment delete | The read-back is inverted: the comment must **stop** appearing in whichever feeds answered. If no feed could be read at all, that is reported as unverified (exit 6), never as a confirmed deletion — and the success line states how many feeds answered, because "not on the first page" is not proof of removal. |
| Signature change | Reported as queued, because the docs state it enters a review queue rather than applying. |
| Private messages | Refuses to message yourself locally. `msg[content]` is capped at 2000 bytes and checked before sending. |
| Secrets | Request bodies are printed with `csrf`, `bili_jct`, `SESSDATA`, `access_key`, `msg_key` and `w_rid` replaced by `<redacted>`. Cookie values are never echoed, including in errors. |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success, or a completed dry run |
| 2 | usage or configuration error; nothing was sent |
| 3 | transport failure or a non-JSON response |
| 4 | cookie rejected, or a required cookie field is missing |
| 5 | captcha required — use a browser |
| 6 | accepted but not visible on read-back (Bilibili can hide fresh comments) |
| 7 | unexpected internal error (`BILI_DEBUG=1` for a traceback) |
| 8 | risk control; the run was aborted |
| 10 | refused for a documented business reason (already coined, own video, too fast, csrf wrong) |

## Known gaps, stated rather than papered over

- `dm` is **not Wbi-signed** even though the source marks the endpoint as Wbi-authenticated while also
  calling `w_rid`/`wts` non-essential — the documentation contradicts itself. Treat a `code 0` there as
  unverified.
- Nickname, sex, birthday and avatar have **no documented write endpoint** at all (checked across all
  195 doc files in the mirror). This tool does not guess one; `sign` is the only profile field it can
  change.
- Video upload (`bili_write.py upload`) is **not implemented**. The documented chain
  (preupload → chunked PUT → finalize → submit → async review) needs four different auth contexts, a
  text-framed `MULTIPART_PUT_SUCCESS`, and cannot be rolled back once a blob is uploaded — each failed
  attempt can leave orphaned state on the platform. That is the one operation in this area where
  "we could, but did not" is the honest answer.
- There is no `x/v2/reply/unaction` and no `archive/like/cancel`: retraction is a flag on the same
  endpoint (`action=0`, `like=2`). Anyone "fixing" this by adding those paths is reintroducing a bug.
- Deletion is a different shape: `x/v2/reply/del` has **no retraction flag**, so a deleted comment is gone
  and `--undo` is refused up front rather than sent and answered with `-404`.
