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
    assert validated.pipeline == [["find", "data", "-name", "*.txt"]]


def test_output_cap(repo):
    (repo / "big.txt").write_text("x" * 20000)
    out = run_check(validate(str(repo), "cat big.txt", allowed(repo)), 8000, 10)
    assert "TRUNCATED" in out
    assert len(out) < 8300
