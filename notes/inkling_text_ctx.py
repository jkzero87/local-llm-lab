#!/usr/bin/env python3
"""Inkling 2 Mini text-mode context ceiling, drafter length and sampling checks (2026-11-30), on :8092 with the API key.

One launch = start_inkling_gsq.sh flags with ctx / ub / n-max overrides; wait VRAM < 500 MiB before each launch;
one log per launch; each request becomes a row in the notes file and in kb/data/runs.jsonl (via kb/tools/append_run.py).
Resumable: a launch whose rows exist in the notes file is skipped.
"""
import json, os, re, signal, subprocess, sys, threading, time, urllib.request

HOME = os.path.expanduser("~"); LAB = f"{HOME}/local-llm-lab"
NOTES = f"{LAB}/notes/2026-11-30-inkling-text-ctx.md"; SRC = "notes/2026-11-30-inkling-text-ctx.md"
sys.path.insert(0, f"{LAB}/kb/tools"); from append_run import append_runs
M = f"{HOME}/models/Inkling-2-Mini"; BIN = f"{HOME}/llama.cpp-inkling/build/bin/llama-server"
KEY = open(f"{HOME}/.config/llama/api_key").read().strip()
CODE = ("Write a Python function that parses an Apache JIRA issue JSON (fields: key, summary, status, created, "
        "resolutiondate, comments[]) into a dataclass, with type hints and docstrings.", 4096)
PROSE = ("Explain in 5 sentences what a mixture-of-experts model is.", 1024)

def flags(ctx, ub, nmax=None):
    f = ["-m", f"{M}/Inkling-2-Mini-GSQ-RCO-IQ3_S.gguf", "-md", f"{M}/dspark-Inkling-2-Mini-Q8_0-ISTA.gguf",
         "--spec-type", "draft-dspark", "-ngl", "99", "-fa", "on", "-c", str(ctx), "-ub", str(ub),
         "--spec-draft-n-ubatch", str(ub), "-ctk", "q8_0", "-ctv", "q8_0", "-ctkd", "q8_0", "-ctvd", "q8_0",
         "-t", "6", "--parallel", "1", "--reasoning-effort", "medium"]
    if nmax is not None: f += ["--spec-draft-n-max", str(nmax)]
    return f + ["--host", "0.0.0.0", "--api-key-file", f"{HOME}/.config/llama/api_key", "--port", "8092"]

def vram(): return int(subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"]).split()[0])
def wait_free():
    while vram() >= 500: time.sleep(3)
def get(path):
    req = urllib.request.Request(f"http://127.0.0.1:8092{path}", headers={"Authorization": f"Bearer {KEY}"})
    with urllib.request.urlopen(req, timeout=10) as r: return json.load(r)
def healthy():
    try: return get("/health").get("status") == "ok"
    except Exception: return False
def chat(body):
    req = urllib.request.Request("http://127.0.0.1:8092/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {KEY}"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=3600) as r: out = json.load(r)
    return out, time.time() - t0

def recorded(tag): return os.path.exists(NOTES) and f"| {tag} |" in open(NOTES).read()

def launch(tag, ctx, ub, workloads, nmax=None, sampling=None):
    """Run one launch; return True if it loaded and every request succeeded with the server still alive."""
    if recorded(tag):
        ok = all("| y |" in l for l in open(NOTES) if l.startswith(f"| {tag} |"))
        print("skip", tag, ok, flush=True); return ok
    subprocess.run(["pgrep", "-f", "llama-server.*--port 8092"], capture_output=True).returncode == 0 and \
        subprocess.run([f"{HOME}/bin/chao"], capture_output=True)
    wait_free()
    logf = f"{HOME}/logs/inkling_text_{tag}.log"
    f = flags(ctx, ub, nmax); print("launch", tag, " ".join(f), flush=True)
    p = subprocess.Popen([BIN] + f, stdout=open(logf, "w"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    peak = [0]; stop = threading.Event()
    def sampler():
        while not stop.is_set():
            try: peak[0] = max(peak[0], vram())
            except Exception: pass
            time.sleep(0.5)
    threading.Thread(target=sampler, daemon=True).start()
    note, load, rows, props = "", None, [], None
    t0 = time.time()
    while time.time() - t0 < 300:
        if p.poll() is not None: note = f"died during load rc={p.returncode}"; break
        if healthy(): break
        time.sleep(2)
    else: note = "load timeout"
    if not note:
        time.sleep(2); load = vram()
        try: props = get("/props").get("default_generation_settings", {}).get("params")
        except Exception as e: props = {"error": repr(e)}
        for w in workloads:
            name = w.split("#")[0]
            if name == "marker":
                body = json.load(open(f"{HOME}/bench/marcador_17500_v1.json")); body["max_tokens"] = 8192
            else:
                txt, mt = CODE if name == "code" else PROSE
                body = {"messages": [{"role": "user", "content": txt}], "max_tokens": mt}
            body["cache_prompt"] = False
            if sampling: body.update(sampling)
            try:
                out, wall = chat(body); t = out["timings"]; ch = out["choices"][0]; content = ch["message"].get("content") or ""
                ok = bool(re.fullmatch(r"\D*\b6\b\D*", content.strip())) if name == "marker" else None
                acc = (t["draft_n_accepted"] / t["draft_n"]) if t.get("draft_n") else None
                rows.append(dict(w=w, pn=t["prompt_n"], pps=t["prompt_per_second"], gn=t["predicted_n"], gps=t["predicted_per_second"],
                                 dn=t.get("draft_n"), da=t.get("draft_n_accepted"), acc=acc, fin=ch["finish_reason"], ok=ok, wall=wall))
                print(" ", w, json.dumps(t), ch["finish_reason"], repr(content[:60]), flush=True)
            except Exception as e:
                rows.append(dict(w=w, err=repr(e)[:150])); print(" ", w, "FAILED", e, flush=True)
        if p.poll() is not None or not healthy(): note = "server not alive after requests"
    stop.set()
    trunc = len(re.findall(r"truncated = 1", open(logf, errors="replace").read()))
    if p.poll() is None:
        os.killpg(p.pid, signal.SIGTERM)
        try: p.wait(60)
        except subprocess.TimeoutExpired: os.killpg(p.pid, signal.SIGKILL); p.wait()
    wait_free()
    survived = not note and all("err" not in r for r in rows)
    samp = json.dumps(sampling) if sampling else "server defaults"
    with open(NOTES, "a") as fh:
        if not rows:
            fh.write(f"| {tag} | {ctx} | {ub} | {nmax or 3} | load | {load or ''} | {peak[0]} | | | | | | | | {'y' if survived else 'n — ' + note} | {samp} | {trunc} |\n")
        for r in rows:
            if "err" in r:
                fh.write(f"| {tag} | {ctx} | {ub} | {nmax or 3} | {r['w']} | {load} | {peak[0]} | | | | | | | | n — {r['err']} | {samp} | {trunc} |\n"); continue
            acc = "" if r["acc"] is None else "%s/%s (%.0f%%)" % (r["da"], r["dn"], 100 * r["acc"])
            fh.write(f"| {tag} | {ctx} | {ub} | {nmax or 3} | {r['w']} | {load} | {peak[0]} | {r['pn']} | {r['pps']:.1f} | {r['gn']} | "
                     f"{r['gps']:.2f} | {acc} | {r['fin']} | "
                     f"{'' if r['ok'] is None else ('y' if r['ok'] else 'n')} | {'y' if survived else 'n — ' + note} | {samp} | {trunc} |\n")
        if props is not None and "/props" not in open(NOTES).read():
            keys = ("temperature", "top_k", "top_p", "min_p", "repeat_penalty", "presence_penalty", "frequency_penalty", "repeat_last_n")
            fh.write(f"\n/props default_generation_settings (first launch, {tag}): " + json.dumps({k: props.get(k) for k in keys}) + "\n\n")
    kb = []
    for r in rows:
        if "err" in r: continue
        kb.append({"date": "2026-11-30", "model": "Inkling-2-Mini", "quant": "GSQ-RCO IQ3_S", "engine": "llama.cpp b12868",
                   "flags": " ".join(x if not x.startswith("/") else os.path.basename(x) for x in f) + (f" sampling={samp}" if sampling else ""),
                   "drafter": "dspark ISTA Q8_0", "workload": f"{tag}: {r['w']}", "prompt_tokens": r["pn"], "prefill_tps": round(r["pps"], 1),
                   "gen_tps": round(r["gps"], 2), "generated_tokens": r["gn"], "wall_s": round(r["wall"], 1), "vram_peak_mib": peak[0],
                   "correct": r["ok"], "survived": survived, "certified": None, "source": SRC})
    if kb: append_runs(kb)
    if note: print("  FAIL:", note, "\n", "".join(open(logf, errors="replace").readlines()[-30:]), flush=True)
    return survived
