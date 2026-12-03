import json
from datetime import datetime

from manos.tablero_emit import Pulse, post_event, prompt_steps, scan_steps


def write_transcript(path, texts):
    with path.open("w") as f:
        f.write(json.dumps({"type": "session", "sessionId": "s1"}) + "\n")
        for t in texts:
            f.write(json.dumps({"type": "text", "text": t}) + "\n")
        f.write("not json\n")


def test_prompt_steps():
    assert prompt_steps('print a line exactly like "STEP k/6".') == 6
    assert prompt_steps("STEP 1/3 then STEP 2/3") == 3
    assert prompt_steps("no markers") is None


def test_scan_steps(tmp_path):
    p = tmp_path / "transcript.jsonl"
    assert scan_steps(p) == (None, None)
    write_transcript(p, ["STEP 1/4", "working", "STEP 3/4\nreading", "STEP 2/4"])
    assert scan_steps(p) == (3, 4)


def test_post_event_unreachable_returns_false():
    assert post_event("http://127.0.0.1:9", {"v": 1}, timeout=0.2) is False


def test_pulse_emits_start_changes_and_end(tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    write_transcript(transcript, ["STEP 2/4"])
    snaps = iter([
        {"status": "running", "tool_calls": 0, "last_tool": None},
        {"status": "running", "tool_calls": 3, "last_tool": "bash"},
        {"status": "running", "tool_calls": 3, "last_tool": "bash"},
        {"status": "stopping", "tool_calls": 4, "last_tool": "grep"},
        {"status": "done", "tool_calls": 5, "last_tool": "bash"},
    ])
    sent = []
    clock = {"t": 1796250000.0}

    def fake_sleep(s):
        clock["t"] += s

    pulse = Pulse(url="http://x", task_id="t1", transcript=transcript, repo="es-audit",
                  read_only=False, model="inkling-2-mini-basalt", steps_total=4, budget_s=3600,
                  snapshot=lambda: next(snaps), interval=5.0, clock=lambda: clock["t"],
                  sleep=fake_sleep, post=lambda url, ev, timeout=1.0: sent.append(ev) or True)
    pulse.run()
    assert [e["kind"] for e in sent] == ["start", "progress", "progress", "end"]
    assert [e["seq"] for e in sent] == [1, 2, 3, 4]
    assert all(e["v"] == 1 and e["source"] == "manos" and e["task_id"] == "t1" for e in sent)
    start = sent[0]
    assert (start["repo"], start["read_only"], start["model"], start["steps_total"], start["budget_s"]) == \
        ("es-audit", False, "inkling-2-mini-basalt", 4, 3600)
    assert datetime.fromisoformat(start["ts"]).timestamp() == 1796250000.0
    assert (sent[1]["tool_calls"], sent[1]["last_tool"], sent[1]["step"], sent[1]["steps_total"]) == (3, "bash", 2, 4)
    assert (sent[2]["tool_calls"], sent[2]["last_tool"]) == (4, "grep")
    assert (sent[3]["status"], sent[3]["tool_calls"]) == ("done", 5)


def test_pulse_never_raises_when_snapshot_fails(tmp_path):
    def boom():
        raise RuntimeError("meta gone")
    sent = []
    pulse = Pulse(url="http://x", task_id="t2", transcript=tmp_path / "none.jsonl", repo="r",
                  read_only=True, model=None, steps_total=None, budget_s=None, snapshot=boom,
                  interval=5.0, clock=lambda: 1796250000.0, sleep=lambda s: None,
                  post=lambda url, ev, timeout=1.0: sent.append(ev) or True, max_errors=3)
    pulse.run()
    assert [e["kind"] for e in sent] == ["start"]


def test_prompt_steps_parentheses():
    assert prompt_steps("Steps (5):") == 5
    assert prompt_steps("steps (3)") == 3
    assert prompt_steps("Steps (2) then STEP k/6") == 6


def test_pulse_start_includes_prompt_chars(tmp_path):
    sent = []

    def boom():
        raise RuntimeError("meta gone")

    prompt = "STEP k/2"
    pulse = Pulse(url="http://x", task_id="t1", transcript=tmp_path / "none.jsonl", repo="r",
                  read_only=False, model=None, steps_total=None, budget_s=None,
                  prompt_chars=len(prompt), snapshot=boom, interval=5.0,
                  clock=lambda: 1796250000.0, sleep=lambda s: None,
                  post=lambda url, ev, timeout=1.0: sent.append(ev) or True, max_errors=3)
    pulse.run()
    assert sent[0]["kind"] == "start"
    assert sent[0]["prompt_chars"] == len(prompt)
