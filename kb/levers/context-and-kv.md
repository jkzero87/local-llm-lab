# Context size, KV cache and prompt cache

**In plain words:** context is how much the model can keep in its head. Each model pays for it differently: dense attention models pay in VRAM, linear-state models almost nothing in VRAM, and offloaded MoE models pay in host RAM.

## Ceilings measured

| Model | Config | Ceiling | What failed above it |
|---|---|---|---|
| 27B UD-IQ4_XS | KV q8_0, no MTP | 32768 | 36864 loaded and died on first real request (recurrent-state block ~150 MiB) |
| 27B UD-IQ4_XS + vision | | 36864 | 40960 died encoding the image (`clip_encode`) |
| 27B GSQ IQ3_S + MTP | KV q8_0 | 73728 (use 65536) | 81920 |
| Flash-Next llama.cpp | experts in RAM | 65536 usable | 131072 loaded but gen fell to 5.61 t/s (lab README entry 7; swap not measured there) |
| Inkling GSQ IQ3_S + DSpark | KV q8_0, -ub 64 | **131072** (vision included) | not probed above |

## Levers

- **KV q8_0 (`-ctk/-ctv q8_0`)**: decisive on the 27B (where KV is the main consumer; it moved the ceiling from ~20–24k to 32k). Useless on Qwen3.6-35B (KV already tiny, saved 44 MiB). No corruption seen on Flash-Next.
- **Draft KV (`-ctkd/-ctvd q8_0`)**: halves the drafter's KV; what made MTP fit on the 35B.
- **Prompt cache** is bigger than every flag: a repeated prefix of 17,539 tokens was free (2m19s → 56 s). In dsh the server reused prefixes with similarity 0.97–0.998. Keep system prompts stable; a date injected with minutes would break the cache every request (use day granularity).
- **Compaction** (dsh) is the context lever that matters most in long sessions: it ate 48% of a 3.3 h session at 32K. Bigger context = fewer compactions (Flash-Next at 98304: 0 compactions vs 17 in 34 steps at 32768). Fixed upstream behaviour in the fork `dsh-compaction-select`. See [harness-dsh.md](harness-dsh.md).

## Gotchas

- **dsh `contextWindow` must equal the server `-c`.** If dsh thinks the window is bigger, prompts get truncated silently and the UI says "Output token limit reached". Rule used: `maxTokens = contextWindow − 4096`.
- Measure `free -g` (used) and `VmSwap` before and after any context test on offloaded models.
- `-ub` interacts with context on Inkling (bias table); see [ubatch.md](ubatch.md).
