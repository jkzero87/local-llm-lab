# Reasoning effort / thinking

**In plain words:** "effort" is how much the model thinks before answering. But each model's chat template decides what the word means. Never copy an effort setting from one model to another.

## What each template really does (read from the GGUF)

| Model | Accepted values | Default if unset | What "medium" does | Thinking off |
|---|---|---|---|---|
| Qwen3.8-27B | xhigh, medium, low (`high`→xhigh; others raise) | **xhigh** | **injects nothing** (xhigh/low inject text instructions) | `enable_thinking:false` |
| Qwen3.8-Flash-Next | same as 27B | xhigh | nothing | `enable_thinking:false` (docs wrongly say it always thinks) |
| Qwen3.6-35B-A3B | **ignores the field entirely** | — | — | `enable_thinking:false` only |
| Inkling 2 Mini | none 0.0, minimal 0.1, low 0.2, medium 0.7, high 0.9, xhigh/max 0.99, or any number 0.0–0.99 | **0.9** | injects "Thinking effort level: 0.7" | `none` |

## How to verify (cheap, no generation)

- `curl -s localhost:8092/apply-template -H "Authorization: Bearer $(cat ~/.config/llama/api_key)" -d '{"messages":[{"role":"user","content":"hi"}]}'` shows the rendered prompt (the servers run with `--api-key-file`; without the header the request gets 401). Compare between values.
- Send an invalid value (e.g. `"banana"`) in `chat_template_kwargs`: if the template raises, it reads the field; if accepted silently, it ignores it.
- Read the template from a file without loading it: `GGUFReader` (llama.cpp `gguf-py`) → field `tokenizer.chat_template`, or `strings` on the GGUF.
- Two-leg check that a server flag is active: flag present in `/proc/<PID>/cmdline` + `/apply-template` output.

## Measured effects

- 27B marker: thinking off → wrong (5), thinking on → right (6). Third-party benchmark on the 27B: medium 22 min vs xhigh 156 min for the same exam (accuracy not visible).
- **Lower effort is not automatically cheaper:** Flash-Next: the same real dsh task took 13.2–28.9 min (5,108–15,754 output tokens) across sessions, but no session's server effort was verified, so this is not evidence about `low` vs `medium` (lab README entry 10; the earlier "low 35 min / ~19.7k tokens" is superseded). Qwen's model card also warns lower effort can raise total agent time.
- In agent sessions, reasoning concentrates in the one step that decides the answer (63% of the clock in 2 of 6 steps).
- `--reasoning-budget N` with `--reasoning-budget-message`: **never fired** in this build — 4096 tokens generated with a 3000 budget; across ~24 real dsh sessions the largest reasoning block was 2288 tokens. Inert.
- Inkling vs 27B at "medium": Inkling wrote ~35% more tokens on coding tasks, because its medium (0.7) asks for thinking and the 27B's medium asks for nothing.

## Harness facts

- **The dsh effort selector is inert with llama.cpp** (it records the level but it never reaches the template). The server flag `--reasoning-effort` governs. With Strata it did reach the template.
- dsh's adapter never sends `chat_template_kwargs`, and does not return `reasoning_content` → `preserve_thinking` is unreachable from dsh. Candidate plugin.
