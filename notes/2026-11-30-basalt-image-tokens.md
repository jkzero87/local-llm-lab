# Basalt image token cost (2026-11-30)

Measurement on Basalt server at http://127.0.0.1:8093 (`--vision dynamic`, model `inkling-2-mini-basalt`).
Noise test images (random RGB), random per run. Same text for every request: "Reply OK.", max_tokens 5.
One text-only baseline request; then one request per image with the same text plus the image as a data URI.
image_tokens = prompt_tokens - baseline. Source: scratch/basalt_image_tokens.py.

| image | size | file KB | prompt_tokens | image_tokens |
|---|---|---|---|---|
| baseline (text only) | - | - | 18 | - |
| noise-256x256.png | 256x256 | 192.6 | 70 | 52 |
| noise-512x512.png | 512x512 | 769.6 | 190 | 172 |
| noise-1024x1024.png | 1024x1024 | 3077.4 | 697 | 679 |
| noise-1920x1080.png | 1920x1080 | 6084.6 | 1317 | 1299 |
| noise-3840x2160.png | 3840x2160 | 24319.3 | 5205 | 5187 |
| noise-1920x1080.webp | 1920x1080 | 1372.2 | 1317 | 1299 |
