#!/usr/bin/env python3
"""Autonomous Bilibili browsing loop: pull the following feed, pick videos by an interest profile,
watch them, log what was learned, and (optionally) let the agent comment on its own judgement.

This is the "keep the fish tank running" skill: an agent session calls `run`, reads the decision
list it prints, decides which videos deserve a comment, writes the comment text itself, and posts
it with `comment`. Nothing here asks a human to approve each step — but nothing here fabricates
comment text either. The intelligence is expected to live on the caller side; this script keeps
the memory (state file), the pacing, and the guardrails.

Guardrails that stay non-negotiable:
  - the following feed needs a logged-in cookie; without one `run` exits 4 and says so
  - risk-control answers (-352 / -412 / -509 / -799, or code 0 with v_voucher) abort the whole
    round at once; more requests while cooling down only widen the block
  - a captcha answer to a send (12015) stops the run; this client will not solve it
  - every real send is read back afterwards, because success code + invisible comment is exactly
    what a shadow limitation looks like
  - sends are capped per day by the state file; the cap is config, not code

Standard library only. Cookie values, csrf tokens and signatures are never printed.

Exit codes:
  0 success (a round that decided "comment nothing" is still success)
  2 bad local configuration or arguments (unreadable config/state, missing --bvid/--message)
  3 the endpoint answered with a non-zero code, or answered with something unreadable
  4 this capability needs data the run does not have (no cookie for the feed)
  5 stopped: a captcha (slider) is required — finish it in a browser
  6 send was accepted but could not be read back: possibly hidden or shadow-limited
  7 unexpected internal error (set BILI_DEBUG=1 to get the traceback)
  8 risk control: the round is aborted, not retried
  9 daily send cap reached: the state file says this account has commented enough today
130 interrupted by the user (Ctrl-C)

The transport (`Client.opener`) and the clock/sleep (`Client.sleeper`) are injectable so the
offline suite can exercise every branch without a request leaving the machine.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.bilibili.com"
FEED_PATH = "/x/polymer/web-dynamic/v1/feed/all"
VIEW_PATH = "/x/web-interface/view"
NAV_PATH = "/x/web-interface/nav"
ADD_PATH = "/x/v2/reply/add"
FLAT_PATH = "/x/v2/reply"
REPLY_PATH = "/x/v2/reply/reply"

# The mixin table the web endpoints use for WBI signing (64 entries, documented in
# bilibili-API-collect; same table bili-read ships).
MIXIN_KEY_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]

RISK_CODES = frozenset({-352, -412, -509, -799})
CAPTCHA_CODES = {12015, 12020}
ERROR_NOTES = {
    -101: "not logged in: the cookie was rejected or expired",
    -352: "risk control: the request looked automated",
    -412: "request blocked by risk control",
    -403: "permission denied or a signature this endpoint does not accept",
    -509: "request flooded, slow down",
    -799: "too many requests",
}

MAX_RESPONSE_BYTES = 4 * 1024 * 1024
REQUEST_TIMEOUT = 30
MIN_SLEEP = 0.1
DEFAULT_SLEEP = 1.5
MAX_MESSAGE_CHARS = 1000
PUBLISH_DELAY = 3

EXIT_OK, EXIT_CONFIG, EXIT_API, EXIT_NEEDS = 0, 2, 3, 4
EXIT_CAPTCHA, EXIT_UNVERIFIED, EXIT_UNEXPECTED, EXIT_RISK, EXIT_CAP = 5, 6, 7, 8, 9
EXIT_INTERRUPTED = 130

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/126.0 Safari/537.36")

DEFAULT_CONFIG = {
    "keywords": {},
    "authors": {},
    "min_score": 1.0,
    "max_watch": 5,
    "max_decisions": 10,
    "daily_comment_cap": 3,
    # feed pulls one page per round unless asked otherwise; each extra page is one signed request
    "max_pages": 1,
    # 0 means "no filter" for the three below: duration cap (seconds), view floor, per-author cap
    "max_duration": 0,
    "min_views": 0,
    "max_per_author": 0,
    # reflect demotes a watched-but-never-mentioned video only after this many days
    "reflect_cooldown_days": 3,
    # one reflect pass moves a weight by at most this much; keeps self-editing bounded
    "reflect_step": 0.5,
    # how many reply rows `replies` prints at most (the endpoint still pages; we do not chase them)
    "max_replies": 20,
}

DEFAULT_STATE = {"seen": {}, "profile": {"keywords": {}, "authors": {}},
                 "sends": {}, "log": [], "identity": None}


class FeedError(Exception):
    """A failure with a classification and an exit code, so main() never shows a bare stack."""

    def __init__(self, message: str, exit_code: int = EXIT_API):
        super().__init__(message)
        self.exit_code = exit_code


class RiskControl(FeedError):
    def __init__(self, message: str):
        super().__init__(message, EXIT_RISK)


def log(message: str) -> None:
    print(message, file=sys.stderr)


def normalize_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def describe(url: str) -> str:
    """Host+path only: query strings carry WBI signatures and cookies never belong in logs."""
    parts = urllib.parse.urlsplit(url)
    return f"{parts.netloc}{parts.path}" if parts.netloc else url


def today(now: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(now))


# --------------------------------------------------------------------------- transport


# --------------------------------------------------------------------------- risk-cooldown memory
#
# The platform's own guidance, recorded in docs/api-notes.md §Risk controls, is that a risk-control answer
# is terminal: `-412` means the client is already flagged and `-509`/`-799` that the caller is over the
# limit, and retrying makes it worse. bili_feed has always honoured that *inside one run*. This extends it
# across runs, because the operator's next command is a fresh process and would otherwise walk straight
# back into a cooling-down endpoint. It is a self-imposed wait, not a way around anything: the only effect
# is that we send fewer requests when the platform has already said no.

COOLDOWN_BASE_S = 900      # 15 minutes after the first refusal
COOLDOWN_MAX_S = 86400     # a day, and no further doubling beyond that


def cooldown_window(strikes: int) -> int:
    """Exponential backoff on consecutive risk answers, capped at a day."""
    return min(COOLDOWN_BASE_S * (2 ** max(0, int(strikes) - 1)), COOLDOWN_MAX_S)


def cooldown_remaining(path: str, now: float) -> tuple[int, dict]:
    """(seconds still held back, the record that says why). Expired records read as clear."""
    record = read_json(path, {})
    if not record:
        return 0, record
    until = float(record.get("until") or 0)
    return (int(max(0.0, until - float(now))), record)


def note_risk(path: str, code, now: float) -> dict:
    """Record a risk-control answer, so the next process start does not re-attempt it."""
    previous = read_json(path, {})
    strikes = int(previous.get("strikes") or 0) + 1
    window = cooldown_window(strikes)
    record = {"strikes": strikes, "code": code, "since": int(now), "until": int(now + window),
              "window_seconds": window}
    write_json(path, record)
    return record


def default_opener(request, timeout):
    return urllib.request.urlopen(request, timeout=timeout)


class Client:
    """Minimal JSON/POST client with WBI signing, pacing and risk-code classification.

    Self-contained on purpose (like every skill in this bundle): a session may ship this directory
    alone, so there is no import of the sibling bili-read script.
    """

    def __init__(self, cookie: dict | None = None, sleep: float = DEFAULT_SLEEP,
                 opener=None, sleeper=None, clock=time.time,
                 cooldown_path: str | None = None, respect_cooldown: bool = True):
        self.cookie = dict(cookie or {})
        if sleep < MIN_SLEEP:
            log(f"warning: sleep {sleep}s is below the {MIN_SLEEP}s floor, using {MIN_SLEEP}s")
            sleep = MIN_SLEEP
        self.sleep = sleep
        # explicit None checks: a recorder with __len__ is falsy while empty, and `or` would
        # silently swap the real transport back in
        self.opener = default_opener if opener is None else opener
        self.sleeper = time.sleep if sleeper is None else sleeper
        self.clock = clock
        self.cooldown_path = cooldown_path
        self.respect_cooldown = respect_cooldown
        self.cooldown_blocked = 0
        self._keys: tuple[str, str] | None = None
        self.requests = 0

    @property
    def headers(self) -> dict:
        headers = {"User-Agent": USER_AGENT, "Referer": "https://www.bilibili.com/",
                   "Accept": "application/json, text/plain, */*"}
        if self.cookie:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookie.items())
        return headers

    def _record_cooldown(self, code) -> None:
        """Remember a refusal so the next process start does not re-attempt it."""
        if not self.cooldown_path:
            return
        record = note_risk(self.cooldown_path, code, self.clock())
        log(f"cooldown recorded: holding back for {record['window_seconds']}s "
            f"(strike {record['strikes']}) in {self.cooldown_path}")

    def _fetch(self, url: str, body: bytes | None = None):
        if self.cooldown_path and self.respect_cooldown:
            remaining, record = cooldown_remaining(self.cooldown_path, self.clock())
            if remaining > 0:
                self.cooldown_blocked += 1
                raise RiskControl(
                    f"holding off, nothing was sent: the platform answered code {record.get('code')} "
                    f"{record.get('strikes')} time(s) and {remaining}s of the recorded cooldown still stands "
                    f"({self.cooldown_path}). Retrying now widens it - see docs/api-notes.md, risk controls. "
                    "Use --reset-cooldown once that wait has passed.")
        request = urllib.request.Request(url, data=body, headers=self.headers)
        self.sleeper(self.sleep)
        self.requests += 1
        try:
            with self.opener(request, REQUEST_TIMEOUT) as response:
                raw = response.read(MAX_RESPONSE_BYTES)
        except urllib.error.HTTPError as error:
            raise FeedError(f"HTTP {error.code} from {describe(url)}") from error
        except urllib.error.URLError as error:
            raise FeedError(f"network failure for {describe(url)}: {getattr(error, 'reason', error)}") from error
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except ValueError as error:
            preview = re.sub(r"\s+", " ", raw.decode("utf-8", "replace"))[:160]
            raise FeedError(f"{describe(url)} answered with something that is not JSON ({error}); "
                            f"start of body: {preview!r}") from error
        if not isinstance(payload, dict):
            raise FeedError(f"{describe(url)} returned {type(payload).__name__}, not a JSON object")
        return payload

    def get(self, path: str, params: dict | None = None, allow=(0,)):
        query = urllib.parse.urlencode(params or {})
        payload = self._fetch(f"{API}{path}?{query}" if query else f"{API}{path}")
        return self._check(path, payload, allow)

    def post(self, path: str, fields: dict):
        body = urllib.parse.urlencode(fields).encode("utf-8")
        payload = self._fetch(f"{API}{path}", body)
        return self._check(path, payload, (0,))

    def _check(self, path: str, payload: dict, allow):
        code = payload.get("code")
        if code is not None and code not in tuple(allow):
            note = ERROR_NOTES.get(code, "")
            message = f"{path}: code {code} ({payload.get('message')}) {note}".strip()
            if code in RISK_CODES:
                self._record_cooldown(code)
                raise RiskControl(message + " - the IP or fingerprint is cooling down; retrying now widens it")
            raise FeedError(message)
        data = payload.get("data")
        if isinstance(data, dict) and data.get("v_voucher"):
            self._record_cooldown("v_voucher")
            raise RiskControl(f"{path}: code 0 with a v_voucher challenge - treat it as a refusal, "
                              "not as an empty result")
        if payload.get("v_voucher"):
            self._record_cooldown("v_voucher")
            raise RiskControl(f"{path}: code 0 with a v_voucher challenge - treat it as a refusal")
        return data

    def wbi_keys(self) -> tuple[str, str]:
        if self._keys is None:
            data = self.get(NAV_PATH, allow=(0, -101)) or {}
            image = data.get("wbi_img") or {}
            self._keys = (image.get("img_url", "").rsplit("/", 1)[-1].split(".", 1)[0],
                          image.get("sub_url", "").rsplit("/", 1)[-1].split(".", 1)[0])
            if not all(self._keys):
                raise FeedError("WBI keys unavailable from x/web-interface/nav: no wbi_img URLs "
                                "in the response")
        return self._keys

    def signed(self, params: dict) -> dict:
        img_key, sub_key = self.wbi_keys()
        raw = img_key + sub_key
        if len(raw) < max(MIXIN_KEY_TAB) + 1:
            raise FeedError(f"WBI keys too short ({len(raw)} chars); cannot build a mixin key")
        mixin = "".join(raw[index] for index in MIXIN_KEY_TAB)[:32]
        payload = dict(params)
        payload["wts"] = int(self.clock())
        clean = {key: re.sub(r"[!'()*]", "", str(value)) for key, value in payload.items() if key != "rid"}
        text = urllib.parse.urlencode(dict(sorted(clean.items())), quote_via=urllib.parse.quote)
        payload["w_rid"] = hashlib.md5((text + mixin).encode("utf-8")).hexdigest()
        return payload


def load_cookie(path: str | None) -> dict:
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8-sig") as handle:
            raw = handle.read().strip()
    except OSError as error:
        raise FeedError(f"cannot read cookie file {path}: {error.strerror or error}", EXIT_CONFIG) from error
    pairs = {}
    for part in raw.split(";"):
        if "=" in part:
            key, value = part.split("=", 1)
            pairs[key.strip()] = value.strip()
    if not pairs:
        raise FeedError(f"cookie file {path} holds no `name=value` pairs", EXIT_CONFIG)
    log("cookie loaded from " + path + " (names: " + ", ".join(sorted(pairs)) + ", values never printed)")
    return pairs


# --------------------------------------------------------------------------- state & profile


def read_json(path: str, default):
    try:
        with open(path, encoding="utf-8") as handle:
            value = json.load(handle)
    except FileNotFoundError:
        return default
    except OSError as error:
        raise FeedError(f"cannot read {path}: {error.strerror or error}", EXIT_CONFIG) from error
    except ValueError as error:
        raise FeedError(f"{path} is not valid JSON: {error}", EXIT_CONFIG) from error
    if not isinstance(value, dict):
        raise FeedError(f"{path} must hold a JSON object", EXIT_CONFIG)
    return value


def write_json(path: str, value: dict) -> None:
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=1, sort_keys=True)
        handle.write("\n")
    os.replace(tmp, path)


def cookie_mid(cookie: dict) -> str | None:
    """DedeUserID is the account's own declaration of its mid; no network needed to read it."""
    raw = str(cookie.get("DedeUserID", "")).strip()
    return raw if raw.isdigit() and int(raw) > 0 else None


def bind_identity(client: Client, state: dict, cookie: dict, state_path: str) -> None:
    """A state file belongs to one account. Mixing two budgets or two memories in one file
    is exactly the multi-account failure this refuses; run each account with its own --state."""
    mid = cookie_mid(cookie)
    if mid is None:
        return  # no identity claim in the cookie (offline runs, partial exports): nothing to bind
    bound = state.get("identity")
    if bound is None:
        # legacy state files predate the field; adopt the cookie's claim, then confirm it live
        data = client.get(NAV_PATH, allow=(0, -101)) or {}
        if not data.get("isLogin"):
            raise FeedError("cookie claims an account but nav says it is not logged in; "
                            "refusing to bind this state file to a dead session", EXIT_CONFIG)
        live = str(data.get("mid") or "")
        if live and live != mid:
            raise FeedError(f"cookie says mid {mid} but nav answers {live}; "
                            "the session and the cookie disagree", EXIT_CONFIG)
        state["identity"] = {"mid": mid}
        log(f"state bound to mid {mid} (first run with this cookie)")
    elif str(bound.get("mid")) != mid:
        raise FeedError(f"state file {state_path} belongs to mid {bound.get('mid')}, "
                        f"cookie is mid {mid}; use a separate --state file per account",
                        EXIT_CONFIG)


def merged_profile(config: dict, state: dict) -> dict:
    """Config gives the seed weights; the state file carries what the agent has learned since."""
    profile = {"keywords": {**config.get("keywords", {}),
                            **state.get("profile", {}).get("keywords", {})},
               "authors": {**config.get("authors", {}),
                           **state.get("profile", {}).get("authors", {})}}
    for table in profile.values():
        for key, weight in list(table.items()):
            if not isinstance(weight, (int, float)):
                raise FeedError(f"profile weight for {key!r} is {type(weight).__name__}, not a number",
                                EXIT_CONFIG)
    return profile


def score_of(title: str, author: str, profile: dict) -> tuple[float, list, list]:
    reasons = []
    hits = []
    score = 0.0
    lowered = title.lower()
    for word, weight in profile["keywords"].items():
        if word.lower() in lowered:
            score += float(weight)
            reasons.append(f"keyword:{word}({weight:+g})")
            hits.append(["keywords", word])
    for name, weight in profile["authors"].items():
        if name.lower() in author.lower():
            score += float(weight)
            reasons.append(f"author:{name}({weight:+g})")
            hits.append(["authors", name])
    return score, reasons, hits


def flatten_feed(data: dict) -> list:
    """Pull (bvid, title, author) triples out of a dynamic feed response.

    Shape pinned against a live answer on 2026-12-19: `modules` is a dict keyed by module
    name, the author sits in module_author.name, and a video post carries its archive under
    module_dynamic.major.archive. The first live round crashed here because the old code
    iterated `modules` as a list and called .get on the string keys; non-video posts (opus,
    draw, ...) simply have major.archive null and are skipped, not crashed on.
    """
    rows = []
    for item in (data or {}).get("items") or []:
        if not isinstance(item, dict):
            continue
        modules = item.get("modules")
        if not isinstance(modules, dict):
            continue
        dynamic = modules.get("module_dynamic")
        dynamic = dynamic if isinstance(dynamic, dict) else {}
        major = dynamic.get("major")
        major = major if isinstance(major, dict) else {}
        archive = major.get("archive")
        author_mod = modules.get("module_author")
        author_mod = author_mod if isinstance(author_mod, dict) else {}
        author = author_mod.get("name") or ""
        if isinstance(archive, dict) and archive.get("bvid"):
            rows.append({"bvid": archive["bvid"],
                         "title": archive.get("title", ""),
                         "author": author if isinstance(author, str) else "",
                         "aid": archive.get("aid")})
    return rows


# --------------------------------------------------------------------------- commands


def fetch_feed(client: Client, config: dict) -> tuple[list, int]:
    """Pull up to max_pages of the following feed, following the offset the answer carries.

    Page 1 alone is the default: a second page is a second signed request against a risk-controlled
    endpoint, and most rounds do not need it. has_more without an offset stops the walk — that is a
    shape change, not a hint to guess parameters.
    """
    max_pages = max(1, int(config.get("max_pages", DEFAULT_CONFIG["max_pages"])))
    rows: list = []
    seen_bvids: set = set()
    pages = 0
    offset = None
    for page in range(1, max_pages + 1):
        params = {"timezone_offset": -480, "page": page, "features": "itemOpusStyle"}
        if offset:
            params["offset"] = offset
        data = client.get(FEED_PATH, client.signed(params))
        pages += 1
        for row in flatten_feed(data):
            if row["bvid"] not in seen_bvids:
                seen_bvids.add(row["bvid"])
                rows.append(row)
        data = data or {}
        if not data.get("has_more"):
            break
        offset = data.get("offset")
        if not offset:
            log("answer claims has_more but carries no offset; stopping at one page")
            break
    return rows, pages


def cmd_run(args, client: Client, state: dict, config: dict) -> int:
    if not client.cookie.get("SESSDATA"):
        print("The following feed needs a logged-in cookie (SESSDATA). Run bili-login first and pass "
              "--cookie-file. Nothing was fetched.")
        return EXIT_NEEDS
    profile = merged_profile(config, state)
    try:
        rows, pages = fetch_feed(client, config)
    except RiskControl as error:
        print(f"Round aborted by risk control: {error}\n- do not re-run now; wait several minutes.")
        return EXIT_RISK
    if not rows:
        # json mode keeps stdout parseable; the hint is for humans, so it rides stderr there
        print("Feed returned no parsable videos. An empty list can also mean a shape change or a "
              "silent risk answer; check `status` and retry once after a pause, not in a loop.",
              file=sys.stderr if args.format == "json" else sys.stdout)
    seen = state["seen"]
    stats = {"total": len(rows), "pages": pages, "fresh": 0, "watched": 0, "filtered": 0,
             "skipped_seen": 0, "below_min": 0}
    per_author: dict = {}
    decisions = []
    for row in rows:
        if row["bvid"] in seen:
            stats["skipped_seen"] += 1
            continue
        stats["fresh"] += 1
        score, reasons, hits = score_of(row["title"], row["author"], profile)
        if score < float(config.get("min_score", DEFAULT_CONFIG["min_score"])):
            stats["below_min"] += 1
            record = {"bvid": row["bvid"], "title": row["title"], "author": row["author"],
                      "score": round(score, 3), "action": "skip", "why": reasons}
            seen[row["bvid"]] = {"ts": int(client.clock()), "action": "skip", "score": round(score, 3)}
            decisions.append(record)
            continue
        author_cap = int(config.get("max_per_author", 0) or 0)
        if author_cap and row["author"] and per_author.get(row["author"], 0) >= author_cap:
            record = {"bvid": row["bvid"], "title": row["title"], "author": row["author"],
                      "score": round(score, 3), "action": "defer",
                      "why": reasons + [f"author cap ({author_cap}) reached this round"]}
            decisions.append(record)
            continue
        if stats["watched"] >= int(config.get("max_watch", DEFAULT_CONFIG["max_watch"])):
            record = {"bvid": row["bvid"], "title": row["title"], "author": row["author"],
                      "score": round(score, 3), "action": "defer",
                      "why": reasons + ["watch budget reached"]}
            decisions.append(record)
            continue
        try:
            detail = client.get(VIEW_PATH, {"bvid": row["bvid"]}) or {}
        except RiskControl as error:
            print(f"Round aborted by risk control while fetching view: {error}\n"
                  "- decisions above are kept in the state file; do not re-run now.")
            state["log"].append({"ts": int(client.clock()), "event": "risk", "where": "view"})
            return EXIT_RISK
        except FeedError as error:
            record = {"bvid": row["bvid"], "title": row["title"], "author": row["author"],
                      "score": round(score, 3), "action": "error", "why": [str(error)[:120]]}
            decisions.append(record)
            continue
        stat = detail.get("stat") or {}
        why = list(reasons)
        duration_cap = int(config.get("max_duration", 0) or 0)
        view_floor = int(config.get("min_views", 0) or 0)
        if duration_cap and (detail.get("duration") or 0) > duration_cap:
            why.append(f"duration {detail.get('duration')}s over cap {duration_cap}s")
        if view_floor and (stat.get("view") or 0) < view_floor:
            why.append(f"views {stat.get('view')} below floor {view_floor}")
        if len(why) > len(reasons):
            # hard filter: a view request was spent to learn this, but it does not count as watched
            stats["filtered"] += 1
            record = {"bvid": row["bvid"], "title": detail.get("title", row["title"]),
                      "author": (detail.get("owner") or {}).get("name", row["author"]),
                      "score": round(score, 3), "action": "filtered", "why": why,
                      "duration": detail.get("duration"), "views": stat.get("view")}
            seen[row["bvid"]] = {"ts": int(client.clock()), "action": "filtered",
                                 "score": round(score, 3)}
            decisions.append(record)
            continue
        stats["watched"] += 1
        if row["author"]:
            per_author[row["author"]] = per_author.get(row["author"], 0) + 1
        record = {"bvid": row["bvid"],
                  "title": detail.get("title", row["title"]),
                  "author": (detail.get("owner") or {}).get("name", row["author"]),
                  "score": round(score, 3), "action": "watched", "why": reasons,
                  "views": stat.get("view"), "likes": stat.get("like"),
                  "duration": detail.get("duration"), "aid": detail.get("aid"),
                  "desc": (detail.get("desc") or "")[:200]}
        seen[row["bvid"]] = {"ts": int(client.clock()), "action": "watched", "score": round(score, 3),
                             "aid": detail.get("aid"), "hits": hits}
        decisions.append(record)
    decisions.sort(key=lambda record: (-record["score"], record["bvid"]))
    decisions = decisions[: int(config.get("max_decisions", DEFAULT_CONFIG["max_decisions"]))]
    state["log"].append({"ts": int(client.clock()), "event": "run", **stats})
    del state["log"][:-200]
    write_json(args.state, state)

    if args.format == "json":
        json.dump({"ok": True, "stats": stats, "decisions": decisions,
                   "comment_budget": remaining_budget(state, config)}, sys.stdout,
                  ensure_ascii=False, indent=1)
        print()
    else:
        print("# Feed round")
        print(f"- items: {stats['total']} over {stats['pages']} page(s), fresh: {stats['fresh']}, "
              f"watched: {stats['watched']}, filtered: {stats['filtered']}, "
              f"already seen: {stats['skipped_seen']}, below threshold: {stats['below_min']}")
        print(f"- comment budget left today: {remaining_budget(state, config)}")
        print("\n## Decisions (watched first, then skips)")
        for record in decisions:
            extras = ""
            if record["action"] == "watched":
                extras = f" views={record.get('views')} likes={record.get('likes')}"
            print(f"- [{record['action']}] {record['bvid']} score={record['score']} "
                  f"「{record['title']}」 by {record['author']}{extras}"
                  + (f"  ({', '.join(record['why'])})" if record["why"] else ""))
        print("\nThe agent decides what to do next: write a comment for a watched video with the "
              "`comment` subcommand (needs --yes and a cookie), or teach the profile with `learn`. "
              "This script does not draft comment text; that judgement belongs to the caller.")
    return EXIT_OK


def remaining_budget(state: dict, config: dict) -> int:
    used = int(state.get("sends", {}).get(today(), 0))
    return max(0, int(config.get("daily_comment_cap", DEFAULT_CONFIG["daily_comment_cap"])) - used)


def cmd_comment(args, client: Client, state: dict, config: dict) -> int:
    text = (args.message or "").strip()
    if not text:
        print("--message is empty")
        return EXIT_CONFIG
    if len(text) > MAX_MESSAGE_CHARS:
        print(f"Refusing: {len(text)} characters exceeds the {MAX_MESSAGE_CHARS} character limit.")
        return EXIT_CONFIG
    if not args.yes:
        print(f"DRY RUN: would comment on {args.bvid}: {text!r}")
        print("Nothing was sent. Re-run with --yes and a cookie file to post this under the account.")
        return EXIT_OK
    missing = [name for name in ("SESSDATA", "bili_jct") if not client.cookie.get(name)]
    if missing:
        print("A real send needs these cookies, which are missing: " + ", ".join(missing))
        return EXIT_CONFIG
    if remaining_budget(state, config) <= 0:
        print(f"Daily comment cap ({config.get('daily_comment_cap', DEFAULT_CONFIG['daily_comment_cap'])}) "
              f"reached for {today()}. The loop respects it; do not edit the state file to get around it.")
        return EXIT_CAP
    try:
        detail = client.get(VIEW_PATH, {"bvid": args.bvid}) or {}
    except RiskControl as error:
        print(f"Not sent: risk control on view ({error})")
        return EXIT_RISK
    oid = detail.get("aid")
    if not oid:
        print(f"Not sent: {VIEW_PATH} returned code 0 with no aid for {args.bvid}")
        return EXIT_API
    fields = {"type": "1", "oid": str(oid), "message": text, "plat": "1",
              "csrf": client.cookie["bili_jct"]}
    try:
        payload = client._fetch(f"{API}{ADD_PATH}", urllib.parse.urlencode(fields).encode("utf-8"))
    except FeedError as error:
        print(f"Not sent: {error}")
        return error.exit_code
    code = payload.get("code")
    if code in RISK_CODES:
        print(f"Not sent: code {code} ({payload.get('message')}) - risk control. Re-running now widens it.")
        return EXIT_RISK
    if code in CAPTCHA_CODES:
        print(f"Stopped: code {code} asks for a captcha (slider). Finish it in a browser; this client "
              "will not solve it and retrying does not help.")
        return EXIT_CAPTCHA
    if code != 0:
        print(f"Not sent: code {code} ({payload.get('message')}) - see the Bilibili comment error list.")
        return EXIT_API
    rpid = (payload.get("data") or {}).get("rpid")
    print(f"Send accepted, rpid {rpid}. Verifying visibility...")
    client.sleeper(PUBLISH_DELAY)
    visible = False
    risk = False
    tried = []
    if rpid:
        # Live check 2026-12-20: the old flat /x/v2/reply answers -400 on this account, while the
        # WBI-signed hot feed serves the comment. Signed channel first, the rest as fallbacks.
        # A risk-control answer aborts the chain outright — probing sibling feeds while cooling
        # down only widens the block.
        base = {"type": 1, "oid": oid, "mode": 2}
        channels = (
            ("/x/v2/reply/wbi/main", lambda: client.signed(base)),
            ("/x/v2/reply/main", lambda: dict(base, next=0)),
            (FLAT_PATH, lambda: {"type": "1", "oid": str(oid), "pn": "1", "ps": "49", "sort": "2"}),
        )
        for label, build in channels:
            try:
                data = client.get(label, build()) or {}
            except RiskControl as error:
                tried.append(f"{label}: risk control ({str(error)[:120]})")
                risk = True
                break
            except FeedError as error:
                tried.append(f"{label}: read-back failed: {str(error)[:120]}")
                continue
            rows = data.get("replies") or []
            visible = any(str(row.get("rpid")) == str(rpid) for row in rows)
            tried.append(f"{label}: {len(rows)} row(s), "
                         f"{'found' if visible else 'not found'} rpid {rpid}")
            if visible:
                break
    else:
        tried.append("the send returned no rpid, so there is nothing to read back")
    state["sends"][today()] = int(state.get("sends", {}).get(today(), 0)) + 1
    entry = state["seen"].get(args.bvid, {"ts": int(client.clock()), "action": "commented"})
    entry["action"] = "commented"
    state["seen"][args.bvid] = entry
    state["log"].append({"ts": int(client.clock()), "event": "comment", "bvid": args.bvid,
                         "rpid": rpid, "visible": visible})
    del state["log"][:-200]
    write_json(args.state, state)
    for line in tried:
        print(f"- checked {line}")
    if visible:
        print("Verified: the comment appears in the comment feed. Budget consumed; state saved.")
        return EXIT_OK
    if risk:
        print("Read-back hit risk control. The send itself was accepted and the budget is spent, "
              "but the comment is not confirmed visible. Do not re-run to chase it - let the "
              "account cool down instead.")
        return EXIT_RISK
    print("NOT verified: accepted but not readable back. Treat it as 'accepted, not confirmed' - "
          "this is what a hidden or pending-review comment looks like. Budget was still consumed.")
    return EXIT_UNVERIFIED


def cmd_learn(args, client: Client, state: dict, config: dict) -> int:
    profile = state.setdefault("profile", {"keywords": {}, "authors": {}})
    table = profile["authors"] if args.author else profile["keywords"]
    name, _, weight = args.set_pair.partition("=")
    name = name.strip()
    if not name:
        print("--set expects name=weight, e.g. --set 量化=2.5")
        return EXIT_CONFIG
    if weight and args.bump is not None:
        print("--set name=weight and --bump cannot be combined; pick one")
        return EXIT_CONFIG
    if not weight and args.bump is None:
        print("learn needs an explicit weight (--set name=2.5) or a delta (--set name --bump 0.5)")
        return EXIT_CONFIG
    try:
        value = float(weight) if weight else table.get(name, 0.0) + args.bump
    except ValueError:
        print(f"--set weight {weight!r} is not a number")
        return EXIT_CONFIG
    table[name] = value
    write_json(args.state, state)
    label = "author" if args.author else "keyword"
    print(f"learned: {label} {name!r} -> {value:+g} (saved to {args.state})")
    return EXIT_OK


def cmd_profile(args, client: Client, state: dict, config: dict) -> int:
    profile = merged_profile(config, state)
    print("# Interest profile (config seeds + learned state, learned wins)")
    for label in ("keywords", "authors"):
        rows = ", ".join(f"{word}:{weight:+g}" for word, weight in sorted(profile[label].items())) or "(none)"
        print(f"- {label}: {rows}")
    print(f"- min_score: {config.get('min_score', DEFAULT_CONFIG['min_score'])}, "
          f"daily_comment_cap: {config.get('daily_comment_cap', DEFAULT_CONFIG['daily_comment_cap'])}")
    return EXIT_OK


def cmd_reflect(args, client: Client, state: dict, config: dict) -> int:
    """Learn from the loop's own behaviour instead of only from the agent's `learn` calls.

    Outcome rules, deliberately boring: commenting on a video means the profile words that
    pulled it in were right (+step); watching and never mentioning it after a cooldown means
    they were probably wrong (-step, but never below the config seed). A single pass moves any
    weight at most `reflect_step`, and every move is logged so a human can read what the loop
    decided about itself.
    """
    seen = state.get("seen", {})
    profile = state.setdefault("profile", {"keywords": {}, "authors": {}})
    seeds = {**config.get("keywords", {}), **config.get("authors", {})}
    step = float(config.get("reflect_step", DEFAULT_CONFIG["reflect_step"]))
    cooldown = int(config.get("reflect_cooldown_days",
                              DEFAULT_CONFIG["reflect_cooldown_days"])) * 86400
    now = int(client.clock())
    commented = {b for b, v in seen.items() if v.get("action") == "commented"}
    moves: dict = {}   # (table, name) -> delta accumulated this pass
    demoted = promoted = 0
    for bvid, entry in seen.items():
        action = entry.get("action")
        if action not in ("watched", "commented"):
            continue
        if action == "watched" and now - int(entry.get("ts", now)) < cooldown:
            continue  # too fresh to call silence a verdict
        for table, name in entry.get("hits") or []:
            if action == "commented":
                delta = step
                promoted += 1
            else:
                seed = float(seeds.get(name, 0.0))
                current = profile.get(table, {}).get(name, seed)
                if current <= seed:
                    continue  # already back at the seed; no self-reinforcing decay
                delta = -step
                demoted += 1
            moves[(table, name)] = round(moves.get((table, name), 0.0) + delta, 6)
    if not moves:
        print("# Reflect\n- nothing to learn this pass "
              f"({len(commented)} commented, cooldown {cooldown // 86400}d, step {step:+g})")
        return EXIT_OK
    for (table, name), delta in sorted(moves.items()):
        target = profile.setdefault(table, {})
        seed = float(seeds.get(name, 0.0))
        old = float(target.get(name, seed))
        bounded = max(-step, min(step, delta))  # one step per pass even with multi-hits
        new = max(seed, old + bounded) if bounded < 0 else old + bounded
        target[name] = round(new, 6)
        state.setdefault("log", []).append({"ts": now, "event": "reflect", "table": table,
                                            "name": name, "from": round(old, 6),
                                            "to": round(new, 6), "delta": round(new - old, 6)})
    state.setdefault("log", []).append({"ts": now, "event": "reflect_pass",
                                        "moves": len(moves), "promoted": promoted,
                                        "demoted": demoted})
    del state["log"][:-200]
    write_json(args.state, state)
    print(f"# Reflect ({promoted} promote, {demoted} demote signals, {len(moves)} weights moved)")
    for (table, name), delta in sorted(moves.items()):
        print(f"- {table[:-1]} {name!r}: {profile[table][name]:+g}")
    print("Saved. Weights move at most one step per pass and never below the config seed, so a "
          "bad week cannot self-amplify the profile into nonsense.")
    return EXIT_OK


def cmd_replies(args, client: Client, state: dict, config: dict) -> int:
    """Read replies under one of the loop's own comments. Capped, read-only, never auto-answers.

    Someone arguing with the agent is the most interesting signal the loop can get - but what to
    do with it stays the caller's judgement, which is why this prints text and posts nothing.
    """
    if not args.bvid or not args.rpid:
        print("replies needs --bvid and --rpid (the comment whose thread to read)")
        return EXIT_CONFIG
    try:
        detail = client.get(VIEW_PATH, {"bvid": args.bvid}) or {}
    except RiskControl as error:
        print(f"Aborted by risk control while resolving the video: {error}\n- wait minutes, do not retry now.")
        return EXIT_RISK
    except FeedError as error:
        print(f"Not read: {error}")
        return error.exit_code
    oid = detail.get("aid")
    if not oid:
        print(f"Not read: {VIEW_PATH} returned code 0 with no aid for {args.bvid}")
        return EXIT_API
    limit = int(config.get("max_replies", DEFAULT_CONFIG["max_replies"]))
    rows: list = []
    page = 1
    risk_hit = False
    while len(rows) < limit:
        ps = str(min(20, limit - len(rows)))
        try:
            feed = client.get(REPLY_PATH, {"type": "1", "oid": str(oid), "root": str(args.rpid),
                                           "pn": str(page), "ps": ps}) or {}
        except RiskControl as error:
            print(f"Aborted by risk control mid-thread: {error}\n"
                  f"- {len(rows)} row(s) already read are kept below; do not retry now.")
            risk_hit = True
            break
        except FeedError as error:
            print(f"Stopped paging: {error}")
            break
        batch = (feed.get("data") or {}).get("replies") or feed.get("replies") or []
        rows.extend(batch)
        page += 1
        if len(batch) == 0:
            break
    rows = rows[:limit]
    print(f"# Replies to rpid {args.rpid} on {args.bvid} ({len(rows)} shown"
          f"{', capped by max_replies' if page > 1 or len(rows) >= limit else ''})")
    for row in rows:
        who = (row.get("member") or {}).get("uname", "?")
        text = (row.get("content") or {}).get("message", "").replace("\n", " ")[:180]
        like = (row.get("like") if isinstance(row.get("like"), int) else 0) or 0
        print(f"- {who} (like {like}): {text}")
    if not rows:
        print("(none yet - empty thread is normal, not an error)")
    print("Read-only by design: this command will not answer them. Whether any reply deserves a "
          "second comment is the agent's call, and the daily cap still applies to whatever it decides.")
    state.setdefault("log", []).append({"ts": int(client.clock()), "event": "replies",
                                        "bvid": args.bvid, "rpid": args.rpid, "count": len(rows)})
    del state["log"][:-200]
    write_json(args.state, state)
    return EXIT_RISK if risk_hit else EXIT_OK


def cmd_status(args, client: Client, state: dict, config: dict) -> int:
    print("# Status")
    identity = state.get("identity")
    print(f"- account: mid {identity['mid']}" if identity else "- account: unbound (no identity in state)")
    print(f"- seen videos: {len(state.get('seen', {}))} "
          f"(watched: {sum(1 for v in state.get('seen', {}).values() if v.get('action') == 'watched')}, "
          f"commented: {sum(1 for v in state.get('seen', {}).values() if v.get('action') == 'commented')})")
    sends = state.get("sends", {})
    print(f"- comments sent today ({today()}): {sends.get(today(), 0)}; "
          f"budget left: {remaining_budget(state, config)}")
    remaining, record = cooldown_remaining(args.cooldown_file, client.clock())
    if remaining > 0:
        print(f"- risk cooldown: {remaining}s still held back (code {record.get('code')}, "
              f"strike {record.get('strikes')}) recorded in {args.cooldown_file}")
    elif record:
        print(f"- risk cooldown: clear (last record: code {record.get('code')}, "
              f"{int(record.get('since') or 0)})")
    else:
        print("- risk cooldown: no refusal recorded")
    print("\n## Last events")
    for event in state.get("log", [])[-10:]:
        print(f"- {json.dumps(event, ensure_ascii=False)}")
    return EXIT_OK


COMMANDS = {"run": cmd_run, "comment": cmd_comment, "learn": cmd_learn, "reflect": cmd_reflect,
            "replies": cmd_replies, "profile": cmd_profile, "status": cmd_status}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Autonomous Bilibili feed loop: watch by interest profile, log, comment on the "
                    "agent's own judgement. Read-only until you pass --yes to `comment`.")
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("--state", default="bili-feed-state.json",
                        help="Interest/profile/log JSON (created on first write).")
    parser.add_argument("--cooldown-file", default=None,
                        help="Where a risk-control refusal is remembered across runs. Defaults to "
                             "<--state>.cooldown, so the wait travels with the account it belongs to: "
                             "one state file per account was already the rule, and a shared cooldown "
                             "record would let one account's refusal block another. The first refusal "
                             f"holds back {COOLDOWN_BASE_S}s, doubling up to {COOLDOWN_MAX_S}s.")
    parser.add_argument("--reset-cooldown", action="store_true",
                        help="Clear the recorded cooldown before running (use once the wait has passed "
                             "and you want to try again).")
    parser.add_argument("--ignore-cooldown", action="store_true",
                        help="Send anyway while the recorded wait is open. Discouraged: the platform's "
                             "risk answer is terminal, and a fresh attempt widens it.")
    parser.add_argument("--config", default=None, help="JSON config overriding the defaults.")
    parser.add_argument("--cookie-file", default=os.environ.get("BILI_COOKIE_FILE"))
    parser.add_argument("--sleep", type=float, default=DEFAULT_SLEEP)
    # per-command flags (argparse tolerates them being passed to the wrong command; handlers check)
    parser.add_argument("--bvid")
    parser.add_argument("--rpid", help="replies: root comment id whose thread to read")
    parser.add_argument("--message")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--set", dest="set_pair", help="learn: name=weight (or --set name --bump 0.5)")
    parser.add_argument("--bump", type=float, default=None, help="learn: adjust an existing weight")
    parser.add_argument("--author", action="store_true", help="learn: the name is an uploader, not a keyword")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    return parser


def main(argv: list, opener=None, sleeper=None, clock=None) -> int:
    """`opener`, `sleeper` and `clock` are the offline-test seams; the CLI is unchanged."""
    normalize_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = dict(DEFAULT_CONFIG)
        if args.config:
            if not os.path.exists(args.config):
                log(f"error: config file {args.config} does not exist (exit {EXIT_CONFIG})")
                return EXIT_CONFIG
            config.update(read_json(args.config, {}))
        state = read_json(args.state, json.loads(json.dumps(DEFAULT_STATE)))
        for key in DEFAULT_STATE:
            state.setdefault(key, json.loads(json.dumps(DEFAULT_STATE[key])))
    except FeedError as error:
        log(f"error: {error} (exit {error.exit_code})")
        return error.exit_code
    try:
        cookie = load_cookie(args.cookie_file)
    except FeedError as error:
        log(f"error: {error} (exit {error.exit_code})")
        return error.exit_code
    if not args.cooldown_file:
        # Travels with the account's state file. A bare working-tree default would collide between
        # accounts and would be created by tests and library imports that never asked for it.
        args.cooldown_file = f"{args.state}.cooldown"
    if args.reset_cooldown and os.path.exists(args.cooldown_file):
        write_json(args.cooldown_file, {})
        log(f"cooldown record cleared in {args.cooldown_file}")
        if args.ignore_cooldown:
            log("note: --reset-cooldown already lifts the wait; --ignore-cooldown is redundant here")
    client = Client(cookie, sleep=args.sleep, opener=opener, sleeper=sleeper,
                    clock=clock or time.time,
                    cooldown_path=args.cooldown_file or None,
                    respect_cooldown=not args.ignore_cooldown)
    try:
        before = state.get("identity")
        bind_identity(client, state, cookie, args.state)
        if state.get("identity") is not before:
            # persist the bind now: status/profile never write state, and a crash later
            # must not leave the file unbound after nav already confirmed the account
            write_json(args.state, state)
    except FeedError as error:
        log(f"error: {error} (exit {error.exit_code})")
        return error.exit_code
    try:
        if args.command == "comment":
            if not args.bvid:
                parser.error("comment needs --bvid")
            if args.message is None:
                parser.error("comment needs --message")
            return cmd_comment(args, client, state, config)
        if args.command == "learn":
            if not args.set_pair:
                parser.error("learn needs --set name=weight")
            return cmd_learn(args, client, state, config)
        return COMMANDS[args.command](args, client, state, config)
    except FeedError as error:
        log(f"error: {error} (exit {error.exit_code})")
        return error.exit_code


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        log("interrupted")
        raise SystemExit(EXIT_INTERRUPTED)
    except RiskControl as error:
        log(f"error: risk control (exit {EXIT_RISK}): {error}")
        raise SystemExit(EXIT_RISK)
    except FeedError as error:
        log(f"error: {error} (exit {error.exit_code})")
        raise SystemExit(error.exit_code)
    except Exception as error:  # noqa: BLE001 - report the type instead of a bare traceback
        if os.environ.get("BILI_DEBUG"):
            traceback.print_exc()
        else:
            log(f"error: unexpected {type(error).__name__}: {error} "
                "(exit 7; set BILI_DEBUG=1 and re-run for the traceback)")
        raise SystemExit(EXIT_UNEXPECTED)
