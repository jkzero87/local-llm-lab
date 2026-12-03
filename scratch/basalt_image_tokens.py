#!/usr/bin/env python3
"""Measure how many prompt tokens one image costs on the Basalt server (127.0.0.1:8093, --vision dynamic).

Generates random-noise PNG test images (256x256 ... 3840x2160) plus a WEBP copy of the
1920x1080 one, sends one text-only request ("Reply OK.", max_tokens 5) as a baseline,
then one request per image with the same text plus the image as a data URI
(max_tokens 5). Records usage.prompt_tokens per request and computes
image_tokens = prompt_tokens - baseline.

API key is read from ~/.config/llama/api_key and is never printed.
"""
import base64
import json
import os
import urllib.request
from pathlib import Path

from PIL import Image

HOME = Path.home()
WORK = HOME / "local-llm-lab"
SCRATCH = WORK / "scratch"
NOTES = WORK / "notes" / "2026-11-30-basalt-image-tokens.md"
BASE_URL = "http://127.0.0.1:8093"
MODEL = "inkling-2-mini-basalt"
TEXT = "Reply OK."
MAX_TOKENS = 5

SIZES = [
    (256, 256),
    (512, 512),
    (1024, 1024),
    (1920, 1080),
    (3840, 2160),
]


def noise_image(w, h):
    import numpy as np

    arr = np.random.randint(0, 256, size=(h, w, 3), dtype=np.uint8)
    return Image.fromarray(arr, "RGB")


def request(payload, key):
    req = urllib.request.Request(
        f"{BASE_URL}/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
    )
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)


def main():
    key = (HOME / ".config/llama/api_key").read_text().strip()
    if not key:
        raise SystemExit("empty API key file")

    SCRATCH.mkdir(parents=True, exist_ok=True)

    # 1. generate images
    images = []  # (label, w, h, path, mime)
    for w, h in SIZES:
        img = noise_image(w, h)
        path = SCRATCH / f"noise-{w}x{h}.png"
        img.save(path, "PNG")
        images.append((f"noise-{w}x{h}.png", w, h, path, "image/png"))
    # WEBP copy of the 1920x1080 one
    src1920 = SCRATCH / "noise-1920x1080.png"
    webp_path = SCRATCH / "noise-1920x1080.webp"
    Image.open(src1920).save(webp_path, "WEBP")
    images.append(("noise-1920x1080.webp", 1920, 1080, webp_path, "image/webp"))

    # 2. baseline: text only
    base_payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": TEXT}],
        "max_tokens": MAX_TOKENS,
    }
    base_resp = request(base_payload, key)
    baseline = base_resp["usage"]["prompt_tokens"]

    rows = []  # (label, size, file_kb, prompt_tokens, image_tokens)
    rows.append(("baseline (text only)", "-", "-", baseline, None))

    for label, w, h, path, mime in images:
        b64 = base64.b64encode(path.read_bytes()).decode()
        payload = {
            "model": MODEL,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                        {"type": "text", "text": TEXT},
                    ],
                }
            ],
            "max_tokens": MAX_TOKENS,
        }
        resp = request(payload, key)
        prompt_tokens = resp["usage"]["prompt_tokens"]
        file_kb = path.stat().st_size / 1024.0
        image_tokens = prompt_tokens - baseline
        rows.append((label, f"{w}x{h}", f"{file_kb:.1f}", prompt_tokens, image_tokens))

    # 3. write notes file
    lines = [
        "# Basalt image token cost (2026-11-30)",
        "",
        "Measurement on Basalt server at http://127.0.0.1:8093 (`--vision dynamic`, model `inkling-2-mini-basalt`).",
        "Noise test images (random RGB), random per run. Same text for every request: \"Reply OK.\", max_tokens 5.",
        "One text-only baseline request; then one request per image with the same text plus the image as a data URI.",
        "image_tokens = prompt_tokens - baseline. Source: scratch/basalt_image_tokens.py.",
        "",
        "| image | size | file KB | prompt_tokens | image_tokens |",
        "|---|---|---|---|---|",
    ]
    for label, size, kb, pt, it in rows:
        it_cell = "-" if it is None else str(it)
        lines.append(f"| {label} | {size} | {kb} | {pt} | {it_cell} |")
    lines.append("")
    NOTES.write_text("\n".join(lines))

    print(f"baseline prompt_tokens = {baseline}")
    for label, size, kb, pt, it in rows:
        print(f"{label:28} {size:11} {kb:>8} KB  prompt={pt}  image={it}")
    print(f"notes written: {NOTES}")


if __name__ == "__main__":
    main()
