# Speculative decoding: MTP, DSpark, DFlash2, ngram-mod

**In plain words:** a small helper guesses the next few words; the big model checks them all at once. Checking many words costs about the same as producing one — *if* the big model is on the GPU. Each wrong guess is wasted work.

**The rule on this PC:** it pays only when the helper runs on the GPU and the big model's weights are on the GPU. On CPU, each rejected guess costs a full CPU forward pass → slower than no helper.

## Results

| Model | Drafter | Where | Effect | Verdict |
|---|---|---|---|---|
| 27B | **MTP** (built-in heads, `--spec-type draft-mtp --spec-draft-n-max 3`) | GPU | ~58 t/s vs ~24; acceptance 0.93 even on prose (56 t/s on web-search answers) | **in use** |
| 27B | DFlash2 Q4_K_M (1086 MiB), `-ngld 0` | CPU | +56% sustained on the 17.5k marker (37.28 vs 23.81 t/s), +66% on repeated code (41.53 t/s), **−24% on short prose** (acceptance 0.347) | not adopted |
| 27B | ngram-mod n-max 64 n-min 48 | — | +5.6% overall (+42% only when copying text already in context), −3.7% when it misses | was adopted Aug 20, later superseded by MTP |
| 35B-A3B | MTP n-max 2 | GPU | +31% gen at c32768, acceptance 0.86–0.93 | certified |
| Ornith | MTP | GPU | died at 81 s (scratch OOM in mmq kernel) | closed |
| Flash-Next | ngram-mod | — | −40% prefill in real session; one bench run died with `launch timed out` (draft length not logged) | **never on offloaded MoE** |
| **Inkling 2 Mini** | **DSpark Q8_0** (ISTA 404 MB / unsloth 504 MB), `--spec-type draft-dspark` | GPU | GSQ: 71–73 → **88–100 t/s**; acceptance code ~60%, prose ~47% | **in use** (ISTA, smaller, ties on speed) |
| Inkling 2 Mini | DSpark | CPU (`-ngld 0`) | 38–41 → 30–33 t/s | slower, as expected |
| Inkling 2 Mini | DSpark | GPU, with Q4 | didn't fit (OOM at load) | — |

## Why offloaded MoE breaks speculation

Verifying N draft tokens in a MoE means reading the **union** of N different expert sets. With experts in RAM, the "free" verification becomes the most expensive step.

## Gotchas

- Without `--spec-type draft-mtp`, MTP heads in the GGUF are silently ignored. Symptom: no `draft_n` in timings.
- MTP RS cache in Gated-DeltaNet models scales with n-max (4× at n-max 3).
- llama.cpp has no separate draft-context flag in mainline (`-cd` seen online is a fork). Real draft flags: `-md`, `-ngld`, `-ctkd/-ctvd`, `-otd`, `-devd`, `-td`, `--spec-draft-n-max/-n-min/-p-min`, `--spec-draft-n-ubatch`.
- Old flag names `--draft-max/--draft-min` were removed; ngram uses `--spec-ngram-mod-n-min/-n-max/-n-match`.
- Acceptance near 1.0 on a repeated prompt at temp 0 = contamination (see [../method.md](../method.md)).
