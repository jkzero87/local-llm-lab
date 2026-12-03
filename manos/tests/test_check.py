"""The check tool's allowlist: what it accepts and what it refuses."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from checker import CheckRejected, run_check, validate  # noqa: E402


@pytest.fixture()
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / "data").mkdir()
    (root / "data" / "a.txt").write_text("one\ntwo\n")
    (root / "data" / "b.txt").write_text("three\n")
    (root / ".env").write_text("SECRET=x\n")
    (tmp_path / "outside.txt").write_text("nope\n")
    return root


def allowed(repo):
    return [str(repo)]


@pytest.mark.parametrize(
    "command",
    [
        "rm x",
        "rm -rf data",
        "git push",
        "git push origin main",
        "git commit -m x",
        "git checkout .",
        "git -C /tmp status",
        "find . -delete",
        "find . -name a.txt -delete",
        "find . -exec rm {} ;",
        "find . -execdir cat {} +",
        "ls; rm x",
        "ls && rm x",
        "ls || rm x",
        "ls & rm x",
        "cat x > y",
        "cat x >> y",
        "cat < data/a.txt",
        "ls | sh",
        "ls | xargs rm",
        "echo hi",
        "/bin/ls",
        "cat $(whoami)",
        "cat `whoami`",
        "ls\nrm x",
        "(ls)",
        "rg --pre=sh foo",
        "tail -f data/a.txt",
        "git diff --output=x",
        "cat ../outside.txt",
        "cat /etc/passwd",
        "cat .env",
        "grep -r SECRET .env",
    ],
)
def test_rejects(repo, command):
    with pytest.raises(CheckRejected):
        validate(str(repo), command, allowed(repo))


def test_rejects_repo_outside_list(repo, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(CheckRejected, match="not in allowed_repos"):
        validate(str(other), "ls", allowed(repo))
    with pytest.raises(CheckRejected, match="not in allowed_repos"):
        validate("/tmp", "ls", allowed(repo))


@pytest.mark.parametrize(
    "command",
    [
        "ls",
        "ls -la data",
        "git status",
        "git log --oneline -3",
        "git diff --stat",
        "git show HEAD --stat",
        "grep -rn two data",
        "wc -l data/*",
        "head -1 data/a.txt",
        "find data -type f -name '*.txt'",
        "cat data/a.txt | wc -l",
        "grep -E 'one|two' data/a.txt",
    ],
)
def test_accepts_read_only(repo, command):
    validate(str(repo), command, allowed(repo))


def test_glob_and_pipe_run(repo):
    out = run_check(validate(str(repo), "wc -l data/*", allowed(repo)), 8000, 10)
    assert "data/a.txt" in out and "data/b.txt" in out and "3 total" in out
    out = run_check(validate(str(repo), "cat data/a.txt | wc -l", allowed(repo)), 8000, 10)
    assert out.rstrip().endswith("2")


def test_quoted_glob_is_literal(repo):
    validated = validate(str(repo), "find data -name '*.txt'", allowed(repo))
    assert validated.pipeline[0][-5:] == ["(", "-name", "*.txt", ")", "-print"]


@pytest.fixture()
def planted(repo):
    """A repo with secrets that a recursive search would otherwise hit."""
    (repo / ".env").write_text("NEEDLE=leak-from-dotenv\n")
    (repo / "data" / ".env.local").write_text("NEEDLE=leak-from-env-local\n")
    (repo / "data" / "API_KEY.txt").write_text("NEEDLE=leak-from-key\n")
    (repo / "server.pem").write_text("NEEDLE=leak-from-pem\n")
    (repo / "credentials").mkdir()
    (repo / "credentials" / "prod.json").write_text("NEEDLE=leak-from-credentials-dir\n")
    (repo / "data" / "notes.txt").write_text("NEEDLE=visible\n")
    return repo


def run(repo, command):
    return run_check(validate(str(repo), command, allowed(repo)), 8000, 10)


@pytest.mark.parametrize(
    "command",
    ["grep -rn NEEDLE .", "grep -R NEEDLE", "grep -rn NEEDLE data", "grep -r --include=* NEEDLE ."],
)
def test_grep_recursive_skips_secrets(planted, command):
    out = run(planted, command)
    assert "visible" in out
    assert "leak" not in out


@pytest.mark.parametrize(
    "command",
    ["rg NEEDLE", "rg --hidden NEEDLE", "rg -uuu NEEDLE .", "rg --no-ignore --hidden -n NEEDLE data"],
)
def test_rg_skips_secrets(planted, command):
    out = run(planted, command)
    assert "visible" in out
    assert "leak" not in out


def test_grep_without_exclusions_would_leak(planted):
    """Control: plain grep -r reaches every planted secret."""
    out = subprocess.run(["grep", "-rn", "NEEDLE", "."], cwd=planted, capture_output=True, text=True).stdout
    assert "leak-from-dotenv" in out and "leak-from-key" in out and "leak-from-credentials-dir" in out


def test_rg_without_exclusions_would_leak(planted):
    """Control: the planted files are reachable when nothing excludes them."""
    rg = str(Path(sys.prefix) / "bin" / "rg")
    out = subprocess.run([rg, "-uuu", "NEEDLE", "."], cwd=planted, capture_output=True, text=True).stdout
    assert "leak-from-dotenv" in out and "leak-from-credentials-dir" in out


@pytest.mark.parametrize("command", ["find .", "find . -type f", "find . -maxdepth 2 -name '*'"])
def test_find_hides_secrets(planted, command):
    out = run(planted, command)
    assert "notes.txt" in out
    for name in (".env", "API_KEY", "server.pem", "credentials"):
        assert name not in out.split("\n", 2)[2]


def test_cat_glob_drops_secrets(planted):
    out = run(planted, "cat data/*")
    assert "visible" in out and "leak" not in out


@pytest.mark.parametrize(
    "command",
    ["cat data/API_KEY.txt", "cat credentials/prod.json", "head .env", "cat data/.env.local", "git show HEAD:.env", "find credentials", "find . -print"],
)
def test_explicit_secret_paths_rejected(planted, command):
    with pytest.raises(CheckRejected):
        validate(str(planted), command, allowed(planted))


def test_output_cap(repo):
    (repo / "big.txt").write_text("x" * 20000)
    out = run_check(validate(str(repo), "cat big.txt", allowed(repo)), 8000, 10)
    assert "TRUNCATED" in out
    assert len(out) < 8300


def test_git_log_quoted_format_is_one_argv(repo):
    validated = validate(str(repo), 'git log --format="%h %s" -1', allowed(repo))
    assert validated.pipeline[0] == ["git", "log", "--format=%h %s", "-1"]


def test_grep_pattern_with_escaped_quote(repo):
    validated = validate(str(repo), 'grep -e "a\\"b" x.txt', allowed(repo))
    assert 'a"b' in validated.pipeline[0]


@pytest.mark.parametrize(
    "command, expected",
    [
        ('grep -e "x\\|y" data/a.txt', "x\\|y"),
        ('grep -E "print\\(" data/a.txt', "print\\("),
        ('grep -e "a\\"b" data/a.txt', 'a"b'),
        ('grep -e "a\\\\b" data/a.txt', "a\\b"),
        ('grep -e "tab\\t" data/a.txt', "tab\\t"),
    ],
)
def test_double_quote_backslash_follows_bash(repo, command, expected):
    validated = validate(str(repo), command, allowed(repo))
    assert expected in validated.pipeline[0]


def test_quoted_pipe_is_literal_argument(repo):
    validated = validate(str(repo), 'grep "x|y" data/a.txt', allowed(repo))
    assert len(validated.pipeline) == 1
    assert "x|y" in validated.pipeline[0]


def test_quoted_glob_stays_literal_unquoted_glob_expands(repo):
    quoted = validate(str(repo), "grep x 'data/*.txt'", allowed(repo))
    assert "data/*.txt" in quoted.pipeline[0]
    unquoted = validate(str(repo), "grep x data/*.txt", allowed(repo))
    assert "data/a.txt" in unquoted.pipeline[0]
    assert "data/b.txt" in unquoted.pipeline[0]
    assert "data/*.txt" not in unquoted.pipeline[0]


@pytest.mark.parametrize(
    "command",
    ['git log --format="%h %s -1', "grep 'x data/a.txt", 'grep "x data/a.txt'],
)
def test_unbalanced_quotes_rejected(repo, command):
    with pytest.raises(CheckRejected):
        validate(str(repo), command, allowed(repo))
