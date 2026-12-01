#!/usr/bin/env python3
"""Inkling 2 Mini new plan: STEP A (-ub on Q4), B (GSQ IQ3_S), C (Q4 131072 -ub 64), D (DSpark on winners). Resumable."""
import os, subprocess, sys, time

HOME = os.path.expanduser("~")
RESULTS = f"{HOME}/local-llm-lab/notes/2026-11-30-inkling-sweep.md"
MULTI = f"{HOME}/local-llm-lab/notes/inkling_run_multi.py"
GSQ = f"{HOME}/models/Inkling-2-Mini/Inkling-2-Mini-GSQ-RCO-IQ3_S.gguf"
TABLE = ("| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | "
         "draft_n | accepted | acc | finish | correct | survived | log |\n"
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")

def section(title, text):
    if title not in open(RESULTS).read():
        open(RESULTS, "a").write(f"\n### {title}\n{text}\n\n{TABLE}")

def note(t):
    if t not in open(RESULTS).read(): open(RESULTS, "a").write("\n" + t + "\n")
    print(t, flush=True)

def row(tag, n, ctx, run, w):
    k = f"| {tag} | {n} | {ctx} | {run} | {w} |"
    for line in open(RESULTS):
        if line.startswith(k): return line.split("|")
    return None

def launch(tag, n, ctx, run, workloads, extra):
    if any(row(tag, n, ctx, run, w) is None for w in workloads):
        subprocess.run([sys.executable, MULTI, "--tag", tag, "--n", str(n), "--ctx", str(ctx), "--run", str(run),
                        "--workloads", ",".join(workloads)] + extra, check=True)
    ok = all(row(tag, n, ctx, run, w)[18].strip().startswith("y") for w in workloads)
    print(f"== {tag} N{n} c{ctx} run{run} {workloads}: {'PASS' if ok else 'FAIL'}", flush=True)
    return ok

def gen(tag, n, ctx, run=1, w="marker"): return float(row(tag, n, ctx, run, w)[12])

def certify(tag, n, ctx, extra, step=1, ceiling=24, min_gen=None):
    """Lowest N >= n passing two launches; None if nothing up to ceiling; 'limit' if gen < min_gen."""
    while n <= ceiling:
        if launch(tag, n, ctx, 1, ["marker"], extra):
            if min_gen is not None and gen(tag, n, ctx) < min_gen:
                note(f"**{tag} c{ctx}: survives at N={n} but marker gen {gen(tag, n, ctx):.2f} t/s < {min_gen} — limit**")
                return "limit"
            if launch(tag, n, ctx, 2, ["marker"], extra):
                note(f"**CERTIFIED {tag} c{ctx}: N={n}** (marker gen {gen(tag, n, ctx):.2f} t/s, prefill {row(tag, n, ctx, 1, 'marker')[10].strip()} t/s)")
                return n
        n += step
    note(f"**{tag} c{ctx}: nothing certified up to N={ceiling}**")
    return None

def lowest_down(tag, start, ctx, extra):
    """Step down by 1 from start until the marker fails; return the lowest passing N (stepping up if start fails)."""
    n = start
    if not launch(tag, n, ctx, 1, ["marker"], extra):
        while n < 24:
            n += 1
            if launch(tag, n, ctx, 1, ["marker"], extra): return n
        return None
    while n - 1 >= 0 and launch(tag, n - 1, ctx, 1, ["marker"], extra):
        n -= 1
    return n

C = 65536
# STEP A
section("STEP A — Q4_K_XL -ub effect at c65536",
        "Tags q4-ub128 / q4-ub64; N steps down by 1 from 6; N=0 means no --n-cpu-moe. The -ub 256 baseline is tag `nodraft` N=6 above.")
A = {256: ("nodraft", 6, [])}
for ub in (128, 64):
    tag, extra = f"q4-ub{ub}", ["--model", "q4", "--ub", str(ub)]
    lo = lowest_down(tag, 6, C, extra)
    n = certify(tag, lo, C, extra) if lo is not None else None
    if isinstance(n, int): A[ub] = (tag, n, extra)
bestA_ub = max(A, key=lambda u: gen(A[u][0], A[u][1], C))
note(f"**STEP A best: -ub {bestA_ub} ({A[bestA_ub][0]} N={A[bestA_ub][1]}, marker gen {gen(A[bestA_ub][0], A[bestA_ub][1], C):.2f} t/s)**")

# STEP B
while not os.path.exists(GSQ):
    print("waiting for GSQ download", flush=True); time.sleep(30)
section("STEP B — GSQ-RCO IQ3_S (ISTA-DASLab)",
        "Tags gsq-ub<U>; N=0 = no --n-cpu-moe, raised by 1 until the marker survives. Best 65536 config = higher marker gen t/s.")
B = {}
for ctx, ub in ((32768, 256), (65536, 128), (65536, 64), (131072, 64)):
    tag, extra = f"gsq-ub{ub}", ["--model", "gsq", "--ub", str(ub)]
    n = 0
    while n <= 24 and not launch(tag, n, ctx, 1, ["marker"], extra): n += 1
    if n <= 24: B[(ctx, ub)] = (tag, n, extra)
b65 = [k for k in B if k[0] == C]
cB = {}
if b65:
    k = max(b65, key=lambda k: gen(B[k][0], B[k][1], C))
    r = certify(B[k][0], B[k][1], C, B[k][2])
    if isinstance(r, int): cB[C] = (B[k][0], r, B[k][2])
if (131072, 64) in B:
    t, n, e = B[(131072, 64)]
    r = certify(t, n, 131072, e)
    if isinstance(r, int): cB[131072] = (t, r, e)

# STEP C
section("STEP C — Q4_K_XL c131072 -ub 64", "Tag q4-ub64 at ctx 131072; N starts at the STEP A -ub 64 N, +2 until the marker survives; stop if gen < 20 t/s.")
startC = A[64][1] if 64 in A else 6
certify("q4-ub64", startC, 131072, ["--model", "q4", "--ub", "64"], step=2, min_gen=20)

# STEP D
section("STEP D — DSpark on the winners", "Same N/ctx/-ub with and without the drafter; --spec-draft-n-ubatch = -ub; draft on GPU first, else -ngld 0.")
ALL = ["marker", "code", "prose"]
# Q4 winner: unsloth drafter, GPU first, else -ngld 0
t, n, e = A[bestA_ub]
base, e = f"q4-ub{bestA_ub}", ["--model", "q4", "--ub", str(bestA_ub)]
if base == "q4-ub256":   # rows from the paused STEP 1 already cover this config
    nod, dgpu, d0 = "nodraft", "dspark", "dspark-ngld0"
else:
    nod, dgpu, d0 = f"{base}-nodraft", f"{base}-dspark", f"{base}-dspark-ngld0"
launch(nod, n, C, 1, ALL, e)
if not launch(dgpu, n, C, 1, ALL, e + ["--draft"]):
    launch(d0, n, C, 1, ALL, e + ["--draft", "--ngld", "0"])
# GSQ winner (addendum): both drafters on GPU; raise N by 1 up to +3 if neither fits; then -ngld 0
if C in cB:
    base, n0, e = cB[C]
    DR = ("unsloth", "ista")
    fitN = None
    for n in range(n0, n0 + 4):
        ok = [launch(f"{base}-dspark-{d}", n, C, 1, ALL, e + ["--draft", "--dmodel", d]) for d in DR]
        if any(ok): fitN = n; break
    if fitN is not None:
        launch(f"{base}-nodraft", fitN, C, 1, ALL, e)
    else:
        launch(f"{base}-nodraft", n0, C, 1, ALL, e)
        for d in DR:
            launch(f"{base}-dspark-{d}-ngld0", n0, C, 1, ALL, e + ["--draft", "--dmodel", d, "--ngld", "0"])
print("DONE", flush=True)
