# Quantization choices

**In plain words:** quantization shrinks the model by storing each number with fewer bits. Fewer bits = smaller and faster, but at some point the model gets dumber. On a 16 GB card the real question is usually "does it fit entirely on the GPU?"

## Juan's rules

- Original floor (Aug 2026): **Q4 minimum**. Exception adopted Sep 25: **GSQ-RCO IQ3_S** (ISTA-DASLab), because GSQ/RCO picks the format per tensor and the publisher reports it task-lossless on the 27B (AIME25 100 vs 100, LiveCodeBench 85.71 vs 85.71 BF16). Same exception applied to Inkling 2 Mini.
- Prefer one quant that fits fully on the GPU over a "better" quant that spills.

## Evidence

| Model | Quants compared | Outcome |
|---|---|---|
| 27B | old IQ4_XS 15.7 GB → UD-IQ4_XS 14.3 GB | −1306 MiB VRAM, same speed (Unsloth moved MTP heads and re-allocated bits) |
| 27B | UD-IQ4_XS → **GSQ-RCO IQ3_S-mtp** | enabled c65536 (was 32768); marker 6 |
| Flash-Next | UD-IQ4_XS (93.7 GB) → GSQ-RCO IQ3_S | on Strata: 335/19.8 → 700/41.1 prefill/gen |
| Inkling 2 Mini | UD-Q4_K_XL / UD-IQ4_XS / UD-Q8_K_XL / **GSQ-RCO IQ3_S** | GSQ fits with drafter + vision at c131072 → 88–100 t/s; IQ4_XS 58 t/s; Q4_K_XL 43 t/s; Q8 15 t/s. Accuracy: Q4 ~20/20, IQ4_XS 6/6, GSQ 25/27 (not conclusive at temp 1.0) |

Published KLD (Unsloth, Flash-Next): IQ3_XXS top-1 85.41 / KLD 0.165 vs IQ4_XS 89.55 / 0.084 — bits do matter for standard quants; GSQ-RCO is the exception because of how it allocates them.

## Gotchas

- **Size on disk ≠ fits.** Add KV, recurrent state, compute buffers, drafter, mmproj, and model-specific hidden buffers (Inkling bias table).
- Filter patterns download more than you think: `--include "*UD-Q4_K_XL*"` also pulled `Mainline_Support/` and `Old_Support/` copies (35 GB extra). Anchor patterns to the root file name.
- Repos change: Unsloth deleted non-dynamic quants (old file couldn't be re-downloaded); Inkling's GGUF arch was renamed in week one.
- `hf download <repo> --include "<pattern>" --local-dir .` (`huggingface-cli` is deprecated). Watch progress with `du -sh` on the folder and its `.cache/`.
- mmproj (vision) is not quantized: F16/BF16. Vision encoders are sensitive (F32 > BF16 > F16). Inkling uses BF16 fine on sm_120.
