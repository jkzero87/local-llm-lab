"""Task lifecycle with a fake dsh: report contents, commits made during the task, truncation, stop."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tasks import TaskError, TaskManager, parse_transcript, permission_denials  # noqa: E402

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
        "journal": str(tmp_path / "journal.md"),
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


def test_report_shows_calls_and_uncommitted_changes(setup):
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
    commits_section = report.split("## Commits made during the task")[1].split("## Files changed")[0]
    files_section = report.split("## Files changed by those commits")[1].split("## Uncommitted")[0]
    assert "dirty.txt" not in commits_section and "dirty.txt" not in files_section  # pre-existing change is not the task's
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
    uncommitted = report.split("## Uncommitted changes at the end")[1]  # dirty.txt was dirty before; not a task write
    assert "tracked.txt" not in uncommitted and "new.txt" not in uncommitted
    assert "dirty.txt" in uncommitted
    assert _git_dir_state(repo) == before  # no stash objects, no index refresh


def test_read_only_report_shows_writes_that_happen(setup, tmp_path):
    manager, repo = setup
    manager.config["read_only_repos"] = [str(repo)]
    manager.config["allowed_repos"] = []
    manager.config["dsh"]["command"] = [sys.executable, str(tmp_path / "fake_dsh.py"), "--permission-mode", "workspace-write"]
    task_id = manager.start(str(repo), "edit things")["task_id"]
    assert wait(manager, task_id)["status"] == "done"
    report = manager.report(task_id)
    uncommitted = report.split("## Uncommitted changes at the end")[1]
    assert "tracked.txt" in uncommitted and "new.txt" in uncommitted
    assert "dirty.txt" in uncommitted  # pre-existing edit at the end; no task write made it appear


def test_read_only_needs_a_permission_mode_to_override(setup):
    manager, repo = setup
    manager.config["read_only_repos"] = [str(repo)]
    with pytest.raises(TaskError, match="no --permission-mode"):
        manager.start(str(repo), "x")


def _fresh_manager(tmp_path, fake_source):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    (repo / "tracked.txt").write_text("original\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], cwd=repo, check=True)
    fake = tmp_path / "fake_dsh.py"
    fake.write_text(fake_source)
    manos = tmp_path / "manos"
    manos.mkdir()
    config = {
        "allowed_repos": [str(repo)],
        "report_cap_chars": 3000,
        "task_timeout_min": 5,
        "dsh": {"command": [sys.executable, str(fake)], "env": {}},
    }
    return TaskManager(config, manos), repo


def _section(report, title, next_title=None):
    body = report.split(f"## {title}")[1]
    if next_title:
        body = body.split(f"## {next_title}")[0]
    return body


FAKE_COMMIT_ON_NEW_BRANCH = r'''
import json, pathlib, subprocess, sys
sys.stdin.read()
subprocess.run(["git", "switch", "-q", "-c", "feat", "other"], capture_output=True, text=True, check=True)
pathlib.Path("x.txt").write_text("x\n")
subprocess.run(["git", "add", "x.txt"], capture_output=True, text=True, check=True)
subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "my commit"],
               capture_output=True, text=True, check=True)
print(json.dumps({"type": "final", "reason": {"kind": "completed"}, "text": "done"}), flush=True)
'''


def test_report_lists_only_the_commit_made_on_a_new_branch(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    old_env = {"GIT_AUTHOR_DATE": "2026-01-01T00:00:00-05:00", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00-05:00"}
    old = {"GIT_AUTHOR_DATE": "2026-01-01T00:00:00-05:00", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00-05:00"}
    (repo / "base.txt").write_text("base\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"], cwd=repo, check=True, env={**os.environ, **old})
    subprocess.run(["git", "checkout", "-q", "-b", "other"], cwd=repo, check=True)
    subprocess.run(["git", "rm", "-q", "base.txt"], cwd=repo, check=True)
    (repo / "other.txt").write_text("other\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "other"], cwd=repo, check=True, env={**os.environ, **old})
    subprocess.run(["git", "checkout", "-q", "main"], cwd=repo, check=True)
    fake = tmp_path / "fake_dsh.py"
    fake.write_text(FAKE_COMMIT_ON_NEW_BRANCH)
    manos = tmp_path / "manos"
    manos.mkdir()
    config = {
        "allowed_repos": [str(repo)],
        "report_cap_chars": 3000,
        "task_timeout_min": 5,
        "dsh": {"command": [sys.executable, str(fake)], "env": {}},
    }
    manager = TaskManager(config, manos)
    task_id = manager.start(str(repo), "commit on a new branch")["task_id"]
    assert wait(manager, task_id)["status"] == "done"
    report = manager.report(task_id)
    assert "branch at start: main, branch at end: feat" in report
    commits = _section(report, "Commits made during the task", "Files changed")
    assert "my commit" in commits
    assert "base" not in commits and "other" not in commits
    files = _section(report, "Files changed by those commits", "Uncommitted")
    assert "x.txt" in files
    assert "base.txt" not in files and "other.txt" not in files
    uncommitted = _section(report, "Uncommitted changes at the end")
    assert "x.txt" not in uncommitted  # x.txt was committed, not left uncommitted


FAKE_NO_CHANGES = r'''
import json, sys
sys.stdin.read()
print(json.dumps({"type": "final", "reason": {"kind": "completed"}, "text": "nothing to do"}), flush=True)
'''


def test_report_shows_uncommitted_edit_under_last_section_only(setup):
    manager, repo = setup
    task_id = manager.start(str(repo), "edit things")["task_id"]
    assert wait(manager, task_id)["status"] == "done"
    report = manager.report(task_id)
    commits = _section(report, "Commits made during the task", "Files changed")
    files = _section(report, "Files changed by those commits", "Uncommitted")
    assert "(none)" in commits and "(none)" in files
    uncommitted = _section(report, "Uncommitted changes at the end")
    assert "tracked.txt" in uncommitted and "new.txt" in uncommitted


def test_report_with_no_changes_says_none_everywhere(tmp_path):
    manager, repo = _fresh_manager(tmp_path, FAKE_NO_CHANGES)
    task_id = manager.start(str(repo), "no work")["task_id"]
    assert wait(manager, task_id)["status"] == "done"
    report = manager.report(task_id)
    assert "branch at start: main, branch at end: main" in report
    commits = _section(report, "Commits made during the task", "Files changed")
    files = _section(report, "Files changed by those commits", "Uncommitted")
    uncommitted = _section(report, "Uncommitted changes at the end")
    assert "(none)" in commits
    assert "(none)" in files
    assert "(none)" in uncommitted


def test_final_returns_final_text_and_empty_commits(setup):
    manager, repo = setup
    task_id = manager.start(str(repo), "edit things")["task_id"]
    status = wait(manager, task_id)
    assert status["status"] == "done"
    final = manager.final(task_id)
    assert final["task_id"] == task_id
    assert final["status"] == "done"
    assert final["final_text"] == "All done."
    assert final["commits"] == []


FAKE_LONG_FINAL = r'''
import json, sys
sys.stdin.read()
text = "H" * 1500 + "M" * 5000 + "C" * 4500
print(json.dumps({"type": "final", "reason": {"kind": "completed"}, "text": text}), flush=True)
'''


def test_final_keeps_head_and_tail_when_long(tmp_path):
    manager, repo = _fresh_manager(tmp_path, FAKE_LONG_FINAL)
    task_id = manager.start(str(repo), "long final")["task_id"]
    assert wait(manager, task_id)["status"] == "done"
    text = manager.final(task_id)["final_text"]
    assert text.startswith("H" * 1500)      # first 1500 chars kept
    assert text.endswith("C" * 4500)        # last 4500 chars kept: the conclusion
    assert "M" not in text                  # the middle is what gets dropped
    assert "[TRUNCATED: 5000 chars omitted from the middle]" in text


def test_report_final_section_keeps_tail_when_long(tmp_path):
    manager, repo = _fresh_manager(tmp_path, FAKE_LONG_FINAL)
    task_id = manager.start(str(repo), "long final")["task_id"]
    assert wait(manager, task_id)["status"] == "done"
    report = manager.report(task_id)
    assert "chars omitted from the middle" in report
    section = _section(report, "Final assistant message", "Tool calls")
    assert "H" * 200 in section             # head kept
    assert "C" * 200 in section             # tail (the conclusion) kept
    assert "M" not in section               # the middle is what gets dropped


READONLY_ENV_DSH = r'''
import json, os, sys
sys.stdin.read()
print(json.dumps({"type": "final", "reason": {"kind": "completed"}, "text": os.environ.get("BIBLIOTECA_READONLY", "unset")}), flush=True)
'''


def test_readonly_task_reports_biblioteca_readonly_1(setup, tmp_path):
    manager, repo = setup
    fake = tmp_path / "env_dsh.py"
    fake.write_text(READONLY_ENV_DSH)
    manager.config["read_only_repos"] = [str(repo)]
    manager.config["allowed_repos"] = []
    manager.config["dsh"]["command"] = [sys.executable, str(fake), "--permission-mode", "workspace-write"]
    task_id = manager.start(str(repo), "look around")["task_id"]
    assert wait(manager, task_id)["status"] == "done"
    assert manager.final(task_id)["final_text"] == "1"


def test_writable_task_unsets_inherited_biblioteca_readonly(setup, tmp_path, monkeypatch):
    manager, repo = setup
    monkeypatch.setenv("BIBLIOTECA_READONLY", "1")
    fake = tmp_path / "env_dsh.py"
    fake.write_text(READONLY_ENV_DSH)
    manager.config["dsh"]["command"] = [sys.executable, str(fake)]
    task_id = manager.start(str(repo), "edit things")["task_id"]
    assert wait(manager, task_id)["status"] == "done"
    assert manager.final(task_id)["final_text"] == "unset"


DENIAL_DSH = r'''
import json, sys
prompt = sys.stdin.read()
def emit(**event): print(json.dumps(event), flush=True)
emit(type="session", sessionId="session-deny", cwd=".")
emit(type="tool_call", callId="d0", tool="bash", input={"command": "touch /home/jkzero/manos-grant-test/ok2.txt"})
emit(type="tool_result", callId="d0", status="completed", result="[stderr]\ntouch: /home/jkzero/manos-grant-test/ok2.txt: Permission denied\n[exit code: 1]")
emit(type="final", sessionId="session-deny", reason={"kind": "completed"}, text="blocked")
'''


def test_permission_denials_on_fake_transcript(tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    events = [
        {"type": "session", "sessionId": "session-denial"},
        {"type": "tool_call", "callId": "c1", "tool": "bash",
         "input": {"command": "echo ok > /home/jkzero/manos-grant-test/ok2.txt"}},
        {"type": "tool_result", "callId": "c1", "status": "completed",
         "result": "[stderr]\nbash: line 1: /home/jkzero/manos-grant-test/ok2.txt: Permission denied\n[sandbox: file access denied under workspace-write mode]\n[exit code: 1]",
         "error": None},
        {"type": "tool_call", "callId": "c2", "tool": "bash", "input": {"command": "echo ok"}},
        {"type": "tool_result", "callId": "c2", "status": "completed", "result": "ok\n", "error": None},
    ]
    transcript.write_text("\n".join(json.dumps(event) for event in events) + "\n")
    denials = permission_denials(parse_transcript(transcript))
    assert len(denials) == 1
    denial = denials[0]
    assert denial["tool"] == "bash"
    assert denial["path"] == "/home/jkzero/manos-grant-test/ok2.txt"
    assert "Permission denied" in denial["error"]


def _fake_transcript(tmp_path, events) -> "tasks.parse_transcript result":
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("\n".join(json.dumps(event) for event in events) + "\n")
    return parse_transcript(transcript)


def test_permission_denials_relative_path_from_git_c(tmp_path, monkeypatch):
    # The real case: git -C ~/repo writes to a RELATIVE path '.git/FETCH_HEAD' in the denial.
    fake_home = tmp_path / "home"
    (fake_home / "data-engineer-prep" / ".git").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_home))
    info = _fake_transcript(tmp_path, [
        {"type": "session", "sessionId": "session-rel"},
        {"type": "tool_call", "callId": "r1", "tool": "bash",
         "input": {"command": "git -C ~/data-engineer-prep fetch origin"}},
        {"type": "tool_result", "callId": "r1", "status": "completed", "error": None,
         "result": "[stderr]\nerror: cannot open '.git/FETCH_HEAD': Permission denied\n[exit code: 1]"},
    ])
    denials = permission_denials(info)
    assert len(denials) == 1
    denial = denials[0]
    assert denial["tool"] == "bash"
    assert denial["path"] == str(fake_home / "data-engineer-prep" / ".git" / "FETCH_HEAD")
    assert denial["suggested_grant"] == str(fake_home / "data-engineer-prep")
    assert denial["command"] == "git -C ~/data-engineer-prep fetch origin"
    assert "Permission denied" in denial["error"]


def test_permission_denials_relative_path_from_cd(tmp_path, monkeypatch):
    fake_home = tmp_path / "home"
    (fake_home / "x").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_home))
    info = _fake_transcript(tmp_path, [
        {"type": "session", "sessionId": "session-cd"},
        {"type": "tool_call", "callId": "r1", "tool": "bash",
         "input": {"command": "cd ~/x && touch a.txt"}},
        {"type": "tool_result", "callId": "r1", "status": "completed", "error": None,
         "result": "[stderr]\ntouch: cannot touch 'a.txt': Permission denied\n[exit code: 1]"},
    ])
    denials = permission_denials(info)
    assert len(denials) == 1
    denial = denials[0]
    assert denial["path"] == str(fake_home / "x" / "a.txt")
    assert denial["suggested_grant"] == str(fake_home / "x")
    assert denial["command"] == "cd ~/x && touch a.txt"


def test_permission_denials_absolute_path_as_before(tmp_path):
    target_dir = tmp_path / "grant" / "sub"
    target_dir.mkdir(parents=True)
    target = target_dir / "file.txt"
    info = _fake_transcript(tmp_path, [
        {"type": "session", "sessionId": "session-abs"},
        {"type": "tool_call", "callId": "r1", "tool": "bash",
         "input": {"command": f"echo ok > {target}"}},
        {"type": "tool_result", "callId": "r1", "status": "completed", "error": None,
         "result": f"[stderr]\nbash: line 1: {target}: Permission denied\n[exit code: 1]"},
    ])
    denials = permission_denials(info)
    assert len(denials) == 1
    denial = denials[0]
    assert denial["path"] == str(target)
    assert denial["suggested_grant"] == str(target_dir)
    assert "Permission denied" in denial["error"]


def test_permission_denials_without_any_path_is_still_reported(tmp_path):
    info = _fake_transcript(tmp_path, [
        {"type": "session", "sessionId": "session-nopath"},
        {"type": "tool_call", "callId": "r1", "tool": "bash",
         "input": {"command": "setcap cap_net_raw+ep /some/daemon"}},
        {"type": "tool_result", "callId": "r1", "status": "completed", "error": None,
         "result": "[stderr]\nsetcap: Operation not permitted\n[exit code: 1]"},
    ])
    denials = permission_denials(info)
    assert len(denials) == 1
    denial = denials[0]
    assert denial["path"] is None
    assert denial["suggested_grant"] is None
    assert denial["command"] == "setcap cap_net_raw+ep /some/daemon"
    assert "Operation not permitted" in denial["error"]


def test_status_and_final_include_permission_denials(setup, tmp_path):
    manager, repo = setup
    clean = manager.start(str(repo), "no denial here")["task_id"]
    assert wait(manager, clean)["permission_denials"] == []
    fake = tmp_path / "denial_dsh.py"
    fake.write_text(DENIAL_DSH)
    manager.config["dsh"]["command"] = [sys.executable, str(fake)]
    task_id = manager.start(str(repo), "try it")["task_id"]
    status = wait(manager, task_id)
    assert status["status"] == "done"
    assert len(status["permission_denials"]) == 1
    denial = status["permission_denials"][0]
    assert denial["tool"] == "bash"
    assert denial["path"] == "/home/jkzero/manos-grant-test/ok2.txt"
    assert "Permission denied" in denial["error"]
    final = manager.final(task_id)
    assert len(final["permission_denials"]) == 1


def test_validate_grants_rules(setup, tmp_path, monkeypatch):
    manager, _ = setup
    fake_home = tmp_path / "fakehome"
    work = fake_home / "work"
    work.mkdir(parents=True)
    (fake_home / ".ssh").mkdir()
    (fake_home / ".config" / "Claude").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    for bad in ("~", "~/.ssh", "~/.config", str(fake_home / "missing"), "relative/dir", str(outside), "/"):
        with pytest.raises(TaskError):
            manager.validate_grants([bad])
    assert manager.validate_grants([str(work)]) == [work.resolve()]
    assert manager.validate_grants(["~/work"]) == [work.resolve()]


def test_resume_argv_contains_session_id_and_add_dir_before_dash(setup, tmp_path, monkeypatch):
    manager, repo = setup
    old_id = manager.start(str(repo), "hello")["task_id"]
    assert wait(manager, old_id)["status"] == "done"
    fake = tmp_path / "fake_dsh.py"
    manager.config["dsh"]["command"] = [sys.executable, str(fake), "-"]
    fake_home = tmp_path / "fakehome"
    grant = fake_home / "work"
    grant.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_home))
    new = manager.resume(old_id, "continue with a grant", [str(grant)])
    new_id = new["task_id"]
    assert new_id != old_id
    meta = json.loads((manager.runs / new_id / "meta.json").read_text())
    cmd = meta["command"]
    assert cmd[-1] == "-"
    assert cmd[cmd.index("--session-id") + 1] == "session-fake"
    add_dirs = [cmd[i + 1] for i, arg in enumerate(cmd) if arg == "--add-dir"]
    assert add_dirs == [str(grant.resolve())]
    assert cmd.index("--add-dir") < cmd.index("-")
    assert meta["resumed_from"] == old_id
    assert meta["grants"] == [str(grant.resolve())]
    assert new["resumed_from"] == old_id and new["grants"] == [str(grant.resolve())]
    assert wait(manager, new_id)["status"] == "done"


# ----- per-task reasoning effort, wait_s, estimate warning, benign denials -----

OVERLAY_YML = """\
# Per-test overlay: one model with a reasoningEfforts list and the agent-default-model row.
- id: llm-pi-ai
  config:
    providers:
      basalt-local:
        models:
          - id: qwen4-35b-a3b-nvfp4
            name: test
            reasoningEfforts:
              off: "off"
              low: low
              high: high
              xhigh: xhigh
- id: agent-default-model
  config:
    provider: basalt-local
    model: qwen4-35b-a3b-nvfp4
    reasoningEffort: high
"""


def test_effort_writes_a_per_task_overlay_and_refuses_unknown(setup, tmp_path):
    manager, repo = setup
    overlay = tmp_path / "overlay.yml"
    overlay.write_text(OVERLAY_YML)
    manager.config["dsh"]["command"] = [*manager.config["dsh"]["command"], "--patch", str(overlay)]
    # An unknown effort is refused before anything starts, with the valid list.
    with pytest.raises(TaskError, match="unknown reasoning effort 'turbo'; valid efforts: off, low, high, xhigh"):
        manager.start(str(repo), "x", effort="turbo")
    assert manager.running_task() is None
    assert not list(manager.runs.glob("*/meta.json"))
    # A valid effort: the --patch overlay is copied into the run dir with the value replaced.
    task_id = manager.start(str(repo), "edit things", effort="low")["task_id"]
    assert wait(manager, task_id)["status"] == "done"
    task_overlay = manager.runs / task_id / "overlay.yml"
    text = task_overlay.read_text()
    assert "reasoningEffort: low" in text
    assert "reasoningEfforts:" in text  # the rest of the overlay is copied unchanged
    meta = json.loads((manager.runs / task_id / "meta.json").read_text())
    assert meta["effort"] == "low"
    assert meta["command"][meta["command"].index("--patch") + 1] == str(task_overlay)
    assert "reasoningEffort: high" in overlay.read_text()  # the base overlay is untouched
    # resume honours effort the same way
    new_id = manager.resume(task_id, "continue", [], effort="off")["task_id"]
    assert wait(manager, new_id)["status"] == "done"
    assert "reasoningEffort: off" in (manager.runs / new_id / "overlay.yml").read_text()
    new_meta = json.loads((manager.runs / new_id / "meta.json").read_text())
    assert new_meta["effort"] == "off"


def test_effort_refused_without_patch_overlay(setup):
    manager, repo = setup  # no --patch in the command
    with pytest.raises(TaskError, match="--patch"):
        manager.start(str(repo), "x", effort="low")


@pytest.fixture()
def server_tools(monkeypatch):
    """The server module with CONFIG_PATH under test control; the real config is restored after."""
    import server
    original = server.CONFIG_PATH
    yield server
    monkeypatch.setattr(server, "CONFIG_PATH", original)
    server.reload_config()


def _server_config(tmp_path, repo, fake, tablero_section=""):
    path = tmp_path / "server_config.toml"
    path.write_text(
        f'allowed_repos = ["{repo}"]\nread_only_repos = []\n'
        'basalt_url = "http://127.0.0.1:1"\nreport_cap_chars = 3000\ntask_timeout_min = 5\n'
        f'[dsh]\ncommand = ["{sys.executable}", "{fake}"]\n'
        + tablero_section
    )
    return path


def test_wait_s_returns_final_payload_for_a_fast_task(setup, tmp_path, monkeypatch, server_tools):
    server = server_tools
    manager, repo = setup
    fake = tmp_path / "fake_dsh.py"
    monkeypatch.setattr(server, "CONFIG_PATH", _server_config(tmp_path, repo, fake))
    monkeypatch.setattr(server, "TASKS", manager)
    out = getattr(server.task_start, "fn", server.task_start)(repo=str(repo), prompt="quick", wait_s=3)
    assert out["status"] == "done"
    assert out.get("final_text") == "All done."
    assert "task_id" in out


def test_wait_s_returns_start_payload_for_a_slow_task(setup, tmp_path, monkeypatch, server_tools):
    server = server_tools
    manager, repo = setup
    fake = tmp_path / "fake_dsh.py"
    monkeypatch.setattr(server, "CONFIG_PATH", _server_config(tmp_path, repo, fake))
    monkeypatch.setattr(server, "TASKS", manager)
    # The fake sleeps 60 s on a "sleep" prompt: wait_s expires while it runs.
    out = getattr(server.task_start, "fn", server.task_start)(repo=str(repo), prompt="sleep a bit", wait_s=2)
    assert "task_id" in out and out["status"] == "running"
    assert out.get("reason") == "timeout" and out.get("source") == "manos"
    assert out["elapsed_s"] >= 1.5
    assert manager.stop(out["task_id"])["status"] == "stopped"


def test_estimate_over_budget_starts_with_warning(setup, tmp_path, monkeypatch, server_tools):
    server = server_tools
    manager, repo = setup
    fake = tmp_path / "fake_dsh.py"
    # An unreachable tablero: estimate_for is stubbed, the Pulse thread only fails silently.
    monkeypatch.setattr(server, "CONFIG_PATH",
                        _server_config(tmp_path, repo, fake, '[tablero]\nurl = "http://127.0.0.1:9"\npulse_s = 60\n'))
    monkeypatch.setattr(server, "TASKS", manager)
    monkeypatch.setattr(server, "estimate_for",
                        lambda *args, **kwargs: {"n": 3, "p75": 600, "fits": False, "level": 1})
    out = getattr(server.task_start, "fn", server.task_start)(repo=str(repo), prompt="do it", available_min=0.1)
    assert "task_id" in out and out.get("started") is not False  # it starts, no refusal
    assert "exceeds" in out["warning"]
    assert out["estimate"] == {"n": 3, "p75": 600, "fits": False, "level": 1}
    assert wait(manager, out["task_id"])["status"] == "done"


def test_benign_denials_skipped_while_real_ones_kept(tmp_path, monkeypatch):
    fake_home = tmp_path / "home"
    (fake_home / "work").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_home))
    info = _fake_transcript(tmp_path, [
        {"type": "session", "sessionId": "session-benign"},
        {"type": "tool_call", "callId": "b1", "tool": "bash", "input": {"command": "git fetch origin"}},
        {"type": "tool_result", "callId": "b1", "status": "completed", "error": None,
         "result": "[stderr]\nbwrap: unable to get credential storage lock: Permission denied\n[exit code: 1]"},
        {"type": "tool_call", "callId": "b2", "tool": "bash", "input": {"command": "cd ~/work && touch a.txt"}},
        {"type": "tool_result", "callId": "b2", "status": "completed", "error": None,
         "result": "[stderr]\ntouch: cannot touch 'a.txt': Permission denied\n[exit code: 1]"},
    ])
    benign = ["unable to get credential storage lock"]
    denials = permission_denials(info, benign=benign)
    assert len(denials) == 1  # the credential-lock noise is gone, the real wall stays
    assert denials[0]["command"] == "cd ~/work && touch a.txt"
    assert denials[0]["path"] == str(fake_home / "work" / "a.txt")
    assert len(permission_denials(info)) == 2  # without the list, both are reported


def test_denial_error_is_signature_lines_with_context(tmp_path):
    info = _fake_transcript(tmp_path, [
        {"type": "session", "sessionId": "session-snippet"},
        {"type": "tool_call", "callId": "s1", "tool": "bash", "input": {"command": "echo hi && touch /x/y.txt"}},
        {"type": "tool_result", "callId": "s1", "status": "completed", "error": None,
         "result": "line before\nsome noise\nbash: cannot create /x/y.txt: Permission denied\n[exit code: 1]\ntrailing noise\nmore noise"},
    ])
    denial = permission_denials(info)[0]
    assert "Permission denied" in denial["error"]
    assert "some noise" in denial["error"]  # one line of context before
    assert "[exit code: 1]" in denial["error"]  # one line of context after
    assert "line before" not in denial["error"]  # two lines before are out
    assert "more noise" not in denial["error"]  # two lines after are out


def test_journal_appends_one_entry_for_a_finished_task(setup, tmp_path):
    manager, repo = setup
    journal = tmp_path / "journal.md"
    task_id = manager.start(str(repo), "Today is 2026-12-10.\n\nedit things")["task_id"]
    wait(manager, task_id)
    text = journal.read_text()
    assert text.startswith("# manos task log")  # one-line header created when missing
    assert text.count(f"### {task_id}") == 1
    assert f"### {task_id} — done —" in text
    assert "- repo: repo · effort: default · resumed_from: — · grants: —" in text
    assert "- asked: edit things" in text  # the "Today is ..." line is skipped
    assert "  - false " in text  # the bash call is listed, indented
    assert "- result: All done." in text
    assert "- permission_denials: 0" in text


def test_journal_asked_prefers_task_line(setup, tmp_path):
    manager, repo = setup
    task_id = manager.start(str(repo), "Today is 2026-12-10.\nBudget: 8 min\nTask: fix the login bug\n")["task_id"]
    wait(manager, task_id)
    text = (tmp_path / "journal.md").read_text()
    assert "- asked: fix the login bug" in text  # the "Task:" line, prefix stripped


def test_journal_asked_fallback_skips_today_and_budget(setup, tmp_path):
    manager, repo = setup
    task_id = manager.start(str(repo), "Today is 2026-12-10.\nBudget: 8 min\n\nfirst real line")["task_id"]
    wait(manager, task_id)
    text = (tmp_path / "journal.md").read_text()
    assert "- asked: first real line" in text  # no "Task:" line: "Budget:" is skipped too


def test_journal_finish_path_twice_writes_one_entry(setup, tmp_path):
    manager, repo = setup
    task_id = manager.start(str(repo), "edit things")["task_id"]
    wait(manager, task_id)
    meta = manager._read_meta(task_id)
    manager._finish(task_id, meta)  # the finish path again, after the watch already finished it
    manager._finish(task_id, meta)
    text = (tmp_path / "journal.md").read_text()
    assert text.count(f"### {task_id}") == 1


def test_journal_error_never_fails_the_task(setup, tmp_path, capsys):
    manager, repo = setup
    blocker = tmp_path / "blocker"
    blocker.write_text("I am a file, not a directory")
    manager.config["journal"] = str(blocker / "manos-log.md")  # unwritable: parent is a file
    task_id = manager.start(str(repo), "edit things")["task_id"]
    status = wait(manager, task_id)
    assert status["status"] == "done"  # the journal error did not fail the task
    deadline = time.time() + 3
    while time.time() < deadline:
        if "journal" in capsys.readouterr().err:
            break
        time.sleep(0.05)
    else:
        raise AssertionError("the journal error was not logged to stderr")


def _wait_for_journal_timing(journal: Path, timeout: float = 5) -> str:
    """Read the journal once it carries a '- timing:' line (the finish path writes it)."""
    deadline = time.time() + timeout
    text = ""
    while time.time() < deadline:
        text = journal.read_text() if journal.exists() else ""
        if "- timing:" in text:
            return text
        time.sleep(0.05)
    raise AssertionError("the journal never got a timing line")


def test_journal_timing_line_from_the_session_log(setup, tmp_path, monkeypatch):
    """The entry carries a timing line built from the task's own dsh session log:
    active 6.5 s (one turn), model 3 s, tools 2 s, 1 step."""
    manager, repo = setup
    import sessions as sessions_mod
    sessions_dir = tmp_path / "dsh-sessions"
    fake_session = sessions_dir / "--tmp-test--" / "session-fake"
    fake_session.mkdir(parents=True)
    t0 = 1700000000000
    events = [
        {"type": "session", "version": 4, "id": "session-fake", "createdAt": t0,
         "cwd": "/tmp/test", "agentPreset": "standard-light"},
        {"type": "turn/start", "seq": 1, "time": t0 + 50000, "data": {"turn": 1}},
        {"type": "step/start", "seq": 2, "time": t0 + 50000, "data": {"turn": 1, "step": 1}},
        {"type": "assistant/message", "seq": 3, "time": t0 + 53000,
         "data": {"turn": 1, "step": 1,
                  "message": {"role": "assistant",
                              "content": [{"type": "text", "text": "All done."}]}}},
        {"type": "tool/call", "seq": 4, "time": t0 + 53500,
         "data": {"turn": 1, "step": 1, "callId": "c1", "name": "bash", "arguments": "{}"}},
        {"type": "tool/result", "seq": 5, "time": t0 + 55500,
         "data": {"turn": 1, "step": 1, "toolCallId": "c1"}},
        {"type": "step/end", "seq": 6, "time": t0 + 56000, "data": {"turn": 1, "step": 1}},
        {"type": "turn/end", "seq": 7, "time": t0 + 56500, "data": {"turn": 1}},
    ]
    (fake_session / "session.v4.jsonl").write_text(
        "\n".join(json.dumps(event) for event in events) + "\n")
    monkeypatch.setattr(sessions_mod, "SESSIONS_DIR", sessions_dir)
    task_id = manager.start(str(repo), "edit things")["task_id"]
    wait(manager, task_id)
    text = _wait_for_journal_timing(tmp_path / "journal.md")
    assert "- timing: active 6.5 s · model 3 s · tools 2 s · steps 1" in text


def test_journal_timing_unavailable_when_the_session_log_is_missing(setup, tmp_path,
                                                                   monkeypatch, capsys):
    """A missing session log must not fail the task: the journal gets '- timing:
    unavailable' and the reason goes to stderr."""
    manager, repo = setup
    import sessions as sessions_mod
    empty = tmp_path / "empty-sessions"
    empty.mkdir()
    monkeypatch.setattr(sessions_mod, "SESSIONS_DIR", empty)
    task_id = manager.start(str(repo), "edit things")["task_id"]
    status = wait(manager, task_id)
    assert status["status"] == "done"  # the timing failure did not fail the task
    text = _wait_for_journal_timing(tmp_path / "journal.md")
    assert "- timing: unavailable" in text
    assert "journal timing" in capsys.readouterr().err  # the reason went to stderr


# --- 2026-12-17: denials must come from calls that FAILED, not from content a tool returned ---

def test_read_of_source_that_mentions_eacces_is_not_a_denial(tmp_path):
    # Real false positive: reading spawn-runner.ts (it contains EACCES) was reported as ~30 denials.
    info = _fake_transcript(tmp_path, [
        {"type": "session", "sessionId": "session-fp1"},
        {"type": "tool_call", "callId": "r1", "tool": "read",
         "input": {"file_path": "/home/jkzero/deepseek-harness/packages/subprocess/subprocess-local/src/spawn-runner.ts"}},
        {"type": "tool_result", "callId": "r1", "status": "completed", "error": None,
         "result": "70\tconst NODE_SPAWN_DETAIL_CODES = new Set(['EACCES', 'ENOENT'])\n"
                   "164\t      if (code === 'EACCES') { /home/jkzero/x/y.ts }"},
    ])
    assert permission_denials(info) == []


def test_bash_exit_zero_printing_eacces_json_is_not_a_denial(tmp_path):
    # Real false positive: node -e printing oracle.json, which quotes "spawn probe EACCES".
    info = _fake_transcript(tmp_path, [
        {"type": "session", "sessionId": "session-fp2"},
        {"type": "tool_call", "callId": "b1", "tool": "bash",
         "input": {"command": "cd /home/jkzero/dsh-rs && node -e 'print oracle'"}},
        {"type": "tool_result", "callId": "b1", "status": "completed", "error": None,
         "result": '=== eacces-only exit=127 consumed=true\n'
                   'startupErrorRaw: "{\\"message\\":\\"spawn probe EACCES\\",\\"path\\":\\"/home/jkzero/dsh-rs/probe\\"}"\n'
                   '[exit code: 0]'},
    ])
    assert permission_denials(info) == []


def test_bash_exit_zero_with_real_error_line_before_a_pipe_is_a_denial(tmp_path):
    target = tmp_path / "out" / "f.txt"
    (tmp_path / "out").mkdir()
    info = _fake_transcript(tmp_path, [
        {"type": "session", "sessionId": "session-pipe"},
        {"type": "tool_call", "callId": "b1", "tool": "bash", "input": {"command": f"touch {target} 2>&1 | tail -1"}},
        {"type": "tool_result", "callId": "b1", "status": "completed", "error": None,
         "result": f"touch: cannot touch '{target}': Permission denied\n[exit code: 0]"},
    ])
    denials = permission_denials(info)
    assert len(denials) == 1 and denials[0]["path"] == str(target)


def test_edit_denied_by_sandbox_takes_the_path_from_its_input(tmp_path):
    # Real shape: edit outside the workspace -> FS_SANDBOX_DENIED with no path in the text.
    target_dir = tmp_path / "plugin" / "lib"
    target_dir.mkdir(parents=True)
    target = target_dir / "wasm-judge.js"
    info = _fake_transcript(tmp_path, [
        {"type": "session", "sessionId": "session-edit"},
        {"type": "tool_call", "callId": "e1", "tool": "edit",
         "input": {"file_path": str(target), "old_string": "a", "new_string": "b"}},
        {"type": "tool_result", "callId": "e1", "status": "error",
         "error": "{\"name\": \"FsError\", \"code\": \"FS_SANDBOX_DENIED\"}\nError: [sandbox: file access denied under workspace-write mode]",
         "result": None},
    ])
    denials = permission_denials(info)
    assert len(denials) == 1
    assert denials[0]["path"] == str(target)
    assert denials[0]["suggested_grant"] == str(target_dir)


def test_compact_denials_keeps_count_and_first_three():
    from tasks import compact_denials
    full = [{"tool": "bash", "path": f"/p{i}", "suggested_grant": "/", "command": "c" * 300, "error": "e" * 400}
            for i in range(7)]
    short = compact_denials(full)
    assert short["permission_denials_total"] == 7
    assert len(short["permission_denials"]) == 3
    assert "command" not in short["permission_denials"][0]
    assert len(short["permission_denials"][0]["error"]) < 160


# --- 2026-12-17: grants at start, per-repo default grants, auto-continue on max-tokens ---

def test_start_with_grant_dirs_and_per_repo_defaults(setup, tmp_path, monkeypatch):
    manager, repo = setup
    fake_home = tmp_path / "fakehome"
    (fake_home / ".cargo").mkdir(parents=True)
    (fake_home / "extra").mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    manager.config["dsh"]["command"] = [sys.executable, str(tmp_path / "fake_dsh.py"), "-"]
    manager.config["grants"] = {"per_repo": {str(repo): ["~/.cargo"]}}
    started = manager.start(str(repo), "hello", grant_dirs=[str(fake_home / "extra")])
    meta = json.loads((manager.runs / started["task_id"] / "meta.json").read_text())
    add_dirs = [meta["command"][i + 1] for i, arg in enumerate(meta["command"]) if arg == "--add-dir"]
    assert add_dirs == [str((fake_home / "extra").resolve()), str((fake_home / ".cargo").resolve())]
    assert meta["command"].index("--add-dir") < meta["command"].index("-")
    assert started["grants"] == add_dirs and "resumed_from" not in meta
    assert wait(manager, started["task_id"])["status"] == "done"


def test_start_refuses_a_denied_grant(setup, tmp_path, monkeypatch):
    manager, repo = setup
    fake_home = tmp_path / "fakehome"
    (fake_home / ".ssh").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_home))
    with pytest.raises(TaskError, match="denied path"):
        manager.start(str(repo), "x", grant_dirs=["~/.ssh"])


MAXTOK_DSH = r'''
import json, sys
prompt = sys.stdin.read()
def emit(**event): print(json.dumps(event), flush=True)
emit(type="session", sessionId="session-mt", cwd=".")
if "output-token limit" in prompt:
    emit(type="final", sessionId="session-mt", reason={"kind": "completed"}, text="finished after continue")
else:
    emit(type="text", text="STEP 2/10")
    emit(type="final", sessionId="session-mt", reason={"kind": "max-tokens"}, text="STEP 2/10")
'''


def test_max_tokens_task_is_continued_automatically_and_followed(setup, tmp_path):
    manager, repo = setup
    fake = tmp_path / "maxtok_dsh.py"
    fake.write_text(MAXTOK_DSH)
    manager.config["dsh"]["command"] = [sys.executable, str(fake), "-"]
    first = manager.start(str(repo), "write a big crate")["task_id"]
    deadline = time.time() + 20
    while time.time() < deadline:
        meta = json.loads((manager.runs / first / "meta.json").read_text())
        if meta.get("continued_as"):
            break
        time.sleep(0.1)
    second = meta["continued_as"]
    status = wait(manager, first)  # asked with the OLD id: follows the chain
    assert status["status"] == "done" and status["task_id"] == second
    assert status["continued_from"] == first and status["final_reason"] == "completed"
    new_meta = json.loads((manager.runs / second / "meta.json").read_text())
    assert new_meta["continued_from"] == first and new_meta["auto_continue_count"] == 1
    assert new_meta["command"][new_meta["command"].index("--session-id") + 1] == "session-mt"
    assert "output-token limit" in (manager.runs / second / "prompt.txt").read_text()
    final = manager.final(first)
    assert final["final_text"] == "finished after continue" and final["final_reason"] == "completed"


def test_auto_continue_stops_at_the_limit(setup, tmp_path):
    manager, repo = setup
    fake = tmp_path / "always_maxtok.py"
    fake.write_text(MAXTOK_DSH.replace('if "output-token limit" in prompt:', 'if False:'))
    manager.config["dsh"]["command"] = [sys.executable, str(fake), "-"]
    manager.config["auto_continue_max"] = 1
    first = manager.start(str(repo), "big")["task_id"]
    deadline = time.time() + 20
    while time.time() < deadline:
        last = manager.latest(first)
        if last != first and manager.status(last)["status"] != "running":
            break
        time.sleep(0.1)
    last = manager.latest(first)
    assert last != first
    assert manager.status(first)["status"] == "failed"
    assert manager.status(first)["final_reason"] == "max-tokens"
    assert not json.loads((manager.runs / last / "meta.json").read_text()).get("continued_as")


def test_auto_continue_can_be_disabled(setup, tmp_path):
    manager, repo = setup
    fake = tmp_path / "maxtok_dsh.py"
    fake.write_text(MAXTOK_DSH)
    manager.config["dsh"]["command"] = [sys.executable, str(fake), "-"]
    manager.config["auto_continue_max"] = 0
    first = manager.start(str(repo), "big")["task_id"]
    status = wait(manager, first)
    time.sleep(0.5)
    assert status["status"] == "failed" and status["final_reason"] == "max-tokens"
    assert manager.latest(first) == first
