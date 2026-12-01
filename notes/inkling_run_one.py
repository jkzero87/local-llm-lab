#!/usr/bin/env python3
"""Run one Inkling 2 Mini config: launch, wait /health, send marker, record row, kill, wait VRAM free.

Usage: inkling_run_one.py <Q4|Q8> <N> <ctx> <run>
Prints PASS/FAIL/SKIP on the last line. Skips when the results file already has the row.
"""
import json, os, re, signal, subprocess, sys, threading, time, urllib.request

HOME = os.path.expanduser("~")
BIN = f"{HOME}/llama.cpp-inkling/build/bin/llama-server"
MODELS = {"Q4": f"{HOME}/models/Inkling-2-Mini/Inkling-2-Mini-UD-Q4_K_XL.gguf",
          "Q8": f"{HOME}/models/Inkling-2-Mini/Inkling-2-Mini-UD-Q8_K_XL.gguf"}
RESULTS = f"{HOME}/local-llm-lab/notes/2026-11-30-inkling-sweep.md"
MARKER = f"{HOME}/bench/marcador_17500_v1.json"
PORT = 8093

quant, N, ctx, run = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])

def vram():
    return int(subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used",
                                        "--format=csv,noheader,nounits"]).split()[0])

def wait_free():
    while vram() >= 500:
        time.sleep(3)

key = f"| {quant} | {ctx} | {N} | {run} |"
if os.path.exists(RESULTS) and key in open(RESULTS).read():
    print("SKIP already recorded:", key); sys.exit(0)

wait_free()
os.makedirs(f"{HOME}/logs", exist_ok=True)
base = f"{HOME}/logs/inkling_{quant}_c{ctx}_N{N}" + ("" if run == 1 else f"_r{run}")
log, i = base + ".log", 2
while os.path.exists(log):
    log = f"{base}_{i}.log"; i += 1

cmd = [BIN, "-m", MODELS[quant], "-ngl", "99", "--n-cpu-moe", str(N), "-fa", "on", "-c", str(ctx),
       "-ub", "256", "-ctk", "q8_0", "-ctv", "q8_0", "-t", "6", "--parallel", "1",
       "--reasoning-effort", "medium", "--port", str(PORT)]
print("CMD:", " ".join(cmd)); print("LOG:", log)
proc = subprocess.Popen(cmd, stdout=open(log, "w"), stderr=subprocess.STDOUT, start_new_session=True)

row = dict(load="", peak="", pn="", pps="", gn="", gps="", fin="", ok="n", surv="n")
peak = [0]; stop = threading.Event()
def sampler():
    while not stop.is_set():
        try: peak[0] = max(peak[0], vram())
        except Exception: pass
        time.sleep(0.5)
threading.Thread(target=sampler, daemon=True).start()

def health():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=5) as r:
            return r.status
    except Exception:
        return None

status = "FAIL"; note = ""
t0 = time.time()
while time.time() - t0 < 300:
    if proc.poll() is not None: note = f"died during load rc={proc.returncode}"; break
    if health() == 200: break
    time.sleep(2)
else:
    note = "load timeout 5 min"

if not note:
    time.sleep(2)
    row["load"] = str(vram())
    print("VRAM after load:", row["load"])
    body = json.load(open(MARKER)); body["max_tokens"] = 8192
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=3600) as r:
            resp = json.load(r)
        t = resp["timings"]; ch = resp["choices"][0]
        content = ch["message"].get("content") or ""
        reasoning = ch["message"].get("reasoning_content") or ""
        row.update(pn=t["prompt_n"], pps=f"{t['prompt_per_second']:.1f}", gn=t["predicted_n"],
                   gps=f"{t['predicted_per_second']:.2f}", fin=ch["finish_reason"])
        row["ok"] = "y" if re.fullmatch(r"\D*\b6\b\D*", content.strip()) else "n"
        print("TIMINGS:", json.dumps(t))
        print("FINISH:", ch["finish_reason"], "| reasoning chars:", len(reasoning))
        print("CONTENT (full):", repr(content))
        print("REASONING tail:", repr(reasoning[-600:]))
    except Exception as e:
        note = f"marker request failed: {e!r}"
    time.sleep(1)
    alive = proc.poll() is None and health() == 200
    row["surv"] = "y" if alive and not note else "n"
    if not alive and not note: note = "server died after marker"
    if row["surv"] == "y": status = "PASS"

stop.set()
row["peak"] = str(peak[0])
if proc.poll() is None:
    os.killpg(proc.pid, signal.SIGTERM)
    try: proc.wait(60)
    except subprocess.TimeoutExpired: os.killpg(proc.pid, signal.SIGKILL); proc.wait()
wait_free()

line = (f"| {quant} | {ctx} | {N} | {run} | {row['load']} | {row['peak']} | {row['pn']} | {row['pps']} | "
        f"{row['gn']} | {row['gps']} | {row['fin']} | {row['ok']} | {row['surv']}{(' — ' + note) if note else ''} | "
        f"{os.path.basename(log)} |\n")
with open(RESULTS, "a") as f: f.write(line)
print("ROW:", line.strip())
if status == "FAIL":
    print("---- last 30 log lines ----"); print("".join(open(log).readlines()[-30:]))
print(status)
