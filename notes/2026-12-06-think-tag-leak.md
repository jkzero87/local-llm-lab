# 2026-12-06 — `</think>` reasoning leak on Qwen4 / Basalt

**Verdict: BASALT BUG.** Basalt ends the reasoning on the *text* `</think>`. When the model writes the tag as plain tokens (`</` `think` `>`) while it thinks, the rest of the thinking comes out as `content`.

Setup: production Basalt main 6c605ad4 on :8094 (already up, log ~/logs/qwen4_basalt_20261206_185444.log; not restarted or reconfigured). RTX 5060 Ti 16 GB.

## 1. Tokenizer (`POST /tokenize`, docs/configuration/sampling.md:30)
- `parse_special: true`: `</think>` → `[248069]`; `/detokenize [248069,248068]` → `</think><think>`.
- `parse_special: false` (text): `</think>` → `[510, 26003, 29]`; `"The tag </think> closes it."` → `[760, 4619, 672, 26003, 29, 32147, 424, 13]` (672 = ` </`); in a fence `[71093,198,510,26003,29,198,71093]`; ` }}</think>` → `[11003, 26003, 29]`.

## 2. Where Basalt ends reasoning
- `serve/models/qwen4.py:36` `Qwen4Parser(frontend.OutputParser)`, "reasoning ends at `</think>` only".
- `serve/frontend.py:1765` `i = self.buf.find(THINK_END)` with `THINK_END = "</think>"` (`:846`): a **text** search on decoded deltas (`feed(self, delta: str)`). No token id anywhere in the parser.
- The only guard is `_quoted_think_end` (`:1686-1718`): it counts the tag as quoted only when a quote sits right next to it. Prose, after a space, or inside a code fence → `return False` (`:1710`) → the thinking ends.

## 3. Real session session-e3783d97 (read-only, decompressed copy in scratchpad)
- Step 12: reasoning ends `...Lines 245-251:\n```\n# Adaptive mode: the next token may be `, content starts ` (no reasoning) or\n# ordinary reasoning content...`. The model was quoting serve/models/qwen4_encoding.py:245 (`may be </think> (no reasoning)`) inside a fence.
- Step 18: reasoning ends `(adaptive mode allows this — "the next token may be `, content starts ` (no reasoning)"). Then 414 tokens...`.
- No raw token ids for these: the session stream keeps only text blocks, and neither ~/logs/qwen4_basalt_*.log nor ~/.cache/basalt/*/engine.log logs token ids. The text pattern matches step 4.

## 4. Live repro (3 runs; reasoning_effort high, no temperature sent = pack default, as dsh does; logprobs + top_logprobs 1)
Prompt: explain in your reasoning how templates use `</think>`, write it ≥5 times (prose, code block, quotes). (The first 3 attempts had a broken request body, prompt_tokens 17, so they were discarded.)
| run | leak | token at the leak point |
|---|---|---|
| 1 | no (reasoning 464 tok, clean end; the tag appears only as text in content) | n/a |
| 2 | **yes**: reasoning ends `<think>{{ message['thinking'] }}`, content starts `\n{% endif %}`. ~4 K chars of thinking in content | last reasoning token `' }}</'` (11003) then `think>` = 26003+29: **plain text**. The model's own special `</think>` (single logprob entry, lp -0.73) comes at content token 933: `Let me draft the full response now.</think>### Reasoning` |
| 3 | **yes**: reasoning = 13 tokens `...use the tag `, content ` to end the thinking block...`: the whole thinking leaked | last reasoning token `' </'` (672) then 26003+29: **plain text** |

The ids are inferred from the logprob token strings: 248069 shows as one entry `</think>`, and no single token renders `think>` except 26003+29.

## 5. Verdict
BASALT BUG: a plain-text `</think>` closed the reasoning. Draft issue: scratch/think-tag-issue.md (not posted).

Repro script: kept in the session scratchpad only. The request body is in scratch/think-tag-issue.md.
