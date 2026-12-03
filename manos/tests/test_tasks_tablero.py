"""manos tasks report start/progress/end to a real tablero service."""

import json
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tasks import TaskManager  # noqa: E402
from tablero.server import make_server  # noqa: E402
from tablero.store import Store  # noqa: E402

FAKE_DSH = r'''
import json, sys, time
sys.stdin.read()
def emit(**event): print(json.dumps(event), flush=True)
emit(type="session", sessionId="session-fake", cwd=".")
emit(type="text", text="STEP 1/2")
emit(type="tool_call", callId="c1", tool="bash", input={"command": "true"})
emit(type="tool_result", callId="c1", status="completed", result="ok")
time.sleep(0.6)
emit(type="text", text="STEP 2/2")
time.sleep(0.6)
emit(type="final", sessionId="session-fake", reason={"kind": "completed"}, text="done")
'''


def _manager(tmp_path, tablero_url):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "a.txt").write_text("a\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], cwd=repo, check=True)
    fake = tmp_path / "fake_dsh.py"
    fake.write_text(FAKE_DSH)
    manos = tmp_path / "manos"
    manos.mkdir()
    config = {
        "allowed_repos": [str(repo)],
        "report_cap_chars": 3000,
        "task_timeout_min": 5,
        "dsh": {"command": [sys.executable, str(fake)], "env": {}},
        "tablero": {"url": tablero_url, "pulse_s": 0.1},
    }
    return TaskManager(config, manos), repo


def _wait_task(manager, task_id, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = manager.status(task_id)
        if status["status"] != "running":
            return status
        time.sleep(0.1)
    raise AssertionError("task did not finish")


@pytest.fixture()
def tablero(tmp_path):
    server = make_server(Store(tmp_path / "tablero.db"), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _view(base, task_id):
    try:
        with urllib.request.urlopen(f"{base}/tasks/manos/{task_id}", timeout=5) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError:
        return None


def test_task_reports_start_progress_end(tmp_path, tablero):
    manager, repo = _manager(tmp_path, tablero)
    task_id = manager.start(str(repo), 'Before each step print "STEP k/2".')["task_id"]
    assert _wait_task(manager, task_id)["status"] == "done"
    deadline = time.time() + 10
    view = None
    while time.time() < deadline:
        view = _view(tablero, task_id)
        if view and view["status"] == "done":
            break
        time.sleep(0.1)
    assert view is not None and view["status"] == "done"
    assert (view["repo"], view["read_only"], view["steps_total"], view["step"]) == ("repo", False, 2, 2)
    assert view["tool_calls"] == 1
    assert view["budget_s"] == 300
    assert view["pct"] == 1.0


def test_unreachable_tablero_does_not_break_task(tmp_path):
    manager, repo = _manager(tmp_path, "http://127.0.0.1:9")
    task_id = manager.start(str(repo), "no steps here")["task_id"]
    status = _wait_task(manager, task_id)
    assert status["status"] == "done" and status["tool_calls"] == 1


def test_no_tablero_config_means_no_pulse(tmp_path, monkeypatch):
    import tasks

    def no_pulse(*args, **kwargs):
        raise AssertionError("Pulse must not be created without [tablero] config")
    monkeypatch.setattr(tasks, "Pulse", no_pulse)
    manager, repo = _manager(tmp_path, "http://unused")
    del manager.config["tablero"]
    task_id = manager.start(str(repo), "no steps here")["task_id"]
    assert _wait_task(manager, task_id)["status"] == "done"


def test_task_start_event_includes_prompt_chars(tmp_path, tablero):
    manager, repo = _manager(tmp_path, tablero)
    prompt = 'Before each step print "STEP k/2".'
    task_id = manager.start(str(repo), prompt)["task_id"]
    assert _wait_task(manager, task_id)["status"] == "done"
    deadline = time.time() + 10
    view = None
    while time.time() < deadline:
        view = _view(tablero, task_id)
        if view and view["prompt_chars"] is not None:
            break
        time.sleep(0.1)
    assert view is not None
    assert view["prompt_chars"] == len(prompt)
