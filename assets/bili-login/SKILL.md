---
name: bili-login
description: Obtain Bilibili cookies by scan-to-log-in (QR code on the phone), check whether a stored cookie file still authenticates, and end a server-side session. Writes credentials to a file and never prints them. Use when another Bilibili skill says it needs SESSDATA/bili_jct and the user has no cookie file yet.
---

# Bilibili login helper

Every read and write skill in this bundle needs cookies. This obtains them the way the platform documents —
show a QR code, the user scans it with the mobile app — and saves them to a file.

```sh
python assets/bili-login/scripts/bili_login.py login  --out bili-cookies.txt
python assets/bili-login/scripts/bili_login.py status --cookie-file bili-cookies.txt
python assets/bili-login/scripts/bili_login.py logout --cookie-file bili-cookies.txt
```

`login` prints the QR payload URL and polls until the scan is confirmed (180 s, matching the documented key
lifetime). On success it writes `bili-cookies.txt` plus `bili-cookies.txt.refresh` (the refresh token) with
owner-only permissions where the OS honours that, then calls `x/web-interface/nav` to prove the session is
actually logged in.

## Read this before using it

- **You are logging a real account in.** Those cookies *are* the account: they buy, coin, message and change
  profile settings. Treat the file like a password. Keep it out of repositories, cloud-synced folders, chat
  logs and issue attachments.
- This tool **never prints a cookie value** — not to stdout, not in an error message, not in a traceback
  unless you set `BILI_DEBUG=1`, which you should not do while sharing output.
- **Nothing here has been run against passport.bilibili.com from this repository.** There is no account in
  this environment. The endpoint, the poll status codes and the cookie names come from community
  documentation (`docs/api-notes-login.md`, citing `pskdje/bilibili-API-collect@master` → `QR.md`). The live
  flow is **unverified**; the offline suite pins the client's handling of the documented contract.
- Scan-login works only if the mobile app can reach Bilibili and the account is allowed to log in from a
  web client. If the platform refuses, that is a decision about your account, not something this tool will
  work around.

## What the client refuses to do

| Situation | Behaviour |
|---|---|
| Poll says `not scanned` / `scanned, waiting` | Prints the state and keeps polling until the deadline; it does not treat envelope `code: 0` as success. The envelope stays 0 in every non-terminal case — that is the trap this endpoint sets. |
| QR expired (`data.code 86038`) | Exits 4 and tells you to re-run. It does **not** silently issue a new code: leaving a live login surface open unattended is not what a helper should do. |
| Success but no `SESSDATA`/`bili_jct`/`DedeUserID` in `Set-Cookie` | Exits 6. Credentials arrive in response headers, not the JSON body; a client that parses only the body reports a successful login holding nothing. |
| Store file already exists | Exits 2 without any request. Overwriting a working session by accident is worse than asking. |
| `nav` says `isLogin: false` after saving | Exits 6: the file is not proof of a session. |
| Platform refuses the poll (`-101/-111/-352/-412`) | Exits 5 and stops; no retry loop against a rejection. |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | logged in and verified, or status confirmed |
| 2 | usage or configuration error; no request was sent |
| 3 | transport failure or a non-JSON response |
| 4 | no scan before the deadline, or the QR code expired |
| 5 | the platform refused the poll or the logout |
| 6 | confirmed but unusable, or the saved session failed verification |
| 7 | unexpected internal error |

## Cookie renewal

The documented refresh chain (`cookie/info` → an RSA-OAEP `CorrespondPath` → `/correspond/1/<path>` →
`cookie/refresh` → `confirm/refresh`) is specified in `docs/api-notes-login.md` §3 and **is not implemented
here**: it needs the old *and* the new token in a specific order, and getting it wrong invalidates the
session. The refresh token is stored alongside the cookies so this can be built and tested against fixtures
before anyone risks a live account. Log in again instead.
