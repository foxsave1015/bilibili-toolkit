# Changelog

Notable changes to this bundle. Dates are ISO 8601.

## [1.4.0] - 2026-12-12

### Added
- **`bili-login` skill**: obtain cookies through the platform's own scan-login flow (print a QR payload,
  poll for confirmation) instead of pasting a live session into a shell or a chat; `status` verifies a stored
  cookie file against `x/web-interface/nav`; `logout` ends the server-side session.
- `docs/api-notes-login.md` (522 lines): the QR endpoints, every documented poll status code with line-level
  provenance, the `Set-Cookie` delivery contract, the renewal chain, and 14 items listed as unknown.
- 26 offline tests for the login client.

### Behaviour worth knowing before you rely on it
- **Credentials are read from `Set-Cookie` headers, not the JSON body.** The poll returns a body that looks
  like success on an unscanned code (`data.code 86101` with envelope `code 0`): a client that checks only the
  envelope reports a login that never happened. The two-layer parse is asserted.
- A confirmed scan that carries no `SESSDATA`/`bili_jct`/`DedeUserID` exits 6 and saves nothing.
- An expired QR code is **not** silently re-issued; a new login surface is a human decision.
- A store that fails verification is deleted rather than left behind, because a dead cookie file looks like a
  working session to every other skill.
- An existing store is never overwritten, and that refusal issues no request at all.
- Cookie values, the success `data.url` (which carries them as query parameters) and the refresh token are
  scrubbed from all output including error text; the store itself is written owner-only where the OS honours
  it, with an explicit warning on Windows where it does not.

### Not implemented
The documented cookie-renewal chain (`cookie/info` → RSA-OAEP `CorrespondPath` → `cookie/refresh` →
`confirm/refresh`). The refresh token is stored so it can be built against fixtures later; ordering the old
and new tokens wrong invalidates a live session, which is not a thing to guess at.

## [1.3.0] - 2026-12-12

### Added
- **`bili-write` skill**: comment, thread reply, video like, comment like, coin, favourites (add/remove and
  folder listing), text dynamic, private message, profile signature. Every operation dry-runs; `--yes` is
  required to send.
- `docs/api-notes.md`: 564 lines of endpoint specifications transcribed from
  `pskdje/bilibili-API-collect@master` (the upstream documentation repository was taken down in 2026-01),
  each with its source file and section, plus 16 explicitly-listed unknowns.
- 40 offline tests for the write client (the suite gained three after the first cut): unrouted-request detection, captcha handling, the risk-control kill
  switch, per-operation pacing floors, credential redaction in both request bodies and response echoes, and
  read-back verification of coin/fav/comment state.

### Fixed
- The write suite's timing assertions were **flaky by construction**: they compared a real
  `time.monotonic()` measurement against the documented floor, and the gate asks for `floor - gap`, so any
  nonzero gap made the requested sleep strictly smaller than the floor. It passed on one machine and failed
  on another. `Gate` now takes an injectable clock and the tests drive it deterministically, including an
  early-wake case that checks the deficit is absorbed rather than silently shortening the next interval.
- The write suite was never in CI. The edit that claimed to add it printed a success message while matching
  no anchor, so 40 tests existed that no job ran. The workflow now runs both suites, verified by re-reading
  the file rather than trusting the edit.
- A dry run no longer issues a network request (the bvid→aid lookup) before checking `--yes`.
- The suite's cookie scratch file was being created inside the repository, where a wide `git add` staged it.
  It now lives in a unique temp directory with module teardown.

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
