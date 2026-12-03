"""Emit claude-code hook events to tablero.

Stdlib only; runs as a plain script via the claude-code hooks in settings.json.
Reads the hook JSON on stdin, keeps per-session state under TABLERO_STATE, and
POSTs "start"/"progress"/"end" events to TABLERO_URL + /events.
"""

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib import request

_STEP_RE = re.compile(r"STEP\s+(?:\d+|k)\s*/\s*(\d+)")

DEFAULT_URL = "http://127.0.0.1:8097"
DEFAULT_STATE = Path.home() / ".local/share/tablero/claude-code"


def real_post(url, event):
    """POST the event as JSON to url/events; swallow all errors."""
    try:
        data = json.dumps(event).encode("utf-8")
        req = request.Request(
            url.rstrip("/") + "/events",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with request.urlopen(req, timeout=0.5):
            return True
    except Exception:
        return False


def _repo(cwd):
    try:
        out = subprocess.check_output(
            ["git", "-C", cwd, "rev-parse", "--show-toplevel"],
            stderr=subprocess.DEVNULL,
            timeout=1,
        )
        top = out.decode("utf-8", "replace").strip()
        if top:
            return Path(top).name
    except Exception:
        pass
    return Path(cwd).name if cwd else ""


def _load_state(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    return {}


def _save_state(path, state):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(state, f)
    except Exception:
        pass


def _steps_total(prompt):
    if not isinstance(prompt, str):
        return None
    matches = _STEP_RE.findall(prompt)
    if not matches:
        return None
    return max(int(n) for n in matches)


def _emit(post, url, state_path, state, kind, turn, task_id_base, fields):
    seq = int(state.get("seq", 0)) + 1
    state["seq"] = seq
    event = {
        "v": 1,
        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "claude-code",
        "task_id": f"{task_id_base}-{turn}",
        "seq": seq,
        "kind": kind,
    }
    event.update(fields)
    try:
        post(url, event)
    except Exception:
        pass
    _save_state(state_path, state)
    return event


def run(stdin_text, env, post):
    try:
        data = json.loads(stdin_text)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    hook = data.get("hook_event_name")
    session_id = data.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        return None
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else ""

    state_dir = Path(env.get("TABLERO_STATE") or DEFAULT_STATE)
    state_path = state_dir / f"{session_id}.json"
    state = _load_state(state_path)
    url = env.get("TABLERO_URL") or DEFAULT_URL
    base = session_id[:8]

    if hook == "UserPromptSubmit":
        turn = int(state.get("turn", 0)) + 1
        state["turn"] = turn
        state["tool_calls"] = 0
        prompt = data.get("prompt")
        _emit(post, url, state_path, state, "start", turn, base, {
            "repo": _repo(cwd),
            "read_only": False,
            "steps_total": _steps_total(prompt),
            "prompt_chars": len(prompt) if isinstance(prompt, str) else 0,
        })
    elif hook == "PostToolUse":
        if state:
            turn = int(state.get("turn", 1))
            tool_calls = int(state.get("tool_calls", 0)) + 1
        else:
            turn = 1
            tool_calls = 1
        state["turn"] = turn
        state["tool_calls"] = tool_calls
        _emit(post, url, state_path, state, "progress", turn, base, {
            "tool_calls": tool_calls,
            "last_tool": data.get("tool_name"),
        })
    elif hook == "Stop":
        if state:
            turn = int(state.get("turn", 1))
            tool_calls = int(state.get("tool_calls", 0))
        else:
            turn = 1
            tool_calls = 0
        state["turn"] = turn
        state["tool_calls"] = tool_calls
        _emit(post, url, state_path, state, "end", turn, base, {
            "status": "done",
            "tool_calls": tool_calls,
        })
    return None


def main():
    try:
        run(sys.stdin.read(), os.environ, real_post)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
