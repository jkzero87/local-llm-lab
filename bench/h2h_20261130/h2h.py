#!/usr/bin/env python3
"""Run the 9 pre-registered requests against the server on :8092 and append rows. Usage: h2h.py <model-label>. Resumable."""
import json, os, re, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from verify import verify
HOME = os.path.expanduser("~"); D = os.path.dirname(os.path.abspath(__file__))
NOTES = f"{HOME}/local-llm-lab/notes/2026-11-30-27b-vs-inkling.md"
KEY = open(f"{HOME}/.config/llama/api_key").read().strip()
model = sys.argv[1]; os.makedirs(f"{D}/outputs", exist_ok=True)
for task in ("A", "B", "C"):
    for n in (1, 2, 3):
        k = f"| {model} | {task} | {n} |"
        if k in open(NOTES).read(): print("skip", k); continue
        if task == "A":
            body = json.load(open(f"{D}/task_A.json"))
        else:
            body = {"messages": [{"role": "user", "content": open(f"{D}/task_{task}.txt").read().strip()}]}
        body["max_tokens"] = 8192; body["cache_prompt"] = False
        req = urllib.request.Request("http://127.0.0.1:8092/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {KEY}"})
        t0 = time.time()
        with urllib.request.urlopen(req, timeout=3600) as r: out = json.load(r)
        wall = time.time() - t0
        ch = out["choices"][0]; t = out["timings"]; msg = ch["message"]
        content = msg.get("content") or ""; reasoning = msg.get("reasoning_content") or ""
        json.dump(out, open(f"{D}/outputs/{model}-{task}-{n}.json", "w"), ensure_ascii=False, indent=1)
        if task == "A":
            ok = bool(re.fullmatch(r"\D*\b6\b\D*", content.strip())); detail = "content " + repr(content.strip()[:40])
        else:
            ok, detail = verify(task, content)
            detail = next((l for l in detail.splitlines()[::-1] if re.search(r"passed|failed|error|no code|timeout", l)), detail[:120]).strip()
        if not ok:
            with open(f"{HOME}/local-llm-lab/notes/h2h-wrong-{model}-{task}-{n}.txt", "w") as f:
                f.write(f"finish_reason: {ch['finish_reason']}\npredicted_n: {t['predicted_n']}\nverify: {detail}\n\n"
                        f"=== CONTENT ===\n{content}\n\n=== REASONING ===\n{reasoning}\n")
        row = (f"{k} {'y' if ok else 'n'} | {wall:.1f} | {t['prompt_n']} | {t['predicted_n']} | {t['predicted_per_second']:.2f} | "
               f"{ch['finish_reason']} | {detail.replace('|', '/')[:120]} |")
        open(NOTES, "a").write(row + "\n"); print(row, flush=True)
