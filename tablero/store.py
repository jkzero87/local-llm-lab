import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

SOURCES = {"manos", "dsh", "claude-code", "job"}
KINDS = {"start", "progress", "end"}
STATUSES = {"running", "done", "failed", "stopped"}
STALE_S = 600

_SCHEMA_TASKS = """
CREATE TABLE IF NOT EXISTS tasks(
    source TEXT, task_id TEXT, repo TEXT, read_only INTEGER, model TEXT,
    steps_total INTEGER, step INTEGER, tool_calls INTEGER, last_tool TEXT,
    status TEXT, start_ts REAL, end_ts REAL, budget_s REAL, pred_p50 REAL,
    last_ts REAL, prompt_chars INTEGER, hint_eta_s REAL, hint_ts REAL, stop_at_ts REAL, pct_at_stop REAL,
    PRIMARY KEY(source, task_id))
"""
_SCHEMA_EVENTS = """
CREATE TABLE IF NOT EXISTS events(
    source TEXT, task_id TEXT, seq INTEGER, ts REAL, body TEXT,
    UNIQUE(source, task_id, seq))
"""


class Store:
    def __init__(self, db_path):
        self.db_path = str(db_path)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.execute(_SCHEMA_TASKS)
        self.conn.execute(_SCHEMA_EVENTS)
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(tasks)")]
        if "pred_p50" not in cols:
            self.conn.execute("ALTER TABLE tasks ADD COLUMN pred_p50 REAL")
        if "last_ts" not in cols:
            self.conn.execute("ALTER TABLE tasks ADD COLUMN last_ts REAL")
        if "prompt_chars" not in cols:
            self.conn.execute("ALTER TABLE tasks ADD COLUMN prompt_chars INTEGER")
        for col in ("hint_eta_s", "hint_ts", "stop_at_ts", "pct_at_stop"):
            if col not in cols:
                self.conn.execute(f"ALTER TABLE tasks ADD COLUMN {col} REAL")
        if "step_budgets" not in cols:
            self.conn.execute("ALTER TABLE tasks ADD COLUMN step_budgets TEXT")
            # backfill from the raw events so already-started tasks keep the list
            for source, task_id, body in self.conn.execute(
                    "SELECT source, task_id, body FROM events").fetchall():
                try:
                    sb = json.loads(body).get("step_budgets_s")
                except (json.JSONDecodeError, AttributeError):
                    continue
                if isinstance(sb, list) and all(isinstance(x, (int, float)) for x in sb):
                    self.conn.execute(
                        "UPDATE tasks SET step_budgets=? WHERE source=? AND task_id=? "
                        "AND step_budgets IS NULL",
                        (json.dumps(sb), source, task_id))
        self.conn.commit()

    def _row_to_dict(self, row):
        if row is None:
            return None
        (source, task_id, repo, read_only, model, steps_total, step, tool_calls,
         last_tool, status, start_ts, end_ts, budget_s, pred_p50, last_ts,
         prompt_chars, hint_eta_s, hint_ts, stop_at_ts, pct_at_stop,
         step_budgets) = row
        return {
            "source": source,
            "task_id": task_id,
            "repo": repo,
            "read_only": None if read_only is None else bool(read_only),
            "model": model,
            "steps_total": steps_total,
            "step": step,
            "tool_calls": tool_calls,
            "last_tool": last_tool,
            "status": status,
            "start_ts": start_ts,
            "end_ts": end_ts,
            "budget_s": budget_s,
            "pred_p50": pred_p50,
            "last_ts": last_ts,
            "prompt_chars": prompt_chars,
            "hint_eta_s": hint_eta_s,
            "hint_ts": hint_ts,
            "stop_at_ts": stop_at_ts,
            "pct_at_stop": pct_at_stop,
            "step_budgets": json.loads(step_budgets) if step_budgets else None,
        }

    def ingest(self, event):
        if event.get("v") != 1:
            raise ValueError("v must be 1")
        source = event.get("source")
        if source not in SOURCES:
            raise ValueError("unknown source")
        kind = event.get("kind")
        if kind not in KINDS:
            raise ValueError("unknown kind")
        task_id = event.get("task_id")
        if not (isinstance(task_id, str) and task_id):
            raise ValueError("task_id must be a non-empty str")
        seq = event.get("seq")
        if type(seq) is not int:
            raise ValueError("seq must be an int")
        if "status" in event and event["status"] not in STATUSES:
            raise ValueError("unknown status")

        ts = datetime.fromisoformat(event["ts"]).timestamp()

        cur = self.conn.execute(
            "INSERT OR IGNORE INTO events(source, task_id, seq, ts, body) VALUES (?, ?, ?, ?, ?)",
            (source, task_id, seq, ts, json.dumps(event)))
        if cur.rowcount == 0:
            self.conn.rollback()
            return False

        row = self.conn.execute(
            "SELECT source, task_id, repo, read_only, model, steps_total, step, "
            "tool_calls, last_tool, status, start_ts, end_ts, budget_s, pred_p50, "
            "last_ts, prompt_chars, hint_eta_s, hint_ts, stop_at_ts, pct_at_stop, step_budgets "
            "FROM tasks WHERE source=? AND task_id=?",
            (source, task_id)).fetchone()

        if row is None:
            self.conn.execute(
                "INSERT INTO tasks(source, task_id, status, start_ts) VALUES (?, ?, 'running', ?)",
                (source, task_id, ts))
            row = self.conn.execute(
                "SELECT source, task_id, repo, read_only, model, steps_total, step, "
                "tool_calls, last_tool, status, start_ts, end_ts, budget_s, pred_p50, "
                "last_ts, prompt_chars, hint_eta_s, hint_ts, stop_at_ts, pct_at_stop, step_budgets "
                "FROM tasks WHERE source=? AND task_id=?",
                (source, task_id)).fetchone()

        fields = {}
        for key in ("repo", "model", "steps_total", "tool_calls", "last_tool", "budget_s"):
            if key in event:
                fields[key] = event[key]
        sb = event.get("step_budgets_s")
        if isinstance(sb, list) and all(isinstance(x, (int, float)) for x in sb):
            fields["step_budgets"] = json.dumps(sb)
        if "read_only" in event:
            fields["read_only"] = 1 if event["read_only"] else 0
        if "eta_s" in event and event["eta_s"] is not None:
            fields["hint_eta_s"] = float(event["eta_s"])
            fields["hint_ts"] = ts
        if "stop_at" in event:
            stop_at = event["stop_at"]
            fields["stop_at_ts"] = (datetime.fromisoformat(stop_at).timestamp()
                                   if isinstance(stop_at, str) and stop_at else None)
        if "pct_at_stop" in event:
            fields["pct_at_stop"] = event["pct_at_stop"]
        if "step" in event:
            old_step = row[6]
            fields["step"] = max(old_step or 0, event["step"])

        if kind == "start":
            fields["start_ts"] = ts
            fields["status"] = "running"
            fields["prompt_chars"] = event.get("prompt_chars")
        elif kind == "end":
            fields["end_ts"] = ts
            fields["status"] = event.get("status", "done")

        old_last_ts = row[14] if row is not None else None
        fields["last_ts"] = max(old_last_ts, ts) if old_last_ts is not None else ts

        if fields:
            sets = ", ".join(f"{k}=?" for k in fields)
            self.conn.execute(
                f"UPDATE tasks SET {sets} WHERE source=? AND task_id=?",
                (*fields.values(), source, task_id))

        self.conn.commit()
        return True

    def set_prediction(self, source, task_id, pred_p50):
        cur = self.conn.execute(
            "UPDATE tasks SET pred_p50=? WHERE source=? AND task_id=? AND pred_p50 IS NULL",
            (pred_p50, source, task_id))
        self.conn.commit()
        return cur.rowcount > 0

    def task(self, source, task_id):
        row = self.conn.execute(
            "SELECT source, task_id, repo, read_only, model, steps_total, step, "
            "tool_calls, last_tool, status, start_ts, end_ts, budget_s, pred_p50, "
            "last_ts, prompt_chars, hint_eta_s, hint_ts, stop_at_ts, pct_at_stop, step_budgets "
            "FROM tasks WHERE source=? AND task_id=?",
            (source, task_id)).fetchone()
        return self._row_to_dict(row)

    def tasks(self, active=False, now=None):
        cols = ("source, task_id, repo, read_only, model, steps_total, step, "
                "tool_calls, last_tool, status, start_ts, end_ts, budget_s, pred_p50, "
                "last_ts, prompt_chars, hint_eta_s, hint_ts, stop_at_ts, pct_at_stop, "
                "step_budgets")
        if active:
            rows = self.conn.execute(
                f"SELECT {cols} FROM tasks WHERE status='running' ORDER BY start_ts").fetchall()
        else:
            rows = self.conn.execute(
                f"SELECT {cols} FROM tasks ORDER BY start_ts").fetchall()
        out = []
        for r in rows:
            d = self._row_to_dict(r)
            if now is not None and d["status"] == "running":
                last = d["last_ts"] if d["last_ts"] is not None else d["start_ts"]
                if last is not None and last < now - STALE_S:
                    if active:
                        continue
                    d["status"] = "stale"
            out.append(d)
        return out

    def backfill_manos(self, runs_dir):
        runs_dir = Path(runs_dir)
        count = 0
        for meta_path in sorted(runs_dir.glob("*/meta.json")):
            try:
                meta = json.loads(meta_path.read_text())
            except Exception:
                continue
            steps_total = None
            prompt_chars = None
            prompt_path = meta_path.parent / "prompt.txt"
            if prompt_path.exists():
                prompt_text = prompt_path.read_text()
                prompt_chars = len(prompt_text)
                matches = re.findall(r"STEP\s+(?:\d+|k)\s*/\s*(\d+)", prompt_text)
                if matches:
                    steps_total = max(int(m) for m in matches)
            read_only = meta.get("read_only")
            self.conn.execute(
                "INSERT INTO tasks(source, task_id, repo, read_only, model,"
                " steps_total, step, tool_calls, last_tool, status, start_ts, end_ts, budget_s, prompt_chars)"
                " VALUES ('manos', ?, ?, ?, NULL, ?, NULL, ?, NULL, ?, ?, ?, NULL, ?)"
                " ON CONFLICT(source, task_id) DO UPDATE SET"
                " repo=COALESCE(excluded.repo, tasks.repo),"
                " read_only=COALESCE(excluded.read_only, tasks.read_only),"
                " model=COALESCE(excluded.model, tasks.model),"
                " steps_total=COALESCE(excluded.steps_total, tasks.steps_total),"
                " step=COALESCE(excluded.step, tasks.step),"
                " tool_calls=COALESCE(excluded.tool_calls, tasks.tool_calls),"
                " last_tool=COALESCE(excluded.last_tool, tasks.last_tool),"
                " status=COALESCE(excluded.status, tasks.status),"
                " start_ts=COALESCE(excluded.start_ts, tasks.start_ts),"
                " end_ts=COALESCE(excluded.end_ts, tasks.end_ts),"
                " budget_s=COALESCE(excluded.budget_s, tasks.budget_s),"
                " prompt_chars=COALESCE(tasks.prompt_chars, excluded.prompt_chars)",
                (meta["task_id"], Path(meta["repo"]).name,
                 None if read_only is None else (1 if read_only else 0),
                 steps_total, meta.get("tool_calls"), meta.get("status"),
                 meta.get("start_ts"), meta.get("end_ts"), prompt_chars))
            count += 1
        self.conn.commit()
        return count

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
