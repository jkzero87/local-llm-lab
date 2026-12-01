# Inkling 2 Mini — --n-cpu-moe sweep (2026-11-30)

Binary: ~/llama.cpp-inkling/build/bin/llama-server (build 12868). GPU: RTX 5060 Ti 16 GB.
Base: `-ngl 99 --n-cpu-moe N -fa on -c CTX -ub 256 -ctk q8_0 -ctv q8_0 -t 6 --parallel 1 --reasoning-effort medium --port 8093`
Marker: ~/bench/marcador_17500_v1.json → POST /v1/chat/completions, max_tokens overridden to 8192. Correct answer = 6.

## Preflight (Q4 GGUF metadata)
- arch inkling2_loop, **block_count L = 24**, expert_count 128, expert_used_count 8, context_length 1048576, sliding_window 1024; loop.count 3 over layers 6–18.
- Default sampling in GGUF: temp 1.0, top_k 0, top_p 1.0, min_p 0.
- Chat template reasoning vocabulary: `reasoning_effort` string in {none: 0.0, minimal: 0.1, low: 0.2, medium: 0.7, high: 0.9, xhigh: 0.99, max: 0.99}, or a float in [0.0, 0.99]; any other string raises. Default when unset = 0.9. Rendered as a system message "Thinking effort level: X". No separate enable_thinking switch: thinking is disabled with `none` (effort 0). `medium` is accepted → passed via `--reasoning-effort medium`.
- `--n-cpu-moe N` exists: keeps MoE weights of the first N layers on CPU.

## Pass rule (written before running)
Pass = server reaches /health 200, marker returns HTTP 200 with timings, server still alive afterward. Correct = final content states 6. Certified = two separate launches both pass.

## Results
| quant | ctx | N | run | VRAM after load MiB | VRAM peak MiB | prompt_n | prefill t/s | predicted_n | gen t/s | finish | correct | survived | log |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Q4 | 32768 | 24 | 1 | 9133 | 9157 | 21326 | 96.7 | 885 | 13.30 | stop | y | y | inkling_Q4_c32768_N24.log |
| Q4 | 32768 | 20 | 1 | 13263 | 13285 | 21326 | 129.1 | 1150 | 16.89 | stop | y | y | inkling_Q4_c32768_N20.log |
| Q4 | 32768 | 16 | 1 | 14359 | 14381 | 21326 | 159.3 | 1177 | 19.91 | stop | y | y | inkling_Q4_c32768_N16.log |
| Q4 | 32768 | 12 | 1 | 14357 | 14379 | 21326 | 203.9 | 830 | 24.86 | stop | y | y | inkling_Q4_c32768_N12.log |
| Q4 | 32768 | 8 | 1 | 14359 | 14381 | 21326 | 282.7 | 1185 | 33.28 | stop | y | y | inkling_Q4_c32768_N8.log |
| Q4 | 32768 | 4 | 1 | 15465 | 15487 | 21326 | 461.7 | 495 | 42.73 | stop | y | y | inkling_Q4_c32768_N4.log |
| Q4 | 32768 | 0 | 1 |  | 149 |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_c32768_N0.log |
| Q4 | 32768 | 1 | 1 |  | 149 |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_c32768_N1.log |
| Q4 | 32768 | 2 | 1 |  | 15389 |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_c32768_N2.log |
| Q4 | 32768 | 3 | 1 |  | 14843 |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_c32768_N3.log |
| Q4 | 32768 | 4 | 2 | 15465 | 15487 | 21326 | 461.2 | 1637 | 42.61 | stop | y | y | inkling_Q4_c32768_N4_r2.log |

**CERTIFIED Q4 c32768: --n-cpu-moe 4** (two launches passed)

| Q4 | 65536 | 4 | 1 |  | 14295 |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_c65536_N4.log |
| Q4 | 65536 | 6 | 1 | 15183 | 15205 | 21326 | 351.0 | 591 | 39.76 | stop | y | y | inkling_Q4_c65536_N6.log |
| Q4 | 65536 | 6 | 2 | 15183 | 15205 | 21326 | 350.6 | 579 | 39.64 | stop | y | y | inkling_Q4_c65536_N6_r2.log |

**CERTIFIED Q4 c65536: --n-cpu-moe 6** (two launches passed)

| Q8 | 32768 | 24 | 1 | 10069 | 10113 | 21326 | 79.3 | 844 | 13.67 | stop | y | y | inkling_Q8_c32768_N24.log |
| Q8 | 32768 | 20 | 1 |  | 10129 |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q8_c32768_N20.log |
| Q8 | 32768 | 21 | 1 |  | 15791 |  |  |  |  |  | n | n — died during load rc=-6 | inkling_Q8_c32768_N21.log |
| Q8 | 32768 | 22 | 1 | 13957 | 14001 | 21326 | 98.7 | 1162 | 14.75 | stop | y | y | inkling_Q8_c32768_N22.log |
| Q8 | 32768 | 22 | 2 | 13957 | 14001 | 21326 | 98.6 | 646 | 14.79 | stop | y | y | inkling_Q8_c32768_N22_r2.log |

**CERTIFIED Q8 c32768: --n-cpu-moe 22** (two launches passed)

| Q8 | 65536 | 22 | 1 | 14677 | 14721 | 21326 | 98.7 | 704 | 14.74 | stop | y | y | inkling_Q8_c65536_N22.log |
| Q8 | 65536 | 22 | 2 | 14677 | 14721 | 21326 | 98.7 | 1022 | 14.78 | stop | y | y | inkling_Q8_c65536_N22_r2.log |

**CERTIFIED Q8 c65536: --n-cpu-moe 22** (two launches passed)


## Summary
- Marker is 21,326 tokens with the Inkling tokenizer (not 17.5k). Every passing run answered 6 (correct), finish=stop. Prefill/gen are single-run numbers; reruns at the same config agreed within 1%.
- **Q4_K_XL c32768: `--n-cpu-moe 4`** — 15.5 GB, prefill ~462 t/s, gen ~42.7 t/s. N=3/2/1/0 OOM at load or context creation.
- **Q4_K_XL c65536: `--n-cpu-moe 6`** — 15.2 GB, prefill ~351 t/s, gen ~39.7 t/s. N=4 OOM (compute pp buffer).
- **Q8_K_XL c32768: `--n-cpu-moe 22`** — 14.0 GB, prefill ~99 t/s, gen ~14.8 t/s. N=21 aborted in warm-up (cuBLAS OOM, rc -6); N=20 OOM asking for a 6.9 GB compute buffer.
- **Q8_K_XL c65536: `--n-cpu-moe 22`** — 14.7 GB, same speeds.
- Unexplained, not investigated: Q4 VRAM after load is a flat 14.36 GB at N=16/12/8 while speed still rises; Q8 at N≤20 asks for a multi-GB cuBLAS compute buffer (F32 mul_mat path), which suggests some expert tensors in the Q8_K_XL file are not in a quant type the MMQ kernels handle. The logs at default verbosity do not print buffer sizes.
- Not measured: run-to-run variance beyond 2 launches; contexts above 65536; long generations.

## Q4 continuation — DSpark drafter and context ceiling
Drafter: dspark-Inkling-2-Mini-Q8_0.gguf, `-md <it> --spec-type draft-dspark -ctkd q8_0 -ctvd q8_0` (n-max default 3). Workloads: marker (correct=6), code (JIRA dataclass prompt, max_tokens 4096, correct = largest code block parses with ast and has @dataclass), prose (MoE in 5 sentences, max_tokens 1024). Winner rule (written before running): drafter wins if the mean of its gen t/s ratios vs no-drafter on marker and code is > 1. STEP 2 stops when marker gen t/s < 20.

| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft_n | accepted | acc | finish | correct | survived | log |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| dspark | 6 | 65536 | 1 | marker | 3 |  | 15195 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_dspark_c65536_N6.log |
| dspark | 6 | 65536 | 1 | code | 3 |  | 15195 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_dspark_c65536_N6.log |
| dspark | 6 | 65536 | 1 | prose | 3 |  | 15195 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_dspark_c65536_N6.log |
| dspark | 7 | 65536 | 1 | marker | 3 |  | 15089 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_dspark_c65536_N7.log |
| dspark | 7 | 65536 | 1 | code | 3 |  | 15089 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_dspark_c65536_N7.log |
| dspark | 7 | 65536 | 1 | prose | 3 |  | 15089 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_dspark_c65536_N7.log |
| dspark | 8 | 65536 | 1 | marker | 3 |  | 15091 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_dspark_c65536_N8.log |
| dspark | 8 | 65536 | 1 | code | 3 |  | 15091 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_dspark_c65536_N8.log |
| dspark | 8 | 65536 | 1 | prose | 3 |  | 15091 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_Q4_dspark_c65536_N8.log |
| dspark-ngld0 | 6 | 65536 | 1 | marker | 3 | 15711 | 15835 | 21326 | 346.6 | 1055 | 32.04 | 1005 | 720 | 72% | stop | y | y | inkling_Q4_dspark-ngld0_c65536_N6.log |
| dspark-ngld0 | 6 | 65536 | 1 | code | 3 | 15711 | 15835 | 45 | 66.9 | 3839 | 32.99 | 4137 | 2459 | 59% | stop | y | y | inkling_Q4_dspark-ngld0_c65536_N6.log |
| dspark-ngld0 | 6 | 65536 | 1 | prose | 3 | 15711 | 15835 | 18 | 76.5 | 395 | 29.61 | 501 | 227 | 45% | stop | 5 sentences | y | inkling_Q4_dspark-ngld0_c65536_N6.log |
| nodraft | 6 | 65536 | 1 | marker | - | 15183 | 15205 | 21326 | 350.5 | 859 | 38.34 |  |  |  | stop | y | y | inkling_Q4_nodraft_c65536_N6.log |
| nodraft | 6 | 65536 | 1 | code | - | 15183 | 15205 | 45 | 66.2 | 1670 | 40.72 |  |  |  | stop | y | y | inkling_Q4_nodraft_c65536_N6.log |
| nodraft | 6 | 65536 | 1 | prose | - | 15183 | 15205 | 18 | 88.1 | 380 | 41.45 |  |  |  | stop | 5 sentences | y | inkling_Q4_nodraft_c65536_N6.log |

### STEP A — Q4_K_XL -ub effect at c65536
Tags q4-ub128 / q4-ub64; N steps down by 1 from 6; N=0 means no --n-cpu-moe. The -ub 256 baseline is tag `nodraft` N=6 above.

| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft_n | accepted | acc | finish | correct | survived | log |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| q4-ub128 | 6 | 65536 | 1 | marker | - | 15125 | 15159 | 21326 | 194.2 | 697 | 37.31 |  |  |  | stop | y | y | inkling_q4-ub128_c65536_N6.log |
| q4-ub128 | 5 | 65536 | 1 | marker | - | 15567 | 15599 | 21326 | 224.7 | 1102 | 39.63 |  |  |  | stop | y | y | inkling_q4-ub128_c65536_N5.log |
| q4-ub128 | 4 | 65536 | 1 | marker | - |  | 14295 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub128_c65536_N4.log |
| q4-ub128 | 5 | 65536 | 2 | marker | - | 15567 | 15599 | 21326 | 225.2 | 689 | 39.26 |  |  |  | stop | y | y | inkling_q4-ub128_c65536_N5_r2.log |

**CERTIFIED q4-ub128 c65536: N=5** (marker gen 39.63 t/s, prefill 224.7 t/s)
| q4-ub64 | 6 | 65536 | 1 | marker | - | 15097 | 15129 | 21326 | 104.7 | 651 | 38.51 |  |  |  | stop | y | y | inkling_q4-ub64_c65536_N6.log |
| q4-ub64 | 5 | 65536 | 1 | marker | - | 15537 | 15567 | 21326 | 122.2 | 662 | 39.91 |  |  |  | stop | y | y | inkling_q4-ub64_c65536_N5.log |
| q4-ub64 | 4 | 65536 | 1 | marker | - |  | 14295 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64_c65536_N4.log |
| q4-ub64 | 5 | 65536 | 2 | marker | - | 15537 | 15567 | 21326 | 122.1 | 612 | 39.76 |  |  |  | stop | y | y | inkling_q4-ub64_c65536_N5_r2.log |

**CERTIFIED q4-ub64 c65536: N=5** (marker gen 39.91 t/s, prefill 122.2 t/s)

**STEP A best: -ub 64 (q4-ub64 N=5, marker gen 39.91 t/s)**

### STEP B — GSQ-RCO IQ3_S (ISTA-DASLab)
Tags gsq-ub<U>; N=0 = no --n-cpu-moe, raised by 1 until the marker survives. Best 65536 config = higher marker gen t/s.

| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft_n | accepted | acc | finish | correct | survived | log |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gsq-ub256 | 0 | 32768 | 1 | marker | - | 11177 | 11197 | 21326 | 1009.9 | 834 | 64.61 |  |  |  | stop | y | y | inkling_gsq-ub256_c32768_N0.log |
| gsq-ub128 | 0 | 65536 | 1 | marker | - | 11813 | 11843 | 21326 | 755.8 | 820 | 64.51 |  |  |  | stop | y | y | inkling_gsq-ub128_c65536_N0.log |
| gsq-ub64 | 0 | 65536 | 1 | marker | - | 11771 | 11799 | 21326 | 611.3 | 615 | 64.21 |  |  |  | stop | y | y | inkling_gsq-ub64_c65536_N0.log |
| gsq-ub64 | 0 | 131072 | 1 | marker | - | 13139 | 13167 | 21326 | 611.2 | 822 | 64.78 |  |  |  | stop | y | y | inkling_gsq-ub64_c131072_N0.log |
| gsq-ub128 | 0 | 65536 | 2 | marker | - | 11813 | 11843 | 21326 | 754.4 | 918 | 64.18 |  |  |  | stop | y | y | inkling_gsq-ub128_c65536_N0_r2.log |

**CERTIFIED gsq-ub128 c65536: N=0** (marker gen 64.51 t/s, prefill 755.8 t/s)
| gsq-ub64 | 0 | 131072 | 2 | marker | - | 13139 | 13167 | 21326 | 611.3 | 580 | 64.68 |  |  |  | stop | n | y | inkling_gsq-ub64_c131072_N0_r2.log |

**CERTIFIED gsq-ub64 c131072: N=0** (marker gen 64.78 t/s, prefill 611.2 t/s)

### STEP C — Q4_K_XL c131072 -ub 64
Tag q4-ub64 at ctx 131072; N starts at the STEP A -ub 64 N, +2 until the marker survives; stop if gen < 20 t/s.

| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft_n | accepted | acc | finish | correct | survived | log |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| q4-ub64 | 5 | 131072 | 1 | marker | - |  | 13749 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64_c131072_N5.log |
| q4-ub64 | 7 | 131072 | 1 | marker | - |  | 12655 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64_c131072_N7.log |
| q4-ub64 | 9 | 131072 | 1 | marker | - |  | 11561 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64_c131072_N9.log |
| q4-ub64 | 11 | 131072 | 1 | marker | - |  | 10469 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64_c131072_N11.log |
| q4-ub64 | 13 | 131072 | 1 | marker | - |  | 9379 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64_c131072_N13.log |
| q4-ub64 | 15 | 131072 | 1 | marker | - |  | 8281 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64_c131072_N15.log |
| q4-ub64 | 17 | 131072 | 1 | marker | - |  | 7187 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64_c131072_N17.log |
| q4-ub64 | 19 | 131072 | 1 | marker | - | 15813 | 15847 |  |  |  |  |  |  |  |  | n | n — server not alive after workloads | inkling_q4-ub64_c131072_N19.log |
| q4-ub64 | 21 | 131072 | 1 | marker | - | 14233 | 14271 | 21326 | 32.0 | 1061 | 16.11 |  |  |  | stop | y | y | inkling_q4-ub64_c131072_N21.log |

**q4-ub64 c131072: survives at N=21 but marker gen 16.11 t/s < 20 — limit**

### STEP D — DSpark on the winners
Same N/ctx/-ub with and without the drafter; --spec-draft-n-ubatch = -ub; draft on GPU first, else -ngld 0.

| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft_n | accepted | acc | finish | correct | survived | log |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| q4-ub64-nodraft | 5 | 65536 | 1 | marker | - | 15537 | 15567 | 21326 | 122.4 | 822 | 40.40 |  |  |  | stop | y | y | inkling_q4-ub64-nodraft_c65536_N5_2.log |
| q4-ub64-nodraft | 5 | 65536 | 1 | code | - | 15537 | 15567 | 45 | 78.2 | 1961 | 43.03 |  |  |  | stop | y | y | inkling_q4-ub64-nodraft_c65536_N5_2.log |
| q4-ub64-nodraft | 5 | 65536 | 1 | prose | - | 15537 | 15567 | 18 | 91.2 | 382 | 43.19 |  |  |  | stop | 5 sentences | y | inkling_q4-ub64-nodraft_c65536_N5_2.log |
| q4-ub64-dspark | 5 | 65536 | 1 | marker | 3 |  | 15549 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64-dspark_c65536_N5.log |
| q4-ub64-dspark | 5 | 65536 | 1 | code | 3 |  | 15549 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64-dspark_c65536_N5.log |
| q4-ub64-dspark | 5 | 65536 | 1 | prose | 3 |  | 15549 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64-dspark_c65536_N5.log |
| q4-ub64-dspark-ngld0 | 5 | 65536 | 1 | marker | 3 |  | 15549 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64-dspark-ngld0_c65536_N5.log |
| q4-ub64-dspark-ngld0 | 5 | 65536 | 1 | code | 3 |  | 15549 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64-dspark-ngld0_c65536_N5.log |
| q4-ub64-dspark-ngld0 | 5 | 65536 | 1 | prose | 3 |  | 15549 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_q4-ub64-dspark-ngld0_c65536_N5.log |
| gsq-ub128-dspark-unsloth | 0 | 65536 | 1 | marker | 3 | 12807 | 12937 | 21326 | 763.9 | 1126 | 96.59 | 1002 | 792 | 79% | stop | y | y | inkling_gsq-ub128-dspark-unsloth_c65536_N0.log |
| gsq-ub128-dspark-unsloth | 0 | 65536 | 1 | code | 3 | 12807 | 12937 | 45 | 326.2 | 2118 | 99.37 | 2232 | 1373 | 62% | stop | y | y | inkling_gsq-ub128-dspark-unsloth_c65536_N0.log |
| gsq-ub128-dspark-unsloth | 0 | 65536 | 1 | prose | 3 | 12807 | 12937 | 18 | 170.2 | 436 | 89.44 | 528 | 260 | 49% | stop | 5 sentences | y | inkling_gsq-ub128-dspark-unsloth_c65536_N0.log |
| gsq-ub128-dspark-ista | 0 | 65536 | 1 | marker | 3 | 12713 | 12843 | 21326 | 762.4 | 974 | 92.88 | 927 | 664 | 72% | stop | y | y | inkling_gsq-ub128-dspark-ista_c65536_N0.log |
| gsq-ub128-dspark-ista | 0 | 65536 | 1 | code | 3 | 12713 | 12843 | 45 | 343.5 | 3035 | 108.00 | 3000 | 2035 | 68% | stop | y | y | inkling_gsq-ub128-dspark-ista_c65536_N0.log |
| gsq-ub128-dspark-ista | 0 | 65536 | 1 | prose | 3 | 12713 | 12843 | 18 | 164.7 | 427 | 89.72 | 531 | 249 | 47% | stop | 5 sentences | y | inkling_gsq-ub128-dspark-ista_c65536_N0.log |
| gsq-ub128-nodraft | 0 | 65536 | 1 | marker | - | 11813 | 11845 | 21326 | 753.6 | 465 | 64.39 |  |  |  | stop | y | y | inkling_gsq-ub128-nodraft_c65536_N0.log |
| gsq-ub128-nodraft | 0 | 65536 | 1 | code | - | 11813 | 11845 | 45 | 355.0 | 1637 | 71.40 |  |  |  | stop | y | y | inkling_gsq-ub128-nodraft_c65536_N0.log |
| gsq-ub128-nodraft | 0 | 65536 | 1 | prose | - | 11813 | 11845 | 18 | 170.5 | 410 | 72.75 |  |  |  | stop | 5 sentences | y | inkling_gsq-ub128-nodraft_c65536_N0.log |

### Summary — new plan (STEP A–D)
- Kept: Q8 deleted; no MTP/nextn keys or tensors in Q4 (0/744); unsloth DSpark Q8_0 (504 MB) and ISTA dspark Q8_0 (404 MB, saved as dspark-Inkling-2-Mini-Q8_0-ISTA.gguf). Cancelled: old STEP 2 (ceiling at -ub 256), never run. Paused STEP 1 rows (tags dspark / dspark-ngld0 / nodraft, -ub 256 N=6) kept as data.
- STEP A (Q4 c65536): -ub 256 N=6 (prefill ~350, gen ~38–40); -ub 128 N=5 (prefill ~225, gen ~39.5); -ub 64 N=5 (prefill ~122, gen ~40). Lower -ub saves one expert layer but halves prefill; gen differences are within noise. Driver picked -ub 64 on gen alone.
- STEP B (GSQ-RCO IQ3_S, all experts on GPU): c32768 -ub 256 prefill 1010 / gen 64.6; **certified c65536 -ub 128: prefill ~755, gen ~64.3**; **c131072 -ub 64 survived twice: prefill ~611, gen ~64.7**, but run 2 answered 5 (missed one definition in its reasoning) — survival certified, answer 1/2.
- STEP C (Q4 c131072 -ub 64): N=5–17 OOM at load (KV cache / compute), N=19 CUDA-graph OOM during the marker, N=21 survives at 16.1 t/s gen → limit (< 20 t/s).
- STEP D: Q4 -ub 64 N=5 cannot hold the drafter (GPU or -ngld 0: OOM at load). GSQ c65536 -ub 128 N=0 with drafter on GPU: unsloth gen 96.6 / 99.4 / 89.4 (marker/code/prose, acc 79/62/49%), ISTA 92.9 / 108.0 / 89.7 (acc 72/68/47%) vs no drafter 64.4 / 71.4 / 72.8. Prefill unchanged (~760). Single run each — drafter-vs-drafter difference is not measured beyond noise.
- Drafter-on-CPU (-ngld 0) rows are expected to be slower (each rejected draft costs a CPU pass) and do not judge DSpark itself.
- vs 27B reference (GSQ IQ3_S + MTP c65536: prefill ~820, gen ~57, marker correct): Inkling GSQ IQ3_S + DSpark c65536 = prefill ~760, gen ~90–108, marker correct.

### GSQ + DSpark certification
GSQ IQ3_S, no --n-cpu-moe, drafter on GPU, cache_prompt=false so every marker pays its prefill. Each launch: marker x3 (+ code x1 at c65536). Certified = both launches survive. Better drafter rule (written before running): more correct markers out of 6; tie -> higher mean marker gen t/s. Wrong answers saved to inkling-wrong-<tag>-c<ctx>-run<r>-marker<k>.txt.

| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft_n | accepted | acc | finish | correct | survived | log |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gsq-ub128-ista-cert | 0 | 65536 | 1 | marker#1 | 3 | 12713 | 12843 | 21326 | 772.9 | 845 | 92.32 | 819 | 571 | 70% | stop | y | y | inkling_gsq-ub128-ista-cert_c65536_N0.log |
| gsq-ub128-ista-cert | 0 | 65536 | 1 | marker#2 | 3 | 12713 | 12843 | 21326 | 774.1 | 619 | 81.82 | 678 | 392 | 58% | stop | y | y | inkling_gsq-ub128-ista-cert_c65536_N0.log |
| gsq-ub128-ista-cert | 0 | 65536 | 1 | marker#3 | 3 | 12713 | 12843 | 21326 | 771.6 | 771 | 92.50 | 744 | 522 | 70% | stop | y | y | inkling_gsq-ub128-ista-cert_c65536_N0.log |
| gsq-ub128-ista-cert | 0 | 65536 | 1 | code | 3 | 12713 | 12843 | 57 | 332.8 | 2296 | 96.30 | 2595 | 1430 | 55% | stop | y | y | inkling_gsq-ub128-ista-cert_c65536_N0.log |
| gsq-ub128-ista-cert | 0 | 65536 | 2 | marker#1 | 3 | 12713 | 12843 | 21326 | 765.8 | 723 | 84.92 | 759 | 469 | 62% | stop | y | y | inkling_gsq-ub128-ista-cert_c65536_N0_r2.log |
| gsq-ub128-ista-cert | 0 | 65536 | 2 | marker#2 | 3 | 12713 | 12843 | 21326 | 770.2 | 437 | 85.00 | 459 | 283 | 62% | stop | y | y | inkling_gsq-ub128-ista-cert_c65536_N0_r2.log |
| gsq-ub128-ista-cert | 0 | 65536 | 2 | marker#3 | 3 | 12713 | 12843 | 21326 | 769.9 | 877 | 89.16 | 879 | 583 | 66% | stop | y | y | inkling_gsq-ub128-ista-cert_c65536_N0_r2.log |
| gsq-ub128-ista-cert | 0 | 65536 | 2 | code | 3 | 12713 | 12843 | 57 | 335.9 | 1647 | 104.36 | 1725 | 1071 | 62% | stop | y | y | inkling_gsq-ub128-ista-cert_c65536_N0_r2.log |
| gsq-ub128-unsloth-cert | 0 | 65536 | 1 | marker#1 | 3 | 12807 | 12937 | 21326 | 765.1 | 503 | 82.63 | 525 | 327 | 62% | stop | y | y | inkling_gsq-ub128-unsloth-cert_c65536_N0.log |
| gsq-ub128-unsloth-cert | 0 | 65536 | 1 | marker#2 | 3 | 12807 | 12937 | 21326 | 769.7 | 570 | 91.31 | 537 | 390 | 73% | stop | y | y | inkling_gsq-ub128-unsloth-cert_c65536_N0.log |
| gsq-ub128-unsloth-cert | 0 | 65536 | 1 | marker#3 | 3 | 12807 | 12937 | 21326 | 769.0 | 892 | 90.16 | 855 | 606 | 71% | stop | y | y | inkling_gsq-ub128-unsloth-cert_c65536_N0.log |
| gsq-ub128-unsloth-cert | 0 | 65536 | 1 | code | 3 | 12807 | 12937 | 57 | 334.0 | 2469 | 98.38 | 2622 | 1594 | 61% | stop | y | y | inkling_gsq-ub128-unsloth-cert_c65536_N0.log |
| gsq-ub128-unsloth-cert | 0 | 65536 | 2 | marker#1 | 3 | 12807 | 12937 | 21326 | 764.8 | 539 | 88.77 | 522 | 365 | 70% | stop | y | y | inkling_gsq-ub128-unsloth-cert_c65536_N0_r2.log |
| gsq-ub128-unsloth-cert | 0 | 65536 | 2 | marker#2 | 3 | 12807 | 12937 | 21326 | 769.2 | 587 | 87.81 | 579 | 394 | 68% | stop | n | y | inkling_gsq-ub128-unsloth-cert_c65536_N0_r2.log |
| gsq-ub128-unsloth-cert | 0 | 65536 | 2 | marker#3 | 3 | 12807 | 12937 | 21326 | 769.2 | 750 | 92.89 | 699 | 516 | 74% | stop | y | y | inkling_gsq-ub128-unsloth-cert_c65536_N0_r2.log |
| gsq-ub128-unsloth-cert | 0 | 65536 | 2 | code | 3 | 12807 | 12937 | 57 | 335.1 | 2726 | 101.67 | 2802 | 1792 | 64% | stop | y | y | inkling_gsq-ub128-unsloth-cert_c65536_N0_r2.log |

**Drafter choice: ista** (ista 6/6 correct, mean marker gen 87.6; unsloth 5/6, 88.9)

| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft_n | accepted | acc | finish | correct | survived | log |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gsq-ub64-ista-cert | 0 | 131072 | 1 | marker#1 | 3 | 14411 | 14531 | 21326 | 620.4 | 795 | 88.20 | 807 | 525 | 65% | stop | y | y | inkling_gsq-ub64-ista-cert_c131072_N0.log |
| gsq-ub64-ista-cert | 0 | 131072 | 1 | marker#2 | 3 | 14411 | 14531 | 21326 | 623.6 | 919 | 89.21 | 924 | 610 | 66% | stop | y | y | inkling_gsq-ub64-ista-cert_c131072_N0.log |
| gsq-ub64-ista-cert | 0 | 131072 | 1 | marker#3 | 3 | 14411 | 14531 | 21326 | 623.3 | 658 | 88.73 | 648 | 441 | 68% | stop | y | y | inkling_gsq-ub64-ista-cert_c131072_N0.log |
| gsq-ub64-ista-cert | 0 | 131072 | 2 | marker#1 | 3 | 14411 | 14531 | 21326 | 620.3 | 898 | 98.29 | 813 | 627 | 77% | stop | y | y | inkling_gsq-ub64-ista-cert_c131072_N0_r2.log |
| gsq-ub64-ista-cert | 0 | 131072 | 2 | marker#2 | 3 | 14411 | 14531 | 21326 | 623.3 | 531 | 91.07 | 519 | 357 | 69% | stop | y | y | inkling_gsq-ub64-ista-cert_c131072_N0_r2.log |
| gsq-ub64-ista-cert | 0 | 131072 | 2 | marker#3 | 3 | 14411 | 14531 | 21326 | 623.2 | 798 | 92.21 | 774 | 539 | 70% | stop | y | y | inkling_gsq-ub64-ista-cert_c131072_N0_r2.log |

### Summary — GSQ + DSpark certification
| config | marker correct | mean marker gen t/s | mean code gen t/s | prefill t/s | draft acceptance marker / code | certified |
|---|---|---|---|---|---|---|
| GSQ c65536 -ub 128 + ISTA dspark | 6/6 | 87.6 | 100.3 | ~770 | 65% / 58% | y (2 launches) |
| GSQ c65536 -ub 128 + unsloth DSPARK | 5/6 | 88.9 | 100.0 | ~768 | 70% / 62% | y (2 launches) |
| GSQ c131072 -ub 64 + ISTA dspark | 6/6 | 91.3 | – | ~622 | 69% / – | y (2 launches) |
- The one wrong answer (unsloth, launch 2, marker 2) is a miscount: content "5", finish stop, 587 tokens; the reasoning lists the original definition plus patches 4–7 and skips one patch's definition. Same failure as the earlier c131072 no-drafter miss. Across all GSQ marker runs today: 25/27 correct (both misses = "5"); Q4: all correct (~20 runs). 2 vs 0 at temp 1.0 is not a measured quality difference.
- ISTA vs unsloth: picked ISTA by the pre-written rule (6/6 vs 5/6), but a 1-vs-0 difference and gen within 1.5% mean the two drafters are not distinguishable on these runs.

### PART 1 — UD-IQ4_XS (unsloth, 15,733,756,512 bytes)
Same flags as the GSQ reference, c65536 -ub 128. Fit: N=0,1,... until the marker survives (tag iq4-ub128). Accuracy: 2 launches x (marker x3 + code + prose), cache_prompt=false, without (iq4-ub128-nodraft) and with ISTA drafter on GPU (iq4-ub128-ista, N raised by 1 up to +3 if it does not fit). c131072 -ub 64 + ISTA only if N <= 4.
Keep rule (written by Juan before results): keep only if 6/6 AND c65536 gen within 25% of the GSQ reference.

| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft_n | accepted | acc | finish | correct | survived | log |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| iq4-ub128 | 0 | 65536 | 1 | marker | - |  | 14675 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub128_c65536_N0.log |
| iq4-ub128 | 1 | 65536 | 1 | marker | - |  | 15837 |  |  |  |  |  |  |  |  | n | n — died during load rc=-6 | inkling_iq4-ub128_c65536_N1.log |
| iq4-ub128 | 2 | 65536 | 1 | marker | - | 15399 | 15429 | 21326 | 419.6 | 759 | 47.12 |  |  |  | stop | y | y | inkling_iq4-ub128_c65536_N2.log |

**IQ4_XS fits c65536 -ub 128 at N=2 (no drafter)**

| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft_n | accepted | acc | finish | correct | survived | log |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| iq4-ub128-nodraft | 2 | 65536 | 1 | marker#1 | - | 15399 | 15429 | 21326 | 419.0 | 691 | 47.12 |  |  |  | stop | y | y | inkling_iq4-ub128-nodraft_c65536_N2.log |
| iq4-ub128-nodraft | 2 | 65536 | 1 | marker#2 | - | 15399 | 15429 | 21326 | 419.6 | 595 | 46.70 |  |  |  | stop | y | y | inkling_iq4-ub128-nodraft_c65536_N2.log |
| iq4-ub128-nodraft | 2 | 65536 | 1 | marker#3 | - | 15399 | 15429 | 21326 | 419.8 | 885 | 47.14 |  |  |  | stop | y | y | inkling_iq4-ub128-nodraft_c65536_N2.log |
| iq4-ub128-nodraft | 2 | 65536 | 1 | code | - | 15399 | 15429 | 57 | 154.4 | 2470 | 50.32 |  |  |  | stop | y | y | inkling_iq4-ub128-nodraft_c65536_N2.log |
| iq4-ub128-nodraft | 2 | 65536 | 1 | prose | - | 15399 | 15429 | 30 | 154.6 | 433 | 51.25 |  |  |  | stop | 5 sentences | y | inkling_iq4-ub128-nodraft_c65536_N2.log |
| iq4-ub128-nodraft | 2 | 65536 | 2 | marker#1 | - | 15399 | 15429 | 21326 | 420.2 | 409 | 47.47 |  |  |  | stop | y | y | inkling_iq4-ub128-nodraft_c65536_N2_r2.log |
| iq4-ub128-nodraft | 2 | 65536 | 2 | marker#2 | - | 15399 | 15429 | 21326 | 421.1 | 940 | 47.19 |  |  |  | stop | y | y | inkling_iq4-ub128-nodraft_c65536_N2_r2.log |
| iq4-ub128-nodraft | 2 | 65536 | 2 | marker#3 | - | 15399 | 15429 | 21326 | 421.3 | 881 | 47.18 |  |  |  | stop | y | y | inkling_iq4-ub128-nodraft_c65536_N2_r2.log |
| iq4-ub128-nodraft | 2 | 65536 | 2 | code | - | 15399 | 15429 | 57 | 155.6 | 2899 | 50.11 |  |  |  | stop | y | y | inkling_iq4-ub128-nodraft_c65536_N2_r2.log |
| iq4-ub128-nodraft | 2 | 65536 | 2 | prose | - | 15399 | 15429 | 30 | 143.5 | 385 | 50.73 |  |  |  | stop | 5 sentences | y | inkling_iq4-ub128-nodraft_c65536_N2_r2.log |
| iq4-ub128-ista | 2 | 65536 | 1 | marker#1 | 3 |  | 15787 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub128-ista_c65536_N2.log |
| iq4-ub128-ista | 2 | 65536 | 1 | marker#2 | 3 |  | 15787 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub128-ista_c65536_N2.log |
| iq4-ub128-ista | 2 | 65536 | 1 | marker#3 | 3 |  | 15787 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub128-ista_c65536_N2.log |
| iq4-ub128-ista | 2 | 65536 | 1 | code | 3 |  | 15787 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub128-ista_c65536_N2.log |
| iq4-ub128-ista | 2 | 65536 | 1 | prose | 3 |  | 15787 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub128-ista_c65536_N2.log |
| iq4-ub128-ista | 3 | 65536 | 1 | marker#1 | 3 | 15751 | 15817 |  |  |  |  |  |  |  |  | n | n — server not alive after workloads | inkling_iq4-ub128-ista_c65536_N3.log |
| iq4-ub128-ista | 3 | 65536 | 1 | marker#2 | 3 | 15751 | 15817 |  |  |  |  |  |  |  |  | n | n — server not alive after workloads | inkling_iq4-ub128-ista_c65536_N3.log |
| iq4-ub128-ista | 3 | 65536 | 1 | marker#3 | 3 | 15751 | 15817 |  |  |  |  |  |  |  |  | n | n — server not alive after workloads | inkling_iq4-ub128-ista_c65536_N3.log |
| iq4-ub128-ista | 3 | 65536 | 1 | code | 3 | 15751 | 15817 |  |  |  |  |  |  |  |  | n | n — server not alive after workloads | inkling_iq4-ub128-ista_c65536_N3.log |
| iq4-ub128-ista | 3 | 65536 | 1 | prose | 3 | 15751 | 15817 |  |  |  |  |  |  |  |  | n | n — server not alive after workloads | inkling_iq4-ub128-ista_c65536_N3.log |
| iq4-ub128-ista | 4 | 65536 | 1 | marker#1 | 3 | 15205 | 15335 | 21326 | 266.1 | 611 | 58.50 | 582 | 416 | 71% | stop | y | y | inkling_iq4-ub128-ista_c65536_N4.log |
| iq4-ub128-ista | 4 | 65536 | 1 | marker#2 | 3 | 15205 | 15335 | 21326 | 266.7 | 1007 | 63.82 | 864 | 718 | 83% | stop | y | y | inkling_iq4-ub128-ista_c65536_N4.log |
| iq4-ub128-ista | 4 | 65536 | 1 | marker#3 | 3 | 15205 | 15335 | 21326 | 266.7 | 664 | 59.37 | 618 | 457 | 74% | stop | y | y | inkling_iq4-ub128-ista_c65536_N4.log |
| iq4-ub128-ista | 4 | 65536 | 1 | code | 3 | 15205 | 15335 | 57 | 98.4 | 2551 | 59.55 | 2694 | 1652 | 61% | stop | y | y | inkling_iq4-ub128-ista_c65536_N4.log |
| iq4-ub128-ista | 4 | 65536 | 1 | prose | 3 | 15205 | 15335 | 30 | 112.7 | 385 | 51.06 | 495 | 219 | 44% | stop | 5 sentences | y | inkling_iq4-ub128-ista_c65536_N4.log |
| iq4-ub128-ista | 4 | 65536 | 2 | marker#1 | 3 | 15205 | 15335 | 21326 | 266.4 | 1058 | 59.33 | 981 | 730 | 74% | stop | y | y | inkling_iq4-ub128-ista_c65536_N4_r2.log |
| iq4-ub128-ista | 4 | 65536 | 2 | marker#2 | 3 | 15205 | 15335 | 21326 | 266.5 | 830 | 54.39 | 852 | 546 | 64% | stop | y | y | inkling_iq4-ub128-ista_c65536_N4_r2.log |
| iq4-ub128-ista | 4 | 65536 | 2 | marker#3 | 3 | 15205 | 15335 | 21326 | 266.7 | 919 | 53.59 | 957 | 599 | 63% | stop | y | y | inkling_iq4-ub128-ista_c65536_N4_r2.log |
| iq4-ub128-ista | 4 | 65536 | 2 | code | 3 | 15205 | 15335 | 57 | 98.1 | 1856 | 61.30 | 1902 | 1221 | 64% | stop | y | y | inkling_iq4-ub128-ista_c65536_N4_r2.log |
| iq4-ub128-ista | 4 | 65536 | 2 | prose | 3 | 15205 | 15335 | 30 | 112.2 | 334 | 55.12 | 396 | 201 | 51% | stop | 5 sentences | y | inkling_iq4-ub128-ista_c65536_N4_r2.log |

**IQ4_XS + ISTA drafter fits at N=4**

| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft_n | accepted | acc | finish | correct | survived | log |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| iq4-ub64-ista | 0 | 131072 | 1 | marker#1 | 3 |  | 14675 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N0.log |
| iq4-ub64-ista | 0 | 131072 | 1 | marker#2 | 3 |  | 14675 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N0.log |
| iq4-ub64-ista | 0 | 131072 | 1 | marker#3 | 3 |  | 14675 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N0.log |
| iq4-ub64-ista | 1 | 131072 | 1 | marker#1 | 3 |  | 14127 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N1.log |
| iq4-ub64-ista | 1 | 131072 | 1 | marker#2 | 3 |  | 14127 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N1.log |
| iq4-ub64-ista | 1 | 131072 | 1 | marker#3 | 3 |  | 14127 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N1.log |
| iq4-ub64-ista | 2 | 131072 | 1 | marker#1 | 3 |  | 13581 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N2.log |
| iq4-ub64-ista | 2 | 131072 | 1 | marker#2 | 3 |  | 13581 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N2.log |
| iq4-ub64-ista | 2 | 131072 | 1 | marker#3 | 3 |  | 13581 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N2.log |
| iq4-ub64-ista | 3 | 131072 | 1 | marker#1 | 3 |  | 13033 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N3.log |
| iq4-ub64-ista | 3 | 131072 | 1 | marker#2 | 3 |  | 13033 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N3.log |
| iq4-ub64-ista | 3 | 131072 | 1 | marker#3 | 3 |  | 13033 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N3.log |
| iq4-ub64-ista | 4 | 131072 | 1 | marker#1 | 3 |  | 15655 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N4.log |
| iq4-ub64-ista | 4 | 131072 | 1 | marker#2 | 3 |  | 15655 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N4.log |
| iq4-ub64-ista | 4 | 131072 | 1 | marker#3 | 3 |  | 15655 |  |  |  |  |  |  |  |  | n | n — died during load rc=1 | inkling_iq4-ub64-ista_c131072_N4.log |

**IQ4_XS c131072 -ub 64 + ISTA: no fit at N<=4, skipped**

| tag | N | ctx | run | workload | n-max | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft_n | accepted | acc | finish | correct | survived | log |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

### PART 1 summary — UD-IQ4_XS (15.73 GB)
| config | N | VRAM load / peak | prefill (marker) | gen marker / code / prose | acceptance marker / code / prose | marker correct |
|---|---|---|---|---|---|---|
| IQ4_XS c65536 -ub 128, no drafter | 2 | 15399 / 15429 | ~420 | 47.1 / 50.2 / 51.0 | – | 6/6 |
| IQ4_XS c65536 -ub 128 + ISTA (GPU) | 4 | 15205 / 15335 | ~267 | 58.2 / 60.4 / 53.1 | 71% / 63% / 47% | 6/6 |
| GSQ IQ3_S c65536 -ub 128 + ISTA (reference) | 0 | ~12700 / ~12850 | ~770 | 87.6 / 100.3 / ~90 | 65% / 58% / 47% | 6/6 |
- N=0/1 fail at load (N=1: cuBLAS handle allocation failed, rc -6); drafter at N=2 OOM at load, N=3 OOM creating a cuBLAS handle during the first request. c131072 -ub 64 + ISTA: OOM at load for N=0–4, skipped per rule.

### PART 2 — cleanup (2026-11-30)
- Keep rule for IQ4_XS: 6/6 AND c65536 gen within 25% of GSQ. Result: 6/6, but marker gen 58.2 vs 87.6 t/s (−34%) → **deleted**.
- Deleted: Inkling-2-Mini-UD-Q4_K_XL.gguf (superseded by GSQ IQ3_S: slower, needs --n-cpu-moe, no room for the drafter), dspark-Inkling-2-Mini-Q8_0.gguf (unsloth drafter; ISTA kept, equal speed, 100 MB smaller, 6/6), Inkling-2-Mini-UD-IQ4_XS.gguf (keep rule above). Q8_K_XL had been deleted earlier. All measurements stay in this file.
- Kept: Inkling-2-Mini-GSQ-RCO-IQ3_S.gguf, dspark-Inkling-2-Mini-Q8_0-ISTA.gguf, mmproj-Inkling-2-Mini-BF16.gguf (PART 4).

### PART 4 — vision (mmproj-BF16, 641,805,760 bytes)
GSQ IQ3_S + `--mmproj mmproj-Inkling-2-Mini-BF16.gguf`, port 8093. Image: one terminal screenshot (Screenshot From 2026-11-30 15-34-54.png, 1361x1302, apt output). Prompt: "Read the visible text in this image and list the 3 most important items." max_tokens 4096. Then the marker once in the same launch.


### PART 3 — usable from dsh (2026-11-30)
- ~/bin/start_inkling_gsq.sh: GSQ IQ3_S + ISTA DSpark, c131072 -ub 64 --spec-draft-n-ubatch 64, :8092, `--host 0.0.0.0 --api-key-file ~/.config/llama/api_key` (as manifiestate; start_27b_gsq.sh has neither flag). Detached with setsid nohup, log ~/logs/inkling_gsq_<date>_<time>.log, refuses if :8092 is in use. CUDA graphs left on (Inkling was measured with them; GGML_CUDA_DISABLE_GRAPHS is a 27B-MTP setting).
- ~/bin/chao: unchanged; it stops whatever llama-server owns :8092 (verified).
- dsh entry: desktop profile ~/.local/share/deepseek-harness/profiles/desktop/cordis.patch.yml (the file the installed app loads; ~/.dsh/profiles/web belongs to the removed global dsh), backup cordis.patch.yml.bak-20261130. One model added under llamacpp-local after the 27B text entry: contextWindow 131072, maxTokens 126976, input [ text ], reasoningEfforts off/low/medium/high/xhigh -> none/low/medium/high/xhigh.
- Smoke test: health in 6 s; "What is the capital of Colombia?" -> "The capital of Colombia is Bogotá.", 95 tokens at 93.2 t/s, draft 57/111 accepted; second start refused; request without key -> 401; chao -> 13 MiB.
| config | workload | VRAM load | VRAM peak | prompt_n | prefill t/s | predicted_n | gen t/s | draft acc/n | finish | correct | log |
|---|---|---|---|---|---|---|---|---|---|---|---|
| vision-c131072-ub64-ista | image | 15125 | 15393 | 1189 | 486.2 | 1082 | 89.54 | 649/1299 | stop | see report | inkling_vision-c131072-ub64-ista.log |
| vision-c131072-ub64-ista | marker | 15125 | 15393 | 21326 | 619.2 | 580 | 91.75 | 392/564 | stop | y | inkling_vision-c131072-ub64-ista.log |

- PART 4 result: **c131072 -ub 64 + ISTA drafter + mmproj fits** (first config tried); VRAM load 15125, peak 15393 MiB. Image request: 1189 prompt tokens at 486 t/s, 1082 generated at 89.5 t/s, draft 649/1299. Answer listed (1) the PPA ppa.launchpadcontent.net:443 unreachable / index files failed, (2) apt upgrade Upgrading 0 / Not Upgrading 22 (phasing), (3) autoremove for no-longer-required packages + the follow-up curl -I test — **all three correct** against the screenshot. Marker in the same launch: "6", correct, 91.8 t/s.
- Real-path check: ~/bin/start_inkling_gsq_vision.sh on :8092, request through imgproxy :8091 asking for the last command line: answered the whole command correctly except "resolve" for "resolute" (one-word misread); gen 112.5 t/s, draft 348/483. chao stopped model + imgproxy, VRAM 13 MiB.
- New scripts: ~/bin/start_inkling_gsq_vision.sh, ~/bin/manifiestate_moe_v. cordis.patch.yml NOT changed for images (awaiting Juan).
- 2026-11-30: image entry applied on Juan's go-ahead: Inkling vision model under llamacpp-vision (:8091 imgproxy), input [ text, image ], contextWindow 131072 / maxTokens 126976; backup cordis.patch.yml.bak-20261130-vision.
