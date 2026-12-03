# Basalt optimization for Inkling 2 Mini on the RTX 5060 Ti (2026-12-01)

Follows notes/2026-12-01-basalt.md. Basalt v0.6.0 (111b050), official pack Inkling-2-Mini-NVFP4-MX8.basalt. Runner: ~/engines/basalt/basalt_run.py (now with `BASALT_EXTRA`, `PACK` and `NOTES` overrides and the launcher's `--answer-room 0`; backup .bak-20261201-opt). Full help texts: ~/logs/basalt_help.txt. Sweep log: ~/logs/basalt_sweep_20261201.txt.

## PART 0 — settings in effect (launcher flags, no tuning)
| setting | value in effect | where it comes from |
|---|---|---|
| spec | 16 | `bin/basalt --gpu-plan --model PACK` answers `"spec":16`; the server passes the plan's value (serve/server.py `cfg["spec"] = plan.get("spec")`). The help text says 6 for a DSpark drafter and docs/models/inkling2.md says 8; the engine's plan wins. `--spec 8`/`4` are accepted as given. |
| spec-min-p | no such flag | Window size is chosen per window by the draft policy (expected tokens per ms, threshold adapted per request). Closest flag, `--relaxed-drafting [P]` (lossy), is refused by this pack: `unknown argument: --relaxed-drafting`. Related: `--draft-experts` 32, `--mtp-max-t` 0 (= spec), suffix drafts at 3 tokens (Inkling takes no `--suffix-draft`). |
| drafter | DSpark | Engine log: `drafter: DSpark, 3 layers reading target visits 5, 23, 41, 0.49 GiB on the GPU`. No DFlash 2 section in the pack. |
| expert-cache | auto | Default with an expert profile: 1537 of 3072 experts planned into RAM (7.73 GiB), 7.64 GiB on the card; an elastic spill then copies 694 back (3.40 GiB), up to 716 per conversation and 1061 with prompt loans. |
| resident-experts | on (default) | Page-locked RAM copy of the RAM experts (`placed ram 8.7GiB`), `--ram-reserve-mib` 2048, 5 CPU pool workers. |
| vram-reserve-mib | unset | Inkling 2 doc: the copies leave 1 GiB at start, 512 MiB after a cache grow (the help's generic default is 700). Log: `1025 MiB of VRAM free with everything loaded`. |
| prefill | auto | `kPromptChunk` 4096 rows (compile-time constant, src/models/inkling2/prompt.hpp:20), `kWidePromptChunk` 8192 for reads over 4096 tokens with experts in RAM (copies 716 → 462 during the read, back after). 776 MiB of prompt staging. Prompts of up to 64 tokens run as decode windows. |
| prompt arena / chunk | 4096 narrow, 8192 wide | Same as above; issue #934 puts the 4096-row arena plus tap at ~1.19 GiB. |
| prompt cache | 6 checkpoints of 112.9 MiB, 790 MiB page-locked | `--prompt-cache` 6, `--checkpoint-pool-mib` 4096, `--prompt-cache-root` 2048, `--prompt-cache-every` 16384. |
| sampling | temperature 1.0 | The pack stores only `{"temperature": 1.0}` (serve.engine.modelfile.model_config); top_p, top_k, min_p and penalties are off. The server adds `--reasoning-effort medium` and `--answer-room 0`; `--thinking-loop-tokens` 256 by default. |

## PART 1 — spec sweep (one launch per config; marker ×2, code ×1, long90 ×1)
Same flags as ~/bin/manifiestate_basalt plus the config's flag. Per-request rows are in the launch tables below.

| config | marker gen t/s | code gen t/s | long90 gen t/s | median gen t/s (4 req) | vs S16 | markers | long90 | prefill 21K / 90K t/s | VRAM peak MiB |
|---|---|---|---|---|---|---|---|---|---|
| S16 (`--spec 16`, plan default) | 112.4, 130.6 | 116.9 | 88.8 | 114.7 | — | 2/2 | y | 3155–3182 / 2668 | 15803 |
| **S8 (`--spec 8`)** | 119.2, 143.7 | 132.6 | 87.4 | **125.9** | **+9.8%** | 2/2 | y | 3142–3183 / 2667 | 15697 |
| S4 (`--spec 4`) | 113.1, 129.0 | 119.6 | 92.8 | 116.4 | +1.5% | 2/2 | y | 3141–3178 / 2658 | 15565 |
| S8R (`--spec 8 --relaxed-drafting 0.5`) | — | — | — | — | — | — | — | refused at start (`unknown argument`) | — |

- Rule (pre-registered): highest median gen t/s with markers 2/2 and long90 correct; keep S16 unless beaten by ≥ 5%. **Winner: S8** (+9.8%). The launcher now passes `--spec 8`.
- Caveats: one launch per config. Within one launch the marker spread is wide (S16 112–131, as on 2026-11-30 at 99–139). At long90, S8 is level with S16 (87.4 vs 88.8) and S4 was fastest (92.8); S8's gain is in short-context decode. Acceptance rises as the window shrinks (S16 0.65–0.73, S8 0.72–0.80, S4 0.77–0.86).
- RAM held while running: 11.2–11.7 GiB server RSS (+11.1–11.6 GiB host RAM used); swap 0.

## PART 2 — 16 GB zero-spill pack: stopped (no tool)
- Issue #934 (open, by tjm8874, 2026-11-28; one "+1" comment) is a proposal with measurements from its author's own build: convert the MXFP8 expert layers 20–23 to NVFP4 (−2.19 GiB) and size `kPromptChunk` to 2048 on ≤ 16 GiB cards (~−600 MiB). Nothing is shipped.
- v0.6.0 has no such tool. tools/convert/convert.py builds an Inkling 2 pack only from Thinking Machines' checkpoint (`--checkpoint`, checkpoint_inkling2.py), copying each layer's NVFP4 or MXFP8 experts as stored; `--experts-mxfp8` is gemma4-only, `--requant-dense-q6k` touches dense projections only. There is no pack-to-pack expert requantization. `kPromptChunk = 4096` is a compile-time constant with no flag (`--prefill` sets the batching ceiling, not the arena).
- Upstream main (fetched 2026-12-01) adds tools/convert/inkling2_gguf.py (2026-11-25): an Inkling 2 pack from a BF16/F16/Q8_0 GGUF, with all experts NVFP4 from BF16. It is not in v0.6.0, needs a BF16 GGUF of Inkling 2 Mini that is not on disk, re-rounds every expert layer from BF16 instead of converting only 20–23, and leaves the 4096 arena. `kPromptChunk` is still 4096 on main. Not used; no converter written; no pack built.

## PART 3 — launcher
~/bin/manifiestate_basalt (backup .bak-20261201-opt): "Basalt ready" now waits for the log's `[server] weights  loaded` line and the `/v1/models` check, and prints that line; `--spec 8` added (PART 1 winner). Diff: ~/logs/manifiestate_basalt_20261201.diff.

## PART 4 — dsh-image-pricing
plugins/dsh-image-pricing: a route takes either `tokens` (fixed) or `tilePx` + `extraTokens`, priced as `ceil(width/tilePx) * ceil(height/tilePx) + extraTokens` from the image block's `attachment.width/height`. New route `basalt-local` / `inkling-2-mini-basalt`, `tilePx: 40`, `extraTokens: 3`; the 27B route (1400) is unchanged. `npm test`: 8 pass, including 256x256 → 52, 512x512 → 172, 1024x1024 → 679, 1920x1080 → 1299, 3840x2160 → 5187, 933x717 → 435. Measurements: notes/2026-11-30-basalt-image-tokens.md. The desktop app loads the bundle patch at profile boot, so it must be restarted to use the new route.

## Launch tables (written by basalt_run.py)

**Launch `S16`** (basalt_S16.log): load 21 s; VRAM after load 14941 MiB, peak 15803 MiB; host RAM used 8.0 → 19.6 (loaded) → 19.7 GiB (end), server RSS 11.7 GiB; swap used 0.0 → 0.0 GiB (peak 0 MiB), server VmSwap 0 MiB; alive at end: True

| launch | # | workload | prompt_n | prefill t/s | gen_n | gen t/s | draft acc | finish | correct | wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| S16 | 1 | marker | 21335 | 3155.0 | 844 | 112.4 | 0.651 | stop | y | 14.3 |
| S16 | 2 | marker | 21335 | 3181.6 | 1513 | 130.6 | 0.703 | stop | y | 18.3 |
| S16 | 3 | code | 57 | 195.7 | 2285 | 116.9 | 0.699 | stop | y | 19.8 |
| S16 | 4 | long | 89875 | 2667.8 | 2294 | 88.8 | 0.728 | stop | y | 59.6 |

**Launch `S8`** (basalt_S8.log): load 21 s; VRAM after load 14941 MiB, peak 15697 MiB; host RAM used 8.0 → 19.1 (loaded) → 19.5 GiB (end), server RSS 11.5 GiB; swap used 0.0 → 0.0 GiB (peak 0 MiB), server VmSwap 0 MiB; alive at end: True

| launch | # | workload | prompt_n | prefill t/s | gen_n | gen t/s | draft acc | finish | correct | wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| S8 | 1 | marker | 21335 | 3141.9 | 881 | 119.2 | 0.768 | stop | y | 14.2 |
| S8 | 2 | marker | 21335 | 3183.1 | 730 | 143.7 | 0.803 | stop | y | 11.8 |
| S8 | 3 | code | 57 | 257.8 | 2154 | 132.6 | 0.753 | stop | y | 16.5 |
| S8 | 4 | long | 89875 | 2666.5 | 2232 | 87.4 | 0.724 | stop | y | 59.4 |

**Launch `S4`** (basalt_S4.log): load 21 s; VRAM after load 14941 MiB, peak 15565 MiB; host RAM used 7.9 → 19.2 (loaded) → 19.3 GiB (end), server RSS 11.2 GiB; swap used 0.0 → 0.0 GiB (peak 0 MiB), server VmSwap 0 MiB; alive at end: True

| launch | # | workload | prompt_n | prefill t/s | gen_n | gen t/s | draft acc | finish | correct | wall s |
|---|---|---|---|---|---|---|---|---|---|---|
| S4 | 1 | marker | 21335 | 3141.0 | 1375 | 113.1 | 0.824 | stop | y | 19.0 |
| S4 | 2 | marker | 21335 | 3177.6 | 1164 | 129.0 | 0.861 | stop | y | 15.7 |
| S4 | 3 | code | 57 | 233.2 | 1812 | 119.6 | 0.774 | stop | y | 15.4 |
| S4 | 4 | long | 89875 | 2658.3 | 3034 | 92.8 | 0.83 | stop | y | 66.6 |

**Launch `S8R`** (basalt_S8R.log): load 3 s; VRAM after load 13 MiB, peak 13 MiB; host RAM used 8.0 → 8.1 (loaded) → 8.1 GiB (end), server RSS 0.0 GiB; swap used 0.0 → 0.0 GiB (peak 0 MiB), server VmSwap 0 MiB; alive at end: False; died during load rc=2

| launch | # | workload | prompt_n | prefill t/s | gen_n | gen t/s | draft acc | finish | correct | wall s |
|---|---|---|---|---|---|---|---|---|---|---|
