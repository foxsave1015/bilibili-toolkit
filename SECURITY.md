# Security Policy

## What this code is, and what it is not

This is an **experimental** toolkit for reading publicly reachable Bilibili endpoints and, on explicit
confirmation, posting a comment with your own logged-in cookie. It is not a supported integration, not an
official API client, and not production software.

Bilibili's terms restrict automated access. Scripts that read or write on a real account can attract rate
limits, captcha, risk-control refusals, and in the worst case account restrictions. **You run this with your
own account at your own risk.** Nothing here is written to evade platform defences, and if you use it in a
way that reads as spam or sockpuppeting, that is on you.

## The posting path is deliberately hard to fire

- `bili_post.py` **dry-runs by default**. Nothing is sent until you pass `--yes`.
- Sending requires a cookie file. Without one it refuses before making any request.
- After a send, it re-reads the thread and reports whether the comment is actually visible. An accepted
  response that cannot be read back is reported as unverified, not as success.
- Captcha or risk control stops the run and tells you to use a browser. It does not retry.

Do not automate comment posting at scale. It damages the platform, the people reading it, and your account.

## Credential handling — what the code guarantees, with tests

- Cookie and CSRF values are **never printed**. The tests assert that names may be logged and values may not.
- Error messages carry host and path only, never a query string. This is not cosmetic: subtitle bodies are
  fetched through URLs containing a signed `auth_key`, and echoing a full URL once leaks a working link.
- Cookies are read from a file you point at, never from a command-line argument or a chat transcript.
- `BILI_DEBUG=1` prints a traceback. It is off by default for exactly that reason. Do not attach a debug run
  to a bug report without reading it first.

## Known upstream fragility

The WBI signature table this code uses came from a snapshot of `bilibili-API-collect`, a documentation
repository **taken down on 2026-01-28 after a legal letter from Bilibili**. Signature schemes and endpoint
behaviour change without notice; a `code 0` response with `data.v_voucher` means the platform rejected your
signature rather than returning nothing. Treat unexplained empty results as a signature or risk-control
problem, not as an absence of data.

## Reporting a vulnerability

Open a [security advisory](https://github.com/foxsave1015/bilibili-toolkit/security/advisories/new) rather
than a public issue. Include the version, the command you ran, and the exit code. **Redact every cookie,
token and signed URL** before pasting any output.
