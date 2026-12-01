# Qwen3.8-27B (dense) — daily driver

- **Type:** dense, 27B params, 64 layers + 1 MTP block (`blk.64.*`), hybrid Gated DeltaNet + attention, native context 262144, vision encoder (mmproj), Apache 2.0. Alibaba.
- **Status (2026-11-30):** in daily use via `manifiestate`.
- **Engine:** llama.cpp (`~/llama.cpp/build`, built from tag b10751 on 2026-09-01, CUDA, sm_120). Binary not in PATH: `/home/jkzero/llama.cpp/build/bin/llama-server`.

## Config in use

Quant: **ISTA-DASLab GSQ-RCO IQ3_S-mtp** (12.1 GB = 11.29 GiB on disk, 3.5 bits/weight; publisher reports task-lossless vs BF16 on AIME25 / LiveCodeBench).

`manifiestate` (`~/bin/manifiestate`): GSQ IQ3_S-mtp + MTP, `-c 65536`, KV q8_0, `GGML_CUDA_DISABLE_GRAPHS=1`, port 8092, `--host 0.0.0.0 --api-key-file ~/.config/llama/api_key`, then follows the log.
Vision mode `manifiestate_v`: imgproxy (8091) + 27B GSQ with mmproj-F16 at `-c 49152`.

Measured (2026-09-25): ceiling c73728 (294 MiB free), dies at c81920. At c65536: **prefill ~820 t/s, gen ~57.4 t/s, MTP acceptance 0.938, marker correct.** Occasional Xid 8 hangs under continuous load (also seen with the UD quant); soak testing was dropped.

Head-to-head vs Inkling 2 Mini (2026-11-30, both GSQ IQ3_S, 9 tasks each): **9/9 vs 9/9**; total wall 183 s vs 195 s. See [inkling-2-mini.md](inkling-2-mini.md).

## History of configs (superseded, kept for the lessons)

| Date | Quant | Config | Result |
|---|---|---|---|
| Aug 20 | IQ4_XS (15.7 GB, old) | c32768 -ub 256 KV q8_0 + ngram-mod | 26.55 t/s (+5.6% vs 25.14 base). Context ceiling 32768 |
| Sep 1 | UD-IQ4_XS (14.3 GB) | same | −1306 MiB VRAM at same bits, prefill 896, gen 23.8 — no speed cost |
| Sep 1 | UD-IQ4_XS + mmproj-F16 | c36864 | vision certified; ceiling with vision 36864 (dies in `clip_encode` at 40960) |
| Sep 1 | UD-IQ4_XS + DFlash2 drafter (CPU, `-ngld 0`) | c32768 | +56% sustained on the 17.5k marker (37.28 vs 23.81 t/s), +66% on repeated code (41.53 t/s), **−24% on short prose** (acceptance 0.347). Not adopted |
| Sep 2 | UD-IQ4_XS + MTP n-max 3 | c32768 | **58.8 t/s, acceptance 0.93–0.97, also 56 t/s on prose web search.** MTP wins where DFlash2 lost |
| Sep 25 | **GSQ-RCO IQ3_S-mtp** + MTP | c65536 | current config (above) |

## What we know about this model's behaviour

- **Thinking is budget, not capability:** marker task (count `result_score` defs = 6): no thinking → 5 (wrong), thinking → 6.
- **Reasoning effort template:** accepts only `xhigh | medium | low` (`high` = alias of xhigh; anything else raises). Default = **xhigh**. `medium` injects **no instruction at all**; xhigh/low inject natural-language instructions. See [../levers/reasoning-effort.md](../levers/reasoning-effort.md).
- **Fabricates line numbers** when asked for them from an unnumbered token stream; flags them as approximate after the fix to the prompt. Don't ask models for line numbers without a tool.
- Writes less than Inkling on coding tasks at "medium" (806 vs 1151 tokens on parse_issue), because its medium = no instruction.
- Without search it fills in facts confidently (placed Aterciopelados in Medellín); when it flagged uncertainty it was right. Tools > memory.

## MTP notes specific to this model

- MTP RS cache scales with `--spec-draft-n-max`, not with context: 598.5 MiB at n-max 3 = 4.00× the 149.6 MiB base (Gated DeltaNet state copied per draft token).
- `-ngld 0` does not apply to MTP (heads live inside the main model's tensors).
- How to verify MTP is live: `-lv 5` shows `nextn_predict_layers = 1`, `blk.64.nextn.*` loaded, and `adding speculative implementation 'draft-mtp'`. Without `--spec-type draft-mtp` the heads are silently ignored.
