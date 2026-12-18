#!/usr/bin/env python3
"""Part A: clean per-turn durations from DSH session logs. Read-only.

Scans ~/.local/share/deepseek-harness/sessions/*/*/session.v4.jsonl.zstd
(zstd -dc, same as tools/token_stats.py) and writes one row per TURN that
starts with a user prompt (first user/message with source.kind == "user"
after turn/start, before the first step/start) to scratch/task_times.csv.

Columns:
  session, turn, start, end, start_ts, end_ts, cwd, model, reasoning_effort,
  read_only, prompt (first 4000 chars), prompt_len, steps, tool_calls,
  end_reason, wall_s, wait_s, active_s, stated_estimate_s, steps_total_parsed,
  title

active_s = wall_s minus the time waiting for the user: approval/asked ->
approval/decided and tool/call(ask_user_question) -> its tool/result.
Overlapping waits are counted once (interval union), clipped to the turn.

stated_estimate_s: sum of "[~N min]" markers in the prompt, else the
"Budget: N min" line (same conventions as plugins/dsh-tablero/lib/core.js
parsePromptPlan). steps_total_parsed: max N of "STEP k/N"/"STEPS(N)", else
the number of "[~N min]" step lines.

Excluded (counted by reason): turns with no user prompt, no turn/end,
end reason kind == "aborted", or fewer than 3 steps.

Never modifies any session log. Python stdlib only.
"""
import csv
import json
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

HOME = Path.home()
SESS_GLOB = str(HOME / ".local/share/deepseek-harness/sessions/*/*/session.v4.jsonl.zstd")
OUT_CSV = Path(__file__).resolve().parents[1] / "scratch" / "task_times.csv"

# Substring prefilter: only lines containing one of these are json-parsed.
MARKERS = ('"type":"session"', '"type":"user/message"', '"type":"turn/start"',
           '"type":"turn/end"', '"type":"step/start"', '"type":"tool/call"',
           '"type":"request/header"',
           '"type":"approval/asked"', '"type":"approval/decided"',
           '"type":"model/selection"', '"type":"session/title"',
           '"type":"sandbox/mode"')

RE_STEP_BUDGET = re.compile(r"\[~(\d+(?:\.\d+)?)\s*min\]")
RE_BUDGET = re.compile(r"budget:\s*(\d+(?:\.\d+)?)\s*min", re.I)
RE_STEPS = re.compile(r"STEP\s+(?:\d+|k)\s*/\s*(\d+)|STEPS\s*\(\s*(\d+)\s*\)", re.I)


def iso(ts_s):
    return datetime.fromtimestamp(ts_s).astimezone().isoformat(timespec="seconds")


def union_len(intervals):
    """Total length of the union of (a, b) intervals, a <= b."""
    if not intervals:
        return 0.0
    intervals = sorted(intervals)
    total = 0.0
    ca, cb = intervals[0]
    for a, b in intervals[1:]:
        if a > cb:
            total += cb - ca
            ca, cb = a, b
        else:
            cb = max(cb, b)
    total += cb - ca
    return total


def parse_stated(prompt):
    """(stated_estimate_s, steps_total_parsed) using the dsh-tablero prompt
    plan conventions (plugins/dsh-tablero/lib/core.js parsePromptPlan)."""
    budgets = [float(m) for m in RE_STEP_BUDGET.findall(prompt)]
    stated = None
    if budgets:
        stated = sum(budgets) * 60.0
    else:
        mb = RE_BUDGET.search(prompt)
        if mb:
            stated = float(mb.group(1)) * 60.0
    steps_total = None
    for m in RE_STEPS.finditer(prompt):
        n = int(m.group(1) or m.group(2))
        if steps_total is None or n > steps_total:
            steps_total = n
    if steps_total is None and budgets:
        step_lines = [ln for ln in prompt.split("\n") if RE_STEP_BUDGET.search(ln)]
        steps_total = len(step_lines)
    return stated, steps_total


def decode(path):
    try:
        proc = subprocess.run(["zstd", "-dc", path], capture_output=True, timeout=300)
    except subprocess.TimeoutExpired:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", "replace")


def parse_session(path, rows, excl):
    text = decode(path)
    if text is None:
        excl["decode_error"] += 1
        return
    session_id = Path(path).parent.name
    cwd = None
    title = None
    mode = None
    session_model = None   # (model, effort) last seen in this session
    open_turn = None       # dict for the turn without turn/end yet
    finished = []

    def finalize(turn, end_ms, reason):
        start_ms = turn["start_ms"]
        wall = (end_ms - start_ms) / 1000.0
        lo, hi = start_ms, end_ms
        intervals = []
        for a, b in turn["waits"]:
            a = max(min(a, hi), lo)
            b = max(min(b, hi), lo)
            if b > a:
                intervals.append((a, b))
        # Waits still open when the turn ended (asked but never decided or
        # answered): the agent waited for the user until the turn ended.
        for cid, a in turn["auq"].items():
            intervals.append((max(min(a, hi), lo), hi))
        for aid, a in turn.get("approvals", {}).items():
            intervals.append((max(min(a, hi), lo), hi))
        wait = union_len(intervals) / 1000.0
        turn.update(end_ms=end_ms, reason=reason, wall=wall, wait=wait,
                    active=max(wall - wait, 0.0))
        finished.append(turn)

    def close_open(no_end_reason):
        nonlocal open_turn
        if open_turn is not None:
            open_turn["no_end"] = no_end_reason
            finished.append(open_turn)
            open_turn = None

    for line in text.splitlines():
        if not line:
            continue
        # assistant/message only closes the prompt window: no json parse.
        if '"type":"assistant/message"' in line:
            if open_turn is not None:
                open_turn["seen_output"] = True
            continue
        hit = False
        for m in MARKERS:
            if m in line:
                hit = True
                break
        if not hit:
            # tool/result lines matter only when an ask_user_question is open.
            if open_turn is not None and open_turn["auq"] and '"tool/result"' in line:
                hit = any(cid in line for cid in open_turn["auq"])
            if not hit:
                continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = ev.get("type")
        if t == "session":
            # The header carries cwd/id but no time field.
            d = ev.get("data") or {}
            cwd = ev.get("cwd") or cwd
            session_id = ev.get("id") or session_id
            continue
        d = ev.get("data") or {}
        ms = ev.get("time")
        if not isinstance(ms, (int, float)):
            continue
        if t == "session/title":
            if d.get("title"):
                title = d.get("title")
        elif t == "sandbox/mode":
            mode = d.get("mode")
        elif t == "model/selection":
            session_model = (d.get("model"), d.get("reasoningEffort"))
        elif t == "turn/start":
            close_open("no_end")
            open_turn = {
                "session": session_id, "turn": d.get("turn"),
                "start_ms": ms, "cwd": cwd, "mode": mode,
                "prompt": None, "prompt_len": None, "steps": 0,
                "tool_calls": 0, "model": None, "effort": None,
                "model_fallback": session_model,
                "seen_output": False, "waits": [], "auq": {},
                "no_end": None,
            }
        elif t == "user/message":
            # The prompt window runs from turn/start until the first model
            # output (assistant/message or tool/call): the harness commits
            # step/start before the user message batch, and same-turn
            # follow-ups from the user only appear after output has begun.
            if open_turn is None or open_turn["seen_output"]:
                continue
            src = d.get("source")
            if not (isinstance(src, dict) and src.get("kind") == "user"):
                continue
            txt = "".join(c.get("text", "") for c in d.get("content", [])
                          if isinstance(c, dict) and c.get("type") == "text")
            if open_turn["prompt"] is None:
                open_turn["prompt"] = txt
                open_turn["prompt_len"] = len(txt)
        elif t == "request/header":
            if open_turn is not None and open_turn["model"] is None:
                cfg = (d.get("header") or {}).get("config") or {}
                open_turn["model"] = cfg.get("model")
                open_turn["effort"] = cfg.get("reasoningEffort")
                session_model = (open_turn["model"], open_turn["effort"])
        elif t == "step/start":
            if open_turn is not None:
                open_turn["steps"] += 1
        elif t == "tool/call":
            if open_turn is not None:
                open_turn["seen_output"] = True
                open_turn["tool_calls"] += 1
                if d.get("name") == "ask_user_question" and d.get("callId"):
                    open_turn["auq"][d["callId"]] = ms
        elif t == "tool/result":
            if open_turn is not None and open_turn["auq"]:
                msg = d.get("message") or {}
                src = msg.get("source") or {}
                cid = src.get("callId") or d.get("toolCallId")
                if cid in open_turn["auq"]:
                    open_turn["waits"].append((open_turn["auq"].pop(cid), ms))
        elif t == "approval/asked":
            if open_turn is not None and d.get("id"):
                open_turn.setdefault("approvals", {})[d["id"]] = ms
        elif t == "approval/decided":
            if open_turn is not None and d.get("id"):
                asked = open_turn.get("approvals", {}).pop(d["id"], None)
                if asked is not None:
                    open_turn["waits"].append((asked, ms))
        elif t == "turn/end":
            if open_turn is not None:
                reason = d.get("reason") or {}
                rk = reason.get("kind") if isinstance(reason, dict) else str(reason)
                if open_turn["model"] is None and open_turn["model_fallback"]:
                    open_turn["model"], open_turn["effort"] = open_turn["model_fallback"]
                finalize(open_turn, ms, rk)
                open_turn = None
    close_open("no_end")
    for turn in finished:
        if turn.get("model") is None and turn.get("model_fallback"):
            turn["model"], turn["effort"] = turn["model_fallback"]

    for turn in finished:
        turn["title"] = title
        rows.append(turn)
    return title


def main():
    import glob
    files = sorted(glob.glob(SESS_GLOB))
    rows = []
    excl = Counter()
    for f in files:
        before = len(rows)
        parse_session(f, rows, excl)

    kept = []
    for turn in rows:
        if turn.get("no_end"):
            excl["no_end"] += 1
            continue
        if turn["prompt"] is None:
            excl["no_user_prompt"] += 1
            continue
        if turn["reason"] == "aborted":
            excl["aborted"] += 1
            continue
        if turn["steps"] < 3:
            excl["under_3_steps"] += 1
            continue
        kept.append(turn)

    stated_col = {}
    for turn in kept:
        stated, steps_total = parse_stated(turn["prompt"])
        stated_col[id(turn)] = (stated, steps_total)

    kept.sort(key=lambda t: t["start_ms"])
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_CSV, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["session", "turn", "start", "end", "start_ts", "end_ts",
                    "cwd", "model", "reasoning_effort", "read_only", "prompt",
                    "prompt_len", "steps", "tool_calls", "end_reason",
                    "wall_s", "wait_s", "active_s", "stated_estimate_s",
                    "steps_total_parsed", "title"])
        for turn in kept:
            stated, steps_total = stated_col[id(turn)]
            w.writerow([
                turn["session"], turn["turn"],
                iso(turn["start_ms"] / 1000.0), iso(turn["end_ms"] / 1000.0),
                turn["start_ms"] / 1000.0, turn["end_ms"] / 1000.0,
                turn["cwd"] or "", turn["model"] or "", turn["effort"] or "",
                1 if turn["mode"] == "read-only" else 0,
                turn["prompt"][:4000], turn["prompt_len"], turn["steps"],
                turn["tool_calls"], turn["reason"],
                round(turn["wall"], 1), round(turn["wait"], 1),
                round(turn["active"], 1),
                round(stated, 1) if stated is not None else "",
                steps_total if steps_total is not None else "",
                (turn.get("title") or "").replace("\n", " ")[:120],
            ])

    n_turns = len(rows)
    print(f"session files scanned: {len(files)}")
    print(f"turns seen (with turn/end or open): {n_turns}")
    print(f"kept: {len(kept)}")
    for k in ("no_user_prompt", "no_end", "aborted", "under_3_steps", "decode_error"):
        print(f"excluded {k}: {excl[k]}")
    reasons = Counter(t["reason"] for t in kept)
    print("end reasons kept:", dict(reasons))
    models = Counter(t["model"] for t in kept)
    print("models kept:", dict(models.most_common(8)))
    with_stated = sum(1 for t in kept if stated_col[id(t)][0] is not None)
    print(f"rows with a stated estimate: {with_stated}")
    print(f"CSV: {OUT_CSV}")


if __name__ == "__main__":
    main()
