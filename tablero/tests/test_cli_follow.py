"""Tests for the follow subcommand (tablero/cli.py). Uses the 5 real TRAIN lines from
tablero/tests/test_follow.py followed by a stop line."""
from tablero.cli import follow
from tablero.tests.test_follow import TRAIN

STOP_LINE = "[2026-12-01T19:13:02] --stop-after-step 70 reached"


def test_follow_train_log_stop_line(tmp_path):
    log = tmp_path / "train_control.log"
    log.write_text("\n".join(TRAIN + [STOP_LINE]) + "\n")
    sent = []
    code = follow(str(log), post=lambda url, event: sent.append(event) or True,
                  sleep=lambda s: None)
    assert code == 0

    task_id = "train_control-20261201-190454"
    assert all(e["task_id"] == task_id for e in sent)
    assert all(e["source"] == "job" for e in sent)

    starts = [e for e in sent if e["kind"] == "start"]
    assert len(starts) == 1
    assert starts[0]["steps_total"] == 250
    assert starts[0].get("stop_at") is None

    progress = [e for e in sent if e["kind"] == "progress"]
    assert any(e["step"] == 37 and e["steps_total"] == 250
               and e.get("eta_s") is not None and 3600 <= e["eta_s"] <= 4500
               for e in progress)

    ends = [e for e in sent if e["kind"] == "end"]
    assert len(ends) == 1
    assert ends[0]["status"] == "stopped"
