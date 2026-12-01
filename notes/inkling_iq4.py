#!/usr/bin/env python3
"""PART 1: UD-IQ4_XS fit, accuracy (2 launches x 3 markers + code + prose) with/without ISTA drafter, c131072 if N<=4. Resumable."""
import os, subprocess, sys

HOME = os.path.expanduser("~")
RESULTS = f"{HOME}/local-llm-lab/notes/2026-11-30-inkling-sweep.md"
MULTI = f"{HOME}/local-llm-lab/notes/inkling_run_multi.py"
TABLE = ("| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | "
         "draft_n | accepted | acc | finish | correct | survived | log |\n"
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")
if "### PART 1 — UD-IQ4_XS" not in open(RESULTS).read():
    open(RESULTS, "a").write(
        "\n### PART 1 — UD-IQ4_XS (unsloth, 15,733,756,512 bytes)\n"
        "Same flags as the GSQ reference, c65536 -ub 128. Fit: N=0,1,... until the marker survives (tag iq4-ub128). "
        "Accuracy: 2 launches x (marker x3 + code + prose), cache_prompt=false, without (iq4-ub128-nodraft) and with ISTA drafter on GPU "
        "(iq4-ub128-ista, N raised by 1 up to +3 if it does not fit). c131072 -ub 64 + ISTA only if N <= 4.\n"
        "Keep rule (written by Juan before results): keep only if 6/6 AND c65536 gen within 25% of the GSQ reference.\n\n" + TABLE)

def row(tag, n, ctx, run, w):
    k = f"| {tag} | {n} | {ctx} | {run} | {w} |"
    for line in open(RESULTS):
        if line.startswith(k): return line.split("|")
    return None

def launch(tag, n, ctx, run, workloads, extra):
    if any(row(tag, n, ctx, run, w) is None for w in workloads):
        subprocess.run([sys.executable, MULTI, "--tag", tag, "--n", str(n), "--ctx", str(ctx), "--run", str(run),
                        "--workloads", ",".join(workloads), "--model", "iq4"] + extra, check=True)
    ok = all(row(tag, n, ctx, run, w)[18].strip().startswith("y") for w in workloads)
    print(f"== {tag} N{n} c{ctx} run{run}: {'PASS' if ok else 'FAIL'}", flush=True)
    return ok

def note(t):
    if t not in open(RESULTS).read(): open(RESULTS, "a").write("\n" + t + "\n\n" + TABLE)
    print(t, flush=True)

C = 65536
W = ["marker#1", "marker#2", "marker#3", "code", "prose"]
U128 = ["--ub", "128"]
n = 0
while n <= 24 and not launch("iq4-ub128", n, C, 1, ["marker"], U128): n += 1
if n > 24: note("**IQ4_XS: nothing fits at c65536 -ub 128**"); sys.exit(1)
note(f"**IQ4_XS fits c65536 -ub 128 at N={n} (no drafter)**")
for run in (1, 2): launch("iq4-ub128-nodraft", n, C, run, W, U128)
D = U128 + ["--draft", "--dmodel", "ista"]
nd = None
for m in range(n, n + 4):
    if launch("iq4-ub128-ista", m, C, 1, W, D): nd = m; break
if nd is None:
    note(f"**IQ4_XS + ISTA drafter does not fit at N={n}..{n+3}**")
else:
    launch("iq4-ub128-ista", nd, C, 2, W, D)
    note(f"**IQ4_XS + ISTA drafter fits at N={nd}**")
# c131072 -ub 64 with drafter (reference style), only N <= 4
D64 = ["--ub", "64", "--draft", "--dmodel", "ista"]
M3 = ["marker#1", "marker#2", "marker#3"]
for m in range(0, 5):
    if launch("iq4-ub64-ista", m, 131072, 1, M3, D64):
        launch("iq4-ub64-ista", m, 131072, 2, M3, D64)
        note(f"**IQ4_XS c131072 -ub 64 + ISTA fits at N={m}**"); break
else:
    note("**IQ4_XS c131072 -ub 64 + ISTA: no fit at N<=4, skipped**")
print("DONE", flush=True)
