#!/usr/bin/env python3
"""PART 4: GSQ IQ3_S + mmproj BF16 vision test. Tries the configs in order until one loads; in that launch sends
one screenshot request and one marker. Writes rows to the results file and the full answers to ~/logs/inkling_outputs."""
import base64, json, os, re, signal, subprocess, threading, time, urllib.request

HOME = os.path.expanduser("~")
M = f"{HOME}/models/Inkling-2-Mini"
BIN = f"{HOME}/llama.cpp-inkling/build/bin/llama-server"
RESULTS = f"{HOME}/local-llm-lab/notes/2026-11-30-inkling-sweep.md"
IMG = f"{HOME}/Pictures/Screenshots/Screenshot From 2026-11-30 15-34-54.png"
OUT = f"{HOME}/logs/inkling_outputs"; os.makedirs(OUT, exist_ok=True)
PORT = 8093
DRAFT = ["-md", f"{M}/dspark-Inkling-2-Mini-Q8_0-ISTA.gguf", "--spec-type", "draft-dspark", "-ctkd", "q8_0", "-ctvd", "q8_0"]
CONFIGS = [("vision-c131072-ub64-ista", ["-c", "131072", "-ub", "64", "--spec-draft-n-ubatch", "64"] + DRAFT),
           ("vision-c65536-ub128-ista", ["-c", "65536", "-ub", "128", "--spec-draft-n-ubatch", "128"] + DRAFT),
           ("vision-c65536-ub128-nodraft", ["-c", "65536", "-ub", "128"])]

def vram():
    return int(subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"]).split()[0])
def wait_free():
    while vram() >= 500: time.sleep(3)
def health():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=5) as r: return r.status
    except Exception: return None
def chat(body):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3600) as r: return json.load(r)

if "### PART 4 — vision" not in open(RESULTS).read():
    open(RESULTS, "a").write("\n### PART 4 — vision (mmproj-BF16, 641,805,760 bytes)\n"
                             "GSQ IQ3_S + `--mmproj mmproj-Inkling-2-Mini-BF16.gguf`, port 8093. Image: one terminal screenshot "
                             "(Screenshot From 2026-11-30 15-34-54.png, 1361x1302, apt output). Prompt: \"Read the visible text in this "
                             "image and list the 3 most important items.\" max_tokens 4096. Then the marker once in the same launch.\n\n")
img_b64 = base64.b64encode(open(IMG, "rb").read()).decode()
for tag, flags in CONFIGS:
    wait_free()
    log = f"{HOME}/logs/inkling_{tag}.log"; i = 2
    while os.path.exists(log): log = f"{HOME}/logs/inkling_{tag}_{i}.log"; i += 1
    cmd = [BIN, "-m", f"{M}/Inkling-2-Mini-GSQ-RCO-IQ3_S.gguf", "--mmproj", f"{M}/mmproj-Inkling-2-Mini-BF16.gguf",
           "-ngl", "99", "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0", "-t", "6", "--parallel", "1",
           "--reasoning-effort", "medium", "--port", str(PORT)] + flags
    print("CMD:", " ".join(cmd)); print("LOG:", log, flush=True)
    proc = subprocess.Popen(cmd, stdout=open(log, "w"), stderr=subprocess.STDOUT, start_new_session=True)
    peak = [0]; stop = threading.Event()
    def sampler():
        while not stop.is_set():
            try: peak[0] = max(peak[0], vram())
            except Exception: pass
            time.sleep(0.5)
    threading.Thread(target=sampler, daemon=True).start()
    t0 = time.time(); note = ""
    while time.time() - t0 < 300:
        if proc.poll() is not None: note = f"died during load rc={proc.returncode}"; break
        if health() == 200: break
        time.sleep(2)
    else: note = "load timeout"
    lines = []
    if not note:
        load = vram(); print("VRAM after load:", load, flush=True)
        for w in ("image", "marker"):
            if w == "image":
                body = {"messages": [{"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}},
                    {"type": "text", "text": "Read the visible text in this image and list the 3 most important items."}]}],
                    "max_tokens": 4096, "cache_prompt": False}
            else:
                body = json.load(open(f"{HOME}/bench/marcador_17500_v1.json")); body["max_tokens"] = 8192; body["cache_prompt"] = False
            try:
                out = chat(body); t = out["timings"]; ch = out["choices"][0]; content = ch["message"].get("content") or ""
                json.dump(out, open(f"{OUT}/{os.path.basename(log)[:-4]}_{w}.json", "w"), ensure_ascii=False, indent=1)
                ok = ("y" if re.fullmatch(r"\D*\b6\b\D*", content.strip()) else "n") if w == "marker" else "see report"
                acc = f"{t['draft_n_accepted']}/{t['draft_n']}" if t.get("draft_n") else "-"
                print(f"[{w}] TIMINGS:", json.dumps(t)); print(f"[{w}] FINISH:", ch["finish_reason"]); print(f"[{w}] CONTENT:\n{content}", flush=True)
                lines.append(f"| {tag} | {w} | {load} | {{peak}} | {t['prompt_n']} | {t['prompt_per_second']:.1f} | {t['predicted_n']} | "
                             f"{t['predicted_per_second']:.2f} | {acc} | {ch['finish_reason']} | {ok} | {os.path.basename(log)} |")
            except Exception as e:
                lines.append(f"| {tag} | {w} | {load} | {{peak}} | | | | | | | request failed: {e!r} | {os.path.basename(log)} |"[:400])
                print(f"[{w}] FAILED:", repr(e), flush=True)
        alive = proc.poll() is None and health() == 200
        if not alive: note = "server not alive after requests"
    stop.set()
    if proc.poll() is None:
        os.killpg(proc.pid, signal.SIGTERM)
        try: proc.wait(60)
        except subprocess.TimeoutExpired: os.killpg(proc.pid, signal.SIGKILL); proc.wait()
    wait_free()
    with open(RESULTS, "a") as f:
        if "| config | workload | VRAM load |" not in open(RESULTS).read():
            f.write("| config | workload | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft acc/n | finish | correct | log |\n"
                    "|---|---|---|---|---|---|---|---|---|---|---|---|\n")
        if note and not lines:
            f.write(f"| {tag} | load | | {peak[0]} | | | | | | | FAIL — {note} | {os.path.basename(log)} |\n")
        for l in lines: f.write(l.replace("{peak}", str(peak[0])) + ("" if not note else f" survived: n — {note}") + "\n")
    if note:
        print("FAIL:", note); print("".join(open(log).readlines()[-30:]), flush=True)
    if lines and not note:
        print("FIT:", tag, "peak", peak[0], flush=True); break
print("DONE", flush=True)
