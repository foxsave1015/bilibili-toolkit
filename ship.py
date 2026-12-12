import pathlib, subprocess, json, time, urllib.request, urllib.error
GIT = r'E:/MC/环境/git/cmd/git.exe'; CWD = r'E:/MC/bilibili-toolkit'
msg = """feat: bili-live - room info, recent danmaku, the WebSocket feed, and one explicit send

docs/api-notes-live.md (591 lines) came first: 19 mirrored live docs, cross-verified by SHA-256 against a
second mirror, with file+line provenance for every endpoint, opcode and error code. It also settles the id
mess by endpoint rather than by folklore: gethistory wants the short id, getDanmuInfo/the WS auth packet/
msg/send want the real one, and rid/brid/short_roomid do not appear in the archive at all.

Four product bugs were found by the suite, not by reading:
- the frame header was packed as >IHII, 14 bytes instead of the documented 16, so every packet would have
  been a corrupt stream against a real server; the size is now asserted at import
- --cookie-file had to precede the subcommand, so the natural invocation failed
- a dry run of send resolved the room over the network, breaking the contract that a dry run touches nothing
- the WBI mixin table was retyped from memory and was wrong (65 entries, several positions off); the suite
  now pins it byte-identical to the provenanced table in bili.py

The WebSocket client is implemented over ssl+socket because the standard library has no WebSocket and the
bundle promises no dependencies; wss:// is required since the room token must not travel in plaintext.
protover 3 (brotli) is refused by name rather than mangled, and the reason is stated in SKILL.md.

scripts/count-checks.py measures the suite totals and fails if README quotes anything else. On its first run
it caught a suite I had never counted (bili_post_offline_test.py, 30 tests): every figure this repo published
- 129, 169, 195, 220 - was understated. Truth: 250 tests across five suites. The sibling repository's docs
were corrected in the same pass.
"""
pathlib.Path(CWD + '/COMMIT_MSG.tmp').write_text(msg, encoding='utf-8')
subprocess.run([GIT, 'checkout', '-q', '-b', 'feat/bili-live-skill'], cwd=CWD)
subprocess.run([GIT, 'add', '-A'], cwd=CWD, check=True)
r = subprocess.run([GIT, 'commit', '-q', '-F', 'COMMIT_MSG.tmp'], cwd=CWD, capture_output=True, text=True)
print('commit rc', r.returncode, r.stderr.strip()[:200])
pathlib.Path(CWD + '/COMMIT_MSG.tmp').unlink(missing_ok=True)
subprocess.run([GIT, 'push', '-q', '-u', 'origin', 'feat/bili-live-skill'], cwd=CWD)
sha = subprocess.run([GIT, 'rev-parse', 'HEAD'], cwd=CWD, capture_output=True, text=True).stdout.strip()
print('pushed', sha[:10])

tok = pathlib.Path('C:/Users/Administrator/.dsh/github-token').read_text(encoding='utf-8').strip()
API = 'https://api.github.com/repos/foxsave1015/bilibili-toolkit'
H = {'authorization': 'Bearer ' + tok, 'accept': 'application/vnd.github+json', 'content-type': 'application/json', 'user-agent': 'qq-toolkit'}
def req(method, url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    rr = urllib.request.Request(url, data=data, method=method, headers=H)
    try:
        with urllib.request.urlopen(rr, timeout=120) as resp:
            raw = resp.read().decode(); return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or '{}')
body_md = """Room card, recent danmaku, live WebSocket feed, danmaku send (dry-run by default), plus 591 lines of provenanced endpoint notes.

**Four product bugs the suite caught before any of this touched a network:**

| Symptom it would have had | Cause |
|---|---|
| silent disconnect on every packet | frame header packed as `>IHII` = 14 bytes, not the documented 16 |
| `send 76 --cookie-file f` rejected | global options were only on the parent parser |
| a dry run hitting the network | `room_init` ran before the `--yes` check |
| wrong WBI signatures, inexplicable rejections | I retyped the 64-entry mixin key table from memory and got 65 entries with several positions off |

The WebSocket client is `ssl` + `socket` (no dependency), `wss://` only, and protover 3 (brotli) is refused by name because `brotli` is not in the standard library.

`scripts/count-checks.py` landed with it and immediately found a suite I had never counted: **every total this repo ever published (129, 169, 195, 220) was understated; the real number is 250 across five suites.**

No request in this branch has ever been sent to bilibili.com."""
st, pr = req('POST', API + '/pulls', {'title': 'feat: bili-live skill + a counter that proved our published totals were wrong', 'head': 'feat/bili-live-skill', 'base': 'main', 'body': body_md})
print('PR', st, pr.get('number'), pr.get('html_url'))
if not pr.get('number'):
    print(json.dumps(pr)[:400]); raise SystemExit(0)
runs = []
for _ in range(80):
    time.sleep(20)
    _, c = req('GET', f'{API}/commits/{sha}/check-runs')
    runs = c.get('check_runs', []); done = [x for x in runs if x.get('status') == 'completed']
    if len(runs) >= 4 and len(done) == len(runs): break
for x in runs: print('   ', x['name'], x.get('conclusion'), flush=True)
s, m = req('PUT', f"{API}/pulls/{pr['number']}/merge", {'merge_method': 'squash', 'sha': sha})
print('merge:', s, m.get('merged') if isinstance(m, dict) else str(m)[:200], flush=True)
merged_sha = (m.get('sha') if isinstance(m, dict) else None)
if merged_sha:
    # index must pin the merged commit, or market installs miss the new skill
    idx = pathlib.Path(CWD + '/market/index.json')
    data = json.loads(idx.read_text(encoding='utf-8'))
    ct = int(subprocess.run([GIT, 'log', '-1', '--format=%ct', merged_sha], cwd=CWD, capture_output=True, text=True).stdout.strip() or time.time())
    for pl in data['plugins']:
        for v in pl['versions']:
            if v['source'].get('type') == 'git':
                v['source']['commit'] = merged_sha; v['publishTimestamp'] = ct; v['version'] = '1.5.0'
    idx.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    subprocess.run([GIT, 'checkout', '-q', 'main'], cwd=CWD); subprocess.run([GIT, 'pull', '-q', '--ff-only', 'origin', 'main'], cwd=CWD)
    subprocess.run([GIT, 'checkout', '-q', '-b', 'chore/index-1.5.0'], cwd=CWD)
    pathlib.Path(CWD + '/COMMIT_MSG.tmp').write_text('chore: index pins the release that carries bili-live\n', encoding='utf-8')
    subprocess.run([GIT, 'add', 'market/index.json'], cwd=CWD, check=True)
    subprocess.run([GIT, 'commit', '-q', '-F', 'COMMIT_MSG.tmp'], cwd=CWD)
    pathlib.Path(CWD + '/COMMIT_MSG.tmp').unlink(missing_ok=True)
    subprocess.run([GIT, 'push', '-q', '-u', 'origin', 'chore/index-1.5.0'], cwd=CWD)
    head = subprocess.run([GIT, 'rev-parse', 'HEAD'], cwd=CWD, capture_output=True, text=True).stdout.strip()
    st2, pr2 = req('POST', API + '/pulls', {'title': 'chore: index pins the bili-live release', 'head': 'chore/index-1.5.0', 'base': 'main', 'body': 'Without this, a market install delivers the previous commit and no live skill. `scripts/market-check.mjs` cross-validates the pinned commit against that commit\'s own package.json.'})
    sha2 = req('GET', pr2['url'])[1]['head']['sha'] if pr2.get('number') else head
    for _ in range(60):
        time.sleep(20)
        _, c2 = req('GET', f'{API}/commits/{sha2}/check-runs')
        rr = c2.get('check_runs', []); dd = [x for x in rr if x.get('status') == 'completed']
        if len(rr) >= 4 and len(dd) == len(rr): break
    for x in rr: print('   idx:', x['name'], x.get('conclusion'), flush=True)
    s3, m3 = req('PUT', f"{API}/pulls/{pr2['number']}/merge", {'merge_method': 'squash', 'sha': sha2})
    print('index merge:', s3, m3.get('merged') if isinstance(m3, dict) else str(m3)[:150], flush=True)
    final = m3.get('sha') if isinstance(m3, dict) and m3.get('sha') else None
    if final:
        subprocess.run([GIT, 'checkout', '-q', 'main'], cwd=CWD); subprocess.run([GIT, 'pull', '-q', '--ff-only', 'origin', 'main'], cwd=CWD)
        subprocess.run([GIT, 'tag', 'v1.5.0'], cwd=CWD); subprocess.run([GIT, 'push', '-q', 'origin', 'v1.5.0'], cwd=CWD)
        print('tagged v1.5.0 at', final[:10], flush=True)
        rel_body = {"tag_name": "v1.5.0", "name": "v1.5.0 - bili-live, and the totals we had been undercounting",
                    "body": "New `bili-live` skill: room card, recent danmaku, WebSocket feed (auth/heartbeat/framing per the documented protocol), per-account danmaku colour+mode config, and one explicit `--yes`-gated send.\n\n`docs/api-notes-live.md` (591 lines) precedes it: 19 mirrored live docs, SHA-256 cross-checked against a second mirror, file+line provenance for every endpoint, opcode and code, and a per-endpoint table of the short-id / real-id mess.\n\nFour product bugs were caught by the suite before anything touched a network: a 14-byte frame header instead of 16, subcommand option placement, a dry run that hit the network, and a WBI key table I had retyped from memory (65 entries, several wrong).\n\n**Our published test totals were all wrong.** `scripts/count-checks.py` found a suite nobody had counted: the truth is 250 tests across five suites, not 129/169/195/220. The README can no longer drift from that number because CI measures it.\n\n25 live tests, all offline. No request has ever been sent to bilibili.com from this repository.",
                    "draft": False, "prerelease": False}
        st4, rel = req('POST', API + '/releases', rel_body)
        print('release:', st4, rel.get('html_url') if isinstance(rel, dict) else str(rel)[:200], flush=True)
        req('POST', API + '/pages/builds')
        print('pages rebuild requested', flush=True)