"""Install claude-code hooks + statusLine into ~/.claude/settings.json.

Stdlib only. Run explicitly; never against the real settings by accident.
"""

import json
import sys
from datetime import datetime
from pathlib import Path

COMMAND = "/home/jkzero/local-llm-lab/manos/.venv/bin/python3 /home/jkzero/local-llm-lab/tablero/claude_code/emit.py"
STATUS_LINE = "cd /home/jkzero/local-llm-lab && manos/.venv/bin/python3 -m tablero.cli line"
HOOK_EVENTS = ("UserPromptSubmit", "PostToolUse", "Stop")


def _backup_name(path):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return path.with_name(f"{path.name}.bak-tablero-{stamp}")


def _has_command(entries, command):
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        for hook in entry.get("hooks") or []:
            if isinstance(hook, dict) and hook.get("command") == command:
                return True
    return False


def main(settings_path=None):
    path = Path(settings_path) if settings_path else Path.home() / ".claude" / "settings.json"

    raw = None
    try:
        raw = path.read_text(encoding="utf-8")
    except Exception:
        raw = None

    backup = _backup_name(path)
    backup.write_text(raw if raw is not None else "{}", encoding="utf-8")

    settings = {}
    if raw:
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                settings = obj
        except Exception:
            settings = {}

    added = []
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
        settings["hooks"] = hooks

    for event in HOOK_EVENTS:
        entries = hooks.get(event)
        if not isinstance(entries, list):
            entries = []
            hooks[event] = entries
        if _has_command(entries, COMMAND):
            continue
        entry = {"hooks": [{"type": "command", "command": COMMAND, "timeout": 5}]}
        if event == "PostToolUse":
            entry = {"matcher": "*", "hooks": entry["hooks"]}
        entries.append(entry)
        added.append(event)

    status_line_added = False
    if settings.get("statusLine"):
        print("statusLine already set; not changed")
    else:
        settings["statusLine"] = {"type": "command", "command": STATUS_LINE}
        status_line_added = True

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")

    if added:
        print("added hooks: " + ", ".join(added))
    else:
        print("added hooks: none")
    if status_line_added:
        print("statusLine set")
    print(f"backup: {backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
