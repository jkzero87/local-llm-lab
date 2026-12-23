# Rules ledger

Rule of change: a rule enters a model profile only after a failure seen in a real session of that model (session id + date). It leaves when a real session shows it hurts. BASE holds only facts about this machine and how Juan works. Prefer a mechanical fix (plugin, launcher flag, script) over a rule; when a mechanical fix exists, the rule goes.

Layers: BASE = `~/.dsh/AGENTS.md` (every model). INKLING = desktop suffix of preset "Standard Light · Inkling" (`standard-light`). 27B = desktop suffix of preset "Standard Light · 27B" (`standard-light-27b`). QWEN4 = desktop suffix of preset "Standard Light · Qwen4" (`standard-light-qwen4`, since 2026-12-04). All three presets live in `plugins/dsh-preset-standard-light/cordis.patch.yml`. REPO = `~/es-reasoning-finetune/AGENTS.md`. Origins marked "not recorded" predate this ledger: the commit or backup that introduced the rule does not name the session.

## Active

| id | layer | text | origin | status |
|---|---|---|---|---|
| B2 | BASE | Never git push, never git commit -a/-am, never delete files the task does not name. | preset rule 20 (7474a37, 2026-12-01, Inkling); es-reasoning-finetune rule 4 | active |
| B3 | BASE | Each turn includes a time-context message with today's date and time zone (America/Bogota); use its year in search queries and when judging what is "current"; never assume the year from training data. | preset rule 15 (7474a37, 2026-12-01, Inkling); rewritten 2026-12-07 | active |
| B4 | BASE | /tmp is private per call; temporary files go to scratch/ in the workspace. | global rules 15 and 18 (audit 2026-11-26) | active |
| B5 | BASE | Long-lived processes use run_in_background; nohup or & does not survive. | global rule 14 (pre-2026-12-01) | active |
| B6 | BASE | Out-of-workspace or network commands: no pipes, redirect to a workspace file so sandbox denials show. | global rule 16 (pre-2026-12-01) | active |
| B7 | BASE | systemctl --user does not work in the sandbox; use journalctl --user -u <unit>. | global rule 12 (pre-2026-12-01) | active |
| B8 | BASE | Past sessions are searchable with library_search / library_open; search first when continuing work. | global AGENTS.md library paragraph (pre-2026-12-01) | active |
| B9 | BASE | The project AGENTS.md is injected at session start; its rules win for that project. | preset rule 15 (2e57b3a, 2026-12-01, Inkling) | active |
| B10 | BASE | Do only what the task asks, change only named files, no cleanup or whole-file sed -i; commit explicit paths, show git show --stat HEAD. | preset rule 20 (7474a37, 2026-12-01, Inkling) | active |
| B11 | BASE | Output or count differs from expected: STOP and report command, expected, actual; never adapt the expected value. | preset rule 21 (7474a37, 2026-12-01, Inkling); es-reasoning-finetune rule 6 | active |
| B12 | BASE | Every number comes from a command shown next to it; no mental arithmetic or rounding. | es-reasoning-finetune rule 5; preset Aritmética rule (c8d6b3d, 2026-10-19) | active |
| B13 | BASE | World facts: look them up, cite only opened URLs, mark the rest (sin verificar). | global rules 1, 2, 23 (pre-2026-12-01) | active |
| B14 | BASE | Large files/outputs: grep, sed -n, head, tail; never more than ~200 lines into the conversation. | global rules 3, 17, 22 (pre-2026-12-01) | active |
| B15 | BASE | User sees only the final reply: copy shown output exactly or give path + lines; never claim it was shown; cut tool results are re-run, never rebuilt (NOT SEEN). | preset rules 16, 17 (7474a37, 2026-12-01, Inkling) | active |
| B16 | BASE | Report with the task's step numbers, one line per step with proof; never mark prepared or verified work as done. | preset rule 18 (7474a37, 2026-12-01, Inkling); es-reasoning-finetune "Cómo informar" | active |
| B17 | BASE | Before each step of a numbered task, print `STEP k/N` (the tablero monitor reads it for progress). | tablero build (2026-12-02, Inkling via manos) | active |
| B18 | BASE | A test given by the task is fixed by changing the code, never the test, unless the task says the test is yours to write. | tablero build (2026-12-02, Inkling via manos) | active |
| IF1 | INKLING | MACHINE FACT: never stop, restart or reconfigure your own server (Basalt :8093); never run chao, manifiestate* or benchmark scripts. | B1 split per model (2026-12-04) | active |
| I1 | INKLING | Before trusting a count or search over a log, check whether your own commands or the task text can match; filter to the record type before counting. | preset rule 19 (7474a37, 2026-12-01, Inkling, self-matching count); session id not recorded | active |
| WF1 | 27B | MACHINE FACT: never stop, restart or reconfigure your own server (llama-server :8092); never run chao, manifiestate* or benchmark scripts. | B1 split per model (2026-12-04) | active |
| W1 | 27B | Answers from web_search/web_fetch: every number, date, name from tool output; own knowledge marked (sin fuente); say what was not covered. | a93bfac (2026-10-13); failure not recorded | active |
| W2 | 27B | Do not use tools or write files the task excluded; if allowed tools cannot do it, stop and say so. | 5f3af68 (2026-10-13); failure not recorded | active |
| A1 | 27B | Aritmética: every computed figure via a tool with the command shown; same units before operating. | c8d6b3d, 3e7f422 (2026-10-19); failure not recorded | active |
| V1-V14 | 27B | VERIFICAR ANTES DE CONCLUIR checklist (units, user facts win, absence is not proof, log context, final-state review, goal-driven advice, sourced data, suspect own method, cross-check, Wayland modes, binary formats by spec, 10-minute stall, stop by name, step-by-step closing). | d8902f9 (2026-11-30, live since 2026-10-20); failures not recorded | active |
| G1 | 27B | Search before asserting current facts. | global rule 1 (pre-2026-12-01) | active |
| G2 | 27B | Cite only URLs seen this session; never guess a URL. | global rule 2 (pre-2026-12-01) | active |
| G2b | 27B | Open pages only when needed; web_fetch with a query; lists come from fetched pages. | global rule 2b (pre-2026-12-01) | active |
| G3 | 27B | Never bulk-read (>~200 lines or ~1 MB). | global rule 3 (pre-2026-12-01) | active |
| G4 | 27B | Scan with scripts over more than three files; print aggregates. | global rule 4 (pre-2026-12-01) | active |
| G5 | 27B | Cap every unpredictable output with head/tail. | global rule 5 (pre-2026-12-01) | active |
| G6 | 27B | Recheck own files with ls -l, grep -n, sed -n ranges. | global rule 6 (pre-2026-12-01) | active |
| G7 | 27B | Plan in five lines or ask to split. | global rule 7 (pre-2026-12-01) | active |
| G8 | 27B | Persist deliverable parts to files as they are done. | global rule 8 (pre-2026-12-01) | active |
| G9 | 27B | Keep the todo_write list true; rebuild after a checkpoint. | global rule 9 (pre-2026-12-01) | active |
| G10 | 27B | When corrected, re-audit the whole answer. | global rule 10 (pre-2026-12-01) | active |
| G20 | 27B | "hipótesis sin verificar" in a task: verify with data first and report. | global rule 20 (audit 2026-11-26) | active |
| G21 | 27B | Long command output to a scratch/ file, then tail/grep/wc. | global rule 21 (pre-2026-12-01) | active |
| G22 | 27B | Read big files in ranges after grep -n. | global rule 22 (pre-2026-12-01) | active |
| G23 | 27B | Look up uncertain facts with tools; this model is weaker at recall. | global rule 23 (pre-2026-12-01) | active |
| QF1 | QWEN4 | MACHINE FACT: never stop, restart or reconfigure your own server (Basalt :8094, launched by manifiestate_qwen4, stopped by chao); never run chao, manifiestate* or benchmark scripts. | Qwen4 profile created 2026-12-04 with no behavioural rules (facts only): no Qwen4 failure seen yet | active |
| R1 | REPO | Solo CPU: no GPU and nothing that uses it. | es-reasoning-finetune AGENTS.md rule 1 | active |
| R2 | REPO | Never start or stop servers; never kill processes. | es-reasoning-finetune AGENTS.md rule 2 | active |
| R3 | REPO | results/plan.md is append-only for given amendment text; no edits to generated files; no deletes without exact paths. | es-reasoning-finetune AGENTS.md rule 7 | active |
| R4 | REPO | Do not invent conclusion text; scripts write it. | es-reasoning-finetune AGENTS.md rule 8 | active |

## Archived

| id | layer | text | origin | status |
|---|---|---|---|---|
| P15-P18, P20, P21 | desktop prompt (all models) | Preset rules 15-18, 20, 21 of 2026-12-01 (date and AGENTS.md at start, paste for real, no reconstruction, step numbers, write scope, STOP). | 7474a37, 2e57b3a (2026-12-01, Inkling) | archived 2026-12-01: moved to BASE (B2, B3, B9, B10, B11, B15, B16) |
| P19 | desktop prompt (all models) | Self-matching count check. | 7474a37 (2026-12-01, Inkling) | archived 2026-12-01: moved to INKLING I1 |
| OG11b | global | Stay inside the workspace; no links, installs or writes outside it. | global rule 11b (pre-2026-12-01) | archived 2026-12-01: not carried into BASE or 27B |
| OG13 | global | The serving model is Inkling 2 Mini on Basalt :8093, 131072 context; :8092 is the backup. | global rule 13 (pre-2026-12-01) | archived 2026-12-01: model-specific fact, not in BASE |
| OG19 | global | PR body: use gh api PATCH, not gh pr edit --body. | global rule 19 (audit 2026-11-26) | archived 2026-12-01: not carried into BASE or 27B |
| OR3-OR6, OR9, ORinf | REPO | es-reasoning-finetune rules 3 (ports), 4 (push), 5 (numbers), 6 (STOP), 9 (tasks from Juan) and "Cómo informar". | es-reasoning-finetune AGENTS.md before 2026-12-01 | archived 2026-12-01: covered by BASE (B1, B2, B12, B11, B10, B16) |
| B1 | BASE | Never stop, restart or reconfigure the serving model server (:8093 Basalt, :8092 llama-server); never run chao, manifiestate* or benchmark scripts. | global AGENTS.md rule 11 (pre-2026-12-01); failure not recorded | archived 2026-12-04: model-specific server fact, moved out of BASE into per-model MACHINE FACTs IF1 (:8093), WF1 (:8092), QF1 (:8094). Reason: Qwen4 is now the dsh default on :8094, and a BASE line naming 8093/8092 gave it the wrong server; BASE keeps only facts true for every model. Text kept as in BASE rule 1, only the server named per model. |
| B2-fix | BASE | Rule 2 changed 2026-12-01: "never push" -> "never push unless the task explicitly asks for it". | conflict found while publishing es-audit (2026-12-01, Inkling) | active |
2026-12-07: rule 3 rewritten — dsh desktop injects time-context each turn; old text contradicted it.
2026-12-10: base AGENTS.md — added "Answers" block (5 lines). Reason: 13 of 15 recent answers had lines over 400 chars, bold pseudo-headings and repeated inline URLs (scratch/format-diag/table.txt).
2026-12-10: base AGENTS.md — rule 16 and "Answers" block replaced to require a document structure (purpose, introduction, body by importance, closing, visual spacing) and no text between tool calls except STEP markers. Reason: agent answers read as a collage of fragments (Juans review of the biblioteca diagnosis).
2026-12-10: base AGENTS.md — rule 16 and "Answers" tightened: bare STEP markers, one language, max 2 numbers per sentence, short proof column. Reason: in the first 4 answers under the new rules the agent still narrated after STEP markers, mixed Spanish and English, and packed 5–6 numbers per bullet.
2026-12-10: answer_lint (tools/answer_lint.py + tools/test_answer_lint.py) checks final answers against sources R1-R5 documented in docs/answer-reference.md; validation vs Juan's verdicts: chaotic b54e6c08 fails 4/5 sources (R1,R2,R3,R5), improved 9ed03af0 fails 3/5 (R1,R3,R5); before PASS rates R1 0% R2 70% R3 40% R4 60% R5 0% (n=10), after R1 20% R2 100% R3 20% R4 100% R5 0% (n=5). Same day base AGENTS.md — rule 15 rewritten (Juan sees only the final reply; never write "shown above"/"see above" about output not in it) and "- Clear, concise, simple (R1)" line added to the Answers block.
2026-12-10: presentation norms (rules/presentation-norms.md: sources N1-N5 copied + 10-question visual checklist) + visual self-review loop (tools/render_answer.py: markdown -> dsh-style PNG, google-chrome headless, python-markdown, splits above 2000 px); validation vs Juan's verdicts: chaotic b54e6c08 = 9/10 "no" vs improved 9ed03af0 = 2/10 "no" (loop valid); lint_report v1 = 6/10 "no" -> v2 = 0/10 "no" after fixes; same day one line added to ~/.dsh/AGENTS.md Answers block (backup AGENTS.md.bak-20261210e).
2026-12-10: fixed Report template (OBJETIVO/ALCANCE/RESULTADOS/CONCLUSIONES/SIGUIENTES PASOS) learned from a good example; checklist polarity fixed; v2 judged bad by Juan.
2026-12-10, Report template rewritten as real markdown (title, header table, ## section headings) after v3 rendered with merged lines.
2026-12-10, rule 16 now points to the Report template; step table moved to the APPENDIX (it was printed before the report because rule 16 and the template disagreed).
2026-12-10, fast by default: the Report template + render loop only apply when Juan's message contains "#informe" (~/.dsh/AGENTS.md rule 16 + Answers line; backup AGENTS.md.bak-20261210-fast); biblioteca MCP server + cue moved from the global desktop layer into a new preset completo-qwen4, so the default standard-light-qwen4 has neither (backups cordis.patch.yml.bak-20261210-fast, package.json.bak-20261210-fast); the tree auto-update at biblioteca server start is opt-in via BIBLIOTECA_ARBOL_AUTOUPDATE=1 (~/biblioteca branch fast-start). Details in rules/TOGGLES.md.
2026-12-23: BASE rewritten from an audit of 112 Rustia sessions (12,235 tool calls; dsh-rs scratch/rule_audit). Now versioned in rules/BASE.md; ~/.dsh/AGENTS.md is a copy of it. Evidence: 174 of 2,028 edits refused (60 not read, 52 changed since read, 57 old_string not found, 5 ambiguous): the old rule 13 said sed/head/tail while the engine only counts the read tool, now rules 9-10. Up to 83 cargo test calls in one turn: rule 13. git stash in 7 sessions and checkout in 7: rule 3. Three unfinished tasks on 2026-12-23 were taken as done because the failure was at the end of a long reply: NOT DONE first line. Rule 1 is back in BASE without a port, because Rustia does not load the per-model profiles (IF1, WF1, QF1); no failure seen. The B numbers above refer to the BASE before this date.
