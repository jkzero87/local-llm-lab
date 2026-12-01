# Decision log

Newest first. Each entry: date — decision — numbers behind it.

- **2026-11-30 — Inkling text config: c163840 + `--spec-draft-n-max 2` adopted; vision stays c131072.** c163840 -ub 64 certified (2 launches, marker correct both, VRAM peak 15,415 of 16,311 MiB, prefill ~620 t/s, gen 93–97 t/s); c196608 fails at load at -ub 64 and -ub 32 (drafter compute buffer). n-max 2 vs default 3 at c131072: code 99.4 vs 94.6 t/s, prose 94.8 vs 77.6 t/s (one request each). Applied in `~/bin/start_inkling_gsq.sh` (`-c 163840 ... --spec-draft-n-max 2`), `~/bin/start_inkling_gsq_vision.sh` (n-max 2 only) and the dsh desktop Inkling text entry (`contextWindow: 163840`, `maxTokens: 159744`); smoke test: n_ctx 163840, drafter n_max=2, 90.1 t/s. Vision not tested at 163840.
- **2026-11-30 — Inkling 2 Mini: GSQ-RCO IQ3_S + ISTA DSpark, all on GPU, c131072 -ub 64.** Q8, Q4_K_XL, IQ4_XS and the unsloth drafter deleted (pre-registered rule: keep IQ4_XS only if 6/6 and within 25% of GSQ gen — it was 34% slower). Head-to-head vs 27B: 9/9 each, 183 s vs 195 s. Real-work benchmark (dsh replays of tasks 390b638f and 48eb66e7) running. Launchers: `~/bin/manifiestate_moe` → `~/bin/start_inkling_gsq.sh` (text), `~/bin/manifiestate_moe_v` → `~/bin/start_inkling_gsq_vision.sh` (vision).
- **2026-11-30 — Knowledge base created** in `local-llm-lab/kb` as public evidence of the work.
- **2026-10-19 — Strata and all Flash-Next files deleted.** Single live stack: `manifiestate` (27B GSQ). `manifiestate` no longer starts dsh web; the desktop app is used.
- **2026-10-06 — Flash-Next dropped**: "it was tested and my 27B works better." Strata results to be kept in the repo.
- **2026-10-05 — Flash-Next moved to Strata + GSQ-RCO IQ3_S** (700/41 t/s); vision no longer a requirement ("I almost never use it").
- **2026-09-25 — 27B moved to GSQ-RCO IQ3_S-mtp at c65536 + MTP** (prefill 820, gen 57.4, marker 6). Priority shifted from vision to context. "Use the model being tested — that's how it gets tested."
- **2026-09-23 — Compaction fixed** via fork `dsh-compaction-select` (decision Sep 19: redesign compaction, don't tune its parameters).
- **2026-09-06 — imgproxy on 8091** as the definitive fix for webp attachments.
- **2026-09-02 — 27B + MTP at c32768, vision out** (2.4× speed vs vision). Sep 1 had chosen vision + context over DFlash2.
- **2026-08-30 — Flash-Next at c98304 -b 1024 -ub 512**; medium beats low on real work (the server effort of those sessions was not verified in the logs — lab README entry 10).
- **2026-08-29 — Flash-Next chosen as daily model** ("slower per token, faster per task") — reversed Oct 6.
- **2026-08-28 — Ornith and Qwen3.6-35B deleted** ("not interested for now").
- **2026-08-27 — Partial offload of the dense 27B closed** (4.74 t/s).
- **2026-08-26 — Hardware criterion**: upgrade to run current models better, not to chase new ones. RAM to 2×32 GB first; B65 later (not bought).
- **2026-08-21 — Back to the 27B** after trying Ornith; medium effort adopted (unmeasured for quality at the time).
- **2026-08-20 — The eval doesn't measure real work** ("for your tests it works, for me it's slow, thinks too much, fails"): capture real failures as tasks. Stop instrumenting, start using.
- **2026-08-17 — dsh chosen as the agent foundation** (plugins via Cordis), Linux-only desktop app goal.
