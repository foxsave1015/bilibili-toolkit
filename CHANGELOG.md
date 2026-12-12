# Changelog

Notable changes to this bundle. Dates are ISO 8601.

## [1.3.0] - 2026-12-12

### Added
- **`bili-write` skill**: comment, thread reply, video like, comment like, coin, favourites (add/remove and
  folder listing), text dynamic, private message, profile signature. Every operation dry-runs; `--yes` is
  required to send.
- `docs/api-notes.md`: 564 lines of endpoint specifications transcribed from
  `pskdje/bilibili-API-collect@master` (the upstream documentation repository was taken down in 2026-01),
  each with its source file and section, plus 16 explicitly-listed unknowns.
- 37 offline tests for the write client: unrouted-request detection, captcha handling, the risk-control kill
  switch, per-operation pacing floors, credential redaction in both request bodies and response echoes, and
  read-back verification of coin/fav/comment state.

### Corrected against the documentation rather than memory
- Retracting a comment like is `x/v2/reply/action` with `action=0`; `x/v2/reply/unaction` does not exist in
  the source, nor does `archive/like/cancel` - video unlike is `like=2`.
- `coin/add` takes `select_like`, not `select_part`, and does not accept a `cid`.
- Private message sending is `web_im/v1/web_im/send_msg`; the `message/send_msg` path does not exist.
- Dynamic publishing is `dynamic_svr/v1/dynamic_svr/create`; there is no `web-dynamic/v1/submit`.
- **Only the signature has a documented profile write endpoint.** Nickname, sex, birthday and avatar have no
  documented update endpoint anywhere in the 195 mirrored doc files, so nothing is guessed: the tool refuses
  to invent a path.

### Not implemented, on purpose
- Video upload. The documented chain needs four auth contexts, a text-framed `MULTIPART_PUT_SUCCESS`, an
  asynchronous review step, and cannot be rolled back - a failed attempt can leave orphaned blobs on the
  platform. Marked out of scope rather than half-built.
- `dm` is not Wbi-signed, because the source marks the endpoint as Wbi while also calling `w_rid`/`wts`
  non-essential. Documented as a contradiction; a `code 0` there is reported as unverified.

### Fixed on the way
- A dry run was issuing a real request (the bvid→aid lookup) before checking `--yes`, breaking the stated
  contract that a dry run sends nothing.
- Credential requirements were enforced before the dry-run branch, so an operator could not preview a command
  or learn which cookie field was missing without already having account material loaded.

## [1.2.0] - 2026-12-12

### Added
- `user-videos`: lists an uploader's videos through `x/space/wbi/arc/search`. Implemented and tested
  offline, but documented as **high risk-control and unverified against the live endpoint**: it defaults to
  a single request, never retries `-352`/`-412`/`v_voucher`, and prints how many requests it made so you can
  see what you spent.
- `search --format json` now emits exactly one JSON document on stdout (prose moved to stderr). Previously
  the flag was accepted and no JSON was produced.
- Classified exit codes across both scripts: `0 2 3 4 5 6 7 130` here, plus `8` for posting-side risk control.
- 129 offline tests: an injected fake network that raises on any unrouted request, so a missing stub can
  never masquerade as an empty result.

### Fixed
- Post-send verification looked for a **top-level comment inside its own reply thread**, which could never
  match, so every verified send was reported as NOT verified. Top-level comments are now checked against the
  flat feed and nested replies against their thread.
- Error text echoed full request URLs. A subtitle URL carries a signed `auth_key`, so an error message could
  leak a working, credential-bearing link. Messages are reduced to host and path.
- A signature refusal (`code 0` + `v_voucher`) was being reported as "no comments" rather than as refusal.
- A malformed danmaku timestamp aborted the run; it is now counted and skipped.
- `--sleep` values below the floor were accepted silently; they are now raised to `0.1 s` with a warning.
- Cookie files with a leading BOM hid the first cookie name.

### Documentation
- Exit-code table, the 1200-item danmaku cap, and the per-IP variance of the signed feeds are now written
  down instead of being folklore.
- The WBI table's provenance (a snapshot of a repository taken down in 2026-01 after a legal letter) is
  stated where the table lives.

## [1.1.0] - 2026-12-11

### Added
- `bili-read`: WBI-signed comment pagination, reply-thread reads, danmaku timing distribution and repeated
  lines, video metadata and stats, keyword search, transcript support gated on `SESSDATA`.
- `bili-post`: dry-run-by-default comment posting with a read-back check.

## [1.0.0] - 2026-12-06

### Added
- Initial DeepSeek Harness bundle with the `bili-read` skill.
