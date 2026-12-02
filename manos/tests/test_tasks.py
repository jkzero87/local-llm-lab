"""Task lifecycle with a fake dsh: report contents, diff since start, truncation, stop."""

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tasks import TaskError, TaskManager  # noqa: E402

FAKE_DSH = r'''
import json, sys, time, pathlib
prompt = sys.stdin.read()
def emit(**event): print(json.dumps(event), flush=True)
emit(type="session", sessionId="session-fake", cwd=".")
if "sleep" in prompt:
    emit(type="tool_call", callId="c0", tool="bash", input={"command": "sleep 60"})
    time.sleep(60)
pathlib.Path("tracked.txt").write_text("changed\n" + "y" * 30000)
pathlib.Path("new.txt").write_text("brand new\n")
emit(type="tool_call", callId="c1", tool="bash", input={"command": "false " + "a" * 400})
emit(type="tool_result", callId="c1", status="completed", result="boom\n[exit code: 2]" + "r" * 500)
emit(type="tool_call", callId="c2", tool="write", input={"path": "new.txt"})
emit(type="tool_result", callId="c2", status="error", result="denied", error={"name": "HarnessError", "code": "DENIED"})
emit(type="final", sessionId="session-fake", reason={"kind": "completed"}, text="All done.")
'''


@pytest.fixture()
def setup(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "tracked.txt").write_text("original\n")
    (repo / "dirty.txt").write_text("v1\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-qm", "init"], cwd=repo, check=True)
    (repo / "dirty.txt").write_text("v2 before task\n")
    fake = tmp_path / "fake_dsh.py"
    fake.write_text(FAKE_DSH)
    manos = tmp_path / "manos"
    manos.mkdir()
    config = {
        "allowed_repos": [str(repo)],
        "report_cap_chars": 3000,
        "task_timeout_min": 5,
        "dsh": {"command": [sys.executable, str(fake)], "env": {}},
    }
    return TaskManager(config, manos), repo


def wait(manager, task_id, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = manager.status(task_id)
        if status["status"] != "running":
            return status
        time.sleep(0.1)
    raise AssertionError("task did not finish")


def test_report_shows_calls_and_diff_since_start(setup):
    manager, repo = setup
    task_id = manager.start(str(repo), "edit things")["task_id"]
    status = wait(manager, task_id)
    assert status["status"] == "done" and status["tool_calls"] == 2 and status["last_tool"] == "write"
    report = manager.report(task_id)
    assert len(report) <= 3000
    assert "All done." in report
    assert "-> ok exit=2 |" in report
    assert "-> error[DENIED]" in report
    assert "TRUNCATED" in report
    assert "tracked.txt" in report and "new.txt" in report
    assert "dirty.txt" not in report.split("## git diff --stat")[1]  # pre-existing change is in the baseline
    meta = json.loads((manager.runs / task_id / "meta.json").read_text())
    assert meta["status"] == "done" and meta["report_chars"] == len(report) and meta["tool_calls"] == 2
    for name in ("prompt.txt", "transcript.jsonl", "report.txt", "meta.json"):
        assert (manager.runs / task_id / name).exists()


def test_refuses_second_task_and_stop_kills(setup):
    manager, repo = setup
    task_id = manager.start(str(repo), "sleep please")["task_id"]
    time.sleep(0.5)
    with pytest.raises(TaskError, match="still running"):
        manager.start(str(repo), "another")
    pid = json.loads((manager.runs / task_id / "meta.json").read_text())["pid"]
    status = manager.stop(task_id)
    assert status["status"] == "stopped"
    assert subprocess.run(["kill", "-0", str(pid)], capture_output=True).returncode != 0
    assert (repo / "tracked.txt").read_text() == "original\n"


def test_refuses_repo_outside_list(setup, tmp_path):
    manager, _ = setup
    with pytest.raises(TaskError, match="not in allowed_repos"):
        manager.start(str(tmp_path), "x")


def _expire(manager, task_id):
    """Move the stored deadline into the past, as if the task had run past it."""
    meta_path = manager.runs / task_id / "meta.json"
    meta = json.loads(meta_path.read_text())
    assert meta["deadline_ts"] == pytest.approx(meta["start_ts"] + 5 * 60)
    meta["deadline_ts"] = time.time() - 1
    meta_path.write_text(json.dumps(meta))
    return meta["pid"]


def _gone(pid):
    return subprocess.run(["kill", "-0", str(pid)], capture_output=True).returncode != 0


def test_new_server_instance_enforces_deadline_on_startup(setup):
    manager, repo = setup
    task_id = manager.start(str(repo), "sleep please")["task_id"]
    time.sleep(0.5)
    pid = _expire(manager, task_id)
    other = TaskManager(manager.config, manager.manos_dir)  # a restarted server
    meta = json.loads((other.runs / task_id / "meta.json").read_text())
    assert meta["status"] == "failed" and "deadline" in meta["note"]
    assert _gone(pid)
    time.sleep(0.3)  # the original watcher wakes and must keep the deadline verdict
    assert json.loads((manager.runs / task_id / "meta.json").read_text())["status"] == "failed"
    assert other.running_task() is None


def test_task_status_enforces_deadline(setup):
    manager, repo = setup
    task_id = manager.start(str(repo), "sleep please")["task_id"]
    other = TaskManager(manager.config, manager.manos_dir)
    assert other.status(task_id)["status"] == "running"
    pid = _expire(manager, task_id)
    status = other.status(task_id)
    assert status["status"] == "failed" and "deadline" in status["note"]
    assert _gone(pid)
    assert "deadline" in other.report(task_id)


BWRAP = "/usr/bin/bwrap"
WRAPPER = [BWRAP, "--dev-bind", "/", "/", "--tmpfs", "/tmp", "--"]


@pytest.mark.skipif(not Path(BWRAP).exists(), reason="bubblewrap not installed")
def test_wrapper_gives_the_task_a_private_tmp(setup, tmp_path):
    manager, repo = setup
    marker = f"/tmp/manos-wrapper-test-{tmp_path.name}.txt"
    fake = tmp_path / "tmp_writer.py"
    fake.write_text(
        "import json, pathlib\n"
        f"pathlib.Path({marker!r}).write_text('inside')\n"
        f"seen = pathlib.Path({marker!r}).read_text()\n"
        "print(json.dumps({'type': 'final', 'reason': {'kind': 'completed'}, 'text': 'saw ' + seen}), flush=True)\n"
    )
    manager.config["dsh"] = {"wrapper": WRAPPER, "command": [sys.executable, str(fake)], "env": {"TMPDIR": "/tmp"}}
    task_id = manager.start(str(repo), "write tmp")["task_id"]
    assert wait(manager, task_id)["status"] == "done"
    assert "saw inside" in manager.report(task_id)
    assert not Path(marker).exists()


@pytest.mark.skipif(not Path(BWRAP).exists(), reason="bubblewrap not installed")
def test_stop_kills_the_wrapped_tree(setup):
    manager, repo = setup
    manager.config["dsh"]["wrapper"] = WRAPPER
    task_id = manager.start(str(repo), "sleep please")["task_id"]
    time.sleep(0.5)
    pid = json.loads((manager.runs / task_id / "meta.json").read_text())["pid"]
    children = subprocess.run(["pgrep", "-g", str(pid)], capture_output=True, text=True).stdout.split()
    assert len(children) >= 2  # bwrap and the task under it share the process group
    assert manager.stop(task_id)["status"] == "stopped"
    assert all(_gone(child) for child in children)


def test_refuses_repo_under_tmp_with_wrapper(setup):
    manager, _ = setup
    manager.config["dsh"]["wrapper"] = WRAPPER
    manager.config["allowed_repos"].append("/tmp")
    with pytest.raises(TaskError, match="private tmpfs"):
        manager.start("/tmp", "x")


ARGV_DSH = r'''
import json, sys, pathlib
sys.stdin.read()
pathlib.Path("argv.json").write_text(json.dumps(sys.argv[1:]))
print(json.dumps({"type": "final", "reason": {"kind": "completed"}, "text": "ok"}), flush=True)
'''


def _git_dir_state(repo):
    """Every file under .git with its mtime and size: any write by manos changes this."""
    git_dir = repo / ".git"
    return {str(p): (p.stat().st_mtime_ns, p.stat().st_size) for p in git_dir.rglob("*") if p.is_file()}


def test_read_only_repo_uses_read_only_preset_and_writes_nothing(setup, tmp_path):
    manager, repo = setup
    fake = tmp_path / "argv_dsh.py"
    fake.write_text(ARGV_DSH)
    record = tmp_path / "rw"
    record.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=record, check=True)
    manager.config["allowed_repos"] = [str(record)]
    manager.config["read_only_repos"] = [str(repo)]
    # The fake records its argv in another repo, so the read-only one stays untouched.
    manager.config["dsh"]["command"] = [sys.executable, "-c",
        f"import os, runpy, sys; os.chdir({str(record)!r}); sys.argv = [{str(fake)!r}, *sys.argv[1:]]; runpy.run_path({str(fake)!r})",
        "--permission-mode", "workspace-write", "-"]
    before = _git_dir_state(repo)
    started = manager.start(repo.name, "look around")
    assert started["read_only"] is True
    assert wait(manager, started["task_id"])["status"] == "done"
    argv = json.loads((record / "argv.json").read_text())
    assert argv[argv.index("--permission-mode") + 1] == "read-only"
    report = manager.report(started["task_id"])
    assert "(read-only)" in report
    stat = report.split("## git diff --stat\n")[1].split("\n\n")[0]
    diff = report.split("## git diff\n")[1]
    assert stat == "(no changes)" and diff.startswith("(no changes)")  # dirty.txt was dirty before; not a change
    assert _git_dir_state(repo) == before  # no stash objects, no index refresh


def test_read_only_report_shows_writes_that_happen(setup, tmp_path):
    manager, repo = setup
    manager.config["read_only_repos"] = [str(repo)]
    manager.config["allowed_repos"] = []
    manager.config["dsh"]["command"] = [sys.executable, str(tmp_path / "fake_dsh.py"), "--permission-mode", "workspace-write"]
    task_id = manager.start(str(repo), "edit things")["task_id"]
    assert wait(manager, task_id)["status"] == "done"
    report = manager.report(task_id)
    stat = report.split("## git diff --stat\n")[1].split("\n\n")[0]
    assert "  tracked.txt" in stat and "  new.txt" in stat
    assert "dirty.txt" not in stat  # already dirty at start, unchanged by the task


def test_read_only_needs_a_permission_mode_to_override(setup):
    manager, repo = setup
    manager.config["read_only_repos"] = [str(repo)]
    with pytest.raises(TaskError, match="no --permission-mode"):
        manager.start(str(repo), "x")
