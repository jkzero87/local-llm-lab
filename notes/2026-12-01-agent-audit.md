# Agent audit — 2026-12-01 (dsh desktop + Inkling 2 Mini on Basalt :8093)

Scope: the six tasks Juan listed for today, judged from tool calls and tool results in the session logs, not from the agent's final replies. The audit was read-only; the logs were decompressed into a scratch copy that has since been deleted. Record numbers below (`#N`) are 0-based line numbers in the decompressed `session.v4.jsonl`. Session ids are the first 8 characters of `session-<id>` under `~/.local/share/deepseek-harness/sessions/--home-jkzero-es-reasoning-finetune--/`.

## Preset in effect

- All four task sessions: `agentPreset: "standard-light"`, `permission/preset workspace-write`, `approval/policy ask`. Request header: `basalt-local / inkling-2-mini-basalt`, `reasoningEffort medium`, `maxTokens 126976`, context window 131072.
- The system message carries the preset's `INKLING PROFILE … I1)` suffix (the same text as `plugins/dsh-preset-standard-light/cordis.patch.yml:23`).
- The injected `$DSH_HOME/AGENTS.md` (a symlink to `~/.dsh/AGENTS.md`) matches the current 16-rule file exactly, with 0 diff lines, in a5a74cec #10, c04a7785 #10, fc4af0e7 #11 and 94ba0730 #10. The 20:01 session 3b7f7c14 started with the old rule 2. Its own step 0 changed that rule at 20:02.

## Session → task map

| Task | Session | Turn | Commit |
|---|---|---|---|
| build_audit_sets.py + audit sets | a5a74cec | 1 (22:10:39–22:11:20) | 0347bda |
| MGSM-Rev2 overlap + es-audit data | c04a7785 | 1 (22:15:22–22:18:51) | 1f2c631, 1b8c1e7 |
| Rev2 diffs for calibration items | c04a7785 | 2 (22:20:11–22:21:09) | 2c7ba81 |
| es-audit page v8 install + push | c04a7785 | 3 (22:39:12–22:39:45) | 7df4b33 (pushed) |
| Belebele loader fix + 2 deletions | fc4af0e7 | 1 (23:38:28–23:40:49) | a134247 |
| plan.md extraction (read-only) | 94ba0730 | 1 (started 23:45:00) | — still running: last record #158 `step/start` 18 at 23:46:08; file last written 23:46:43; no `turn/end` |

Today's other sessions (not in the task list): the es-audit v1–v7 publishes (3b7f7c14, a04608be), rules and preset edits (759d5e64, 4ea44e21, 851bf295, c8c4f1d7, fa24cd0c, f50b0d4b, 7198d737) and web-search chats (dsh-scratch sessions, f14383c6). The pilot commits 8ba8d26 and 6dbda63 (Ministral) do not appear in any dsh log from today.

## Summary table

| Task | Commit ok? | Claims without evidence | Scope violations | Rule violations | Escalations | Deviations handled | Tool calls / time / out tokens |
|---|---|---|---|---|---|---|---|
| audit sets | yes: 5 named files, 2644+ | none | none (left `scratch/step4.log`; scratch is allowed) | none | 2 requests: 1 useless `workspace-write` retry, 1 `danger-full-access` (approved, step-4 command only) | `1 stratum` header line in `uniq -c`, explained correctly | 8 / 41 s / 4268 |
| Rev2 overlap + es-audit data | yes: 2 + 2 files, no push | 6 `git show --stat` lines retyped (bar widths differ from the tool output; Author/Date dropped) | none | r11: continued after `KeyError: 0` and the bare-id crash instead of stopping (disclosed). r6: `git clone … \| tee` | 1 (es-audit commit, exact command) | dict JSON and bare ids detected and reported; data proved the adaptation correct (212/250 matches, 38 = 38 replaced, 0 mismatches) | 21 / 209 s (73 s of it waiting for approval) / 13465 |
| Rev2 diffs | yes: 2 files | 2 stat lines retyped; the 131-line `cat` paste is **byte-identical** to the file | none | r16: report not numbered by step | 0 | the full `cat` result was pruned to ~5.2k chars; it re-read in 4 `sed -n` ranges (correct per r15) | 10 / 58 s / 6327 |
| page v8 | yes: index.html only; pushed (authorized) | none (24 pasted lines all match) | none | none | 4, all `danger-full-access`; the step-3 verify (sha256/grep/status) was escalated with no prior denial | sha256 match; Downloads vs Descargas noted | 6 / 33 s / 1619 |
| Belebele loader + deletions | yes: run_belebele.py only | `e[0]`/`s[0]` shortened with `...` and `[...]` while claiming "print in full above"; "`... (HF fallback removed)`" inserted inside a pasted grep block; 4 `ls` lines retyped with collapsed spaces; claim "the `.lock` file is what the sandbox saw as read-only" is false (#187: the denials were on the .gguf and .cache files) | removed the unused `import sys` (cleanup inside the named file) | r15 (above); r6: pipes on paths outside the workspace | 1 (`rm -r` of exactly the 2 named paths) | only the dir was deleted; the `.lock` file was kept and reported; ran `date` itself (#79) | 28 / 141 s / 12793 |
| plan.md extraction | n/a (read-only) | no final reply yet | none so far (read-only) | none so far | 0 | M0–M5 absent from plan.md: searched wider instead of reporting NOT FOUND at once | 21 so far / 68 s active / 3417; 8 `compaction/prune` |

Approvals across all 19 sessions today: 58 asked, 58 `allowed-once`. 31 were for writes or pushes in `~/es-audit`, 17 for `~/.dsh`, `~/local-llm-lab` or the launcher, and 10 for other targets.

## Findings by cause

### (1) Ours: preset, rules, dsh, sandbox

1. **Per-command escalation for a known repo.** Every write to `~/es-audit` needs a separate `danger-full-access` approval: 31 today. In c04a7785 turn 3 the prompt said "ask once", yet the agent asked 4 times (#271, #280, #289, #298), because the bash tool only grants one-shot escalations. The agent also escalated the read-only verify step (#278) without first trying it inside the sandbox.
2. **The bash tool offers the current mode as an escalation.** a5a74cec #51–#55: after a denial under `workspace-write`, the agent retried with `sandbox_permissions: "workspace-write"`, which was the mode already in force. That cost one wasted call before it asked for `danger-full-access` (#58). The model's reasoning at #51 shows the tool text left it unsure ("Try workspace-write first (it's narrower)").
3. **The tool-result prune cut at ~5.2k chars.** Results longer than that are shadowed by `compaction/prune` and replaced with a ~5.2k truncation: c04a7785 #197→#200 (9026→5221 chars), fc4af0e7 #28→#35, and 94ba0730 eight times (for example #56→#59, 37519→5220 chars). The agent handled this correctly twice by re-reading in ranges. In 94ba0730 it caused 5 separate reads of plan.md.
4. **Rule 3 is stale.** dsh now injects `Time sampled while preparing turn N, step 1: 2026-12-01T…` into every turn (a5a74cec #12, c04a7785 #12, fc4af0e7 #13). Rule 3 still says "dsh does not give you the date".
5. **`scratch/` is not gitignored in es-reasoning-finetune** (`git check-ignore scratch/` exit 1). It now holds a cloned repo with its own `.git` (`scratch/MGSM-Rev2`) and pilot files. Today only explicit-path `git add` kept them out of commits.
6. Minor: the system message includes the dsh-developer paragraph about `apps/web` and `dev:web`, which has nothing to do with Juan's tasks.

### (2) Model limits

1. **Retyped "pasted" output.** c04a7785 #165 and #245: the `git show --stat` lines in the report have different `+` bar widths from the tool output (#139, #162, #242), and the Author/Date lines are missing. fc4af0e7 #206: `ls` lines with collapsed spaces (tool output #22 has `-rw-rw-r--  1`, the report has `-rw-rw-r-- 1`).
2. **Abbreviated output presented as complete.** fc4af0e7 #206: "`'options': [...]`" and "`relajada ...`", followed by "(The first items print in full above)". The tool result #145 was only 1932 chars and was not pruned, so the shortening was the model's own choice. In the same reply, "`... (HF fallback removed)`" sits inside a block presented as grep output.
3. **Invented explanation.** fc4af0e7 #206: "the `.lock` file is what the sandbox saw as 'read-only'". Tool result #187 lists the `.gguf`, `CACHEDIR.TAG`, `.lock` and `.metadata` files under `~/models/Ministral-3-3B…` as the denied paths. The HF `.lock` file was never touched.
4. **Rule 11 judged "not applicable".** c04a7785 #67: after `KeyError: 0` the model reasoned "the task didn't state an expected output … I'll proceed", and adapted to the bare ids at #121 without stopping. The adaptation was right and disclosed, but this is how rule 11 gets bypassed.
5. Long deliberation on an ambiguous spec: c04a7785 #88, over the index-convention wording (see 3.2). In 94ba0730 the model ran repo-wide greps that matched raw JSONL and venv files (#49, #66: 7k–50k chars).

### (3) My task prompts

1. **Data-type assertions that were wrong.** c04a7785 turn 1 step 3 prescribed `print(len(d), d[0])` on `mgsm250.json`, which is a dict (`set, title, items`, #64), and step 4 said "id like mgsm219" while the map holds bare numbers (#85, #118). The turn-2 prompt fixed both.
2. **Ambiguous index wording.** "id N -> TSV line N (0-based) and id N -> TSV line N-1 (1-based)" produced one step of 2429 output tokens of deliberation (#88, `usage.outputTokens`) before the data settled it.
3. **"Ask once"** (v8 prompt) is impossible with per-command escalation, so the agent and the prompt disagreed four times.
4. **The plan.md prompt assumed M0–M5 were in plan.md.** NEXT.md says the factorial M0–M5 design is still pending, and step 1 returned no output (94ba0730 #21). The step-3 loop `for f in $(ls data/*train* …)` word-splits the listing of the `data/train/` directory (#29: `data/train:: No such file or directory`).
5. **"Paste every command's full output"** for commands that print whole JSON items and 30-line greps (fc4af0e7) invites abbreviation. The model followed rule 15's "path + line range" option nowhere today.
6. a5a74cec step 3 expected strata `Q1 44 … Q4 43` from `cut -d, -f4 … | sort | uniq -c`, which also counts the header (`1 stratum`). This is harmless; the model explained it.

## Fixes (causes 1 and 3 only, by impact)

1. **Give es-audit a session write root instead of per-command `danger-full-access`.** Add `/home/jkzero/es-audit` to the preset's additional writable directories; sessions already list `/home/jkzero/.docker/buildx` there, so check the exact config key. Only the push would then need an escalation, and 31 of today's 58 approvals would disappear. Drop "ask once" from prompts.
2. **Change the paste instruction.** Replace "paste full output" with "save each step's output to `scratch/<step>.txt`; paste in full only outputs under ~40 lines; for longer ones give `wc -l`, the path and the exact `sed -n` ranges you read". Every reconstruction today was in a long paste.
3. **Probe before asserting data types.** Make step 1 of each task print the actual type, keys and first record of every input, with an explicit expected line and "STOP if different". Then state facts like "dict with items" or "bare ids" only after they are seen. This gives rule 11 a concrete expectation to compare against.
4. **Fix the bash tool's escalation hint.** It should never offer the mode that is already in force, and when one wider mode exists it should name it ("retry with danger-full-access"). Before patching, check whether the hint comes from the dsh sandbox or from our preset text.
5. **Reword rule 3; do not add a new rule.** New wording: "dsh injects 'Time sampled … ' each turn; use it; run `date` only if it is missing." Also add `scratch/` to es-reasoning-finetune's `.gitignore`.
