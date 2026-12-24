"""sessions.py reads dsh's session.v4.jsonl logs: timing (model vs tool vs active time), listing
and transcript reading, checked against a small fixture with known timestamps.

Fixture (3 steps, one bash and one edit tool call; times in epoch ms, T0 = 1700000000000):
  step 1: start T0+1000, assistant T0+6000 (model 5 s), bash call T0+6100 -> result T0+8100
          (tool 2 s), end T0+8200                       -> step duration 7.2 s
  step 2: start T0+9000, assistant T0+14000 (model 5 s), edit call T0+14100 -> result
          T0+21100 (tool 7 s), end T0+21200             -> step duration 12.2 s
  step 3: start T0+22000, assistant T0+30000 (model 8 s), end T0+30100 (no tool)
  titles: last one "Fixture session renamed" at T0+30300 -> idle_inclusive 30.3 s
Expected: model_s 18.0, tool_s 9.0, idle_inclusive_s 30.3, steps 3. The fixture has no
turn/start, so active_s falls back to first step/start -> last event: 29.3 s.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import sessions  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "fixture_session.v4.jsonl"
T0 = 1700000000000


def _place(root: Path, name: str = "session-fixture-0001", src: Path = FIXTURE) -> Path:
    """Copy the fixture into the <root>/<mangled-cwd>/<session-id>/ layout and return the dir."""
    session_dir = root / "--tmp-fixture-repo--" / name
    session_dir.mkdir(parents=True, exist_ok=True)
    log = session_dir / "session.v4.jsonl"
    shutil.copyfile(src, log)
    return session_dir


@pytest.fixture
def root(tmp_path: Path) -> Path:
    _place(tmp_path)
    return tmp_path


def _bogota_iso(ms: int) -> str:
    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("America/Bogota")
    except Exception:
        from datetime import timedelta

        tz = timezone(timedelta(hours=-5))
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).astimezone(tz).isoformat(timespec="seconds")


def test_timing_model_tool_and_active(root: Path):
    info = sessions.timing("session-fixture-0001", root=root)
    assert info["steps"] == 3
    assert info["idle_inclusive_s"] == 30.3  # the old wall time: createdAt -> last event
    # The fixture has no turn/start: active falls back to first step/start -> last event.
    assert info["active_s"] == 29.3
    assert info["model_s"] == 18.0
    assert info["tool_s"] == 9.0
    assert info["model_share"] == 0.61  # round(18.0 / 29.3, 2)
    assert info["title"] == "Fixture session renamed"
    assert info["createdAt"] == _bogota_iso(T0)
    assert info["cwd"] == "/tmp/fixture-repo"
    assert info["preset"] == "standard-light"


def _place_two_turns(root: Path) -> None:
    """A session with two turns separated by a long idle gap: it sits open 50 s before the
    first prompt, turn 1 works 6.5 s, then 300 s of nothing (a headless task waiting for a
    permission grant), turn 2 works 4 s. Events logged while it waits — an approval/policy
    right after turn/end 1 and a session/end-seed right before turn/start 2, like in a real
    resumed headless session — sit inside the gap. Times in epoch ms, T0 = createdAt."""
    events = [
        {"type": "session", "version": 4, "id": "session-two-turns-0001", "createdAt": T0,
         "cwd": "/tmp/fixture-repo", "agentPreset": "standard-light"},
        {"type": "turn/start", "seq": 1, "time": T0 + 50000, "data": {"turn": 1}},
        {"type": "step/start", "seq": 2, "time": T0 + 50000, "data": {"turn": 1, "step": 1}},
        {"type": "assistant/message", "seq": 3, "time": T0 + 53000,
         "data": {"turn": 1, "step": 1,
                  "message": {"role": "assistant",
                              "content": [{"type": "text", "text": "Turn one answer."}]}}},
        {"type": "tool/call", "seq": 4, "time": T0 + 53500,
         "data": {"turn": 1, "step": 1, "callId": "call_b", "name": "bash",
                  "arguments": "{\"command\":\"echo hi\"}"}},
        {"type": "tool/result", "seq": 5, "time": T0 + 55500,
         "data": {"turn": 1, "step": 1, "toolCallId": "call_b",
                  "message": {"role": "tool", "toolCallId": "call_b",
                              "content": [{"type": "text", "text": "hi"}]}}},
        {"type": "step/end", "seq": 6, "time": T0 + 56000, "data": {"turn": 1, "step": 1}},
        {"type": "turn/end", "seq": 7, "time": T0 + 56500,
         "data": {"turn": 1, "reason": {"kind": "completed"}}},
        # ... 300 s of nothing: the task waited for a permission grant. These events belong
        # to no turn and must not be counted ...
        {"type": "approval/policy", "seq": 8, "time": T0 + 60000, "data": {"policy": "ask"}},
        {"type": "session/end-seed", "seq": 9, "time": T0 + 356485,
         "data": {"kind": "completed", "messageSeqs": [3, 5, 7]}},
        {"type": "turn/start", "seq": 10, "time": T0 + 356500, "data": {"turn": 2}},
        {"type": "step/start", "seq": 11, "time": T0 + 356500, "data": {"turn": 2, "step": 1}},
        {"type": "assistant/message", "seq": 12, "time": T0 + 359500,
         "data": {"turn": 2, "step": 1,
                  "message": {"role": "assistant",
                              "content": [{"type": "text", "text": "Turn two answer."}]}}},
        {"type": "step/end", "seq": 13, "time": T0 + 360000, "data": {"turn": 2, "step": 1}},
        {"type": "turn/end", "seq": 14, "time": T0 + 360500,
         "data": {"turn": 2, "reason": {"kind": "completed"}}},
    ]
    session_dir = root / "--tmp-fixture-repo--" / "session-two-turns-0001"
    session_dir.mkdir(parents=True, exist_ok=True)
    (session_dir / "session.v4.jsonl").write_text(
        "\n".join(json.dumps(event) for event in events) + "\n")


def test_timing_active_s_excludes_the_idle_gap(root: Path):
    """Two turns separated by a 300 s gap: active_s counts only the turns (the gap and the
    time before the first prompt are out), idle_inclusive_s counts from createdAt. The gap
    events are not counted either: each turn stops at its own turn/end, so the
    approval/policy after turn 1 and the session/end-seed right before turn/start 2 — the
    ones that made the old last-event-per-segment rule count a real session's 527 s grant
    wait — stay out of active_s."""
    _place_two_turns(root)
    info = sessions.timing("session-two-turns-0001", root=root)
    assert info["active_s"] == 10.5  # turn 1: 6.5 s + turn 2: 4 s; gap events are out
    assert info["idle_inclusive_s"] == 360.5  # createdAt -> last event: the gap is in
    assert info["idle_inclusive_s"] - info["active_s"] == 350.0  # 50 s before + 300 s gap
    assert info["steps"] == 2
    assert info["model_s"] == 6.0
    assert info["tool_s"] == 2.0
    assert info["model_share"] == 0.57  # round(6.0 / 10.5, 2)


def test_timing_top_steps_and_tool_calls(root: Path):
    info = sessions.timing("session-fixture-0001", root=root)
    # Slowest steps by step/end - step/start: step 2 (12.2 s, edit), step 3 (8.1 s, no tools),
    # step 1 (7.2 s, bash).
    assert [row["step"] for row in info["top_steps"]] == [2, 3, 1]
    assert info["top_steps"][0]["duration_s"] == 12.2
    assert info["top_steps"][0]["tools"] == ["edit"]
    assert info["top_steps"][1]["tools"] == []
    assert info["top_steps"][2]["tools"] == ["bash"]
    # Slowest tool calls: edit 7 s (job label), bash 2 s (job label).
    assert [row["name"] for row in info["top_tool_calls"]] == ["edit", "bash"]
    assert info["top_tool_calls"][0]["label"] == "edit notes/a.txt"
    assert info["top_tool_calls"][0]["duration_s"] == 7.0
    assert info["top_tool_calls"][1]["label"] == "echo hello"
    assert info["top_tool_calls"][1]["duration_s"] == 2.0


def test_timing_accepts_bare_uuid_and_direct_path(root: Path):
    by_uuid = sessions.timing("fixture-0001", root=root)
    by_id = sessions.timing("session-fixture-0001", root=root)
    assert by_uuid["model_s"] == by_id["model_s"] == 18.0
    log = root / "--tmp-fixture-repo--" / "session-fixture-0001" / "session.v4.jsonl"
    assert sessions.timing(log, root=root)["tool_s"] == by_id["tool_s"] == 9.0


def test_timing_unknown_session(root: Path):
    with pytest.raises(sessions.SessionNotFound):
        sessions.timing("session-nope", root=root)


def test_list_sessions_row(root: Path):
    rows = sessions.list_sessions(root=root)
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == "session-fixture-0001"
    assert row["createdAt"] == _bogota_iso(T0)
    assert row["title"] == "Fixture session renamed"
    assert row["cwd"] == "/tmp/fixture-repo"
    assert row["preset"] == "standard-light"
    assert row["steps"] == 3
    assert row["wall_s"] == 30.3


def test_list_sessions_newest_first(root: Path):
    older = _place(root, name="session-older-0002",
                   src=Path(__file__).resolve().parent / "fixtures" / "fixture_older.jsonl")
    os.utime(older / "session.v4.jsonl", (T0 / 1000 - 100, T0 / 1000 - 100))
    os.utime(root / "--tmp-fixture-repo--" / "session-fixture-0001" / "session.v4.jsonl",
             (T0 / 1000 + 100, T0 / 1000 + 100))
    rows = sessions.list_sessions(root=root)
    assert [row["id"] for row in rows] == ["session-fixture-0001", "session-older-0002"]


def test_read_session_order_and_no_reasoning(root: Path):
    text = sessions.read_session("session-fixture-0001", root=root)
    expected = [
        "USER: First task prompt",
        "ASSISTANT: First assistant text",
        "TOOL bash: echo hello",
        "ASSISTANT: Second assistant text",
        "TOOL edit: edit notes/a.txt",
        "USER: Second user prompt",
        "ASSISTANT: Third assistant text and the final report.",
    ]
    positions = []
    for line in expected:
        assert line in text, f"missing line: {line}"
        positions.append(text.index(line))
    assert positions == sorted(positions)
    assert "hidden reasoning text" not in text


def test_read_session_clips_from_the_end(root: Path):
    full = sessions.read_session("session-fixture-0001", root=root)
    clipped = sessions.read_session("session-fixture-0001", max_chars=60, root=root)
    dropped = len(full) - 60
    assert clipped == f"[... {dropped} chars clipped from the start ...]\n" + full[-60:]
    assert "First task prompt" not in clipped  # the head was dropped


def test_zstd_log_gives_the_same_numbers(tmp_path: Path, root: Path):
    """The same session compressed with zstd must measure identically."""
    if shutil.which("zstd") is None:
        pytest.skip("no zstd CLI")
    zdir = tmp_path / "--tmp-fixture-repo--" / "session-zstd-0001"
    zdir.mkdir(parents=True)
    subprocess.run(["zstd", "-q", "-f", "-o", str(zdir / "session.v4.jsonl.zstd"), str(FIXTURE)],
                   check=True)
    info = sessions.timing("session-zstd-0001", root=tmp_path)
    reference = sessions.timing("session-fixture-0001", root=root)
    assert info["model_s"] == reference["model_s"] == 18.0
    assert info["tool_s"] == reference["tool_s"] == 9.0
    assert info["idle_inclusive_s"] == reference["idle_inclusive_s"] == 30.3
    assert info["active_s"] == reference["active_s"] == 29.3


def test_fixture_is_valid_jsonl():
    """Guard: every fixture line is a JSON object with type/seq/time (except the header)."""
    lines = [json.loads(line) for line in FIXTURE.read_text().splitlines() if line.strip()]
    assert lines[0]["type"] == "session"
    assert all("type" in event and ("seq" in event or event["type"] == "session") for event in lines)


def test_list_sessions_merges_both_roots(tmp_path: Path, monkeypatch):
    """Without a root argument the two roots' logs (dsh and Rustia) merge into one
    newest-first list by file time, and each row is tagged with its app."""
    dsh_root = tmp_path / "root-dsh"
    rustia_root = tmp_path / "root-rustia"
    dsh_dir = _place(dsh_root, name="session-dsh-0001")
    rustia_dir = _place(rustia_root, name="session-rustia-0002")
    os.utime(dsh_dir / "session.v4.jsonl", (T0 / 1000 - 100, T0 / 1000 - 100))
    os.utime(rustia_dir / "session.v4.jsonl", (T0 / 1000 + 100, T0 / 1000 + 100))
    monkeypatch.setattr(sessions, "ROOTS", [("dsh", dsh_root), ("rustia", rustia_root)])
    rows = sessions.list_sessions()
    assert [row["id"] for row in rows] == ["session-rustia-0002", "session-dsh-0001"]
    assert [row["app"] for row in rows] == ["rustia", "dsh"]


def test_resolve_finds_a_rustia_id_without_root(tmp_path: Path, monkeypatch):
    """An id that exists only in the Rustia root is found without a root argument."""
    rustia_root = tmp_path / "root-rustia"
    _place(rustia_root, name="session-rustia-0003")
    monkeypatch.setattr(sessions, "ROOTS",
                        [("dsh", tmp_path / "missing-root"), ("rustia", rustia_root)])
    assert sessions.timing("session-rustia-0003")["model_s"] == 18.0


def test_missing_root_is_skipped(tmp_path: Path, monkeypatch):
    """A root that does not exist is skipped: listing still works over the roots that
    exist, and with none it returns an empty list instead of raising."""
    good_root = tmp_path / "root-good"
    _place(good_root, name="session-good-0001")
    monkeypatch.setattr(sessions, "ROOTS",
                        [("dsh", tmp_path / "missing-one"), ("rustia", good_root)])
    assert [row["id"] for row in sessions.list_sessions()] == ["session-good-0001"]
    monkeypatch.setattr(sessions, "ROOTS", [("dsh", tmp_path / "missing-one"),
                                            ("rustia", tmp_path / "missing-two")])
    assert sessions.list_sessions() == []


def test_read_session_only_reasoning_line(tmp_path: Path):
    """An assistant message with no text and no tool call prints one line instead of
    nothing; a message whose content includes a tool call does not."""
    events = [
        {"type": "session", "version": 4, "id": "session-think-0001", "createdAt": T0,
         "cwd": "/tmp/fixture-repo", "agentPreset": "standard-light"},
        {"type": "assistant/message", "seq": 1, "time": T0 + 1000,
         "data": {"turn": 1, "step": 1,
                  "message": {"role": "assistant",
                              "content": [{"type": "reasoning", "text": "thinking hard"}]}}},
        {"type": "assistant/message", "seq": 2, "time": T0 + 2000,
         "data": {"turn": 1, "step": 2,
                  "message": {"role": "assistant",
                              "content": [{"type": "reasoning", "text": "r"},
                                          {"type": "tool-call", "id": "c1", "name": "bash",
                                           "arguments": "{}"}]}}},
    ]
    session_dir = tmp_path / "--tmp-fixture-repo--" / "session-think-0001"
    session_dir.mkdir(parents=True)
    (session_dir / "session.v4.jsonl").write_text(
        "\n".join(json.dumps(event) for event in events) + "\n")
    text = sessions.read_session("session-think-0001", root=tmp_path)
    assert "[assistant: only reasoning, 13 chars]" in text  # "thinking hard" is 13 chars
    assert text.count("[assistant: only reasoning") == 1  # the tool-call message prints none