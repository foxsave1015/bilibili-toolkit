#!/usr/bin/env python3
"""Measure the suite totals, the skill count and the CI coverage, then hold the documents to them.

    python -B scripts/count-checks.py

Why this file keeps growing: every number in this repository has rotted at least once, including one that was
correct when written and became false the day a skill was added. unittest's own "Ran N tests" line is the
source of truth for test counts; the number of `assets/*/SKILL.md` directories is the source of truth for how
many skills ship.

Three checks that were missing when a reviewer caught this repository publishing "a bundle with two skills"
next to a table of five:

1. prose numbers written as words ("two skills", "五个技能") - a digit-only scanner cannot see them, and the
   sentence sat directly above the table that contradicted it
2. CI coverage: a test file on disk that no CI step runs is coverage the README promises and the pipeline
   never measures (bili_post_offline_test.py, 30 tests, invisible for several releases)
3. numbers baked into CI step names, which rot exactly like documents do and nobody checks

The sibling repositories count assertion calls in Node, which is a different unit; never add the two together
without saying so.
"""
import json
import pathlib
import re
import subprocess
import sys
import time

API_URL = "https://api.github.com"

ROOT = pathlib.Path(__file__).resolve().parents[1]
SUITES = ["bili_offline_test.py", "bili_post_offline_test.py", "bili_write_offline_test.py",
          "bili_login_offline_test.py", "bili_live_offline_test.py",
          "bili_feed_offline_test.py"]

DOCS = ["README.md", "README.zh-CN.md"]

WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12,
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}


def measure_suites():
    rows = []
    for name in SUITES:
        path = ROOT / "tests" / name
        if not path.exists():
            # a suite named here that does not exist would inflate nothing but would hide a rename
            rows.append((name, None, False))
            continue
        proc = subprocess.run([sys.executable, "-B", str(path)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=300, cwd=str(ROOT))
        out = proc.stdout + proc.stderr
        match = re.search(r"Ran (\d+) tests", out)
        rows.append((name, int(match.group(1)) if match else None, proc.returncode == 0))
    return rows


def measure_skills():
    """The count that actually ships: every assets/*/SKILL.md on disk."""
    return sorted(p.parent.name for p in (ROOT / "assets").glob("*/SKILL.md"))


def ci_run_files():
    """Every tests/<file>.py that the CI workflows invoke."""
    found = set()
    for workflow in (ROOT / ".github" / "workflows").glob("*.yml"):
        text = workflow.read_text(encoding="utf-8")
        for match in re.finditer(r"tests/([A-Za-z0-9_\-]+\.py)", text):
            found.add(match.group(1))
    return found


def check_description(total):
    """The About text on GitHub is a claim, and no file-based counter can see it.

    Adapted from the sibling repository's first run of the same idea, which failed on one CI job only: the
    call was unauthenticated, six concurrent jobs from shared runner IPs hit the rate limit, and the script
    reported "the description is missing" for what was actually a 403. So: use GITHUB_TOKEN when the
    environment has one, back off on 403/429/5xx, and report the status code in the failure message.
    """
    import os
    import urllib.error
    import urllib.request

    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
    headers = {"accept": "application/vnd.github+json", "user-agent": "bilibili-toolkit",
               "cache-control": "no-cache"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["authorization"] = f"Bearer {token}"

    description = None
    status = 0
    body = ""
    for attempt in range(3):
        try:
            request = urllib.request.Request(f"{API_URL}/repos/foxsave1015/bilibili-toolkit?cb={int(time.time())}", headers=headers)
            with urllib.request.urlopen(request, timeout=30) as response:
                status = response.status
                body = response.read().decode("utf-8", "replace")
            description = json.loads(body).get("description") or ""
            if status == 200 and description:
                break
        except urllib.error.HTTPError as error:
            status = error.code
            body = error.read().decode("utf-8", "replace")
            description = None
        except Exception as error:  # noqa: BLE001 - a transport problem is a finding, not a crash
            status = 0
            body = f"{type(error).__name__}: {error}"
            description = None
        if status in (403, 429, 500, 502, 503):
            time.sleep(3 * (attempt + 1))

    if not description:
        return [f"--remote could not read the repository description (http {status}): {body[:160]}"]

    problems = []
    for match in re.finditer(r"(\d{2,4}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+offline\s+tests", description, re.I):
        token_value = match.group(1)
        value = int(token_value) if token_value.isdigit() else words.get(token_value.lower())
        if value != total:
            problems.append(f'the repository description claims "{match.group(0)}"; the suites measure {total}')
    for match in re.finditer(r"(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+skills", description, re.I):
        token_value = match.group(1)
        value = int(token_value) if token_value.isdigit() else words.get(token_value.lower())
        if value != len(measure_skills()):
            problems.append(f'the repository description claims "{match.group(0)}"; the bundle ships {len(measure_skills())} skills')
    print(f"remote: description claims checked against {total} tests and {len(measure_skills())} skills")
    return problems


def main():
    rows = measure_suites()
    total = sum(n for _n, n, _ok in rows if n)
    per_suite = {n for _n, n, _ok in rows if n}
    print("measured, per suite:")
    for name, count, ok in rows:
        print(f"  {count if count is not None else 'MISSING':>5} tests  {name}{'' if ok else '   <- FAILED OR ABSENT'}")
    print(f"  {total:>5} total across {sum(1 for _n, c, _o in rows if c)} suites")

    problems = [name for name, _c, ok in rows if not ok]

    # 1) a test file that exists but is never run anywhere is not covered
    on_disk = {p.name for p in (ROOT / "tests").glob("*_test.py")}
    missing_from_list = sorted(on_disk - set(SUITES))
    if missing_from_list:
        problems.append(f"test files on disk not counted by this script: {', '.join(missing_from_list)}")
    stale_list = sorted(set(SUITES) - on_disk)
    if stale_list:
        problems.append(f"this script counts suites that no longer exist: {', '.join(stale_list)}")

    # 2) CI must run everything on disk
    ran_in_ci = ci_run_files()
    never_in_ci = sorted(name for name in on_disk if name not in ran_in_ci)
    if never_in_ci:
        problems.append(f"test files that no CI step runs: {', '.join(never_in_ci)}")

    # 3) skills: disk is the truth, and prose may write the count as a word
    skills = measure_skills()
    print(f"  {len(skills):>5} skills     {', '.join(skills)}")
    # the Skills table in README is the thing that contradicted the sentence above it, so compare the table
    # against the tree rather than against a manifest field that does not carry skill names
    readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
    table = set(re.findall(r"^\|\s*`(bili-[a-z]+)`", readme_text, re.M))
    if table != set(skills):
        only_table = sorted(table - set(skills))
        only_disk = sorted(set(skills) - table)
        problems.append(f"README Skills table lists {len(table)} skills, assets/ ships {len(skills)}"
                        + (f"; in table only: {', '.join(only_table)}" if only_table else "")
                        + (f"; on disk only: {', '.join(only_disk)}" if only_disk else ""))

    for doc in DOCS:
        path = ROOT / doc
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        # numeric claims about skills: "5 skills", "five skills", "五个技能"
        for match in re.finditer(r"\b(\d{1,2}|(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve))\s+(?:DSH\s+)?skills?\b", text, re.I):
            value = WORDS.get(match.group(1).lower(), None) if not match.group(1).isdigit() else int(match.group(1))
            line = text[:match.start()].count("\n") + 1
            if value != len(skills):
                problems.append(f"{doc}:{line} says \"{match.group(0)}\"; the bundle ships {len(skills)} skills")
        for match in re.finditer(r"([一二三四五六七八九十])\s*个\s*技能", text):
            value = WORDS.get(match.group(1))
            line = text[:match.start()].count("\n") + 1
            if value != len(skills):
                problems.append(f"{doc}:{line} says \"{match.group(0)}\"; the bundle ships {len(skills)} skills")
        # numeric claims about tests
        claim = re.search(r"(\d{2,4})\s+offline tests", text)
        if claim and int(claim.group(1)) != total:
            problems.append(f"{doc} quotes {claim.group(1)} offline tests; the suites measure {total}")
        for value in re.findall(r"#\s*(\d{2,4})\s+tests", text):
            if int(value) not in per_suite and int(value) != total:
                problems.append(f"{doc} quotes {value} tests for a suite; no suite measures that")

    # 4) numbers baked into CI step names rot like documents and nobody was checking them
    for workflow in (ROOT / ".github" / "workflows").glob("*.yml"):
        text = workflow.read_text(encoding="utf-8")
        for match in re.finditer(r"^\s*- name:.*?(\d{2,4})\s+tests", text, re.M):
            value = int(match.group(1))
            if value not in per_suite and value != total:
                line = text[:match.start()].count("\n") + 1
                problems.append(f"{workflow.name}:{line} bakes {value} tests into a step name; measured totals are {sorted(per_suite)} and {total}")

    if "--remote" in sys.argv:
        problems.extend(check_description(total))

    if problems:
        print("\nCOUNT CHECK FAILED")
        for problem in problems:
            print(" - " + problem)
        print("\nfix the document, the CI step, or the script's SUITES list - but do not silence a check to forgive a lie.")
        sys.exit(1)

    ran = sum(1 for _n, c, _o in rows if c)
    print(f"\nevery quoted total matches: {total} tests across {ran} suites, {len(skills)} skills, and CI runs every test file on disk")


if __name__ == "__main__":
    main()
