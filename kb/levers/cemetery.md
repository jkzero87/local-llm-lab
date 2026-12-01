# Cemetery — what did not work (don't reopen without new evidence)

| Lever | Model | What happened |
|---|---|---|
| `-nkvo` / `--no-kv-offload` | 27B | 12.1 t/s vs 64.2 — PCIe paid on every token |
| Partial layer offload of a dense model (`-ngl 48`) | 27B | 4.74 t/s (5.3× slower). Closed: "accepts slowness, not 5×" |
| `-ub` as a VRAM lever | 27B, Ornith | saved 12–30 MiB; that buffer follows context |
| `--ctx-checkpoints` as the cause of the recurrent-state block | 27B | falsified |
| A "better quant" for 16 GB at 4 bits | 27B | none exists; UD-Q4_K_XL 17.9 GB doesn't fit |
| Purging MTP tensors from the GGUF | 27B | saves disk, 0 VRAM (they are never uploaded) |
| `--reasoning-budget` | 27B | never fires in this build; largest real block 2288 tokens |
| ngram-mod on offloaded MoE | Flash-Next | −40% prefill; one bench run died with `launch timed out` (draft length not logged) |
| DFlash2 with drafter on CPU | 27B | −24% on prose; MTP on GPU won everywhere |
| Any drafter on CPU | Inkling | 38–41 → 30–33 t/s |
| MTP on Ornith at c32768 | Ornith | scratch OOM in the matmul kernel after 81 s |
| `--no-mmap` | 35B | −5.7% |
| KV q8_0 for VRAM | 35B | 44 MiB (KV already tiny) |
| `--merge-qkv` | 35B | already fused |
| RAM speed / XMP tuning | PC | already at 3200 MT/s |
| iGPU carve-out size | PC | 512 vs 2048 MiB → same results |
| NUMA flags | PC | single socket |
| Context 131072 with experts in RAM | Flash-Next | gen 12.86 → 5.61 (lab README entry 7; swap not measured at 131072) |
| UD-Q8_K_XL | Inkling | 2 of 24 expert layers fit; 14.8 t/s |
| UD-Q4_K_XL / UD-IQ4_XS | Inkling | Q4_K_XL can't hold the drafter (OOM at load); IQ4_XS fits with the ISTA drafter at `--n-cpu-moe 4` (c65536 -ub 128) but runs 58.2 t/s vs 87.6 for GSQ IQ3_S — dropped for being 34% slower, not for not fitting |
| `low` effort as a speed-up | Flash-Next | not established: session effort was never verified in the logs (lab README entry 10) — open, not closed |
| Strata engine | Flash-Next | fastest numbers (700/41) but "the 27B works better" in daily use |
| `wl-paste --watch` clipboard fix | desktop | GNOME/Mutter lacks wlroots data-control; polling caused desktop glitches |
| Recompiling llama.cpp for webp | 27B | build has broken partial webp; imgproxy solves it in one place |
