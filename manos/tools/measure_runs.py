#!/usr/bin/env python3
"""One-off measurement: where time goes in past manos runs. Read-only over manos/runs/*.

For every run folder with both meta.json and transcript.jsonl it computes: total
seconds (meta start_ts -> end_ts), tool calls (tool_call events), orientation
calls (the leading run of biblioteca/recall/todo/file-read calls before the
first other call), effort (meta, else "high/xhigh unknown") and status, then
prints a summary table, the same split by effort where known, and the 5 slowest
runs with their first prompt line.

Timestamp caveat (2026-12-10): NO event kind in transcript.jsonl (session,
status, thinking, text, tool_call, tool_result, final, error) carries a
timestamp — checked across every run. Seconds inside tool calls vs outside
(model thinking/writing), and orientation seconds, therefore cannot be
computed; they are reported as n/a. Nothing is guessed: only meta.json totals
are used.

Usage: python manos/tools/measure_runs.py  (prints to stdout)
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

RUNS = Path(__file__).resolve().parents[1] / "runs"
ORIENTATION_TOOLS = {"recall", "recall_index", "todo_write", "read"}


def is_orientation(tool: str | None) -> bool:
    tool = tool or ""
    return tool in ORIENTATION_TOOLS or tool.startswith("mcp__biblioteca__")


def p75(values: list[float]) -> float:
    return statistics.quantiles(sorted(values), n=4, method="inclusive")[2]


def first_prompt_line(run_dir: Path) -> str:
    """First non-empty prompt line that is not a "Today is ..." date line."""
    path = run_dir / "prompt.txt"
    if not path.exists():
        return "(no prompt.txt)"
    for line in path.read_text(errors="replace").splitlines():
        line = line.strip()
        if line and not line.startswith("Today is"):
            return line if len(line) <= 120 else line[:120] + "…"
    return "(empty prompt)"


def measure() -> list[dict]:
    rows: list[dict] = []
    for run_dir in sorted(RUNS.iterdir()):
        meta_path, transcript = run_dir / "meta.json", run_dir / "transcript.jsonl"
        if not (meta_path.exists() and transcript.exists()):
            continue
        meta = json.loads(meta_path.read_text())
        start_ts, end_ts = meta.get("start_ts"), meta.get("end_ts")
        if start_ts is None or end_ts is None:
            print(f"note: {run_dir.name}: meta.json without start_ts/end_ts; skipped", file=sys.stderr)
            continue
        tools: list[str] = []
        with transcript.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("type") == "tool_call":
                    tools.append(event.get("tool"))
        orientation = 0
        for tool in tools:
            if is_orientation(tool):
                orientation += 1
            else:
                break
        rows.append({
            "task_id": run_dir.name,
            "total_s": end_ts - start_ts,
            "tool_calls": len(tools),
            "orientation_calls": orientation,
            "effort": meta.get("effort") or "high/xhigh unknown",
            "status": meta.get("status"),
            "asked": first_prompt_line(run_dir),
        })
    return rows


def main() -> None:
    rows = measure()
    if not rows:
        print("no runs with both meta.json and transcript.jsonl found", file=sys.stderr)
        raise SystemExit(1)
    totals = [r["total_s"] for r in rows]
    calls = [r["tool_calls"] for r in rows]
    orientation = [r["orientation_calls"] for r in rows]
    known_effort = [r for r in rows if r["effort"] != "high/xhigh unknown"]

    print(f"# manos run timing — 2026-12-10")
    print(f"Runs measured: {len(rows)} (folders under manos/runs with meta.json + transcript.jsonl)")
    print()
    print("## Timestamp caveat")
    print()
    print("No event kind in transcript.jsonl carries a timestamp (session, status, thinking,")
    print("text, tool_call, tool_result, final, error — checked across every run). Seconds")
    print("inside tool calls vs outside (model thinking/writing), and orientation seconds,")
    print("cannot be computed from the transcripts; they are reported as n/a below. Only the")
    print("meta.json totals (start_ts -> end_ts) are used. Nothing is guessed.")
    print()
    print("## Summary")
    print()
    print("| metric | value |")
    print("|---|---|")
    print(f"| runs | {len(rows)} |")
    print(f"| total seconds, median | {statistics.median(totals):.1f} |")
    print(f"| total seconds, p75 | {p75(totals):.1f} |")
    print(f"| tool calls, median | {statistics.median(calls):.1f} |")
    print("| % time in model (median) | n/a — no event timestamps |")
    print("| % time in tools (median) | n/a — no event timestamps |")
    print(f"| orientation calls, median | {statistics.median(orientation):.1f} |")
    print("| orientation seconds, median | n/a — no event timestamps |")
    print()
    print("Orientation = leading calls before the first non-orientation call")
    print("(tools: mcp__biblioteca__*, recall, recall_index, todo_write, read).")
    print()
    print("## By effort (where known)")
    print()
    print(f"{len(known_effort)} of {len(rows)} runs record an effort in meta.json; the rest are \"high/xhigh unknown\".")
    print()
    print("| effort | runs | median total s | median tool calls | median orientation calls |")
    print("|---|---|---|---|---|")
    by_effort: dict[str, list[dict]] = {}
    for row in rows:
        by_effort.setdefault(row["effort"], []).append(row)
    for effort in sorted(by_effort):
        group = by_effort[effort]
        print(f"| {effort} | {len(group)} | {statistics.median([g['total_s'] for g in group]):.1f} "
              f"| {statistics.median([g['tool_calls'] for g in group]):.1f} "
              f"| {statistics.median([g['orientation_calls'] for g in group]):.1f} |")
    print()
    print("## 5 slowest runs")
    print()
    print("| task_id | status | total s | tool calls | orientation calls | first prompt line |")
    print("|---|---|---|---|---|---|")
    for row in sorted(rows, key=lambda r: r["total_s"], reverse=True)[:5]:
        print(f"| {row['task_id']} | {row['status']} | {row['total_s']:.1f} | {row['tool_calls']} "
              f"| {row['orientation_calls']} | {row['asked']} |")


if __name__ == "__main__":
    main()