# Bilibili Web login API notes (scan-code / QR login focus)

Spec sheet for the web-side login surface: QR-code login, issued cookies, cookie
renewal, logout, and the risk-control surface around them.

## Provenance

| Item | Value |
| --- | --- |
| Source repository | `pskdje/bilibili-API-collect`, branch `master` |
| Branch tip commit used | `cfc5fddcc8a94b74d91970bb5b4eaeb349addc47` (committed `2026-01-22T17:35:53Z`, "feat: 补充视频流AI原声翻译字段信息 (#1449)") |
| Archive sync date claimed by repo | Repo description states content was synced to `master` on **2026-01-25**; repo `archived: true`, `default_branch: main` (`main` is an extra archive branch — `master` is the raw upstream copy). The latest commit actually present on `master` is dated 2026-01-22. |
| Upstream status | The original `SocialSisterYi/bilibili-API-collect` was **taken down following a legal notice (律师函)**; `pskdje` is a contributor-maintained replica (`fork: false`), not a GitHub fork. |
| Retrieval method | `https://codeload.github.com/pskdje/bilibili-API-collect/tar.gz/refs/heads/master` (2 277 800 bytes) unpacked to a scratch directory under `%TEMP%`; GitHub REST used only for repo metadata, commit list and directory listings. |
| Cross-validation | `afiuh/bilibili-api-collect@main` and `ILoveScratch2/bilibili-api-collect-new@main` — `docs/login/login_action/QR.md` fetched raw from both is **byte-identical** to the `master` copy (20 555 bytes, `Compare-Object` diff = 0 lines). Directory listings of `docs/login` and `docs/login/login_action` are identical across all three repos. |
| **Not verified against live traffic** | Every statement below is a restatement of the documentation snapshot. **No request in this research was sent to `bilibili.com` or any of its subdomains.** Nothing here has been confirmed against current server behaviour, and some captured headers/examples date from 2020–2024. |

Files read (line counts = LF-terminated lines, matching GitHub's displayed numbering):

| Path (repo-relative) | Lines | Bytes |
| --- | --- | --- |
| `docs/login/login_action/QR.md` | 652 | 20 555 |
| `docs/login/login_action/readme.md` | 164 | 4 385 |
| `docs/login/login_action/password.md` | 788 | 29 589 |
| `docs/login/login_action/SMS.md` | 453 | 14 735 |
| `docs/login/cookie_refresh.md` | 574 | 22 138 |
| `docs/login/exit.md` | 68 | 2 283 |
| `docs/login/login_info.md` | 645 | 24 422 |
| `docs/login/login_notice.md` | 269 | 7 543 |
| `docs/login/member_center.md` | 862 | 25 838 |
| `docs/misc/errcode.md` | 62 | — |
| `docs/misc/buvid3_4.md` | 132 | — |
| `docs/misc/sign/bili_ticket.md`, `wbi.md`, `v_voucher.md` | — | — |

Citations below use the form `QR.md:116` = that file, that line. All line numbers refer to the
`master` snapshot commit above.

---

## 1. QR-code login, web endpoints (current generation)

Source file: `docs/login/login_action/QR.md`, section `## web端扫码登录` (line 27).
Note the filename: the scan-login spec lives in **`QR.md`**, not in `readme.md`
(`readme.md:7-9` only links to it, and states that scan login does **not** use the captcha /
human-verification flow: `readme.md:5`).

The documented flow, verbatim logic of the pseudocode at `QR.md:5-25`:
`generate` → render QR from `data.url` → loop `poll` →
(not scanned: continue / expired: prompt and break / scanned-unconfirmed: prompt /
success: store cookie, then SSO redirect).

### 1.1 Request QR code

- **Method:** GET (`QR.md:33`)
- **URL:** `https://passport.bilibili.com/x/passport-login/web/qrcode/generate` (`QR.md:31`)
- **Stated key lifetime:** 180 seconds (`QR.md:35`)
- **Request parameters:** none documented (no query/body table exists for this endpoint;
  the curl example at `QR.md:60` passes nothing).

Return fields — root object (`QR.md:41-46`):

| Field | Type | Meaning | Notes (source) |
| --- | --- | --- | --- |
| `code` | num | envelope status | `0` = success (`QR.md:43`) |
| `message` | str | error text | (`QR.md:44`) |
| `ttl` | num | constant `1` | (`QR.md:45`) |
| `data` | obj | payload | (`QR.md:46`) |

`data` object (`QR.md:50-53`):

| Field | Type | Meaning | Notes (source) |
| --- | --- | --- | --- |
| `url` | str | QR payload = login page URL | Render this string into the QR image (`QR.md:52`, `QR.md:57`). Example value carries `navhide=1`, `qrcode_key=<key>`, `from=` (`QR.md:72`) |
| `qrcode_key` | str | scan-login key used for polling | Always 32 characters (`QR.md:53`); "save it for later use" (`QR.md:57`) |

Response example (`QR.md:67-75`) — `data.url` and `data.qrcode_key` carry the same key value.

Envelope `code` table (`QR.md:43`): only `0 = success` is documented for this endpoint.
No failure codes are listed for `generate` anywhere in `QR.md`.

### 1.2 Poll scan status (and receive cookies)

- **Method:** GET (`QR.md:84`)
- **URL:** `https://passport.bilibili.com/x/passport-login/web/qrcode/poll` (`QR.md:82`)
- **Stated key lifetime:** 180 seconds (`QR.md:93`)
- **Cookies / csrf / signature required to call it:** none documented (no `csrf`, no `source`,
  no `w_rid`/`wts`, no appkey — see `QR.md:88-90`, the only parameter row is `qrcode_key`).

Request parameters (`QR.md:88-90`):

| Parameter | Type | Required | Meaning |
| --- | --- | --- | --- |
| `qrcode_key` | str | yes | Key returned by `generate`; 32 chars (`QR.md:53`, `QR.md:90`) |

Return fields — root object (`QR.md:103-107`; note this table lists no `ttl`, although the
examples at `QR.md:139`, `QR.md:161`, `QR.md:183`, `QR.md:232` do include `"ttl": 1`):

| Field | Type | Meaning | Notes (source) |
| --- | --- | --- | --- |
| `code` | num | envelope status | `0` = request processed; `0` appears even when the scan has not succeeded (`QR.md:105`, examples `QR.md:137`, `QR.md:160`, `QR.md:230`) |
| `message` | str | envelope error text | (`QR.md:106`) |
| `data` | obj | payload | (`QR.md:107`) |

`data` object (`QR.md:111-117`):

| Field | Type | Meaning | Notes (source) |
| --- | --- | --- | --- |
| `url` | str | game-site cross-domain login URL | Empty when not logged in (`QR.md:113`); success sample `QR.md:185` |
| `refresh_token` | str | persistent renewal credential | Empty when not logged in (`QR.md:114`); must be persisted — see `cookie_refresh.md:3` |
| `timestamp` | num | login time | `0` when not logged in; **milliseconds** (`QR.md:115`) |
| `code` | num | **scan status** — see table below | (`QR.md:116`) |
| `message` | str | human-readable scan state | e.g. `未扫码`, `二维码已扫码未确认`, `二维码已失效` (`QR.md:117`, `QR.md:145`, `QR.md:167`, `QR.md:238`) |

Scan-status `code` table — all four values come from the single row `QR.md:116`, each also
confirmed by its own example block:

| `data.code` | Meaning (doc wording) | Provenance |
| --- | --- | --- |
| `0` | scan login succeeded (QR.md:116 `0：扫码登录成功`) | `QR.md:116`; example `QR.md:180-191` ("after the phone confirms, `code` is `0` and cookies are written to the browser", `QR.md:174`) |
| `86038` | QR code expired / invalidated (`二维码已失效`) | `QR.md:116`; heading `QR.md:223`; example `QR.md:230-240` |
| `86090` | scanned but not yet confirmed on the phone (`二维码已扫码未确认`) | `QR.md:116`; heading `QR.md:152`; example `QR.md:158-169` |
| `86101` | not scanned yet (`未扫码`) | `QR.md:116`; heading `QR.md:129`; example `QR.md:136-148` |

No other `data.code` value is documented for the **web** poll. `86039` (QR not yet confirmed)
appears only in the **TV** poll table (`QR.md:529`) — see §1.4.

**How the successful login is delivered:** via **`Set-Cookie` response headers**, not via a body
field. Documented prose: "on success the following cookie items are set: `DedeUserID`
`DedeUserID__ckMd5` `SESSDATA` `bili_jct`" (`QR.md:95-97`) and "toward the browser several
cookies are clearly set" (`QR.md:198`). Captured header block (`QR.md:203-219`) shows five
`set-cookie` lines — `SESSDATA` (`HttpOnly; Secure`), `bili_jct`, `DedeUserID`,
`DedeUserID__ckMd5`, **`sid`** (`QR.md:212-216`) — plus `bili-status-code: 0` (`QR.md:210`).
The curl example pipes cookies to a jar with `-c 'cookie.txt'` (`QR.md:126`).
Discrepancy worth knowing: the prose list at `QR.md:97` omits `sid`, but the captured headers at
`QR.md:216` include it. The body's `data.url` also embeds the same values as query parameters for
the cross-domain hop (`QR.md:185`), so **secret material leaks into that URL string**.

### 1.3 Legacy web scan endpoints (documented, mostly dead)

`QR.md:245-426` keeps the pre-2022 pair under `## web端扫码登录-旧版`.

- **Method:** GET — **URL:** `https://passport.bilibili.com/qrcode/getLoginUrl` (`QR.md:251-253`),
  key lifetime 180 s (`QR.md:255`). Returns `data.url` and **`data.oauthKey`** (32 chars) instead
  of `qrcode_key` (`QR.md:270-273`), root adds `status: bool`, `ts: num` (`QR.md:261-266`).
  Still reachable per the section note "部分可正常访问" (`QR.md:247`).
- **Method:** POST — **URL:** `~~https://passport.bilibili.com/qrcode/getLoginInfo~~` (`QR.md:304`).
  Explicitly **defunct**: the doc states the request always returns
  `{ code: 20000, message: '该版本已不支持当前功能，请升级新版本！' }` (`QR.md:302`).
  Historical body params: `oauthKey` (required), `gourl` (optional, default
  `http://www.bilibili.com`) (`QR.md:319-322`). Historical status semantics were *not* numeric
  `data.code` but `status: bool` plus `data: num` error codes `-1` bad key, `-2` key timeout,
  `-4` not scanned, `-5` not confirmed (`QR.md:334`), with samples `-4` "Can't scan~"
  (`QR.md:359-362`) and `-5` "Can't confirm~" (`QR.md:374-377`). Cookies were likewise delivered by
  `Set-Cookie` (`QR.md:414-418`).

Do not build on these; they are recorded only so a reimplementation can recognise and reject them.

### 1.4 TV scan endpoints (not web login; adjacent)

`QR.md:428-532`, kept here because the same `860xx` family appears with different membership and
because cookies here come back **in the body**, which is a different contract:

- POST `https://passport.snm0516.aisee.tv/x/passport-tv-login/qrcode/auth_code` (mirror
  `passport.bilibili.com/x/passport-tv-login/qrcode/auth_code`), appkey-signed
  (`QR.md:432-438`), params `appkey`/`local_id`/`ts`/`sign`/`mobi_app` (`QR.md:446-452`),
  returns `data.url`, `data.auth_code` (`QR.md:467-470`); envelope codes
  `0`, `-3`, `-400` (`QR.md:460`).
- POST `.../x/passport-tv-login/qrcode/poll` (`QR.md:501-505`), envelope codes
  `0`, `-3`, `-400`, `-404`, `86038`, `86039`, `86090` (`QR.md:529`); `data` carries
  `mid`, `access_token`, `refresh_token`, `expires_in` (`QR.md:536-541`) plus
  `cookie_info.cookies[]` listing `SESSDATA`, `bili_jct`, `DedeUserID`, `DedeUserID__ckMd5`, `sid`
  with per-cookie `http_only`/`expires`/`secure` (`QR.md:576-613`), `domains[]`
  (`QR.md:614-620`) and `sso[]` URL list (`QR.md:622-626`).
  `expires_in` default `15552000` s = 180 days (`QR.md:541`).
- Mixing appkey/appsec pairs yields `-663 鉴权失败，请联系账号组` (`QR.md:648`); usable key pairs
  tabulated at `QR.md:637-644`.

---

## 2. Captcha endpoints (explicitly *not* used by QR login)

`readme.md:5` states scan login needs no human verification, so these are out of the QR path but
are the preconditions for password/SMS login:

- GET `https://passport.bilibili.com/x/passport-login/captcha?source=main_web` (`readme.md:21-23`);
  envelope `code/message/ttl/data` (`readme.md:31-36`); `data` = `geetest{gt,challenge}`,
  `tencent` (purpose unclear), **`token`** — "login API token, unrelated to captcha, related to the
  login interface" (`readme.md:40-52`), sample `readme.md:64-79`.
- Legacy GET `http://passport.bilibili.com/web/captcha/combine?plat=6` (`readme.md:84-96`),
  returns `data.result.{gt,challenge,key}`; the doc notes this endpoint was once removed from the
  docs but still worked (`readme.md:90`).
- The geetest step itself is not an API (`readme.md:151-159`).

Password/SMS login (for cookie comparison only): POST `.../x/passport-login/web/login`
(`password.md:76`) sets `sid` + 4 core cookies (`password.md:80-82`), envelope codes
`0, -105, -400, -629, -653, -662, -2001, -2100, 2400, 2406, 86000` (`password.md:104`);
POST `.../x/passport-login/web/login/sms` (`SMS.md:363`) sets 4 core cookies
(`SMS.md:367-369`) with codes `0, -400, 1006, 1007` (`SMS.md:389`) and a 5-minute SMS code timeout
(`SMS.md:377`). Risk-triggered phone re-verification is described at `password.md:489` and
`password.md:566-757` (send SMS → `login/tel/verify` → POST
`.../x/passport-login/web/exchange_cookie`, which returns `data.url` + `data.refresh_token`
(`password.md:703-753`) and sets cookies by header (`password.md:771-775`)).

---

## 3. Cookie renewal / refresh chain

Source file: `docs/login/cookie_refresh.md`. Framing (`cookie_refresh.md:3`): since 2023 community
reports show web cookies gradually expiring on sensitive interfaces; the page loads a hidden iframe
to renew; **login interfaces (QR / password / SMS) return a `refresh_token` field that must be
persisted — this is described as an official risk-control mechanism.** Also
(`cookie_refresh.md:7`): cookies are *not* refreshed proactively; they stay fixed until the renewal
API is called, and only expire for real on login expiry / account risk-control forced logout.
Reference cited by the doc for the reverse engineering: upstream issue #524 (`cookie_refresh.md:5`).

Documented loop (`cookie_refresh.md:11-24`): once per day on first API hit → check whether refresh
is needed → compute `CorrespondPath(now_ms)` → fetch `refresh_csrf` → **save the old
`refresh_token`** → call refresh → confirm with the *old* token → SSO sites re-login.

### 3.1 Check whether refresh is needed

- **Method:** GET — **URL:** `https://passport.bilibili.com/x/passport-login/web/cookie/info`
  (`cookie_refresh.md:28-30`); auth: Cookie (`cookie_refresh.md:32`).

| Parameter | Type | Required | Meaning | Source |
| --- | --- | --- | --- | --- |
| `csrf` | str | no | CSRF token = cookie `bili_jct` | `cookie_refresh.md:36-38` |

| Field | Type | Meaning | Source |
| --- | --- | --- | --- |
| `code` / `message` / `ttl` / `data` | — | envelope | `cookie_refresh.md:44-49` |
| `data.refresh` | bool | `true` = cookies should be refreshed | `cookie_refresh.md:53-55` |
| `data.timestamp` | num | current **millisecond** timestamp, input to the CorrespondPath step | `cookie_refresh.md:56` |

| `code` | Meaning | Source |
| --- | --- | --- |
| `0` | success | `cookie_refresh.md:46` |
| `-101` | account not logged in | `cookie_refresh.md:46`, general table `errcode.md:13` |

### 3.2 CorrespondPath generation (client-side, no network call)

Encrypt the literal `refresh_${timestamp}` with RSA-OAEP(SHA-256) using the documented public key
and hex-encode (lowercase Base16) the ciphertext (`cookie_refresh.md:85-101`, JS/Python/Kotlin/Go/Java
demos `cookie_refresh.md:116-342`). The key material is fetched by Bilibili in
`.../wasm/wasm_rsa_encrypt_bg.wasm` / `wasm_ras_umd.js` (`cookie_refresh.md:87-89`).
A third-party helper endpoint is mentioned as a demo only (`cookie_refresh.md:344-357`).

### 3.3 Obtain `refresh_csrf`

- **Method:** GET — **URL:** `https://www.bilibili.com/correspond/1/{correspondPath}`
  (`cookie_refresh.md:361-371`); auth: Cookie (`cookie_refresh.md:365`).

| Field / location | Meaning | Source |
| --- | --- | --- |
| HTML `//div[id='1-name']/text()` | the live renewal token `refresh_csrf` | `cookie_refresh.md:383-385`, sample page `cookie_refresh.md:396-430` |

Failure mode: a wrong or expired `correspondPath` returns a **404 page** rather than JSON
(`cookie_refresh.md:379`) — status handling must therefore tolerate HTML, not just JSON.

### 3.4 Refresh cookies

- **Method:** POST — **URL:** `https://passport.bilibili.com/x/passport-login/web/cookie/refresh`
  (`cookie_refresh.md:436-438`); auth: Cookie (`cookie_refresh.md:440`); body form or query
  (`cookie_refresh.md:446`).
- On success it sets cookies `sid`, `DedeUserID`, `DedeUserID__ckMd5`, `SESSDATA`, `bili_jct`
  (`cookie_refresh.md:442-444`, header capture `cookie_refresh.md:497-501`).

| Parameter | Type | Required | Meaning | Source |
| --- | --- | --- | --- | --- |
| `csrf` | str | yes | current cookie `bili_jct` | `cookie_refresh.md:450` |
| `refresh_csrf` | str | yes | one-shot token from §3.3 | `cookie_refresh.md:451` |
| `source` | str | yes | access source, normally `main_web` | `cookie_refresh.md:452` |
| `refresh_token` | str | yes | persistent token, browser localStorage key **`ac_time_value`**, saved at login | `cookie_refresh.md:453` |

| Field | Type | Meaning | Source |
| --- | --- | --- | --- |
| `data.status` | num | constant `0` | `cookie_refresh.md:470` |
| `data.message` | str | empty | `cookie_refresh.md:471` |
| `data.refresh_token` | str | **new** persistent token, store back into `ac_time_value` | `cookie_refresh.md:472` |

| `code` | Meaning | Source |
| --- | --- | --- |
| `0` | success | `cookie_refresh.md:461` |
| `-101` | not logged in | `cookie_refresh.md:461` |
| `-111` | csrf check failed | `cookie_refresh.md:461`, `errcode.md:22` |
| `86095` | `refresh_csrf` wrong **or** `refresh_token` does not match the cookie set | `cookie_refresh.md:461` |

### 3.5 Confirm the refresh

- **Method:** POST — **URL:** `https://passport.bilibili.com/x/passport-login/web/confirm/refresh`
  (`cookie_refresh.md:529-531`); auth: Cookie (`cookie_refresh.md:533`). The doc states this step
  invalidates the cookie set associated with the **old** `refresh_token` (`cookie_refresh.md:535`).

| Parameter | Type | Required | Meaning | Source |
| --- | --- | --- | --- | --- |
| `csrf` | str | yes | `bili_jct` from the **new** cookies | `cookie_refresh.md:541` |
| `refresh_token` | str | yes | the **old** token (pre-refresh value), "**not** the one returned by refresh" | `cookie_refresh.md:542` |

| `code` | Meaning | Source |
| --- | --- | --- |
| `0` | success | `cookie_refresh.md:550` |
| `-101` | not logged in | `cookie_refresh.md:550` |
| `-111` | csrf check failed | `cookie_refresh.md:550` |
| `-400` | bad request | `cookie_refresh.md:550`, `errcode.md:35` |

The SSO re-login leg of the loop (`cookie_refresh.md:22`) has **no documented web endpoint** in this
snapshot (see Unknowns).

---

## 4. Logout

Source file: `docs/login/exit.md`.

- **Method:** POST — **URL:** `https://passport.bilibili.com/login/exit/v2` (`exit.md:5-7`);
  auth: Cookie (`exit.md:9`).
- Effects (`exit.md:11-15`): `Set-Cookie` clears `DedeUserID`, `DedeUserID__ckMd5`, `SESSDATA`,
  `bili_jct`, and the server invalidates the login token (`SESSDATA`) itself.
- **The request must send** `DedeUserID`, `bili_jct`, `SESSDATA` (`exit.md:17`).

| Parameter | Type | Required | Meaning | Source |
| --- | --- | --- | --- | --- |
| `biliCSRF` | str | yes | CSRF token = cookie `bili_jct` | `exit.md:23` |
| `gourl` | str | no | redirect target, default `javascript:history.go(-1)` | `exit.md:24` |

| Field | Type | Meaning | Source |
| --- | --- | --- | --- |
| `code` | num | `0` success / `2202` csrf request illegal | `exit.md:34` |
| `status` | bool | `true` success | `exit.md:35` |
| `ts` | num | timestamp | `exit.md:36` |
| `message` | str | error text, absent on success | `exit.md:37` |
| `data.redirectUrl` | str | cross-domain clear-redirect URL | `exit.md:38`, `exit.md:44`, sample `exit.md:64` |
| (non-JSON case) | html | if cookies are already dead the response is the **login page HTML** | `exit.md:29` |

---

## 5. Login-state probe and login records

Not part of the login handshake, but they are what a "scan-login helper" verifies against.

- GET `https://api.bilibili.com/x/web-interface/nav` — auth: Cookie (`SESSDATA`) only
  (`login_info.md:7-11`); `code` `0` / `-101` not logged in (`login_info.md:19`);
  `data.isLogin` bool (`login_info.md:28`); `data.wbi_img` present even when logged out
  (`login_info.md:55`, unauthenticated sample `login_info.md:250-261`).
  The older `https://api.bilibili.com/nav` is marked dead (`login_info.md:5`).
- GET `https://api.bilibili.com/x/safecenter/login_notice` — auth: Cookie (`SESSDATA`)
  (`login_notice.md:5-9`); params `mid` (required, own mid) and `buvid` (optional; for web it is the
  **`buvid3` cookie used when the login call was made**) (`login_notice.md:13-16`);
  codes `0, -101, -400, -403` (`login_notice.md:24`); `data.login_type` sample value
  `扫码登录` (`login_notice.md:35`, `login_notice.md:62`).
- GET `https://api.bilibili.com/x/member/web/login/log` — last week's login records, codes
  `0, -101` (`login_notice.md:74-93`), fields `ip`/`time`/`time_at`/`status`/`type`/`geo`
  (`login_notice.md:115-122`).

---

## Cookies issued

| Cookie | Purpose (as documented) | Needed for which write interfaces | Lifetime / renewal evidence | Source |
| --- | --- | --- | --- | --- |
| `SESSDATA` | Web login token; the authentication credential itself; server-side revocable | Sent as the auth basis of essentially every authenticated call ("认证方式：Cookie（SESSDATA）"), and as `csrf`'s partner; the logout endpoint documents its server-side invalidation | Header capture `Expires` on a 2022-09-05 login is 2023-03-04, i.e. ≈180 days (**observed from a captured header, not stated as policy**); proactively renewable via §3. | `QR.md:97`, `QR.md:212`, `exit.md:15`, `login_info.md:11`, `cookie_refresh.md:497` |
| `bili_jct` | CSRF token; must be echoed in the `csrf` / `biliCSRF` parameter of state-changing requests | Required as `csrf`: cookie-refresh (`cookie_refresh.md:450`), confirm-refresh (`cookie_refresh.md:541`); as `biliCSRF`: logout (`exit.md:23`); required as `csrf` for e.g. signature update (`member_center.md:628`); also listed in upload samples (`creativecenter/upload.md:57`) | Same expiry as `SESSDATA` in captures (`QR.md:213`) | `QR.md:97`, `QR.md:213`, `exit.md:17` |
| `DedeUserID` | Logged-in user `mid` in cookie form | Part of the *required* cookie set for logout (`exit.md:17`); additional authorization for some endpoints demands it be present and non-zero (`member_center.md:248`, `user/space.md:1338`, `historytoview/toview.md:76`) | Same expiry as `SESSDATA` (`QR.md:214`) | `QR.md:97`, `QR.md:214` |
| `DedeUserID__ckMd5` | Integrity/md5 companion of `DedeUserID` | Checked together with `DedeUserID` for history/space-type authorization (`historytoview/toview.md:76`, `user/space.md:1338`) | Same expiry (`QR.md:215`) | `QR.md:97`, `QR.md:215` |
| `sid` | **Never explained in the docs** (purpose unknown) | Not documented as required by any interface; nevertheless delivered by login and refresh | Present in login/refresh header captures; listed in the TV `cookie_info` sample | `QR.md:216`, `cookie_refresh.md:444`, `cookie_refresh.md:501`, `password.md:82`, `SMS.md:446`, `QR.md:607-612` |
| `refresh_token` (web: stored in localStorage as `ac_time_value`) | **Not a cookie**, but the persistent credential that powers §3 renewal; login responses return it and it must be stored | Required input to cookie-refresh (`cookie_refresh.md:453`); the *old* value is required for confirm (§3.5) | Rotated by every refresh (`cookie_refresh.md:472`); deleting `ac_time_value` stops refreshes (`cookie_refresh.md:7`) | `QR.md:114`, `password.md:113`, `password.md:730`, `cookie_refresh.md:3` |
| `buvid3` / `buvid4` / `b_nut` | Device fingerprint cookies; **not issued by login endpoints** | Not required by the documented QR endpoints; other endpoints' docs say their absence raises risk-control probability | Obtained from `x/frontend/finger/spi` (`buvid3_4.md:50-71`), `x/web-frontend/getbuvid` (`buvid3_4.md:5-26`) or `Set-Cookie` of a homepage GET with a clean UA (`buvid3_4.md:97-105`) | `buvid3_4.md:1-105`, `login_notice.md:16`, `bili_ticket.md:5`, `wbi.md:3`, `v_voucher.md:5` |

---

## Risk control and limits (documented only)

| Item | What the docs say | Source |
| --- | --- | --- |
| QR key validity | "key timeout is 180 seconds", stated at `generate`, at `poll`, and again for the legacy and TV endpoints | `QR.md:35`, `QR.md:93`, `QR.md:255`, `QR.md:311`, `QR.md:440`, `QR.md:509` |
| QR key validity is not returned as a field | The `generate` payload has only `url` + `qrcode_key`; no `expire`/`ttl` seconds field | `QR.md:50-53` |
| QR expiry is discovered by polling | `86038 二维码已失效` is a poll result; the pseudocode treats it as "prompt the user to retry" and break | `QR.md:116`, `QR.md:223-240`, `QR.md:15-17` |
| Scan login bypasses human verification | "Scan login does not require human verification, so the following interfaces are not used" | `readme.md:5` |
| `buvid3` / WBI need for QR endpoints | **Not addressed anywhere in `QR.md`** — no cookie, `csrf`, `source`, `w_rid`/`wts`, or appkey parameter is documented for `generate`/`poll`. See Unknowns. | `QR.md:31-90` (absence), `readme.md:5` |
| Generic web risk control | WBI signing is described as a web-side risk-control measure; missing/invalid `w_rid`/`wts` yields `v_voucher`; `-352 风控校验失败` triggers when the same endpoint is hit repeatedly/abnormally by the same user/IP/UA; `bili_ticket` presence lowers risk probability | `wbi.md:3-5`, `v_voucher.md:5-9`, `errcode.md:34`, `bili_ticket.md:5` |
| Rate limiting codes that exist in the common table | `-509 超出限制`, `-799 请求过于频繁`, `-625 登录失败次数太多`, `-412 请求被拦截 (客户端 ip 被服务端风控)`, `-643 被锁定` | `errcode.md:45`, `errcode.md:61`, `errcode.md:48`, `errcode.md:41`, `errcode.md:53` |
| Frequency/IP as a login risk trigger | For password login, "missing request headers / high request frequency / request IP" can force phone verification — documented for password login, **not** stated for QR login | `password.md:489`, `password.md:112` |
| Envelope vs status | For poll, envelope `code` is `0` in every documented non-terminal state while the real state is `data.code`; `bili-status-code` header mirrors the envelope | `QR.md:105`, `QR.md:116`, `QR.md:137-147`, `QR.md:210` |
| TV-only status values (do not apply to web poll) | `86039 二维码尚未确认`, `-404`, `-3`, `-663` | `QR.md:529`, `QR.md:648` |
| Renewal risk-control semantics | The refresh mechanism is called an official risk-control implementation; cookies do not rotate unless the refresh API is called; `86095` when `refresh_csrf` is stale or `refresh_token`/cookie pair mismatch | `cookie_refresh.md:3`, `cookie_refresh.md:7`, `cookie_refresh.md:461` |
| One-shot ordering hazard | Confirming with the wrong (new) token is the documented footgun: confirm requires the **old** token, and it kills the old session | `cookie_refresh.md:535`, `cookie_refresh.md:542`, `cookie_refresh.md:19-21` |

---

## Implementation requirements

Requirements for a "scan-login helper" in this repository. Items 1–4 are direct consequences of the
documentation; items 5–14 are engineering requirements inferred to keep the tool safe with the
documented contract (flagged as such in §Unknowns).

1. **Never print cookies or cookie-bearing URLs to stdout, logs, or error messages.** The login
   success payload contains raw secrets in two places: the `Set-Cookie` headers (`QR.md:212-216`)
   and the `data.url` cross-domain string that embeds `SESSDATA`, `bili_jct`, `DedeUserID`,
   `DedeUserID__ckMd5` and `Expires` as query parameters (`QR.md:185`). Redact both, including in
   HTTP debug/verbose modes and in exception text; the `gourl`/`first_domain` variants are equally
   sensitive (`password.md:751`).
2. **Persist credentials to a file, not to the console, and protect it.** Store the cookie jar plus
   `refresh_token` (the browser equivalent is localStorage `ac_time_value`, `cookie_refresh.md:453`)
   in a single user-owned store with restrictive permissions; the doc's own curl examples write a jar
   file (`-c 'cookie.txt'`, `QR.md:126`). Add the store to `.gitignore` before it can be committed.
3. **Capture cookies from response headers, not from the JSON body.** The web poll does not return
   cookie values in JSON fields; success is delivered via `Set-Cookie` (`QR.md:95-97`,
   `QR.md:198`, `QR.md:212-216`). A client that only parses the body will "succeed" with zero
   credentials.
4. **Parse both status layers and branch on `data.code`.** Envelope `code == 0` does **not** mean
   logged in: `86101`, `86090`, `86038` all arrive under envelope `0` (`QR.md:137-148`,
   `QR.md:160-169`, `QR.md:230-240`). Treat `data.code` as the state machine, and treat any
   unexpected `data.code`/envelope `code` as an error, not as "keep polling".
5. **Bound the poll loop and back off.** The documented key lifetime is 180 s (`QR.md:35`,
   `QR.md:93`), so the loop must have a hard deadline (~180 s plus clock margin) and a fixed,
   gentle interval; stop and report on `86038` instead of hammering the endpoint.
6. **Never auto-retry a failed/expired QR login.** The pseudocode's own handling of expiry is
   "prompt the user" and break (`QR.md:15-17`); requesting a new QR automatically would multiply
   login attempts, and login-attempt volume is exactly what `-625`/`-412` (`errcode.md:48`,
   `errcode.md:41`) and the phone-verification escalation (`password.md:489`) respond to.
   Re-issuing a QR requires an explicit user action.
7. **On success, verify the session before declaring victory.** Confirm with
   GET `.../x/web-interface/nav` and require `code == 0` and `data.isLogin == true`
   (`login_info.md:19`, `login_info.md:28`); do not trust `data.url` alone.
8. **Persist and rotate `refresh_token` correctly, in the documented order:** save the old value →
   refresh → confirm with the **old** value and the **new** `bili_jct` (`cookie_refresh.md:19-21`,
   `cookie_refresh.md:541-542`). Skipping confirm leaves the old session alive;
   confirming with the new token invalidates the wrong one (`86095`, `cookie_refresh.md:461`).
9. **Treat renewal as opt-in and daily-at-most.** Refresh only when `data.refresh == true`
   (`cookie_refresh.md:55`), and not more than once per day per the documented loop
   (`cookie_refresh.md:15`); calling it needlessly rotates credentials and can log other sessions
   out. Cookies otherwise do not change (`cookie_refresh.md:7`).
10. **Handle non-JSON responses on the refresh path.** `.../correspond/1/{path}` returns an HTML
    page from which `//div[id='1-name']` must be scraped, and a **404 page** when
    `correspondPath` is wrong or stale (`cookie_refresh.md:379`, `cookie_refresh.md:385`);
    logout returns the **login-page HTML** when cookies are already dead (`exit.md:29`).
    Content-type-aware parsing, not blind `JSON.parse`.
11. **Implement RSA-OAEP(SHA-256) exactly as specified for `CorrespondPath`** — plaintext
    `refresh_<millisecond timestamp>`, the documented public key, lowercase hex output
    (`cookie_refresh.md:93-101`); the timestamp must be the one returned by §3.1's
    `data.timestamp` (`cookie_refresh.md:56`).
12. **Send a browser-like `User-Agent` and consistent headers.** The docs tie risk-control triggers
    to missing headers, request frequency and IP (`password.md:489`), to `-352` on abnormal
    repeats (`v_voucher.md:5`), and to UA sub-strings such as `curl`/`python` blocking fingerprint
    issuance (`buvid3_4.md:99`). A default HTTP-client UA is a known hazard.
13. **Always send `bili_jct` as `csrf`/`biliCSRF` on state-changing calls** and expect `-111`
    (`errcode.md:22`) or `2202` (`exit.md:34`) when it is missing or wrong; the logout call also
    requires `DedeUserID` to be present in the jar (`exit.md:17`).
14. **Single, non-interactive success path: no secret echoing, one file store, exit code 0 only
    after §7 verification, and make the SSO/cross-domain hop optional and quiet** — the docs show
    the web success URL pointing at `passport.biligame.com/crossDomain` (`QR.md:185`) but give no
    endpoint spec for the web hop, so do not fail the login if that hop is skipped
    (see Unknowns).

---

## Unknowns

Everything below could not be sourced. Do not implement it as fact.

1. **No documentation of the live server's current behaviour.** All of §1–§5 is documentation
   content, some captured in 2020–2024 (`QR.md:205`, `password.md:165`, `SMS.md:342`).
   Nothing was verified against bilibili traffic; **zero requests were sent to `bilibili.com`**
   during this research.
2. **QR endpoints *do* exist in this snapshot** — the opposite of a "missing qrcode" conclusion, so
   the evidence is stated for completeness. Case-insensitive grep for `qrcode` over **all
   195 `docs/**/*.md` files** returned **22 matches in exactly one file**:
   `docs/login/login_action/QR.md` (lines 31, 53, 57, 60, 72, 73, 82, 90, 124, 125, 251, 280, 292,
   304, 347, 432, 434, 475, 491, 501, 503, 548). A wider grep for
   `扫码登录|getLoginUrl|getLoginInfo|auth_code|crossDomain|passport-login/web` over the same 195 files
   hit only `QR.md`, `readme.md`, `cookie_refresh.md`, `exit.md`, `password.md`, `SMS.md`,
   `login_notice.md` — i.e. there is no second/newer scan-login document anywhere in the tree.
3. **Whether QR `generate`/`poll` need `buvid3`, `bili_ticket`, WBI (`w_rid`/`wts`), a
   browser-like UA, or any Origin/Referer header** — silent in `QR.md`; the parameter tables list
   only `qrcode_key` (`QR.md:88-90`). Statements about `buvid3`/WBI exist only for *other*
   endpoint families (`buvid3_4.md`, `wbi.md`, `v_voucher.md`, `search/search_request.md:13`,
   `dynamic/space.md:12`) and must not be transferred to login endpoints without live testing.
4. **Exact QR-code validity independent of the 180 s "key timeout"** — the docs only say
   "密钥超时为180秒" (`QR.md:35`, `QR.md:93`); there is no stated client-visible expiry timestamp,
   no documented server-side validity of the rendered QR image itself, and no documented
   behaviour if `poll` is called after 180 s other than `86038`.
5. **Poll rate limit** — no documented interval, quota, or error code for over-polling.
   Requirement 5's "~180 s deadline + gentle interval" is an engineering choice, not a citation.
6. **Any other poll `data.code` value for the web endpoint** — only `0/86038/86090/86101` are
   listed (`QR.md:116`). Whether the web poll can also return `86039`, `-101`, or `-352` is
   undocumented (`86039` is TV-only, `QR.md:529`).
7. **Meaning of the `sid` cookie** — issued (`QR.md:216`, `cookie_refresh.md:501`, `QR.md:607-612`)
   but never defined, and never required by any documented interface.
8. **Official expiry policy for `SESSDATA`** — no prose states a duration. The ≈180-day figure is
   *derived* by subtracting the two dates in captured headers (`QR.md:205` vs `QR.md:212-216`;
   `password.md:165` vs `password.md:170-173`; `password.md:764` vs `password.md:771-775`).
   The only explicitly documented duration is TV `expires_in` 15 552 000 s (`QR.md:541`).
9. **Web SSO / cross-domain completion** — the pseudocode mentions "SSO login page redirect"
   (`QR.md:23`) and a "SSO sites cross-domain login" step (`cookie_refresh.md:22`), and the TV
   payload lists `sso[]` endpoints (`QR.md:622-626`), but **no web SSO/crossDomain endpoint spec
   (method, params, response) exists in this snapshot**. Which cookies/headers are needed to visit
   `passport.biligame.com/crossDomain` is undocumented.
10. **`source` parameter for QR `generate`/`poll`** — password and SMS logins document
    `source=main_web|main_mini` (`password.md:96`, `SMS.md:378`) and the captcha endpoint uses
    `?source=main_web` (`readme.md:21`), but the QR endpoints document no `source`; whether the
    live API honours one is unknown.
11. **Files the task named but that do not exist in any snapshot.** Directory listings of the
    `master` snapshot plus GitHub contents API for both cross-check mirrors agree:
    `docs/login/` = `cookie_refresh.md`, `exit.md`, `login_action/`, `login_info.md`,
    `login_notice.md`, `member_center.md`; `docs/login/login_action/` = `QR.md`, `SMS.md`,
    `password.md`, `readme.md`. Therefore **`login_action/QQ.md` — missing** (third-party login is
    only mentioned as binding status fields `weibo_bind`/`qq_bind`/`wechat_bind` in
    `member_center.md:302-304`); **`login/session_valid.md` — missing** (repo-wide filename glob for
    `*session*`/`*cookie*`/`*token*`/`*device*` under `docs/` matches only
    `docs/login/cookie_refresh.md` and `docs/misc/device_identity.md`);
    **`login_action/device.md` — missing** (device identity for *app* devices is documented at
    `docs/misc/device_identity.md`, which explicitly distinguishes itself from web `buvid3`/`buvid4`,
    `device_identity.md:5`).
12. **QR login under account risk control** — no documented QR-specific outcome such as
    "phone verification required"; the escalation described at `password.md:489` /
    `password.md:566-757` is written for password login (`password.md:112`).
13. **Repo dating nuance** — the description claims a 2026-01-25 sync while `master`'s tip commit is
    2026-01-22 (`cfc5fdd`); whether the replica applied any post-upstream edits is unknown, though
    byte-identity of `QR.md` across three independent mirrors (`§Provenance`) argues against
    local modification.
14. **Nothing in this file was executed** — no sample request was run, no response captured.
    Treat every field as "documented", not "observed".
