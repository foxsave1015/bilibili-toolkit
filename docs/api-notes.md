# Bilibili write-operation API notes

## Provenance and status

Everything below is transcribed from a community documentation mirror, not from official
documentation and not from live traffic. The upstream repository
`SocialSisterYi/bilibili-API-collect` was archived by its owner on 2026-01-30 and its raw
endpoints now answer HTTP 404, so the usable sources are forks that froze a copy of the tree.

Sources actually fetched while writing this file (2026-12-12):

| Repo | Ref / SHA | Role here |
| ---- | --------- | --------- |
| `pskdje/bilibili-API-collect` | `master` @ `cfc5fddcc8a94b74d91970bb5b4eaeb349addc47` | primary; README of that branch states the tree was synced from upstream on 2026-01-24/25 unmodified |
| `afiuh/bilibili-api-collect` | `main` @ `bee4521ead2aa3699d0c77455616101a241c123f` | same tree (parent commit is `cfc5fdd…`), only `README.md` reworded — used as cross-check |
| `ILoveScratch2/bilibili-api-collect-new` | `main` @ `bee4521ea…` | identical to `afiuh`, same tree |
| `cps-open-source-fork/bilibili-API-collect` | `master` @ `60a0c5d1a2f44fe61335da04571305fa7727a968` | reachable, not used (would duplicate the same tree) |

Citations are written as `path §section`, all relative to `pskdje/bilibili-API-collect@master`
unless another repo is named. The mirror holds 195 `docs/*.md` files; every "not documented"
claim below was checked by scanning all of them for the endpoint or parameter name.

**Not verified on this machine.** There are no Bilibili credentials here, no login was
attempted, and no write request of any kind was issued while compiling these notes. Field
names, error codes and limits are claims made by the community docs as of the 2026-01 snapshot;
Bilibili changes these endpoints without notice. Treat this as a starting hypothesis for an
implementation, never as ground truth. Values the docs themselves mark as unclear are quoted
with `unknown`.

---

## Cross-cutting rules

### CSRF (`csrf` = cookie `bili_jct`)

- Every cookie-authenticated write takes a `csrf` parameter whose value is the `bili_jct`
  cookie. The docs state this explicitly in several places: `docs/video/action.md §收藏视频（Web端）`
  ("CSRF Token (即 Cookie 中 bili_jct)"), `docs/dynamic/publish.md`, `docs/misc/sign/v_voucher.md §从 v_voucher 申请 captcha`
  ("CSRF Token (位于 Cookie 的 bili_jct)").
- The login-cookie inventory names the five session cookies as `sid`, `DedeUserID`,
  `DedeUserID__ckMd5`, `SESSDATA`, `bili_jct`: `docs/login/cookie_refresh.md §刷新 Cookie`.
  So a write session needs at minimum `SESSDATA` (auth) + `bili_jct` (CSRF), and `DedeUserID`
  where the caller must supply its own mid (e.g. `msg[sender_uid]`, fav `mid`).
- Failure is `code -111` "csrf 校验失败" (`docs/misc/errcode.md §权限类`), listed by essentially
  every write endpoint.
- Two forms of the same token appear: some endpoints take `csrf` only, others take both `csrf`
  and `csrf_token` with the same value (`docs/dynamic/publish.md §发表纯文本动态`,
  `docs/dynamic/action.md §删除动态 (旧版)`, `docs/message/private_msg.md §发送私信（web端）`).
  Sending both where the legacy endpoint expects both is what the docs demonstrate.
- Placement varies: body form field (`x/v2/reply/add`), URL query (`x/dynamic/feed/create/dyn`,
  `x/dynamic/feed/dyn/thumb`, `x/dynamic/feed/operate/remove`, `member.bilibili.com/x/vu/web/add/v3`),
  or both. See each section.

### Which write endpoints need Wbi

- Wbi (`w_rid` + `wts`) is described as a **Web-side risk-control measure applied to query
  interfaces**: "经持续观察，大部分查询性接口都已经或准备采用 WBI 签名鉴权"
  (`docs/misc/sign/wbi.md §WBI 签名`). Algorithm: keys `img_key`/`sub_key` from
  `x/web-interface/nav` (`data.wbi_img`), shuffled with `MIXIN_KEY_ENC_TAB` to a 32-char
  `mixin_key`; `w_rid = md5(sorted-urlencoded-params + wts + mixin_key)`; percent-encoding must
  use uppercase hex and `%20` for space, and value characters `!'()*` are stripped.
- Among the write endpoints in scope, only one is documented as Wbi-authenticated:
  `api.vc.bilibili.com/web_im/v1/web_im/send_msg` — "鉴权方式：Wbi 签名"
  (`docs/message/private_msg.md §发送私信（web端）`). Its URL parameters `w_rid`/`wts` are
  marked 非必要 (not required) in the same table, which is a contradiction; see Unknowns.
- `x/v2/reply/add`, `x/v2/reply/action`, `x/web-interface/archive/like`,
  `x/web-interface/coin/add`, `x/v3/fav/resource/deal`, `x/dynamic/feed/create/dyn`,
  `x/member/web/sign/update`, `member.bilibili.com/x/vu/web/add/v3` carry no Wbi parameters in
  their documentation. Reading comments, however, does: `x/v2/reply/wbi/main` is
  Wbi-authenticated and "Wbi 签名错误时返回 -403 而非 -352"
  (`docs/comment/list.md §获取评论区明细_懒加载`) — relevant because read-back verification of a
  posted comment uses that endpoint.
- A wrong/missing Wbi signature on a protected interface returns `code 0` with
  `data.v_voucher` (`docs/misc/sign/wbi.md`), and `-352` is documented as
  "风控校验失败 (UA 或 wbi 参数不合法)" (`docs/misc/errcode.md §请求类`).

### buvid3 / buvid4

- Acquisition (`docs/misc/buvid3_4.md`):
  - `GET https://api.bilibili.com/x/frontend/finger/spi` → `data.b_3`, `data.b_4`; "需手动存放至 cookie 中".
  - `GET https://api.bilibili.com/x/web-frontend/getbuvid` → `data.buvid` (buvid3 only).
  - `GET`/`HEAD https://www.bilibili.com/` and read `Set-Cookie` for `buvid3` and `b_nut`; the
    docs warn the `User-Agent` must not contain `curl`/`python`/`awa`-like substrings and the
    same UA must not be replayed in a short window.
- Necessity for writes:
  - `x/web-interface/archive/like`, `x/web-interface/coin/add`,
    `x/web-interface/archive/like/triple`: "需验证 Cookie 中 `buvid3` 字段存在且正常, 否则将导致触发风控"
    (`docs/video/action.md`, repeated in three sections).
  - `x/dynamic/feed/space/set_top`: "鉴权方式: Cookie 中 `buvid3` 不为空" (`docs/dynamic/action.md`).
  - `x/dynamic/feed/create/dyn`: when `buvid3` is absent the response carries an extra
    `data.share_window` nudge (`docs/dynamic/publish.md`), i.e. the write still succeeds but is
    treated as anonymous-ish.
- `buvid4` has no documented write-endpoint requirement; APP-side `BUVID` (a different thing,
  derived from AndroidID/DRM id etc.) is `docs/misc/device_identity.md`, out of scope for Web writes.

### Return codes named in the task

| Code | Documented meaning | Source |
| ---- | ------------------ | ------ |
| `-101` | 账号未登录 (not logged in / cookie missing-expired) | `docs/misc/errcode.md §权限类`; every write table |
| `-111` | csrf 校验失败 | `docs/misc/errcode.md §权限类` |
| `-403` | 访问权限不足 (generic); note `docs/video/action.md` uses `-403: 账号异常` for like/coin/triple, and `x/member/web/sign/update` does not list it | `docs/misc/errcode.md §请求类`, `docs/video/action.md` |
| `-412` | 请求被拦截 (客户端 ip 被服务端风控) — IP-level block | `docs/misc/errcode.md §请求类` |
| `-352` | 风控校验失败 (UA 或 wbi 参数不合法); may carry `data.v_voucher` / header `x-bili-gaia-vvoucher` | `docs/misc/errcode.md §请求类`, `docs/misc/sign/v_voucher.md §简述` |
| `3` | not documented as a permission code. The table has `-3 API 校验密匙错误` (an APP-key error) and `2: 非法参数` on `get_sessions`; a bare `3` meaning "permission" appears nowhere in the 195 doc files | `docs/misc/errcode.md`, `docs/message/private_msg.md §获取指定类型会话列表` |
| `-509` | 超出限制; per-endpoint tables translate it as 请求过于频繁 | `docs/misc/errcode.md §请求类`, `docs/comment/action.md` |
| `-799` | 请求过于频繁，请稍后再试 | `docs/misc/errcode.md §请求类` |

### Captcha: trigger conditions and `gee` / `recaptcha` fields

- Comment posting: the only documented signals are response code `12015 需要评论验证码` and the
  response field `data.need_captcha` (bool, annotated "(未证实)") in `docs/comment/action.md §发表评论`.
  No captcha *solving* parameters are documented for `x/v2/reply/add`.
- Video upload: no captcha fields documented; review is asynchronous (see the upload section).
- The `gee_*` / `recaptcha_*` parameter family is documented **only for login and account-safety
  endpoints**, not for business writes:
  - request token: `GET https://passport.bilibili.com/x/passport-login/captcha?source=main_web`
    → `data.type` (only `geetest` seen), `data.token`, `data.geetest.gt`, `data.geetest.challenge`
    (`docs/login/login_action/readme.md §申请captcha验证码`)
  - consumed as `recaptcha_token`, `gee_challenge`, `gee_validate`, `gee_seccode`
    (`docs/login/login_action/SMS.md §发送短信验证码`, `docs/login/login_action/password.md §获取 captcha`
    which also returns `recaptcha_type`, `gee_gt`)
  - `gee_seccode` = `gee_validate` + `|jordan` (`docs/login/login_action/SMS.md` line 115)
  - the docs deliberately do not provide geetest solving APIs: "验证码为 geetest 极验 提供，故不提供相关 API"
    (`docs/login/login_action/readme.md §进行验证`)
- Risk unlock via `v_voucher` (`docs/misc/sign/v_voucher.md`): `POST x/gaia-vgate/v1/register`
  with `v_voucher` → `type`/`token`/`geetest.gt`/`geetest.challenge`; after human verification
  `POST x/gaia-vgate/v1/validate` with `challenge token validate seccode csrf` → `data.grisk_id`;
  replay the original call with query `gaia_vtoken=<grisk_id>` and cookie `x-bili-gaia-vtoken=<grisk_id>`.
  Caveats straight from the docs: one `v_voucher` can be redeemed once ("同一有效 v_voucher 只能请求一次"),
  "不是所有风控都可以使用本方式通过 captcha 解决", and captcha is the last resort.

### Documented rate/anti-spam guidance

- `session_svr/single_unread`: "该接口默认每 2 分钟请求一次"; `session_svr/new_sessions`:
  "该接口默认每 20 秒请求一次" (`docs/message/private_msg.md §会话相关`).
- Comment: `-509 请求过于频繁`, `12051 重复评论，请勿刷屏`, `12019 举报过于频繁`
  (`docs/comment/action.md §发表评论`, `§举报评论`).
- Coin: `34004 投币间隔太短`, `34005 超过投币上限`, `multiply` 上限为 2, `-104 硬币不足`
  (`docs/video/action.md §投币视频（web端）`); daily coin XP cap 50
  (`docs/login/member_center.md §查询每日奖励状态`).
- Private message: `21020 你发送消息频率过快`, `21046 你发消息的频率太高了，请在24小时后再发吧`,
  `21047 对方主动回复或关注你前，最多发送1条消息` (`docs/message/private_msg.md §发送私信（web端）`).
- Fav: `11203 达到收藏上限` (`docs/video/action.md §收藏视频（双端）`).
- Wbi keys: "每日更替", cache and refresh them (`docs/misc/sign/wbi.md §WBI 签名算法` step 1).

---

## 1. Create a top-level comment

`POST https://api.bilibili.com/x/v2/reply/add` — body `application/x-www-form-urlencoded`.
Auth: cookie `SESSDATA` (or APP `access_key`).
Source: `docs/comment/action.md §发表评论`.

| Parameter | Type | Required | Meaning |
| --------- | ---- | -------- | ------- |
| `access_key` | str | APP only | APP login token |
| `type` | num | yes | comment-area type code; video = `1`, `oid` = avid (`docs/comment/readme.md §评论区类型代码`) |
| `oid` | num | yes | target object id (for `type=1`, the **avid**, not bvid) |
| `root` | num | no | root comment rpid; used at level 2 and deeper |
| `parent` | num | no | parent rpid; for level 2 this equals the root rpid, for deeper levels it is the rpid being replied to |
| `message` | str | yes | comment text, max 1000 chars; emoji as escape tokens like `[泠鸢yousa_awsl]` |
| `plat` | num | no | 1 web, 2 android, 3 ios, 4 wp; default 1 |
| `csrf` | str | cookie auth | = cookie `bili_jct` |

Response `data`: `rpid`, `rpid_str`, `root`, `parent`, `dialog` (the rpid of the reply partner),
`need_captcha` (bool, marked unconfirmed by the docs), `success_toast`, `emote`, `reply` (full
comment object), `success_action` and `url` marked **作用尚不明确**.

Codes: `0` success; `-101`, `-102` banned, `-111`, `-400`, `-404`, `-509`; `12001` topic exists,
`12002`/`12052` comments closed, `12003` replies forbidden, `12006` no such comment,
`12009` bad type, `12015` captcha required, `12016` sensitive content, `12025` too long,
`12035` blocked by the uploader, `12045` purchase required, `12051` duplicate/flooding.
The docs add "（其他错误码有待补充）".

Risk notes: no Wbi, no documented buvid requirement; the docs' own curl example sends `SESSDATA`
only. Flooding guard is `12051`; captcha is `12015`.

## 2. Replying in a thread (楼中楼) and the `reply` parameter

Writing a nested reply uses the **same** `x/v2/reply/add` with `root`/`parent` set; there is no
separate "add reply" endpoint (`docs/comment/action.md §发表评论`).

Nesting model, from `docs/comment/readme.md §评论条目对象`:

| Field | Meaning |
| ----- | ------- |
| `root` | 0 for a level-1 comment; the root rpid for anything deeper |
| `parent` | 0 for level 1; **the root rpid** for level 2; the immediately-previous level's rpid for level 3+ |
| `dialog` | 0 for level 1; own rpid for level 2; previous level's rpid for level 3+ — the "conversation" pointer used by the dialog API |

For a plain reply to comment `X` under root `R`: send `root=R`, `parent=X` (so at level 2,
`root == parent`). The server echoes the normalized triple in `data`.

Read-side helpers (used for verification, not for writing):

- `GET https://api.bilibili.com/x/v2/reply/reply` — params `type`, `oid`, `root` (required),
  `ps` (default 20, range 1-49 but at most 20 rows returned), `pn`. Returns `data.replies[]`
  plus `data.root` for the thread head. `docs/comment/list.md §获取指定评论的回复`.
- `GET https://api.bilibili.com/x/v2/reply/dialog/cursor` — params `type`, `oid`, `root`,
  `dialog` (dialog-tree root rpid), `size` (required), `min_floor`. `docs/comment/list.md §获取指定评论对话树`.
- `GET https://api.bilibili.com/x/v2/reply/wbi/main` (legacy `x/v2/reply/main` struck out) —
  Wbi-signed, `mode`, `pagination_str.offset` from `data.cursor.pagination_reply.next_offset`.
  `docs/comment/list.md §获取评论区明细_懒加载`.

Note on the task's wording: no endpoint in the mirror takes a parameter literally named `reply`.
The `reply` in the docs is either a response object (`data.reply`) or the path segment of
`x/v2/reply*`. Flagged in Unknowns.

## 3. Comment like / unlike

Like and unlike share one endpoint; dislike is a sibling endpoint.
Source: `docs/comment/action.md §点赞评论`, `§点踩评论`.

`POST https://api.bilibili.com/x/v2/reply/action` — form body.

| Parameter | Type | Required | Meaning |
| --------- | ---- | -------- | ------- |
| `access_key` | str | APP only | APP token |
| `type` | num | yes | comment-area type code |
| `oid` | num | yes | comment-area object id (avid for videos) |
| `rpid` | num | yes | target comment rpid |
| `action` | num | no | default 0; `0` undo like, `1` like |
| `csrf` | str | cookie auth | = `bili_jct` |

`POST https://api.bilibili.com/x/v2/reply/hate` — same parameters; `action` `0` undo dislike,
`1` dislike. Liking clears an existing dislike and vice versa (stated in both sections).

Codes: `0`; `-101`, `-102`, `-111`, `-400`, `-404`, `-509`; `12002` comments closed,
`12004` like/dislike disabled, `12006` no such comment, `12009` bad type, `12011` invalid
like/dislike value.

`x/v2/reply/unaction` is **not present anywhere in the mirror** (grep over all 195 doc files).
The documented way to unlike is `action=0` on `/action`. Related state: comment object field
`action` = 0 none / 1 liked / 2 disliked, login required to see it
(`docs/comment/readme.md §评论条目对象`).

Adjacent operations in the same file, same parameter shape: `x/v2/reply/del` (`-403 权限不足`,
`12022` already deleted), `x/v2/reply/top` (`12029`, `12030`), `x/v2/reply/report`
(`reason` codes 0-17, `12008` already reported, `12019` reporting too fast).

### 3b. Deleting a comment — now implemented as `del-comment`

`POST https://api.bilibili.com/x/v2/reply/del` — form body. Cookie (`SESSDATA`) required.
Source: `docs/comment/action.md §删除评论` (mirror of `pskdje/bilibili-API-collect`, upstream taken down 2026-01).

| Parameter | Type | Required | Meaning |
| --------- | ---- | -------- | ------- |
| `type` | num | yes | comment-area code; `1` for a video thread |
| `oid` | num | yes | the **avid**, not the bvid |
| `rpid` | num | yes | comment to remove |
| `csrf` | str | yes | = `bili_jct` |

That is the complete list. There is no `root` field here, and passing one is the classic way to make the
endpoint answer `-404` and have the caller conclude the comment had moved. Only your own comment, or a
comment in a thread you moderate, can be deleted.

Codes: `0`; `-101`, `-102`, `-111`, `-400`, `-403 权限不足`, `-404`, `-509`; `12002` comments closed,
`12006` no such comment, `12009` bad type, `12022` already deleted. No retraction flag exists on this
endpoint, unlike `/action` (`action=0`) and `archive/like` (`like=2`), so a delete is final from the
client's side.

Read-back: the same three channels as posting, used inverted. Counting which channels actually answered
matters — "the feeds would not read" and "the feeds read and the comment was absent" are different findings,
and collapsing them would report a blocked read as a confirmed deletion. A first-page miss is stated as
scoped to the pages those channels serve, not as proof of removal.

## 4. Video like / unlike

`POST https://api.bilibili.com/x/web-interface/archive/like` — form body. Cookie (`SESSDATA`)
only. Source: `docs/video/action.md §点赞视频（web端）`.

| Parameter | Type | Required | Meaning |
| --------- | ---- | -------- | ------- |
| `aid` | num | one of aid/bvid | avid |
| `bvid` | str | one of aid/bvid | bvid |
| `like` | num | yes | `1` like, `2` undo like |
| `csrf` | str | yes | = `bili_jct` |

Codes: `0`; `-101`, `-111`, `-400`, `-403 账号异常`; `10003` no such archive, `65004` undo failed
(not liked), `65006` duplicate like.

There is no `x/web-interface/archive/like/cancel` and no `x/web-interface/archive/unlike` in the
mirror; unlike = `like=2`. Risk: `buvid3` must exist and be sane, otherwise risk control is
triggered (quoted in §buvid above).

State checks (read-only): `GET x/web-interface/archive/has/like` (`aid` or `bvid`, returns
`data` 0/1) with the caveat that it only reflects a recent like — "至少半年前点赞过的视频…结果就已经是 0",
issue #380 (`docs/video/action.md §判断视频近期是否被点赞（双端）`). APP-only dislike endpoint
`app.biliapi.net/x/v2/view/dislike` (`dislike` 0/1, codes 65005/65007) exists in the same file.
One-triple: `POST x/web-interface/archive/like/triple` (`aid`/`bvid` + `csrf`, `data.like/coin/fav/multiply`,
default 2 coins,收藏 into default folder, also gated on `buvid3`).

## 5. Coin

`POST https://api.bilibili.com/x/web-interface/coin/add` — form body. Cookie only.
Source: `docs/video/action.md §投币视频（web端）`.

| Parameter | Type | Required | Meaning |
| --------- | ---- | -------- | ------- |
| `aid` | num | one of aid/bvid | avid |
| `bvid` | str | one of aid/bvid | bvid |
| `multiply` | num | yes | coin count, documented cap 2 |
| `select_like` | num | no | `0` no like (default), `1` also like |
| `csrf` | str | yes | = `bili_jct` |

`data.like` (bool) reports whether the attached like succeeded — "已赞过则附加点赞失败".

Codes: `0`; `-101`, `-102`, `-104 硬币不足`, `-111`, `-400`, `-403 账号异常`; `10003` no such
archive; `34002` cannot coin your own video, `34003` illegal coin count, `34004` interval too
short, `34005` coin cap reached.

Duplicate coin behaviour: the docs give **no dedicated code** for "already coined"; the closest
documented outcomes are `34005 超过投币上限` and `34003 非法的投币数量`. Actual per-video total
coin cap (2 or more) is not stated. Flagged in Unknowns.

`select_part` — the parameter named in the task — does not appear anywhere in the mirror.
Neither `aid`/`bvid` plus `cid` appears in this endpoint's table, so coin-to-a-specific-part is
undocumented.

State check: `GET x/web-interface/archive/coins` → `data.multiply` (0 if none). Today's coin XP:
`GET x/web-interface/coin/today/exp` (cap 50 XP/day, `docs/login/member_center.md §查询每日投币获得经验数`).
APP variant `app.bilibili.com/x/v2/view/coin/add` needs `aid` only (no bvid), no csrf.

## 6. Favorites

### Add / remove a video from folders

Two documented endpoints. Source: `docs/video/action.md §收藏视频（Web端）` and `§收藏视频（双端）`.

`POST https://api.bilibili.com/x/v3/fav/resource/deal` — form body, cookie (`SESSDATA`).

| Parameter | Type | Required | Meaning |
| --------- | ---- | -------- | ------- |
| `rid` | num | yes | **avid** of the archive (not bvid, not media id) |
| `type` | num | yes | must be `2` (video) |
| `add_media_ids` | nums | optional | folder mlids to add to, comma-separated (`%2C`) |
| `del_media_ids` | nums | optional | folder mlids to remove from, comma-separated |
| `csrf` | str | yes | = `bili_jct` |
| `platform` | str | no | web sends `web`; docs mark the purpose as unclear |
| `eab_x`, `ramval`, `ga`, `gaia_source` | num/str | no | all marked 作用尚不明确 / 可能与停留时间相关 |

Response `data`: `prompt` (bool, "是否为未关注用户收藏?"), `ga_data`, `toast_msg`, `success_num`
— the last three flagged as unclear. Codes: `0`; `-101`, `-111`; `2001000 参数错误`.

Legacy/APP-shared endpoint `POST https://api.bilibili.com/medialist/gateway/coll/resource/deal`
takes the same `rid`/`type`/`add_media_ids`/`del_media_ids`/`csrf` but **requires `Referer` under
`.bilibili.com`** ("鉴权方式：Cookie方式时需要验证referer为 `.bilibili.com`域名下"), and documents a
richer code set: `-403 访问权限不足`, `10003` no such archive, `11010` content does not exist,
`11201` already favourited, `11202` already unfavourited, `11203` fav cap reached, `72010017` 参数错误.

Folder-scoped management (`docs/fav/action.md §管理收藏内容`): `x/v3/fav/resource/batch-del`,
`/copy`, `/move`, `/clean` — these use `resources={contentId}:{type}` pairs (type 2 video avid,
12 audio auid, 21 collection) plus `media_id`/`src_media_id`/`tar_media_id`, and `mid` for copy/move.

### Folder list

`GET https://api.bilibili.com/x/v3/fav/folder/created/list-all` — cookie `SESSDATA` or APP.
Source: `docs/fav/info.md §获取指定用户创建的所有收藏夹信息`.

| Parameter | Type | Required | Meaning |
| --------- | ---- | -------- | ------- |
| `up_mid` | num | yes | target user mid |
| `type` | num | no | `0` all (default), `2` video archives |
| `rid` | num | no | content id (avid for videos); then `fav_state` per folder tells whether it is inside |
| `web_location` | str | no | docs show `333.1387`, purpose unclear |

Response: `data.count`, `data.list[].{id (mlid), fid (raw id), mid, attr, title, fav_state, media_count}`,
`data.season` marked (？). `attr` is a bitmask: bit 0 private, bit 1 "not default folder"; the docs
write "其他有待补充". Codes: `0`, `-400`. Private folders of others need login. Note `x/v3/fav/*`
takes no `csrf` for reads. Related: `x/v3/fav/folder/add|edit|del` (`docs/fav/action.md`, `csrf`
required, `cover` URL is itself moderated), `x/v2/fav/video/favoured?aid=` → `data.favoured`.

Live check 2026-12-20 (operator account, 18 folders): the response carries `data.list` exactly as
transcribed above — the write client once read `lists` and silently saw nothing, fixed in 1.6.5.
The default folder had `attr=0`; `favoured` read-back confirmed an add even though `deal` answered
`success_num=0`, so the read-back, not the write response, is the truth.

## 7. Private messages

### Send

`POST https://api.vc.bilibili.com/web_im/v1/web_im/send_msg` — form body; auth cookie `SESSDATA`;
**documented as Wbi-signed**; marks the session as read as a side effect.
Source: `docs/message/private_msg.md §发送私信（web端）`.

| Parameter | Type | Required | Meaning |
| --------- | ---- | -------- | ------- |
| `msg[sender_uid]` | num | yes | must be your own mid |
| `msg[receiver_id]` | num | yes | mid when `receiver_type=1`, fan-club id when `2` |
| `msg[receiver_type]` | num | yes | `1` user, `2` fan group |
| `msg[msg_type]` | num | yes | only `1` text, `2` image, `5` are allowed by this endpoint |
| `msg[content]` | str | yes | JSON-stringified content, max 2000 bytes; text is `{"content":"..."}` |
| `msg[msg_status]` | num | no | always `0` |
| `msg[dev_id]` | str | yes | a UUIDv4 (docs give Python/JS/Java generators) |
| `msg[timestamp]` | num | yes | current UNIX seconds |
| `msg[new_face_version]` | num | no | `1` new emoji set; `0`/absent lets Bilibili transliterate `[doge]`→`[tv_doge]` |
| `csrf`, `csrf_token` | str | yes | both = `bili_jct` |
| `build`, `mobi_app` | num/str | no | client version / `web` |
| URL: `w_sender_uid`, `w_receiver_id`, `w_dev_id` | num/str | no | mirrors of body fields |
| URL: `w_rid`, `wts` | str | no (see note) | Wbi signature |

Response `data`: `msg_key` (64-bit id — beware JSON precision loss, docs warn about it),
`e_infos[]`, `msg_content`, `key_hit_infos.{toast,rule_id,high_text}` (a policy warning, e.g. fraud
notice when the text mentions payment).

Codes: `0`; `-3 系统错误`, `-101`, `-400`; `10005` msgkey not found; `21007` message too long;
`21015` only phone-bound accounts may message; `21020` too fast; `21026` cannot message yourself;
`21028` temporary outage; `21035` this type cannot be sent; `21037` bad image format;
`21041`/`21042` recall window/expired; `21046` throttled for 24 h; `21047` before the peer replies
or follows you may send **one** message; `25003` blocked by the peer's privacy settings;
`25005` peer is on your blacklist; `700013`/`700014` group errors.

The path spelled `message/send_msg` does not exist in the mirror; there is exactly one send
endpoint (Web). APP-era variants are not documented.

### Session list and unread counts

- `GET x/session_svr/v1/session_svr/get_sessions` — `session_type` required (1 user+system,
  2 unfollowed, 3 fan group, 4 all, 5 intercepted, 6 commercial, 7 all system, 8 strangers,
  9 followed+system), `group_fold`, `unfollow_fold`, `sort_rule` (1/2 session time desc,
  3 read time desc), `begin_ts`/`end_ts` (microseconds), `size` (default 20, max 100).
  Codes: `0`, `-101`, `-400`, `2 非法参数`. `docs/message/private_msg.md §获取指定类型会话列表`.
- `GET …/session_svr/single_unread` — `unread_type` 0/1/2/3 (3 needs `show_dustbin=1`),
  `show_unfollow_list`, `show_dustbin`; returns `follow_unread`, `unfollow_unread`,
  `dustbin_*`, `biz_msg_*_unread`, `custom_unread`. Default client cadence 2 min. `§获取未读私信数`.
- `GET …/session_svr/my_group_unread` → `data.unread_count`. `§获取未读粉丝团私信数`.
- `GET …/session_svr/new_sessions` (default cadence 20 s), `session_detail`, and writes
  `update_ack` (mark read), `remove_session`, `set_top`, `update_intercept`,
  `batch_update_dustbin_ack`, `batch_rm_dustbin`; the last group needs `csrf` **and** `csrf_token`.
- History: `GET svr_sync/v1/svr_sync/fetch_session_msgs` (`talker_id`, `session_type`, `size`
  ≤2000, `begin_seqno`/`end_seqno`, `sender_device_id`). The docs note it still returns recalled
  message bodies (`msg_status=1`) — a design flaw, and a reason not to rely on recall for cleanup.

Session object fields worth implementing against: `unread_count`, `ack_seqno`, `max_seqno`,
`session_ts`, `is_follow`, `is_intercept`, `is_trust`, `can_fold`, `system_msg_type`.

## 8. Publishing a dynamic

No `x/polymer/web-dynamic/v1/submit` exists in the mirror (grep over all doc files). Two create
endpoints are documented, plus image upload, draft publishing, deletion.

### Text-only (legacy but current in docs)

`POST https://api.vc.bilibili.com/dynamic_svr/v1/dynamic_svr/create` — the docs label the body
`multipart/form-data` (their own examples post urlencoded; see Unknowns).
Source: `docs/dynamic/publish.md §发表纯文本动态`.

| Parameter | Type | Required | Meaning |
| --------- | ---- | -------- | ------- |
| `dynamic_id` | num | yes | `0` for a new post |
| `type` | num | yes | `4` for plain text |
| `rid` | num | yes | `0` |
| `content` | str | yes | text; `@name` tokens pair with `at_uids`/`ctrl` |
| `up_choose_comment`, `up_close_comment` | num | no | comment visibility options, examples use `0` |
| `extension` | json | no | LBS/location payload |
| `at_uids` | str | no | comma-separated mids |
| `ctrl` | array | no | `[{location,type:1,length,data:"<mid>"}]` — highlight offsets in runes |
| `csrf`, `csrf_token` | str | no (both = `bili_jct`) | docs mark 非必要; keep both |

Response `data`: `dynamic_id`, `dynamic_id_str`, `result`, `create_result`, `errmsg` (server-side
trace). Only `0` is documented as a code; there is no documented captcha path for this endpoint.

### Rich dynamic (images, topic, options) — the web client's endpoint

`POST https://api.bilibili.com/x/dynamic/feed/create/dyn?csrf=<bili_jct>` — body
`application/json`. Source: `docs/dynamic/publish.md §发表复杂动态`.

| Parameter | Type | Required | Meaning |
| --------- | ---- | -------- | ------- |
| URL `csrf` | str | yes | = `bili_jct` |
| `dyn_req.scene` | num | yes | `1` plain text (docs say "实际同 2"), `2` with images, `4` repost |
| `dyn_req.content.contents[]` | obj[] | no | `{raw_text, type, biz_id}` ordered rich-text nodes; node types per `docs/opus/rich_text_nodes.md` |
| `dyn_req.pics[]` | obj[] | no | `{img_src, img_width, img_height, img_size}` — max 9 images |
| `dyn_req.topic` | obj | no | `{id (required), name, from_source, from_topic_id}` — the topic-carrying variant |
| `dyn_req.option` | obj | no | `{up_choose_comment, close_comment}`; absent = comments open |
| `dyn_req.meta` | obj | no | `{app_meta:{from:"create.dynamic.web", mobi_app:"web"}}` |
| `dyn_req.upload_id` | str | no | client-generated: `mid`+`<unix seconds>`+`<4 random digits>` joined by `_` |
| `dyn_req.attach_card` | obj | no | live reservation etc., unclear |

Response `data`: `dyn_id`, `dyn_id_str`, `dyn_type` (1 repost, 2 image+text), `dyn_rid`, `result`,
`message`; presence of `data.share_window` indicates the cookie had no `buvid3`.
Codes: `0`, `-101`, `4126021` no phone bound → cannot post.

### Image upload for dynamics

`POST https://api.bilibili.com/x/dynamic/feed/draw/upload_bfs` — `multipart/form-data`:
`file_up` (jpg/png/gif), `category` (`daily` default, `draw`, `cos`), `biz` (`new_dyn`), `csrf`
(required). Response `data.image_url/image_width/image_height/img_size`. Constraint: non-`daily`
images must exceed 420 px in both dimensions. Codes: `0`, `4100001` 参数错误, `-101`.
`docs/dynamic/publish.md §为图片动态上传图片`.

### Repost

Only `scene: 4` plus response `dyn_type: 1` are documented; the payload for the reposted target
(`dynamic_id` of the origin, comment of the repost) is **not** documented anywhere in the mirror.
See Unknowns.

### Delete / drafts / like

Implemented as `bili_write.py del-dynamic` (the legacy form below, because that is the family this
bundle's `create` already posts to). The recall path under §7 is **not** implemented, and the 120-second
window recorded there is the reason it is close to useless as cleanup.

- `POST https://api.bilibili.com/x/dynamic/feed/operate/remove` — URL `csrf` (required),
  optional `platform`; JSON body `{dyn_id_str, dyn_type?, rid_str?}`. Codes `0`, `-101`, `-111`,
  `-400`, `4101001` 参数错误, `4101144` can only delete own dynamic.
  `docs/creativecenter/opus.md §删除动态`.
- Legacy `POST api.vc.bilibili.com/dynamic_svr/v1/dynamic_svr/rm_dynamic` — form
  `{dynamic_id, csrf_token, csrf}`; codes `0`, `-101`, `500404` already deleted,
  `500406` not yours. `docs/dynamic/action.md §删除动态 (旧版)`.
  **Live measurement 2026-12-26:** deleting an own text dynamic returned `code 0` with `data: {}`, and a
  *second* delete of the same `dynamic_id` returned `code 0` / `data: {}` again — **not** `500404`. The
  endpoint is idempotent, so `code 0` cannot distinguish "just removed" from "was already gone, or never
  existed". Do not treat it as proof of removal, and do not use a repeat call as a confirmation either.
  The transcribed `500404`/`500406` were not observed on this path.
- Read-back channel for that delete: `GET api.bilibili.com/x/polymer/web-dynamic/v1/feed/space` with
  `host_mid` (plus `timezone_offset=-480&features=itemOpusStyle`). Measured 2026-12-26 **with a logged-in
  cookie and no WBI signature** — `code 0`, `data.items[].id_str`, `has_more`, `offset`. The upstream
  `docs/dynamic/space.md` says an *unauthenticated* call needs `buvid3` + WBI + the `dm_img` risk set, and
  warns the endpoint has "奇奇怪怪的校验"; the authenticated form behaved cleanly on one page. One page is
  enough to confirm the id a moment earlier `create` returned, since it would head the feed. Implemented as
  the `del-dynamic` read-back.
- Drafts: `POST …/dynamic_draft/v1/dynamic_draft/publish_now` (`draft_id`, `csrf`),
  `POST …/dynamic_draft/rm_draft` (`draft_id`, `csrf_token`; code `4120015` system error).
- Like/unlike: `POST x/dynamic/feed/dyn/thumb?csrf=` with JSON `{dyn_id_str, up}` where `up`
  `0` toggle, `1` like, `2` unlike (legacy `dynamic_like/v1/dynamic_like/thumb`, form-encoded);
  codes `0`, `-101`, `-111`, `4100001`. Top/untop: `x/dynamic/feed/space/set_top`, `/rm_top`
  (`{dyn_str}` JSON, `csrf` in query, `buvid3` must be non-empty for `set_top`).

## 9. Modifying user profile

Only the signature has a documented write endpoint.

`POST https://api.bilibili.com/x/member/web/sign/update` — form body. Auth cookie `SESSDATA`
(or APP `access_key`). Source: `docs/login/member_center.md §修改个人签名`.

| Parameter | Type | Required | Meaning |
| --------- | ---- | -------- | ------- |
| `access_key` | str | APP only | APP token |
| `user_sign` | str | no | new signature, max 70 chars; empty/omitted deletes it |
| `csrf` | str | cookie auth | = `bili_jct` |

Behaviour stated in the docs: the change is **not immediate** — it queues for review
("修改签名不会立即生效，会等待审核队列稍后生效"). Codes: `0`, `-101`, `-111`,
`40015` sensitive words, `40021` emoji images not allowed, `40022` too long. No captcha is
documented for this endpoint.

Read side for verification: `GET x/member/web/account` → `uname`, `userid`, `sign`, `birthday`
(`YYYY-MM-DD`), `sex` (`男|女|保密`), `nick_free`, `rank`
(`docs/login/member_center.md §获取我的信息`). Logged-in space view: `GET x/space/myinfo`
(`docs/user/info.md §登录用户空间详细信息`).

Nickname: only a **check** endpoint is documented, `passport.bilibili.com/web/generic/check/nickname`
(`nickName`, ≤16 chars), and the file marks it 已失效 — it now returns `{"code":0}` for any input
(`docs/user/check_nickname.md`). Its historical code table (2001 taken, 40002 sensitive, 40004 bad
characters, 40005 too long, 40006 too short, 40014 exists) is therefore historical only.

Sex / birthday / nickname **update endpoints are absent from the mirror**: no `webuinfo`, no
`uinfo/edit`, nothing matching those names in any of the 195 doc files. Do not guess one; see
Unknowns. Avatar change is also undocumented (`docs/misc/picture.md` covers image-format
parameters, not an upload-for-avatar endpoint).

## 10. Video submission (upload) — skeleton and complexity

Scope here is deliberately a flow, not a parameter inventory. Primary source:
`docs/creativecenter/upload.md`; audit status from `docs/creativecenter/videos.md`.

Flow:

1. Optional `GET https://member.bilibili.com/preupload?r=probe` → `lines[]` with `os=upos`,
   `probe_url`, `query` (`upcdn`, `zone`) — pick an upload node.
2. Cover: `POST https://member.bilibili.com/x/vu/web/cover/up?ts=<ms>` with form fields `csrf`
   and `cover` = base64 data URI of the image → `data.url`. The docs note uploaded images appear
   not to be garbage-collected.
3. Pre-upload: `GET https://member.bilibili.com/preupload?name=<file>&r=upos&profile=ugcfx/bup`
   (optional `size`, `probe_version`, `upcdn`, `zone`, `ssl`, `version`, `build`, `webVersion`)
   → `auth` (header credential, **5-day validity**), `biz_id` (this becomes the `cid` used in
   step 7), `chunk_size` (10 MiB in the example), `endpoint`, `endpoints[]`, `upos_uri`,
   `put_query`, `threads`, `chunk_retry`, `chunk_retry_delay`, `timeout`.
4. Initiate multipart: `POST https:{endpoint}/{path of upos_uri}` with query
   `uploads=` (must be present or 404), `output=json`, `profile`, `filesize`, `partsize`,
   `biz_id`; header `X-Upos-Auth: <auth>` → `upload_id`, `bucket`, `key`.
5. Parts: `PUT` the same URL with `partNumber` (1-based), `uploadId`, `chunk` (0-based),
   `chunks` (= ceil(filesize/chunk_size)), `size`, `start`, `end`, `total`, body
   `application/octet-stream`. Reply is the literal text `MULTIPART_PUT_SUCCESS` and an `etag`.
6. Finalize: `POST` same URL with `output=json`, `name`, `profile`, `uploadId`, `biz_id` and JSON
   body `{parts:[{partNumber,eTag}]}` — "按实际上传顺序而不是分块序号顺序". Optional verification
   `GET` of the object (fails with HTTP 403 `AUTH_TS_GT_5DAY` after 5 days).
7. Submit the archive: `POST https://member.bilibili.com/x/vu/web/add/v3?ts=<ms>&csrf=<bili_jct>`
   with JSON `{videos:[{filename,title,desc,cid}], title (≤80), copyright (1 original / 2 reprint),
   tid, human_type2, tag (≤10, comma-joined), desc_format_id (9999 = plain text), desc (≤2000),
   desc_v2, recreate, dynamic, interactive, act_reserve_create, no_disturbance, no_reprint,
   subtitle{open,lan}, dolby, lossless_music, up_selection_reply, up_close_reply, up_close_danmu,
   web_os (3), is_only_self, topic_id, mission_id, is_360, neutral_mark, cover, cover43}`
   → `data.aid`, `data.bvid`. Editing: `POST x/vu/web/edit` (same shape + `aid`).
   Supporting calls: `x/vupre/web/archive/types/predict` (partition guess; `tid` is now
   effectively forced to the first prediction), `x/vupre/web/archive/human/type2/list`,
   `x/vupre/web/tag/recommend`, `x/vupre/web/topic/type|search`, `x/vupre/web/topic/tag/check`,
   `x/vupre/web/archive/desc/format`, `x/vupre/web/tpls` + `tpl/update`.
8. Review status: `GET https://member.bilibili.com/x2/creative/web/archives/sp?pn=&ps=` →
   `data.arc_audits[].Archive.{aid,bvid,title,state,state_desc,reject_reason,reject_reason_url,
   dtime,ptime,online_time,had_passed}` and `data.page.{pn,ps,count}`. The docs warn that most
   fields in this listing come back as empty/zero placeholders and that real content should be
   fetched through normal public endpoints — so treat this as a status poller, not a metadata source.

Complexity assessment (mine, based on the docs' own words "整个上传流程较为复杂" and the shape of
the flow above): **highest of everything in this file.** Reasons:

- Four different transports/auth contexts: cookie `SESSDATA` + `bili_jct` on `member.bilibili.com`,
  header `X-Upos-Auth` on the CDN host, a non-JSON `MULTIPART_PUT_SUCCESS` text protocol, and
  HTTP-level failures (403/404) instead of `code` fields.
- Multipart state (`upload_id`, `biz_id`, per-part `etag`) must be carried across steps, and part
  bookkeeping (order of `parts`) is easy to get wrong; retry semantics (`chunk_retry`,
  `chunk_retry_delay`) come from the server, not from the caller.
- Multi-part P (分P) means the submission JSON must keep `videos[]` in order and reuse the `cid`
  returned by pre-upload.
- Asynchronous review with undocumented `state` code values in this mirror (the table lists the
  field but not its meanings) — no reliable machine-readable verdict, only `reject_reason` text.
- Uploads are not free to undo: the docs say uploaded objects and cover images are not
  auto-removed, and there is no documented cancel-delete for an uploaded blob; a failed submission
  leaves orphan blobs. Deletion of a submitted archive is not documented in `upload.md`.
- Recommendation: implement this last, behind a hard dry-run, and treat any partial upload as a
  billable-to-the-user side effect.

---

## Risk controls to respect

Implementation requirements, each traceable to a documented signal:

1. **Dry-run is the default.** Nothing may be sent unless the caller passes an explicit
   confirmation. All request bodies must be printed with `csrf`, `SESSDATA`, `bili_jct`, `msg_key`
   and cookie headers redacted — the upstream README itself demands desensitization of exactly
   those cookies (`README.md` warning item 6).
2. **Stop on captcha, never solve.** On `12015` (comment captcha required) or a response
   containing `need_captcha: true`, or on any `-352` that carries `data.v_voucher` / header
   `x-bili-gaia-vvoucher`, abort the operation and tell the human to finish verification in a
   browser. Do not automate geetest: the docs refuse to document it and note that a voucher can be
   redeemed only once, and that not all risk controls can be cleared this way
   (`docs/misc/sign/v_voucher.md §简述`).
3. **Never retry a rejected write blindly.** `-412` means the client IP is flagged and `-509`/`-799`
   mean the caller is already over the limit; a retry makes it worse (`docs/misc/errcode.md §请求类`).
   Classify these as terminal for the current run, with an operator-visible message.
4. **Per-operation pacing, minimums taken from the docs:**
   - comments: assume a hard floor of tens of seconds between posts; `12051` (flooding) or `-509`
     is terminal, not retryable. The same text may not be re-posted.
   - coin: `34004` (interval too short) and `34005` (cap) are terminal; `multiply ≤ 2`, daily coin
     XP cap 50, and `34002` forbids coining your own upload.
   - favourites: `11201`/`11202` mean the state already matches, so check
     `x/v2/fav/video/favoured` or `list-all` + `rid` first and treat "already done" as success.
   - private messages: `21047` means at most one message to a stranger until they reply or follow
     you — pre-check `get_sessions`/`is_follow` and refuse locally; `21046` is a 24-hour cool-off,
     so record it and stop for the day; keep unread polling at the documented cadences (2 min for
     `single_unread`, 20 s for `new_sessions`) instead of hammering.
   - dynamics: one publish per run unless the operator asks again; `4126021` (no phone bound) is a
     configuration error, not a retry case.
   - profile: signature changes go into a review queue, so read back with
     `x/member/web/account`/`x/space/myinfo` and report "queued", not "applied".
   - uploads: no automated retry across the preupload→parts→finalize→submit chain without operator
     consent, because each attempt can leave orphaned blobs.
5. **Verify writes by reading back**, not by trusting `code 0`: comment via
   `x/v2/reply/wbi/main` or `x/v2/reply/reply` (note the docs' own warning that a fresh comment may
   not be visible to others — `state 17` "被阿瓦隆系统隐藏" and `web_selection` filtering mean
   "accepted but invisible" is a real outcome, so a read-back mismatch is an error, not a pass).
   `x/web-interface/archive/has/like` is explicitly unreliable for older likes; use
   `archive/coins` and `fav/video/favoured` instead where they exist.
6. **Send the identity the endpoints ask for:** `buvid3` (and `b_nut`) present and plausible for
   like/coin/triple and `set_top`; `Referer: https://www.bilibili.com/` for
   `medialist/gateway/coll/resource/deal` and for Wbi-signed reads; a browser-like `User-Agent`
   (the buvid docs warn against UA strings containing `curl`/`python`/`awa`); Wbi only where the
   docs demand it (`send_msg`, comment reads), with cached daily `img_key`/`sub_key`.
7. **Rate-limit the *local* client too.** A single shared token bucket per host
   (`api.bilibili.com`, `api.vc.bilibili.com`, `member.bilibili.com`) plus a per-account budget
   per operation, and a global kill switch that stops the run after the first risk code.
8. **No credential material in logs or fixtures.** Cookies loaded from a file must be reloaded,
   never printed, and any sample output committed to this repo must be scrubbed
   (`SESSDATA`, `bili_jct`, `access_key`, `msg_key`, `auth` from preupload).

---

## Unknowns

Fields or endpoints the mirror does not document, or documents inconsistently. None of these were
verified against live traffic.

1. `x/v2/reply/unaction` — absent from all 195 doc files; only `/action` with `action=0` is
   documented. Whether `/unaction` exists is unknown.
2. `x/web-interface/archive/like/cancel` (and `archive/unlike`) — absent; only `like=2` on `/like`
   with error `65004 取消点赞失败`.
3. Comment `reply` parameter — no request parameter named `reply` exists in the docs; the nesting
   triple is `root`/`parent`/`dialog`. Whether the web UI posts a `reply` alias is unknown.
4. Captcha **solving** for comments — `12015` and `data.need_captcha` exist, but no captcha
   request/verify parameters for `x/v2/reply/add` are documented. The exit-code set of this repo's
   `bili_post.py` treats `12020` as a captcha code; `12020` appears nowhere in the mirror.
5. Coin: no "already coined this video" code; the per-video total coin limit is unstated
   (`34005` only says cap reached). `select_part` is undocumented; `cid` is not a parameter of
   `coin/add`.
6. `x/v3/fav/resource/deal` optional fields `platform`, `eab_x`, `ramval`, `ga`, `gaia_source` —
   the docs mark them 作用尚不明确. `data.success_num`, `data.ga_data`, `data.toast_msg` likewise.
   Whether `rid` accepts bvid is not stated (the table says avid).
7. Folder `attr` bitmask: only bits 0 and 1 are documented ("其他有待补充").
8. Dynamic create: the docs' `type` for `x/v2/reply/add`-adjacent comment of a dynamic
   (comment area `type=17` for text dynamics, `11` for image dynamics) is annotated "来源不明".
   Repost payload (`scene=4`) has no documented target-field or comment-field schema.
   `x/polymer/web-dynamic/v1/submit` is not documented at all.
9. Dynamic `create` body encoding: heading says `multipart/form-data`, examples send
   `application/x-www-form-urlencoded`. Contradiction unresolved.
10. Profile: no endpoint for nickname, gender, birthday, or avatar update; `check_nickname` is
    marked dead. Whether the profile editor uses a captcha-protected `safecenter` flow is unknown
    — `recaptcha_*`/`gee_*` fields are documented only for login and password/SMS flows.
11. `code 3` as "permission" — not present in the docs; only `-3 API 校验密匙错误` and `2 非法参数`.
    `-403` is overloaded (访问权限不足 vs 账号异常), so code alone does not tell whether the
    account or the request failed.
12. `send_msg`: the section says Wbi is required, yet lists `w_rid`/`wts` as 非必要, and marks
    `w_sender_uid`/`w_receiver_id`/`w_dev_id` as 非必要. Which of the two are actually enforced is
    unknown. Response `key_hit_infos.rule_id` meanings are "有待补充".
13. Private-message `notify_code` format is only partly described ("详细信息有待补充"); session
    object `status` and `user_label` unclear.
14. Upload: `biz_id`, `put_query`, `profile`, `expose_params` semantics are guesses in the docs;
    `arc_audits[].Archive.state` / `state_desc` code values are not enumerated; there is no
    documented way to delete an uploaded-but-unsubmitted blob, nor a documented upload-side
    captcha. Error codes for `x/vu/web/add/v3` beyond `-101/-111/-400` are not listed.
15. Wbi: `docs/misc/sign/wbi.md` says keys rotate daily but also notes hardcoded keys in JS bundles
    and SSR `__INITIAL_STATE__` copies whose validity is "尚不明确"; `bili_ticket` and
    `x-bili-gaia-vtoken` interaction with write endpoints is not documented.
16. Nothing here reflects Bilibili changes after the 2026-01 snapshot; the mirror itself warns
    "部分文档较旧，修改与更新没有跟进" (`README.md §参与贡献` caveats).

## Following feed, first live measurement (2026-12-19)

`x/polymer/web-dynamic/v1/feed/all`, WBI-signed, logged-in cookie, one page
(`timezone_offset=-480&page=1&features=itemOpusStyle`). Everything above this line was
transcribed from the upstream mirror; this section is what the endpoint actually returned.

- `data.items[]` carries `id_str`, `type` (e.g. `DYNAMIC_TYPE_WORD`), `basic`, `visible`,
  and `modules`. **`modules` is a dict keyed by module name** — `module_author`,
  `module_dynamic`, `module_stat`, `module_interaction`, `module_more`, … — not a list.
  Iterating it yields the string keys; the 1.6.1 parser died on exactly that.
- The poster's name is `modules.module_author.name` (a plain string). The old
  `module_dynamic.desc.user.name` path does not exist in the live answer; `module_dynamic.desc`
  was `null` on the observed post.
- `modules.module_dynamic.major` is a dict with a `type` string and one populated slot among
  `archive`, `opus`, `draw`, `article`, `live`, …; the rest are `null`. A video post fills
  `archive` (`bvid`, `title`, `aid`, `stat`); the observed text post filled `opus`
  (`summary.text`, `rich_text_nodes`) and left `archive: null`.
- Paging: `has_more` is a bool and `offset` a string, as the transcription said.
- The observed page held one item, a text post. So the first live round exercised the
  "no parsable videos" path, not the archive path; the archive path is pinned by the offline
  suite using this same dict shape.
- No risk-control answer on this call (`code 0`, no `v_voucher`). One call, one page; nothing
  here establishes rate limits.
