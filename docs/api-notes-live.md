# B 站直播接口规格笔记（live）

> 本文只做规格摘录，不含可运行代码。所有 URL / 字段 / 行号均取自文档镜像，
> **未向 bilibili.com 发出任何请求**；文中出现的 api.live.bilibili.com 等地址是文档原文里的端点名称。

## 来源与校验

| 项 | 值 |
| --- | --- |
| 主来源 | `pskdje/bilibili-API-collect` @ `master`（仓库 description 自述：上游 `SocialSisterYi/bilibili-API-collect` 已删，基础内容 2026-01-25 同步到 master；`main` 只用于额外外部资源存档 → **用 master**） |
| 该仓库状态 | `archived: true`，`pushed_at: 2026-01-28`，`default_branch: main` |
| 取回目录 | `docs/live/`（GitHub contents API，`?ref=master`，共 19 个 .md） |
| 交叉校验 | `afiuh/bilibili-api-collect` @ `main`：同样 19 个文件，逐文件 SHA-256 **全部 identical**（无缺无多） |
| 附带发现 | `pskdje@master` 里 `docs/live/` 之外含 live 端点正文的只有 `docs/clientinfo/ip.md`、`docs/electric/monthly.md`、`docs/misc/time_stamp.md`、`docs/user/medals.md`（零星引用，无新直播端点）；另有 `grpc_api/bilibili/live/**` 两个 .proto（见 §2.4） |
| 抓取时间 | 2026-12-12 |

`docs/live/` 实际文件（bytes / lines，master 与 main 的 blob sha 相同）：

| 文件 | bytes | lines | 本文用到 |
| --- | --- | --- | --- |
| info.md | 44353 | 1269 | ✔ 直播间信息 |
| message_stream.md | 209905 | 7543 | ✔ WebSocket 信息流 |
| danmaku.md | 50033 | 1828 | ✔ 弹幕读/写 |
| user.md | 46311 | 1248 | ✔ 观看时长、签到、贡献榜 |
| recommend.md | 34038 | 717 | ✔ 主页推荐房间列表 |
| manage.md | 26440 | 742 | 开播/关播（主播侧，本文仅索引） |
| guard.md | 23180 | 592 | 大航海榜单（索引） |
| follow_up_live.md | 14849 | 317 | ✔ 关注主播直播列表 |
| live_vote.md | 12054 | 470 | 直播投票（索引） |
| live_bill.md | 11217 | 328 | 主播账单（未用） |
| live_replay.md | 66156 | 2147 | 回放/切片（未用，主播侧） |
| emoticons.md | 30735 | 927 | ✔ 房间表情（发弹幕相关） |
| live_stream.md | 5794 | 156 | ✔ playUrl |
| live_area.md | 6902 | 210 | ✔ 分区列表 |
| silent_user_manage.md | 6853 | 219 | ✔ 禁言（风控信号） |
| gift.md | 6231 | 191 | 礼物面板（索引） |
| live_data.md | 4010 | 183 | 场次数据（索引） |
| report.md | 1479 | 66 | ✔ 心跳上报 |
| redpocket.md | 3946 | 126 | 天选红包（索引） |

引用格式：`docs/live/<file>.md §<小节名> (L<行号>)`，行号按上表那份 master 副本。

---

## 0. 先解决房号问题：room_id / short_id / roomid / real_roomid / rid

文档本身命名不一致，**必须按端点逐个确认**。归档里**不存在 `rid`、`brid`、`short_roomid`**
这几个字段名（对 19 个文件全量检索为 0 命中）——网上常见的那些库里的 `rid` 说法在本档没有出处。

| 名字 | 文档说的含义 | 出处 |
| --- | --- | --- |
| `room_id`（get_info 入参） | 「直播间号」，**可以为短号** | info.md §获取直播间信息 (L13) |
| `room_id`（get_info 返回） | 直播间**长号**；`short_id` 为短号，`0` = 无短号 | info.md (L31-L32) |
| `id`（room_init 入参） | 目标直播间号（**短号**） | info.md §获取房间页初始化信息 (L302) |
| `room_id` / `short_id`（room_init 返回） | **真实 id** / 短号（示例 `id=76` → `room_id=14073662`, `short_id=76`） | info.md (L319-L320, L338-L355) |
| `mid`（getRoomInfoOld 入参） | 主播 mid，不是房号；返回 `roomid` = 直播间id（**短号**） | info.md §获取用户对应的直播间状态 (L230, L254) |
| `room_ids`（getRoomBaseInfo 入参） | 直播间**短 ID**，可重复传参批量取；返回按**长 ID** 作键 | info.md §获取直播间基本信息 (L543, L565, L571) |
| `id`（getDanmuInfo 入参） | 直播间**真实 id** | message_stream.md §获取信息流认证秘钥 (L19) |
| `roomid`（WS 认证包） | 加入房间的 id，**直播间真实 id** | message_stream.md §认证包 (L185) |
| `roomid`（POST msg/send） | 「直播间id」（示例用长号 `1899237171`） | danmaku.md §发送直播弹幕 (L1723, L1768) |
| `roomid`（gethistory） | 直播间**短 ID** ← 与 msg/send 同名字不同口径 | danmaku.md §获取直播间最近历史弹幕 (L326) |
| `roomid` / `real_roomid`（NOTICE_MSG） | 目标直播间**短号** / 目标直播间**真实 ID** | message_stream.md §通知消息 (L2016-L2017) |
| `roomid`（SUPER_CHAT_MESSAGE） | 「直播间房间号（**非短号**）」；同包内 `anchor_roomid` 备注「包含短号」 | message_stream.md (L1238, L1284) |
| `roomid`（PREPARING / ROOM_REAL_TIME_MESSAGE_UPDATE）/ `room_id`（ROOM_CONTENT_AUDIT_REPORT） | 文档明写「**未知是真实ID还是短号**」 | message_stream.md (L2143, L2237, L4130) |
| `room_id`（GetEmoticons） | 直播间**长号**，「只支持 room_id 不支持 short_id」 | emoticons.md §获取直播间的表情包 (L16) |
| `cid`（playUrl 入参 / PLAYURL_RELOAD） | 目标**真实**直播间号（非短号）/ 直播间真实id | live_stream.md (L13)；message_stream.md §播放链接刷新 (L2293) |
| `roomid` vs `room_id`（禁言类） | `AddSilentUser`/`GetSilentUserList` 用 `room_id`，`del_room_block_user` 用 `roomid`，文档特别提示「该接口名称没有 `_`」 | silent_user_manage.md (L17, L75, L182) |

结论（给实现的硬规则）：**先调 `room/v1/Room/room_init?id=<短号>` 拿到 `room_id`（真实/长号），
此后 WS 认证包、发弹幕、表情、playUrl 一律用长号；只有 `getRoomBaseInfo(room_ids=)`、`gethistory(roomid=)`
按文档写的是短号。** 遇到 `live_status`/榜单类字段时不要猜，见 §5 的对照。

---

## 1. 直播间信息（读）

### 1.1 存在的端点

| 端点 | 方法 | 关键入参 | 认证 / Wbi | 主要返回 | 出处 |
| --- | --- | --- | --- | --- | --- |
| `api.live.bilibili.com/room/v1/Room/get_info` | GET | `room_id`（可短号） | **文档未标注认证方式**（未写 Cookie/未写 Wbi） | 见下表「get_info 字段」 | info.md §获取直播间信息 (L3-L66) |
| `…/room/v1/Room/room_init` | GET | `id`（短号） | 未标注 | `room_id`(真实)、`short_id`、`uid`、`live_status`、`is_hidden`、`is_locked`、`encrypted`、`pwd_verified`、`need_p2p`、`is_sp`、`special_type`、`live_time`（未开播为 `-62170012800`）；`code 60004` 直播间不存在 | info.md §获取房间页初始化信息 (L292-L334) |
| `…/room/v1/Room/getRoomInfoOld` | GET | `mid`（主播 mid） | 未标注 | `roomStatus` 0无房间/1有房间、`roundStatus` 轮播、`live_status` 0未开播/1直播中、`url`、`title`、`cover`、`online`(人气，**值为上次直播时刷新**)、`roomid`(短号)、`online_hidden` | info.md §获取用户对应的直播间状态 (L220-L256) |
| `…/xlive/web-room/v1/index/getRoomBaseInfo` | GET | `req_biz=web_room_componet`（必要）、`room_ids`（短ID，可重复 → 批量） | 未标注 | `data.by_room_ids` 以**长ID**为键、**按键名降序排序**；含 `title`/`area_id`/`area_name`/`parent_area_*`/`uid`/`uname`/`cover`/`background`/`tags`(逗号分隔)/`attention`/`online`/`short_id`/`live_status` 0/1/2/`live_time`(`yyyy-MM-dd HH:mm:ss`) | info.md §获取直播间基本信息 (L526-L592) |
| `…/room/v1/Room/get_status_info_by_uids` | GET / POST | GET：`uids[]`；POST：JSON `{"uids":[…]}`（按主播 mid 批量） | **认证方式：无（无需添加 Cookie）** (L672) | 每 mid → `room_id`(实际房间号)、`short_id`、`live_status` 0/1/2、`live_time`(秒，未开播 0)、`online`、`area`/`area_name`/`area_v2_id`/`area_v2_name`/`area_v2_parent_*`、`tag_name`/`tags`、`cover_from_user`、`keyframe`、`hidden_till`「直播间隐藏信息」、`lock_till`「直播间封禁信息」、`broadcast_type` 0普通/1手机 | info.md §批量查询直播间状态 (L666-L729) |
| `…/xlive/web-room/v2/index/getRoomPlayInfo` | GET | `room_id`(必要)、`protocol` 0 http_stream/1 http_hls、`format` 0 flv/1 ts/2 fmp4、`codec` 0 AVC/1 HEVC（逗号分隔多选）、`qn`、`platform=web`、`ptype=8`、`dolby=5`、`panorama=1`、`only_audio` | **认证方式：无（无需添加 Cookie）** (L804) | `room_id`(L836)/`short_id`(L837)/`uid`(L838)、`is_hidden`「直播间是否被隐藏」(L839)、`is_locked`(L840)、`live_status` 0/1/2 (L842)、`hidden_till`「隐藏结束时间」(L843)、`lock_till`「封禁结束时间」秒级 (L844)、`encrypted`「直播间为加密直播间」(L845)、`pwd_verified` (L846)、`live_time` 本次开播秒级时间戳 (L847)、`room_shield`(L848)、`all_special_types`(L849)、`playurl_info.playurl.*`（`cid`=房号、`g_qn_desc`、`stream[].format[].codec[]` 里 `base_url`/`url_info[].host+extra`/`stream_ttl`） | info.md §获取直播间信息（第二个同名小节, L798-L1090） |
| `…/live_user/v1/Master/info` | GET | `uid`（主播 mid） | 未标注 | `info.uid/uname/face/official_verify/gender`、`follower_num`、**`room_id` = 直播间id（短号）**、`medal_name`、`glory_count`、`pendant`、`room_news`、`exp.master_level`；`link_group_num` 作用尚不明确 | info.md §获取主播信息 (L376-L411) |
| `…/live_user/v1/UserInfo/get_anchor_in_room` | GET | `roomid`（**可以为短号**） | 未标注 | `info.uid/uname/face/rank/platform_user_level/official_verify/vip_type/gender`、`data.{info,level,san}` (L1140-L1142)，`san` 备注「**12满分**」（不是分钟）；`info.rank` 是「主播排名」字符串 (L1153)；`code 0`，**「直播间不存在也为 0」** (L1129) | info.md §获取直播间主播信息 (L1109-L1159) |
| `…/room/v1/Room/playUrl` | GET | `cid`（真实房号，非短号）、`platform` h5/web、`quality` 或 `qn` 任选 | 未标注 | `current_qn`/`current_quality`/`accept_quality`/`quality_description`/`durl[].url`；`code 19002003` 房间信息不存在 | live_stream.md §根据真实直播间号获取直播视频流 (L1-L40) |

清晰度代码表在 info.md §清晰度代码 (L786-L796)：`30000 杜比 / 20000 4K / 10000 原画 / 400 蓝光 / 250 超清 / 150 高清 / 80 流畅`。

### 1.2 `get_info` 返回字段（最常用的一版）

info.md (L26-L66)，`code`：`0` 成功 / `1` 不存在：

| 字段 | 含义 / 备注 |
| --- | --- |
| `uid` | 主播 mid (L30) |
| `room_id` / `short_id` | 长号 / 短号，`short_id=0` 表示无短号 (L31-L32) |
| `attention` | 关注数量 (L33) |
| `online` | 观看人数 (L34) |
| `is_portrait` | 是否竖屏 (L35) |
| `description` | 描述 (L36) |
| `live_status` | **0 未开播 / 1 直播中 / 2 轮播中** (L37) |
| `area_id` / `parent_area_id` / `parent_area_name` / `area_name` / `old_area_id` | 分区与父分区 (L38-L53) |
| `background` / `user_cover` / `keyframe` | 背景图片链接 (L42) / 封面 (L44) / 关键帧「用于网页端悬浮展示」(L45) |
| `live_time` | 直播开始时间 `YYYY-MM-DD HH:mm:ss` (L47) |
| `tags` | 标签，备注直接写「`,` 分隔」(L48)；`getRoomBaseInfo.tags` 同口径 (L582) |
| `room_silent_type` / `room_silent_level` / `room_silent_second` | 房间禁言状态 / 等级 / 时长（秒）(L50-L52) |
| `hot_words` / `hot_words_status` | 热词列表 / 状态 (L56-L57) |
| `pk_status` / `pk_id` / `battle_id` | PK 状态 (L61-L63) |
| `new_pendants.frame|badge|mobile_*` | 头像框 / 大V 徽章（`badge.name` = `v_person` 个人认证(黄) / `v_company` 企业认证(蓝)）(L59, L68-L98) |
| `is_strict_room` / `is_anchor` / `verify` / `pardants` / `area_pardants` / `up_session` | 文档标为「未知」(L46, L49, L54-L55, L58, L60) |

**`live`（`live_status`）与 `hidden` 是两件事**：
`live_status` 只说开播/轮播（未开播 ≠ 隐藏）；隐藏是房间状态，字段在 `room_init` 的 `is_hidden`+`hidden_till`
(info.md L323, L327)，在 `getRoomPlayInfo` 里叫 `is_hidden`「直播间是否被隐藏」+ `hidden_till`「隐藏结束时间」(L839, L843)，
在 `get_status_info_by_uids` 里只有 `hidden_till`「直播间隐藏信息」字符串 (L728)。
同类还有 `is_locked`/`lock_till`（锁定/封禁）与 `encrypted`/`pwd_verified`（加密房间+密码验证）。
**没有任何一处给出 hidden 与 lock 的判定阈值或区别解释**，见 §Unknowns。

---

## 2. 分区 / 房间列表 / 分页

### 2.1 分区列表（唯一端点）

`GET api.live.bilibili.com/room/v1/Area/getList` — 两级分区（父 + 子），无分页参数，无认证标注。
出处：live_area.md §获取全部直播间分区列表 (L3-L60)。

- 根对象：`code`、`msg`/`message` 默认 `success`、`data` = 父分区数组 (L15-L20)
- 父分区对象：`id`(num)、`name`、`list`(子分区数组) (L32-L36)
- 子分区对象：`id`(**str**)、`parent_id`(str)、`old_area_id`(str)、`name`、`pic`、`parent_name`、
  `hot_status`(0/1 是否热门)、`area_type`；`act_id`/`pk_status`/`lock_status` **作用尚不明确** (L46-L60)
- 坑：同一份 JSON 里父 `id` 是 num、子 `id` 是 str (L34 vs L50)；示例里出现 `cate_id` 但表格里没有 (L179)
- 房间对象里的分区口径与分区列表不同：`get_info` 给 `area_id`/`parent_area_id`，
  `get_status_info_by_uids` 同时给 `area`/`area_name`（旧）和 `area_v2_id`/`area_v2_name`（新）(L715-L720)，
  `recommend.md` 的列表项只有 `area_v2_*` (L38-L41) → 跨接口关联分区要用 v2 id。

### 2.2 按分区取房间列表：**归档里没有**

全量检索 `pskdje@master` 全部 `docs/**` 与 `grpc_api/**`：`Area/getRoomList`、`getRoomList`、`list_area_room`
均 **0 命中**。`docs/live/live_area.md` 只有 `getList` 一个端点。→ 见 §Unknowns。

### 2.3 实际存在的房间列表端点（3 个，都带各自限制）

| 端点 | 分页 | 排序语义 | 认证 | 出处 |
| --- | --- | --- | --- | --- |
| `…/xlive/web-interface/v1/webMain/getMoreRecList`（主页推荐直播） | **文档未列任何分页参数**（只有 `platform` 必要、「实测可为任意非空串」、`web_location` 非必要） | 无说明；返回 `data.recommend_room_list[]` + `data.top_room_id`「置顶直播间号?」 | 未标注 | recommend.md §主页获取直播推荐 (L5-L31) |
| `…/xlive/web-ucenter/user/following`（我关注的 UP 的直播情况） | `page` 默认 1、`page_size` **有效值 1-10**、默认 10；返回 `pageSize`/`totalPage`/`count`(直播过)/`never_lived_count`/`live_count` | 无说明 | Cookie（SESSDATA）(L9) | follow_up_live.md §用户关注的所有UP的直播情况 (L5-L71) |
| `…/xlive/web-ucenter/v1/xfetter/GetWebList`（关注中正在直播的列表，PC） | **无分页**；`hit_ab` 控制条数：`true` 全部开播房间、`false` 只前 10 (L192-L193) | 无说明 | Cookie（SESSDATA）(L169) | follow_up_live.md §用户关注的所有UP且正在直播的列表（PC端）(L163-L207) |

`GetWebList` 的坑（文档明写）：`hit_ab=true` 时 `count`、以及每条里的 `online`/`live_time`/`short_id` 会返回 **0**；
`hit_ab=false` 时 `not_living_num` 返回 0；`rooms` 与 `list` 疑似同一内容 (L192-L207)。
`list[].roomid`（following 接口）与 `rooms[].room_id`（真实 id）房号口径也不同 (follow_up_live.md L47 vs L202)。

推荐列表项字段（读列表时可直接复用）：`roomid`、`uid`、`uname`、`face`、`title`、`cover`、`keyframe`、
`online`、`area_v2_id/area_v2_name/area_v2_parent_id/area_v2_parent_name`、`verify`、`link`（只有 pathname+query）、
`watched_show{num,text_small,text_large,icon,icon_web,icon_location,switch}`、`is_ad`/`show_ad_icon`、
`session_id`、`show_callback`/`click_callback` (recommend.md L37-L80)。
其中 `show_callback`/`click_callback` 指向 `live-trace.bilibili.com/xlive/data-interface/v1/index/log?sessionID=…`，
即曝光/点击埋点，文档未说明可否省略 (L58-L59, L126-L127)。

### 2.4 gRPC proto（同档附属，只有 2 个直播 message）

`grpc_api/bilibili/live/app/room/v1/room.proto`：`GetStudioListReq{ room_id }` →
`GetStudioListResp{ status, repeated StudioMaster{uid, room_id, uname, face, pendants, tag, tag_type} }`（studio 主播列表）。
`grpc_api/bilibili/live/general/interfaces/v1/interfaces.proto`：`GetOnlineRankReq{ ruid, room_id, page, page_size, platform }` →
`GetOnlineRankResp{ item(单个 OnlineRankItem), online_num }`，`OnlineRankItem{uid,uname,face,continue_watch,medal_info,guard_level}`。
注意：proto 里没有 service / rpc 定义，也没有 `getInfoByRoom`；**只是 message 声明，不能据此推断可调用的 gRPC 方法**。
（`page`/`page_size` 是这套 proto 里直播榜单唯一的分页描述，HTTP 对应端点见 §5.3。）

---

## 3. 弹幕（读）

### 3.1 HTTP 历史弹幕

`GET api.live.bilibili.com/xlive/web-room/v1/dM/gethistory` — danmaku.md §获取直播间最近历史弹幕 (L308-L443)

- 参数：只有 `roomid`（num，必要，文档写「**直播间短ID**」）(L326)
- **无分页、无时间窗**：返回 `data.admin`（管理员最新 **10 条**）+ `data.room`（普通用户 **10 条**），两者格式相同 (L344-L345)
- 文档自述可靠性有限：「该接口部分返回信息不明, 仅供参考, 来源 cv8186413」(L320)
- 单条字段 (L349-L382)：`text`(内容)、`dm_type`、`uid`、`nickname`、`uname_color`、
  **`timeline`**（发送时间，`yyyy-MM-dd HH:mm:ss`）、`isadmin`、`vip`/`svip`、`medal`/`title`/`user_level`（**格式不明**）、
  `rank`、`teamid`、`rnd`（随机数种子?）、`user_title`、`guard_level`、`bubble`/`bubble_color`、`lpl`、
  `yeah_space_url`/`jump_to_url`、`check_info`(审核信息?)、`voice_dm_info`(语音弹幕?)、
  `emoticon`(房间专属表情, L384-L397)、`emots`(默认表情键值对，无则 `null`, L399-L410)、
  `id_str`(弹幕ID?)、`wealth_level`、`reply`(被回复的弹幕)、`user`(L412-L436)
- 表情字段可用信息：`emoticon.emoticon_unique` 格式 `room_<房间号>_<表情id>`、`text` 触发词、`url`、`is_dynamic` 0静/1动、宽高 (L388-L397)

**不存在的历史弹幕端点**（对 19 文件 + 全 docs 检索，0 命中）：`api.live.bilibili.com/msg/sensor`、
`room/v1/Danmu/get`、`room/v1/Danmu/getHistory`、以及视频弹幕那套 `dmsriage`/snapshot 分页机制（视频侧文档在
`docs/danmaku/history.md`、`docs/danmaku/snapshot.md`，**与直播不同源，不能套用**）。

### 3.2 发弹幕能力配置（决定能发什么颜色/模式）

`GET …/xlive/web-room/v1/dM/GetDMConfigByGroup` — danmaku.md §获取当前用户对应直播间可发弹幕配置 (L5-L68)

- 参数：`room_id`(必要)、`web_location`(非必要，作用尚不明确)、`w_rid`/`wts`(**非必要，「不强制需要」** L19-L20)
- 认证：Cookie（SESSDATA），但「未登录也可以获取，只是颜色只有白色可用、模式只有滚动」(L9-L11)
- 返回：`data.group[].color[]` 提供 `color`(十进制) 与 `color_hex`，备注「发送弹幕用」，`status` 0不可用/1可用；
  `data.mode[]` 提供 `mode`（发送弹幕用）、`type`、`status` (L41-L68)
- `code`：0 成功 / -400 参数错误 (L28)

### 3.3 WebSocket 实时弹幕（协议：有完整文档）

**结论：WS 协议在本档是完整的**（包格式、认证、心跳、以及 ~90 个 `cmd` 逐条字段表都在 `message_stream.md`）。

#### 取票 → 建连

`GET …/xlive/web-room/v1/index/getDanmuInfo` — message_stream.md §获取信息流认证秘钥 (L3-L58)

| 项 | 内容 | 出处 |
| --- | --- | --- |
| 入参 `id` | 直播间**真实 id**（必要） | L19 |
| 入参 `type` / `web_location` | 非必要，作用尚不明确 | L20-L21 |
| `w_rid` + `wts` | **必要**，Wbi 签名（算法在 `docs/misc/sign/wbi.md`，本笔记未展开） | L22-L23 |
| 鉴权 | Cookie(SESSDATA)；鉴权方式 Wbi + **Cookie 中 `buvid3` 不为空**；「从 2025-05-26 起正式强制 Wbi，2025-06-27 起要求 `buvid3`」（引上游 issue #1295） | L9-L11, L25 |
| 未登录 | 可以连，但「视作未登录，将会受到限制」 | L13 |
| 错误码 | `0` 成功 / `1` 错误 / `65530` token 错误(登录错误) / `60009` 分区不存在 / `1002002` 房间号错误 / 「其他错误码有待补充」 | L33 |
| 返回 | `data.token`（认证秘钥）、`data.host_list[]`{`host`,`port`,`wss_port`,`ws_port`}、`group=live`、`refresh_rate=100`、`refresh_row_factor=0.125`、`max_delay=5000` | L40-L57 |
| 示例节点 | `zj-cn-live-comet.chat.bilibili.com`、`bd-sz-live-comet-14.chat.bilibili.com`、`bd-bj-live-comet-09.chat.bilibili.com`、`broadcastlv.chat.bilibili.com`；`port 2243 / wss_port 2245 / ws_port 2244` | L84-L112 |
| 连接地址 | 文档注：「WS 与 WSS 连接地址带有路径 `/sub`，如 `wss://broadcastlv.chat.bilibili.com:443/sub`」 | L124 |

⚠ 文档内部不一致：示例给 `wss_port: 2245`，但连接示例写 `:443/sub`（L108-L112 vs L124）。归档没有澄清。

#### 数据包帧（16 字节头 + 正文）

message_stream.md §数据包格式 (L146-L166)

| 偏移 | 长度 | 类型 | 含义 |
| --- | --- | --- | --- |
| 0 | 4 | uint32 | 封包总大小（头 + 正文） |
| 4 | 2 | uint16 | 头部大小，一般 `0x0010`(16) |
| 6 | 2 | uint16 | 协议版本：`0` 普通包(不压缩) / `1` 心跳及认证包(不压缩) / `2` 普通包(zlib) / `3` 普通包(brotli，内含多个带各自文件头的普通包) |
| 8 | 4 | uint32 | 操作码 |
| 12 | 4 | uint32 | sequence，每次发包递增 |

操作码 (L156-L164)：`2` 心跳包 / `3` 心跳包回复(人气值) / `5` 普通包(命令) / `7` 认证包 / `8` 认证包回复。
「普通包可能包含多条命令，每个命令有一个头部」(L166)。
操作流程伪代码：连接 → 发认证包 → 收认证回复 → `setInterval(..., 30000)` 心跳 → 循环收普通包 (L128-L144)。

#### 认证包（上行，JSON 正文）

message_stream.md §认证包 (L170-L210)

| 字段 | 类型 | 内容 | 必要 | 备注 |
| --- | --- | --- | --- | --- |
| `uid` | num | 用户 mid | 非必要 | `0` 即游客登录 (L184) |
| `roomid` | num | 加入房间的 id | **必要** | **直播间真实 id** (L185) |
| `protover` | num | 协议版本 | 非必要 | `3`，**与包头协议版本字段无关** (L186) |
| `platform` | str | 平台标识 | 非必要 | `web` (L187) |
| `type` | num | `2` | 非必要 | (L188) |
| `key` | str | 认证秘钥（= `getDanmuInfo` 的 `token`） | 非必要 | (L189) |

- 时序要求：**连接成功后 5 秒内发送，否则强制断开** (L174)
- 一致性要求：若填 `uid`，则必须与「取票时所用认证信息所属用户 mid」相同 + 正确传 `key`，否则强制断开 (L176)
- 回复：`{"code":0}` 认证成功；**失败时返回 HTTP/0.9 的 `403`** (L212-L224)

#### 心跳（上行）与心跳回复（下行）

- 心跳包：「**30 秒左右发送一次，否则 60 秒后会被强制断开连接**」；正文「可以为空或任意字符」(L233-L247)
- 回复包（op 3）正文两段：`uint32` 人气值 + 心跳正文回显 (L250-L271)。人气 ≠ 在线人数，见 §5.4

#### 服务端 `cmd`（下行）

`message_stream.md` 共 ~90 个 `####` 小节，本节只列与「读弹幕」直接相关的；行号为该文件小节起始。

| cmd | 含义 / 房间号字段 | 出处 |
| --- | --- | --- |
| `DANMU_MSG` | 弹幕（载荷**不含房号**，靠连接上下文） | L329 |
| `DM_INTERACTION` | 「连续多条相同弹幕时触发」的合并交互，含弹幕/关注/送礼/点赞/分享计数 | L713 |
| `INTERACT_WORD` | 进场(1)/关注(2)/分享(3)；`roomid`=房间号；**已被 V2 替换** | L963, L987-L988, L967 |
| `INTERACT_WORD_V2` | 同上替代版 | L1050 |
| `SEND_GIFT` | 送礼；`data` 里**没有房间号字段**（字段多为「待调查」） | L1495 |
| `COMBO_SEND` | 礼物连击；带 `ruid` | L1842 |
| `GUARD_BUY` / `USER_TOAST_MSG` | 上舰 / 上舰庆祝 | L1091 / L1140 |
| `SUPER_CHAT_MESSAGE`(+`_JPN`/`_DELETE`) | 醒目留言；`roomid`「直播间房间号（**非短号**）」 | L1228 / L1389 / L1454, L1238 |
| `PREPARING` | 下播/准备中；`roomid`(str，「未知是真实ID还是短号」)、`round` 轮播 0/1 | L2133, L2142-L2143 |
| `LIVE` | 开播；`roomid`、`live_key`、`live_time`（只有请求开播接口后立刻下发那条有 `live_time`） | L2183, L2194-L2200 |
| `ROOM_CHANGE` | 标题 / 分区变更：`title`,`area_id`,`parent_area_id`,`area_name`,`parent_area_name`,`live_key`,`sub_session_key`；**不含房号** | L4046, L4063-L4069 |
| `CHANGE_ROOM_INFO` | 背景图修改；带 `roomid` | L4936 |
| `ROOM_REAL_TIME_MESSAGE_UPDATE` | 主播信息更新（粉丝数等）；`roomid` 未知口径 | L2222, L2237 |
| `WATCHED_CHANGE` | 「看过人数，**可替代人气**」：`num`,`text_small`,`text_large`；不含房号 | L3509-L3537 |
| `LIKE_INFO_V3_CLICK` / `LIKE_INFO_V3_UPDATE` | 点赞事件（含 `uid`,`like_text`,`fans_medal`）/ 点赞总数（`click_count`）；不含房号 | L3128-L3153 / L3199-L3214 |
| `ONLINE_RANK_V2` / `_V3` / `ONLINE_RANK_COUNT` / `ONLINE_RANK_TOP3` | 高能榜与高能用户数 | L2655 / L2732 / L2771 / L2849 |
| `NOTICE_MSG` | 通知；`roomid`=短号 + `real_roomid`=真实ID | L2002, L2016-L2017 |
| `HOT_RANK_CHANGED(_V2)` / `POPULAR_RANK_CHANGED` / `AREA_RANK_CHANGED` / `HOT_RANK_SETTLEMENT(_V2)` | 榜单排名变化（含跳转 URL，`live-trace`/`live-app-hotrank` 页面） | L2896 / L2937 / L3047 / L3098 / L3823 |
| `PLAYURL_RELOAD` / `PLAY_TAG` | 播放链接刷新（`cid`=真实 id）/ 进度条节点 | L2261 (L2293) / L6891 |
| `WARNING` / `CUT_OFF`(_V2) | 违规警告 / 切断直播（带 `roomid`、跳转 link.bilibili.com 违规记录页） | L4568 / L4595 / L4622 |
| `ROOM_SILENT_ON` / `ROOM_SILENT_OFF` / `ROOM_BLOCK_MSG` | 等级禁言开关 / 指定观众禁言（`uid`,`uname`） | L5038 / L5075 / L5112 |
| `ROOM_ADMINS` / `room_admin_entrance` / `ROOM_ADMIN_REVOKE` | 房管列表 / 设立 / 撤销 | L5155 / L5180 / L5213 |
| `SYS_MSG` | 系统信息（连接层信号，值得单独处理） | L4541 |
| `REENTER_LIVE_ROOM` | 文档标题写「重连直播间?」（语义未确认） | L5984 |
| `ANCHOR_LOT_*` / `POPULARITY_RED_POCKET_*` / `ENTRY_EFFECT(_MUST_RECEIVE)` / `MESSAGEBOX_USER_*` | 天选时刻 / 红包 / 进场特效 / 勋章变更 | L5695-L5859 / L3232-L3402 / L3557-L3694 / L7264-L7356 |

#### `DANMU_MSG` 下标对照（文档给的完整表）

message_stream.md §弹幕 (DANMU_MSG) (L329-L561)

根对象 (L337-L345)：`cmd`、`dm_v2`（「空串?」）、`info`(array)、`msg_id`/`p_is_ack`/`p_msg_type`/`send_time`
（**极低概率存在**，`send_time` 为 Unix 毫秒）。

| `info[i]` | 内容 | 出处 |
| --- | --- | --- |
| 0 | array，弹幕信息（「大部分信息可从 `info[0][15].extra` 获取」） | L351 |
| 1 | **弹幕文本** | L352 |
| 2 | array 发送者信息（0=mid，1=用户名，5=用户权限等级） | L353, L502-L511 |
| 3 | array 粉丝勋章（0=level,1=name,2=主播名,4=color,7=color_border,8=color_start,9=color_end,10=guard_level,11=is_light,12=**ruid**）；若无则为空 | L354, L514-L530 |
| 4 | array UL 等级信息 | L355, L532 |
| 5 | 空串数组? | L356, L542 |
| 9 | obj `{ct:(16进制?), ts:UNIX 秒}` 发送时间 | L360, L549-L554 |
| 16 | array（0=?） | L367, L556 |

`info[0][j]` (L371-L391)：

| j | 内容 |
| --- | --- |
| 1 | 弹幕 `mode` |
| 2 | 弹幕字体大小 `fontsize` |
| 3 | `color`（十六进制颜色值的十进制数） |
| 4 | 发送时 UNIX **毫秒**时间戳（备注却写「弹幕的 `rnd` 字段」，两处口径冲突） |
| 5 | 一个负整数 |
| 7 | 可能为颜色（16 进制字符串） |
| 13,14 | 字符串表示的 JSON Object（常空） |
| **15** | **obj 弹幕补充信息**（结构化解析入口） |
| 16 | obj 活动相关信息 |

`info[0][15]` = `{extra(str, JSON 字符串), mode, show_player_type, user}` (L395-L400)；
`extra` 解析后字段 (L406-L458)：`content`(=info[1])、`dm_type`、`mode`、`color`、`font_size`、
`emoticon_unique`、`emots{表情名 → {emoticon_id, emoticon_unique:"emoji_<id>", url, w/h, count, descript, emoji}}`（**文本替换用**）、
`id_str`(弹幕 id)、`is_audited`、`send_from_me`、`user_hash`、`recommend_score`、`direction`/`pk_direction`/`quartet_direction`、
`jump_to_url`/`yeah_space_url`/`space_url`、`icon.prefix`、`show_reply`/`reply_mid`/`reply_uname`/`reply_uname_color`/`reply_is_mystery`、
`hit_combo`、`esports_jump_url`。
`info[0][15].user` = `{base{name,face,name_color,name_color_str,is_mystery,official_info,origin_info,risk_ctrl_info:null}, medal, wealth, title, guard, uhead_frame, guard_leader, uid}` (L461-L492)。

**变体与去重（`dm` / `textmsg`）**
- `textmsg` / `dm`（顶层字段）：**在本档 0 命中**，没有出处。
- 富文本/表情弹幕走的是 `extra.dm_type` + `extra.emoticon_unique` + `extra.emots`（`gethistory` 里同样有 `dm_type`/`emoticon`/`emots`），
  文档只给了 `dm_type: 0` 的实例，**没有 dm_type 取值表**（L411, L352, L384-L410）。
- 语音弹幕：只有 `voice_dm_info`（含义标注为「?」）(L374)。
- `dm_v2`：`DANMU_MSG` 根对象里「空串?」(L340)，`msg/send` 返回里 `data.dm_v2` 为 `null` (L1756, L1821) — 未见 v2 格式定义。
- 去重/合并：服务端自己有 `DM_INTERACTION`（`data.type` = 101 投票 / **102 弹幕** / 103 关注 / 104 送礼 / 105 分享 / 106 点赞，
  `data.data` 是**一个 JSON 字符串**，需先二次解析 L732-L740）；102 载荷含 `combo[].{id,status,content(重复的弹幕内容),cnt(重复数量),guide("他们都在说:"),left_duration,fade_duration}`
  与 `merge_interval`(合并弹幕时间间隔)/`card_appear_interval`/`send_interval` (L785-L804)。
  → 客户端若把 `DANMU_MSG` 与 `DM_INTERACTION` 同时入库，会出现「同一条弹幕既单条又计数」，需自行按 `info[0][15].extra.id_str` 关联去重（**去重键文档未指定**）。
- 弹幕条数：历史 HTTP 只 10+10（见 §3.1）；实时 WS 无「单次连接最多收多少」的限制说明，只有 `max_delay=5000`、`refresh_rate=100` 这类服务端节流参数 (L44-L46)。
- 未登录脱敏：连接后若认证来自未登录用户，服务器提示「为保护用户隐私，未注册登陆用户将无法查看他人昵称」，随后弹幕/交互类包的 mid 为 `0`、用户名用 `*`，部分房间豁免 (L126)。

---

## 4. 发弹幕（写）

**确切方式：只有 HTTP。WebSocket 在文档里没有任何上行弹幕包。**
依据：`message_stream.md` 全文只有两处标 `*方向: 上行*` —— 认证包 (L172) 与心跳包 (L235)；
其余小节（含 `DANMU_MSG`）都是下行。上行操作码也只有 `2`(心跳)、`7`(认证) (L156-L164)。

`POST api.live.bilibili.com/msg/send` — danmaku.md §发送直播弹幕 (L1701-L1780)

| 位置 | 参数 | 必要 | 备注（原文口径） | 出处 |
| --- | --- | --- | --- | --- |
| URL | `w_rid` / `wts` | 非必要 | 「**不强制需要**」（Wbi 在该端点是可选的） | L1715-L1716 |
| 正文 | `csrf` | **必要** | CSRF Token，取 Cookie 里的 `bili_jct`，鉴权方式「`bili_jct` 的值正确并与 `csrf` 相同」 | L1722, L1709 |
| 正文 | `roomid` | **必要** | 直播间 id（示例 `1899237171` = 长号） | L1723, L1768 |
| 正文 | `msg` | **必要** | 弹幕内容 | L1724 |
| 正文 | `rnd` | **必要** | 当前 Unix **秒**时间戳 | L1725 |
| 正文 | `fontsize` | **必要** | 默认 `25` | L1726 |
| 正文 | `color` | **必要** | 十进制颜色，「**实际无效果**」 | L1727 |
| 正文 | `mode` | 非必要 | 默认 `1` | L1728 |
| 正文 | `bubble` / `room_type` / `jumpfrom` / `reply_attr` / `statistics` | 非必要 | `bubble=0`、`room_type=0`、`jumpfrom=0`、`reply_attr=0`、`statistics={"appId":100,"platform":5}` | L1729-L1736 |
| 正文 | `reply_mid` / `reply_uname` | 非必要 | 「@」目标；给了 `reply_mid` 就不必给 `reply_uname` | L1732, L1734 |
| 正文 | `replay_dmid` | 非必要 | 要回复的弹幕 id（注意拼写与 `reply_*` 不同） | L1735 |
| 正文 | `csrf_token` | 非必要 | 同 `csrf` | L1737 |
| Content-Type | — | — | `application/x-www-form-urlencoded` 或 `multipart/form-data` | L1718 |

返回码 (L1745)：

| code | 含义 |
| --- | --- |
| `-101` | 账号未登录 |
| `-111` | csrf 校验失败 |
| `-400` | 请求错误，带有必须参数的信息 |
| `1003212` | 超出限制长度 |
| `10031` | **发送频率过快** |

- 认证：Cookie（SESSDATA）(L1707)；`ttl` 仅在 code<0 时存在 (L1749)
- 成功返回 `data.mode_info`：文档说「基本上与 `message_stream.md#弹幕 (DANMU_MSG)` 的 `info[0][15]` 对象相同」(L1760)，
  即自带回显（`extra` 内含 `id_str`、`content`、`send_from_me:true` 等）与 `data.mode_info.user`（发送者名片）
- **`buvid` / `buvid3` 在该端点的文档里没有任何要求**（全文检索 `buvid` 只命中 `message_stream.md` L11/L25 的取票环节）
- 默认弹幕样式（影响发出后的颜色/模式）走另一个写接口：
  `POST …/xlive/web-room/v1/dM/AjaxSetConfig`，`csrf`+`room_id` 必要，`color` 与 `mode` 二选一（**同时存在时只处理 `color`，`mode` 被忽略**），
  `color` 抓成 `"0x"+6位十六进制`，实际不需要 `0x` 且不区分大小写；
  `code`：`0` 成功 / `-101` 未登录 / `-500` 未达到使用条件 / `10064002` 参数错误 / `10065107` 颜色不存在 (danmaku.md L1628-L1670, L1648-L1650)
- 表情弹幕：先取 `GET …/xlive/web-ucenter/v2/emoticon/GetEmoticons`（`platform` 必要（`pc`/`android`/`ios`）、
  `room_id` 必要**且只支持长号**，认证 Cookie(SESSDATA)），拿 `pkg_id`/`emoticons[]` (emoticons.md L3-L45)；
  文档**没有说明表情弹幕如何写进 `msg`**（触发词替换由 `extra.emots` 完成，见 §3.3）

---

## 5. 点赞 / 关注 / 进房 / 签到 / 观看时长

### 5.1 点赞

- **HTTP 点赞上报端点：归档里没有。** 已核验：对 19 个文件的所有 URL 行按 `like|follow|attention|join|enter|task` 检索，命中项全是读接口
  （`web-ucenter/user/following`、`app-ucenter/v1/user/GetMyMedals`、`web-ucenter/v1/sign/DoSign` 等）与页面跳转 URL，没有任何「为主播点赞」的写端点。
- 只有下行观测：`LIKE_INFO_V3_CLICK`（谁点了赞）、`LIKE_INFO_V3_UPDATE`（`click_count` 总数）— message_stream.md L3128 / L3199。
- 合并计数视角：`DM_INTERACTION data.type=106`（点赞计数）(L732)。

### 5.2 关注 / 进房

- **关注上报（写）与进房上报（写）在 `docs/live/**` 没有端点**（同上检索，无命中）；关注是走主站用户接口（`docs/user/relation.md`，不属于本笔记范围）。
- 直播侧可读到的关注信号：`INTERACT_WORD data.msg_type`：`1` 进场 / `2` 关注 / `3` 分享 (L987)；已被 `INTERACT_WORD_V2` 替换 (L967, L1050-L1052)。
- 关注数：`get_info.attention` (info.md L33)、`getRoomBaseInfo.attention` (L583)、
  `ROOM_REAL_TIME_MESSAGE_UPDATE`（主播信息更新，含粉丝数）(message_stream.md L2222)。
- 「进房」无独立上报接口；进房效果观测是 `ENTRY_EFFECT` / `ENTRY_EFFECT_MUST_RECEIVE` (L3557 / L3694)
  与 `REENTER_LIVE_ROOM`（文档标题即「重连直播间?」，语义未确认）(L5984)。

### 5.3 榜单（读，含分页）

| 端点 | 参数 | 出处 |
| --- | --- | --- |
| `…/xlive/general-interface/v1/rank/getOnlineGoldRank`（高能榜/贡献榜） | `roomId`、`page`(必要)、`pageSize`(必要，**最大 50**)、`ruid` | user.md §查询直播间贡献榜 (L375, L385-L388)；注意 URL 里出现双斜杠 `com//xlive` (L375, L451) |
| `…/xlive/app-ucenter/v1/user/GetMyMedals` | `page`、`page_size` | user.md §获取自己持有的粉丝勋章信息 (L6, L72) |
| `…/xlive/app-ucenter/v2/card/user` | `uid`、`ruid`；**认证方式：无** | user.md §查询用户在直播间的信息 (L1126-L1137) |
| `…/xlive/general-interface/v1/guard/GuardActive` | `platform=android`、`ruid`；认证 Cookie(SESSDATA) 或 APP | user.md §查询自己在某直播间观看时长 (L1077-L1088) |
| `…/xlive/app-room/v2/guardTab/topListNew`（大航海榜） | `roomid`、`page`、`ruid` 必要；`page_size` 默认 20、**最大 30，超过则按 10 处理**；**`typ`=3/4/5 按周/月/总航海亲密度排序**；分页陷阱：「`page=1` 时 `list[0]` 是榜单**第四名**」 | guard.md §查询大航海成员 (L1-L16, L34) |
| `…/xlive/general-interface/v1/rank/getFansMembersRank`（粉丝团榜） | `page`、`ruid`、`page_size` 必要（**最大 30，超过按 10**）；`rank_type` 1=按粉丝牌还亮着的成员亲密度 / 2=按**所有**未上舰成员亲密度（此时 `ts` 必要，13 位时间戳且 >=1000）；**认证方式：无（无需 Cookie）** (L437) | guard.md §查询粉丝团成员 (L430-L445) |

### 5.4 观看时长与心跳上报（两条独立路径）

1. **WS 层心跳**：op `2`，30 秒左右一次，60 秒不断开会被强制断开；回复包（op `3`）正文含 `uint32` 人气值
   (message_stream.md L233-L271)。这是**维持连接**的心跳，不带时长累加参数。
2. **HTTP 心跳上报（观看时长）**：`GET live-trace.bilibili.com/xlive/rdata-interface/v1/heartbeat/webHeartBeat`
   （注意是 `live-trace` 域，不是 `api.live`）— report.md §直播心跳 (Web端) (L3-L40)
   - `hb`：base64 编码的正文，解码后是 4 段数组 (L13, L16-L23)：
     `0` = 上次返回的 `next_interval`（默认 60）、`1` = **真实直播间号**、`2` = `1`（作用尚不明确）、`3` = `0`（作用尚不明确）
   - `pf`：平台名，可为 `web` (L14)
   - 返回 `data.next_interval` = **下次心跳间隔**（示例 `60`）→ 间隔由服务端下发，客户端应照抄 (L40, L60-L62)
   - 示例正文 `60|26863308|1|0` (L48)
3. 观看时长读取：`GuardActive` 返回 `watch_time`（**单位秒**）以及 `accomany`(大航海陪伴天数，文档吐槽「b站程序员把这个单词拼错了」)、
   `guard_num_1/2/3`、`is_live` (user.md L1105-L1120)。
4. 「看过人数」（历史观众数）：`WATCHED_CHANGE.num`，文档注明「**可替代人气**」(message_stream.md L3511, L3533-L3537)；
   列表接口里对应 `watched_show.num` (recommend.md L70-L76)。
5. ⚠ **文档没有一处声明「心跳上报是发弹幕 / 得经验的前置条件」**。这是任务假设，归档里无出处；只有 §5.4-2 的上报参数与
   `user.md §查询自己在某直播间观看时长` 的 `watch_time` 可间接说明观看时长会被统计。见 §Unknowns。
6. 直播签到：`…/xlive/web-ucenter/v1/sign/DoSign` 的小节标题带删除线并注「**已下线**」(user.md L185-L187)；
   仍存在只读接口 `…/xlive/web-ucenter/v1/sign/WebGetSignInfo`（本月）(L221-L223) 与 `…/sign/getLastMonthSignDays`（上月）(L300-L302)。

---

## Risk controls

直播侧风控明显比主站严，且**文档只记录了一部分信号**。以下是归档里能落地的事实，按「读 / 连 / 写」分层。

连接与取票（message_stream.md）
- `getDanmuInfo` 现在需要 **Wbi 签名（2025-05-26 起强制）+ Cookie `buvid3` 非空（2025-06-27 起）**；缺 Wbi 参数不是「降级」而是「必要」(L22-L25)。
- 票（`token`）与用户绑定：认证包 `uid` 若填写，必须等于取票 Cookie 所属 mid，否则**强制断开** (L176)。
- **5 秒内必须完成认证**，否则服务端断开 (L174)。
- 认证失败不是 JSON 错误而是 **HTTP/0.9 `403`**（很多 WS 客户端会当成协议异常吞掉）(L216)。
- **30 秒心跳 / 60 秒超时断开** (L237)。心跳回复里的人气值是唯一合法的「在线」读数来源之一。
- 未登录连接会被隐私脱敏：弹幕/交互包的 mid 变 `0`、昵称变 `*`，**这会让「谁发的弹幕」统计直接失真**，且部分房间豁免 → 不能靠这个字段做用户维度分析 (L126)。
- `getDanmuInfo` 已知错误码：`65530`(token)、`60009`(分区不存在)、`1002002`(房间号错误)，**「其他错误码有待补充」** → 未知 code 必须走保守分支（退避重试 + 重新取票），不能默认为可重试 (L33)。
- 文档示例里 `wss_port=2245` 与「`wss://…/sub`（`:443`）」并存 (L108-L112, L124) → 端口/路径**以 host_list 为准但保留 443 兜底**，两者都试。

发弹幕（danmaku.md）
- 唯一风控码有出处：`10031` 发送频率过快；长度限制只有码 `1003212`，**没有给出具体字符数上限**；`-111` csrf、`-101` 未登录 (L1745)。
- **`code 10030` 之类的信号在整个归档里不存在**（对 `docs/live/**` 与全 `docs/**` 检索 0 命中）→ 实现里按未知非 0 code 处理，不要写「已知风控码表」。
- 验证码 / 风控弹窗：`风控`、`验证码` 两个关键词在 `docs/live/**` **0 命中** → 本档没有任何「触发验证码」的端点或返回码描述，属文档缺口，不等于线上不存在。
- 需要 `csrf`（=`bili_jct`）；`w_rid/wts` 文档明确「非必要，不强制需要」，但这是 2025 年那批 issue 之前的口径，**上线前应自己验证是否需要补 Wbi**（见 Unknowns）。
- `color` 参数「实际无效果」(L1727)：颜色要先用 `AjaxSetConfig` 设置默认样式，而该接口又有 `-500 未达到使用条件`（等级/大航海门槛，文档未写门槛值）(L1658)。
- 房间级封禁会直接反映在读接口里，发弹幕前应先查：`is_hidden`/`hidden_till`、`is_locked`/`lock_till`、
  `encrypted`/`pwd_verified`（加密房需要密码）、`room_silent_type|level|second`（等级禁言）、`is_sp`/`special_type`（付费/拜年祭房）(info.md L323-L334, L50-L52, L833-L850)。
- 用户被禁言的事件在 WS 里可见：`ROOM_BLOCK_MSG` (L5112)、`ROOM_SILENT_ON/OFF` (L5038/L5075)；
  主播侧禁言写接口 `AddSilentUser`(`room_id`,`tuid`,`msg`) / `GetSilentUserList` / `del_room_block_user`(`roomid`，**无下划线**)
  (silent_user_manage.md L5-L19, L63, L170-L182)。违规下线信号：`WARNING` (L4568)、`CUT_OFF`/`CUT_OFF_V2` (L4595/L4622)。

限流与并发（客户端自定，文档**没有**给出频率上限数值）
- 取票按房间缓存，勿每连一次就取一次（`getDanmuInfo` 需要 Wbi + buvid3，是写操作级别的成本）。
- 多房间共用少量出口 IP 时，`get_status_info_by_uids`（批量、**无需 Cookie**）与 `getRoomBaseInfo`（`room_ids` 重复传参批量）
  是文档里唯二明确的批量读法 (info.md L543, L666-L684)，应优先用它们替代逐房轮询。
- 历史弹幕只有 10+10，**不要**把 `gethistory` 当历史存档拉取器轮询；要连续数据只能靠 WS。
- 凭据：`SESSDATA`/`bili_jct`/`buvid3`/`token` 都是登录态，日志里必须脱敏；`getDanmuInfo` 的 `token` 出现在 WS 认证包明文里，
  抓包日志/错误堆栈不要整包打印 (message_stream.md L47, L189)。

---

## Unknowns（归档没有答案的，别在代码里假装知道）

1. `room/v1/Room/getInfoByRoom`、`xlive/web-room/room`（以及 `xlive/web-room/v1/index/getInfoByRoom`）**在 master 归档里不存在**，
   连引用都没有；`web_room` 只作为 `req_biz=web_room_componet` 的字符串值出现 (info.md L542)。想用就得实测。
2. **按分区分页取房间列表**（历史上的 `Area/getRoomList` 一类）**无文档**；`getMoreRecList` 也没写分页参数 (recommend.md L11-L14)。
   读接口里排序语义只有一处「`by_room_ids` 按键名降序排序」(info.md L565)；榜单类有明确的排序参数：大航海榜 `typ`=3/4/5（周/月/总航海亲密度）(guard.md L16)、粉丝团榜 `rank_type`=1/2 (L444)；
   `getMoreRecList`、`user/following`、`GetWebList` **均未说明排序依据**（人气 / 看过人数 / 推荐权重无从判断），分页语义还带 `page_size` 上限与 `page=1 → list[0]` 偏移这类坑 (user.md L387, guard.md L15, L34)。
3. 历史弹幕 `roomid` 写「短ID」(danmaku.md L326)，而发弹幕 `roomid` 示例是长号 (L1768)、`SUPER_CHAT.roomid` 写「非短号」(message_stream.md L1238)
   → 同名字段跨接口口径不统一，且 `PREPARING`/`ROOM_REAL_TIME_MESSAGE_UPDATE`/`ROOM_CONTENT_AUDIT_REPORT` 三处文档自己写「未知是真实ID还是短号」。
4. `getDanmuInfo` 的 `id` 标为「真实 id」，但示例用 `id=1017`，而 `AjaxSetConfig` 示例 `room_id=1017`；`room_init` 又证明 `76`→`14073662` 是短号→长号映射
   → 示例房号可能已过时，不能当作 id 口径的证据 (message_stream.md L61-L64, danmaku.md L1673-L1677, info.md L338-L355)。
5. `wss_port` 2245 与 `:443/sub` 的矛盾 (L108-L112 vs L124)；TCP `port 2243` 是否可用、是否有证书链问题，文档没说。
6. `msg/send` 的 `buvid3` / `fingerprint` 是否需要、风控升级后 `w_rid` 是否已变必要：文档口径是「非必要/不强制」(L1715-L1716)，
   与 `getDanmuInfo` 的「2025 起强制」(message_stream.md L25) 明显不同时代 → 需实测。
7. 弹幕长度上限数值、发送频率窗口（`10031` 的具体阈值）、以及触发验证码/滑块的任何返回码：**无出处**。
8. `dm_type` 取值表（语音/表情/富文本）无出处；`textmsg`、顶层 `dm` 字段无出处；`dm_v2` 只有「空串?」/`null` (L340, L1756)。
9. WS 上行除认证/心跳外是否有别的操作码（例如自定义签名包、服务端下发的 `SYS_MSG` 是否要求 ACK：根对象里有
   `p_is_ack`/`p_msg_type`/`msg_id` 且备注「极低概率存在」，但没有 ACK 上行包定义）(L342-L345, L2144-L2146)。
10. 「心跳上报是发弹幕 / 得经验的前置」在本档**无声明**；`webHeartBeat` 的 `hb` 第 2、3 段（`1`、`0`）作用「尚不明确」(report.md L22-L23)。
11. HTTP 点赞 / 关注 / 分享上报、观看时长上报的 APP 端（除 `platform=web` 例子外）均无文档。
12. 各写接口的 CSRF 之外的反爬要求（`_uuid`、`dm_img_list` 之类主站视频弹幕参数）在 `docs/live/**` **完全没出现**。
13. `docs/live/info.md` 里两个同名小节「获取直播间信息」(L3 与 L798) 指向不同端点，读文档时容易串台。
14. `DANMU_MSG.info[0][4]` 的备注「弹幕的 `rnd` 字段」与正文「UNIX 毫秒时间戳」冲突（`msg/send` 的 `rnd` 是**秒**）(L377 vs danmaku.md L1725)。
15. Wbi 算法细节在 `docs/misc/sign/wbi.md`（该文件在归档中存在），本笔记未摘录；`buvid` 生成与 `bili_ticket`/`v_voucher` 同理（`docs/misc/sign/`）。

---

## What a client must implement

最小实现要求，四件事分开；括号里是出处锚点，改代码前先回看。

### A. 读直播信息

1. 输入归一化：任何短号先过 `room/v1/Room/room_init?id=` → 缓存 `room_id`(真实/长号) + `short_id` + `uid` (info.md L292-L334)。
   失败码 `60004` 走「房间不存在」，不要重试。
2. 主体详情用 `room/v1/Room/get_info?room_id=`（标题、分区、`live_status`、`attention`、`online`、`tags`、封面/`keyframe`、禁言状态）(L3-L66)。
   批量按主播 mid 用 `room/v1/Room/get_status_info_by_uids`（**无需 Cookie**）(L666-L729)；
   批量按房号用 `xlive/web-room/v1/index/getRoomBaseInfo?req_biz=web_room_componet&room_ids=…`（返回按长 ID 键）(L526-L592)。
3. 状态机：`live_status` 0/1/2（未开播/直播中/**轮播中**）与 `is_hidden`、`is_locked`、`encrypted`、`is_sp`/`special_type` **分别建模**，
   不要把「未开播」和「被隐藏」混成一个值 (L323-L334)。
4. 读接口一律带 `Referer/Origin` 习惯以外的最小依赖：文档没有要求 Cookie 的（`get_status_info_by_uids`、`getRoomPlayInfo`）就匿名调，
   少一个凭据少一份风险；需要登录的按文档标注（`getDanmuInfo`、`GetEmoticons`、`following`）带。
5. 缓存 TTL 不在文档里（`online` 是「上次直播时刷新」这类明确例外除外）→ TTL 自己定，并在注释里标「文档未给」。

### B. 读弹幕历史

1. 只用 `xlive/web-room/v1/dM/gethistory?roomid=<短ID>`（参数名口径按文档 L326，若实测失败再试长号并记录差异）。
2. 结果模型：`data.admin[]` + `data.room[]`，**各最多 10 条**，无分页 → 拉取语义是「最近快照」，不是「历史导出」(L344-L345)。
3. 时间只给 `timeline`（`yyyy-MM-dd HH:mm:ss`，**无时区标注**）→ 解析时显式按平台文档口径处理（`docs/misc/time_stamp.md`），存 UTC。
4. 去重键用 `id_str`（文档标「弹幕ID?」，是唯一接近幂等键的字段）；缺失时退化为 `(uid, timeline, text)`，并记录退化次数 (L377, §3.3)。
5. 表情/富文本只保留原文 + `emots`/`emoticon` 映射，不要自行渲染 (L384-L410)。
6. 想要连续数据 → 走 C（WS），别轮询 B。

### C. 连 WebSocket 收实时弹幕

1. 取票：`xlive/web-room/v1/index/getDanmuInfo?id=<真实房号>&type=0&web_location=…&w_rid=…&wts=…`，
   **Wbi 必要**（2025-05-26 起）、**Cookie `buvid3` 非空**（2025-06-27 起）(message_stream.md L19-L25)。票按房号缓存。
2. 建连：从 `data.host_list[]` 选节点，路径 `/sub`；端口按文档（`wss_port` vs `:443` 不一致，两者都要能试）(L108-L112, L124)。
3. 认证：**连接后 5 秒内**发 op `7`，正文 `{uid, roomid:<真实id>, protover:3, platform:"web", type:2, key:<token>}`；
   填 `uid` 就必须等于票所属 mid；只认 `{"code":0}`；**HTTP/0.9 403 = 认证失败**（要能识别并重新取票，而不是原样重连）(L170-L224)。
4. 心跳：op `2`，**每 30 秒**（60 秒无心跳会被踢），正文可空/任意；sequence 每次发包递增（文档明写递增，重连要从头计数）(L148-L154, L233-L247)。
5. 解帧：16 字节头 + 正文，按 protover 分支：`0` 裸 JSON、`1` 心跳/认证、`2` zlib、**`3` brotli 且内含多个带各自头部的普通包**
   → protover 3 必须循环拆包，不能解一次就丢 (L146-L166)。
6. 分发：`cmd` 未知值必须走 no-op + 计数日志（文档自己写了很多「待调查」「未知」）；至少要正确处理
   `DANMU_MSG`、`DM_INTERACTION`、`INTERACT_WORD(_V2)`、`SEND_GIFT`、`COMBO_SEND`、`SUPER_CHAT_MESSAGE(_DELETE)`、`GUARD_BUY`、
   `LIVE`、`PREPARING`、`ROOM_CHANGE`、`WATCHED_CHANGE`、`LIKE_INFO_V3_*`、`NOTICE_MSG`、`SYS_MSG`、`WARNING`/`CUT_OFF*`、
   `ROOM_SILENT_*`/`ROOM_BLOCK_MSG` (见 §3.3 表)。
7. `DANMU_MSG` 解析优先读 `info[0][15].extra`（先 `JSON.parse` 这个字符串）再回落 `info[1]`/`info[2]`/`info[3]` (L351, L395-L458)。
8. 房号上下文：包内**没有**可靠房号（`ROOM_CHANGE`/`WATCHED_CHANGE`/`DANMU_MSG` 都没有；`roomid` 语义随 cmd 变）
   → 用「连接 ↔ 房号」绑定，别从 payload 取房号 (§0)。
9. 未登录连接的脱敏（mid=0、昵称 `*`）要在数据层标记来源，禁止把它当真实用户入库 (L126)。
10. **重连退避**：文档未给上限，实现要自己写「指数退避 + jitter + 上限（例：1s→2s→…→30s），连续失败 N 次后重新取票」；
    认证失败（403）与 `65530` 类错误 → 重新取票而不是复用旧 token；`SYS_MSG`/`CUT_OFF` → 该房停止重连直到 `LIVE` 或读接口显示开播。
    把「重连次数/最后错误」暴露成指标，便于判断是否被风控。
11. 并发连多房间：文档没给单 IP 连接数限制 → 默认串行/小并发，遇到连接失败即降并发。

### D. 发弹幕

1. **默认关闭**：写操作必须有显式开关（如 `--yes`），未确认不发送；这条是产品级要求，不是文档要求 (本文补的)。
2. 端点：`POST api.live.bilibili.com/msg/send`，`application/x-www-form-urlencoded`；
   必填 `csrf`(=`bili_jct`)、`roomid`、`msg`、`rnd`(Unix 秒)、`fontsize`(默认 25)、`color`(十进制，「实际无效果」)，
   可选 `mode`、`reply_mid`、`replay_dmid` (danmaku.md L1718-L1737)。
3. 凭据：Cookie `SESSDATA` + `bili_jct`；**`csrf` 与 `bili_jct` 必须一致**，否则 `-111` (L1709)。
   `buvid3` 是否被要求文档没写 → 实测后记录，不要预设。
4. 结果判定：只把 `code==0` 当成功；`10031` → 退避重试（且**不自动**无限重试）；`1003212` → 长度超限，提示用户缩短（具体阈值未知）；
   `-101`/`-111` → 凭据问题，停止并要求人工处理；其他非 0 → 未知风控，停止并上报 (L1745)。
5. 回显校验：成功时用 `data.mode_info.extra.id_str` 与后续 WS `DANMU_MSG.info[0][15].extra.id_str` 对账，
   确认「发出去了且被广播」再计成功 (L1760, L1787)。
6. 节流：文档没有数值 → 客户端自设最小间隔（例如 ≥3s/条、每房每小时上限）并在代码注释里标「文档未给，经验值」。
7. 频控前置检查：发之前读一次 `room_init`/`get_info` 的 `is_hidden`/`is_locked`/`encrypted`/`room_silent_*`，
   房间级禁言或加密未验证时直接不发送 (info.md L323-L334, L50-L52)。
8. 凭据不入日志：`SESSDATA`、`bili_jct`、`csrf`、`getDanmuInfo` 的 `token` 在任何日志、异常、错误上报里都必须掩掉；
   请求体打印走白名单（`roomid`、`msg`、`fontsize`、`mode`）。WS 帧 hex dump 同样含 token，必须过滤 (message_stream.md L47, L189, L194-L209)。

---

### 附：本节没有覆盖、但归档里存在的直播主题

`docs/live/manage.md`（开通/更新直播间、`startLive`/`stopLive`、更新公告 —— 主播侧写操作）、
`docs/live/live_replay.md`（回放与切片，含 `csrf` 类写接口）、`docs/live/live_data.md`（场次数据/直播表现）、
`docs/live/gift.md`、`docs/live/redpocket.md`（天选）、`docs/live/live_vote.md`（直播投票，`room_id` 必须「登录信息对应的直播间」L15-L17）、
`docs/live/silent_user_manage.md`、`docs/live/guard.md`、`docs/live/live_bill.md`。
需要哪块再单独取，别在本次笔记里推断它们的字段。
