"""config.toml is re-read on every tool call: repo-list edits apply without a server restart."""

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest
from mcp.server.elicitation import AcceptedElicitation, DeclinedElicitation
from mcp.shared.exceptions import MCPError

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


class FakeContext:
    """Stands in for the request Context: elicit() returns or raises what the test set."""

    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error

    async def elicit(self, message, schema):
        if self.error is not None:
            raise self.error
        return self.result


def test_elicit_test_accept():
    ctx = FakeContext(result=AcceptedElicitation(data=server.ApproveForm(approve=True)))
    out = asyncio.run(server.elicit_test(ctx, "do you see this?"))
    assert out["supported"] is True and out["action"] == "accept"
    assert out["approve"] is True and out["error"] is None


def test_elicit_test_decline():
    ctx = FakeContext(result=DeclinedElicitation())
    out = asyncio.run(server.elicit_test(ctx, "do you see this?"))
    assert out["supported"] is True and out["action"] == "decline"
    assert out["approve"] is None and out["error"] is None


def test_elicit_test_unsupported_client_is_reported_not_raised():
    ctx = FakeContext(error=MCPError(-32601, "Method not found: elicitation/create"))
    out = asyncio.run(server.elicit_test(ctx, "do you see this?"))
    assert out["supported"] is False and out["action"] is None and out["approve"] is None
    assert "elicitation/create" in out["error"]


def test_broken_config_keeps_last_good_and_warns(config_file):
    path, repo = config_file
    write(path, allowed=[repo])
    assert "hello" in call(server.check, repo=str(repo), command="cat a.txt")
    path.write_text("allowed_repos = [unclosed\n")
    out = call(server.check, repo=str(repo), command="cat a.txt")
    assert out.startswith("config_warning: cannot read config.toml") and "hello" in out
    write(path, allowed=[repo])
    assert not call(server.check, repo=str(repo), command="cat a.txt").startswith("config_warning")
