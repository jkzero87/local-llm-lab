# Inkling 2 Mini — text-mode context ceiling, drafter length, sampling (2026-11-30)

Base = ~/bin/start_inkling_gsq.sh flags (GSQ-RCO IQ3_S + ISTA DSpark on GPU, effort medium, no mmproj), port 8092 + API key.
Runner: notes/inkling_text_ctx.py (one log per launch: ~/logs/inkling_text_<tag>.log; VRAM < 500 MiB before each launch; cache_prompt=false).

## STEP 0 — recommended sampling
- thinkingmachines/Inkling-2-Mini generation_config.json: `do_sample: true, temperature: 1.0` — nothing else (no top_p/top_k/min_p/penalties).
- Model card (thinkingmachines and unsloth READMEs): no sampling recommendation; it warns of "repetitive reasoning" loops and recommends limiting output tokens and agent turns. ISTA-DASLab GSQ README: no sampling section. vLLM recipe / SGLang cookbook pages: no sampling values (SGLang's gsm8k example uses temperature 0).
- GGUF metadata (read earlier with GGUFReader): general.sampling.temp 1.0, top_k 0, top_p 1.0, min_p 0.
- llama-server b12868 `--help` defaults: temp 0.80, top-k 40, top-p 0.95, min-p 0.05, repeat-penalty 1.00, presence/frequency 0.00. Effective defaults of the running server: see the /props line below.
- Pre-registered rule for STEP 3: run it only if /props differs from the recommendation (temp 1.0; top_k/top_p/min_p disabled = 0 / 1.0 / 0).

## STEP 1/2 plan (written before running)
- STEP 1: c131072 -ub 64 (baseline) → c163840 → c196608 → c262144 at -ub 64, stop at the first failure (load OR marker); retry that size at -ub 32; certify the largest survivor with a second launch.
- STEP 2: on c131072 -ub 64, `--spec-draft-n-max` default 3 (from --help) plus 2 and 5; one code + one prose request each.

## Rows
| tag | ctx | ub | n-max | workload | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft acc | finish | correct | survived | sampling | truncated=1 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| c131072-ub64 | 131072 | 64 | 3 | marker | 14411 | 14531 | 21326 | 622.9 | 956 | 94.72 | 659/888 (74%) | stop | y | y | server defaults | 0 |
| c163840-ub64 | 163840 | 64 | 3 | marker | 15295 | 15415 | 21326 | 620.3 | 506 | 93.18 | 347/477 (73%) | stop | y | y | server defaults | 0 |
| c196608-ub64 | 196608 | 64 | 3 | load |  | 14519 | | | | | | | | n — died during load rc=1 | server defaults | 0 |
| c196608-ub32 | 196608 | 32 | 3 | load |  | 14473 | | | | | | | | n — died during load rc=1 | server defaults | 0 |
| c163840-ub64-r2 | 163840 | 64 | 3 | marker | 15295 | 15415 | 21326 | 619.8 | 714 | 97.34 | 498/645 (77%) | stop | y | y | server defaults | 0 |

**STEP 1 result: largest surviving text config c163840 -ub 64; certified (2 launches): y** (first failure at -ub 64: c196608)

| c131072-ub64-nmax3 | 131072 | 64 | 3 | code | 14411 | 14519 | 57 | 132.8 | 2175 | 94.56 | 1348/2478 (54%) | stop |  | y | server defaults | 0 |
| c131072-ub64-nmax3 | 131072 | 64 | 3 | prose | 14411 | 14519 | 30 | 195.2 | 271 | 77.61 | 140/390 (36%) | stop |  | y | server defaults | 0 |
| c131072-ub64-nmax2 | 131072 | 64 | 2 | code | 14407 | 14513 | 57 | 133.2 | 1920 | 99.41 | 1104/1630 (68%) | stop |  | y | server defaults | 0 |
| c131072-ub64-nmax2 | 131072 | 64 | 2 | prose | 14407 | 14513 | 30 | 199.7 | 238 | 94.79 | 127/220 (58%) | stop |  | y | server defaults | 0 |
| c131072-ub64-nmax5 | 131072 | 64 | 5 | code | 14417 | 14525 | 57 | 133.5 | 2259 | 94.17 | 1589/3345 (48%) | stop |  | y | server defaults | 0 |
| c131072-ub64-nmax5 | 131072 | 64 | 5 | prose | 14417 | 14525 | 30 | 185.0 | 348 | 72.18 | 209/690 (30%) | stop |  | y | server defaults | 0 |

/props default_generation_settings (start_inkling_gsq.sh, read after STEP 2; the runner's own /props line was skipped by a guard bug): {"temperature": 1.0, "top_k": 50, "top_p": 1.0, "min_p": 0.0, "repeat_penalty": 1.0, "presence_penalty": 0.0, "frequency_penalty": 0.0, "repeat_last_n": 64}. Source: the GSQ GGUF's own metadata (general.sampling.temp 1.0, top_k 50, top_p 1.0, min_p 0.0), which overrides the --help defaults. This equals HF sampling with the official generation_config (temperature 1.0 + transformers defaults top_k 50, top_p 1.0).
STEP 3 decision: temperature already matches the official value; the pre-registered rule named top_k 0 (from the unsloth GGUF), which differs from 50 → STEP 3 runs: marker x3 with server defaults vs x3 with {temperature 1.0, top_k 0, top_p 1.0, min_p 0} per request, on c131072 -ub 64.

| tag | ctx | ub | n-max | workload | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft acc | finish | correct | survived | sampling | truncated=1 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| s3-defaults | 131072 | 64 | 3 | marker#1 | 14411 | 14531 | 21326 | 620.8 | 520 | 88.65 | 348/516 (67%) | stop | n | y | server defaults | 0 |
| s3-defaults | 131072 | 64 | 3 | marker#2 | 14411 | 14531 | 21326 | 622.7 | 779 | 90.42 | 524/762 (69%) | stop | y | y | server defaults | 0 |
| s3-defaults | 131072 | 64 | 3 | marker#3 | 14411 | 14531 | 21326 | 621.9 | 1233 | 97.10 | 860/1116 (77%) | stop | y | y | server defaults | 0 |
| s3-topk0 | 131072 | 64 | 3 | marker#1 | 14411 | 14531 | 21326 | 618.2 | 351 | 75.68 | 226/372 (61%) | stop | n | y | {"temperature": 1.0, "top_k": 0, "top_p": 1.0, "min_p": 0.0} | 0 |
| s3-topk0 | 131072 | 64 | 3 | marker#2 | 14411 | 14531 | 21326 | 621.6 | 635 | 79.55 | 422/636 (66%) | stop | y | y | {"temperature": 1.0, "top_k": 0, "top_p": 1.0, "min_p": 0.0} | 0 |
| s3-topk0 | 131072 | 64 | 3 | marker#3 | 14411 | 14531 | 21326 | 621.5 | 459 | 78.42 | 301/471 (64%) | stop | y | y | {"temperature": 1.0, "top_k": 0, "top_p": 1.0, "min_p": 0.0} | 0 |

STEP 3 result: server defaults 2/3 (gen 88.7 / 90.4 / 97.1 t/s, 520 / 779 / 1233 tokens), top_k 0 2/3 (75.7 / 79.6 / 78.4 t/s, 351 / 635 / 459 tokens). Both misses answered "5" (the same skip-one-definition miss seen earlier). top_k 0 lowered draft acceptance (61–66% vs 67–77%) and gen speed; accuracy is not separable (2 vs 2). Keep the server defaults.

## Summary
- Context (text, no mmproj, ISTA DSpark on GPU): c131072 -ub 64 peak 14,531 MiB; **c163840 -ub 64 certified** (2 launches, marker correct both, peak 15,415 MiB of 16,311, prefill ~620 t/s — same as c131072, gen 93–97 t/s); c196608 fails at load at -ub 64 and at -ub 32: the drafter's compute buffer (795 / 781 MiB) no longer fits ("failed to create MTP context"), so -ub 32 does not help there.
- Drafter length (c131072 -ub 64, one request each): n-max 2 → code 99.4 t/s (68% acc), prose 94.8 (58%); n-max 3 (default) → 94.6 (54%), 77.6 (36%); n-max 5 → 94.2 (48%), 72.2 (30%). n-max 2 wins both; the prose gap (+22%) is larger than the code gap (+5%, within noise). One request per cell.
- Sampling: the effective defaults already are the official temperature 1.0 (GGUF metadata: top_k 50, top_p 1.0, min_p 0); top_k 0 was slower and no more accurate.
- GSQ marker accuracy so far: 32/36 correct across all runs today; all 4 misses answer "5". Not conclusive at temperature 1.0, but it is a repeated miss.
