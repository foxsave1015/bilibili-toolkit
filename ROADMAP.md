# Where this bundle is going

Written 2026-12-19, after 1.6.1 went out. The proxy on the writing machine stopped being an excuse
somewhere around the second release; the network mostly works now, and what is left here is work, not
connectivity.

## The bet this repo makes

An agent can run a believable, small-footprint presence on Bilibili without a human approving every
step — and without the platform having to treat it as spam. `bili-feed` is the first concrete piece:
the script keeps memory and guardrails, the calling agent keeps the judgement. If that holds, the
same shape (bounded loop, hard caps, read-back verification, abort-on-risk) is the template for the
other autonomous bits in the sibling repositories.

## Now

1. ~~Push `feat/bili-feed` and land it as 1.6.0.~~ Done, and 1.6.1 right behind it: the login
   `--cookie-file` reader was chewing browser-exported Cookie headers into one fake pair, so a good
   session looked logged out and we blamed the platform. Fixed with a parser that handles the header
   shape, a pasted store, a BOM, and values containing `=`; seven new tests, live-confirmed against
   the nav endpoint.
2. ~~First real call of `x/polymer/web-dynamic/v1/feed/all`.~~ Done in 1.6.2, and the prediction
   held: `flatten_feed` crashed on the first live round because `modules` is a dict, not the list
   the upstream transcription implied. The measured shape is in `docs/api-notes.md`, the parser
   now reads it, and an opus-only page correctly reports "no parsable videos" instead of dying.
   The account's first page happened to carry a single text post — so the live round also proved
   the empty-feed path, which is the one a shape change would fake.

## Next, in rough order

- ~~**Agent-decision docs for comment follow-through.**~~ Done in 1.6.3: the guidance lives in the
  skill docs as a "Deciding on a thread" section — silence by default, one follow-up for real
  questions, walk away from bait, two voices per thread max. Kept out of code on purpose; the script
  still posts nothing on its own.
- ~~**Multi-account later, not now.**~~ The binding shipped in 1.6.4: a state file binds to the
  account whose cookie first wrote it (checked live against `nav` on that first run), and a second
  account's cookie against the same file is refused before any request. One `--state` file per
  account is now enforced, not just advised. Two tanks running side by side for a full day is still
  untested — the guard exists, the endurance run does not.
- ~~**A read-back path that actually reads back.**~~ Done in 1.6.6, and it was a live bite, not a
  refactor for neatness: a comment the account had genuinely posted kept coming back "not found," and
  the culprit was the reply endpoint itself — the flat form answers `-400 ps out of bounds` the moment
  a page number goes past the first, so the read-back loop was reading a wall and calling the comment
  lost. It now tries `wbi/main`, then `main`, then the flat form, and takes whichever answers. A
  risk-control code stops the whole round on the spot instead of knocking on the two sibling endpoints
  to look harder; the day's budget stays spent because the post really did happen. The bet this file
  opened with was trust through read-back — that only holds if the read-back works, and until now it
  quietly didn't.

## Deliberately not doing

- No captcha solving. Exit 5 means "a human opens a browser", and that is a feature.
- No retrying into risk control. The -352/-412 family aborts the round precisely because hammering
  a cooling-down endpoint widens the block.
- No volume knobs above what reads as human. Default 3 comments a day is not a starting point to
  tune upward; it is the ceiling an account survives behind.
- No shared code with the QQ bridge repository. The split is deliberate (different platform,
  different risk surface) and stays that way even though the loop shape is copyable by hand.

## What would change this plan

The feed endpoint behaving differently than documented (likely). The account getting limited even
at the current caps (possible, would mean the caps were wrong, not that they should be raised).
Somebody filing an issue with a better scoring idea (welcome, that is what the repo is for).
