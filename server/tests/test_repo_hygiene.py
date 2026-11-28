"""Text the project ships points at no particular code host: it's passed around as
copies. Third-party projects' own repositories are fine to link to."""

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

SHIPPED = [
    *REPO.glob("*.md"),
    *(REPO / "docs").rglob("*.md"),
    *(REPO / "server" / "fermata").rglob("*.py"),
    *(REPO / "server" / "tools").rglob("*.py"),
    *(REPO / "web" / "src").rglob("*.js"),
    *(REPO / "web" / "src").rglob("*.svelte"),
    *(REPO / "web" / "test-fixtures").rglob("*.md"),
    *(REPO / ".github").rglob("*.yml"),
    *(REPO / ".github").rglob("*.md"),
]

# Upstream projects this one depends on or cites.
THIRD_PARTY = ("github.com/w3c/", "raw.githubusercontent.com/w3c/")


def _lines(pattern):
    hits = []
    for path in SHIPPED:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if pattern.search(line):
                hits.append((path.relative_to(REPO).as_posix(), number, line.strip()))
    return hits


def test_the_files_being_checked_were_found():
    names = {p.relative_to(REPO).as_posix() for p in SHIPPED}
    assert {"SECURITY.md", "docs/deployment.md", "server/fermata/db.py"} <= names


def test_no_link_points_at_a_github_repository_of_this_project():
    hits = [hit for hit in _lines(re.compile(r"github(usercontent)?\.com/", re.I))
            if not any(ok in hit[2] for ok in THIRD_PARTY)]
    assert hits == []


def _files_saying(pattern):
    """Files whose prose matches `pattern` with whitespace and comment and quote
    markers collapsed, so a phrase wrapped across lines or literals is found."""
    hits = []
    for path in SHIPPED:
        # Python, JS, SQL (--), HTML (<!-- -->) and Markdown (>, `) markers.
        prose = re.sub(r"[\s\"'#*>/+`<!-]+", " ", path.read_text(encoding="utf-8"))
        if pattern.search(prose):
            hits.append(path.relative_to(REPO).as_posix())
    return hits


def test_nothing_tells_people_to_open_an_issue_on_a_particular_host():
    assert _files_saying(re.compile(r"\bopen an issue\b", re.I)) == []


def test_nothing_sends_reports_to_a_forge_security_tab():
    assert _files_saying(re.compile(r"\bsecurity tab\b|\breport a vulnerability\b", re.I)) == []


def test_a_phrase_wrapped_across_lines_is_still_found(tmp_path, monkeypatch):
    wrapped = tmp_path / "wrapped.md"
    wrapped.write_text("or open an\n    issue if it can be discussed\n", encoding="utf-8")
    joined = tmp_path / "joined.py"
    joined.write_text('msg = ("please open an "\n       "issue with the lines")\n', encoding="utf-8")
    sql = tmp_path / "schema.py"
    sql.write_text("-- if this happens, open an\n-- issue with the log\n", encoding="utf-8")
    html = tmp_path / "page.md"
    html.write_text("<!-- please open an -->\n<!-- issue -->\n", encoding="utf-8")
    code = tmp_path / "inline.md"
    code.write_text("please open an `issue` for it\n", encoding="utf-8")
    files = [wrapped, joined, sql, html, code]
    monkeypatch.setattr(sys.modules[__name__], "SHIPPED", files)
    monkeypatch.setattr(sys.modules[__name__], "REPO", tmp_path)
    assert _files_saying(re.compile(r"\bopen an issue\b", re.I)) == [f.name for f in files]


def _dockerignore_regexes():
    """.dockerignore's patterns as regexes, close enough to Docker's rules for the paths
    below: `**/` is any depth, `*` one folder, a folder pattern excludes all of it."""
    regexes = []
    for raw in (REPO / ".dockerignore").read_text(encoding="utf-8").splitlines():
        pattern = raw.strip().rstrip("/")
        if not pattern or pattern.startswith("#"):
            continue
        assert not pattern.startswith("!"), "re-include rules are not modelled here"
        body = re.escape(pattern).replace(r"\*\*/", "(?:.*/)?").replace(r"\*", "[^/]*")
        regexes.append(re.compile(f"{body}(?:/.*)?"))
    return regexes


def _docker_ignored(path, regexes):
    return any(rx.fullmatch(path) for rx in regexes)


def test_the_image_build_context_leaves_out_what_no_stage_needs():
    regexes = _dockerignore_regexes()
    for path in (".venv/lib/python3.12/site.py", "web/test-results/trace.zip",
                 "server/tests/conftest.py", "library/a/score.pdf", "docs/deep/x.pdf",
                 "config/fermata.db", ".tool-state/worktrees/x/README.md",
                 "web/node_modules/vite/package.json", ".git/HEAD"):
        assert _docker_ignored(path, regexes), path


def test_the_image_build_context_keeps_what_the_dockerfile_copies():
    regexes = _dockerignore_regexes()
    for path in ("server/pyproject.toml", "server/requirements.txt", "server/fermata/main.py",
                 "web/package.json", "web/package-lock.json", "web/index.html",
                 "web/vite.config.js", "web/src/main.js", "web/scripts/check-assets.mjs",
                 "web/public/favicon-32.png"):
        assert not _docker_ignored(path, regexes), path


def test_the_documented_test_install_matches_what_ci_installs():
    """Without the mcp extra the flag-on MCP server tests skip, so the
    documented install would run a smaller suite."""
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert 'pip install -e ".[dev,mcp]"' in ci
    for doc in ("README.md", "CONTRIBUTING.md"):
        text = (REPO / doc).read_text(encoding="utf-8")
        installs = re.findall(r'pip install -e "\.\[([^\]]*)\]"', text)
        assert installs, doc
        assert all(set(extras.split(",")) >= {"dev", "mcp"} for extras in installs), (
            doc, installs)


def test_every_fermata_variable_the_server_reads_is_in_the_deployment_table():
    read = set()
    for path in (REPO / "server" / "fermata").rglob("*.py"):
        read |= set(re.findall(r"""environ\.get\(\s*["'](FERMATA_[A-Z0-9_]+)""",
                               path.read_text(encoding="utf-8")))
    assert "FERMATA_LIBRARY" in read
    doc = (REPO / "docs" / "deployment.md").read_text(encoding="utf-8")
    section = doc.split("## Environment variables", 1)[1].split("\n## ", 1)[0]
    documented = set(re.findall(r"^\| `(FERMATA_[A-Z0-9_]+)` \|", section, re.M))
    assert read == documented
