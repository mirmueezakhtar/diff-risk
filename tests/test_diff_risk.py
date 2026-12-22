import io
import json
import subprocess
from pathlib import Path

import pytest

from diff_risk import parse_diff, score_diff, to_markdown
from diff_risk.cli import main

EX = Path(__file__).parent.parent / "examples"
RISKY, SAFE = (EX / "risky.diff").read_text(), (EX / "safe.diff").read_text()


def make(path, added="", removed=""):
    a, r = added.splitlines(), removed.splitlines()
    body = "".join(f"-{x}\n" for x in r) + "".join(f"+{x}\n" for x in a)
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1,{len(r)} +1,{len(a)} @@\n{body}"


def rules(text):
    return {r.rule for r in score_diff(text).reasons}


def test_parser_reads_status_lines_and_numbers():
    f = parse_diff(RISKY)
    assert [(x.path, x.status) for x in f] == [
        ("app/auth/views.py", "modified"), ("migrations/0042_cleanup.sql", "added"),
        ("requirements.txt", "modified"), ("tests/test_export.py", "deleted")]
    assert f[1].added == [(1, "DROP TABLE audit_log;")]
    assert (18, "    requests.get(STATUS_URL, verify=False)") in f[0].added


def test_removed_line_that_looks_like_a_header():
    d = "diff --git a/x.sql b/x.sql\n--- a/x.sql\n+++ b/x.sql\n@@ -1,2 +1,1 @@\n--- old comment\n select 1;\n"
    f = parse_diff(d)
    assert len(f) == 1 and f[0].removed == [(1, "-- old comment")]


def test_rename_binary_mode_and_plain_diff():
    f = parse_diff("diff --git a/a.py b/b.py\nold mode 100644\nnew mode 100755\nsimilarity index 100%\nrename from a.py\nrename to b.py\n"
                   "diff --git a/x.bin b/x.bin\nnew file mode 100644\nBinary files /dev/null and b/x.bin differ\n")
    assert (f[0].status, f[0].path, f[0].mode_change) == ("renamed", "b.py", "100644 -> 100755")
    assert f[1].binary
    assert parse_diff("--- a/x\n+++ b/x\n@@ -1 +1 @@\n-1\n+2\n")[0].path == "x"


def test_examples():
    risky, safe = score_diff(RISKY), score_diff(SAFE)
    assert risky.level == "critical" and safe.level == "low" and safe.score == 0
    assert {"guard-removed", "sql", "tls-off", "drop", "new-dependency", "test-deleted"} <= {r.rule for r in risky.reasons}


@pytest.mark.parametrize("line,rule", [
    ('API_KEY = "a8f3kq0zLw92mXb71"', "secret"), ("subprocess.run(cmd, shell=True)", "exec"),
    ("el.innerHTML = name", "html"), ('cidr = "0.0.0.0/0"', "open-access"), ("x = 1  # nosec", "suppress"),
    ("client = httpx.Client(verify=False)", "tls-off"), ("pickle.loads(data)", "exec"),
])
def test_added_line_rules(line, rule):
    assert rule in rules(make("src/app.py", line))


@pytest.mark.parametrize("line", ['password = "your-password-here"', 'token = os.environ["TOKEN"]', "yaml.load(f, Loader=SafeLoader)", "execute(sql, params)"])
def test_ordinary_lines_pass(line):
    assert rules(make("src/app.py", line)) == set()


def test_version_bump_is_not_a_new_dependency():
    assert "new-dependency" not in rules(make("package.json", '"react": "^19.0.0"', '"react": "^18.0.0"'))
    assert "new-dependency" in rules(make("package.json", '"left-pad": "^1.0.0"'))


def test_moved_guard_is_not_reported():
    assert "guard-removed" not in rules(make("src/v.py", "    @login_required", "@login_required"))
    assert "guard-removed" in rules(make("src/v.py", "", "@login_required"))


def test_tests_and_docs_are_not_scored_like_source():
    assert rules(make("tests/test_a.py", "eval('1')")) == set()
    assert rules(make("docs/a.md", "chmod 777")) == set()


def test_no_tests_reason_needs_real_size():
    big = "\n".join(f"x{i} = {i}" for i in range(60))
    assert "no-tests" in rules(make("src/a.py", big))
    assert "no-tests" not in rules(make("src/a.py", big) + make("tests/test_a.py", "assert x1 == 1"))


def test_repeated_reasons_do_not_pass_100():
    rep = score_diff("".join(make(f"src/f{i}.py", "eval(x)") for i in range(50)))
    assert rep.score < 60


def test_markdown():
    md = to_markdown(score_diff(RISKY))
    assert md.startswith("### Review risk:") and "`app/auth/views.py:" in md


def test_cli_stdin(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(RISKY))
    assert main(["-", "-f", "json", "--fail-above", "50"]) == 1
    assert json.loads(capsys.readouterr().out)["level"] == "critical"
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert main(["-"]) == 0


def test_cli_on_a_real_repo(tmp_path, capsys):
    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a], check=True, capture_output=True)
    git("init", "-b", "main")
    (tmp_path / "a.py").write_text("x = 1\n")
    git("add", "."), git("commit", "-m", "one"), git("checkout", "-b", "feat")
    (tmp_path / "a.py").write_text("import os\nos.system(input())\n")
    git("add", ".")
    main(["--staged", "-C", str(tmp_path)])
    assert "runs a shell command" in capsys.readouterr().out
    git("commit", "-m", "two")
    main(["main", "feat", "-C", str(tmp_path)])
    assert "a.py:2" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["nope", "-C", str(tmp_path)])
