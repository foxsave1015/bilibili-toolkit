# Support

Experimental toolkit, one maintainer, no SLA. It automates a real Bilibili account, so "it stopped working"
usually means the platform changed something or decided it did not like this — and the tool is written to say
which. Read the exit code before opening anything.

## The exit code already classifies the failure

| code | what it means | what to do |
|---|---|---|
| 0 | worked, or a completed dry run | — |
| 2 | usage or configuration error, **no request was sent** | fix the command; the message names the missing field |
| 3 | transport failure or a non-JSON answer | network, proxy, or the endpoint moved; check reachability first |
| 4 | cookie rejected or a required cookie field is missing | re-run `bili_login.py login`; `status` confirms whether the session is alive |
| 5 | captcha required | finish it in a browser. This tool will not solve or bypass verification, and that is final |
| 6 | accepted but not visible on read-back | Bilibili hides fresh comments (state 17) and filters them per-viewer; wait, then re-read |
| 7 | unexpected internal error | report it. `BILI_DEBUG=1` gives a traceback — **read it before pasting it**, it can carry cookie-bearing URLs |
| 8 | risk control (`-352`, `-412`, `-509`, `-799`) | stop. Retrying makes it worse. The run aborts by design |
| 10 | refused for a documented business reason | the message names the rule: already coined, own video, comment closed, csrf wrong |

A `code 0` with `data.v_voucher` is treated as risk control, not success — that is the shape the platform
uses when it rejects a signature, and reading it as "empty result" is how a block gets mistaken for an
absence of data.

## Reproduce it offline first

Every suite runs with an injected network and no account:

```sh
python -B tests/bili_offline_test.py
python -B tests/bili_write_offline_test.py
```

If a fake response reproduces your problem, that is a bug in this code and worth an issue. If it does not,
the finding is about the live platform — the notes in `docs/api-notes.md`, `api-notes-login.md` and
`api-notes-live.md` record which endpoints are fragile, and `x/space/wbi/arc/search` in particular is a
known high-risk-control call.

## When you report something

- the version (`package.json`, or the release tag) and your Python version;
- the exact command with **the cookie file path kept, and any pasted cookie value removed** — never paste a
  cookie into an issue, a chat log or a traceback;
- the full output, including the printed `operation` line: it shows which endpoint was called;
- the exit code;
- for a read-back failure (exit 6), whether the content is visible in the app while invisible to the tool —
  that difference is itself the diagnosis.

## What support does not include

- **Unblocking your account.** `-352`/`-412` and captcha are the platform's decisions. Nothing in this
  repository can or will work around them; asking for a bypass is asking for a BAN.
- **Scale.** This is paced by documented floors (30 s between comments, 20 s between dynamics) shared across
  a per-host bucket, and `--min-interval` lowering them is your choice and your consequence. Mass posting is
  not a feature request this project will serve.
- **Endpoints the documentation does not have.** Nickname, gender, birthday and avatar have no documented
  write path, so this tool sends nothing for them rather than guessing. Video upload is deliberately
  unimplemented: the chain cannot be rolled back once a blob is uploaded.
- **Fixing a changed platform.** Endpoints, WBI keys and field names move without notice. A failure that is
  obviously upstream drift is still worth reporting — with the response body redacted — because the notes
  here are what the next person reads.

## Where the reasoning lives

`docs/api-notes.md` and its two siblings are the measured evidence: endpoints, parameter names, codes, and
what the live platform actually answered on a given date. `DISCLAIMER.md` states the risk you accept by
using a real account. If you disagree with a design choice, open a discussion: most refusals in this code
exist because a specific failure happened first, and the commit that added it names it.
