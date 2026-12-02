"""config.toml is re-read on every tool call: repo-list edits apply without a server restart."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server  # noqa: E402

BASE = '''
basalt_url = "http://127.0.0.1:1"
report_cap_chars = 3000
task_timeout_min = 5
[dsh]
command = ["true"]
'''


@pytest.fixture()
def config_file(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "a.txt").write_text("hello\n")
    path = tmp_path / "config.toml"
    monkeypatch.setattr(server, "CONFIG_PATH", path)
    monkeypatch.setattr(server.TASKS, "config", server.TASKS.config)
    yield path, repo
    monkeypatch.undo()
    server.reload_config()


def write(path, allowed=(), read_only=()):
    path.write_text(f"allowed_repos = {list(map(str, allowed))!r}\nread_only_repos = {list(map(str, read_only))!r}\n".replace("'", '"') + BASE)


def call(tool, **kwargs):
    return getattr(tool, "fn", tool)(**kwargs)


def test_check_sees_repo_list_edits_without_restart(config_file):
    path, repo = config_file
    write(path)
    assert call(server.check, repo=str(repo), command="cat a.txt").startswith("REJECTED")
    write(path, read_only=[repo])
    out = call(server.check, repo=str(repo), command="cat a.txt")
    assert "hello" in out and "REJECTED" not in out
    assert server.TASKS.config["read_only_repos"] == [str(repo)]
    write(path)
    assert call(server.check, repo=str(repo), command="cat a.txt").startswith("REJECTED")


def test_broken_config_keeps_last_good_and_warns(config_file):
    path, repo = config_file
    write(path, allowed=[repo])
    assert "hello" in call(server.check, repo=str(repo), command="cat a.txt")
    path.write_text("allowed_repos = [unclosed\n")
    out = call(server.check, repo=str(repo), command="cat a.txt")
    assert out.startswith("config_warning: cannot read config.toml") and "hello" in out
    write(path, allowed=[repo])
    assert not call(server.check, repo=str(repo), command="cat a.txt").startswith("config_warning")
