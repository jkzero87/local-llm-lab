# DRAFT (not posted) — qwen4exp: elastic KV tail sized from KV bytes alone; a lone 16 GB session runs out at ~94K although the start says 131072 cells fit

Related: #1297 (qwen4exp `--kv` values), #148.

## Setup
- Basalt v0.6.2, upstream main 791ba5fe + PR #1258 (local merge afcf2367), built with `-DBASALT_MODELS=qwen4exp`.
- RTX 5060 Ti 16 GB (driver 595.112.07, CUDA 13.2 / runtime 13.1), Linux, no AVX-512.
- Pack: official Qwen4-35B-A3B-NVFP4 (`.basalt`, sha256 40f7b2c0…dee9).
- `basalt serve MODEL --max-context 131072 --kv int8 --reasoning-effort medium --answer-room 0 --drafter dflash2 --fit-max-tokens --vision dynamic --max-running 1` (`--expert-cache auto`, `--vram-reserve-mib` default 700).

## What happens
Start log (engine log):
```
15:26:39 basalt generate: expert cache auto: 11.93 GiB free, 700 MiB reserved (+0 MiB for the draft head, +170 MiB for what loads after) -> 6723 slots
15:26:39 basalt generate: elastic KV: 4096 cells backed per session, the other 1.43 GiB of KV are the expert cache's last 869 slots until a request needs them
15:26:58 basalt serve: elastic KV: about 131072 cells fit in the 1 session (131072 at full context) before the expert cache reaches the 334 slots a prompt chunk needs
15:26:59 basalt serve: 509 MiB of VRAM free with everything loaded
```
An agent conversation that grows turn by turn fails at 94,127 positions (server log, then engine log):
```
[server] error: engine reported the KV pool had no room for this conversation to grow while every running request waited for room; the conversation is kept, so asking again continues it
[server] s1 done  pp=88531/87837c 0.9s 767t/s  tg=5597 160.7t/s acc=73% dl=3.0  ttft=0.9s  end=error  hit=95.6%  pcie=0.0%
15:48:07 basalt serve: elastic KV: 94208 cells backed (+42 MiB), the expert cache 5898 -> 5874 slots, in 9.7 ms
15:48:34 basalt serve: KV pool: slot 0 waits at 94127 positions for room (elastic KV: +40 MiB of KV and state would pass the VRAM the pool may use (33 MiB left above the reserve and the window graphs' room))
15:48:34 basalt serve: warning: KV pool: every running slot waits for room; slot 0's request ends at 94127 positions
```
The expert cache did give way (6,723 -> 5,874 slots, 849 of the 869 lent); the tail was used up 37K cells early.

A cold prompt of 122,385 tokens (max_tokens 8192) on a fresh start with the same flags is refused at once:
`the KV pool has no room for this prompt (the KV pool has no room and no running slot to preempt)`.

## Why (reading of the source)
- The tail is sized from the sessions' KV bytes only: `src/models/qwen4exp/load/cache_size.cpp:290-299`
  (`session_kv_bytes_for(s, s.max_cells) - session_kv_bytes_for(s, kv_floor)` -> `xcache.set_elastic_tail`).
- The grow check compares the KV and state growth with the card's real free VRAM less `vram_reserve_mib` and the window
  graphs' headroom: `src/models/qwen4exp/serve/kv.cpp:345-351`. State, headroom and allocation granularity are not in the
  tail, so with `--expert-cache auto` (which leaves ~0 above the reserve) the session cannot reach `--max-context`.
- Raising `--vram-reserve-mib` does not help: the same check subtracts it.

## Repro
1. Start with the flags above on a 16 GB card.
2. Send one prompt of ~122K tokens with max_tokens 8192 (e.g. a ~60 KB source file repeated 7 times + a review request):
   refused. Or grow a conversation past ~90K: fails at ~94K.

## Workaround and measurements (same card, same day)
| config | 131K (122,385 + 8,192) | marker 6 | marker gen t/s | prompt read t/s | novel gen t/s | marker hit | marker acc | VRAM free after load |
|---|---|---|---|---|---|---|---|---|
| auto + int8 (3 runs) | FAIL: refused | 3/3 | 224.0 | 3,500 | 145.6 | 94.2% | 81% | 444 MiB |
| `--expert-cache 6250` + int8 (1 run) | PASS, 131,064 cells | 1/1 | 183.4 | 2,651 | 128.8 | 91.6% | 75% | 1,242 MiB |
| auto + k8v4 (3 runs) | FAIL: refused | 3/3 | 199.3 | 3,169 | 131.9 | 93.7% | 78% | 440 MiB |
| auto + nvfp4 (3 runs) | FAIL: refused | 3/3 | 205.0 | 2,116 | 137.3 | 94.4% | 80% | 448 MiB |
| auto + q4_0 (3 runs) | FAIL: refused | 2/3 (one answer 3) | 217.5 | 2,340 | 125.6 | 93.0% | 84% | 448 MiB |

A 4-bit KV shrinks the tail (1.43 GiB int8 -> 1.15 GiB k8v4 -> 0.86 GiB nvfp4/q4_0) but `auto` gives the saved VRAM to
the experts (6,727-6,733 slots), so the KV still has no room. Only a fixed, smaller expert cache reaches the full context.

### `/v1/status` does not report the reachable context
`context.elastic_kv_ceiling` exists for qwen4exp but reads 131072 before and after every request. Measured with
`--expert-cache auto` (fresh start each, one conversation, max_tokens 8192): totals 85,996 / 89,997 / 93,997 / 97,997
all pass; at 98,096 cells the cache has lent 867 of its 869 tail slots, so the cold limit is ~98-102K, and a real
agent session failed at 94,127. The field is off by 29-37K, so a client cannot size its window from it.

### Alternative workaround: keep auto and cap the client window at the measured ceiling
Keep `--expert-cache auto` (full speed) and declare the client's context window as the measured ceiling (here 94,208),
compacting well before it (here at 77,824). No speed cost; the usable context drops from 131,072 to ~94K.

## Expected
Either size the tail (or the auto cache) with the state, graph headroom and granularity the grow check uses, so
"about 131072 cells fit" holds, or report at start the real reachable context.
