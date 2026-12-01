#!/usr/bin/env python3
"""Launch Q4 Inkling 2 Mini once, run one or more workloads, append one row per workload, kill, wait VRAM.

Usage: inkling_run_multi.py --tag T [--model q4|gsq] [--ub U] --n N (0 = no --n-cpu-moe) --ctx C --run R --workloads marker,code,prose [--nmax K] [--draft] [--ngld X]
Skips when every workload row for (tag, run) is already recorded. Prints PASS/FAIL/SKIP last.
"""
import argparse, ast, json, os, re, signal, subprocess, threading, time, urllib.request

HOME = os.path.expanduser("~")
BIN = f"{HOME}/llama.cpp-inkling/build/bin/llama-server"
MODELS = {"q4": f"{HOME}/models/Inkling-2-Mini/Inkling-2-Mini-UD-Q4_K_XL.gguf",
          "gsq": f"{HOME}/models/Inkling-2-Mini/Inkling-2-Mini-GSQ-RCO-IQ3_S.gguf",
          "iq4": f"{HOME}/models/Inkling-2-Mini/Inkling-2-Mini-UD-IQ4_XS.gguf"}
DRAFTS = {"unsloth": f"{HOME}/models/Inkling-2-Mini/dspark-Inkling-2-Mini-Q8_0.gguf",
          "ista": f"{HOME}/models/Inkling-2-Mini/dspark-Inkling-2-Mini-Q8_0-ISTA.gguf"}
RESULTS = f"{HOME}/local-llm-lab/notes/2026-11-30-inkling-sweep.md"
OUTDIR = f"{HOME}/logs/inkling_outputs"
PORT = 8093
PROMPTS = {
    "code": ("Write a Python function that parses an Apache JIRA issue JSON (fields: key, summary, status, "
             "created, resolutiondate, comments[]) into a dataclass, with type hints and docstrings.", 4096),
    "prose": ("Explain in 5 sentences what a mixture-of-experts model is.", 1024),
}

ap = argparse.ArgumentParser()
ap.add_argument("--tag", required=True); ap.add_argument("--n", type=int, required=True)
ap.add_argument("--ctx", type=int, required=True); ap.add_argument("--run", type=int, required=True)
ap.add_argument("--workloads", required=True); ap.add_argument("--nmax", type=int)
ap.add_argument("--draft", action="store_true"); ap.add_argument("--ngld")
ap.add_argument("--dmodel", default="unsloth", choices=DRAFTS)
ap.add_argument("--model", default="q4", choices=MODELS); ap.add_argument("--ub", type=int, default=256)
a = ap.parse_args()
workloads = a.workloads.split(",")

def vram():
    return int(subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used",
                                        "--format=csv,noheader,nounits"]).split()[0])

def wait_free():
    while vram() >= 500: time.sleep(3)

def key(w): return f"| {a.tag} | {a.n} | {a.ctx} | {a.run} | {w} |"
text = open(RESULTS).read()
if all(key(w) in text for w in workloads):
    print("SKIP already recorded"); raise SystemExit(0)

wait_free()
os.makedirs(OUTDIR, exist_ok=True)
base = f"{HOME}/logs/inkling_{a.tag}_c{a.ctx}_N{a.n}" + ("" if a.run == 1 else f"_r{a.run}")
log, i = base + ".log", 2
while os.path.exists(log): log = f"{base}_{i}.log"; i += 1

cmd = [BIN, "-m", MODELS[a.model], "-ngl", "99"] + (["--n-cpu-moe", str(a.n)] if a.n > 0 else []) + ["-fa", "on", "-c", str(a.ctx),
       "-ub", str(a.ub), "-ctk", "q8_0", "-ctv", "q8_0", "-t", "6", "--parallel", "1",
       "--reasoning-effort", "medium", "--port", str(PORT)]
if a.draft:
    cmd += ["-md", DRAFTS[a.dmodel], "--spec-type", "draft-dspark", "-ctkd", "q8_0", "-ctvd", "q8_0"]
    if a.nmax: cmd += ["--spec-draft-n-max", str(a.nmax)]
    if a.ngld is not None: cmd += ["-ngld", a.ngld]
    cmd += ["--spec-draft-n-ubatch", str(a.ub)]
print("CMD:", " ".join(cmd)); print("LOG:", log, flush=True)
proc = subprocess.Popen(cmd, stdout=open(log, "w"), stderr=subprocess.STDOUT, start_new_session=True)

peak = [0]; stop = threading.Event()
def sampler():
    while not stop.is_set():
        try: peak[0] = max(peak[0], vram())
        except Exception: pass
        time.sleep(0.5)
threading.Thread(target=sampler, daemon=True).start()

def health():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=5) as r: return r.status
    except Exception: return None

def judge(w, content):
    if w == "marker":
        return "y" if re.fullmatch(r"\D*\b6\b\D*", content.strip()) else "n"
    if w == "code":
        blocks = re.findall(r"```(?:python)?\n(.*?)```", content, re.S)
        src = max(blocks, key=len) if blocks else ""
        try: ast.parse(src); parsed = True
        except SyntaxError: parsed = False
        return "y" if parsed and "@dataclass" in src and "def " in src else f"n (parsed={parsed}, blocks={len(blocks)})"
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", content.strip()) if s]
    return f"{len(sentences)} sentences"

note = ""; load = ""; rows = []
t0 = time.time()
while time.time() - t0 < 300:
    if proc.poll() is not None: note = f"died during load rc={proc.returncode}"; break
    if health() == 200: break
    time.sleep(2)
else: note = "load timeout 5 min"

if not note:
    time.sleep(2); load = str(vram()); print("VRAM after load:", load, flush=True)
    for w in workloads:
        wb = w.split("#")[0]   # "marker#2" = second marker run in this launch
        if wb == "marker":
            body = json.load(open(f"{HOME}/bench/marcador_17500_v1.json")); body["max_tokens"] = 8192
        else:
            p, mt = PROMPTS[wb]; body = {"messages": [{"role": "user", "content": p}], "max_tokens": mt}
        body["cache_prompt"] = False   # every run pays its own prefill
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions",
                                     data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        r = dict(pn="", pps="", gn="", gps="", dn="", da="", acc="", fin="", ok="n", err="")
        try:
            with urllib.request.urlopen(req, timeout=3600) as resp: out = json.load(resp)
            t = out["timings"]; ch = out["choices"][0]
            content = ch["message"].get("content") or ""
            r.update(pn=t["prompt_n"], pps=f"{t['prompt_per_second']:.1f}", gn=t["predicted_n"],
                     gps=f"{t['predicted_per_second']:.2f}", fin=ch["finish_reason"], ok=judge(wb, content))
            if "draft_n" in t:
                r["dn"], r["da"] = t["draft_n"], t.get("draft_n_accepted", "")
                if t["draft_n"]: r["acc"] = f"{100 * t['draft_n_accepted'] / t['draft_n']:.0f}%"
            print(f"[{w}] TIMINGS:", json.dumps(t))
            print(f"[{w}] FINISH:", ch["finish_reason"], "| CONTENT:", repr(content[:300]), flush=True)
            json.dump(out, open(f"{OUTDIR}/{os.path.basename(log)[:-4]}_{w}.json", "w"), ensure_ascii=False, indent=1)
            if wb == "marker" and r["ok"] != "y":
                wrong = f"{HOME}/local-llm-lab/notes/inkling-wrong-{a.tag}-c{a.ctx}-run{a.run}-{w.replace('#', '')}.txt"
                with open(wrong, "w") as fw:
                    fw.write(f"finish_reason: {ch['finish_reason']}\npredicted_n: {t['predicted_n']}\nlog: {log}\n\n"
                             f"=== CONTENT ===\n{content}\n\n=== REASONING ===\n{ch['message'].get('reasoning_content') or ''}\n")
                print("WRONG saved:", wrong, flush=True)
        except Exception as e:
            r["err"] = f"request failed: {e!r}"[:200]
        rows.append((w, r))
    alive = proc.poll() is None and health() == 200
    if not alive: note = "server not alive after workloads"

stop.set()
if proc.poll() is None:
    os.killpg(proc.pid, signal.SIGTERM)
    try: proc.wait(60)
    except subprocess.TimeoutExpired: os.killpg(proc.pid, signal.SIGKILL); proc.wait()
wait_free()

status = "PASS" if not note and rows and all(not r["err"] for _, r in rows) else "FAIL"
nmax = (a.nmax or 3) if a.draft else "-"
with open(RESULTS, "a") as f:
    for w in workloads:
        r = dict(rows).get(w, dict(pn="", pps="", gn="", gps="", dn="", da="", acc="", fin="", ok="n", err=""))
        surv = "y" if status == "PASS" else "n — " + (note or r["err"])
        line = (f"{key(w)} {nmax} | {load} | {peak[0]} | {r['pn']} | {r['pps']} | {r['gn']} | {r['gps']} | "
                f"{r['dn']} | {r['da']} | {r['acc']} | {r['fin']} | {r['ok']} | {surv} | {os.path.basename(log)} |\n")
        f.write(line); print("ROW:", line.strip())
if status == "FAIL":
    print("---- last 30 log lines ----"); print("".join(open(log).readlines()[-30:]))
print(status, flush=True)
