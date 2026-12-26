# Changelog

Notable changes to this bundle. Dates are ISO 8601.

## [Unreleased]

### Security
- `.gitignore` now refuses the cookie filenames this bundle tells people to create. `bili-login`'s own
  example writes `bili-cookies.txt` (plus `bili-cookies.txt.refresh`) into the working tree, and none of
  those names were ignored — `git add -A --dry-run` answered `add 'bili-cookies.txt'`, in a public
  repository. Two tests now assert the rule through `git check-ignore` and pin the guarded name to the one
  printed in the documentation, so renaming either half breaks the suite; removing the guard was
  demonstrated to turn exactly that test red. Measured after this change: 340 tests across six suites.
- The credential/machine-path gate in CI stopped walking a hand-written list of roots (`assets`, `locale`,
  `index.js`, `package.json`, `README.md`) — a list that quietly stopped covering the tree the day new
  top-level documents landed. It now scans what `git ls-files` would publish, excluding only `tests/` and
  `docs/`, which deliberately hold fake cookies and placeholder endpoint examples. The pattern set gained
  `bili_jct=` next to `SESSDATA=`.
- Same class, different payload: `bili_feed.py` writes its `--state` file (default `bili-feed-state.json`)
  into the working tree, and that file holds the bound account mid, the seen/watched/commented history and
  the learned interest profile. It carried no credential, so nothing flagged it, and it was not ignored — a
  wide `git add` would have published one account's browsing history. `bili-feed-*.json` and `*.cooldown`
  are now refused, with a test asserting it through `git check-ignore`.

### Added
- `bili_write.py del-dynamic --dynamic-id <id>`: the delete that makes a live write test survivable. Until
  now the bundle could publish a dynamic and had no way to take it back, so every end-to-end run left
  public residue on the operator's profile. Uses the legacy `dynamic_svr/rm_dynamic` endpoint — the same
  family `create` posts to — with `dynamic_id`, `csrf`, `csrf_token` and nothing else. `500404` and
  `500406` report what they mean (already deleted / not yours). No read-back is attempted, and the output
  says so: listing one's own dynamics means the space-feed endpoint, a documented risk-control trigger, so
  `code 0` is presented as the server's answer rather than as a verified absence.
- The SKILL now states the asymmetry plainly, because it should be read *before* writing to a real account:
  `comment`/`reply`/`like`/`fav`/`sign` are undoable, `coin` is not (no un-coin endpoint exists), and `dm`
  recall is `msg_type=5` inside a documented **120 second** window whose recalled bodies the session
  endpoint still returns. Two writes leave a mark this tool cannot take back.
  Suite grows to 71; repository measures 359 across six suites.
- `bili_write.py del-comment --bvid <bv> --rpid <id>`: the delete path `docs/api-notes.md` had already
  recorded but the bundle never shipped, so cleaning up a test comment meant doing it by hand in the app.
  The body carries `type`, `oid`, `rpid`, `csrf` and nothing else — sending `root` is what makes callers
  start answering `-404` — and because the endpoint has no retraction flag, `--undo` is refused locally
  before any request instead of being sent and failing. `12022` and `-403` now report what they mean.
  The read-back inverts the posting chain: the comment must stop appearing in the feeds that answered, and
  the answer counts the channels, because "nothing could be read" must not be reported as "deleted".
  Three mutations of this behaviour were run against the suite to prove the new assertions fail — adding a
  `root` field, dropping the answered-channel guard, and letting an unread feed count as a deletion each
  turn exactly one test red. The suite grows to 63 tests, the repository to 338.
- **Cross-run risk cooldown in `bili-feed`.** The loop already honoured the platform's rule that a risk
  answer is terminal *inside one run* — `docs/api-notes.md` says retrying `-412`/`-509`/`-799` makes it
  worse, and `bili_feed` even tells the operator to wait several minutes. It had no memory, so the operator's
  next command was a fresh process that walked straight back into a cooling-down endpoint. A refusal is now
  recorded beside the account's state file (`<state>.cooldown`), and the next start refuses **before sending
  a byte**, naming the code, the strike count and the seconds remaining; consecutive refusals double the
  window up to a day. `status` prints the wait, `--reset-cooldown` lifts it, `--ignore-cooldown` is the
  explicit and discouraged override.
  This is backoff, not evasion: nothing here touches a captcha, a voucher, a fingerprint or a proxy, and the
  standing rule — stop on captcha, never solve — is unchanged. What it fixes is the case where the tool
  itself was the reason a warning escalated. Eleven tests cover the record, the pre-request hold, expiry,
  doubling, the cap, both flags and the state-adjacent default; measured totals are now 351 across six suites.
- **`del-dynamic` got a real read-back instead of an apology.** The earlier note said "no read-back is
  attempted" because the obvious channel — listing one's own dynamics — was assumed to be the risky space
  endpoint. It is not, at least not when authenticated: `x/polymer/web-dynamic/v1/feed/space?host_mid=…`
  answered `code 0` on the first try with a plain cookie and **no WBI signature** (the dated measurement is
  now in `docs/api-notes.md`). A delete is therefore confirmed by absence from your own feed, and the note
  states how many items were read and whether more pages exist, so the claim cannot be over-read. A cookie
  without `DedeUserID` is refused up front, since without it there is nothing to read back against.
  Four tests cover confirmed-absent, still-present, a refused feed, and a `data: null` answer. Dropping the
  verify hook turns 4 red; treating a present item as deleted turns 1; accepting a refused feed as proof
  turns 1 — then the file restores and the suite is green. Suite 74, repository 362 across six suites.

### Fixed
- Measured behaviour that contradicts the transcription it was built from: a **repeat** `del-dynamic` of the
  same id answers `code 0` / `data: {}`, not the documented `500404`. `rm_dynamic` is idempotent, so `code 0`
  proves acceptance and nothing more — not removal, and a second call is not a confirmation either. Recorded
  in `docs/api-notes.md` (live measurement, 2026-12-26). Fetching `t.bilibili.com/<id>` with an authenticated
  session returned a ~4 KB SPA shell carrying no verdict, so it is written down as non-evidence rather than
  left as a tempting suggestion.
- `cordis.patch.yml` inserted its plugin row as `@local/dsh-bilibili-toolkit` while the package is
  `dsh-bilibili-toolkit`. Every install route here — npm, the market index, `git+…#<commit>` — puts the package
  in `node_modules` under its own name, so the row resolved to nothing and the bundle mounted carrying no
  skills. It had only ever loaded while some directory was linked into the profile under that stale `@local/`
  name, which is why the defect survived every CI run: CI validates the index and the manifest, never a live mount.
- `tests/bundle_check.py` was supposed to catch that and could not: it asserted `manifest["name"] not in
  patch_text`, a **substring** test, and `dsh-bilibili-toolkit` sits inside `@local/dsh-bilibili-toolkit`. It now
  reads the row names the patch actually inserts and compares them exactly, and has been shown red against the
  old patch file.

## [1.6.6] - 2026-12-25

### Fixed
- The feed loop's comment read-back still used the old flat endpoint (`/x/v2/reply`, `ps=49`),
  and a live send learned the hard way: the comment landed (rpid came back), the read-back got
  `-400 ps out of bounds`, and the run reported the send as unverified (exit 6) when the comment
  was fine. `bili-write` got a proper read-back chain in 1.6.5; the feed loop never inherited it.
  `cmd_comment` now walks the same three channels — signed `reply/wbi/main` (mode 2) first,
  unsigned `reply/main` second, flat `reply` last — and a risk-control answer mid-chain aborts
  instead of probing siblings, returning exit 8 rather than the shadow-limitation 6.

### Added
- 3 feed tests: signed channel finds the comment and the fallbacks stay untouched, a -400 on
  both feeds still verifies through the flat channel, and a risk code on the first channel ends
  the chain with the budget spent. The feed suite moves 54 → 57, total 323 → 326.

## [1.6.5] - 2026-12-20

### Fixed
- `fav` read the folder list from `data.lists`, but the live `list-all` response carries `data.list`.
  `--list-folders` printed nothing and the default-folder lookup always refused with "no default
  folder". Caught by the first live favourites run (2026-12-20, operator's own account); the
  transcription in `docs/api-notes.md` had the field right all along — the code did not follow it.
- Comment read-back only tried the unsigned hot feed (`x/v2/reply/main`), which answered `-352` on
  the live check while the WBI-signed feed served the comment. The read-back now walks the same
  chain `bili-read` uses: signed `reply/wbi/main` first, unsigned `reply/main` second, flat
  `reply` last. A plain refusal (-403, nav without keys) falls through to the next feed; a risk
  code or a `v_voucher` challenge stops the whole run instead of probing siblings, and is no longer
  downgraded to exit 6 by the verify wrapper.

### Added
- WBI signing in `bili-write` (`sign_params`, mixin table, nav key derivation), duplicated from
  `bili-read` on purpose so each asset stays copy-runnable; a cross-check test pins the two
  implementations to identical output.
- `v_voucher` detection: a code-0 response carrying a challenge is treated as risk control, the
  same lesson `bili-read` learned in 1.6.x.
- 21 offline tests: folder-list shape (live field, default-folder choice, all-private refusal),
  the read-back chain (signed-first, fallbacks, risk stop, voucher, all-feeds-miss), and the
  signing cross-check. The write suite moves 30 → 51, total 312 → 323.

### Changed
- The write skill and script header no longer claim nothing was ever run live: comment, favourites
  and read-back were exercised on 2026-12-20; `dm`, `sign` and `coin` remain transcription-only.

## [1.6.4] - 2026-12-20

### Added
- Account binding for `bili-feed` state files. The cookie's `DedeUserID` claims an account; the
  first run confirms it against `nav` and writes the mid into the state file. A different account's
  cookie against the same file is refused (exit 2) before any request — two fish tanks must not
  share one budget and one memory. Legacy state files adopt the claim on their next run; cookies
  without `DedeUserID` stay unbound, so offline runs and partial exports are untouched. `status`
  now leads with the bound mid. The bind is written to disk the moment it happens — `status` and
  `profile` never write state themselves, and the first live two-account check caught the bind
  evaporating with the process. Nine new offline tests; the feed suite moves to 54, total 312.

## [1.6.3] - 2026-12-19

### Added
- A decision guide in the `bili-feed` skill docs ("Deciding on a thread"): when a thread under your
  own comment deserves one follow-up, when it is bait, and when silence is the correct move. The
  plumbing (`replies`) shipped in 1.6.0; this is the judgement layer the roadmap kept open, written
  as guidance rather than code because a script should not pretend to decide it.

### Fixed
- The shipped-files portability scan matched the local account name as a bare substring, so a
  machine whose account is called `user` (or `admin`, or `test`) failed on the word inside
  `user-agent` and ordinary prose. A reviewer's sandbox caught it: 298 of 299 green, the one red
  being our scanner, not their checkout. The scan now matches whole tokens — a path segment like
  `Users\user\` still trips it — and a regression test pins both sides. Suite totals move to 303.

### Changed
- The skill's "read this first" no longer claims the feed endpoint is untested. It was measured on
  2026-12-19 — and crashed the parser once, see 1.6.2. The note now points at the recorded shape and
  says plainly which endpoints are still transcription-only.

## [1.6.2] - 2026-12-19

### Fixed
- `bili-feed` crashed on its first live round. The parser iterated `modules` as a list, but the
  live feed returns a dict keyed by module name — iterating it yields string keys, and `.get` on a
  string is an AttributeError. Rewritten against the measured shape: author from
  `module_author.name`, video from `module_dynamic.major.archive`; non-video posts (opus, draw, …)
  have `archive: null` and are skipped, not crashed on. The live shape is recorded in
  `docs/api-notes.md`, and three regression tests cover an opus-only page, a video mixed between
  text posts, and a garbage `modules` value.

## [1.6.1] - 2026-12-19

### Fixed
- `bili_login.py --cookie-file` could not read a **browser-exported Cookie header**. It parsed one pair per
  line, so the single line `k=v; k=v; ...` became one pair whose value swallowed the rest of the line:
  `SESSDATA` never entered the jar, and `status` printed "the platform reports this session is not logged in"
  about a bug in our own reader. Confirmed against the live platform with the same string: parsed correctly it
  answers `isLogin: true`. (Also confirmed: `/x/web-interface/nav` returns **412 Precondition Failed** when no
  User-Agent is sent - the other half of why a script can look logged out.)
- `bili-login` kept only five cookie names while `bili-read` keeps every pair, so the same pasted file behaved
  differently per skill. Device fingerprints the platform expects alongside a session (`buvid3`, `buvid4`,
  `buvid_fp`, `bili_ticket` and friends) are now stored and sent by both.

### Added
- `read_store` accepts the store this tool writes, a pasted header, a mix of both, and a leading BOM; values
  containing `=` and `/` (base64 cookies) survive. A file with no recognised names, or without `SESSDATA`, now
  raises a usage error naming the keys it needed instead of pretending the session is bad.
- Seven tests for the parser shapes, two of them asserting the error text, one asserting that a device cookie
  actually reaches the wire.

## [1.6.0] - 2026-12-18

### Added
- `bili-feed`, a sixth skill: the autonomous browsing loop. `run` pulls the following feed, scores
  each video against an interest profile (config seeds + weights the agent has learned since, kept in
  a state file), watches what passes and logs what happened. The calling agent reads the decision
  list, decides what it actually thinks, then either `learn`s a weight or `comment`s — with its own
  text, `--yes` to send, capped per day (default 3), read back after every send. The script keeps
  the memory and the guardrails; the judgement lives on the caller side, and it never fabricates
  comment text.
- The guardrails that do not move: no cookie means no feed request (exit 4), risk-control answers
  abort the whole round instead of retrying into a wider block, a captcha answer stops the run, an
  accepted-but-invisible send reports exit 6 and still spends the day's budget.
- Paging and hard filters on top of the loop: `max_pages` walks the feed following the returned
  offset (one page per round by default — every extra page is another signed request against a
  risk-controlled endpoint), and `max_duration` / `min_views` / `max_per_author` hold items back
  after the view detail arrives, as `filtered`, without burning watch budget. `has_more` without an
  offset stops the walk instead of guessing parameters; a shape change should look like a short
  round, not a wall of refusals.
- `reflect`, the loop learning from its own outcomes instead of only from `learn`: a commented
  video promotes the profile words that pulled it in, a watched-but-never-mentioned video (after a
  cooldown, default 3 days) demotes them, never below the config seed, and never more than one
  step (`reflect_step`, default 0.5) per pass. Every move lands in the state log so a human can
  read what the loop decided about itself. Boring on purpose: a bad week cannot self-amplify the
  profile into nonsense. `run` now records the per-video profile hits that make this attribution
  possible.
- `replies --bvid X --rpid Y`: read the thread under one of the loop's own comments (`/x/v2/reply/reply`,
  capped at `max_replies`, default 20). Read-only on purpose — someone arguing with the agent is the
  best signal the loop can get, and what to do about it stays the caller's judgement. A risk-control
  hit mid-thread keeps and prints the rows already read, then exits 8.
- 42 offline tests in `tests/bili_feed_offline_test.py` driving the loop through the same fake
  network as the other suites (unrouted URL raises). Total is now 292 across six suites.
- `ROADMAP.md` at the root: what the autonomous bet is, what comes after 1.6.0, and the list of
  things this bundle will not do on purpose.
- While updating the Tests section: the README listed `bili_live_offline_test.py` twice; the
  duplicate line is gone and the feed suite takes its place.

### Honest caveat
- `x/polymer/web-dynamic/v1/feed/all` has never been called live from this repository. The item
  shape follows the bilibili-API-collect transcription and `flatten_feed` is deliberately defensive:
  a nesting change shows up as "no parsable videos", not a crash. First real-world use will tell.

## [1.5.2] - 2026-12-13

### Added
- `scripts/count-checks.py --remote` checks the **repository description** (the About text on GitHub) against
  the measured test total and the number of skills on disk, and CI runs it with `GITHUB_TOKEN`. The description
  here said "129 offline tests" for several releases after the suites measured 250 - and no counter in this
  repository could see it, because every check reads files inside the tree and the description is not one.
- Numbers written as words are checked in the description as well ("five skills"), because that is the form
  that rotted before.

### Fixed
- The first version of that check shipped with `json` not imported: I removed the import in 1.5.1 when I
  dropped a manifest comparison and did not notice the new helper needed it. It failed on its own first run,
  which is the intended behaviour of the check: `http 0: NameError: name 'json' is not defined`. The script now
  audits its own imports statically before doing anything else.

## [1.5.1] - 2026-12-13

### Fixed
- The first line of the README said "a bundle with two skills" while the table on the same page listed five.
  The sentence was true when it was written and nobody noticed it stop being true.
- CI never ran `tests/bili_post_offline_test.py`. The step listed four files and counted 220 tests; the
  README documented 250 across five. The suite existed, passed, and was simply not executed in the pipeline.
- A CI step name hardcoded "129 tests". Numbers inside step names rot exactly like numbers in documents, and
  nothing was watching either.

### Added
- `scripts/count-checks.py` now also verifies:
  - skill counts written as words, in English ("five skills") and Chinese ("五个技能") - a digit-only scanner
    cannot see the sentence that was wrong, which is precisely why it stayed wrong
  - the README Skills table against the `assets/*/SKILL.md` directories actually on disk, in both directions
  - that every `tests/*_test.py` on disk is run by some CI step, and that this script's own suite list matches
    the disk
  - numbers baked into CI step names
- CI runs `count-checks.py`. It never did: this was the only one of the three repositories without an
  enforced count, and correspondingly the only one whose documentation had drifted.
- Negative control, run locally: restoring the phrase "two skills" fails the check at README:3 with exit 1.

## [1.5.0] - 2026-12-12

### Added
- **`bili-live` skill**: resolve a room through `room_init`, read the room card, the recent danmaku
  (`gethistory`), the per-account danmaku colour/mode config, join the room's WebSocket feed (auth packet
  inside the documented 5 s window, 30 s heartbeats, 16-byte framing with zlib protover 2) and print bounded
  packets; `send` posts one danmaku, dry-run by default.
- `docs/api-notes-live.md` (591 lines): 19 mirrored live docs cross-verified by SHA-256 against a second
  mirror, every endpoint/opcode/error code with file+line provenance, an explicit table of the short-id vs
  real-id inconsistency across endpoints, and an Unknowns list of everything the archive does not answer.
- A minimal RFC6455 client (`ssl` + `socket`, no dependency) so the WebSocket path keeps the bundle's
  standard-library-only promise. `wss://` is required: the room token must not travel over plaintext.
- 25 offline tests for the live client, and `scripts/count-checks.py`, which measures the suite totals and
  fails if README quotes anything else.

### Fixed while testing (all product bugs, found by the suite rather than by reading)
- The frame header was packed as `>IHII` — **14 bytes**, not the documented 16. Every packet would have been
  a corrupt stream against a real server, which typically surfaces as a silent disconnect. The size is now
  asserted at import.
- `--cookie-file` had to precede the subcommand, so the natural invocation (`send 76 --text x --cookie-file f`)
  failed with "unrecognized arguments". Shared options are now attached to each subcommand as well.
- A dry run of `send` still resolved the room over the network before checking `--yes`, breaking the contract
  that a dry run touches nothing.
- The WBI mixin key table was retyped from memory and was wrong (65 entries, several positions off). The
  suite now asserts it is byte-identical to the provenanced table in `bili.py`, so it cannot be retyped again.

### Corrected: the totals this repository had been quoting were wrong
`scripts/count-checks.py` found a suite that had never been counted: `bili_post_offline_test.py` (30 tests).
Every figure published here before it - 129, 169, 195, 220 - was understated. The measured truth is
**250 tests across five suites**, and CI now runs the measurement so the document cannot drift again.

### Deliberately not supported
- **protover 3 (brotli)**: `brotli` is not in the standard library. The client requests protover 2 and refuses
  a brotli frame by name rather than mangling it.
- No danmaku rate loops, no auto-retry on `10031`, and no claimed read-back after sending: the archive offers
  no reliable way to see your own danmaku, so the tool says "sent, unverified" instead of inventing proof.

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
