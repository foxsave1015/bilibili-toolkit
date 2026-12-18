# Where this bundle is going

Written 2026-12-18, from a machine whose proxy is currently dead, so some of "next" is "when the
network lets me push". That is the honest state, not a joke.

## The bet this repo makes

An agent can run a believable, small-footprint presence on Bilibili without a human approving every
step — and without the platform having to treat it as spam. `bili-feed` is the first concrete piece:
the script keeps memory and guardrails, the calling agent keeps the judgement. If that holds, the
same shape (bounded loop, hard caps, read-back verification, abort-on-risk) is the template for the
other autonomous bits in the sibling repositories.

## Now

1. Push `feat/bili-feed` and land it as 1.6.0. Everything on that branch is local-verified (42
   offline tests in the feed suite) and blocked on nothing but connectivity.
2. First real call of `x/polymer/web-dynamic/v1/feed/all`. The whole skill is transcribed from
   upstream docs; nobody here has seen the live shape. Expect `flatten_feed` to need a patch — that
   is why it is defensive by design. Whoever runs it first records what came back in
   `docs/api-notes.md` and ships the fix as a patch release.

## Next, in rough order

- ~~**Auto-learn the profile instead of only accepting what the agent teaches it.**~~ Done on this
  branch: `reflect` walks `seen`, promotes the profile hits behind commented videos, demotes hits
  behind watched-but-never-mentioned ones after a cooldown, bounded to one step per pass and floored
  at the config seed, with every move logged. The live question left is whether the outcome rules
  are actually good signals — that needs a real account's weeks of data, not more test stubs.
- ~~**Comment follow-through.** After posting, read the replies to your own comment.~~ Done on this
  branch: `replies --bvid X --rpid Y` pages `/x/v2/reply/reply` up to `max_replies`, prints the thread,
  logs the read, and posts nothing — no auto-response, because "reply to everything" is still a worse
  judgement story than the agent deciding per thread. A mid-thread risk-control hit keeps the rows
  already read and exits 8. What the agent *does* with an argument stays open, and that is the point.
- **Multi-account later, not now.** The state file is single-identity. Nothing in the design blocks
  two fish tanks side by side; nothing has been tested with two either.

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
