#!/usr/bin/env python3
"""STEP 1 (DSpark drafter vs none) and STEP 2 (context ceiling) for Q4 Inkling 2 Mini; resumable."""
import os, subprocess, sys

HOME = os.path.expanduser("~")
RESULTS = f"{HOME}/local-llm-lab/notes/2026-11-30-inkling-sweep.md"
MULTI = f"{HOME}/local-llm-lab/notes/inkling_run_multi.py"
HEADER = ("\n## Q4 continuation — DSpark drafter and context ceiling\n"
          "Drafter: dspark-Inkling-2-Mini-Q8_0.gguf, `-md <it> --spec-type draft-dspark -ctkd q8_0 -ctvd q8_0` "
          "(n-max default 3). Workloads: marker (correct=6), code (JIRA dataclass prompt, max_tokens 4096, "
          "correct = largest code block parses with ast and has @dataclass), prose (MoE in 5 sentences, max_tokens 1024). "
          "Winner rule (written before running): drafter wins if the mean of its gen t/s ratios vs no-drafter on marker "
          "and code is > 1. STEP 2 stops when marker gen t/s < 20.\n\n"
          "| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | "
          "draft_n | accepted | acc | finish | correct | survived | log |\n"
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")
if "## Q4 continuation" not in open(RESULTS).read():
    open(RESULTS, "a").write(HEADER)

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

def gen(tag, n, ctx, run, w): return float(row(tag, n, ctx, run, w)[12])

def note(t):
    if t not in open(RESULTS).read(): open(RESULTS, "a").write("\n" + t + "\n")
    print(t, flush=True)

ALL = ["marker", "code", "prose"]
C = 65536
# STEP 1: fit drafter
fit = None
for ngld in (None, "0"):
    for n in range(6, 9):
        tag = "dspark" if ngld is None else "dspark-ngld0"
        extra = ["--draft"] + (["--ngld", ngld] if ngld else [])
        if launch(tag, n, C, 1, ALL, extra): fit = (tag, n, extra); break
    if fit: break
if not fit:
    note("**DSpark drafter did not fit at N 6–8, with or without -ngld 0.**"); sys.exit(1)
dtag, N, dextra = fit
launch("nodraft", N, C, 1, ALL, [])
best = (dtag, dextra, gen(dtag, N, C, 1, "code"))
for k in (5, 7):
    t = f"{dtag}-nmax{k}"
    if launch(t, N, C, 1, ["code"], dextra + ["--nmax", str(k)]):
        g = gen(t, N, C, 1, "code")
        if g > best[2]: best = (t, dextra + ["--nmax", str(k)], g)
btag, bextra, _ = best
# certify the best drafter config with a second launch on the marker
if btag != dtag:
    launch(btag, N, C, 1, ["marker"], bextra)
cert = launch(btag, N, C, 2, ["marker"], bextra)
note(f"**Drafter best: {btag} at N={N} c{C}; certified={'y' if cert else 'n'}**")

ratio = (gen(btag, N, C, 1, "marker") / gen("nodraft", N, C, 1, "marker")
         + gen(btag, N, C, 1, "code") / gen("nodraft", N, C, 1, "code")) / 2
if ratio > 1 and cert:
    wtag, wextra = btag, bextra
else:
    wtag, wextra = "nodraft", []
note(f"**STEP 1 winner: {wtag} (mean gen ratio drafter/no-drafter = {ratio:.2f})**")

# STEP 2: context ceiling
n = N if wtag != "nodraft" else 6
for ctx in (131072, 262144):
    found = None
    while n <= 24:
        if launch(wtag, n, ctx, 1, ["marker"], wextra):
            g = gen(wtag, n, ctx, 1, "marker")
            if g < 20:
                note(f"**{wtag} c{ctx}: survives at N={n} but marker gen {g:.2f} t/s < 20 — limit reached**")
                found = "limit"; break
            if launch(wtag, n, ctx, 2, ["marker"], wextra):
                note(f"**CERTIFIED {wtag} c{ctx}: --n-cpu-moe {n}** (gen {g:.2f} t/s)")
                found = n; break
        n += 2
    if found in (None, "limit"):
        if found is None: note(f"**{wtag} c{ctx}: nothing survived up to N=24**")
        break
print("DONE", flush=True)
