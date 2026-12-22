"""Small unified diff parser (output of `git diff`)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class FileDiff:
    path: str
    old_path: str = ""
    status: str = "modified"          # added, deleted, renamed, modified
    binary: bool = False
    mode_change: str = ""             # "100644 -> 100755"
    added: list = field(default_factory=list)    # (line number, text)
    removed: list = field(default_factory=list)


HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _name(raw: str) -> str:
    raw = raw.split("\t")[0].strip()
    if raw.startswith('"') and raw.endswith('"'):
        # git escapes non-ASCII names as octal bytes
        raw = raw[1:-1].encode("latin-1", "replace").decode("unicode_escape").encode("latin-1", "replace").decode("utf-8", "replace")
    return raw[2:] if raw[:2] in ("a/", "b/") else raw


def parse_diff(text: str) -> list[FileDiff]:
    files: list[FileDiff] = []
    cur, old_n, new_n, old_left, new_left, old_mode = None, 0, 0, 0, 0, ""
    for line in text.splitlines():
        if old_left > 0 or new_left > 0:  # inside a hunk, so "--- x" is a removed line, not a header
            tag, body = line[:1], line[1:]
            if tag == "+":
                cur.added.append((new_n, body))
                new_n, new_left = new_n + 1, new_left - 1
            elif tag == "-":
                cur.removed.append((old_n, body))
                old_n, old_left = old_n + 1, old_left - 1
            elif tag != "\\":
                old_n, new_n, old_left, new_left = old_n + 1, new_n + 1, old_left - 1, new_left - 1
            continue
        if line.startswith("diff --git "):
            m = re.match(r'diff --git (?:"?a/.*?"?) ("?b/.*)$', line)
            cur = FileDiff(_name(m.group(1)) if m else line.split()[-1])
            files.append(cur)
        elif line.startswith("--- "):
            name = _name(line[4:])
            if cur is None or cur.added or cur.removed:  # plain diff without git headers
                cur = FileDiff(name)
                files.append(cur)
            if name == "/dev/null":
                cur.status = "added"
            else:
                cur.old_path = name
        elif cur is None:
            continue
        elif line.startswith("+++ "):
            name = _name(line[4:])
            if name == "/dev/null":
                cur.status = "deleted"
            else:
                cur.path = name
        elif m := HUNK.match(line):
            old_n, new_n = int(m.group(1)), int(m.group(3))
            old_left, new_left = int(m.group(2) or 1), int(m.group(4) or 1)
        elif line.startswith("new file mode"):
            cur.status = "added"
        elif line.startswith("deleted file mode"):
            cur.status = "deleted"
        elif line.startswith("rename from "):
            cur.status, cur.old_path = "renamed", line[12:]
        elif line.startswith("old mode "):
            old_mode = line[9:]
        elif line.startswith("new mode "):
            cur.mode_change = f"{old_mode} -> {line[9:]}"
        elif line.startswith("Binary files ") or line == "GIT binary patch":
            cur.binary = True
    return files
