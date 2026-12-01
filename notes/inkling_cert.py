#!/usr/bin/env python3
"""GSQ IQ3_S + DSpark certification: 2 launches x 3 markers (+ code at c65536) per drafter; resumable."""
import os, subprocess, sys

HOME = os.path.expanduser("~")
RESULTS = f"{HOME}/local-llm-lab/notes/2026-11-30-inkling-sweep.md"
MULTI = f"{HOME}/local-llm-lab/notes/inkling_run_multi.py"
TABLE = ("| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | "
         "draft_n | accepted | acc | finish | correct | survived | log |\n"
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")
if "### GSQ + DSpark certification" not in open(RESULTS).read():
    open(RESULTS, "a").write(
        "\n### GSQ + DSpark certification\n"
        "GSQ IQ3_S, no --n-cpu-moe, drafter on GPU, cache_prompt=false so every marker pays its prefill. "
        "Each launch: marker x3 (+ code x1 at c65536). Certified = both launches survive. "
        "Better drafter rule (written before running): more correct markers out of 6; tie -> higher mean marker gen t/s. "
        "Wrong answers saved to inkling-wrong-<tag>-c<ctx>-run<r>-marker<k>.txt.\n\n" + TABLE)

def rows(tag, ctx):
    out = []
    for line in open(RESULTS):
        if line.startswith(f"| {tag} | 0 | {ctx} |"): out.append(line.split("|"))
    return out

def launch(tag, ctx, run, workloads, extra):
    subprocess.run([sys.executable, MULTI, "--tag", tag, "--n", "0", "--ctx", str(ctx), "--run", str(run),
                    "--workloads", ",".join(workloads), "--model", "gsq", "--draft"] + extra, check=True)

def stats(tag, ctx):
    m = [r for r in rows(tag, ctx) if r[5].strip().startswith("marker")]
    ok = sum(r[17].strip() == "y" for r in m)
    gens = [float(r[12]) for r in m if r[12].strip()]
    return ok, len(m), (sum(gens) / len(gens) if gens else 0.0)

M3 = ["marker#1", "marker#2", "marker#3"]
for d in ("ista", "unsloth"):
    for run in (1, 2):
        launch(f"gsq-ub128-{d}-cert", 65536, run, M3 + ["code"], ["--ub", "128", "--dmodel", d])
s = {d: stats(f"gsq-ub128-{d}-cert", 65536) for d in ("ista", "unsloth")}
best = max(s, key=lambda d: (s[d][0], s[d][2]))
msg = (f"**Drafter choice: {best}** (ista {s['ista'][0]}/{s['ista'][1]} correct, mean marker gen {s['ista'][2]:.1f}; "
       f"unsloth {s['unsloth'][0]}/{s['unsloth'][1]}, {s['unsloth'][2]:.1f})")
if msg not in open(RESULTS).read(): open(RESULTS, "a").write("\n" + msg + "\n\n" + TABLE)
print(msg, flush=True)
for run in (1, 2):
    launch(f"gsq-ub64-{best}-cert", 131072, run, M3, ["--ub", "64", "--dmodel", best])
print("DONE", flush=True)
