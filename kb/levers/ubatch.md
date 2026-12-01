# -ub / -b (prompt batch size)

**In plain words:** `-ub` is the size of the bite the model takes when reading your prompt. Bigger bites read faster but need bigger work tables in VRAM. Which way to move it depends on which wall you are hitting.

## Three different behaviours seen

1. **Everything on the GPU, dense model (27B):** -ub is *not* a VRAM lever — halving it saved 30 MiB; that buffer follows context. Use 256 (needed for MTP to start).
2. **MoE with experts in RAM (Flash-Next, 35B):** llama.cpp copies the experts over PCIe **once per ubatch** during prefill. -ub 256 = 68 trips for a 17.5k prompt, -ub 4096 = 5 → prefill 49 → 179.5 t/s. But the compute buffer of -ub 4096 (4.5 GB) took VRAM from expert layers; in real work (generation = 83% of the clock) -ub 512 was adopted (c98304), but the log shows gen only 11.24 → 11.44 (different contexts) and prefill 153.66 → 65.79 — the earlier "+45% gen" is not supported (lab README entry 8).
3. **Inkling 2 (any quant), llama.cpp:** a **hidden dense fp32 attention position-bias table** sized ~context × ubatch (≈12 GiB at 128K with -ub 512; two copies in the graph; flash attention doesn't avoid it). Long context forces small -ub:

| Inkling GSQ IQ3_S | -ub | Prefill (marker) |
|---|---|---|
| c65536 | 128 | ~770 t/s |
| c131072 | 64 | ~620 t/s |

The compact-bias path (PR #33053) existed upstream but no backend supported it yet (Nov 2026).

## Gotchas

- Set `--spec-draft-n-ubatch` equal to `-ub` when a drafter is used, or the drafter inherits a big ubatch and tries to allocate GBs of scratch.
- Small -ub on huge cold prompts can exceed **dsh's 300 s stream idle timeout** (`pi-ai stream idle timeout after 300000ms`) — curl tests don't catch it.
- Increasing -ub beyond the prompt length does nothing (17.5k prompt = 3 batches at 8192).
