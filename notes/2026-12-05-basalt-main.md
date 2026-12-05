# 2026-12-05 — production Basalt: PR #1406 build → upstream main (PR merged, #1359 closed) + greedy identity

Rules: rollbacks ~/engines/basalt-pr1406 (current prod, 5d689df0) and ~/engines/basalt-qwen4 untouched; tests on :8095; nothing posted on GitHub.
Start: Basalt stopped, GPU idle, :8094/:8095 free.
Lesson from this morning: start production with `setsid -f ~/bin/manifiestate_qwen4`, never as a session background task (stopping that task killed the server).

## Step 1 — main clone + build
- ~/engines/basalt-main (git clone of basalt-pr1406, origin → github, `git checkout -B main origin/main`). **main = 6c605ad4** ("ci: a push to main diffs its own range…"), 53 commits past PR head 5d689df0.
- PR #1406 MERGED 2026-12-05T15:07:40Z as a rebase: merge commit **01aa5096** ("count the window graphs' headroom…") + cadf9633 ("size the elastic KV tail…"); `git merge-base --is-ancestor 01aa5096 main` → yes. 5d689df0 itself is not in main. Issue #1359 CLOSED 15:07:41Z.
- Merged kv.cpp ≠ PR head (+21/-7): kv_fit now retries the cache shrink up to 4 passes (kKvShrinkPasses) re-reading free VRAM, peer_take moved after the loop. After the merge, 23aeb8e0 (xy-ls) also changes elastic KV (paged-driver telemetry lag: 5 ms wait + 64 MiB cushion in cache_regrow, shrink retries). So main's KV path is not the code tested this morning → step 3 re-tests it.
- Build: same options, no #1258; log ~/engines/basalt-main/logs/build_main.log (started).
- Build exit 0, 0 error lines, bin/basalt v0.6.2 (11:31).

## Step 2 — greedy identity (maintainer's tool)
`python3 -I tools/greedy_identity.py ~/engines/basalt-pr1406/bin/basalt ~/engines/basalt-main/bin/basalt --model ~/engines/basalt-qwen4/models/Qwen4-35B-A3B-NVFP4.basalt -- --expert-cache 5500 --kv int8` (tool from main; BASE --spec 7 --max-context 8192; qwen4exp pins --adapt-swaps 0 --peer-adapt-swaps 0; fixtures data/bench/{conv,struct,prose}.ids, no qwen4exp subfolder; 300 tokens each).
**5500 loaded, no step-down needed.** Output: `ref: 900 tokens, 3 requests` / `new: 900 tokens, 3 requests` / **GREEDY IDENTICAL** (75 s). Saved ~/bench/qwen4/main/greedy_5500.out.

## Step 3 — main with prod flags on :8095 (harness ~/bench/qwen4/pr1406/t.py, arm "main")
| | PR 5d689df0 (this morning) | main 6c605ad4 |
|---|---|---|
| /v1/status ceiling / log "cells fit" | 131072 / 131072 | 131072 / 131072 |
| auto cache, VRAM free after load (engine) | 6885 slots, 507 MiB | 6885 slots, 661 MiB |
| cold 122,268 + 8192 | accepted, 130,460 pos, KV 130,660 cells, min free 442 | accepted, 130,460 pos, KV 130,660 cells (cache → 5887), min free 596 |
| novel1 x3 tg t/s (fresh) | 137.0 / 137.9 / 146.7 (mean 140.5) | 151.3 / 188.2 / 172.7 (mean 170.7) |
No "no room"/error. Decode is higher on main (acc 57-63% vs 58-59%); PR as production at 09:07-09:08 gave 161.4 and 150.0, so the spread is wide; no regression.
Cold 122K on main: `pp=122268/0c 26.7s 4577t/s tg=8192 145.6t/s` (PR: 4196 / 146.4).

## Step 4 — production switched to main (11:36)
- Backup ~/bin/manifiestate_qwen4.pre-main; SRC basalt-pr1406 → basalt-main (+ engine comment line); nothing else changed.
- Basalt already stopped and ports free (chao had nothing to stop); started with `setsid -f ~/bin/manifiestate_qwen4`, then killed only the launcher's tail (pid 185874, session ≠ server's).
- Server pid 184948, cwd ~/engines/basalt-main, log ~/logs/qwen4_basalt_20261205_113613.log, ctx=131072; /v1/status elastic_kv_ceiling 131072; "17*23" → 391.

## Step 5 — cleanup
Test server on :8095 stopped by PID; :8095 free; only the production server on the GPU.
Rollback: `cp -p ~/bin/manifiestate_qwen4.pre-main ~/bin/manifiestate_qwen4 && chao && setsid -f ~/bin/manifiestate_qwen4` (→ basalt-pr1406).

## Draft reply to Ajay (not posted)
Thanks for the fix, and for the merge. Ran the greedy check on the 5060 Ti 16 GB: `tools/greedy_identity.py <PR 5d689df0> <main 6c605ad4> --model Qwen4-35B-A3B-NVFP4.basalt -- --expert-cache 5500 --kv int8` → ref/new 900 tokens over 3 requests, **GREEDY IDENTICAL** (5500 fit without lowering). With our production flags (cache auto), main also advertises 131072 and runs the cold 122,268 + 8192 prompt to 130,460 positions; decode 170.7 t/s mean over 3 runs (PR build 140.5 this morning). Production here now runs main. My earlier non-identical result came from temperature 0 through the server with the drafter and adaptive cache on, not a like-for-like check.
