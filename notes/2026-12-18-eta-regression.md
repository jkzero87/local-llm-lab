# ETA model — build and regression notes (2026-12-18)

A tool that guesses how many minutes a task will take, from how big it is:
lines of code written, files read, commands run, builds, tests, web calls,
and the kind of task. It learns from past sessions in
`~/.local/share/deepseek-harness/sessions/`. The planner's own estimates are
parsed from prompts and compared against the model, so we can see whether the
planner is biased.

Everything lives in `tools/eta.py`. Data lives in `data/` (rows, model,
fingerprints). `tools/task_times.py` is reused for parsing session logs; it
was not modified.

## How to run

```
python3 tools/eta.py update     # parse new sessions, refit, evaluate
python3 tools/eta.py predict --kind write-code --code-lines 500
python3 tools/eta.py score      # planner estimates vs the model
python3 -m pytest tools/test_eta.py -q   # 6 tests (system python3)
```

`update` fingerprints every session file (mtime + size) and re-parses only
new or changed ones. Two updates in a row give a byte-identical
`data/eta_model.json` (checked with md5). First full run: 944 files, 984
rows, 8.3 s. Second run: 0.06 s.

## Data

944 session files gave 984 task rows (task_times.csv had 982; two more
sessions finished after that snapshot was taken). A row is one turn: prompt,
at least 3 steps, ended without abort. Fitting uses rows with active time
(wall time minus waits for user input) greater than 0.

| kind | rows |
|---|---|
| analysis | 304 |
| write-code | 236 |
| other | 169 |
| fix-code | 127 |
| research | 81 |
| docs | 50 |
| build-install | 17 |

Kind comes from fixed rules, applied in order (no learning, so the labels do
not drift between runs): build-install (builds + at least 2 tests, little
writing), research (2+ web calls, nothing written), docs (30+ doc lines, at
least twice the code), analysis (10 or fewer lines written, 5+ commands),
write-code (80+ code lines and at least as much code as docs), fix-code
(1–79 lines written), other.

Only tasks run by `qwen4-35b-a3b-nvfp4` are judged (541 of the walk-forward
rows). Other models get a speed factor: Qwen3.8-27B gguf 3.0 (clamped),
Inkling-2-Mini gguf 1.54, inkling-2-mini-basalt 1.35, qwen4 1.0.

## The two models

Model A is additive: minutes = base(kind) + price per 100 code lines +
price per 1000 read lines + price per build + price per command + price per
file touched. Fit minimizes weighted squared log error, coefficients kept
non-negative, tasks weighted by recency (half-life 60 tasks).

| term | price (min) |
|---|---|
| base analysis | 0.00 |
| base fix-code | 0.04 |
| base other | 0.17 |
| base research | 0.38 |
| base write-code | 0.60 |
| base build-install | 1.01 |
| base docs | 1.65 |
| per 100 code lines | 0.257 |
| per 1000 read lines | 0.261 |
| per build | 0.00 (clipped) |
| per command | 0.121 |
| per file touched | 0.039 |

Model B is multiplicative: log minutes = intercept + kind offset +
coefficients × log1p(size) for all 9 size columns. Ridge λ=1, weighted.
The commands coefficient is the biggest (0.80); web calls 0.36, searches
0.17, code lines 0.074, read lines 0.083, tests −0.19.

Walk-forward picks the winner between A and B (within 5% counts as a tie
for A). This run: **B**, errA=1.648 vs errB=1.559.

## Walk-forward evaluation

Rows in time order. First 100 warm the models. After that, for every judged
task we predict before seeing its actual time, six ways: baseline (median of
last 30 judged), kind-only (median of last 30 of that kind), A and B with
the real sizes, and A and B with no sizes (kind median sizes). Error is
exp(median |log(pred/actual)|), so 1.5 means "typically off by half again".

| method | all judged | predicted ≥10 min |
|---|---|---|
| baseline | 2.85 | – |
| kind-only | 1.97 | – |
| A with sizes | 1.65 | 1.46 (n=55) |
| B with sizes | **1.56** | 1.51 (n=55) |
| A, no sizes | 2.07 | 2.81 (n=16) |
| B, no sizes | 1.98 | 2.44 (n=13) |

Sizes help (with sizes ≈ 1.56–1.65, without ≈ 1.98–2.07). The running
q20–q80 band of earlier ratios covers 56% of judged tasks for both B
variants (n=531); a q20–q80 band should cover about 60%, so the bands are
roughly honest.

## Does the error fall with data?

Blocks of 50 judged tasks, B with sizes:

| block | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| err | 1.43 | 1.54 | 1.50 | 1.65 | 1.43 | 1.43 | 1.60 | 1.59 | 1.72 | 1.99 | 1.40 |

No: the error does not fall as data grows. It drifts between 1.4 and 2.0
with no trend. More history has not made the estimate better yet.

## Typical minutes (the safe view)

Actual minutes by kind and size bucket (written = code + doc lines). Use
this table for planning; the model point estimates are noisier.

| kind | small (≤50) | medium (≤300) | large (>300) |
|---|---|---|---|
| write-code | – | 4.3 (n=115) | 9.5 (n=121) |
| fix-code | 1.5 (n=97) | 2.8 (n=30) | – |
| docs | 3.7 (n=15) | 6.2 (n=33) | 41.9 (n=2) |
| analysis | 1.4 (n=304) | – | – |
| research | 0.9 (n=81) | – | – |
| build-install | 2.7 (n=17) | – | – |
| other | 0.4 (n=164) | 2.6 (n=5) | – |

Values are medians; p25/p75 are in `data/eta_model.json`.

## predict examples

```
predict --kind write-code --code-lines 500
  -> low 4.2 | typical 6.7 | high 9.6 min   (other sizes: kind medians)
predict --kind write-code --code-lines 500 --read-lines 2000 --files 4 --commands 40 --builds 1
  -> low 6.0 | typical 9.6 | high 13.7 min
predict --kind research
  -> low 0.2 | typical 0.3 | high 0.6 min   (skewed low, see limitations)
```

## score

Only 1 row so far carries a planner estimate: this task itself (still
running, so its actual time is partial). The comparison is meaningless at
n=1. The current prompt format ("Planner estimate: X–Y min, N lines") will
accumulate rows; then `score` reports planner bias in minutes and lines
against the model's error.

## Limitations

- Typical error is 1.5–1.6×. Size alone does not predict time well; treat
  predictions as order-of-magnitude hints.
- research and analysis come out low (0.3 min vs 0.9 median for research):
  they have few size signals, and the commands coefficient dominates scale.
  Use the typical table for these kinds.
- build-install has only 17 rows; its numbers are thin.
- Model A's per-build price clipped to 0 (non-negative constraint).
- The negative tests coefficient in B (−0.19) is likely collinearity noise,
  not a real effect.

## Tests

`tools/test_eta.py`, 6 tests, all pass: kind rules on fixtures, heredoc /
apply_patch / shell parsing, size extraction from tool calls, update twice
gives byte-identical output on a fake session, row content of a parsed fake
session, and recovery of known prices from made-up data within 15%.