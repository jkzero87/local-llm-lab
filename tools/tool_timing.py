#!/usr/bin/env python3
"""Reader for the dsh-tool-timing JSONL: where does the per-call overhead go?

Groups the lines of ~/.local/share/deepseek-harness/tool-timing.jsonl by callId
and, per tool, prints p50/p90 (and max) of every consecutive gap between timing
points plus the per-call total (first point → last point), so the gap holding
the unexplained ~45 ms of a tool call is visible at a glance.

Each line is one point written by plugins/dsh-tool-timing:
  {"callId": ..., "tool": ..., "point": ..., "t": <epoch ms, 3 decimals>}
Points per call, in pipeline order (see plugins/dsh-tool-timing/lib/index.js):
  tool/call, pre-execute-in/out, [approval-in/out], execute-in/out,
  post-execute-in/out, result, tool/result.

Usage: tool_timing.py [path]   (default: the file above; "-" reads stdin)
Read-only: never writes anything.
"""

import json
import math
import sys
from collections import OrderedDict
from pathlib import Path

DEFAULT_FILE = Path.home() / ".local" / "share" / "deepseek-harness" / "tool-timing.jsonl"


def pct(values, p):
    """Percentile with linear interpolation (numpy's default method)."""
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * p / 100.0
    f, c = math.floor(k), math.ceil(k)
    if f == c:
        return s[int(k)]
    return s[f] + (s[c] - s[f]) * (k - f)


def fmt(value):
    return f"{value:12.3f}" if value is not None else "         n/a"


def load(path):
    """Return (calls, malformed): calls maps callId → list of points in time order."""
    text = sys.stdin.read() if str(path) == "-" else Path(path).read_text(encoding="utf-8")
    calls = OrderedDict()
    malformed = 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
            call_id = row["callId"]
            t = float(row["t"])
            point = str(row["point"])
        except (ValueError, KeyError, TypeError):
            malformed += 1
            continue
        calls.setdefault(call_id, []).append((t, point, row.get("tool")))
    for points in calls.values():
        points.sort(key=lambda item: item[0])  # stable: equal t keeps file order
    return calls, malformed


def gaps_of(points):
    """Consecutive (label, delta ms) pairs plus the per-call total.

    `t` values are epoch milliseconds, so deltas are already in ms."""
    gaps = []
    for (t0, p0, _), (t1, p1, _) in zip(points, points[1:]):
        gaps.append((f"{p0}→{p1}", t1 - t0))
    total = (points[-1][0] - points[0][0]) if len(points) > 1 else 0.0
    return gaps, total


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_FILE
    if not path.exists() and str(path) != "-":
        print(f"no timing file at {path} — set DSH_TOOL_TIMING=1 and run a tool call")
        return 1
    calls, malformed = load(path)
    if not calls:
        print("no timing lines yet — set DSH_TOOL_TIMING=1 and run a tool call")
        return 0

    print(f"tool-timing: {len(calls)} calls from {path if str(path) != '-' else 'stdin'}"
          + (f", {malformed} malformed line(s) skipped" if malformed else ""))

    # Per-tool aggregation, in first-seen order.
    per_tool = OrderedDict()
    for points in calls.values():
        tool = next((p[2] for p in reversed(points) if p[2] is not None), "?")
        gaps, total = gaps_of(points)
        entry = per_tool.setdefault(tool, {"calls": 0, "segments": OrderedDict(), "totals": []})
        entry["calls"] += 1
        entry["totals"].append(total)
        for label, delta in gaps:
            entry["segments"].setdefault(label, []).append(delta)

    print("\n== per tool ==")
    for tool, entry in per_tool.items():
        print(f"\n{tool} ({entry['calls']} calls)")
        print(f"  {'segment':38s}{'n':>4s}{'p50':>12s}{'p90':>12s}{'max':>12s}")
        for label, deltas in entry["segments"].items():
            print(f"  {label:38s}{len(deltas):>4d}{fmt(pct(deltas, 50)):>10s}"
                  f"{fmt(pct(deltas, 90)):>10s}{fmt(max(deltas)):>10s}")
        totals = entry["totals"]
        print(f"  {'TOTAL (first→last point)':38s}{len(totals):>4d}{fmt(pct(totals, 50)):>10s}"
              f"{fmt(pct(totals, 90)):>10s}{fmt(max(totals)):>10s}")

    # Overall aggregation across tools, same segments.
    overall = OrderedDict()
    totals = []
    for entry in per_tool.values():
        totals.extend(entry["totals"])
        for label, deltas in entry["segments"].items():
            overall.setdefault(label, []).extend(deltas)
    print("\n== all tools ==")
    print(f"  {'segment':38s}{'n':>4s}{'p50':>12s}{'p90':>12s}{'max':>12s}")
    for label, deltas in overall.items():
        print(f"  {label:38s}{len(deltas):>4d}{fmt(pct(deltas, 50)):>10s}"
              f"{fmt(pct(deltas, 90)):>10s}{fmt(max(deltas)):>10s}")
    print(f"  {'TOTAL (first→last point)':38s}{len(totals):>4d}{fmt(pct(totals, 50)):>10s}"
          f"{fmt(pct(totals, 90)):>10s}{fmt(max(totals)):>10s}")
    return 0


if __name__ == "__main__":
    sys.exit(main())