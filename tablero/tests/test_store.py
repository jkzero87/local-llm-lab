import json
import time
from datetime import datetime

import pytest

from tablero.store import Store


def ev(k, seq, **kw):
    base = {"v": 1, "ts": "2026-12-02T19:00:00-05:00", "source": "manos",
            "task_id": "t1", "seq": seq, "kind": k}
    base.update(kw)
    return base


def test_lifecycle(tmp_path):
    s = Store(tmp_path / "t.db")
    assert s.ingest(ev("start", 1, repo="es-audit", read_only=False, steps_total=4, budget_s=3600))
    assert s.ingest(ev("progress", 2, step=2, tool_calls=7, last_tool="bash"))
    assert s.ingest(ev("progress", 3, step=1, tool_calls=9))
    t = s.task("manos", "t1")
    assert t["status"] == "running"
    assert t["step"] == 2
    assert t["tool_calls"] == 9
    assert t["steps_total"] == 4
    assert t["last_tool"] == "bash"
    assert t["budget_s"] == 3600
    assert s.ingest(ev("end", 4, ts="2026-12-02T19:03:00-05:00", status="done", tool_calls=12))
    t = s.task("manos", "t1")
    assert t["status"] == "done"
    assert t["tool_calls"] == 12
    assert t["end_ts"] - t["start_ts"] == 180


def test_progress_without_start_creates_task(tmp_path):
    s = Store(tmp_path / "t.db")
    assert s.ingest(ev("progress", 5, tool_calls=4))
    t = s.task("manos", "t1")
    assert t["status"] == "running"
    assert t["tool_calls"] == 4


def test_duplicate_seq_ignored(tmp_path):
    s = Store(tmp_path / "t.db")
    s.ingest(ev("start", 1, repo="a"))
    assert s.ingest(ev("progress", 2, tool_calls=3))
    assert not s.ingest(ev("progress", 2, tool_calls=99))
    assert s.task("manos", "t1")["tool_calls"] == 3


@pytest.mark.parametrize("bad", [
    {"source": "x"}, {"kind": "boom"}, {"v": 2}, {"task_id": ""}, {"seq": "1"},
    {"kind": "end", "status": "weird"},
])
def test_invalid_event(tmp_path, bad):
    s = Store(tmp_path / "t.db")
    with pytest.raises(ValueError):
        s.ingest({**ev("start", 1), **bad})


def test_active_filter(tmp_path):
    s = Store(tmp_path / "t.db")
    s.ingest(ev("start", 1))
    s.ingest(ev("start", 1, task_id="t2"))
    s.ingest(ev("end", 2, task_id="t2", status="failed"))
    assert [t["task_id"] for t in s.tasks(active=True)] == ["t1"]
    assert len(s.tasks()) == 2


def _run(runs, tid, meta, prompt=None):
    d = runs / tid
    d.mkdir(parents=True)
    (d / "meta.json").write_text(meta if isinstance(meta, str) else json.dumps(meta))
    if prompt is not None:
        (d / "prompt.txt").write_text(prompt)


def test_backfill_manos(tmp_path):
    runs = tmp_path / "runs"
    _run(runs, "r1", {"task_id": "r1", "repo": "/home/x/es-audit", "read_only": False,
                      "start_ts": 100.0, "end_ts": 160.0, "status": "done", "tool_calls": 8},
         "Before each step print STEP k/3\nSTEP 1/3")
    _run(runs, "r2", {"task_id": "r2", "repo": "/home/x/jira-rag", "read_only": True,
                      "start_ts": 200.0, "status": "running", "tool_calls": 2})
    _run(runs, "r3", "{not json")
    s = Store(tmp_path / "t.db")
    assert s.backfill_manos(runs) == 2
    assert s.backfill_manos(runs) == 2
    assert len(s.tasks()) == 2
    r1 = s.task("manos", "r1")
    assert (r1["repo"], r1["read_only"], r1["steps_total"], r1["status"]) == ("es-audit", False, 3, "done")
    assert r1["end_ts"] - r1["start_ts"] == 60
    assert r1["tool_calls"] == 8
    r2 = s.task("manos", "r2")
    assert r2["steps_total"] is None
    assert r2["end_ts"] is None
    assert r2["read_only"] is True


def test_backfill_steps_from_template_marker(tmp_path):
    runs = tmp_path / "runs"
    _run(runs, "r4", {"task_id": "r4", "repo": "/home/x/es-audit", "read_only": False,
                      "start_ts": 1.0, "end_ts": 2.0, "status": "done", "tool_calls": 1},
         'Before starting each step, print a line exactly like "STEP k/5".')
    s = Store(tmp_path / "t.db")
    s.backfill_manos(runs)
    assert s.task("manos", "r4")["steps_total"] == 5


def test_backfill_keeps_live_data_for_existing_task(tmp_path):
    runs = tmp_path / "runs"
    _run(runs, "r9", {"task_id": "r9", "repo": "/home/x/es-audit", "status": "done",
                      "end_ts": 160.0, "tool_calls": 7})
    s = Store(tmp_path / "t.db")
    assert s.ingest(ev("start", 1, task_id="r9", steps_total=4))
    assert s.ingest(ev("progress", 2, task_id="r9", step=2, last_tool="bash"))
    s.backfill_manos(runs)
    r9 = s.task("manos", "r9")
    assert r9["status"] == "done"
    assert r9["tool_calls"] == 7
    assert r9["steps_total"] == 4
    assert r9["step"] == 2
    assert r9["last_tool"] == "bash"
    assert r9["end_ts"] == 160.0


def test_set_prediction_only_fills_null(tmp_path):
    s = Store(tmp_path / "t.db")
    s.ingest(ev("start", 1, repo="a"))
    assert s.set_prediction("manos", "t1", 200.0) is True
    assert s.task("manos", "t1")["pred_p50"] == 200.0
    assert s.set_prediction("manos", "t1", 999.0) is False
    assert s.task("manos", "t1")["pred_p50"] == 200.0


def _T():
    return datetime.fromisoformat("2026-12-02T19:00:00-05:00").timestamp()


def _iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S-05:00", time.gmtime(ts - 5 * 3600))


def test_stale_running_task_leaves_active_list(tmp_path):
    s = Store(tmp_path / "t.db")
    s.ingest(ev("start", 1))
    T = _T()
    assert s.tasks(active=True, now=T + 601) == []
    [t] = s.tasks(now=T + 601)
    assert t["status"] == "stale"


def test_progress_keeps_task_active(tmp_path):
    s = Store(tmp_path / "t.db")
    T = _T()
    s.ingest(ev("start", 1))
    s.ingest(ev("progress", 2, ts=_iso(T + 500), tool_calls=1))
    assert [t["task_id"] for t in s.tasks(active=True, now=T + 700)] == ["t1"]


def test_new_event_revives_stale_task(tmp_path):
    s = Store(tmp_path / "t.db")
    T = _T()
    s.ingest(ev("start", 1))
    [t] = s.tasks(now=T + 700)
    assert t["status"] == "stale"
    s.ingest(ev("progress", 2, ts=_iso(T + 700), step=1, tool_calls=1))
    [t] = s.tasks(active=True, now=T + 701)
    assert t["status"] == "running"


def test_finished_task_never_stale(tmp_path):
    s = Store(tmp_path / "t.db")
    T = _T()
    s.ingest(ev("start", 1))
    s.ingest(ev("end", 2, ts=_iso(T + 10), status="done"))
    [t] = s.tasks(now=T + 10000)
    assert t["status"] == "done"


def test_now_none_keeps_old_behaviour(tmp_path):
    s = Store(tmp_path / "t.db")
    s.ingest(ev("start", 1))
    assert [t["task_id"] for t in s.tasks(active=True)] == ["t1"]


def test_existing_db_gets_last_ts_column(tmp_path):
    import sqlite3
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE tasks(source TEXT, task_id TEXT, repo TEXT, read_only INTEGER, model TEXT,"
                 " steps_total INTEGER, step INTEGER, tool_calls INTEGER, last_tool TEXT,"
                 " status TEXT, start_ts REAL, end_ts REAL, budget_s REAL,"
                 " PRIMARY KEY(source, task_id))")
    conn.execute("INSERT INTO tasks(source, task_id, status, start_ts) VALUES ('manos', 't1', 'running', 100.0)")
    conn.commit()
    conn.close()
    s = Store(db)
    assert [t["task_id"] for t in s.tasks(active=True, now=110.0)] == ["t1"]


def test_start_event_stores_prompt_chars(tmp_path):
    s = Store(tmp_path / "t.db")
    assert s.ingest(ev("start", 1, prompt_chars=1234))
    t = s.task("manos", "t1")
    assert t["prompt_chars"] == 1234
    assert [t["prompt_chars"] for t in s.tasks()] == [1234]


def test_start_event_without_prompt_chars_gives_none(tmp_path):
    s = Store(tmp_path / "t.db")
    assert s.ingest(ev("start", 1))
    assert s.task("manos", "t1")["prompt_chars"] is None
    assert s.tasks()[0]["prompt_chars"] is None


def test_existing_db_gets_prompt_chars_column(tmp_path):
    import sqlite3
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE tasks(source TEXT, task_id TEXT, repo TEXT, read_only INTEGER, model TEXT,"
                 " steps_total INTEGER, step INTEGER, tool_calls INTEGER, last_tool TEXT,"
                 " status TEXT, start_ts REAL, end_ts REAL, budget_s REAL,"
                 " PRIMARY KEY(source, task_id))")
    conn.execute("INSERT INTO tasks(source, task_id, status, start_ts) VALUES ('manos', 't1', 'running', 100.0)")
    conn.commit()
    conn.close()
    s = Store(db)
    assert s.ingest(ev("start", 1, prompt_chars=7))
    t = s.task("manos", "t1")
    assert t["prompt_chars"] == 7


def test_backfill_prompt_chars_from_prompt_txt(tmp_path):
    runs = tmp_path / "runs"
    _run(runs, "r1", {"task_id": "r1", "repo": "/home/x/es-audit", "status": "done",
                      "end_ts": 160.0, "tool_calls": 1},
         "x" * 50)
    s = Store(tmp_path / "t.db")
    s.backfill_manos(runs)
    assert s.task("manos", "r1")["prompt_chars"] == 50


def test_ingest_hint_stop_at_and_pct_at_stop(tmp_path):
    s = Store(tmp_path / "t.db")
    s.ingest(ev("start", 1, repo="a", steps_total=250))
    assert s.ingest(ev("progress", 2, ts="2026-12-02T19:01:00-05:00", step=37, eta_s=600,
                       stop_at="2026-12-02T20:30:00-05:00", pct_at_stop=0.2))
    t = s.task("manos", "t1")
    assert t["hint_eta_s"] == 600
    assert t["hint_ts"] == datetime.fromisoformat("2026-12-02T19:01:00-05:00").timestamp()
    assert t["stop_at_ts"] == datetime.fromisoformat("2026-12-02T20:30:00-05:00").timestamp()
    assert t["pct_at_stop"] == 0.2


def test_ingest_null_pct_at_stop_and_eta_overwrite(tmp_path):
    s = Store(tmp_path / "t.db")
    T = _T()
    s.ingest(ev("start", 1, repo="a", steps_total=250))
    s.ingest(ev("progress", 2, ts=_iso(T + 100), step=37, eta_s=600, pct_at_stop=0.4))
    s.ingest(ev("progress", 3, ts=_iso(T + 200), step=37, eta_s=300, pct_at_stop=None))
    t = s.task("manos", "t1")
    assert t["hint_eta_s"] == 300
    assert t["hint_ts"] == T + 200
    assert t["pct_at_stop"] is None


def test_store_dict_includes_new_fields(tmp_path):
    s = Store(tmp_path / "t.db")
    s.ingest(ev("start", 1, repo="a"))
    s.ingest(ev("progress", 2, step=2))
    t = s.task("manos", "t1")
    assert t["hint_eta_s"] is None
    assert t["hint_ts"] is None
    assert t["stop_at_ts"] is None
    assert t["pct_at_stop"] is None


def test_step_budgets_roundtrip(tmp_path):
    s = Store(tmp_path / "t.db")
    assert s.ingest(ev("start", 1, repo="es-audit", budget_s=420,
                       step_budgets_s=[60, 60, 120, 60, 120]))
    t = s.task("manos", "t1")
    assert t["step_budgets"] == [60, 60, 120, 60, 120]
    assert t["budget_s"] == 420
    assert s.tasks()[0]["step_budgets"] == [60, 60, 120, 60, 120]


def test_step_budgets_absent_is_none(tmp_path):
    s = Store(tmp_path / "t.db")
    assert s.ingest(ev("start", 1, repo="es-audit", budget_s=100))
    assert s.task("manos", "t1")["step_budgets"] is None


def test_step_budgets_backfilled_from_events(tmp_path):
    # a task started before the column existed: the raw event has step_budgets_s,
    # dropping the column and reopening the store must backfill it from events
    db = tmp_path / "t.db"
    s = Store(db)
    assert s.ingest(ev("start", 1, repo="es-audit", budget_s=420,
                       step_budgets_s=[60, 60, 120]))
    s.conn.execute("ALTER TABLE tasks DROP COLUMN step_budgets")
    s.conn.commit()
    s.close()
    s2 = Store(db)
    assert s2.task("manos", "t1")["step_budgets"] == [60, 60, 120]
    s2.close()
