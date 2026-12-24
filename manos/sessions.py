"""Read dsh session logs (session.v4.jsonl) so model time and tool time can be measured.

dsh stores every session — the desktop app and headless manos runs alike — under
``~/.local/share/deepseek-harness/sessions/<mangled-cwd>/session-<uuid>/`` as
``session.v4.jsonl.zstd`` (zstd-compressed JSON lines; ``<mangled-cwd>`` is the session's
cwd with each ``/`` turned into ``-`` and the result wrapped in ``--``). Every line is an
event with ``type``, ``seq`` and ``time`` (epoch ms). Event types used here:

* ``session`` (first line): id, createdAt, cwd, agentPreset.
* ``turn/start`` / ``turn/end``: data.turn — turn boundaries; ``timing()`` measures active
  time over them (see ``_active_ms``).
* ``step/start`` / ``step/end``: data.turn, data.step.
* ``assistant/message``: time = when the model finished that step; data.message.content
  blocks (``text`` and ``reasoning``).
* ``tool/call``: data.callId, data.name, data.arguments (JSON string).
* ``tool/result``: data.toolCallId matches the call's data.callId.
* ``job/registered`` / ``job/settled``: data.kind, data.label, data.startedAt,
  data.finishedAt, data.toolCall.callId.
* ``user/message``: data.content blocks.
* ``session/title``: data.title (the last one wins).

READ-ONLY: this module never writes to the sessions folder.

Two apps write this format: dsh under ``~/.local/share/deepseek-harness/sessions`` and
Rustia (dsh-rs) under ``~/.local/share/dsh-rs/sessions`` (``ROOTS``). Without a ``root``
argument the functions search both roots; a root that does not exist is skipped.

Decompression uses the ``zstandard`` module when installed, else shells out to ``zstd -dc``
(stdlib subprocess). Uncompressed ``session.v4.jsonl`` files are read directly.
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo

    TZ = ZoneInfo("America/Bogota")
except Exception:  # no tz data: Colombia does not observe DST, UTC-5 year-round
    TZ = timezone(timedelta(hours=-5))  # type: ignore[assignment]

SESSIONS_DIR = Path.home() / ".local" / "share" / "deepseek-harness" / "sessions"

# The two apps that write this log format, in listing order. Rustia (dsh-rs) writes the
# same session.v4.jsonl format under its own home; a root that does not exist is skipped.
ROOTS: tuple[tuple[str, Path], ...] = (
    ("dsh", SESSIONS_DIR),
    ("rustia", Path.home() / ".local" / "share" / "dsh-rs" / "sessions"),
)

LOG_NAMES = ("session.v4.jsonl.zstd", "session.v4.jsonl.zst", "session.v4.jsonl")


class SessionNotFound(FileNotFoundError):
    """No session with that id (or path) under the sessions tree."""


# --------------------------------------------------------------------------- paths


def resolve_session_path(path_or_id: str | Path, root: Path | None = None) -> Path:
    """Resolve a session file, session directory or session id to the log file.

    Accepts a direct path to ``session.v4.jsonl[.zst|.zstd]`` or to the session directory, or an
    id like ``session-01809f3e-...`` (a bare uuid also works) searched across all cwd dirs.
    Without ``root`` the id is searched in every root of ``ROOTS`` (dsh and Rustia); a root
    that does not exist is skipped. With ``root``, only that root is searched.
    """
    candidate = Path(path_or_id).expanduser()
    if candidate.is_file():
        return candidate
    if candidate.is_dir():
        for name in LOG_NAMES:
            log = candidate / name
            if log.is_file():
                return log
        raise SessionNotFound(f"no session log in directory {candidate}")
    if not candidate.exists():
        sid = str(path_or_id)
        if not sid.startswith("session-"):
            sid = f"session-{sid}"
        if root is not None:
            roots = [Path(root)]
        else:
            roots = [r for _, r in ROOTS if r.is_dir()]
        for rt in roots:
            for log in sorted(rt.glob(f"*/{sid}/session.v4.jsonl*")):
                if log.is_file():
                    return log
        where = root if root is not None else " or ".join(str(r) for _, r in ROOTS)
        raise SessionNotFound(f"no session {path_or_id!r} under {where}")
    raise SessionNotFound(f"not a file or directory: {candidate}")


def _iter_lines(path: Path):
    """Yield the log file's lines, decompressing zstd when needed."""
    if path.suffix in (".zst", ".zstd"):
        yield from _iter_lines_zstd(path)
        return
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            yield line


def _iter_lines_zstd(path: Path):
    try:
        import zstandard  # type: ignore
    except ImportError:
        zstandard = None  # type: ignore
    if zstandard is not None:
        with path.open("rb") as raw:
            text = io.TextIOWrapper(zstandard.ZstdDecompressionReader(raw),
                                    encoding="utf-8", errors="replace")
            try:
                for line in text:
                    yield line
            finally:
                text.close()
        return
    exe = shutil.which("zstd")
    if not exe:
        raise RuntimeError("session file is zstd-compressed but neither the zstandard "
                           "module nor the zstd CLI is available")
    proc = subprocess.Popen([exe, "-dc", str(path)], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    try:
        text = io.TextIOWrapper(proc.stdout, encoding="utf-8", errors="replace")
        try:
            for line in text:
                yield line
        finally:
            text.close()
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        proc.wait()


def _events(path_or_id: str | Path, root: Path | None = None) -> list[dict]:
    """All parsed events of one session, in file order."""
    path = resolve_session_path(path_or_id, root)
    events: list[dict] = []
    for line in _iter_lines(path):
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


# --------------------------------------------------------------------------- helpers


def _iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).astimezone(TZ).isoformat(timespec="seconds")


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _active_ms(events: list[dict]) -> int | None:
    """Active milliseconds of one session, measured over the turn boundaries.

    A turn runs from its ``turn/start`` to its own ``turn/end``; a turn without a
    ``turn/end`` (log cut off, or still running) runs to the last event before the next
    ``turn/start`` or the end of the log. Active time is the sum of (end - turn/start) over
    turns, so the idle gaps do not count: the session sitting open before the first prompt,
    or waiting for a permission grant before a ``task_resume`` — events logged while it
    waits (e.g. the session/end-seed written when the session is resumed) belong to no turn
    and are not counted. Logs without any turn/start fall back to first step/start -> last
    event. None when there is nothing to measure.
    """
    turns = [i for i, event in enumerate(events)
             if event.get("type") == "turn/start" and isinstance(event.get("time"), (int, float))]
    if turns:
        total = 0
        bounds = turns + [len(events)]
        for start_i, end_i in zip(bounds, bounds[1:]):
            start_ms = events[start_i]["time"]
            last_ms = start_ms
            for event in events[start_i + 1:end_i]:  # file order within this turn
                time_ms = event.get("time")
                if not isinstance(time_ms, (int, float)):
                    continue
                last_ms = time_ms
                if event.get("type") == "turn/end":
                    break  # its own turn/end closes the turn; later events are idle gaps
            total += max(last_ms - start_ms, 0)
        return total
    first_step_ms = next((event["time"] for event in events
                          if event.get("type") == "step/start"
                          and isinstance(event.get("time"), (int, float))), None)
    timed = [event["time"] for event in events if isinstance(event.get("time"), (int, float))]
    if first_step_ms is None or not timed:
        return None
    return max(max(timed) - first_step_ms, 0)


def _parse(events: list[dict]) -> dict:
    """Fold the event list into everything the public functions need."""
    header = next((e for e in events if e.get("type") == "session"), {})
    created_ms = header.get("createdAt")
    times = [e["time"] for e in events if isinstance(e.get("time"), (int, float))]
    last_ms = max(times) if times else created_ms

    step_start: dict[tuple, int] = {}
    step_end: dict[tuple, int] = {}
    step_last: dict[tuple, int] = {}
    step_model_end: dict[tuple, int] = {}
    step_tools: dict[tuple, list[str]] = {}
    calls: dict[str, dict] = {}          # callId -> {time, name, step}
    results: dict[str, int] = {}         # callId -> first result time
    labels: dict[str, str] = {}          # callId -> job label

    for event in events:
        etype = event.get("type")
        data = event.get("data") or {}
        time_ms = event.get("time")
        if etype in ("step/start", "step/end", "assistant/message", "tool/call", "tool/result"):
            key = (data.get("turn"), data.get("step"))
        if etype == "step/start" and isinstance(time_ms, (int, float)):
            step_start[key] = time_ms
            step_tools.setdefault(key, [])
        elif etype == "step/end" and isinstance(time_ms, (int, float)):
            step_end[key] = time_ms
        elif etype == "assistant/message":
            if isinstance(time_ms, (int, float)):
                step_model_end[key] = max(step_model_end.get(key, 0), time_ms)
        elif etype == "tool/call":
            call_id = data.get("callId")
            if call_id and call_id not in calls:
                calls[call_id] = {"time": time_ms, "name": data.get("name", "?"),
                                  "arguments": data.get("arguments", ""), "step": key}
                step_tools.setdefault(key, []).append(data.get("name", "?"))
        elif etype == "tool/result":
            # The callId lives in data.toolCallId (older logs), data.message.toolCallId or
            # data.message.source.callId (newer logs), depending on the dsh version.
            message = data.get("message") or {}
            call_id = (data.get("toolCallId") or message.get("toolCallId")
                       or (message.get("source") or {}).get("callId"))
            if call_id and call_id not in results and isinstance(time_ms, (int, float)):
                results[call_id] = time_ms
        elif etype in ("job/registered", "job/settled"):
            call_id = (data.get("toolCall") or {}).get("callId")
            if call_id and data.get("label") and call_id not in labels:
                labels[call_id] = data["label"]
        if isinstance(time_ms, (int, float)) and etype in ("step/start", "step/end",
                                                           "assistant/message", "tool/call",
                                                           "tool/result"):
            step_last[key] = max(step_last.get(key, 0), time_ms)

    title = None
    for event in events:
        if event.get("type") == "session/title":
            candidate = (event.get("data") or {}).get("title")
            if candidate:
                title = candidate  # last one wins

    model_ms = sum(step_model_end[k] - step_start[k]
                   for k in step_start if k in step_model_end)
    tool_ms = sum(results[cid] - call["time"]
                  for cid, call in calls.items() if cid in results and call["time"] is not None)

    step_rows = []
    for key, start in step_start.items():
        end = step_end.get(key, step_last.get(key, start))
        step_rows.append({"turn": key[0], "step": key[1],
                          "duration_s": round((end - start) / 1000, 3),
                          "tools": list(step_tools.get(key, []))})
    step_rows.sort(key=lambda row: (-row["duration_s"], row["turn"] or 0, row["step"] or 0))

    call_rows = []
    for call_id, call in calls.items():
        if call_id not in results or call["time"] is None:
            continue
        label = labels.get(call_id)
        if not label:
            label = f"{call['name']} {_clip(str(call['arguments']), 90)}"
        call_rows.append({"name": call["name"], "label": _clip(label, 100),
                          "duration_s": round((results[call_id] - call["time"]) / 1000, 3)})
    call_rows.sort(key=lambda row: -row["duration_s"])

    wall_s = round((last_ms - created_ms) / 1000, 3) if created_ms and last_ms else None
    return {
        "id": header.get("id"),
        "created_ms": created_ms,
        "cwd": header.get("cwd"),
        "preset": header.get("agentPreset"),
        "title": title,
        "steps": len(step_start),
        "wall_s": wall_s,
        "model_s": round(model_ms / 1000, 3),
        "tool_s": round(tool_ms / 1000, 3),
        "top_steps": step_rows[:3],
        "top_tool_calls": call_rows[:3],
        "_events": events,
        "_calls": calls,
        "_labels": labels,
    }


# --------------------------------------------------------------------------- public


def list_sessions(limit: int = 20, root: Path | None = None) -> list[dict]:
    """Newest-first list of sessions: id, createdAt (ISO, America/Bogota), title (last
    session/title), cwd, preset, number of steps and wall seconds.

    "Newest" is by the log file's mtime (last write); only the newest ``limit`` files are
    parsed, the rest are not decompressed. Without ``root`` the logs of every root in
    ``ROOTS`` (dsh and Rustia) are merged into one newest-first list and each row carries
    ``app`` ("dsh" or "rustia"); a root that does not exist is skipped. With ``root`` only
    that root is listed, as before.
    """
    if root is not None:
        roots: list[tuple[str | None, Path]] = [(None, Path(root))]
    else:
        roots = [(name, r) for name, r in ROOTS if r.is_dir()]
    logs = [(app, log) for app, rt in roots for log in rt.glob("*/*/session.v4.jsonl*")
            if log.is_file()]
    logs.sort(key=lambda pair: pair[1].stat().st_mtime, reverse=True)
    sessions = []
    for app, log in logs[:max(0, limit)]:
        info = _parse(_events(log))
        row = {
            "id": log.parent.name,
            "createdAt": _iso(info["created_ms"]),
            "title": info["title"],
            "cwd": info["cwd"],
            "preset": info["preset"],
            "steps": info["steps"],
            "wall_s": info["wall_s"],
        }
        if app is not None:
            row["app"] = app
        sessions.append(row)
    return sessions


def timing(path_or_id: str | Path, root: Path | None = None) -> dict:
    """Measure one session from its per-event timestamps.

    Returns active_s — the time the agent actually worked: the sum, over turns (each turn
    from its turn/start to its own turn/end; a turn without a turn/end — log cut off or
    still running — runs to the last event before the next turn/start or end of file), of
    (end - turn/start); the idle gaps (the session opened before the first prompt, or
    waiting for a permission grant) and the events logged while it waits do not count. Logs
    without turn/start fall back to first step/start -> last event. idle_inclusive_s is the
    old wall time (createdAt -> last event), kept so nothing is lost; model_share is
    model_s / active_s rounded to 2 decimals.
    Also model_s (sum over steps of the time from step/start to the step's assistant/message),
    tool_s (sum of tool/result - tool/call, each callId counted once), the 3 slowest steps
    with their tool names and the 3 slowest tool calls with their job label clipped to 100
    chars.
    """
    info = _parse(_events(path_or_id, root))
    active_ms = _active_ms(info["_events"])
    active_s = round(active_ms / 1000, 3) if active_ms is not None else None
    model_share = round(info["model_s"] / active_s, 2) if active_s else None
    return {
        "id": info["id"],
        "cwd": info["cwd"],
        "preset": info["preset"],
        "title": info["title"],
        "createdAt": _iso(info["created_ms"]),
        "steps": info["steps"],
        "active_s": active_s,
        "idle_inclusive_s": info["wall_s"],
        "model_share": model_share,
        "model_s": info["model_s"],
        "tool_s": info["tool_s"],
        "top_steps": info["top_steps"],
        "top_tool_calls": info["top_tool_calls"],
    }


def read_session(session_id: str | Path, max_chars: int = 6000, root: Path | None = None) -> str:
    """One session as plain text, in order: user prompts, assistant text (reasoning
    blocks excluded) and tool calls as one-liners. An assistant message with no text
    and no tool call — a reply that ended while thinking — prints one line
    ``[assistant: only reasoning, N chars]`` (N = the reasoning's chars) instead of
    nothing. When longer than max_chars the text is clipped from the END (the tail —
    the report — is kept)."""
    info = _parse(_events(session_id, root))
    events = info["_events"]
    labels = info["_labels"]
    calls = info["_calls"]
    lines: list[str] = []
    for event in events:
        etype = event.get("type")
        data = event.get("data") or {}
        if etype == "user/message":
            for block in data.get("content", []):
                if block.get("type") == "text" and (block.get("text") or "").strip():
                    lines.append("USER: " + block["text"].strip())
        elif etype == "assistant/message":
            blocks = (data.get("message") or {}).get("content", [])
            printed_text = False
            for block in blocks:
                if block.get("type") == "text" and (block.get("text") or "").strip():
                    lines.append("ASSISTANT: " + block["text"].strip())
                    printed_text = True
            if not printed_text and not any(block.get("type") == "tool-call" for block in blocks):
                # A reply that ended while thinking: no text and no tool call to show.
                reasoning_chars = sum(len(block.get("text") or "")
                                      for block in blocks if block.get("type") == "reasoning")
                lines.append(f"[assistant: only reasoning, {reasoning_chars} chars]")
        elif etype == "tool/call":
            call_id = data.get("callId")
            label = labels.get(call_id)
            if not label:
                label = _clip(str((calls.get(call_id) or {}).get("arguments", "")), 160)
            lines.append(f"TOOL {data.get('name', '?')}: {_clip(label, 160)}")
    text = "\n".join(lines)
    if len(text) > max_chars:
        dropped = len(text) - max_chars
        text = f"[... {dropped} chars clipped from the start ...]\n" + text[-max_chars:]
    return text