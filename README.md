# diff-risk

![tests](https://github.com/mirmueezakhtar/diff-risk/actions/workflows/tests.yml/badge.svg)

Give it a git diff and it answers one question: how carefully does this need to be reviewed? You get a score from 0 to 100 and the exact reasons, so you know which file to open first.

```
$ diff-risk main feature/export
risk 79/100 (critical)   4 files, +6 / -7

   22  turns off certificate checks  app/auth/views.py:18
   22  removes a check: @login_required  app/auth/views.py:12
   20  drops or empties data  migrations/0042_cleanup.sql:1
   18  touches authentication  app/auth/views.py
   18  builds SQL from strings  app/auth/views.py:13
   16  touches database migration  migrations/0042_cleanup.sql
   16  test file deleted  tests/test_export.py
    8  new dependency: left-pad-py  requirements.txt

review first: app/auth/views.py, migrations/0042_cleanup.sql, tests/test_export.py, requirements.txt
```

This is the real output for `examples/risky.diff`. A README fix plus a small format change (`examples/safe.diff`) scores 0.

## The idea

A 600 line diff of renamed variables is boring. A 6 line diff that removes `@login_required` is not. Line counts do not show that difference, and in a big pull request (especially one written by a coding assistant) the one dangerous line is easy to miss. diff-risk reads the added and removed lines and points at it.

It uses plain rules, no model and no network, so the same diff always gets the same score.

## Install

```bash
pip install git+https://github.com/mirmueezakhtar/diff-risk
```

No dependencies. Python 3.10+ and git.

## Usage

```bash
diff-risk                       # unstaged changes
diff-risk --staged              # what you are about to commit
diff-risk main my-branch        # like a pull request
diff-risk HEAD~3..HEAD
git diff | diff-risk -          # any diff on stdin
diff-risk main my-branch -f markdown   # for a PR comment
diff-risk --staged --fail-above 60     # exit 1 above 60
```

## In a pull request

```yaml
on: pull_request
permissions:
  contents: read
jobs:
  risk:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
        with:
          fetch-depth: 0
      - uses: mirmueezakhtar/diff-risk@main
        with:
          fail-above: 80
```

The table shows up in the job summary and is also saved as `diff-risk.md`.

## What adds points

**Where the change is:** authentication, cryptography, payments, database migrations, CI pipelines, infrastructure, security config.

**What is added:** hardcoded secrets, disabled TLS checks, shell commands and `eval`, SQL built from strings, raw HTML, `0.0.0.0/0` and `chmod 777`, `DROP TABLE`, skipped tests, swallowed errors, `# nosec` and friends.

**What is removed:** login and permission checks, validation, test files, assertions.

**Size:** more than 100 lines of source, more than 15 files, source changes without any test.

Docs, lockfiles and generated files are not scored. Test files are only checked for secrets and skipped tests. A guard that was moved, not deleted, is not reported.

## How the score is combined

Each reason has points. They are combined like independent probabilities: `100 * (1 - (1-p1/100) * (1-p2/100) * ...)`. More reasons always raise the score and it can never pass 100. The same rule counts half as much each time it repeats, so one noisy file does not decide the result.

0-24 is low, 25-49 medium, 50-74 high, 75+ critical.

The points come from my own judgement, not from a study of past incidents. Change them in `score.py` if your project has different priorities.

## Limitations

- It reads lines, not meaning. A logic bug in clean looking code scores 0. A low score is not an approval.
- Paths are matched by name. A file called `author_session_notes.py` may count as authentication.
- Patterns are best for Python, JavaScript/TypeScript, Go, Java and SQL.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

## License

MIT
