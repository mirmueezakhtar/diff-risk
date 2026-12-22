"""Turn a parsed diff into a 0-100 review risk score with reasons."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from .parser import FileDiff

# (area, points, path pattern)
AREAS = [
    ("authentication", 18, r"(^|[/_.-])(auth|login|logout|session|oauth|sso|jwt|permission|rbac|acl|password)s?([/_.-]|$)"),
    ("cryptography", 18, r"(^|[/_.-])(crypto|encrypt|decrypt|cipher|signature|keystore|certs?)([/_.-]|$)"),
    ("payments", 18, r"(^|[/_.-])(payment|billing|checkout|invoice|refund|stripe|wallet)s?([/_.-]|$)"),
    ("database migration", 16, r"(^|/)(migrations?|alembic|flyway)/|\.sql$"),
    ("CI pipeline", 14, r"^\.github/(workflows|actions)/|(^|/)(\.gitlab-ci\.yml|Jenkinsfile|azure-pipelines\.yml)$|^\.circleci/"),
    ("infrastructure", 12, r"\.tf(vars)?$|(^|/)(Dockerfile|docker-compose[\w.-]*\.ya?ml|helm|k8s|kubernetes|terraform|ansible|nginx[\w.-]*\.conf)(/|$)"),
    ("security config", 14, r"(^|/)(CODEOWNERS|\.npmrc|\.pypirc|SECURITY[\w.-]*|sudoers|sshd_config)$|(^|[/_.-])(cors|csp|firewall|waf)([/_.-]|$)"),
]
TEST = re.compile(r"(^|/)(tests?|specs?|__tests__)/|(^|/)test_[^/]+$|[._-](test|spec)\.\w+$|_test\.\w+$", re.I)
DOCS = re.compile(r"\.(md|rst|txt|adoc)$|(^|/)docs?/|(^|/)LICENSE", re.I)
LOCK = re.compile(r"(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|uv\.lock|Cargo\.lock|go\.sum|composer\.lock)$")
MANIFEST = re.compile(r"(^|/)(package\.json|requirements[\w.-]*\.txt|pyproject\.toml|go\.mod|Cargo\.toml|Gemfile|pom\.xml|build\.gradle)$")
GENERATED = re.compile(r"(^|/)(dist|build|vendor|node_modules)/|\.min\.(js|css)$|\.(svg|snap|map)$")

# (id, points, label, pattern) checked on added lines
ADDED = [
    ("secret", 30, "looks like a hardcoded secret", re.compile(
        r"AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{36}|sk_live_\w{16,}|xox[baprs]-[\w-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY"
        r"|(?i:(?:password|passwd|secret|api_?key|token))\w*[\"']?\s*[:=]\s*[\"'](?!\$|\{|<|your|change|example|test|xxx)[^\"'\s]{10,}[\"']")),
    ("tls-off", 22, "turns off certificate checks", re.compile(
        r"verify\s*=\s*False|rejectUnauthorized\s*:\s*false|InsecureSkipVerify\s*:\s*true|CERT_NONE|NODE_TLS_REJECT_UNAUTHORIZED")),
    ("exec", 16, "runs a shell command or dynamic code", re.compile(
        r"shell\s*=\s*True|\bos\.system\(|child_process|\beval\(|\bexec\(|Runtime\.getRuntime\(\)\.exec|pickle\.loads?\(|yaml\.load\((?!.*Safe)")),
    ("sql", 18, "builds SQL from strings", re.compile(
        r"(?i)(?:execute|query|raw)\w*\(\s*(?:f[\"'].*\{|[\"'`].*(?:select|insert|update|delete)\b.*(?:[\"']\s*(?:\+|%)|\$\{))")),
    ("html", 12, "writes raw HTML", re.compile(r"dangerouslySetInnerHTML|\.innerHTML\s*=|\|\s*safe\b|mark_safe\(|v-html")),
    ("open-access", 14, "opens access to everyone", re.compile(
        r"0\.0\.0\.0/0|chmod\s+(?:-R\s+)?777|Access-Control-Allow-Origin[\"']?\s*[,:=]\s*[\"']\*|(?i:allow_?origins?)\s*[:=]\s*\[?[\"']\*|permissions:\s*write-all")),
    ("drop", 20, "drops or empties data", re.compile(r"(?i)\b(?:drop\s+(?:table|column|database)|truncate\s+table)\b|\bdelete\s+from\s+\w+\s*;")),
    ("skip-test", 12, "skips a test", re.compile(r"@(?:pytest\.mark\.skip|unittest\.skip|Disabled|Ignore)\b|\b(?:it|test|describe)\.skip\(|\bxit\(")),
    ("swallow", 6, "hides an error", re.compile(r"except\s*:\s*pass|catch\s*(?:\(\w*\))?\s*\{\s*\}")),
    ("suppress", 4, "silences a checker", re.compile(r"#\s*(?:nosec|noqa|type:\s*ignore)|eslint-disable|@ts-ignore|//\s*nolint")),
]
REMOVED_GUARD = re.compile(
    r"@(?:login_required|permission_required|requires?_auth|PreAuthorize|csrf_protect)|\b(?:check_permission|is_authenticated|isAdmin|"
    r"authorize|verify_token|verifyToken|sanitize|escape_html|escapeHtml|validate\w*)\b")
ASSERT = re.compile(r"\b(?:assert\w*|expect)\b")


@dataclass
class Reason:
    rule: str
    points: int
    message: str
    file: str = ""
    line: int = 0


@dataclass
class Report:
    score: int
    level: str
    files: int
    added: int
    removed: int
    reasons: list = field(default_factory=list)
    review_first: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


def level_of(score: int) -> str:
    return "critical" if score >= 75 else "high" if score >= 50 else "medium" if score >= 25 else "low"


def skip(path: str) -> bool:
    """Docs, lockfiles and generated files are not scored. requirements.txt is not a doc."""
    if MANIFEST.search(path):
        return False
    return bool(DOCS.search(path) or LOCK.search(path) or GENERATED.search(path))


def _json_deps(lines) -> set:
    out = set()
    for _, t in lines:
        m = re.match(r'\s*"(@?[\w./-]+)"\s*:\s*"([~^<>=*]*\d[\w.\-]*|\*|latest|(?:git|https?|github|file)[^"]*)"', t)
        if m and m.group(1) not in ("version", "node", "npm"):
            out.add(m.group(1))
    return out


def _text_deps(lines) -> set:
    out = set()
    for _, t in lines:
        m = re.match(r"\s*[\"']?([A-Za-z][\w.\-]*(?:/[\w.\-/]+)?)(?:\[[^\]]*\])?\s*(?:[=<>~!]=?|\s+v\d|@)", t)
        if m and not t.lstrip().startswith("#"):
            out.add(m.group(1))
    return out


def assess(files: list[FileDiff]) -> Report:
    reasons: list[Reason] = []
    code = [f for f in files if not skip(f.path)]
    source = [f for f in code if not TEST.search(f.path)]
    tests = [f for f in code if TEST.search(f.path)]
    points: dict[str, float] = {}

    def add(rule, pts, message, file="", line=0):
        # the same rule again counts less and less, so one noisy file does not decide everything
        seen = sum(r.rule == rule for r in reasons)
        got = round(pts * 0.5 ** seen)
        if got >= 1 or seen < 5:
            reasons.append(Reason(rule, got, message, file, line))
            points[file] = points.get(file, 0) + pts

    for f in source:
        for area, pts, pattern in AREAS:
            if re.search(pattern, f.path, re.I):
                add(f"area:{area}", pts, f"touches {area}", f.path)
                break
    for f in code:
        in_test = bool(TEST.search(f.path))
        for n, text in f.added:
            if len(text) > 2000:
                continue
            for rule, pts, label, rx in ADDED:
                if in_test and rule not in ("secret", "skip-test"):
                    continue
                if rx.search(text):
                    add(rule, pts, label, f.path, n)
        if not in_test:
            new = {t.strip() for _, t in f.added}
            for n, text in f.removed:
                m = REMOVED_GUARD.search(text)
                if m and text.strip() not in new and not any(m.group(0) in t for t in new):
                    add("guard-removed", 22, f"removes a check: {m.group(0)}", f.path, n)
        if MANIFEST.search(f.path):
            deps = _json_deps if f.path.endswith(".json") else _text_deps
            for name in sorted(deps(f.added) - deps(f.removed)):
                add("new-dependency", 8, f"new dependency: {name}", f.path)
        if f.mode_change.endswith("755"):
            add("mode", 5, f"file became executable ({f.mode_change})", f.path)
        if f.binary and f.status != "deleted" and not re.search(r"\.(png|jpe?g|gif|webp|ico|woff2?|ttf|pdf)$", f.path, re.I):
            add("binary", 10, "binary file that can not be reviewed", f.path)

    for f in tests:
        lost = sum(bool(ASSERT.search(t)) for _, t in f.removed) - sum(bool(ASSERT.search(t)) for _, t in f.added)
        if f.status == "deleted":
            add("test-deleted", 16, "test file deleted", f.path)
        elif lost >= 2:
            add("asserts-removed", 10, f"{lost} fewer assertions", f.path)

    size = sum(len(f.added) + len(f.removed) for f in source)
    if size > 100:
        pts = 8 if size <= 400 else 16 if size <= 1000 else 25
        add("size", pts, f"{size} changed lines of source code")
    if len(source) > 15:
        add("spread", 10, f"{len(source)} source files changed")
    if size > 40 and not any(f.added for f in tests):
        add("no-tests", 10, "source changed but no test was added")

    # combine like probabilities: grows with every reason, never passes 100
    left = 1.0
    for r in reasons:
        left *= 1 - min(r.points, 60) / 100
    score = round(100 * (1 - left))
    reasons.sort(key=lambda r: -r.points)
    first = [p for p, _ in sorted(points.items(), key=lambda x: -x[1]) if p][:5]
    return Report(score, level_of(score), len(files), sum(len(f.added) for f in files),
                  sum(len(f.removed) for f in files), reasons, first)


def to_markdown(rep: Report, limit=12) -> str:
    out = [f"### Review risk: {rep.score}/100 ({rep.level})", "",
           f"{rep.files} files, +{rep.added} / -{rep.removed}", ""]
    if rep.reasons:
        out += ["| Points | Why | Where |", "|---:|---|---|"]
        for r in rep.reasons[:limit]:
            where = f"`{r.file}{':' + str(r.line) if r.line else ''}`" if r.file else ""
            out.append(f"| {r.points} | {r.message.replace('|', '/')} | {where} |")
        if len(rep.reasons) > limit:
            out.append(f"\n{len(rep.reasons) - limit} more not shown.")
        if rep.review_first:
            out += ["", "Review first: " + ", ".join(f"`{p}`" for p in rep.review_first)]
    else:
        out.append("Nothing risky found.")
    return "\n".join(out) + "\n"


def to_json(rep: Report) -> str:
    return json.dumps(rep.to_dict(), indent=2)
