#!/usr/bin/env python3
# Usage: tools/token_stats.py [--days N]   (default N=60)
# Scans ~/.local/share/deepseek-harness/sessions read-only, writes
# scratch/token_stats.csv and prints token summary tables.
"""Read-only measurement of DSH session token usage.

Scans ~/.local/share/deepseek-harness/sessions/**/session*.jsonl* (zstd)
for sessions with activity in the last N days (default 60), writes one row per session
to scratch/token_stats.csv, and prints summary tables.
Never modifies any session log.
"""
import argparse
import csv
import glob
import json
import os
import statistics
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HOME = Path.home()
SESS_GLOB = str(HOME / ".local/share/deepseek-harness/sessions/*/*/session*.jsonl*")
OUT_CSV = Path(__file__).resolve().parent.parent / "scratch" / "token_stats.csv"

FILES = sorted(set(glob.glob(SESS_GLOB)))


def load_session(path):
    """Return dict of stats for one session file, or None if unusable."""
    try:
        proc = subprocess.run(
            ["timeout", "10", "zstd", "-dc", path],
            capture_output=True, timeout=15, check=True,
        )
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        return None
    st = {"id": Path(path).parent.name, "file": path, "cwd": None,
          "created": None, "turns": 0, "steps": 0, "tool_calls": 0,
          "input": 0, "cached": 0, "uncached": 0, "output": 0,
          "peak_input": 0, "compactions": 0}
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = ev.get("type", "")
        if t == "session":
            st["cwd"] = ev.get("cwd")
            st["id"] = ev.get("id") or st["id"]
            ca = ev.get("createdAt")
            if isinstance(ca, (int, float)):
                # epoch seconds or milliseconds
                ts = ca / 1000 if ca > 1e11 else ca
                st["created"] = datetime.fromtimestamp(ts, timezone.utc)
            elif isinstance(ca, str) and ca:
                try:
                    st["created"] = datetime.fromisoformat(ca.replace("Z", "+00:00"))
                except ValueError:
                    st["created"] = None
        elif t == "turn/start":
            st["turns"] += 1
        elif t == "step/start":
            st["steps"] += 1
        elif t == "tool/call":
            st["tool_calls"] += 1
        elif t == "compaction/summary":
            st["compactions"] += 1
        elif t == "assistant/message":
            u = (ev.get("data") or {}).get("usage")
            if isinstance(u, dict):
                # log semantics: totalTokens = inputTokens (uncached)
                # + cacheReadTokens (cached) + outputTokens
                unc = u.get("inputTokens") or 0
                ct = u.get("cacheReadTokens") or 0
                ot = u.get("outputTokens") or 0
                st["cached"] += ct
                st["uncached"] += unc
                st["input"] += unc + ct
                st["output"] += ot
                if unc + ct > st["peak_input"]:
                    st["peak_input"] = unc + ct
    if st["created"] is None:
        # fallback: file mtime
        st["created"] = datetime.fromtimestamp(os.path.getmtime(path), timezone.utc)
    return st


def within_window(st, cutoff):
    return st["created"] is not None and st["created"] >= cutoff


def pct(n, d):
    return 100.0 * n / d if d else 0.0


def p90(vals):
    vals = sorted(vals)
    if not vals:
        return 0
    k = 0.9 * (len(vals) - 1)
    lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


NUMCOLS = ["turns", "steps", "tool_calls", "input", "cached",
           "uncached", "output", "peak_input", "compactions"]


def summary_rows(rows, label):
    out = []
    for c in NUMCOLS:
        vals = [r[c] for r in rows]
        out.append([label, c, len(vals),
                    statistics.median(vals) if vals else 0,
                    round(p90(vals), 1), max(vals) if vals else 0])
    return out


def main():
    ap = argparse.ArgumentParser(
        description="Per-session token usage from DSH session logs (read-only).")
    ap.add_argument("--days", type=int, default=60,
                    help="window in days, counted back from now (default: 60)")
    args = ap.parse_args()
    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)

    skipped, sessions = [], []
    for path in FILES:
        st = load_session(path)
        if st is None:
            skipped.append(path)
            continue
        if not within_window(st, cutoff):
            continue
        sessions.append(st)

    for s in sessions:
        s["total"] = s["input"] + s["output"]

    # --- CSV ---
    with open(OUT_CSV, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["session_id", "project", "created", "turns", "steps",
                    "tool_calls", "input_tokens", "cached_input_tokens",
                    "uncached_input_tokens", "output_tokens",
                    "peak_input_tokens", "compactions", "skipped"])
        for s in sorted(sessions, key=lambda x: -x["total"]):
            w.writerow([s["id"], s["cwd"], s["created"].date(), s["turns"],
                        s["steps"], s["tool_calls"], s["input"], s["cached"],
                        s["uncached"], s["output"], s["peak_input"],
                        s["compactions"], ""])
        for p in skipped:
            w.writerow([Path(p).parent.name, "", "", "", "", "", "", "", "",
                        "", "", "", 1])

    # --- STEP 3 tables ---
    print(f"SESSIONS SCANNED: {len(FILES)}  IN-WINDOW: {len(sessions)}  SKIPPED: {len(skipped)}")
    for p in skipped:
        print("  skipped:", p)

    print("\n== OVERALL SUMMARY (median / p90 / max) ==")
    print(f"{'column':<16}{'n':>5}{'median':>12}{'p90':>12}{'max':>12}")
    for row in summary_rows(sessions, "all"):
        _, col, n, med, p9, mx = row
        print(f"{col:<16}{n:>5}{med:>12}{p9:>12}{mx:>12}")
    tin = sum(s["input"] for s in sessions)
    tca = sum(s["cached"] for s in sessions)
    tout = sum(s["output"] for s in sessions)
    tunc = sum(s["uncached"] for s in sessions)
    ncomp = sum(1 for s in sessions if s["compactions"] > 0)
    print(f"window: last {args.days} days")
    print(f"overall cache hit %: {pct(tca, tin):.1f}  (cached {tca} / input {tin})")
    print(f"sessions with >=1 compaction: {ncomp}/{len(sessions)} = {pct(ncomp, len(sessions)):.1f}%")
    print(f"total output tokens: {tout}")
    print(f"total uncached input tokens: {tunc}")

    print("\n== GROUPED BY TURNS ==")
    groups = {
        "0 turns": [s for s in sessions if s["turns"] == 0],
        "1 turn": [s for s in sessions if s["turns"] == 1],
        "2-5 turns": [s for s in sessions if 2 <= s["turns"] <= 5],
        "6+ turns": [s for s in sessions if s["turns"] >= 6],
    }
    print(f"{'group':<12}{'n':>4}{'med_turns':>10}{'med_total':>12}{'p90_total':>12}{'max_total':>12}")
    for g, rows in groups.items():
        tots = [s["total"] for s in rows]
        print(f"{g:<12}{len(rows):>4}"
              f"{statistics.median([s['turns'] for s in rows]) if rows else 0:>10}"
              f"{statistics.median(tots) if tots else 0:>12.0f}"
              f"{p90(tots):>12.0f}{max(tots) if tots else 0:>12}")

    print("\n== TOP 5 PROJECTS BY TOTAL TOKENS ==")
    proj = {}
    for s in sessions:
        proj.setdefault(s["cwd"] or "?", []).append(s)
    ranked = sorted(proj.items(), key=lambda kv: -sum(x["total"] for x in kv[1]))
    print(f"{'project':<45}{'sessions':>9}{'total_tokens':>15}")
    for p, rows in ranked[:5]:
        print(f"{p:<45}{len(rows):>9}{sum(x['total'] for x in rows):>15}")

    print("\n== TOP 3 SESSIONS BY TOTAL TOKENS ==")
    print(f"{'id':<45}{'project':<35}{'turns':>6}{'steps':>7}{'total':>10}{'comp':>6}")
    for s in sorted(sessions, key=lambda x: -x["total"])[:3]:
        print(f"{s['id']:<45}{(s['cwd'] or '?'):<35}{s['turns']:>6}{s['steps']:>7}"
              f"{s['total']:>10}{s['compactions']:>6}")

    print(f"\nCSV: {OUT_CSV}")


if __name__ == "__main__":
    main()
