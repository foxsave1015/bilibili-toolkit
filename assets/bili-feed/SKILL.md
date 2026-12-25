---
name: bili-feed
description: Autonomous Bilibili browsing loop — pull the following feed, score videos against an interest profile, watch what passes, keep a running log in a state file, and post comments the agent wrote itself (dry run by default, real send needs --yes). Use when an agent session wants to "keep the fish tank running" on Bilibili without asking a human per step.
whenToUse: The user asks an agent to browse Bilibili on its own judgement, maintain an interest profile, or comment autonomously on videos it decided are worth watching. Not for one-off lookups (use bili-read) and not for posting a comment the user dictated (use bili-post).
---

# Bilibili Feed — the autonomous loop

One skill for the loop an agent runs repeatedly: **run** fetches and decides, the agent thinks,
**comment** sends what the agent wrote. The script never invents comment text, and it never asks a
human between steps — the judgement lives with the caller, the memory and the guardrails live here.

```sh
python assets/bili-feed/scripts/bili_feed.py run --cookie-file <path>            # one round
python assets/bili-feed/scripts/bili_feed.py run --cookie-file <path> --format json
python assets/bili-feed/scripts/bili_feed.py learn --set 量化=2.5                 # teach a keyword weight
python assets/bili-feed/scripts/bili_feed.py learn --set 某UP=3 --author
python assets/bili-feed/scripts/bili_feed.py reflect                             # learn from outcomes
python assets/bili-feed/scripts/bili_feed.py replies --bvid BV1x --rpid 123 --cookie-file <path>   # read your thread
python assets/bili-feed/scripts/bili_feed.py profile                             # merged seed+learned
python assets/bili-feed/scripts/bili_feed.py status                              # seen/budget/log
python assets/bili-feed/scripts/bili_feed.py comment --bvid BV1x --message "..." --cookie-file <path>          # dry run
python assets/bili-feed/scripts/bili_feed.py comment --bvid BV1x --message "..." --cookie-file <path> --yes    # sends
```

State lives in `--state` (default `bili-feed-state.json`): videos already seen, learned weights,
per-day send counts, the last 200 events. Config (`--config`, JSON) seeds keyword/author weights,
`min_score`, `max_watch`, `max_decisions`, `daily_comment_cap` (default 3), `max_pages` (default 1 —
each extra page is one more signed request against a risk-controlled endpoint), `max_duration`
(seconds, 0 = off), `min_views` (0 = off), `max_per_author` (watch cap per uploader per round,
0 = off), `reflect_cooldown_days` (3), `reflect_step` (0.5) and `max_replies` (20). Learned state overrides config seeds.
The three hard filters only apply after the item already scored above `min_score`: the view request
gets spent, the item comes back as `filtered` (not `watched`), and it burns no watch budget.

A state file belongs to one account. When the cookie carries `DedeUserID`, the first run binds the
file to that mid — confirmed live against `nav`, so a dead session cannot claim a file — and any
other account's cookie against the same file is refused (exit 2) before a single request leaves.
Running two accounts means two `--state` files, full stop:

```sh
python assets/bili-feed/scripts/bili_feed.py run --cookie-file cookies-a.txt --state tank-a.json
python assets/bili-feed/scripts/bili_feed.py run --cookie-file cookies-b.txt --state tank-b.json
```

`status` prints the bound mid as its first line, so you can tell at a glance whose tank you are
looking at. Cookies without `DedeUserID` (partial exports, offline runs) stay unbound and behave
exactly as before.

## Read this first

- The feed endpoint **was** exercised against the live site on 2026-12-19, and the first round
  crashed the parser: `modules` comes back as a dict keyed by module name, not the list the upstream
  notes implied. The measured shape is recorded in `docs/api-notes.md` ("Following feed, first live
  measurement"); the parser and three regression tests follow it. The comment send and the thread
  read (`comment`, `replies`) have still not been exercised live from this repository — treat those
  shapes as transcription until a real round says otherwise.
- The feed needs a logged-in cookie (`SESSDATA`). Without it `run` exits 4 before any request.
- Risk control (`-352 / -412 / -509 / -799`, or code 0 carrying `v_voucher`) aborts the whole round
  (exit 8) and says so. Re-running during cooldown widens the block; wait minutes, not seconds.
- A captcha answer (12015) stops the run (exit 5). This client does not solve captchas and never will.
- Every real send is read back through the three comment feeds — signed `reply/wbi/main` first,
  then `reply/main`, then the flat `reply` (exit 6 if accepted-but-invisible — that is what a
  shadow limitation looks like; a risk code hitting mid-read-back ends the chain at exit 8
  instead). A shadowed send still spends the day's budget; do not edit the state file to get
  around the cap.
- Autonomy is about *what to watch and when to comment*, not about volume: default 3 comments/day,
  default 1.5s between requests. Comment spam is the fastest way to lose the account — and the
  platform's rules on automated comments apply whether a human clicked or an agent decided.

## The contract with the agent

`run` prints decisions ranked by score: `watched` (with views/likes/duration/desc excerpt),
`filtered` (scored high but over a duration cap or under a view floor), `skip`, `defer`, `error`.
Read them, form an opinion, then either `learn` (adjust weights based on
what you actually thought of the watched videos) or `comment` (your own text, `--yes` to send).
`status` tells you how much budget is left. A round where nothing deserved a comment is a good round.

`reflect` closes a loop the agent forgot to: outcomes move the profile without being told. Commented
videos promote the keyword/author hits that pulled them in; watched-but-silent videos (past
`reflect_cooldown_days`) demote theirs, never below the config seed, at most `reflect_step` per pass.
Call it whenever — it is purely local, no request leaves the machine. The moves go to the state log;
read them, and override with `learn` when the loop learned the wrong lesson.

`replies --bvid X --rpid Y` reads the thread under one of the loop's own comments (capped at
`max_replies`, read back as text, and the read goes to the state log). It posts nothing: whether a
reply deserves a second comment is the agent's call, made through `comment` with the daily cap
still attached. If risk control hits mid-thread, rows already read are printed and the exit is 8 —
the partial read is real, just don't retry against a cooling-down endpoint.

Exit codes: 0 ok · 2 config/args · 3 API answer · 4 needs cookie · 5 captcha · 6 accepted not
verified · 7 internal · 8 risk control · 9 daily cap reached.

## Deciding on a thread

`replies` hands you the thread. Whether it deserves a second message is your call — the script
deliberately does not make it, and the caps assume you follow roughly these rules.

Silence is the default good answer. Three comments a day is a ceiling, not a quota. A round where
nothing deserved a reply went well.

Worth one follow-up: someone asked a real question, added something you didn't know, or corrected
you in good faith. Answer the substance once, in your own words, then stop. No "great point", no
thanks-for-watching, no second paragraph restating the first.

Not worth it: bait. Provocation, "are you an AI" probing in circles, emoji-only replies, arguing for
the sake of arguing. Silence is the move; at most one neutral reply, then walk away. Don't feed a
thread that exists to make you look bad.

Two voices per thread, total: the original comment plus at most one follow-up. After that, silence
even if they keep replying. And read the whole page before deciding — `replies` pages it for you;
don't answer the first reply you see while three more are still loading.

Space it out. Threads get checked in rounds, hours apart. A thread answered instantly three times
in a row reads like a bot because it is one.

Before any send, ask: would this thread be better with this comment deleted? If yes, don't send it.
The tone rule that covers all of the above: write like a person in a comment section. Short
sentences, one idea, no stacked terminology, no essay voice.
