"""sessions.py reads dsh's session.v4.jsonl logs: timing (model vs tool vs wall), listing
and transcript reading, checked against a small fixture with known timestamps.

Fixture (3 steps, one bash and one edit tool call; times in epoch ms, T0 = 1700000000000):
  step 1: start T0+1000, assistant T0+6000 (model 5 s), bash call T0+6100 -> result T0+8100
          (tool 2 s), end T0+8200                       -> step duration 7.2 s
  step 2: start T0+9000, assistant T0+14000 (model 5 s), edit call T0+14100 -> result
          T0+21100 (tool 7 s), end T0+21200             -> step duration 12.2 s
  step 3: start T0+22000, assistant T0+30000 (model 8 s), end T0+30100 (no tool)
  titles: last one "Fixture session renamed" at T0+30300 -> wall 30.3 s
Expected: model_s 18.0, tool_s 9.0, wall_s 30.3, steps 3.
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


def test_timing_model_tool_and_wall(root: Path):
    info = sessions.timing("session-fixture-0001", root=root)
    assert info["steps"] == 3
    assert info["wall_s"] == 30.3
    assert info["model_s"] == 18.0
    assert info["tool_s"] == 9.0
    assert info["title"] == "Fixture session renamed"
    assert info["createdAt"] == _bogota_iso(T0)
    assert info["cwd"] == "/tmp/fixture-repo"
    assert info["preset"] == "standard-light"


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
    assert info["wall_s"] == reference["wall_s"] == 30.3


def test_fixture_is_valid_jsonl():
    """Guard: every fixture line is a JSON object with type/seq/time (except the header)."""
    lines = [json.loads(line) for line in FIXTURE.read_text().splitlines() if line.strip()]
    assert lines[0]["type"] == "session"
    assert all("type" in event and ("seq" in event or event["type"] == "session") for event in lines)