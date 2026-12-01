# --n-cpu-moe (MoE experts in system RAM)

**In plain words:** a MoE model has many "specialists" but uses only a few per word. `--n-cpu-moe N` keeps the specialists of the first N layers in RAM instead of the GPU. Speed follows the *active* parameters, memory follows the *total* ones.

**Rule of thumb on this PC:** generation suffers a little per layer moved out; **prefill suffers a lot**, because those experts cross PCIe 3.0 x8 on every prefill batch. If a smaller quant lets everything stay on the GPU, that usually wins (Inkling: GSQ IQ3_S all-GPU 88–100 t/s vs UD-Q4_K_XL with N=4–6 at 40–43 t/s).

## Measured per model

| Model | Quant | Cost per layer | Effect | Best N |
|---|---|---|---|---|
| Qwen3.6-35B-A3B | UD-Q4_K_XL | ~573 MiB | c8192: ~1.7–2.1 t/s gen/layer; c32768: ~5.2 t/s prefill/layer (10.6 with MTP) | 15 + MTP at c32768 |
| Ornith-1.5-35B | Q4_K_M | ~458 MiB | ~4.65 t/s gen/layer at c8192; prefill scales 2.8× harder than gen | 12 at c32768 |
| Inkling 2 Mini | UD-Q4_K_XL | — | c32768: N 24→4 = gen 13.3→42.7, prefill 97→462 | 4 (c32768), 6 (c65536) |
| Inkling 2 Mini | UD-IQ4_XS | — | N=2 no drafter 47–51 t/s; N=4 with ISTA drafter 51.1–63.8 (marker 53.6–63.8, code 59.6–61.3, prose 51.1–55.1) | dropped |
| Inkling 2 Mini | UD-Q8_K_XL | — | only 2 of 24 layers fit → 14.8 t/s | dropped |
| Flash-Next | UD-IQ4_XS | — | used `--fit on --fit-target 1536` instead (auto split beat manual there) | — |

## Gotchas

- **Curves don't transfer between models**, even with the same architecture. Re-measure.
- Values that load once and fail on relaunch are not certified (35B N=12 loaded once, failed twice).
- The last layers that "almost fit" often fail on a compute buffer allocated *after* the weights, or on cuBLAS handle allocation at load (Inkling IQ4_XS N=1).
- In llama.cpp the flag counts layers from the start; `-ot` regexes allow per-tensor granularity (~190–290 MB vs ~573 MB per layer) — never tested here.
- `-ngl 99` together with `--fit on` aborts the fitter silently (reported by others with Inkling).
