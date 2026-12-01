# Local LLM knowledge base

What we learned running local LLMs on one consumer GPU, measured, not guessed.
Every number here comes from a real run on the machine described in [machine.md](machine.md).

## What are you looking for?

| Question | Go to |
|---|---|
| What does this PC allow? (VRAM, RAM, PCIe limits) | [machine.md](machine.md) |
| How is model X configured, how fast, is it in use? | [models/](models/) — one file per model |
| Does technique X help (n-cpu-moe, -ub, MTP, DSpark, KV quant...)? | [levers/](levers/) — one file per technique, compared across models |
| What already failed, so we don't repeat it? | [levers/cemetery.md](levers/cemetery.md) |
| How to measure without fooling ourselves | [method.md](method.md) |
| What was decided, when, and with which numbers | [decisions.md](decisions.md) |
| Problems in the agent harness (dsh) that look like model problems | [levers/harness-dsh.md](levers/harness-dsh.md) |
| Raw numbers of every measured run | [data/runs.jsonl](data/runs.jsonl) |

## Models at a glance (status 2026-11-30)

| Model | Type | Quant in use | Best certified config | Gen t/s | Prefill t/s | Status |
|---|---|---|---|---|---|---|
| [Qwen3.8-27B](models/qwen38-27b.md) | dense 27B | GSQ-RCO IQ3_S (+MTP) | c65536, MTP | ~57 | ~820 | **daily driver** |
| [Inkling 2 Mini](models/inkling-2-mini.md) | MoE 26.4B / 3.4B active | GSQ-RCO IQ3_S + DSpark (ISTA) | c131072 -ub 64, all on GPU | ~88–100 | ~620 (c131072) / ~770 (c65536) | **candidate, under daily-work test** |
| [Qwen3.8-Flash-Next](models/qwen38-flash-next.md) | MoE 125B / 6B active | (deleted) | — | 11–13 (llama.cpp), 41 (Strata) | — | dropped Oct 2026 |
| [Qwen3.6-35B-A3B](models/qwen36-35b-a3b.md) | MoE 35B / 3B active | (deleted) | c32768 n-cpu-moe 15 + MTP | 73 | 240 | dropped Aug 2026 |
| [Ornith-1.5-35B-A3B](models/ornith-1.5-35b.md) | MoE 35B / 3B active | (deleted) | c32768 n-cpu-moe 12 | 66 | 268 | dropped Aug 2026 |
| [Qwen 4B](models/qwen-4b.md) | dense 4B | (writer/executor role) | c32768 + MTP | 133–161 | 3610 | side role (not in `~/models` on 2026-11-30) |

## The five lessons that matter most

1. **In agent work the clock goes into steps, not tokens per second.** A model that is half as fast but needs half the steps ties. Measure time-to-correct-answer on real tasks. ([method.md](method.md))
2. **Loading is not certifying.** A config that loads can still die on the first real long prompt. Certify = survives a real prefill, twice. ([method.md](method.md))
3. **On this PC, anything that spills out of the 16 GB card is expensive** — PCIe 3.0 x8 makes MoE expert offload slow at prefill, and RAM pressure (swap) can silently cut speed 3×. A smaller quant that fits fully on the GPU often beats a "better" quant that doesn't. ([machine.md](machine.md), [levers/quantization.md](levers/quantization.md))
4. **Speculative decoding (MTP, DSpark, DFlash2) helps only when the drafter runs on the GPU.** On CPU every rejected draft costs a full forward pass and it gets slower than no drafter. ([levers/speculative-decoding.md](levers/speculative-decoding.md))
5. **Every model template is different.** "medium" reasoning effort means a different thing in each model; read the template from the GGUF, never copy settings between models. ([levers/reasoning-effort.md](levers/reasoning-effort.md))

## Rules for keeping this alive

- Every benchmark task (Claude Code or the local agent) **ends by appending its rows to `data/runs.jsonl`** (with `tools/append_run.py`, which validates against the schema below) and updating the affected model / lever file.
- [FACTCHECK.md](FACTCHECK.md) records which claims were checked against disk, which were corrected, and which come only from chat history.
- A model file keeps its history even after the model is deleted from disk: what we learned stays.
- Numbers without the exact command line are not recorded. Every certified config is written as the full flag line.
- When a later measurement contradicts an earlier one, keep both and mark the old one as superseded, with the reason.

### `data/runs.jsonl` schema (one JSON object per line)

```json
{"date": "2026-11-30", "model": "Inkling-2-Mini", "quant": "GSQ-RCO IQ3_S", "engine": "llama.cpp b12868", "flags": "-ngl 99 -fa on -c 65536 -ub 128 -ctk q8_0 -ctv q8_0 -md dspark-Inkling-2-Mini-Q8_0-ISTA.gguf --spec-type draft-dspark -ctkd q8_0 -ctvd q8_0 --spec-draft-n-ubatch 128 -t 6 --parallel 1 --reasoning-effort medium --port 8093", "drafter": "dspark ISTA Q8_0", "workload": "marker#1", "prompt_tokens": 21326, "prefill_tps": 772.9, "gen_tps": 92.32, "generated_tokens": 845, "wall_s": null, "vram_peak_mib": 12843, "correct": true, "survived": true, "certified": true, "source": "notes/2026-11-30-inkling-sweep.md"}
```
