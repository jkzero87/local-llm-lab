# Inkling 2 Mini (MoE) — candidate

- **Type:** looped MoE, **26.4B total / ~3.4B active**. 24 blocks (GGUF arch `inkling2_loop`), 128 experts, 8 used per token, native context 1,048,576. Text + vision. Apache 2.0. Thinking Machines Lab (US), released 2026-11-20.
- **Status (2026-11-30):** installed and certified; daily-work test vs the 27B done (8/8 PASS, ~4x faster); text config c163840 + n-max 2 adopted.
- **Engine:** llama.cpp **b12868** in a separate git worktree `~/llama.cpp-inkling` (Inkling 2 support landed in b12406; native DSpark drafting in b12720). The normal `~/llama.cpp/build` (b10751) cannot load it.
- **Files** (`~/models/Inkling-2-Mini/`, 12 GB): `Inkling-2-Mini-GSQ-RCO-IQ3_S.gguf` (11.4 GB, ISTA-DASLab), `dspark-Inkling-2-Mini-Q8_0-ISTA.gguf` (404 MB drafter), `mmproj-Inkling-2-Mini-BF16.gguf` (642 MB).

## Configs in use

**Text, long context** — `manifiestate_moe` → `~/bin/start_inkling_gsq.sh` (`manifiestate_moe` mirrors `manifiestate`: imgproxy + model, refuses if :8092 is in use, follows the log):
```
llama-server -m Inkling-2-Mini-GSQ-RCO-IQ3_S.gguf -md dspark-Inkling-2-Mini-Q8_0-ISTA.gguf --spec-type draft-dspark \
  -ngl 99 -fa on -c 163840 -ub 64 --spec-draft-n-ubatch 64 --spec-draft-n-max 2 -ctk q8_0 -ctv q8_0 -ctkd q8_0 -ctvd q8_0 \
  -t 6 --parallel 1 --reasoning-effort medium --host 0.0.0.0 --api-key-file ~/.config/llama/api_key --port 8092
```
(c163840 and n-max 2 adopted 2026-11-30, see the text-mode section below; the dsh text entry is `contextWindow: 163840`, `maxTokens: 159744`.)
**Vision** — `manifiestate_moe_v` → `~/bin/start_inkling_gsq_vision.sh` (same + `--mmproj`, via imgproxy 8091) at **c131072** with `--spec-draft-n-max 2`. Fits at c131072 with drafter, VRAM peak 15,393 MiB; not tested at 163840.
**Faster prefill alternative (certified, no script yet):** `-c 65536 -ub 128 --spec-draft-n-ubatch 128`.

| Config (all GSQ IQ3_S, all experts on GPU) | Marker correct | Prefill (marker) | Gen marker / code / prose |
|---|---|---|---|
| c65536 -ub 128, no drafter | — | ~760 | — / 71.4 / 72.8 |
| c65536 -ub 128 + DSpark ISTA | **6/6** | ~770 | 87.6 / 100.3 / ~90 |
| c65536 -ub 128 + DSpark unsloth (504 MB) | 5/6 | ~768 | 88.9 / 100.0 / 89.4 |
| c131072 -ub 64 + DSpark ISTA | **6/6** | ~622 | 91.3 / — / — |
| + vision (mmproj BF16), c131072 | marker 6 | — | 89.5–112.5; OCR of a terminal screenshot correct |

Acceptance (ISTA drafter): marker ~65–72%, code ~58–68%, prose ~47%.

### Text-mode ceiling, drafter length, sampling (2026-11-30, `notes/2026-11-30-inkling-text-ctx.md`)

| Text config (no mmproj, ISTA DSpark on GPU) | VRAM load / peak (MiB) | Prefill (marker) | Gen (marker) | Survived | Certified |
|---|---|---|---|---|---|
| c131072 -ub 64 (current script) | 14,411 / 14,531 | ~621 | 88–97 | yes | yes |
| **c163840 -ub 64** | 15,295 / 15,415 | ~620 | 93–97 | yes, 2/2 | **yes** |
| c196608 -ub 64 | — | — | — | no (load: drafter compute buffer 795 MiB, "failed to create MTP context") | — |
| c196608 -ub 32 | — | — | — | no (same, 781 MiB) | — |

Prefill does not drop between 131072 and 163840 at the same -ub; above 163840 the limit is the drafter's own compute buffer, which -ub 32 does not shrink enough.

| `--spec-draft-n-max` (c131072 -ub 64, 1 request each) | Code gen / acc | Prose gen / acc |
|---|---|---|
| **2** | **99.4 t/s / 68%** | **94.8 t/s / 58%** |
| 3 (default) | 94.6 / 54% | 77.6 / 36% |
| 5 | 94.2 / 48% | 72.2 / 30% |

Sampling: the official `generation_config.json` sets only `temperature: 1.0`; the model card gives no other values (it warns of reasoning loops and recommends output-token and turn limits). The GSQ GGUF carries temp 1.0, top_k 50, top_p 1.0, min_p 0, and llama-server uses them (`/props`), i.e. the official behaviour. Marker ×3: defaults 2/3 at 88–97 t/s; top_k 0 2/3 at 76–80 t/s (lower acceptance) → keep the defaults. Marker accuracy across all GSQ runs on 2026-11-30: 32/36, every miss answering "5".

**How the "5" misses fail.** The marker file (`~/dsh-scratch/research.py`) defines `result_score` six times: original code (line 578), PATCH 2 (968), PATCH 4 (1353), PATCH 5 (1583), PATCH 6 (1818, after the alias `_original_result_score = result_score` at 1816) and PATCH 7 (1971, signature `query_terms: set`). Both misses whose reasoning was saved skip the **same one, PATCH 2 (line 968)**, and never mention PATCH 2 at all; every one of the 25 saved correct answers names PATCH 2.

| Miss | Config | Skipped | Reasoning line listing them |
|---|---|---|---|
| 1 | GSQ, no drafter, c131072 -ub 64, run 2 | PATCH 2 (968) | "once (in original code before patch 4) … Patch 4 … total +1 = 2 … Patch 5 … = 3 … Patch 6 … = 4 … Patch 7 … = 5" |
| 2 | GSQ + unsloth DSpark, c65536 -ub 128, launch 2 marker 2 | PATCH 2 (968) | "first section after dedupe. Count 1. Then PATCH 4 defines: Count 2. PATCH 5 … Count 3. PATCH 6 … Count 4. PATCH 7: Count 5." |
| 3, 4 | ISTA DSpark c131072 -ub 64, STEP 3 marker#1 (defaults and top_k 0) | unknown | not saved (that runner kept only the first 60 characters of each answer) |

Read: a retrieval miss in long context (the second definition, ~400 lines after the first), not a counting or truncation error — finish was `stop` and the reasoning is short (~1.8k chars).

**Adopted 2026-11-30 (Juan):** `-c 163840 -ub 64 --spec-draft-n-ubatch 64 --spec-draft-n-max 2` in `start_inkling_gsq.sh`; n-max 2 also in the vision script, which stays at c131072. dsh entry: `contextWindow: 163840`, `maxTokens: 159744`. Caveats: n-max 2 was measured at c131072 with one request per workload; c163840 leaves ~900 MiB of the 16,311 MiB card free and is text-only (vision at c163840 not tested).

## Quants tried (2026-11-30) — why GSQ IQ3_S won

| Quant | Size | Fits on 16 GB? | Best result | Verdict |
|---|---|---|---|---|
| unsloth UD-Q4_K_XL | 17.63 GB | no (n-cpu-moe 4 at c32768, 6 at c65536) | 42.7 t/s gen, 462 prefill; drafter doesn't fit | deleted (~2.0–2.3× slower in generation: 42.7 t/s marker at c32768 N=4 vs GSQ + ISTA DSpark 87.6 marker / 100.3 code at c65536 -ub 128 and 91.3 marker at c131072 -ub 64; ~1.5× vs GSQ without drafter, 64.6) |
| unsloth UD-Q8_K_XL | 22.87 GB | no — only 2 of 24 expert layers fit (6.9 GB compute buffer, cuBLAS crash below N=22) | 14.8 t/s | deleted |
| unsloth UD-IQ4_XS | 15.73 GB | no (N=2; with drafter N=4); c131072 never loads | 58.2 t/s with drafter, 6/6 | deleted by pre-registered rule (34% slower than GSQ) |
| **ISTA GSQ-RCO IQ3_S** | **11.4 GB** | **yes, with drafter + vision at c131072** | 88–100 t/s | **in use** |

Accuracy across the day: GSQ 25/27 markers (both misses = skipped one of six definitions, normal stop, not truncated) vs Q4 ~20/20. At temp 1.0, 2 vs 0 misses is not conclusive.

## Head-to-head vs Qwen3.8-27B (2026-11-30, both GSQ IQ3_S, same 9 tasks)

| Model | Marker (3) | parse_issue (3) | median_days (3) | Total |
|---|---|---|---|---|
| 27B + MTP | 3/3, 32.0 s, 611 tok | 3/3, 14.8 s, 806 tok | 3/3, 14.3 s, 772 tok | **9/9, 183 s** |
| Inkling + DSpark (c131072 -ub 64) | 3/3, 42.6 s, 788 tok | 3/3, 11.2 s, 1151 tok | 3/3, 11.0 s, 1016 tok | **9/9, 195 s** |

Read: tie on quality (tasks too easy to separate). Inkling generates ~1.7× faster but writes ~35% more tokens at its "medium" and loses the long-prompt task on prefill (its tokenizer makes the marker 21,326 tokens vs 17,501; `-ub 64` prefill ~620 vs ~820). **Its real edge is context: 131072 with vision on one card, where the 27B is run at 65536 (measured ceiling 73728, dies at 81920) and at 49152 in vision mode.**

## Model-specific facts

- **Reasoning effort is a dial 0.0–0.99**: `none`=0.0, `minimal`=0.1, `low`=0.2, `medium`=0.7, `high`=0.9, `xhigh`/`max`=0.99, or any number. **Default when unset = 0.9.** `none` turns thinking off (no separate switch). `medium` injects "Thinking effort level: 0.7". Can be set per request via `chat_template_kwargs`.
- **Hidden VRAM: attention position-bias table.** llama.cpp builds a dense fp32 table sized ~context × ubatch (≈12 GiB at 128K with -ub 512). That is why -ub must drop as context grows. See [../levers/ubatch.md](../levers/ubatch.md).
- No MTP tensors inside the GGUF (0 of 744). The official drafter is **DSpark** (3 layers, shipped by Thinking Machines as `mtp.safetensors`), packaged as separate GGUFs.
- GGUF arch renamed during the first week (`inkling2` → `inkling2_loop`); old builds and old files don't mix.
- Same-model reports elsewhere: stock llama.cpp on a 5060 Ti with a 4-bit quant ≈ 43 t/s (same as our Q4); custom engines (Basalt, Maya/Strata family) report ~100–115 t/s on a 5060 Ti — llama.cpp launches ~7,350 kernels per token vs ~757 in a CUDA-graph engine. Not tried here yet.

## Open

- Daily-work benchmark (real dsh tasks T1/T2 replayed from logs, `notes/2026-11-30-dailywork-bench.md`): done — 8/8 PASS; Inkling 3.7 min total at effort 0.7 / 0.9 / 0.2 vs 14.4 min for the 27B; effort levels indistinguishable; T3 (long task with compaction) skipped, so long sessions and c65536 vs c131072 remain unmeasured.
- Alternative engines (Basalt) — only if llama.cpp loses on real work.
