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

1. Push `feat/bili-feed` and land it as 1.6.0. Everything on that branch is local-verified (30
   offline tests in the feed suite) and blocked on nothing but connectivity.
2. First real call of `x/polymer/web-dynamic/v1/feed/all`. The whole skill is transcribed from
   upstream docs; nobody here has seen the live shape. Expect `flatten_feed` to need a patch — that
   is why it is defensive by design. Whoever runs it first records what came back in
   `docs/api-notes.md` and ships the fix as a patch release.

## Next, in rough order

- **Auto-learn the profile instead of only accepting what the agent teaches it.** Today `learn` is
  manual: the agent says "量化=2.5". A first step toward the loop actually improving itself is a
  `reflect` pass over `seen`: videos the agent commented on are by definition interesting, videos
  watched and never mentioned again are less so. Bump weights by outcome, bounded (no weight moves
  more than 1.0 per reflect), and log every adjustment so a human can read what the loop decided
  about itself.
- **Comment follow-through.** After posting, read the replies to your own comment. If someone argued
  with the agent, that is the most interesting signal the loop can get, and right now it lands
  nowhere. A `replies --rpid` subcommand, capped reads, no auto-response until the judgement story
  is better than "reply to everything".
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
