"""task_start warns but still starts a task that will not fit; task_wait blocks on tablero."""

import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import server  # noqa: E402
from tasks import TaskManager  # noqa: E402
from tablero.server import make_server  # noqa: E402
from tablero.store import Store  # noqa: E402

FAKE_DSH = r'''
import json, sys, time
sys.stdin.read()
def emit(**event): print(json.dumps(event), flush=True)
emit(type="session", sessionId="session-fake", cwd=".")
emit(type="tool_call", callId="c1", tool="bash", input={"command": "true"})
emit(type="tool_result", callId="c1", status="completed", result="ok")
time.sleep(1.0)
emit(type="final", sessionId="session-fake", reason={"kind": "completed"}, text="done")
'''


def iso(ts):
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


@pytest.fixture()
def tablero(tmp_path):
    store = Store(tmp_path / "tablero.db")
    now = time.time()
    for i in range(3):
        start = now - 10000 + i * 1000
        store.ingest({"v": 1, "ts": iso(start), "source": "manos", "task_id": f"h{i}", "seq": 1,
                      "kind": "start", "repo": "repo", "read_only": False})
        store.ingest({"v": 1, "ts": iso(start + 600), "source": "manos", "task_id": f"h{i}", "seq": 2,
                      "kind": "end", "status": "done", "tool_calls": 10})
    srv = make_server(store, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", store
    srv.shutdown()
    srv.server_close()


def setup_manos(tmp_path, monkeypatch, tablero_url):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "a.txt").write_text("a\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], cwd=repo, check=True)
    fake = tmp_path / "fake_dsh.py"
    fake.write_text(FAKE_DSH)
    path = tmp_path / "config.toml"
    text = (
        f'allowed_repos = ["{repo}"]\nread_only_repos = []\n'
        'basalt_url = "http://127.0.0.1:1"\nreport_cap_chars = 3000\ntask_timeout_min = 5\n'
        f'[dsh]\ncommand = ["{sys.executable}", "{fake}"]\n'
    )
    if tablero_url:
        text += f'[tablero]\nurl = "{tablero_url}"\npulse_s = 0.1\n'
    path.write_text(text)
    monkeypatch.setattr(server, "CONFIG_PATH", path)
    manos_dir = tmp_path / "manos"
    manos_dir.mkdir()
    monkeypatch.setattr(server, "TASKS", TaskManager(server.load_config(path), manos_dir))
    return repo, manos_dir


def call(tool, **kwargs):
    return getattr(tool, "fn", tool)(**kwargs)


def finish(task_id, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if server.TASKS.status(task_id)["status"] != "running":
            return
        time.sleep(0.1)
    raise AssertionError("task did not finish")


@pytest.fixture(autouse=True)
def restore_config():
    yield
    server.reload_config()


def test_task_start_warns_but_starts_when_p75_exceeds_available(tmp_path, monkeypatch, tablero):
    url, _ = tablero
    repo, _ = setup_manos(tmp_path, monkeypatch, url)
    out = call(server.task_start, repo=str(repo), prompt="do it")
    assert "task_id" in out
    assert "exceeds" in out["warning"]
    assert out["estimate"]["n"] == 3 and out["estimate"]["p75"] == 600
    finish(out["task_id"])
    # force is still accepted, for compatibility: it no longer changes anything.
    forced = call(server.task_start, repo=str(repo), prompt="do it", force=True)
    assert "task_id" in forced and "exceeds" in forced["warning"]
    finish(forced["task_id"])


def test_task_start_fits_with_available_min(tmp_path, monkeypatch, tablero):
    url, _ = tablero
    repo, _ = setup_manos(tmp_path, monkeypatch, url)
    path = server.CONFIG_PATH
    path.write_text(path.read_text().replace("task_timeout_min = 5", "task_timeout_min = 30"))
    out = call(server.task_start, repo=str(repo), prompt="do it", available_min=20)
    assert "task_id" in out and "warning" not in out
    assert out["estimate"]["fits"] is True
    finish(out["task_id"])
    out = call(server.task_start, repo=str(repo), prompt="do it", available_min=5)
    assert "task_id" in out and "exceeds" in out["warning"]
    finish(out["task_id"])


def test_task_start_without_tablero_section(tmp_path, monkeypatch):
    repo, _ = setup_manos(tmp_path, monkeypatch, None)
    out = call(server.task_start, repo=str(repo), prompt="do it")
    assert "task_id" in out and "warning" not in out and "estimate" not in out
    finish(out["task_id"])


def test_task_wait_returns_on_status_change_via_tablero(tmp_path, monkeypatch, tablero):
    url, store = tablero
    repo, _ = setup_manos(tmp_path, monkeypatch, url)
    task_id = call(server.task_start, repo=str(repo), prompt="do it", force=True)["task_id"]
    deadline = time.time() + 5
    while store.task("manos", task_id) is None and time.time() < deadline:
        time.sleep(0.05)
    t = time.time()
    out = call(server.task_wait, task_id=task_id, timeout_s=15)
    assert out["source"] == "tablero"
    assert out["reason"] in ("status", "progress")
    for key in ("status", "pct", "eta_s", "elapsed_s", "tool_calls", "overrun"):
        assert key in out
    assert time.time() - t < 12
    finish(task_id)


def test_task_wait_falls_back_to_manos(tmp_path, monkeypatch):
    repo, _ = setup_manos(tmp_path, monkeypatch, "http://127.0.0.1:9")
    task_id = call(server.task_start, repo=str(repo), prompt="do it")["task_id"]
    out = call(server.task_wait, task_id=task_id, timeout_s=15)
    assert out["source"] == "manos"
    assert out["status"] == "done" and out["reason"] == "status"


def test_task_wait_caps_timeout(tmp_path, monkeypatch):
    repo, _ = setup_manos(tmp_path, monkeypatch, None)
    task_id = call(server.task_start, repo=str(repo), prompt="do it")["task_id"]
    finish(task_id)
    out = call(server.task_wait, task_id=task_id, timeout_s=99999)
    assert out["status"] == "done" and out["source"] == "manos"
