#!/usr/bin/env python3
"""Split the execute step of bash tool calls into launch / command / teardown.

dsh-tool-timing logs `execute-in` and `execute-out` for every tool call
(epoch ms from performance.timeOrigin + performance.now()). A probe command
run through the bash tool records bash's own clock ($EPOCHREALTIME, no fork)
at its first and last statement and appends "<start> <end>" (seconds) to a
markers file:

    s=$EPOCHREALTIME; e=$EPOCHREALTIME; printf '%s %s\\n' "$s" "$e" >> MARKERS

Each marker is matched to the one call whose execute window contains it, and
the window is split into:

    launch   = execute-in  -> marker start  (spawn chain until bash runs the script)
    command  = start       -> end
    teardown = end         -> execute-out   (bash exit until dsh sees the result;
                                             includes the ~0.1 ms printf append)

The two clocks are Electron's monotonic-based timeOrigin and the system
realtime clock. A negative launch or teardown means they disagree; such
markers are reported and left out of the statistics.

Usage: tool_timing_split.py MARKERS [timing.jsonl]
"""
import json
import sys
from pathlib import Path

DEFAULT_FILE = Path.home() / ".local" / "share" / "deepseek-harness" / "tool-timing.jsonl"


def nearest_rank(values, q):
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, -(-len(ordered) * q // 100) - 1))
    return ordered[int(index)]


def load_windows(path):
    points = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        points.setdefault(row["callId"], {})[row["point"]] = (row["t"], row.get("tool"))
    windows = []
    for call_id, by_point in points.items():
        if "execute-in" in by_point and "execute-out" in by_point:
            windows.append((by_point["execute-in"][0], by_point["execute-out"][0], call_id, by_point["execute-in"][1]))
    return windows


def main(argv):
    if len(argv) < 2:
        print(__doc__.strip().splitlines()[-1])
        return 2
    markers = Path(argv[1])
    timing = Path(argv[2]) if len(argv) > 2 else DEFAULT_FILE
    windows = load_windows(timing)
    rows, problems = [], []
    for number, line in enumerate(markers.read_text().splitlines(), 1):
        if not line.strip():
            continue
        start, end = (float(value) * 1000 for value in line.split())
        hits = [w for w in windows if w[0] <= start <= w[1]]
        if len(hits) != 1:
            problems.append(f"marker {number}: {len(hits)} matching calls")
            continue
        t_in, t_out, call_id, tool = hits[0]
        launch, command, teardown = start - t_in, end - start, t_out - end
        if teardown < 0:
            problems.append(f"marker {number} ({call_id}): negative teardown {teardown:.3f} ms")
            continue
        rows.append((call_id, tool, launch, command, teardown, t_out - t_in))
    print(f"tool-timing split: {len(rows)} matched markers from {markers}")
    print(f"  {'callId':<28} {'tool':<6} {'launch':>9} {'command':>9} {'teardown':>9} {'execute':>9}")
    for call_id, tool, launch, command, teardown, total in rows:
        print(f"  {call_id[:28]:<28} {str(tool):<6} {launch:9.3f} {command:9.3f} {teardown:9.3f} {total:9.3f}")
    if rows:
        print(f"\n  {'segment (ms)':<12} {'n':>3} {'p50':>9} {'p90':>9} {'max':>9}")
        for label, column in (("launch", 2), ("command", 3), ("teardown", 4), ("execute", 5)):
            values = [row[column] for row in rows]
            print(f"  {label:<12} {len(values):>3} {nearest_rank(values, 50):9.3f} "
                  f"{nearest_rank(values, 90):9.3f} {max(values):9.3f}")
    for problem in problems:
        print("WARNING:", problem)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
