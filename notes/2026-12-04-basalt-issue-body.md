Related: #1297, #148, #1309, #1315, PR #117.

## Setup
- Basalt v0.6.2: upstream main 791ba5fe (includes #1263) with PR #1258 applied locally, built with `-DBASALT_MODELS=qwen4exp`.
- RTX 5060 Ti 16 GB (driver 595.112.07, CUDA 13.2 / runtime 13.1), Linux, 64 GB RAM, no AVX-512.
- Pack: official Qwen4-35B-A3B-NVFP4 `.basalt` (sha256 40f7b2c0…dee9, the revision with DFlash 2).
- `basalt serve MODEL --max-context 131072 --kv int8 --reasoning-effort medium --answer-room 0 --drafter dflash2 --fit-max-tokens --vision dynamic --max-running 1` (`--expert-cache auto`, `--vram-reserve-mib` default 700).

## What happens
Startup (engine log):
```
basalt generate: expert cache auto: 11.93 GiB free, 700 MiB reserved (+0 MiB for the draft head, +170 MiB for what loads after) -> 6723 slots
basalt generate: elastic KV: 4096 cells backed per session, the other 1.43 GiB of KV are the expert cache's last 869 slots until a request needs them
basalt serve: elastic KV: about 131072 cells fit in the 1 session (131072 at full context) before the expert cache reaches the 334 slots a prompt chunk needs
basalt serve: 509 MiB of VRAM free with everything loaded
```
An agent conversation that grows turn by turn fails at 94,127 positions:
```
[server] error: engine reported the KV pool had no room for this conversation to grow while every running request waited for room; the conversation is kept, so asking again continues it
[server] s1 done  pp=88531/87837c 0.9s 767t/s  tg=5597 160.7t/s acc=73% dl=3.0  ttft=0.9s  end=error  hit=95.6%  pcie=0.0%
basalt serve: elastic KV: 94208 cells backed (+42 MiB), the expert cache 5898 -> 5874 slots, in 9.7 ms
basalt serve: KV pool: slot 0 waits at 94127 positions for room (elastic KV: +40 MiB of KV and state would pass the VRAM the pool may use (33 MiB left above the reserve and the window graphs' room))
basalt serve: warning: KV pool: every running slot waits for room; slot 0's request ends at 94127 positions
```
The expert cache did give way (6,723 -> 5,874 slots, 849 of the 869 lent); the tail ran out ~37K cells early.

A cold 122,385-token prompt (max_tokens 8192) on a fresh start with the same flags is refused at once:
`the KV pool has no room for this prompt (the KV pool has no room and no running slot to preempt)`.

## Why (reading of the source)
- The tail is sized from the sessions' KV bytes only: `src/models/qwen4exp/load/cache_size.cpp:290-299` (`session_kv_bytes_for(s, s.max_cells) - session_kv_bytes_for(s, kv_floor)` -> `xcache.set_elastic_tail`).
- The grow check compares KV + state growth with the card's real free VRAM minus `vram_reserve_mib` and the window graphs' headroom: `src/models/qwen4exp/serve/kv.cpp:345-351`. State, headroom and allocation granularity are not in the tail, so with `--expert-cache auto` (which leaves ~0 above the reserve) a session cannot reach `--max-context`.
- Raising `--vram-reserve-mib` does not help: the same check subtracts it.

## Repro
1. Start with the flags above on a 16 GB card.
2. Send one ~122K-token prompt with max_tokens 8192 (e.g. a ~60 KB source file repeated 7 times plus a review request): refused. Or grow a conversation past ~90K: it fails near 94K.

## Measurements (same card, same day)
| config | reaches 131K (122,385 + 8,192) | novel-prose gen t/s | prompt read t/s | VRAM free after load |
|---|---|---|---|---|
| auto + int8 (3 runs) | no, refused | 145.6 | 3,500 | 444 MiB |
| `--expert-cache 6250` + int8 (1 run) | yes, 131,064 cells | 128.8 | 2,651 | 1,242 MiB |
| auto + k8v4 (3 runs) | no, refused | 131.9 | 3,169 | 440 MiB |
| auto + nvfp4 (3 runs) | no, refused | 137.3 | 2,116 | 448 MiB |
| auto + q4_0 (3 runs) | no, refused | 125.6 | 2,340 | 448 MiB |

A 4-bit KV shrinks the tail (1.43 GiB int8 -> 1.15 GiB k8v4 -> 0.86 GiB nvfp4/q4_0), but `auto` gives the saved VRAM to the experts (6,727-6,733 slots), so the KV still has no room. Only a fixed, smaller expert cache reaches the full context, at ~12-18% lower decode speed.

`/v1/status` does not help a client either: `context.elastic_kv_ceiling` reads 131072 before and after every request. With `--expert-cache auto` (fresh start, one conversation, max_tokens 8192) totals of 85,996 / 89,997 / 93,997 / 97,997 all pass; at 98,096 cells the cache has lent 867 of its 869 tail slots, so the cold limit is ~98-102K, and a real agent session failed at 94,127.

Current workaround: keep `auto` and cap the client's context window at the measured ceiling (94,208), compacting at 77,824.

## Expected
Size the tail (or the auto cache) with the state, graph headroom and granularity the grow check uses, so "about 131072 cells fit" holds; or report the real reachable context at startup and in `/v1/status` (`elastic_kv_ceiling`).

Happy to test a patch on this card.
