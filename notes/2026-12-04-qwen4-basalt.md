# 2026-12-04 — Qwen4-35B-A3B on Basalt vs Inkling 2 Mini (thread "qwen4-35b")

Progress log, appended after every step. Resume from the last "Step N done" line.

## Start state
- GPU 13 MiB used / 16311; swap 0; ports 8091 (imgproxy) + 8097 (tablero) only.

## PART A — Cleanup (done)
- Before: UD-Q4_K_XL 34G, UD-Q6_K_XL 49G, ~/llama.cpp-qwen4 1.1G, start_qwen4_35b.sh 4K, qwen4_35b_20261204_010710.log 4K; HF hub 16K, xet 3.4M; df: 319G used / 126G avail.
- Deleted: both quant folders, ~/llama.cpp-qwen4, ~/bin/start_qwen4_35b.sh, ~/logs/qwen4_35b_20261204_010710.log,
  HF cache entry ~/.cache/huggingface/hub/models--unsloth--Qwen4-35B-A3B-GGUF (contained only refs/main = 3ef64303abd0e81681d257437fc35d1ab0d49519, no blobs).
- After: df 236G used / 210G avail (53%). Freed 89.56 GB (83.41 GiB).
- Kept (from this thread, not named in the plan): ~/models/Qwen4-35B-A3B/.cache (68K hf local-dir metadata), .dl_q4.log, .dl_q6.log, ~/.cache/huggingface/xet (3.4M). Kept ~/bench/qwen4/ and notes/2026-12-04-qwen4-35b.md as instructed.
- Step 1-4 done.

## PART B
### Step 5 — how the original was built (read only) — done
- ~/engines/basalt is NOT a git repo; the source is ~/engines/basalt/src, a shallow (grafted) clone at **tag v0.6.0, 111b050dac1f** (2026-11-28), origin https://github.com/jesdga95/basalt.git, clean.
- Build (CMakeCache): `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DBASALT_MODELS=inkling2 -DCMAKE_CUDA_COMPILER=/usr/local/cuda/bin/nvcc` (CUDA arch 120, /usr/bin/c++ = GCC 15.2), `cmake --build build -j 10`; binaries in src/bin/. Server venv src/.venv = `/home/jkzero/anaconda3/bin/python3 -m venv` (Python 3.14.6) + requirements.txt.
- manifiestate_basalt serve flags: `--alias inkling-2-mini-basalt --max-context 131072 --kv fp8 --reasoning-effort medium --answer-room 0 --spec 8 --fit-max-tokens --vision dynamic --parallel 1 --host 0.0.0.0 --port 8093 --api-key-file ~/.config/llama/api_key` (runs from src/, ends in `tail -f`).
- ~/bin/chao also stops imgproxy :8091 and dsh :3080 → servers in this thread are stopped by PID instead.
- Deviation in step 6: clone source is ~/engines/basalt/src (the only git repo), not ~/engines/basalt.

### Step 6 — clone + PR status — done
- `git clone ~/engines/basalt/src ~/engines/basalt-qwen4`; origin → https://github.com/jesdga95/basalt.git; fetched (unshallowed). Upstream main = **791ba5fe** (2026-12-04 13:53 -0500, "#1304"). Tags now include v0.6.1, v0.6.2.
- #1242 MERGED 2026-12-04T01:17Z (16f92be4), ancestor of main: yes.
- #1258 OPEN (ahostbr, "qwen4exp: run llama.cpp's Qwen4-35B-A3B GGUFs (unsloth UD-Q4_K_M)"), head 5772b8e8, GitHub says MERGEABLE.
- Also merged in main since #1256 was opened: #1263 (052c8070, "Qwen4-35B-A3B: pack, Qwen's encoder, vision budgets, hc8 read, 16 GB tier") which ships data/profiles/qwen4exp-40x256.prof (a learned profile, per issue + #1258 comments).
- `git fetch origin pull/1258/head:pr1258`; branch **qwen4-local** = origin/main + merge of pr1258 → **afcf2367**, clean auto-merge (7 files, +37/-4, adds data/profiles/qwen4exp-41x256.prof placeholder).
- Note from #1258 review (da-z): a GGUF pack keys its profile as qwen4exp-41x256 (the placeholder); passing the 40x256 profile with `--expert-profile` raised VRAM hit rate 86% → 96-99.8% on a 16 GB 5080.

### Step 7 — build (in progress)
- `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DBASALT_MODELS=qwen4exp -DCMAKE_CUDA_COMPILER=/usr/local/cuda/bin/nvcc && cmake --build build -j 10` in ~/engines/basalt-qwen4 (only change vs original: BASALT_MODELS=qwen4exp, per docs/building.md). Log ~/engines/basalt-qwen4/logs/build_*.log.
- venv: ~/engines/basalt-qwen4/.venv (same /home/jkzero/anaconda3 Python 3.14.6, requirements.txt; pip freeze identical to the original venv). Original src/.venv untouched.
- Step 8 download started in parallel.

### Step 10 — drafter / profile check (read only, done early while building)
- (a) MTP drafter on the GGUF route: **no**. #1258 converts with `--no-draft` because the GGUF's next-n block is not in the form the qwen4exp drafter reads; `convert.py --no-draft` drops mtp/*. tools/convert/mtp_fetch.py is pinned to Qwen/Qwen3.8-Flash-Next only. `--sections-from BASE.basalt` could copy a drafter, but needs an official Qwen4 pack (42 GB conversion from the BF16 checkpoint) — not in scope. → Qwen4 runs without a model drafter.
- (b) Expert profile: a real one is shipped since #1263: data/profiles/qwen4exp-40x256.prof (commit c1f0fa1d, "learned on a 16 GB card"; docs/models/qwen4-35b-a3b.md: learned on an RTX 5060 Ti alone, 99.5% expert hit). A GGUF pack keys as 41x256 and would auto-pick #1258's uniform placeholder (qwen4exp-41x256.prof), so we pass `--expert-profile data/profiles/qwen4exp-40x256.prof` (documented engine flag, docs/configuration/index.md). A profiling tool exists only as `--expert-profile-save` (learns placement from the live workload; adaptive.md warns a different workload "starts wrong") — not run; the shipped learned profile is used instead.
- Harness for step 12: new file ~/bench/qwen4/run_basalt.py (run_arm.sh is llama-server-only). Same marker (max_tokens 4000) and novel prompts (max_tokens 1500) as run_arm.sh; one fresh server start per run; stops by PID (not chao, which also kills imgproxy). Output ~/bench/qwen4/basalt_{inkling,qwen4}/.
- 14:08:09 waiting: build ~36%, IQ4_XS download ~7 GB in

## PART C
### Step 8 — download — done
- `hf download unsloth/Qwen4-35B-A3B-GGUF --include "UD-IQ4_XS/*" --local-dir ~/models/Qwen4-35B-A3B` exit 0:
  Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf 20,516,282,464 B (model+MTP), -00002 11,520,258,240 B (engram table); 30G on disk.
- sizes match HF manifest byte for byte (lfs oids 513d029c…, 419b9385…).

### Step 9 — pack
- Attempt 1: `convert.py --gguf …UD-IQ4_XS-00001-of-00002.gguf --no-vision --no-draft --out models/Qwen4-35B-A3B-UD-IQ4_XS.basalt` → exit 1:
  `convert: blk.0.hc_attn_down.weight is Q8_0, but the engine requires BF16; use --compat-bf16` (+ hc_attn_inject, hc_ffn_down, hc_ffn_inject, ssm_beta, ssm_alpha per layer; 302 tensors). Not an IQ4_XS-expert rejection: unsloth's IQ4_XS stores these small projections as Q8_0.
  (Converter also prints: "packs converted yourself are significantly slower than the official .basalt files".)
- Attempt 2: same + `--compat-bf16` (documented converter flag; Q8_0 → BF16 is exact-value widening of the dequantized rows).
- Attempt 2 exit 0: 12 sections, 30.431 GiB (32,675,542,909 B), 180 s → ~/engines/basalt-qwen4/models/Qwen4-35B-A3B-UD-IQ4_XS.basalt. Sections: experts 16.250 GiB, gguf 13.057 GiB (engram table etc.), dense 0.754, hc8 0.339, tokenizer/meta small. No mtp/*, no vision. Log logs/convert_iq4xs_2.log.
- Engine acceptance of IQ4_XS experts is checked at serve time (step 11). df after: 149G avail.

### Step 7 — build — done
- exit 0, 0 error lines; bin/basalt (239 MB), basalt-bench, basalt-probe, basalt-vision in ~/engines/basalt-qwen4/bin/. `bin/basalt --version` → **v0.6.2** (branch qwen4-local afcf2367). Original ~/engines/basalt/src/bin/basalt unchanged (Nov 30, 95 MB).

## PART D
### Step 11 — serve flags for Qwen4 (from manifiestate_basalt, read only)
Inkling: `--alias inkling-2-mini-basalt --max-context 131072 --kv fp8 --reasoning-effort medium --answer-room 0 --spec 8 --fit-max-tokens --vision dynamic --parallel 1 --host 0.0.0.0 --port 8093 --api-key-file ~/.config/llama/api_key`
Qwen4 changes, each because Qwen4/this build requires it:
- `--kv int8` (fp8 is the compressed-attention cache format of other models; `bin/basalt --help`: "Each model takes its own --kv values"; docs/models/qwen4-35b-a3b.md: int8 recommended or fp16).
- `--max-running 1` instead of `--parallel 1` (v0.6.2 serve has no --parallel; serve/tests/test_config.py expects "--parallel is not an engine flag"; qwen4exp concurrency = --max-running).
- no `--vision` (pack built --no-vision).
- `--expert-profile data/profiles/qwen4exp-40x256.prof` (step 10), `--alias qwen4-35b-a3b-basalt`, `--port 8094`.
- kept: --max-context 131072, --reasoning-effort medium, --answer-room 0, --spec 8, --fit-max-tokens, --host 0.0.0.0, --api-key-file.
- Load 1 (--spec 8) refused after placement (`placed ram 4.3GiB`, `placed cuda0 14.2GiB`): `[server] error: needs --spec T (0 for none; T >= 2 also needs the model's draft layer) and --prefill CHUNK ...`. The pack has no drafter → **`--spec 0`** (engine default without a drafter). Also logged: "this CPU has no AVX-512: the expert kernels run on AVX-2 (multi-token for the i-quant gate/up rows)". IQ4_XS experts were NOT rejected.
- Load 2 (--spec 0) OK in 23 s (log ~/engines/basalt-qwen4/logs/serve_qwen4_load2.log; engine log ~/.cache/basalt/86e60a7ddf53aa65/engine.log).
  - `loaded 18.6GiB 16.5s cuda0=14.3GiB ram=4.3GiB`; engine: "16.42 GiB of experts in RAM (page-locked), 7730 in the GPU cache" → 7,730 of 10,240 experts (75.5%) in VRAM, the rest computed from RAM; the whole expert set (16.42 GiB) is held page-locked in RAM as the swap complement, + checkpoint pool 947 MiB page-locked. Token embedding Q5_K mapped host (333 MiB).
  - VRAM after load 15,207 MiB used / 644 MiB free. Host RAM used 7.3 GB → 28.8 GB (+~21.5 GB held; Inkling holds ~11 GiB). Engine RSS 21.9 GB, VmSwap 0, swap 0.
  - Warning: "the device-planned MoE tail is off: an expert format the kernels do not cover" (IQ4_XS penalty, not a refusal). PCIe probe 6.7 GB/s.
  - Smoke: "17*23" → 391 (correct), tg 86.1 t/s, no drafting, hit 92.5%.
  - reasoning-effort medium: the Qwen4 dialect maps medium → **high** (serve/models/qwen4.py:67, encoder knows xhigh/high/low/off). Same effort as the llama.cpp runs.
  - Stopped by PID, VRAM back to idle.
### Step 9 result: **UD-IQ4_XS packed and loads**; no fallback to UD-Q4_K_M needed.
### Step 11 — done.

### Step 12 — runs (progress)
- Summarizer: ~/bench/qwen4/summarize_basalt.py. QWEN4_FLAGS = step 11 load-2 flags.
- inkling run1 done (answer 6). Remaining: inkling 2-3, qwen4 1-3 (driver below).
- 14:23:44 inkling run2 done
- 14:24:34 inkling run3 done
- 14:26:48 qwen4 run1 done
- 14:29:03 qwen4 run2 done
- 14:31:21 qwen4 run3 done
- (first driver attempt failed before launching anything: zsh did not word-split "$r" → IndexError in run_basalt.py; re-run with explicit args.)
- All 6 runs done; step 12 complete. GPU 13 MiB, only :8091/:8097 listening, swap 0 after the last run.

## Results (step 12) — Basalt, one fresh server start per run, raw values (median in bold)

Marker = ~/bench/marcador_17500_v1.json unchanged (max_tokens 4000; correct answer 6). Novel = prompts/novel{1,2,3}.txt, max_tokens 1500.
Inkling: ~/bin/manifiestate_basalt as is (v0.6.0, official NVFP4-MX8 pack, kv fp8, DSpark --spec 8).
Qwen4: ~/engines/basalt-qwen4 v0.6.2 (main 791ba5fe + PR #1258), pack Qwen4-35B-A3B-UD-IQ4_XS.basalt, flags of step 11 (kv int8, --spec 0 / no drafter, --max-running 1, expert profile qwen4exp-40x256). Effort: Inkling medium; Qwen4 medium → high (dialect mapping).
Marker prompt tokens differ by tokenizer: Inkling 21,326, Qwen4 17,514. cache_n 0 on every request.

| model | marker answers | marker pp t/s | marker gen t/s | marker wall s | novel gen t/s | draft acceptance (marker / novel) | VRAM free (load / marker / novel), MiB | RAM used (before → loaded → after novel), MiB |
|---|---|---|---|---|---|---|---|---|
| Inkling 2 Mini | 6, 6, 6 (3/3) | 3150.2, 3146.3, 3145.4 (**3146.3**) | 110.4, 108.3, 115.3 (**110.4**) | 14.11, 10.64, 12.23 (**12.23**) | 83.1, 81.2, 82.4 (**82.4**) | 67/50%, 77/52%, 71/47% (DSpark) | 910 / 346 / 274-312 | ~7,220 → 18,786-18,994 → 18,794-18,922 (+~11.6 GB; RSS 11.4-11.5 GB) |
| Qwen4-35B-A3B IQ4_XS | 6, 6, 6 (3/3) | 2863.9, 2919.8, 2924.1 (**2919.8**) | 94.4, 95.7, 96.6 (**95.7**) | 9.28, 11.24, 10.94 (**10.94**) | 102.0, 101.5, 101.6 (**101.6**) | none (no drafter in the GGUF pack) | 644 / 814 / 812 | ~7,200-7,400 → 28,801-28,906 → 29,221-29,395 (+~21.6 GB; RSS 21.9 GB) |

Other per-run figures:
- Marker generated tokens / reasoning chars: Inkling 807/2399, 416/1271, 626/1931; Qwen4 260/894, 462/1477, 435/1471. Novel generated: Inkling 1353, 944, 744; Qwen4 1041, 909, 1061. All finish=stop.
- Expert cache hit: Inkling marker 95.7-96.6%, novel 98.0-98.3%; Qwen4 marker 96.6-97.8%, novel 99.3-99.5%; pcie ≤ 0.2%.
- Load: 21-22 s both. Swap 0 and server VmSwap 0 in every run.
- Stop: Inkling stopped on SIGTERM; Qwen4's server logged "stopped" but its process had not exited after 90 s each time → harness SIGKILLed its process group; VRAM back to 13 MiB every time.
- Raw: ~/bench/qwen4/basalt_{inkling,qwen4}/ (marker/novel JSON, rec_runN.json with memory snapshots and log lines, Qwen4 server logs + cmd lines); Inkling logs ~/logs/basalt_20261204_14*.log.

## Reading
- Both 3/3 on the marker (Qwen4 on llama.cpp Q4 was 3/6 pooled; one task, 3 samples — small n).
- Qwen4 without any drafter: marker gen 95.7 vs Inkling 110.4 t/s (-13%) — Inkling's marker gen leans on DSpark at ~70% acceptance; novel prose gen Qwen4 101.6 vs Inkling 82.4 t/s (+23%), Inkling's drafts at ~50% there. Qwen4 marker wall is shorter (10.9 vs 12.2 s) because it reasons in fewer tokens.
- Prefill: Qwen4 2,920 vs Inkling 3,146 t/s (different token counts for the same text).
- vs Qwen4 on llama.cpp (2026-12-04-qwen4-35b.md, best arms): prefill ~2,920 vs 161-300 t/s; marker gen ~96 vs 38-54; novel gen ~102 vs 47-65 (llama.cpp had MTP).
- Cost: Qwen4 holds ~21.6 GB host RAM (16.42 GiB page-locked expert complement + 947 MiB checkpoint pool) vs Inkling ~11.6 GB; 32.7 GB pack + 32 GB GGUF on disk.

## Open / not done
1. No MTP drafter for the GGUF pack (#1258 limitation). The official BF16/FP8 checkpoint route (42 GiB pack, MTP + DFlash 2 + vision) would likely be faster; not in this plan.
2. IQ4_XS experts: "device-planned MoE tail is off: an expert format the kernels do not cover" — NVFP4 experts would not hit this.
3. Vision off (pack built --no-vision). Tool calling with dsh not tested. Long-context (~90K) not measured.
4. #1258 is still OPEN upstream (and reviewers flag issues: profile key 41x256, --no-draft leftovers); this build is a local merge.
5. Qwen4 serve process needs SIGKILL to exit (after logging "stopped").
6. Converter warns self-converted packs are "significantly slower than the official .basalt files".
- Step 13: committing this file only.
- Step 13: commit.
