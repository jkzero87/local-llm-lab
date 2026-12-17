"""Background dsh headless tasks for manos.

One task runs at a time. Each task gets `runs/<task_id>/` with prompt.txt,
transcript.jsonl (the `dsh --json` event stream), stderr.txt, report.txt and
meta.json. The dsh process runs in its own process group so `stop` can kill the
whole tree, and it survives a restart of the MCP server; a later server reads
the state back from meta.json and the transcript.

A repo in `read_only_repos` runs with dsh's read-only permission preset, and
manos itself writes nothing there: no snapshot (`git stash create`) and no
index refresh (GIT_OPTIONAL_LOCKS=0). The report shows what the task actually did:
the commits it made, the files those commits changed and the uncommitted changes
at the end of the task.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Sequence
from pathlib import Path

from checker import CheckRejected, resolve_repo
import sessions
from tablero_emit import Pulse, prompt_steps

EXIT_MARKER = re.compile(r"\[exit code: (-?\d+)\]")

# Signatures of sandbox permission denials, seen in dsh --json transcripts and plain stderr.
DENIAL_SIGNATURES = (
    "Permission denied",
    "EACCES",
    "EPERM",
    "Operation not permitted",
    "Read-only file system",
    "[sandbox: file access denied",
)
# Absolute paths a denial text mentions: /home/... or ~/...
GRANT_PATH_RE = re.compile(r"(?:~|/home)/[A-Za-z0-9._/-]+")
# Relative paths a denial text mentions, inside quotes: '.git/FETCH_HEAD', 'some/file.txt', 'a.txt'.
RELATIVE_PATH_RE = re.compile(r"['\"`]([A-Za-z0-9._~/-]+)['\"`]")
# Where the denied command ran: the dir after "git -C <dir>", or a leading "cd <dir> &&"/";".
GIT_C_DIR_RE = re.compile(r"\bgit\s+-C\s+(?:'([^']+)'|\"([^\"]+)\"|(\S+))")
CD_DIR_RE = re.compile(r"^\s*cd\s+(?:'([^']+)'|\"([^\"]+)\"|(\S+))\s*(?:&&|;|$)")

# Default [grants].deny list when config.toml has no [grants] section.
DEFAULT_GRANT_DENY = [
    "~", "~/.ssh", "~/.gnupg", "~/.config/Claude", "~/.config/claude-desktop",
    "~/.dsh", "~/.local/share/keyrings", "/",
]

# Automatic task journal: one markdown entry per finished task, appended by manos
# itself (no model call) in _finish. Override with the "journal" config key.
JOURNAL_DEFAULT = Path.home() / "local-llm-lab" / "notes" / "manos-log.md"
JOURNAL_HEADER = "# manos task log — one entry per finished task, written by manos, no model.\n\n"


# Sent by manos itself when a task ends with final reason max-tokens (the model ran out of
# output tokens mid-response). Same pattern as Qwen Code's truncation recovery: keep the
# session, inject a continuation message, a bounded number of times.
AUTO_CONTINUE_PROMPT = (
    "Your last response hit the output-token limit (max-tokens) before it finished. "
    "Continue the same task from your todo list. Work in small steps: one file write of at most "
    "~80 lines or one command per response; do not draft whole files in your reasoning first."
)
AUTO_CONTINUE_DEFAULT = 2


class TaskError(ValueError):
    """A task request that manos refuses."""


def _overlay_efforts(overlay: Path) -> list[str]:
    """The reasoningEfforts keys the overlay's model rows list, read from the file itself.

    The headless profile has no reasoning-effort flag, so a per-task `effort` is served by
    copying the --patch overlay and replacing the agent-default-model value; the valid set
    is whatever the overlay's reasoningEfforts blocks list (never hardcoded here).
    """
    lines = overlay.read_text(errors="replace").splitlines()
    for index, line in enumerate(lines):
        if line.strip().startswith("reasoningEfforts:"):
            base = len(line) - len(line.lstrip())
            efforts: list[str] = []
            for follow in lines[index + 1:]:
                if not follow.strip():
                    continue
                if len(follow) - len(follow.lstrip()) <= base:
                    break
                efforts.append(follow.strip().split(":", 1)[0])
            return efforts
    return []


def _overlay_with_effort(text: str, effort: str) -> str:
    """The overlay text with every agent-default-model `reasoningEffort:` value replaced.

    Only lines of the `- id: agent-default-model` row are touched (exact line match);
    anything else in the file is copied verbatim.
    """
    out: list[str] = []
    in_agent_row = False
    replaced = 0
    for line in text.splitlines():
        if line.startswith("- id: "):
            in_agent_row = line[len("- id: "):].strip() == "agent-default-model"
        if in_agent_row and re.fullmatch(r"\s*reasoningEffort:\s*\S.*", line):
            indent = line[: len(line) - len(line.lstrip())]
            out.append(f"{indent}reasoningEffort: {effort}")
            replaced += 1
            continue
        out.append(line)
    if not replaced:
        raise TaskError("the overlay has no reasoningEffort line in the agent-default-model row")
    return "\n".join(out) + "\n"


def _now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        state = Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0]
    except OSError:
        return True
    return state != "Z"


def _git(repo: Path, *args: str) -> tuple[int, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_PAGER"] = "cat"
    # No opportunistic index refresh: manos must not write into a read-only repo's .git.
    env["GIT_OPTIONAL_LOCKS"] = "0"
    proc = subprocess.run(["git", "--no-pager", *args], cwd=repo, capture_output=True, text=True, env=env, errors="replace")
    return proc.returncode, proc.stdout + (proc.stderr if proc.returncode else "")


def parse_transcript(path: Path) -> dict:
    """Fold the dsh --json event stream into calls, final text and reason."""
    calls: dict[str, dict] = {}
    order: list[str] = []
    info: dict = {"session_id": None, "final_text": None, "final_reason": None, "last_text": None, "errors": []}
    if not path.exists():
        info["calls"] = []
        return info
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = event.get("type")
            if kind == "session":
                info["session_id"] = event.get("sessionId")
            elif kind == "tool_call":
                call_id = event.get("callId") or f"anon-{len(order)}"
                calls[call_id] = {"tool": event.get("tool"), "input": event.get("input"), "status": None, "result": None, "error": None}
                order.append(call_id)
            elif kind == "tool_result":
                call = calls.get(event.get("callId"))
                if call is not None:
                    call["status"] = event.get("status")
                    call["result"] = event.get("result")
                    call["error"] = event.get("error")
            elif kind == "text":
                info["last_text"] = event.get("text")
            elif kind == "final":
                info["final_text"] = event.get("text")
                info["final_reason"] = event.get("reason")
            elif kind == "error":
                info["errors"].append(event.get("message") or json.dumps(event)[:300])
    info["calls"] = [calls[c] for c in order]
    return info


def _clip(text: str, limit: int) -> str:
    text = text.replace("\n", "\\n")
    if len(text) <= limit:
        return text
    return text[:limit] + f"…[TRUNCATED {len(text) - limit}]"


def _section(title: str, body: str, budget: int, tail_share: float = 0.0) -> str:
    """Return the section, cut to `budget` chars with a TRUNCATED marker.

    With tail_share > 0 the room left after the header is split so that that
    share of it is kept at the END of the body (head + tail) and the omitted
    middle is marked, so the conclusion of a long final message survives.
    """
    head = f"## {title}\n"
    if len(head) + len(body) + 2 <= budget:
        return head + body + "\n\n"
    room = max(budget - len(head) - 70, 0)
    omitted = len(body) - room
    if tail_share:
        tail_chars = int(room * tail_share)
        marker = f"\n... [TRUNCATED: {omitted} chars omitted from the middle of {title}]\n"
        return head + body[: room - tail_chars] + marker + (body[-tail_chars:] if tail_chars else "") + "\n\n"
    return head + body[:room] + f"\n... [TRUNCATED: {omitted} more chars of {title}]\n\n"


def _bash_command(call: dict) -> str:
    """The call's bash input as text: input["command"] for the dict form, the string itself."""
    args = call.get("input")
    if isinstance(args, dict):
        command = args.get("command")
        return command if isinstance(command, str) else json.dumps(args, ensure_ascii=False)
    if isinstance(args, str):
        return args
    return "" if args is None else str(args)


def _nearest_existing_parent(path: str) -> str | None:
    """Closest existing ancestor directory of path (path itself need not exist)."""
    parent = os.path.dirname(path)
    while parent and not os.path.isdir(parent):
        parent = os.path.dirname(parent)
    return parent or None


def _command_dir(command: str, repo_dir: str | None) -> tuple[str | None, bool]:
    """Directory a bash command ran in, as (dir, came_from_command).

    Order: the dir after "git -C <dir>" in the command, then the dir of a
    leading "cd <dir> &&"/"cd <dir>;", otherwise the task's repo_dir. ~ is
    expanded with the real HOME. came_from_command tells whether dir was
    taken from the command itself (vs. repo_dir).
    """
    match = GIT_C_DIR_RE.search(command)
    if match:
        return os.path.expanduser(next(g for g in match.groups() if g is not None)), True
    match = CD_DIR_RE.match(command)
    if match:
        return os.path.expanduser(next(g for g in match.groups() if g is not None)), True
    if repo_dir:
        return repo_dir, False
    return None, False


def _relative_paths(text: str) -> list[str]:
    """Quoted path-like tokens in a denial text: '.git/FETCH_HEAD', 'some/file.txt', 'a.txt'.

    A token qualifies when it contains a "/" or ends in an extension-like
    ".suffix"; tokens starting with / or ~ are skipped (GRANT_PATH_RE owns those).
    """
    found = []
    for match in RELATIVE_PATH_RE.finditer(text):
        token = match.group(1).rstrip(".,;:")
        if not token or token.startswith(("/", "~")):
            continue
        if "/" in token or re.search(r"\.[A-Za-z0-9]+$", token):
            found.append(token)
    return found


# A bash result's exit code, as dsh appends it: "[exit code: N]".
EXIT_CODE_RE = re.compile(r"\[exit code: (-?\d+)\]")
# dsh's own sandbox marker: present only when dsh's file sandbox refused the access.
SANDBOX_MARKER = "[sandbox:"
# A system error line ends with the errno text (e.g. "touch: x: Permission denied").
# Used for bash calls that exited 0 (the failing command sat before a pipe).
SYSTEM_ERROR_LINE_RE = re.compile(r"(Permission denied|Operation not permitted|Read-only file system)\s*$")
# File tools whose own input names the target path.
PATH_INPUT_KEYS = ("file_path", "path", "filePath")


def _call_texts(call: dict) -> tuple[str, str]:
    """(error text, result text) of a call, each JSON-dumped when not a string."""
    def text(value) -> str:
        if value is None:
            return ""
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text(call.get("error")), text(call.get("result"))


def _denial_lines(call: dict) -> tuple[list[str], list[int]] | None:
    """The lines of a call that show a REAL access denial, or None when the call was not denied.

    Content a tool merely returned (a file read, grep output, a JSON dump that quotes
    "EACCES") is never a denial: only a call that failed counts.
    - The dsh sandbox marker "[sandbox: ...]" in the error or result: always a denial.
    - Any non-bash tool: only its error text (status not "completed" or an error object).
    - bash: only when it exited non-zero, or (exit 0, a failing command before a pipe)
      on lines that END with a system error string.
    """
    error_text, result_text = _call_texts(call)
    signature = lambda line: any(sig in line for sig in DENIAL_SIGNATURES)  # noqa: E731
    if SANDBOX_MARKER in error_text or SANDBOX_MARKER in result_text:
        lines = (error_text + "\n" + result_text).splitlines()
        hits = [i for i, line in enumerate(lines) if SANDBOX_MARKER in line or signature(line)]
        return lines, hits
    failed = call.get("status") not in (None, "completed") or bool(call.get("error"))
    if call.get("tool") != "bash":
        if not failed:
            return None
        lines = error_text.splitlines()
        hits = [i for i, line in enumerate(lines) if signature(line)]
        return (lines, hits) if hits else None
    codes = [int(code) for code in EXIT_CODE_RE.findall(result_text)]
    exited_nonzero = failed or (bool(codes) and codes[-1] != 0)
    lines = (error_text + "\n" + result_text).splitlines() if error_text else result_text.splitlines()
    test = signature if exited_nonzero else SYSTEM_ERROR_LINE_RE.search
    hits = [i for i, line in enumerate(lines) if test(line)]
    return (lines, hits) if hits else None


def permission_denials(info: dict, repo_dir: str | None = None, benign: Sequence[str] = ()) -> list[dict]:
    """Sandbox permission denials in a parsed transcript, de-duplicated by (path, suggested_grant).

    Only calls that FAILED are read (see _denial_lines): text a tool merely returned,
    such as a source file that mentions EACCES, is never reported. Paths come only
    from the denial lines themselves, plus the input file_path of a file tool:

    - absolute (/home/...) and ~ paths, ~ expanded with the real HOME;
    - RELATIVE quoted paths (e.g. '.git/FETCH_HEAD'), resolved against the directory
      the command ran in: the dir after "git -C <dir>", then a leading
      "cd <dir> &&"/";" in the call input, otherwise repo_dir.

    A call whose ONLY denial lines contain one of the `benign` strings
    (config.toml [grants].benign) is skipped: noise like the credential-storage
    lock is not a wall the task needs a grant for.

    Each entry is {"tool", "path", "suggested_grant", "command", "error"}:
    suggested_grant is the "git -C"/"cd" dir for paths resolved from one,
    otherwise the nearest existing parent directory of the path; command is
    the call's input clipped to 200 chars; error is the denial line(s) with one
    line of context before and after, clipped to 300 chars. A denied call that yields no path at all still gets one entry
    with path and suggested_grant None.
    """
    seen: set[tuple[str | None, str | None]] = set()
    denials: list[dict] = []
    for call in info.get("calls", []):
        denied = _denial_lines(call)
        if not denied:
            continue
        lines, hits = denied
        if benign and all(any(entry in lines[i] for entry in benign) for i in hits):
            continue
        denial_text = "\n".join(lines[i] for i in hits)
        context = sorted({j for i in hits for j in (i - 1, i, i + 1) if 0 <= j < len(lines)})
        snippet = _clip("\n".join(lines[j] for j in context), 300)
        raw_command = _bash_command(call)
        command = _clip(raw_command, 200)
        work_dir, from_command = _command_dir(raw_command, repo_dir) if call.get("tool") == "bash" else (repo_dir, False)
        found: list[tuple[str | None, str | None]] = []
        args = call.get("input")
        if call.get("tool") != "bash" and isinstance(args, dict):
            for key in PATH_INPUT_KEYS:
                value = args.get(key)
                if isinstance(value, str) and value:
                    path = os.path.expanduser(value)
                    if not os.path.isabs(path) and work_dir:
                        path = os.path.join(work_dir, path)
                    found.append((path, _nearest_existing_parent(path)))
                    break
        for match in GRANT_PATH_RE.finditer(denial_text):
            path = os.path.expanduser(match.group(0).rstrip(".,;:"))
            if path:
                found.append((path, _nearest_existing_parent(path)))
        if work_dir:
            for token in _relative_paths(denial_text):
                path = os.path.join(work_dir, token)
                grant = work_dir if from_command else _nearest_existing_parent(path)
                found.append((path, grant))
        if not found:
            found.append((None, None))
        for path, grant in found:
            if (path, grant) in seen:
                continue
            seen.add((path, grant))
            denials.append({"tool": call.get("tool"), "path": path, "suggested_grant": grant,
                            "command": command, "error": snippet})
    return denials


def compact_denials(denials: list[dict], keep: int = 3) -> dict:
    """Short form for status and wait views: the count and the first `keep` entries,
    without the command and with the error clipped; task_final and task_report keep all."""
    short = [{"tool": d["tool"], "path": d["path"], "suggested_grant": d["suggested_grant"],
              "error": _clip(d["error"], 120)} for d in denials[:keep]]
    return {"permission_denials": short, "permission_denials_total": len(denials)}


def call_line(index: int, call: dict) -> str:
    args = call["input"]
    args_text = json.dumps(args, ensure_ascii=False) if not isinstance(args, str) else args
    result = call["result"]
    result_text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    if call["status"] is None:
        outcome = "pending"
    elif call["error"]:
        code = call["error"].get("code") if isinstance(call["error"], dict) else None
        outcome = f"error[{code}]" if code else "error"
    elif call["status"] == "completed":
        outcome = "ok"
    else:
        outcome = str(call["status"])
    match = EXIT_MARKER.search(result_text or "")
    if call["tool"] in ("bash", "pwsh") and call["status"] == "completed":
        outcome += f" exit={match.group(1) if match else 0}"
    return f"{index}. {call['tool']} {_clip(args_text, 200)} -> {outcome} | {_clip(result_text or '', 300)}"



def _fmt_secs(value) -> str:
    """Seconds for the journal timing line: 29.3 -> '29.3', 30.0 -> '30', None -> '?'."""
    if value is None:
        return "?"
    return f"{value:.3f}".rstrip("0").rstrip(".") or "0"


def _timing_line(session_id) -> str:
    """One '- timing: …' journal line from the task's own headless dsh session (the log
    under ~/.local/share/deepseek-harness/sessions/, id in meta.json). Guarded like the
    rest of the journal: a missing or unreadable log gives '- timing: unavailable' with the
    reason on stderr; never raises, so the journal can never fail the task."""
    if not session_id:
        print("manos: journal timing: meta.json has no session_id", file=sys.stderr)
        return "- timing: unavailable"
    try:
        info = sessions.timing(session_id)
    except Exception as error:
        print(f"manos: journal timing for session {session_id} failed: {error}", file=sys.stderr)
        return "- timing: unavailable"
    if info.get("active_s") is None:
        print(f"manos: journal timing for session {session_id}: log has no timed events",
              file=sys.stderr)
        return "- timing: unavailable"
    return ("- timing: active {} s · model {} s · tools {} s · steps {}".format(
        _fmt_secs(info["active_s"]), _fmt_secs(info["model_s"]),
        _fmt_secs(info["tool_s"]), info["steps"]))


def _journal_entry(task_id: str, meta: dict, info: dict, prompt: str, benign: Sequence[str] = ()) -> str:
    """One markdown journal entry: plain text, written by manos itself, no model call."""
    status = meta.get("status") or "?"
    end_ts = meta.get("end_ts") or time.time()
    elapsed = max(end_ts - (meta.get("start_ts") or end_ts), 0.0)
    repo_name = Path(meta.get("repo") or "?").name
    effort = meta.get("effort") or "default"
    resumed = meta.get("resumed_from") or "—"
    grants = meta.get("grants") or []
    grants_text = ", ".join(str(g) for g in grants) if grants else "—"

    asked = "—"
    candidate: str | None = None
    for line in prompt.splitlines():  # a "Task:" line wins, prefix stripped
        line = line.strip()
        if line.startswith("Task:"):
            candidate = line[len("Task:"):].strip()
            break
    if candidate is None:  # otherwise the first real line, skipping the date/budget headers
        for line in prompt.splitlines():
            line = line.strip()
            if line and not line.startswith("Today is") and not line.startswith("Budget:"):
                candidate = line
                break
    if candidate is not None:
        asked = candidate if len(candidate) <= 160 else candidate[:160] + "…"

    commands: list[str] = []
    for call in info.get("calls", []):
        if call.get("tool") == "bash":
            command = " ".join(_bash_command(call).split())
            if command:
                commands.append(command if len(command) <= 120 else command[:120] + "…")
        if len(commands) == 8:
            break
    final_text = info.get("final_text") or info.get("last_text") or ""
    result = " ".join(final_text.split())
    if len(result) > 300:
        result = result[:300] + "…"
    result = result or "(no final text)"

    denials = permission_denials(info, repo_dir=meta.get("repo"), benign=benign)
    paths = sorted({d["path"] for d in denials if d.get("path")})
    denials_text = str(len(denials)) + (f" ({', '.join(paths)})" if paths else "")

    lines = [
        f"### {task_id} — {status} — {elapsed:.0f} s",
        f"- repo: {repo_name} · effort: {effort} · resumed_from: {resumed} · grants: {grants_text}",
        _timing_line(meta.get("session_id")),
        f"- asked: {asked}",
    ]
    if commands:
        lines.append("- commands:")
        lines.extend(f"  - {command}" for command in commands)
    else:
        lines.append("- commands: —")
    lines.append(f"- result: {result}")
    lines.append(f"- permission_denials: {denials_text}")
    return "\n".join(lines) + "\n\n"


class TaskManager:
    def __init__(self, config: dict, manos_dir: Path):
        self.config = config
        self.manos_dir = manos_dir
        self.runs = manos_dir / "runs"
        self.runs.mkdir(exist_ok=True)
        self.procs: dict[str, subprocess.Popen] = {}
        self.lock = threading.RLock()
        self._journaled: set[str] = set()  # task ids already written to the journal, once per task
        # Enforce deadlines and settle tasks a previous server instance left running.
        self.running_task()

    # ----- metadata -------------------------------------------------------
    def _dir(self, task_id: str) -> Path:
        if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}", task_id or ""):
            raise TaskError(f"unknown task_id {task_id!r}")
        path = self.runs / task_id
        if not (path / "meta.json").exists():
            raise TaskError(f"unknown task_id {task_id!r}")
        return path

    def _read_meta(self, task_id: str) -> dict:
        return json.loads((self._dir(task_id) / "meta.json").read_text())

    def _write_meta(self, task_id: str, meta: dict) -> None:
        path = self.runs / task_id / "meta.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
        tmp.replace(path)

    def _deadline(self, meta: dict) -> float:
        fallback = meta["start_ts"] + float(self.config["task_timeout_min"]) * 60
        return float(meta.get("deadline_ts") or fallback)

    def _refresh(self, task_id: str) -> dict:
        """Enforce the stored deadline and settle a task whose process ended unwatched.

        Any server instance calls this on startup and on every status/report,
        so a task outlives neither its deadline nor the server that started it.
        """
        with self.lock:
            meta = self._read_meta(task_id)
            if meta["status"] in ("running", "stopping") and time.time() > self._deadline(meta):
                if _pid_alive(meta.get("pid")):
                    self._kill_group(meta["pid"])
                meta["status"] = "failed"
                meta["end"] = _now_iso()
                meta["end_ts"] = time.time()
                meta["note"] = f"deadline {meta.get('deadline') or 'start + task_timeout_min'} passed; manos killed the process group"
                self._finish(task_id, meta)
                return self._read_meta(task_id)
            if meta["status"] == "running" and task_id not in self.procs and not _pid_alive(meta.get("pid")):
                info = parse_transcript(self.runs / task_id / "transcript.jsonl")
                reason = (info["final_reason"] or {}).get("kind")
                meta["status"] = "done" if reason == "completed" else "failed"
                meta["end"] = meta.get("end") or _now_iso()
                meta["end_ts"] = meta.get("end_ts") or time.time()
                meta["note"] = "process ended while no manos server was watching; exit code unknown"
                self._finish(task_id, meta)
            return meta

    def running_task(self) -> str | None:
        for meta_path in sorted(self.runs.glob("*/meta.json")):
            task_id = meta_path.parent.name
            try:
                if self._refresh(task_id)["status"] == "running":
                    return task_id
            except (TaskError, json.JSONDecodeError):
                continue
        return None

    # ----- lifecycle ------------------------------------------------------
    def _read_only_paths(self) -> set[Path]:
        return {Path(os.path.expanduser(r)).resolve() for r in self.config.get("read_only_repos", [])}

    # ----- grants ---------------------------------------------------------
    def _grant_deny(self) -> list[Path]:
        deny = (self.config.get("grants") or {}).get("deny") or DEFAULT_GRANT_DENY
        return [Path(os.path.expanduser(entry)).resolve() for entry in deny]

    def repo_grants(self, repo_path: Path) -> list[str]:
        """[grants.per_repo] defaults for a repo: dirs every task in that repo may write
        (e.g. ~/.cargo and ~/.rustup for a Rust repo). Keys are repo paths (~ allowed)."""
        per_repo = (self.config.get("grants") or {}).get("per_repo") or {}
        for key, dirs in per_repo.items():
            if Path(os.path.expanduser(key)).resolve() == repo_path:
                return [str(d) for d in dirs]
        return []

    def validate_grants(self, dirs: list[str]) -> list[Path]:
        """Resolve the grant dirs of a task_resume, or raise TaskError with the reason.

        Each dir must be an absolute path (or a ~ path), resolve to an existing
        directory, be inside $HOME without being $HOME itself, and not cover or
        sit inside a [grants].deny entry. The ~ and / entries are compared by
        equality and containment only, since every grant lives under $HOME.
        """
        home = Path.home().resolve()
        root = Path("/").resolve()
        deny = self._grant_deny()
        validated: list[Path] = []
        for entry in dirs:
            if not entry or not (entry.startswith("/") or entry.startswith("~")):
                raise TaskError(f"grant {entry!r}: must be an absolute path or a ~ path")
            path = Path(os.path.expanduser(entry)).resolve()
            if not path.is_dir():
                raise TaskError(f"grant {entry!r}: {path} is not an existing directory")
            if path == home:
                raise TaskError(f"grant {entry!r}: $HOME itself cannot be granted")
            if not path.is_relative_to(home):
                raise TaskError(f"grant {entry!r}: {path} is not inside $HOME ({home})")
            for denied in deny:
                if denied.is_relative_to(path):
                    raise TaskError(f"grant {entry!r}: would cover the denied path {denied}")
                if denied != home and denied != root and path.is_relative_to(denied):
                    raise TaskError(f"grant {entry!r}: {path} is inside the denied path {denied}")
            validated.append(path)
        return validated

    def _command(self, read_only: bool) -> list[str]:
        """The dsh argv; for a read-only repo, `--permission-mode` is switched to the read-only preset."""
        dsh = self.config["dsh"]
        command = [a.replace("{manos_dir}", str(self.manos_dir)) for a in dsh["command"]]
        if read_only:
            if "--permission-mode" not in command[:-1]:
                raise TaskError("read-only repo, but the dsh command has no --permission-mode to override")
            command[command.index("--permission-mode") + 1] = dsh.get("read_only_permission_mode", "read-only")
        return [*dsh.get("wrapper", []), *command]

    def start(self, repo: str, prompt: str, effort: str | None = None, grant_dirs: list[str] | None = None) -> dict:
        """Start a task. grant_dirs (approved by Juan in the chat) plus the repo's
        [grants.per_repo] defaults become --add-dir options for this invocation."""
        try:
            repo_path = resolve_repo(repo, [*self.config["allowed_repos"], *self.config.get("read_only_repos", [])])
        except CheckRejected as error:
            raise TaskError(str(error)) from error
        wanted = [*(grant_dirs or []), *([] if repo_path in self._read_only_paths() else self.repo_grants(repo_path))]
        grants = self.validate_grants(list(dict.fromkeys(wanted)))
        extra_argv: list[str] = []
        for grant in grants:
            extra_argv += ["--add-dir", str(grant)]
        return self._start(repo, prompt, extra_argv=extra_argv or None,
                           grants=[str(g) for g in grants] if grants else None, effort=effort)

    def _start(self, repo: str, prompt: str, extra_argv: list[str] | None = None,
               resumed_from: str | None = None, grants: list[str] | None = None,
               effort: str | None = None) -> dict:
        """Launch one task. extra_argv is inserted before the final "-" of the dsh
        argv (task_resume uses it for --session-id and --add-dir); resumed_from and
        grants are recorded in the meta of a resumed task. effort: when given, the
        --patch overlay is copied to runs/<task_id>/overlay.yml with the
        agent-default-model reasoningEffort value replaced, and that copy is passed
        to this task only; the effort is recorded in the meta."""
        try:
            repo_path = resolve_repo(repo, [*self.config["allowed_repos"], *self.config.get("read_only_repos", [])])
        except CheckRejected as error:
            raise TaskError(str(error)) from error
        read_only = repo_path in self._read_only_paths()
        if not prompt or not prompt.strip():
            raise TaskError("prompt is empty")
        overlay_src: Path | None = None
        if effort is not None:
            command_cfg = list(self.config["dsh"]["command"])
            if "--patch" not in command_cfg:
                raise TaskError("effort needs a --patch overlay in the [dsh] command")
            overlay_src = Path(command_cfg[command_cfg.index("--patch") + 1].replace("{manos_dir}", str(self.manos_dir)))
            if not overlay_src.is_file():
                raise TaskError(f"overlay {overlay_src} not found")
            valid = _overlay_efforts(overlay_src)
            if not valid:
                raise TaskError(f"cannot read a reasoningEfforts list from {overlay_src}")
            if effort not in valid:
                raise TaskError(f"unknown reasoning effort {effort!r}; valid efforts: {', '.join(valid)}")
        wrapper = self.config["dsh"].get("wrapper", [])
        if "--tmpfs" in wrapper and Path("/tmp") in (repo_path, *repo_path.parents):
            raise TaskError(f"repo {repo_path} is under /tmp, which the task wrapper replaces with a private tmpfs")
        with self.lock:
            running = self.running_task()
            if running:
                raise TaskError(f"task {running} is still running; wait for it or call task_stop first")
            task_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
            run_dir = self.runs / task_id
            run_dir.mkdir(parents=True)
            (run_dir / "prompt.txt").write_text(prompt)

            code, head = _git(repo_path, "rev-parse", "HEAD")
            head = head.strip() if code == 0 else None
            _, branch_out = _git(repo_path, "branch", "--show-current")
            start_branch = branch_out.strip() or "(detached)"

            dsh = self.config["dsh"]
            argv = self._command(read_only)
            if effort is not None:
                # Per-task overlay: same file, agent-default-model reasoningEffort replaced.
                task_overlay = run_dir / "overlay.yml"
                task_overlay.write_text(_overlay_with_effort(overlay_src.read_text(), effort))
                argv[argv.index("--patch") + 1] = str(task_overlay)
            if extra_argv:
                # The last argv element is the "-" stdin marker: extra options go before it.
                if argv[-1:] == ["-"]:
                    argv = [*argv[:-1], *extra_argv, "-"]
                else:
                    argv = [*argv, *extra_argv]
            command = argv[len(dsh.get("wrapper", [])):]
            env = dict(os.environ)
            env.update(dsh.get("env", {}))
            if read_only:
                env["BIBLIOTECA_READONLY"] = "1"
            else:
                env.pop("BIBLIOTECA_READONLY", None)
            env["PATH"] = str(Path(command[0]).parent) + os.pathsep + env.get("PATH", "/usr/bin:/bin")
            with (run_dir / "prompt.txt").open("rb") as stdin, \
                    (run_dir / "transcript.jsonl").open("wb") as stdout, \
                    (run_dir / "stderr.txt").open("wb") as stderr:
                proc = subprocess.Popen(argv, cwd=repo_path, stdin=stdin, stdout=stdout, stderr=stderr, env=env, start_new_session=True)
            meta = {
                "task_id": task_id,
                "repo": str(repo_path),
                "read_only": read_only,
                "start": _now_iso(),
                "start_ts": time.time(),
                "end": None,
                "end_ts": None,
                "status": "running",
                "deadline_ts": None,
                "deadline": None,
                "pid": proc.pid,
                "exit_code": None,
                "tool_calls": 0,
                "report_chars": None,
                "session_id": None,
                "start_head": head,
                "start_branch": start_branch,
                "command": argv,
            }
            if resumed_from is not None:
                meta["resumed_from"] = resumed_from
                meta["grants"] = grants or []
            elif grants:
                meta["grants"] = grants
            if effort is not None:
                meta["effort"] = effort
            deadline_ts = meta["start_ts"] + float(self.config["task_timeout_min"]) * 60
            meta["deadline_ts"] = deadline_ts
            meta["deadline"] = dt.datetime.fromtimestamp(deadline_ts).astimezone().isoformat(timespec="seconds")
            self._write_meta(task_id, meta)
            self.procs[task_id] = proc
            threading.Thread(target=self._watch, args=(task_id, proc), daemon=True).start()
            tablero = self.config.get("tablero")
            if tablero and tablero.get("url"):
                pulse = Pulse(url=tablero["url"], task_id=task_id, transcript=run_dir / "transcript.jsonl",
                              repo=repo_path.name, read_only=read_only, model=tablero.get("model"),
                              prompt_chars=len(prompt),
                              steps_total=prompt_steps(prompt),
                              budget_s=float(self.config["task_timeout_min"]) * 60,
                              snapshot=lambda: self.status(task_id),
                              interval=float(tablero.get("pulse_s", 5)))
                threading.Thread(target=pulse.run, name=f"tablero-pulse-{task_id}", daemon=True).start()
        result = {"task_id": task_id, "repo": str(repo_path), "read_only": read_only, "status": "running", "pid": proc.pid}
        if resumed_from is not None:
            result["resumed_from"] = resumed_from
        if grants:
            result["grants"] = grants
        return result

    def resume(self, task_id: str, prompt: str, grant_dirs: list[str], effort: str | None = None) -> dict:
        """Start a finished task again in the same dsh session, with --add-dir grants.

        The old task must not be running and must have a session_id. The new task
        gets a new task_id in the same repo and its meta records resumed_from and
        grants. Grants are per invocation: repeat them on every resume. effort works
        as in start: a per-task copy of the --patch overlay, recorded in the meta.
        """
        meta = self._refresh(task_id)
        if meta["status"] in ("running", "stopping"):
            raise TaskError(f"task {task_id} is still running; wait for it or call task_stop first")
        session_id = meta.get("session_id") or parse_transcript(self.runs / task_id / "transcript.jsonl")["session_id"]
        if not session_id:
            raise TaskError(f"task {task_id} has no session_id; it cannot be resumed")
        repo_path = Path(meta["repo"])
        defaults = [] if meta.get("read_only") else self.repo_grants(repo_path)
        grants = self.validate_grants(list(dict.fromkeys([*grant_dirs, *defaults])))
        extra_argv = ["--session-id", str(session_id)]
        for grant in grants:
            extra_argv += ["--add-dir", str(grant)]
        return self._start(meta["repo"], prompt, extra_argv=extra_argv,
                           resumed_from=task_id, grants=[str(grant) for grant in grants], effort=effort)

    def _watch(self, task_id: str, proc: subprocess.Popen) -> None:
        try:
            proc.wait(timeout=max(self._deadline(self._read_meta(task_id)) - time.time(), 0))
        except subprocess.TimeoutExpired:
            self._refresh(task_id)
            proc.wait()
        info_reason = None
        with self.lock:
            meta = self._read_meta(task_id)
            info = parse_transcript(self.runs / task_id / "transcript.jsonl")
            meta["exit_code"] = proc.returncode
            if meta["status"] not in ("running", "stopping"):
                # The deadline already settled it.
                self.procs.pop(task_id, None)
                self._write_meta(task_id, meta)
                return
            meta["end"] = _now_iso()
            meta["end_ts"] = time.time()
            if meta["status"] == "stopping":
                meta["status"] = "stopped"
            elif proc.returncode == 0 and (info["final_reason"] or {}).get("kind") == "completed":
                meta["status"] = "done"
            else:
                meta["status"] = "failed"
            info_reason = (info["final_reason"] or {}).get("kind")
            if meta["status"] == "failed" and info_reason == "max-tokens" and self._may_continue(meta):
                # Set before the task is settled, so no reader sees "failed" in between.
                meta["auto_continue_pending"] = True
            self.procs.pop(task_id, None)
            self._finish(task_id, meta)
        if meta.get("auto_continue_pending"):
            self._auto_continue(task_id)

    def _may_continue(self, meta: dict) -> bool:
        limit = int(self.config.get("auto_continue_max", AUTO_CONTINUE_DEFAULT))
        return int(meta.get("auto_continue_count", 0)) < limit and not meta.get("continued_as")

    def _auto_continue(self, task_id: str) -> str | None:
        """A task that ended with max-tokens is resumed in the same session with
        AUTO_CONTINUE_PROMPT, up to `auto_continue_max` times per chain (config, default 2,
        0 disables). The old meta gets continued_as, the new one continued_from and the
        chain count; status/final/wait/stop on the old id follow the chain. Never raises."""
        try:
            meta = self._read_meta(task_id)
            count = int(meta.get("auto_continue_count", 0))
            if not self._may_continue(meta):
                return None
            new = self.resume(task_id, AUTO_CONTINUE_PROMPT, list(meta.get("grants") or []), effort=meta.get("effort"))
            new_id = new["task_id"]
            with self.lock:
                old = self._read_meta(task_id)
                old["continued_as"] = new_id
                old.pop("auto_continue_pending", None)
                old["note"] = (old.get("note", "") + f" max-tokens: manos resumed it as {new_id}").strip()
                self._write_meta(task_id, old)
                fresh = self._read_meta(new_id)
                fresh["continued_from"] = task_id
                fresh["auto_continue_count"] = count + 1
                self._write_meta(new_id, fresh)
            return new_id
        except Exception as error:  # a failed auto-continue leaves the task failed, as before
            print(f"manos: auto-continue of {task_id} failed: {error}", file=sys.stderr)
            try:
                with self.lock:
                    old = self._read_meta(task_id)
                    old.pop("auto_continue_pending", None)
                    old["note"] = (old.get("note", "") + f" auto-continue failed: {error}").strip()
                    self._write_meta(task_id, old)
            except Exception:
                pass
            return None

    def latest(self, task_id: str) -> str:
        """Follow continued_as links (auto-continue) to the newest task of the chain."""
        seen = set()
        while task_id not in seen:
            seen.add(task_id)
            nxt = self._read_meta(task_id).get("continued_as")
            if not nxt:
                return task_id
            task_id = nxt
        return task_id

    def _finish(self, task_id: str, meta: dict) -> None:
        info = parse_transcript(self.runs / task_id / "transcript.jsonl")
        meta["tool_calls"] = len(info["calls"])
        meta["session_id"] = info["session_id"]
        self._write_meta(task_id, meta)
        report = self.report(task_id)
        meta = self._read_meta(task_id)
        meta["report_chars"] = len(report)
        self._write_meta(task_id, meta)
        self._journal(task_id, meta, info)

    def _journal(self, task_id: str, meta: dict, info: dict) -> None:
        """Append one journal entry for a finished task. Once per task; never raises:
        a journal error is logged to stderr and the task proceeds."""
        try:
            if task_id in self._journaled:
                return
            entry = _journal_entry(task_id, meta, info,
                                   prompt=(self.runs / task_id / "prompt.txt").read_text(errors="replace"),
                                   benign=self._benign())
            path = Path(self.config.get("journal", str(JOURNAL_DEFAULT))).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            first = not path.exists() or path.stat().st_size == 0
            with path.open("a", encoding="utf-8") as handle:  # single append
                if first:
                    handle.write(JOURNAL_HEADER)
                handle.write(entry)
            self._journaled.add(task_id)
        except Exception as error:
            print(f"manos: journal entry for {task_id} failed: {error}", file=sys.stderr)



    @staticmethod
    def _kill_group(pid: int) -> None:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(pid, sig)
            except ProcessLookupError:
                return
            for _ in range(50):
                if not _pid_alive(pid):
                    return
                time.sleep(0.1)

    def stop(self, task_id: str) -> dict:
        task_id = self.latest(task_id)
        with self.lock:
            meta = self._refresh(task_id)
            if meta["status"] != "running":
                return {"task_id": task_id, "status": meta["status"], "note": "task was not running"}
            meta["status"] = "stopping"
            self._write_meta(task_id, meta)
            proc = self.procs.get(task_id)
        self._kill_group(meta["pid"])
        if proc is not None:
            for _ in range(100):
                if task_id not in self.procs:
                    break
                time.sleep(0.1)
        else:
            with self.lock:
                meta = self._read_meta(task_id)
                meta.update(status="stopped", end=_now_iso(), end_ts=time.time())
                self._finish(task_id, meta)
        return self.status(task_id)

    # ----- views ----------------------------------------------------------
    def _benign(self) -> list[str]:
        """[grants].benign: denial signature lines that are noise, not real walls."""
        grants = self.config.get("grants") or {}
        return [str(entry) for entry in grants.get("benign") or []]

    def status(self, task_id: str, full_denials: bool = False) -> dict:
        asked = task_id
        task_id = self.latest(task_id)
        meta = self._refresh(task_id)
        info = parse_transcript(self.runs / task_id / "transcript.jsonl")
        with self.lock:
            if meta["status"] in ("running", "stopping") and (meta["tool_calls"] != len(info["calls"]) or meta["session_id"] != info["session_id"]):
                meta["tool_calls"] = len(info["calls"])
                meta["session_id"] = info["session_id"]
                self._write_meta(task_id, meta)
        end = meta["end_ts"] or time.time()
        result = {
            "task_id": task_id,
            "repo": meta["repo"],
            "read_only": bool(meta.get("read_only")),
            "status": "running" if meta["status"] == "stopping" or meta.get("auto_continue_pending") else meta["status"],
            "elapsed_s": round(end - meta["start_ts"], 1),
            "tool_calls": len(info["calls"]),
            "last_tool": info["calls"][-1]["tool"] if info["calls"] else None,
            "session_id": info["session_id"],
            "final_reason": (info["final_reason"] or {}).get("kind"),
        }
        denials = permission_denials(info, repo_dir=meta["repo"], benign=self._benign())
        result.update({"permission_denials": denials} if full_denials else compact_denials(denials))
        if asked != task_id:
            result["continued_from"] = asked
            result["note_chain"] = f"{asked} ended with max-tokens; manos resumed it automatically"
        if meta.get("grants"):
            result["grants"] = meta["grants"]
        if meta.get("note"):
            result["note"] = meta["note"]
        if meta["status"] == "failed":
            stderr = (self.runs / task_id / "stderr.txt").read_text(errors="replace").strip().splitlines()
            result["stderr_tail"] = stderr[-5:]
            result["exit_code"] = meta.get("exit_code")
        return result

    def final(self, task_id: str) -> dict:
        """Final assistant message (up to 6000 chars: first 1500 + last 4500 when
        longer, the omitted middle marked), commits made during the task and
        uncommitted tracked changes."""
        task_id = self.latest(task_id)
        st = self.status(task_id)
        meta = self._read_meta(task_id)
        info = parse_transcript(self.runs / task_id / "transcript.jsonl")
        final_text = info["final_text"] if info["final_text"] is not None else (info["last_text"] or "")
        if len(final_text) > 6000:
            omitted = len(final_text) - 6000
            final_text = (final_text[:1500]
                          + f"\n[TRUNCATED: {omitted} chars omitted from the middle]\n"
                          + final_text[-4500:])
        repo = Path(meta["repo"])
        start_iso = meta.get("start")
        _, end_branch_out = _git(repo, "branch", "--show-current")
        end_branch = end_branch_out.strip() or "(detached HEAD)"
        code, end_head_out = _git(repo, "rev-parse", "HEAD")
        end_head = end_head_out.strip() if code == 0 else None
        commits = self._commits_during_task(repo, meta, end_branch, start_iso, end_head)
        _, status_out = _git(repo, "status", "--short")
        tracked = [line for line in status_out.splitlines() if not line.startswith("??")]
        uncommitted = "\n".join(tracked).strip()
        return {
            "task_id": task_id,
            "status": st["status"],
            "elapsed_s": st["elapsed_s"],
            "tool_calls": st["tool_calls"],
            "final_reason": st.get("final_reason"),
            "session_id": st.get("session_id"),
            "final_text": final_text,
            "permission_denials": permission_denials(info, repo_dir=meta["repo"], benign=self._benign()),
            "commits": commits,
            "uncommitted": uncommitted,
        }

    def _commits_during_task(self, repo: Path, meta: dict, end_branch: str | None, start_iso: str | None, end_head: str | None) -> list[str]:
        """Commits made during the task, as ['<short-hash> <subject>'] lines.

        Uses `git log --oneline <start_HEAD>..HEAD` while the branch did not
        change; when HEAD moved to a different branch the ancestry range is
        unreliable, so fall back to the commits reachable from the final HEAD
        created after the task start time (`--since`, de-duplicated).
        """
        start_head = meta.get("start_head") or meta.get("baseline_head")
        start_branch = meta.get("start_branch") or ""
        same_branch = bool(start_branch) and bool(end_branch) and start_branch == end_branch
        if start_head and end_head and same_branch:
            if start_head == end_head:
                return []
            code, out = _git(repo, "log", "--oneline", f"{start_head}..HEAD")
            if code == 0:
                return [line.strip() for line in out.splitlines() if line.strip()]
        # HEAD moved to another branch (or no baseline): the ancestry range is unreliable.
        return self._time_filtered_commits(repo, start_iso, end_head, start_head)

    def _time_filtered_commits(self, repo: Path, start_iso: str | None, end_head: str | None, start_head: str | None = None) -> list[str]:
        if not start_iso or not end_head:
            return []
        code, reach = _git(repo, "rev-list", "HEAD")
        reachable = set(reach.split()) if code == 0 else set()
        if not reachable:
            return []
        before = set()
        if start_head:
            code, out = _git(repo, "rev-list", start_head)
            if code == 0:
                before = set(out.split())
        code, out = _git(repo, "log", f"--since={start_iso}", "--format=%H %s", "--all")
        if code != 0:
            return []
        commits = []
        seen = set()
        for line in out.splitlines():
            commit, _, subject = line.partition(" ")
            commit = commit.strip()
            if not commit or commit in seen or commit not in reachable or commit in before:
                continue
            seen.add(commit)
            commits.append(f"{commit[:10]} {subject}" if subject else commit[:10])
        return commits

    def _files_for_commits(self, repo: Path, commits: list[str]) -> str:
        body = ""
        for line in commits:
            commit = line.split()[0]
            _, stat = _git(repo, "show", "--stat", "--format=%h %s", commit)
            if stat.strip():
                body += stat.strip() + "\n\n"
        return body.strip()

    def _uncommitted_changes(self, repo: Path) -> str:
        _, status = _git(repo, "status", "--short")
        _, stat = _git(repo, "diff", "--stat", "HEAD")
        _, diff = _git(repo, "diff", "HEAD")
        parts = [status.strip(), stat.strip(), diff.strip()]
        return "\n".join(p for p in parts if p) or "(none)"

    def report(self, task_id: str) -> str:
        meta = self._refresh(task_id)
        run_dir = self.runs / task_id
        repo = Path(meta["repo"])
        cap = int(self.config["report_cap_chars"])
        info = parse_transcript(run_dir / "transcript.jsonl")
        end = meta["end_ts"] or time.time()

        header = (
            f"# manos task {task_id}\n"
            f"repo: {repo}{'  (read-only)' if meta.get('read_only') else ''}\nstatus: {meta['status']}  exit_code: {meta.get('exit_code')}  "
            f"elapsed_s: {round(end - meta['start_ts'], 1)}\n"
            f"session: {info['session_id']}  final_reason: {json.dumps(info['final_reason'])}\n"
        )
        if meta.get("note"):
            header += f"note: {meta['note']}\n"
        if meta["status"] in ("running", "stopping"):
            header += "PARTIAL: the task is still running\n"
        if info["errors"]:
            header += "runner errors: " + " | ".join(info["errors"])[:500] + "\n"
        if meta["status"] == "failed":
            stderr = (run_dir / "stderr.txt").read_text(errors="replace").strip().splitlines()
            header += "stderr tail:\n" + "\n".join(stderr[-5:])[:800] + "\n"
        header += "\n"

        final = info["final_text"] if info["final_text"] is not None else (info["last_text"] or "(no assistant message)")
        tools = "\n".join(call_line(i, c) for i, c in enumerate(info["calls"], 1)) or "(none)"

        start_branch = meta.get("start_branch") or "(unknown)"
        start_iso = meta.get("start")
        _, end_branch_out = _git(repo, "branch", "--show-current")
        end_branch = end_branch_out.strip() or "(detached HEAD)"
        code, end_head_out = _git(repo, "rev-parse", "HEAD")
        end_head = end_head_out.strip() if code == 0 else None
        commits = self._commits_during_task(repo, meta, end_branch, start_iso, end_head)
        files_body = self._files_for_commits(repo, commits) or "(none)"
        uncommitted = self._uncommitted_changes(repo)

        budget = cap - len(header)
        parts = [header]
        for title, body, share, tail_share in (
            ("Final assistant message", final, 0.30, 0.75),
            (f"Tool calls ({len(info['calls'])})", tools, 0.35, 0.0),
        ):
            section = _section(title, body, int(cap * share), tail_share)
            parts.append(section)
            budget -= len(section)
        parts.append(f"branch at start: {start_branch}, branch at end: {end_branch}\n\n")
        commits_section = _section("Commits made during the task", "\n".join(commits) if commits else "(none)", int(cap * 0.08))
        files_section = _section("Files changed by those commits", files_body, int(cap * 0.08))
        uncommitted_section = _section("Uncommitted changes at the end", uncommitted, max(budget - len(commits_section) - len(files_section), 0))
        parts.extend([commits_section, files_section, uncommitted_section])
        report = "".join(parts)
        if len(report) > cap:
            report = report[: cap - 40] + "\n... [TRUNCATED: report cap]\n"
        (run_dir / "report.txt").write_text(report)
        return report
