# Contributor Covenant Code of Conduct

## Our pledge

This toolkit holds a real person's Bilibili session in a file, and can post as them. We would rather be
careful in public than convenient in private. Contributors and maintainers agree to argue about behaviour
and evidence, never about people or accounts.

## Standards

Behaviour we expect:

- **Claims carry their date and their source.** Endpoint behaviour here is transcribed from community
  documentation and confirmed against live responses. If you state what an endpoint does, say when you
  measured it — the platform changes without notice, and `docs/api-notes*.md` is dated for exactly that
  reason.
- **A read-back is not decoration.** Code that reports success because the server returned `code 0`
  without confirming the effect is treated as a defect, not a style preference. The same goes the other
  way: never report a deletion, a post or a login as confirmed when nothing could be read back.
- **Respect the people in the thread.** Comments belong to real users and moderators. Do not build toward
  spam, engagement farming, vote manipulation, or passing off generated text as a human viewer.
- **Credential strictness belongs to the send path, and never to the output.** Names may be logged;
  values may not. A dry run must send nothing at all, including the aid lookup.

Behaviour we do not accept: harassment; publishing anyone's cookie, CSRF token, `DedeUserID` or signed
URL — including your own, in an issue body or a debug traceback; treating a risk-control refusal
(`-352`, `-412`, `-509`, `-799`) as a puzzle to solve; and using this project's discussions to organise
coordinated posting on the platform it automates.

## On account risk

Nothing here is written to evade Bilibili's defences. Captcha means stop and use a browser. A risk-control
code means stop the run, not retry it. If you want tooling that ignores those rules, this is the wrong
repository to ask for it in, and the answer will stay no.

## Enforcement

Report to the maintainer through a
[security advisory](https://github.com/foxsave1015/bilibili-toolkit/security/advisories/new), or privately by
email if you need discretion. Single-maintainer project: the maintainer decides and will say so plainly
rather than hiding behind a committee. Consequences range from a request to reword a comment, to removing a
contribution, to a ban.

## Attribution

Adapted from the [Contributor Covenant](https://www.contributor-covenant.org/version/2/1/code_of_conduct/),
with the standards rewritten around what this code actually has to be careful about.
