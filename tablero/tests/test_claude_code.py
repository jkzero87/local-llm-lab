import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tablero.claude_code import emit, install  # noqa: E402


def _env(tmp_path):
    return {
        "TABLERO_URL": "http://127.0.0.1:8097",
        "TABLERO_STATE": str(tmp_path / "state"),
    }


def _events():
    return []


def _post(log, url, event):
    log.append(event)
    return True


def _make_repo(tmp_path, name="proj"):
    repo = tmp_path / name
    repo.mkdir()
    subprocess.check_call(["git", "init", "-q", str(repo)])
    return repo


SESSION = "abcdef1234567890"


def _hook(tmp_path, kind, prompt=None, tool_name=None, cwd=None):
    env = _env(tmp_path)
    body = {"hook_event_name": kind, "session_id": SESSION}
    if cwd is not None:
        body["cwd"] = str(cwd)
    if prompt is not None:
        body["prompt"] = prompt
    if tool_name is not None:
        body["tool_name"] = tool_name
    return env, json.dumps(body)


def test_a_user_prompt_submit_start(tmp_path):
    repo = _make_repo(tmp_path)
    env = _env(tmp_path)
    stdin = json.dumps({"hook_event_name": "UserPromptSubmit",
                        "session_id": SESSION,
                        "cwd": str(repo),
                        "prompt": "notes STEP k/3 then STEP 2/3"})
    log = _events()
    emit.run(stdin, env, lambda u, e: _post(log, u, e))
    assert len(log) == 1
    ev = log[0]
    assert ev["kind"] == "start"
    assert ev["task_id"] == SESSION[:8] + "-1"
    assert ev["steps_total"] == 3
    assert ev["repo"] == "proj"
    assert ev["seq"] == 1
    assert ev["source"] == "claude-code"
    assert ev["read_only"] is False
    assert ev["v"] == 1
    assert "ts" in ev


def test_b_post_tool_use_progress_and_stop_end(tmp_path):
    repo = _make_repo(tmp_path)
    env, stdin = _hook(tmp_path, "UserPromptSubmit",
                       prompt="STEP k/3", cwd=repo)
    log = _events()
    emit.run(stdin, env, lambda u, e: _post(log, u, e))

    for tool in ("Bash", "Read"):
        env2, stdin2 = _hook(tmp_path, "PostToolUse", tool_name=tool, cwd=repo)
        emit.run(stdin2, env2, lambda u, e: _post(log, u, e))

    assert len(log) == 3
    assert log[1]["kind"] == "progress"
    assert log[1]["tool_calls"] == 1
    assert log[1]["last_tool"] == "Bash"
    assert log[1]["seq"] == 2
    assert log[2]["kind"] == "progress"
    assert log[2]["tool_calls"] == 2
    assert log[2]["last_tool"] == "Read"
    assert log[2]["seq"] == 3

    env3, stdin3 = _hook(tmp_path, "Stop", cwd=repo)
    emit.run(stdin3, env3, lambda u, e: _post(log, u, e))
    assert len(log) == 4
    assert log[3]["kind"] == "end"
    assert log[3]["status"] == "done"
    assert log[3]["tool_calls"] == 2
    assert log[3]["seq"] == 4


def test_d_second_turn(tmp_path):
    repo = _make_repo(tmp_path)
    env, stdin = _hook(tmp_path, "UserPromptSubmit",
                       prompt="STEP k/3", cwd=repo)
    log = _events()
    emit.run(stdin, env, lambda u, e: _post(log, u, e))

    env2, stdin2 = _hook(tmp_path, "UserPromptSubmit",
                         prompt="STEP k/1", cwd=repo)
    emit.run(stdin2, env2, lambda u, e: _post(log, u, e))
    assert len(log) == 2
    assert log[1]["kind"] == "start"
    assert log[1]["task_id"].endswith("-2")
    assert log[1]["seq"] == 2

    env3, stdin3 = _hook(tmp_path, "PostToolUse", tool_name="Bash", cwd=repo)
    emit.run(stdin3, env3, lambda u, e: _post(log, u, e))
    assert len(log) == 3
    assert log[2]["tool_calls"] == 1
    assert log[2]["seq"] == 3
    assert log[2]["task_id"].endswith("-2")


def test_e_invalid_stdin_no_event(tmp_path):
    env = _env(tmp_path)
    log = _events()
    emit.run("not json", env, lambda u, e: _post(log, u, e))
    assert log == []


def test_f_real_post_failure_quick(tmp_path):
    start = time.time()
    emit.real_post("http://127.0.0.1:9", {"v": 1, "kind": "start"})
    assert time.time() - start < 2.0


def test_g_install_empty_file(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("")
    install.main(str(path))
    data = json.loads(path.read_text())
    hooks = data["hooks"]
    assert "UserPromptSubmit" in hooks and "PostToolUse" in hooks and "Stop" in hooks
    commands = [h["command"] for ev in ("UserPromptSubmit", "PostToolUse", "Stop")
                for e in hooks[ev] for h in e["hooks"]]
    assert commands == [install.COMMAND] * 3
    post_tool = hooks["PostToolUse"][-1]
    assert post_tool["matcher"] == "*"
    assert "matcher" not in hooks["UserPromptSubmit"][-1]
    assert data["statusLine"]["type"] == "command"
    assert data["statusLine"]["command"].endswith("tablero.cli line")
    backups = list(tmp_path.glob("settings.json.bak-tablero-*"))
    assert len(backups) == 1


def test_h_install_twice_no_duplicates(tmp_path):
    path = tmp_path / "settings.json"
    install.main(str(path))
    first = json.loads(path.read_text())
    install.main(str(path))
    second = json.loads(path.read_text())
    for ev in ("UserPromptSubmit", "PostToolUse", "Stop"):
        assert len(second["hooks"][ev]) == len(first["hooks"][ev]) == 1


def test_i_existing_hooks_and_statusline_preserved(tmp_path):
    path = tmp_path / "settings.json"
    original = {
        "hooks": {
            "PostToolUse": [
                {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
            ]
        },
        "statusLine": {"type": "command", "command": "my-statusline"},
        "other": {"keep": "me"},
    }
    path.write_text(json.dumps(original))
    install.main(str(path))
    data = json.loads(path.read_text())
    assert data["other"] == {"keep": "me"}
    assert data["statusLine"] == original["statusLine"]
    entries = data["hooks"]["PostToolUse"]
    assert entries[0] == original["hooks"]["PostToolUse"][0]
    assert len(entries) == 2
    commands = [h["command"] for e in entries for h in e["hooks"]]
    assert "echo hi" in commands
    assert install.COMMAND in commands


def test_user_prompt_submit_with_prompt_sets_prompt_chars(tmp_path):
    env, stdin = _hook(tmp_path, "UserPromptSubmit", prompt="hola mundo")
    log = _events()
    emit.run(stdin, env, lambda u, e: _post(log, u, e))
    assert len(log) == 1
    assert log[0]["kind"] == "start"
    assert log[0]["prompt_chars"] == 10


def test_user_prompt_submit_without_prompt_gives_zero(tmp_path):
    env, stdin = _hook(tmp_path, "UserPromptSubmit")
    log = _events()
    emit.run(stdin, env, lambda u, e: _post(log, u, e))
    assert len(log) == 1
    assert log[0]["prompt_chars"] == 0
