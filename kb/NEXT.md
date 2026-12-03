# Pending — local LLM work (updated 2026-11-30, night)

Daily model since 2026-11-30: Inkling 2 Mini GSQ-RCO IQ3_S + ISTA DSpark (n-max 2). Vision mode is the daily mode: `manifiestate_moe_v` (c131072, dsh entry "visión 128K"). Text mode `manifiestate_moe` (c163840) only if a session needs more context. The 27B stays on disk as fallback (`manifiestate`).

## Tomorrow, with Claude Code (in this order)
1. **Engine for Inkling (biggest speed lever).** Inkling makes 48 layer visits per token (24 layers, middle 12 looped 3x); llama.cpp launches ~7,350 kernels per token vs ~757 in a CUDA-graph engine. Reported on a 5060 Ti 16 GB with DDR4: Basalt 0.6.0 ~115 t/s short context, ~109 t/s on the 128K chat config, ~68 t/s after a 119K prompt. Ours on llama.cpp: ~90 t/s empty context, ~53 at ~90K, estimated floor ~35-40 at the 155K compaction point. Evaluate Basalt (and Maya) for this card: install, connect to dsh, measure with the marker + the daily-work bench (~/dailywork-bench).
2. **Compactor adapted to Inkling** (fork ~/dsh-compaction-select, lib/index.js): (a) first summary attempt without tools (the summarizer request does not reuse the prompt cache, so dropping tools costs nothing; the tool-free retry is what worked); (b) if the reply contains "## Files and Code" but not at the start, strip the preamble instead of rejecting (rule at index.js:651); (c) measure gen t/s at ~60K/90K/120K in a long real session and decide whether to compact earlier than 155,648 to stay in the fast zone.
3. ~~**dsh-image-pricing**: Inkling vision route~~ DONE 2026-12-01: route `basalt-local` priced `ceil(w/40)*ceil(h/40)+3` per image (exact for the 5 measured sizes, notes/2026-11-30-basalt-image-tokens.md), 27B route unchanged, tests pass (notes/2026-12-01-basalt-opt.md). Restart the dsh app to load it.
4. **Reasoning guard-rail**: test whether `--reasoning-budget N` + `--reasoning-budget-message` works in llama.cpp b12868 with Inkling (it never fired in the old build). The vendor warns about repetitive reasoning while debugging.

## Anytime
5. **jira-rag branch `model-agnostic-thinking`** (commit 5c7c4a8): Inkling verified (0 parse errors, 5.32 s/question, 5/10 exact). Re-run the parse eval with the 27B to confirm Qwen still gives ~1.4 s, 0 errors, 5/10. Then push the branch and open a PR so CI runs. The 5 misses (G07, G24, G25, G26, G31) fail with both models: parser/question issue, separate task.
6. **Validate Inkling in a long real session** (Juan): export the session log; it feeds item 2c. If it holds, retire the 27B (delete its files; retire bin/manifiestate*, start27b*.sh and especially bin/bench_gsq.sh, which kills whatever runs on 8092). Measurements stay in kb/.
7. **kb/tools/append_run.py has no --help** (crashes with a JSON error): add usage text.
8. ~~Two uncommitted files~~ DONE 2026-11-30: both were deliberate live work (preset checklist used by the desktop app; API key in tokenize_cache) and are now committed.
9. **Publish the knowledge base**: merge branch kb into main and push (after item 8).
10. Basalt wired into dsh (manifiestate_basalt, provider basalt-local). Pending: one long real dsh session with images and compaction past 90K before making it the default.

## Do NOT
- Do not delete ~/.dsh: ~/.local/share/deepseek-harness/AGENTS.md is a symlink to ~/.dsh/AGENTS.md (the agent's working rules live there).
