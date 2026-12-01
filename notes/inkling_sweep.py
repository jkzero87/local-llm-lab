#!/usr/bin/env python3
"""Drive the Inkling 2 Mini --n-cpu-moe search for Q4 then Q8; resumable from the results file."""
import os, subprocess, sys

HOME = os.path.expanduser("~")
RESULTS = f"{HOME}/local-llm-lab/notes/2026-11-30-inkling-sweep.md"
ONE = f"{HOME}/local-llm-lab/notes/inkling_run_one.py"
L = 24

def recorded(q, ctx, n, run):
    key = f"| {q} | {ctx} | {n} | {run} |"
    for line in open(RESULTS):
        if line.startswith(key):
            return line.split("|")[13].strip().startswith("y")
    return None

def result(q, ctx, n, run):
    r = recorded(q, ctx, n, run)
    if r is None:
        subprocess.run([sys.executable, ONE, q, str(n), str(ctx), str(run)], check=True)
        r = recorded(q, ctx, n, run)
    print(f"== {q} c{ctx} N{n} run{run}: {'PASS' if r else 'FAIL'}", flush=True)
    return r

def note(text):
    if text not in open(RESULTS).read():
        with open(RESULTS, "a") as f: f.write(text + "\n")
    print(text, flush=True)

def certify(q, ctx, n, step):
    while n <= L:
        if result(q, ctx, n, 1) and result(q, ctx, n, 2):
            note(f"\n**CERTIFIED {q} c{ctx}: --n-cpu-moe {n}** (two launches passed)\n")
            return n
        n += step
    note(f"\n**{q} c{ctx}: no certified N up to {L}**\n")
    return None

for q in ("Q4", "Q8"):
    if not result(q, 32768, L, 1):
        note(f"\n**{q}: N={L} (all experts on CPU) FAILED — arch/flag problem, stopping.**\n"); sys.exit(1)
    n = L
    while n - 4 >= 0 and result(q, 32768, n - 4, 1):
        n -= 4
    fail = n - 4
    lowest = n
    if fail >= 0:
        for m in range(fail + 1, n):
            if result(q, 32768, m, 1):
                lowest = m; break
    c = certify(q, 32768, lowest, 1)
    if c is not None:
        certify(q, 65536, c, 2)
print("DONE", flush=True)
