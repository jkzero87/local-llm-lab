#!/usr/bin/env python3
"""Offline backtest of the tablero live ETA: replay stored events. Read-only.

For every task with status='done', start_ts and end_ts set and D = end_ts -
start_ts > 0, and for each checkpoint f in (0.25, 0.5, 0.75) at
t = start_ts + f*D:
  - rebuild the task state from the row's static fields plus every stored
    event with ts <= t (seq order), using the same dict keys and the same
    field-update rules as Store._row_to_dict / Store.ingest;
  - build the history from OTHER done tasks with end_ts <= t (no future
    leakage);
  - call view(state, history, t) from tablero.server and compare the live
    eta_s against the remaining time (end_ts - t).

The DB is opened read-only (sqlite3 URI mode=ro); the Store class is never
instantiated (it would run migrations). The run is restricted to tasks whose
FINAL state (all stored events applied) has steps_total set. For each
(task, checkpoint) two ETAs are compared against the remaining time
(end_ts - t):
  - CUR:  v['eta_s'] from view(state, history, t) (the live estimator,
          unchanged);
  - STEP: step-only estimator, no history: with e = t - start_ts, if the
          state has steps_total > 0 and step >= 1, p = (step - 1) /
          steps_total; if p > 0, ETA = e * (1 - p) / p; if p == 0 (still on
          step 1), ETA = None; None also when the step signal is missing at
          that checkpoint.
Output: one CSV row per (task, checkpoint, method) in
scratch/backtest_eta_steps_20261207.csv, plus (method, f) summary tables
for all tasks and for D >= 600 only.
"""
import csv
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tablero.estimate import similar  # noqa: E402
from tablero.server import view  # noqa: E402

DB_PATH = Path.home() / ".local/share/tablero/tablero.db"
OUT_CSV = ROOT / "scratch" / "backtest_eta_steps_20261207.csv"
CHECKPOINTS = (0.25, 0.5, 0.75)
METHODS = ("CUR", "STEP")

# Same column order as the SELECTs in Store.ingest (tablero/store.py).
TASK_COLS = ("source, task_id, repo, read_only, model, steps_total, step, "
             "tool_calls, last_tool, status, start_ts, end_ts, budget_s, pred_p50, "
             "last_ts, prompt_chars, hint_eta_s, hint_ts, stop_at_ts, pct_at_stop")


def row_to_dict(row):
    # Same keys and conversions as Store._row_to_dict (tablero/store.py:45-72).
    (source, task_id, repo, read_only, model, steps_total, step, tool_calls,
     last_tool, status, start_ts, end_ts, budget_s, pred_p50, last_ts,
     prompt_chars, hint_eta_s, hint_ts, stop_at_ts, pct_at_stop) = row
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
    }


def apply_event(state, event, ts):
    # Same field-update rules as Store.ingest (tablero/store.py:119-147).
    kind = event.get("kind")
    for key in ("repo", "model", "steps_total", "tool_calls", "last_tool", "budget_s"):
        if key in event:
            state[key] = event[key]
    if "read_only" in event:
        state["read_only"] = 1 if event["read_only"] else 0
    if "eta_s" in event and event["eta_s"] is not None:
        state["hint_eta_s"] = float(event["eta_s"])
        state["hint_ts"] = ts
    if "stop_at" in event:
        stop_at = event["stop_at"]
        state["stop_at_ts"] = (datetime.fromisoformat(stop_at).timestamp()
                               if isinstance(stop_at, str) and stop_at else None)
    if "pct_at_stop" in event:
        state["pct_at_stop"] = event["pct_at_stop"]
    if "step" in event:
        old_step = state["step"]
        state["step"] = max(old_step or 0, event["step"])

    if kind == "start":
        state["start_ts"] = ts
        state["status"] = "running"
        state["prompt_chars"] = event.get("prompt_chars")
    elif kind == "end":
        state["end_ts"] = ts
        state["status"] = event.get("status", "done")

    old_last_ts = state["last_ts"]
    state["last_ts"] = max(old_last_ts, ts) if old_last_ts is not None else ts


def initial_state(row):
    # Task state at start: static fields from the row, running, no end;
    # step/steps_total start None and are filled by events.
    return {
        "source": row["source"],
        "task_id": row["task_id"],
        "repo": row["repo"],
        "read_only": row["read_only"],
        "model": row["model"],
        "start_ts": row["start_ts"],
        "budget_s": row["budget_s"],
        "prompt_chars": row["prompt_chars"],
        "stop_at_ts": row["stop_at_ts"],
        "status": "running",
        "end_ts": None,
        "step": None,
        "steps_total": None,
        "tool_calls": None,
        "last_tool": None,
        "hint_eta_s": None,
        "hint_ts": None,
        "pred_p50": None,
        "last_ts": None,
        "pct_at_stop": None,
    }


def step_eta(state, t):
    """STEP: step-progress-only ETA, no history.

    e = t - start_ts; if the state has steps_total > 0 and step >= 1:
    p = (step - 1) / steps_total; if p > 0, ETA = e * (1 - p) / p; if
    p == 0 (still on step 1), ETA = None. Without a usable step signal
    (steps_total/step None, steps_total <= 0 or step < 1), ETA = None.
    """
    steps_total = state.get("steps_total")
    step = state.get("step")
    if steps_total is None or step is None or steps_total <= 0 or step < 1:
        return None
    e = t - state["start_ts"]
    p = (step - 1) / steps_total
    if p <= 0:
        return None
    return e * (1 - p) / p


def survivor_eta(state, history, t):
    """SURV: median duration of the similar tasks still running at t.

    found, level = similar(history, state) — the same call view() makes.
    Keep tasks with D_i = end_ts - start_ts > e (e = t - start_ts). If fewer
    than 3 remain, use ALL history tasks with D_i > e (ignoring similarity).
    If still fewer than 3, return None. Otherwise median(D_i) - e.
    """
    e = t - state["start_ts"]
    found, _level = similar(
        [h for h in history
         if not (h.get("source") == state.get("source")
                 and h.get("task_id") == state.get("task_id"))],
        state)
    surv = [h for h in found if h["end_ts"] - h["start_ts"] > e]
    if len(surv) < 3:
        surv = [h for h in history
                if h["start_ts"] is not None and h["end_ts"] is not None
                and h["end_ts"] - h["start_ts"] > e]
    if len(surv) < 3:
        return None
    return median([h["end_ts"] - h["start_ts"] for h in surv]) - e


def survivor_step_eta(state, t, eta_surv):
    """SURV+STEP: combine SURV with the step-progress ETA.

    If state has steps_total and step (both not None, steps_total > 0,
    step >= 1): p = (step - 1) / steps_total; if p >= 0.15,
    step_eta = e * (1 - p) / p and ETA = max(eta_surv, step_eta) (step_eta
    alone when eta_surv is None); otherwise ETA = eta_surv. Without a usable
    step signal, ETA = eta_surv.
    """
    steps_total = state.get("steps_total")
    step = state.get("step")
    if steps_total is None or step is None or steps_total <= 0 or step < 1:
        return eta_surv
    e = t - state["start_ts"]
    p = (step - 1) / steps_total
    if p < 0.15:
        return eta_surv
    step_eta = e * (1 - p) / p
    return step_eta if eta_surv is None else max(eta_surv, step_eta)


def main():
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)

    done_rows = [row_to_dict(r) for r in conn.execute(
        f"SELECT {TASK_COLS} FROM tasks WHERE status='done'")]
    targets = [t for t in done_rows
               if t["start_ts"] is not None and t["end_ts"] is not None
               and t["end_ts"] - t["start_ts"] > 0]

    # Restrict the run to tasks whose FINAL state (all events applied)
    # has steps_total set.
    with_steps = []
    for row in targets:
        state = initial_state(row)
        for ts, body in conn.execute(
                "SELECT ts, body FROM events WHERE source=? AND task_id=? ORDER BY seq",
                (row["source"], row["task_id"])):
            apply_event(state, json.loads(body), ts)
        if state["steps_total"] is not None:
            with_steps.append(row)
    targets = with_steps

    rows_out = []
    n_events_applied = 0
    for row in targets:
        events = [(ts, json.loads(body)) for ts, body in conn.execute(
            "SELECT ts, body FROM events WHERE source=? AND task_id=? ORDER BY seq",
            (row["source"], row["task_id"]))]
        D = row["end_ts"] - row["start_ts"]
        for f in CHECKPOINTS:
            t = row["start_ts"] + f * D

            # (a) task state at t: static fields from the row, running, no end.
            state = initial_state(row)
            for ts, event in events:
                if ts <= t:
                    apply_event(state, event, ts)
                    n_events_applied += 1
            # _row_to_dict represents read_only as bool; match that here.
            if state["read_only"] is not None:
                state["read_only"] = bool(state["read_only"])

            # (b) history at t: OTHER done tasks with end_ts <= t only.
            history = [h for h in done_rows
                       if h["status"] == "done" and h["end_ts"] is not None
                       and h["end_ts"] <= t
                       and not (h["source"] == row["source"]
                                and h["task_id"] == row["task_id"])]

            # (c) live view at t vs. the remaining time (CUR, unchanged).
            v = view(state, history, t)
            remaining = row["end_ts"] - t

            # (d) STEP: step-only estimator, no history.
            etas = {"CUR": v["eta_s"], "STEP": step_eta(state, t)}
            for method in METHODS:
                eta_m = etas[method]
                ratio = (eta_m / remaining) if eta_m is not None else None
                abs_err_pct = ((abs(eta_m - remaining) / remaining) * 100
                               if eta_m is not None else None)
                rows_out.append([
                    row["source"], row["task_id"], D, f, method,
                    eta_m, remaining, ratio, abs_err_pct,
                    state["step"], state["steps_total"],
                ])

    with OUT_CSV.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["source", "task_id", "D", "f", "method", "eta_s",
                    "remaining", "ratio", "abs_err_pct", "step", "steps_total"])
        for r in rows_out:
            w.writerow(["" if x is None else x for x in r])

    print(f"target tasks (done, start/end set, D>0, steps_total in final state):"
          f" {len(targets)}")
    print(f"events applied: {n_events_applied}")
    print(f"expected rows ({len(METHODS)} methods x {len(CHECKPOINTS)} checkpoints"
          f" x {len(targets)} tasks): {len(METHODS) * len(CHECKPOINTS) * len(targets)}")
    print(f"csv rows written: {len(rows_out)}")
    print(f"csv path: {OUT_CSV}")
    print_table("ALL tasks:", rows_out)
    print_table("D >= 600 only:", [r for r in rows_out if r[2] >= 600])


def print_table(title, rows):
    # rows = method x f; columns = n, n_eta, median abs_err_pct,
    # share abs_err_pct <= 50, median ratio.
    print(title)
    print(f"{'method':<5}{'f':>6}{'n':>5}{'n_eta':>7}"
          f"{'med_abs_err_pct':>17}{'share<=50':>11}{'median_ratio':>14}")
    for method in METHODS:
        for f in CHECKPOINTS:
            sel = [r for r in rows if r[4] == method and r[3] == f]
            etas = [r for r in sel if r[5] is not None]
            n_eta = len(etas)
            errs = [r[8] for r in etas]
            ratios = [r[7] for r in etas]
            med_err = median(errs) if errs else None
            share = (sum(1 for e in errs if e <= 50) / n_eta) if n_eta else None
            med_ratio = median(ratios) if ratios else None
            print(f"{method:<5}{f:>6}{len(sel):>5}{n_eta:>7}"
                  f"{fmt_num(med_err):>17}{fmt_num(share):>11}"
                  f"{fmt_num(med_ratio):>14}")


def fmt_num(x):
    return "None" if x is None else f"{x:.2f}"


if __name__ == "__main__":
    main()