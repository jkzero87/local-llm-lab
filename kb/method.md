# How to measure without fooling ourselves

Rules learned from real mistakes. Each one cost hours at least once.

## What to measure

- **Time-to-correct-answer on real tasks, not t/s.** In dsh sessions the clock goes into steps (tool calls): the heaviest session had 45 tool calls; reasoning blocks are short (median ~400 tokens, max seen 2288). The same three tasks on the same model took 5, 4 and 2 tool calls in three runs. A single-session wall-clock A/B measures the model's step policy, not the config.
- **Use real pending work as the test.** Synthetic suites saturate: the old 6-task eval gave 6/6 while daily use failed ("it's slow, thinks too much, fails at many things"). A saturated test can only show that the new thing is slower, never that it is smarter.
- **Separate prefill from generation.** Read `prompt eval` and `eval time` from the llama-server log (or `timings` in the response). Tiny prompts give fake prefill numbers (fixed per-request cost).
- **Count events before aggregating.** Expected events = tool calls + 1. A `tail` of arbitrary length once showed 3 of 8 events and produced a fake +14%.

## Certifying a config

1. **Loading is not certifying.** Certify = survives a real long prompt (the ~17.5k-token marker) **twice, in two separate launches**. A config that works once and fails once is not certified.
2. **The benchmark prompt does not certify the real workload.** A config that survived 3 runs of a 26-token prompt died with CUDA OOM on the first real harness request.
3. **Wait for the driver to free VRAM before relaunching:**
   `until [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits)" -lt 500 ]; do sleep 3; done`
   Relaunching after a fixed `sleep 8` produced fake OOMs.
4. **One log file per config.** Reusing a log name erased the argv of the run that failed.
5. **Verify the real argv of a running server:** `ss -tlnp | grep 8092` → PID → `tr '\0' '\n' < /proc/<PID>/cmdline` (one argument per line shows whether a flag with spaces arrived as one string).
6. **A JSON reply without `timings` means "still loading"**, not failure (slow with `--no-mmap`).

## Traps in speculative decoding measurements

- **Contamination:** same prompt repeated at temp 0 → acceptance 128/128 and ~123 t/s because it copies its previous answer. Vary the prompt every run. Contamination is gradual (0.13 → 0.19 → 0.44 within a batch of similar prompts).
- **But copying a file that is in context is real output**, not contamination (MTP 0.93 acceptance on the marker was legitimate).
- **One shot is not a null result.** ngram-mod looked like "noise" on one marker run and turned out to be a 40% prefill regression in a real multi-task session. "Insufficient data" ≠ "no effect".
- **Drafter on CPU says nothing about the drafter itself** — rejected drafts cost a CPU forward pass.

## Traps in reading results

- **dsh lies in the label:** "Output token limit reached" was context exhaustion (`truncated = 1` in the llama-server log). Diagnose cuts from the server log.
- **An agent's explanation of its own failure is not evidence.** The model invented a date, then "quoted" a context line that did not exist. Verify against the session log, never against its story.
- **An agent's narration of what it did is not evidence either.** Judge by tool calls in the trajectory. A duplicated turn once deleted files and then blamed "an external process".
- **A counter that finds more errors than calls is broken.** Use the log's `isError` field, not substring matches on "error".
- **Don't renumber and then conclude.** `sed -n '575,595p' | cat -n` gives offsets, not line numbers; check with `awk 'NR==578'`.
- **zsh aborts globs with no match** (`zsh: no matches found`) — that is not proof a file doesn't exist. Use `find`.

## Decision rules

- **Pre-register what is measured and the decision rule before seeing numbers**; decide with the full balance (gains and costs) on the table. Fixed thresholds are references, not laws — and a threshold on the wrong variable (t/s instead of steps) is worse than none.
- **Empirical over theoretical:** probe the limit and step back on failure; "fails" includes "runs but is uselessly slow".
- **Design for the class of failure, not the single case.**
- **Clean up:** models and backups that are no longer used are deleted; the measurements stay here.

## Noise levels measured

- Within one server session: ~1.1% dispersion in t/s.
- Between server restarts: ~8–10% → use 3 runs and the median when comparing across restarts.
- With 9 tasks per model, only differences of ≥3 tasks mean anything.
