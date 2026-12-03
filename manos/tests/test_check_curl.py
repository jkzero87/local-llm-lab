"""check may read the local tablero service with a GET-only, localhost-only curl."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from checker import CheckRejected, validate  # noqa: E402

HARDENED = ["curl", "--silent", "--show-error", "--max-time", "10", "--proto", "=http"]


@pytest.fixture()
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


@pytest.mark.parametrize("command, url", [
    ("curl -s http://127.0.0.1:8097/tasks", "http://127.0.0.1:8097/tasks"),
    ("curl -sS http://127.0.0.1:8097/tasks?active=1", "http://127.0.0.1:8097/tasks?active=1"),
    ("curl http://127.0.0.1:8097/tasks/manos/20261202-192634-761175",
     "http://127.0.0.1:8097/tasks/manos/20261202-192634-761175"),
    ('curl -s "http://127.0.0.1:8097/estimate?source=manos&repo=es-audit&read_only=0"',
     "http://127.0.0.1:8097/estimate?source=manos&repo=es-audit&read_only=0"),
])
def test_accepts_get_to_tablero(repo, command, url):
    assert validate(str(repo), command, [str(repo)]).pipeline == [[*HARDENED, url]]


def test_curl_can_feed_grep(repo):
    pipeline = validate(str(repo), "curl -s http://127.0.0.1:8097/tasks | grep -c manos", [str(repo)]).pipeline
    assert pipeline[0] == [*HARDENED, "http://127.0.0.1:8097/tasks"]
    assert pipeline[1][0] == "grep"


@pytest.mark.parametrize("command", [
    "curl",
    "curl -s",
    "curl -s http://localhost:8097/tasks",
    "curl -s http://127.0.0.1:8093/v1/models",
    "curl -s https://127.0.0.1:8097/tasks",
    "curl -s http://127.0.0.1:8097/stream",
    "curl -s http://127.0.0.1:8097/wait/manos/x",
    "curl -s http://127.0.0.1:8097/events",
    "curl -s http://127.0.0.1:8097/tasks/../etc",
    "curl -s http://127.0.0.1:8097@evil.example/tasks",
    "curl -X POST http://127.0.0.1:8097/tasks",
    "curl -d x http://127.0.0.1:8097/tasks",
    "curl --data x http://127.0.0.1:8097/tasks",
    "curl -o out.txt http://127.0.0.1:8097/tasks",
    "curl -L http://127.0.0.1:8097/tasks",
    "curl -K cfg http://127.0.0.1:8097/tasks",
    "curl -s http://127.0.0.1:8097/tasks http://127.0.0.1:8097/estimate",
    "grep x | curl -s http://127.0.0.1:8097/tasks",
])
def test_refuses_everything_else(repo, command):
    with pytest.raises(CheckRejected):
        validate(str(repo), command, [str(repo)])


def test_accepts_stats_path(repo):
    assert validate(str(repo), "curl -s http://127.0.0.1:8097/stats", [str(repo)]).pipeline == [
        [*HARDENED, "http://127.0.0.1:8097/stats"]
    ]


def test_refuses_statsx_path(repo):
    with pytest.raises(CheckRejected):
        validate(str(repo), "curl -s http://127.0.0.1:8097/statsx", [str(repo)])
