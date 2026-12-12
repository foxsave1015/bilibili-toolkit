# Disclaimer — read before use

**EXPERIMENTAL · RESEARCH AND PERSONAL USE ONLY · NOT FOR PRODUCTION**

This bundle reads public Bilibili endpoints and, only when you pass `--yes`, posts a comment using your own
logged-in cookie. It is not an official API client, not supported, and not endorsed by Bilibili.

- **Terms of service.** Automated access to Bilibili, and posting through a real account, sit outside what
  the platform permits. Expect rate limits, captcha, risk-control refusals and — at the worst — account
  restrictions. Use an account you can afford to lose.
- **The upstream documentation is already gone.** The WBI signature table this code uses came from a snapshot
  of `bilibili-API-collect`, taken down on 2026-01-28 after a legal letter from Bilibili. Treat this whole
  area as something that can stop working, without notice.
- **No mass posting, no engagement farming, no pretending to be human.** `bili-post` dry-runs by default and
  requires `--yes`; that is a floor, not an invitation. Anything designed to spam, sockpuppet, or deceive
  readers is out of scope and will not be helped here.
- **Cookies are secrets.** Pass a file path. Never paste `SESSDATA` into a chat, an issue, or a screenshot.
  The code deliberately prints cookie *names* and never values, and reduces errors to host+path because
  subtitle URLs carry a signed `auth_key`.
- **Unverified is written as unverified.** `user-videos` targets a known high risk-control endpoint and has
  never been probed live from this repository. Read `README.md` and `CONTRIBUTING.md` for what is measured
  versus assumed.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND. You are responsible for complying with
Bilibili's terms and the law where you live. This is a description of risk, not legal advice.
