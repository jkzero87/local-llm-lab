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

# Continuation (same day): official NVFP4 Basalt pack (jesdga/Qwen4-35B-A3B-Basalt)
### Step 1 — #1263 in clone
- HEAD afcf2367 (qwen4-local); `git merge-base --is-ancestor 052c8070 HEAD` → yes (#1263 merge commit). Step 1 done.
### Step 2 — STOPPED before download (sha mismatch would be certain)
- Expected sha256 964a0e43…e3f4 is the pack's FIRST revision (c0bba5d2, 2026-12-04 10:02Z, 45,373,376,162 B). Revisions since:
  48ac2749 (12:30Z, Apache-2.0 in pack metadata) 45,373,384,493 B sha 1352133c…d625;
  85d2c860 = current main (12:50Z, "with RadixArk's DFlash 2 drafter") 46,176,601,478 B sha **40f7b2c0449eef1bc0d4002776a88d307df57a3ed9e11b0bddf198e9a153dee9** (README states the same).
- README: needs Basalt 0.7.0 or later ("main until 0.7.0 is out"); DFlash 2 is the default drafter on one card, `--drafter mtp` for MTP.
- `hf download` without --revision fetches main → would not equal 964a…; nothing downloaded. Waiting for Juan's choice.
- Juan's decision: option 1 — current main (sha 40f7b2c0…, verified against HF LFS hash). Step 4: full set (3 marker + 3 novel + 3 structured) with --drafter mtp AND with --drafter dflash2 (default), fresh restart each run. Step 6 skipped.
### Step 2 — download (in progress)
- Harness: run_basalt.py gained STRUCTURED=1 (third request per start: prompts/structured.txt, a 10-field JSON object, max_tokens 1500) and wider load-line capture; summarize_basalt.py prints structured gen/acc/JSON validity and per-workload acceptance medians.
- 16 GB residency: docs say defaults (`--expert-cache auto` with the shipped profile, `--vram-reserve-mib 700`); qwen4-35b-a3b.md: on a 5060 Ti alone drafting/images/tools all run. → no residency flags.
- NVFP4 flags: `--alias qwen4-35b-a3b-basalt --max-context 131072 --kv int8 --reasoning-effort medium --answer-room 0 --fit-max-tokens --vision dynamic --max-running 1 --host 0.0.0.0 --port 8094 --api-key-file … --drafter {mtp|dflash2}`; no --spec (each drafter takes the pack's default window), no --expert-profile (pack keys 40x256 → shipped profile auto).
- Download exit 0: ~/engines/basalt-qwen4/models/Qwen4-35B-A3B-NVFP4.basalt 46,176,601,478 B; `sha256sum` = 40f7b2c0449eef1bc0d4002776a88d307df57a3ed9e11b0bddf198e9a153dee9 = HF LFS oid / README → **match**. df 105G avail. Step 2 done.
### Step 3 — load (in progress)
- Load (--drafter mtp, flags above) OK in 30 s. Server log ~/engines/basalt-qwen4/logs/serve_nvfp4_mtp_load1.log, engine log ~/.cache/basalt/c574944cd5f5af22/engine.log.
  - `loaded 19.7GiB 21.0s cuda0=13.8GiB ram=5.9GiB`; header `drafter=mtp spec=8 vision=gpu0`; `weights loaded, ctx=131072 images=on`; video on (FFmpeg 8).
  - Experts: `expert cache auto: 12.53 GiB free, 700 MiB reserved (+229 MiB draft head, +169 MiB) -> 6954 slots`, pre-filled from qwen4exp-40x256.prof → **6,954 of 10,240 experts (67.9%) in VRAM**; the full 17.34 GiB expert set page-locked in RAM (swap complement) + 947 MiB checkpoint pool.
  - MTP: `mtp: draft layer loaded, 423 MiB of VRAM`, draft head over 106,568 tokens (221 MiB).
  - VRAM 15,295 used / 556 free. Host RAM used 7.6 → 31.9 GB (+~24.3 GB); engine RSS 24.6 GB; swap 0.
  - Vision check: 64x64 solid red PNG → "Red" (correct), tg 151.7 t/s acc 72%.
### Step 5 — tool call (same launch) — done
- Request: one tool get_time(city), "What time is it right now in Tokyo? Use the tool." → **structured tool_calls**: content null, `tool_calls[0] = {type: function, name: get_time, arguments: "{\"city\": \"Tokyo\"}"}`, finish_reason `tool_calls`, 42 tokens at 160.2 t/s (MTP 27/37). Raw: ~/bench/qwen4/toolcall_nvfp4_mtp.json.
- Server stopped (SIGTERM, exited within 15 s).
### Step 3 — done. Step 6 skipped (Juan).
- 14:53:45 step4 nv_mtp run1 done
- 14:56:04 step4 nv_dflash2 run1 done
- 14:58:18 step4 nv_mtp run2 done
- 15:00:32 step4 nv_dflash2 run2 done
- 15:02:48 step4 nv_mtp run3 done
- 15:05:06 step4 nv_dflash2 run3 done

## Step 4 results — NVFP4 pack, both drafters (one fresh start per run; each start: marker, novel N, structured)
Structured = prompts/structured.txt (10-field JSON object, max_tokens 1500); all 6 structured answers parsed as JSON with exactly 10 fields.
Both arms log `spec=8`; runs alternated mtp/dflash2 to spread drift. Novel run1 hit max_tokens 1500 (finish length) in both arms; t/s still valid.

| model / pack | marker answers | marker pp t/s | marker gen t/s | marker wall s | novel gen t/s | structured gen t/s | draft acceptance median (marker / novel / structured) | VRAM free MiB (load / under load) | RAM used (before → loaded) |
|---|---|---|---|---|---|---|---|---|---|
| Inkling 2 Mini (today, reused) | 3/3 | **3146** | **110.4** | **12.23** | **82.4** | — | 71 / 50 / — % (DSpark) | 910 / 274-346 | ~7.2 → ~18.9 GB (+11.6) |
| Qwen4 UD-IQ4_XS GGUF pack (today, reused) | 3/3 | **2920** | **95.7** | **10.94** | **101.6** | — | none (no drafter) | 644 / 812-814 | ~7.3 → ~28.9 GB (+21.6) |
| Qwen4 NVFP4, --drafter mtp | 6, 6, 6 (3/3) | 3519, 3515, 3489 (**3515**) | 215.6, 183.3, 178.4 (**183.3**) | 7.97, 7.56, 6.86 (**7.56**) | 143.8, 141.3, 147.8 (**143.8**) | 167.5, 168.4, 162.9 (**167.5**) | 74 / 55 / 75 % (runs: 74,73,77 / 54,55,57 / 80,75,71) | 556 / 812-814 | ~7.6 → ~32.4 GB (+24.8; RSS 24.6 GB) |
| Qwen4 NVFP4, --drafter dflash2 (default) | 6, 6, 6 (3/3) | 3540, 3500, 3476 (**3500**) | 224.0, 215.7, 231.7 (**224.0**) | 7.80, 7.78, 7.33 (**7.78**) | 145.6, 123.7, 156.4 (**145.6**) | 182.5, 179.9, 160.5 (**179.9**) | 81 / 64 / 68 % (runs: 81,81,92 / 64,53,67 / 75,68,68) | 444 / 802-814 | ~7.6 → ~32.2 GB (+24.6; RSS 24.5 GB) |

Tokens per verify window (dl): mtp marker 2.9-3.7, novel 1.6-1.7, structured 2.3-2.4; dflash2 marker 4.1-4.8, novel 1.6-2.1, structured 2.8-3.2.
Expert cache hit: 91.5-99.1% (both arms), pcie 0.0%. Load 25-26 s. Swap 0 and VmSwap 0 every run. Stop: server logs "stopped" but process needs SIGKILL after the harness's 90 s wait (as with the IQ4_XS pack); VRAM back to 13 MiB each time.
Raw: ~/bench/qwen4/basalt_nv_mtp/, basalt_nv_dflash2/.

Winner per workload:
- **Marker (long prompt, reasoning + short answer): DFlash 2** — 224.0 vs 183.3 t/s (+22%), acceptance 81 vs 74%, every DFlash 2 run above every MTP run except MTP run1 (215.6). Wall time equal (7.8 vs 7.6 s; it depends on reasoning length).
- **Novel prose: tie** — 145.6 vs 143.8 t/s (+1%); DFlash 2 spread is wide (123.7-156.4) vs MTP 141.3-147.8. Higher DFlash 2 acceptance (64 vs 55%) does not turn into speed here.
- **Structured JSON: DFlash 2, narrowly** — 179.9 vs 167.5 t/s (+7%); ranges overlap (160.5-182.5 vs 162.9-168.4); acceptance per draft lower (68 vs 75%) but more tokens per window (2.8-3.2 vs 2.3-2.4). Short outputs (166-324 tokens), small n.
- Overall: DFlash 2 (the pack's default) wins or ties everywhere on this card; keep the default.

vs the other rows: NVFP4 (either drafter) marker gen ~1.9-2.3x the IQ4_XS pack and ~1.7-2.0x Inkling; novel gen ~1.4x IQ4_XS and ~1.75x Inkling; prefill 3,500 vs 2,920 (IQ4_XS) and 3,146 (Inkling, different tokenizer). Cost: ~24.6-24.8 GB host RAM held (vs Inkling ~11.6), 46.2 GB pack.

### Step 7 — delete IQ4_XS — done
Condition met (marker 3/3 in both arms; gen t/s above the IQ4_XS pack on every workload). Deleted: ~/engines/basalt-qwen4/models/Qwen4-35B-A3B-UD-IQ4_XS.basalt (32.7 GB), ~/models/Qwen4-35B-A3B/UD-IQ4_XS (30G), then ~/models/Qwen4-35B-A3B (only .cache hf locks/metadata and .dl_{q4,q6,iq4xs}.log were left). df: 281G used / 165G avail (63%); freed ~60 GB.

### Step 8 — stop
No basalt process left (harness stopped the last run); 8092-8094 free; VRAM 13 MiB. Committing this file only.

# Day-to-day wiring (NVFP4 + DFlash 2)
### Step 1 — ~/bin/manifiestate_qwen4 — written
- Mirrors manifiestate_basalt (refuses if 8092/8093/8094 listen, waits VRAM < 500, setsid nohup, ready = "weights  loaded" + /v1/models with key via stdin header, PID → ~/.local/state/llmstack/qwen4.pid, log ~/logs/qwen4_basalt_<stamp>.log, then tail -f).
- Flags = step-4 dflash2 config; alias changed to qwen4-35b-a3b-nvfp4 (= the dsh model id, as Inkling's alias = its id).
### Step 2 — chao backed up to ~/bin/chao.bak-20261204 (in progress)
- Process tree under manifiestate_qwen4: listener `python -m serve.server` (session leader, holds :8094) → engine child `bin/basalt --serve` (own pgid, same session) which holds the VRAM (15,344 MiB).
### Step 2 — chao — done
- Added `descendants()` + `stop_port NAME PORT` (listener + all descendants: SIGTERM, up to 15 s, then SIGKILL) and `stop_port qwen4 8094` after the 8093 line. Existing `stop()` and its four calls (dsh, 8092, 8093, imgproxy) unchanged. 8093 left as is: it already does SIGTERM → wait ≤60 s → SIGKILL, and Inkling's v0.6.0 server exits on SIGTERM.
- Test: chao → `qwen4 stopped (pids 66545 66574 )` in 3.3 s, no SIGKILL needed (with the engine child signalled directly, both exit); 8094 closed, VRAM 13 MiB. chao also stopped imgproxy (existing behaviour); restarted it with `systemctl --user start imgproxy.service` (it is a user service) → active, :8091 back.
### Step 4 — smoke test — done (server started with manifiestate_qwen4 at 15:09:05, log ~/logs/qwen4_basalt_20261204_150905.log)
- Launcher printed `Qwen4 ready on :8094 (pid 66545): [server] weights  loaded, ctx=131072 images=on` after ~27 s. /v1/models → ['qwen4-35b-a3b-nvfp4'].
- Text via http://127.0.0.1:8094/v1, model qwen4-35b-a3b-nvfp4: "Canberra" (correct), 154.6 t/s, DFlash 2 15/20.
- Image (64x64 red PNG data URI) same baseURL: "Red" (correct), prompt 98 tokens.
- Reasoning effort via /apply-template: none→off (+`<think></think>`), off→off, low→low, medium→high, high→high, xhigh→xhigh, max→xhigh. Template set = {xhigh, high, low, off}. `reasoning_effort: "off"` in a chat request: answer "4", 0 reasoning chars.
- Image tokens (prompt_tokens minus the 30-token text-only baseline, reasoning off): 640x480 → 302; 1920x1080 → 2042. Inkling's plugin rule ceil(w/40)·ceil(h/40)+3 gives 195 and 1299 → **differs** (Qwen4 ~1.55x). Fits Qwen's resize: round(w/32)·round(h/32)+2 (20·15+2 = 302; 60·34+2 = 2042, 1080/32 = 33.75 → 34). Plugin not edited.
### Step 3 — dsh desktop profile — done
- Backup: ~/.local/share/deepseek-harness/profiles/desktop/cordis.patch.yml.pre_qwen4. Added provider `basalt-qwen4` after basalt-local (pure insertion, 22 lines; no existing line changed): copied from basalt-local (apiKeyEnv LLAMACPP_LOCAL_API_KEY, api openai-completions, streamIdleTimeoutMs 900000, compat.supportsReasoningEffort true), baseURL http://127.0.0.1:8094/v1 — direct, because basalt-local goes direct to 8093 (not via imgproxy). Model `qwen4-35b-a3b-nvfp4`, "Qwen4 35B-A3B NVFP4 · Basalt 128K", 131072 / 126976, input [text, image], reasoningEfforts {off: "off", low: low, high: high, xhigh: xhigh} (the template's set; value "off" quoted because PyYAML 1.1 reads bare off as false).
- `python3 -c "import yaml;yaml.safe_load(open(PATH))"` → ConstructorError on the pre-existing `!!js` tag (line 222; the backup fails the same way at line 200) — not from this edit. Validated instead with PyYAML SafeLoader + a !!js constructor (OK) and with dsh's own parser, node yaml 2.9.0 with a !!js custom tag (0 errors, 0 warnings; efforts {"off":"off","low":"low","high":"high","xhigh":"xhigh"}; basalt-local unchanged). Default model stays basalt-local / inkling-2-mini-basalt.
- dsh-image-pricing: has per-route rules (basalt-local: tilePx 40, extraTokens 3). Qwen4 differs (step 4 numbers: 302 vs 195 at 640x480, 2042 vs 1299 at 1920x1080); a Qwen4 route would be ~ tilePx 32 + 2, but with Qwen's round-to-nearest resize where the plugin uses ceil (they differ when a side's remainder is < 16 px, e.g. 1000 px: 31 vs 32 tiles). Plugin NOT edited; with no route, dsh's meter undercounts Qwen4 images (~60 tokens each).
### Step 5 — commit (this file only)

# Follow-up: exact image pricing, dsh default, launcher tidy
### Step 1 — launcher — done
- Requested duplicate removals: none found (listening() line 25, "The key goes to curl" line 26, "Wait for VRAM" line 42 each occur once; file unchanged since written 15:08:59). Only change: header line 14 → "chao stops the listener and its engine child (exits on SIGTERM in ~3 s; SIGKILL fallback after 15 s)." `bash -n` OK.
### Step 2 — exact image pricing — done
- Basalt's Qwen4 image path (engine, --vision dynamic): src/models/qwen4exp/serve/qfn_vision.cpp:255-263 (`geo = vision_geometry(); sz = fit_size(img.w, img.h, geo)`; grid = sz / (patch*merge)); include/basalt/models/qwen4exp/vision_geometry.hpp:9-16 (A3B shape: max_tokens = 16384, "preprocessor_config.json's longest_edge, 16,777,216 pixels"); include/basalt/vision/preprocess.hpp Geometry defaults patch 16, merge 2, min_tokens 64 (65,536 px); src/vision/preprocess.cpp:62-103 `fit_size` = reference smart_resize (round half to even to f = 32, floor-rescale above max, ceil-rescale below min, clamp ≥ f, shrink loop); decode guard 64 MP (preprocess.hpp kMaxImagePixels). Extra tokens: serve/models/qwen4_encoding.py:609 writes `<|vision_start|><|image_pad|><|vision_end|>`, serve/service.py:1470-1488 expands the pad to one per merged token → N + 2.
- Plugin ~/local-llm-lab/plugins/dsh-image-pricing (backups lib/index.js.bak-20261204, cordis.patch.yml.bak-20261204): new rule kind `smartResize {patch, merge, minTokens, maxTokens}` + `extraTokens` with `fitSize` (port of fit_size, roundHalfEven = nearbyint); fixed and tiled rules unchanged. Route added: basalt-qwen4 / qwen4-35b-a3b-nvfp4, smartResize {16, 2, 64, 16384}, extraTokens 2. Existing 8 tests pass.
- Verification (server via manifiestate_qwen4, reasoning off, max_tokens 1, text-only baseline 30 prompt tokens; plugin numbers through apply() → imageRequestPricing("basalt-qwen4", …).priceImages, route read from the plugin's cordis.patch.yml):

| size | measured | plugin | canvas |
|---|---|---|---|
| 640x480 | 302 | 302 | 640x480 |
| 1920x1080 | 2042 | 2042 | 1920x1088 |
| 933x717 | 640 | 640 | 928x704 |
| 3840x2160 | 8162 | 8162 | 3840x2176 |
| 256x256 | 66 | 66 | 256x256 |
| 8000x6000 (cap) | 16172 | 16172 | 4704x3520 (147x110 = 16,170 ≤ 16,384) |

  All exact. Server log ~/logs/qwen4_basalt_20261204_151606.log.
- dsh must be restarted to load it (bundle patch and plugin module are read at startup); no dsh desktop process was running.
### Step 3 — dsh default — done
- Role/default lines before: only `agent-default-model` (cordis.patch.yml:138-143: provider basalt-local, model inkling-2-mini-basalt, reasoningEffort medium). Compaction group (276-289: compaction-select maxTokens/reserves only) has no model of its own; no title/summary model configured; linked bundles' patches name no default model.
- Backup cordis.patch.yml.pre_qwen4_default. Changed to provider basalt-qwen4, model qwen4-35b-a3b-nvfp4, reasoningEffort **high** (Qwen4 entry has no medium key; server maps medium → high, so same effective effort). Node yaml 2.9: 0 errors / 0 warnings; default resolves to "Qwen4 35B-A3B NVFP4 · Basalt 128K"; basalt-local/inkling entry unchanged.
### Step 4 — stop — done
- chao: `qwen4 stopped (pids 72134 72168 )`, imgproxy stopped → restarted (`systemctl --user start imgproxy.service`, active). 8094 closed after 1 s, VRAM 13 MiB, 8091 + 8097 listening, no basalt process.
- Not committed per instruction: plugin lib/index.js + cordis.patch.yml changes (tracked in this repo) — committing only this notes file as asked.

## KV pool room fix (2026-12-04, ~15:50-16:00)

**Failure.** dsh session on :8094 (log `~/logs/qwen4_basalt_20261204_152631.log:278-280`): prompt 88,531 tokens
(87,837 cached), 5,597 generated, `end=error`, "the KV pool had no room for this conversation to grow"; slot 0 stopped
at 94,127 positions. Engine log: `KV pool: slot 0 waits at 94127 positions for room (elastic KV: +40 MiB of KV and state
would pass the VRAM the pool may use (33 MiB left above the reserve and the window graphs' room))`. KV backed 94,208
cells; expert cache 6,723 -> 5,874 slots; VRAM free 846 MiB (reserve 700).

**Cause.** With `--expert-cache auto` the cache takes all VRAM above the 700 MiB reserve (509 MiB free after load). The
KV then grows only into the cache's elastic tail: 869 slots, 1.43 GiB, sized from the KV bytes alone
(`src/models/qwen4exp/load/cache_size.cpp:290-299`). The grow check compares against the card's real free VRAM less the
reserve and the window-graph headroom (`src/models/qwen4exp/serve/kv.cpp:345-351`), so the tail ran out (849 of 869
slots taken) at 94K of the 131,072-token context, although the start log said "about 131072 cells fit". The expert
cache did give way; it had nothing more to lend. Upstream: no commit in this clone (afcf2367) names #899, #1003 or
#1309; #874 (3a47e03f) and #1097 (2ffed704) are inkling2-only.

**Knobs (supported).** `--expert-cache N|auto` (docs/configuration/index.md:119), `--vram-reserve-mib` (:108, but the
grow check subtracts it too, so raising it gives the KV nothing), `--kv-pool off` (:155, needs max-running >= 2),
`--vram-elastic` (:117, Flash-Next only), smaller `--kv` formats (precision). No KV floor or tail flag
(`src/program/cli/arguments.cpp`).

**Setting.** `--expert-cache 6250` (473 slots fewer than auto): 1,307 MiB free after load instead of 509.

**Proof** (manual start, launcher flags + `--expert-cache 6250`): `research.py` x6 = 104,911 prompt tokens, max_tokens
8192 -> `finish_reason: length`, 8,192 generated at 146.3 t/s; x7 = 122,385 + 8,192 -> `length`, 138.0 t/s, KV backed
131,064 cells (cache 6,250 -> 5,631, 250 tail slots unused). No "KV pool|no room|end=error|error" in the server log;
VRAM free after: 814 MiB.

**Speed cost** (`run_basalt.py qwen4_ec6250 1`, one run, against `nv_dflash2` run1, same prompts): marker gen 183.4 vs
224.0 t/s, prompt read 2,651 vs 3,540 t/s, marker expert hit 91.6% vs 94.2%, acceptance 75% vs 81%; novel gen 128.8 vs
145.6 t/s (hit 98.9% vs 98.8%, acceptance 60% vs 64%). One run: the hit-rate drop comes from the smaller cache; the acceptance drop may be run-to-run variation (not separated).

**Kept.** `~/bin/manifiestate_qwen4` now passes `--expert-cache 6250` (backup `.bak-20261204c`); restarted, ready on
:8094 at 16:00.

## 4-bit KV vs fixed expert cache (2026-12-04, 16:05-16:30)

**qwen4exp `--kv` in this clone (afcf2367):** the source wires `q4_0`, `nvfp4` (`load/qfn_run.cpp:197-198`), `k8v4`
(`:199`) and `k8v5` (`:200`); none was refused at start. The docs still list int8/fp16 for Qwen4
(`docs/models/qwen4-35b-a3b.md:55`; `docs/configuration/index.md:97` has no Qwen4 entry). PR #117 (`--exp kv_host=1`):
not present (`git log --grep kv_host`: only bfe530ca, a HIP prefill switch; `kv_host` in src is only the
`--kv-resident` byte counter; no `kv_host` key for `--exp`).

**Tests** (launcher flags, `--expert-cache auto`, `--kv X`; long = `research.py` x7, 122,385 + max_tokens 8192; 3
fresh-restart `run_basalt.py` runs each, arms `basalt_qwen4_kv_<X>`):

| config | 131K | marker 6 | marker gen | prompt read | novel gen | marker hit | marker acc | VRAM free after load |
|---|---|---|---|---|---|---|---|---|
| auto + int8 (nv_dflash2, 3) | FAIL (refused cold; 94,127 in session) | 3/3 | 224.0 | 3,500 | 145.6 | 94.2% | 81% | 444 MiB |
| 6250 + int8 (1) | PASS 131,064 cells | 1/1 | 183.4 | 2,651 | 128.8 | 91.6% | 75% | 1,242 MiB |
| auto + k8v4 (3) | FAIL refused | 3/3 | 199.3 | 3,169 | 131.9 | 93.7% | 78% | 440 MiB |
| auto + nvfp4 (3) | FAIL refused | 3/3 | 205.0 | 2,116 | 137.3 | 94.4% | 80% | 448 MiB |
| auto + q4_0 (3) | FAIL refused | 2/3 (run1 answered 3) | 217.5 | 2,340 | 125.6 | 93.0% | 84% | 448 MiB |

Refusal message, every FAIL row: `the KV pool has no room for this prompt (the KV pool has no room and no running slot
to preempt)` (server log; the engine logs no reason). A 4-bit KV shrinks the elastic tail (1.43 GiB int8, 1.15 GiB
k8v4, 0.86 GiB nvfp4/q4_0) but `auto` hands the saved VRAM to the experts (6,727-6,733 slots), so no room is gained.

**Decision:** no 4-bit KV passes 131K with auto, so the launcher is unchanged (`--expert-cache 6250`); choice between a
fixed expert cache and a smaller dsh window left to Juan. Upstream report drafted, not posted:
`notes/2026-12-04-basalt-issue-qwen4-kv-tail.md`. Qwen4 restarted with the launcher at 16:30 (ready on :8094).

## Back to auto; dsh window at the measured ceiling (2026-12-04, 16:50-17:10)

**Decision (Juan):** full speed (`--expert-cache auto`) and dsh compacts before Basalt's real ceiling.
Launcher: `--expert-cache 6250` removed (backup `~/bin/manifiestate_qwen4.bak-20261204g`).

**Ceiling, auto, launcher flags (DFlash 2 + vision loaded)**: one conversation per target, fresh restart (chao,
imgproxy, manifiestate_qwen4) before each; prompt = research.py text cut to size with /tokenize; max_tokens 8192.

| target | prompt | generated | total | finish | "no room" | cells backed (engine) | expert cache after | /v1/status ceiling before / after |
|---|---|---|---|---|---|---|---|---|
| 86,000 | 77,804 | 8,192 | 85,996 | length | no | 86,220 | 5,926 | 131072 / 131072 |
| 90,000 | 81,805 | 8,192 | 89,997 | length | no | 90,112 | 5,903 | 131072 / 131072 |
| 94,000 | 85,805 | 8,192 | 93,997 | length | no | 94,208 | 5,878 | 131072 / 131072 |
| 98,000 | 89,805 | 8,192 | 97,997 | length | no | 98,096 | 5,856 | 131072 / 131072 |

All four passed; the bracket found no failure. At 98,096 cells the cache had lent 867 of its 869 tail slots
(6,723 -> 5,856), so the next 4,096-cell grow (~24 slots) cannot fit: the cold ceiling is between 98,096 and ~102K
(inferred from the slot count, not measured). The 15:48 dsh session failed lower, at 94,127 (849 slots lent), with
less VRAM free than a fresh start.

**C = 94,208** (largest passing total 97,997 rounded down to 4096, the rule given). Note: 81 positions above the
session failure at 94,127; the compaction point below is what keeps sessions clear of it.

**/v1/status verdict:** `context.elastic_kv_ceiling` exists for qwen4exp but reads 131072 before and after every run;
it does not match the measured failure points (94,127 in session; cold ~98-102K) within 4096: off by 29-37K. Not
usable as the ceiling.

**dsh:** `profiles/desktop/cordis.patch.yml` (backup `.pre_qwen4_window`): qwen4-35b-a3b-nvfp4 contextWindow 94208,
maxTokens 90112, name "Qwen4 35B-A3B NVFP4 · Basalt 92K". Preset `standard-light-qwen4`: safetyMarginTokens 6144 ->
14336 (outputReserveTokens 2048 kept). Trigger (dsh-compaction-select `lib/index.js:126`, reserve form):
94,208 - 2,048 - 14,336 = **77,824 tokens**. Inkling and 27B presets unchanged (2048 + 6144).
Restarted with manifiestate_qwen4 at 17:09, ready on :8094, expert cache auto (6,723 slots).
- 2026-12-04: KV tail issue posted upstream: https://github.com/jesdga95/basalt/issues/1359
- 2026-12-04: closed budget. dsh profile (~/.local/share/deepseek-harness/profiles/desktop/cordis.patch.yml line 131) maxTokens 90112 -> 16384 (backup .bak-20261204h). Reason: compaction at 77,824 + 16,384 = 94,208 = measured KV ceiling, so one answer cannot overflow. Tool outputs were already bounded: dsh-recall caps arrivals at 8192 chars reversibly; web_fetch 12000 chars; recall 8000 default. output-cap stays disabled (it truncates irreversibly). Open risk: large images (up to 16K tokens each) are not capped by recall. When issue #1359 is fixed and the window returns to 131072, recompute maxTokens = window - compaction trigger.
- 2026-12-05: issue #1359 fixed by PR #1406 (head 5d689df0, tested on the 5060 Ti: 131,064 positions reached, decode/prefill unchanged; notes/2026-12-05-basalt-pr1406.md). Reply posted: https://github.com/jesdga95/basalt/issues/1359#issuecomment-7439078674. Production manifiestate_qwen4 now runs ~/engines/basalt-pr1406 (rollback: ~/engines/basalt-qwen4, backups *.pre-pr1406 / *.pre-128k). Window 94,208 → 131,072, compaction 77,824 → 107,520 (safetyMarginTokens 21504), maxTokens 16,384 → 23,552. When the PR is merged, point the launcher at upstream main.
- 2026-12-05: PR #1406 merged (01aa5096); production manifiestate_qwen4 now runs upstream main 6c605ad4 from ~/engines/basalt-main (rollback: .pre-main → basalt-pr1406). Greedy identical vs PR (expert-cache 5500, kv int8). Details: notes/2026-12-05-basalt-main.md. Reply: https://github.com/jesdga95/basalt/issues/1359#issuecomment-7441491876.
