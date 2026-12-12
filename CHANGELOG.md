# Changelog

Notable changes to this bundle. Dates are ISO 8601.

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
