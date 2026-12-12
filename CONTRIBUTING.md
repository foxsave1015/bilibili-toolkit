# Contributing

## Read the measured facts first

`README.md` lists what has been probed on a live network: the ~1200-item danmaku cap, the three-hot-comment
limit without a signature, `code 0` + `v_voucher` meaning refusal rather than emptiness, and the fact that
the two signed comment feeds behave differently per source IP. Do not "verify" those again by hammering the
endpoints, and do not contradict them from memory of how the API used to work.

## Running the tests

```sh
python -B tests/bili_offline_test.py   # 129 tests, ~0.2 s, no network
python tests/bundle_check.py .
```

Everything here is offline on purpose. The suite injects a fake network; an unrouted request raises instead
of returning an empty body, so a missing stub cannot quietly turn into "the platform returned nothing".

Real network calls are not part of the test suite. If you add a feature whose behaviour depends on a live
endpoint, either mark it unverified in the docs, or show the probe in the pull request description and keep
the request count small. The `-352`/`-412` family cools down an IP/fingerprint for a while, so careless
verification burns the resource for everyone using that network.

## Contracts the tests enforce

- Exit codes in the code, the module docstring and `SKILL.md` must agree. A declared code nobody returns, or
  a returned code nobody documented, fails the suite.
- Every shell example in `SKILL.md` must still parse against the argument parser.
- Existing subcommands and flags must not be renamed. This is a CLI people paste into scripts.
- No credential value may appear in stdout or stderr. Names are allowed, values are not.
- No absolute machine paths, drive letters, usernames or home directories in shipped files.

## Style

Python standard library only. Two tools ship: `bili.py` (read) and `bili_post.py` (post). Each is a single
file so a skill can be run or copied without installing a package — that is a deliberate trade-off, not
oversight. If you want to split them, the SKILL run lines, `package.json` `files` and `tests/bundle_check.py`
all have to move together.

Comments explain why a guard exists, not what the next line does. Documentation is declarative: state the
behaviour and its evidence, and say plainly when something is unverified.

## Pull requests

- One change per pull request.
- `CHANGELOG.md` gets an entry.
- If a test was added, say what it would have caught. If a claim is unverified, write that word.
