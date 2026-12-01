# Ornith-1.5-35B-A3B (MoE) — dropped

- DeepReinforce, released 2026-08-19, MIT. Arch `qwen3_5_moe`: 256 routed experts, 8 active + 1 shared, 40 layers, vision. Benchmarks self-reported only.
- File: `bartowski/Ornith-1.5-35B-A3B-GGUF` Q4_K_M (21.86 GB). Sampling set by hand: `--temp 0.6 --top-p 0.95 --top-k 20`.
- **Deleted 2026-08-28.**

## Certified

| Config | Prefill | Gen | Notes |
|---|---|---|---|
| c8192, n-cpu-moe 12 | — | 73.8 | |
| **c32768 -ub 256 KV q8_0, n-cpu-moe 12** | **268** | **65.7** | work config; marker 6; 822 MiB free |
| n-cpu-moe 11 | — | — | doesn't load (compute pp buffer 444.75 MiB) |
| + MTP at n-cpu-moe 13 | — | — | loaded, died after 81 s (`launch_mul_mat_q` scratch OOM) |

## Lessons

- **The n-cpu-moe curve of one model does not transfer to another**, even with the same architecture: ~4.65 t/s per layer here vs 1.7–2.1 in the Qwen 35B (bigger quant → more PCIe per layer). Re-measure per model.
- **Prefill scales ~2.8× harder than generation** when returning layers to the GPU (15→12: prefill +17.6%, gen +6.2%). With prefill dominating 4:1 in agent work, tune for prefill.
- Not worth paying 6 layers of prefill to fit MTP: generation was 22% of the clock.
- Quality: fills missing names/numbers instead of doubting (invented a president's name). Thinks proportionally (4,245 chars on the marker, 243 on a trivial function).
