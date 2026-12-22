from __future__ import annotations

import argparse
import subprocess
import sys

from . import __version__, score_diff
from .score import to_json, to_markdown


def git_diff(refs, staged, repo):
    cmd = ["git", "-C", repo, "-c", "core.quotepath=off", "diff", "--no-color", "--no-ext-diff", "-M"]
    if staged:
        cmd.append("--cached")
    elif len(refs) == 2:
        cmd.append(f"{refs[0]}...{refs[1]}")
    elif refs:
        cmd += refs
    if any(r.startswith("-") for r in refs):
        raise SystemExit("error: a ref can not start with '-'")
    try:
        r = subprocess.run(cmd + ["--"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise SystemExit("error: git is not installed")
    if r.returncode:
        print(f"error: {r.stderr.strip()}", file=sys.stderr)
        raise SystemExit(2)
    return r.stdout


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="diff-risk", description="Score a git diff for review risk (0-100) and say why.")
    ap.add_argument("refs", nargs="*", metavar="REF", help="'main feature' or 'HEAD~3..HEAD'; nothing means unstaged changes; '-' reads a diff from stdin")
    ap.add_argument("--staged", action="store_true", help="score what is staged for commit")
    ap.add_argument("-C", dest="repo", default=".", help="path of the git repo")
    ap.add_argument("-f", "--format", choices=["text", "markdown", "json"], default="text")
    ap.add_argument("--fail-above", type=int, metavar="N", help="exit 1 when the score is above N")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    if len(a.refs) > 2:
        ap.error("give at most two refs")

    text = sys.stdin.read() if a.refs == ["-"] else git_diff(a.refs, a.staged, a.repo)
    rep = score_diff(text)
    if a.format == "json":
        print(to_json(rep))
    elif a.format == "markdown":
        print(to_markdown(rep), end="")
    elif not rep.files:
        print("empty diff, nothing to score")
    else:
        print(f"risk {rep.score}/100 ({rep.level})   {rep.files} files, +{rep.added} / -{rep.removed}\n")
        for r in rep.reasons:
            where = f"  {r.file}{':' + str(r.line) if r.line else ''}" if r.file else ""
            print(f"  {r.points:>3}  {r.message}{where}")
        if len(rep.review_first) > 1:
            print("\nreview first: " + ", ".join(rep.review_first))
    return int(a.fail_above is not None and rep.score > a.fail_above)
