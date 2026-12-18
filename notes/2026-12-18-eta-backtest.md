# ETA backtest — 2026-12-18

Goal: better duration estimates for tablero, measured on past DSH turns.
Data: scratch/task_times.csv (tools/task_times.py), one row per turn that
starts with a user prompt. 982 kept; excluded: 5 no user prompt, 1 no end,
43 aborted, 208 under 3 steps.

## Rule (fixed before running; do not tune after seeing results)

Target: `active_s` (wall minus approval/ask_user_question waits, overlaps
counted once). History: for each turn, only turns with `end_ts < start_ts`
(ended strictly before it started). No future data anywhere, including the
TF-IDF idf (computed per query from the candidate pool + query only).

Prediction at turn start, all methods:

- **M0 — current tablero method, unchanged.** Reuses
  `tablero.estimate.similar/stats/calibration` as-is. Turn mapped to a task:
  `source="dsh"` (constant), `repo=cwd`, `read_only=False` (the dsh-tablero
  plugin always posts false), `steps_total` = the prompt-parsed STEP k/N or
  [~N min] count (column `steps_total_parsed`). Prompt with [~N min] budgets:
  prediction = sum(budgets) * calibration(history); else similar() ladder ->
  p50 of history durations. Level "none" -> no prediction. History durations
  are `active_s` (the target), not wall: tablero today uses wall, but this
  backtest scores active_s for every method.
- **M1 — median of the last 30 turns with the same model.** If fewer than 5
  earlier turns share the model, use all models (last 30 of all earlier
  turns). No earlier turns -> no prediction.
- **M2 — 7 most similar prompts, same model.** Pool = earlier turns of the
  same model (same <5 fallback as M1). TF-IDF cosine over words
  (`[a-z0-9_]+`, lowercased; code fences included, no special handling).
  idf(t) = ln((1+N)/(1+df(t))) + 1 over pool+query, per query. Take the top
  7 by similarity (ties: earlier first). Prediction = weighted median of the
  7 active_s (weights = similarity; cumulative weight first reaching >= 50%).
  Range = p20..p80 of the 7 active_s with `tablero.estimate.percentile`.
  Fewer than 7 candidates -> use all available (>=1); none -> no prediction.
- **M3 — M2 plus bonuses in the similarity.**
  sim3 = cos + 0.25*(same cwd) + 0.25*(same read-only class), where
  read-only class = `read_only` column (sandbox mode at turn start).
  Everything else as M2.

Evaluation (all sets restricted to rows with model
`qwen4-35b-a3b-nvfp4`, actual active_s > 0):

- Primary set for method X: turns where pred_M1 >= 600 s OR pred_X >= 600 s.
- Also report: all such turns (any predicted time), and for M2/M3 how often
  p20 <= actual <= p80 (target about 60%).
- Metric: median of |log(pred / actual)|. Lower is better.
- For each compared pair (M0, X), medians are over the turns of the set where
  both M0 and X predicted (same turns for both).
- Winner: X in {M1, M2, M3} with the lowest primary-set median error.
- Adopt the winner only if its error is at least 20% lower than M0's on BOTH
  the primary set and the all-turns set (err_X <= 0.8 * err_M0).
- No methods added, no numbers tuned after seeing results.

## Results

Run: `python3 tools/backtest_turn_times.py` (2026-12-18). 982 rows, 539 judged
(qwen4-35b-a3b-nvfp4, active_s > 0). Metric: median |log(pred/actual)|, lower
is better. "primary" = turns where pred_M1 >= 600 s or pred_X >= 600 s.

| method | n scored | err all | err primary | n primary | p20-p80 coverage |
|--------|---------|---------|-------------|-----------|------------------|
| M0 current | 539 | 0.883 | 0.723 | 25 | - |
| M1 same-model median | 539 | 1.045 | - | 0 | - |
| M2 7-NN TF-IDF | 537 | 0.744 | 0.602 | 14 | 0.47 |
| M3 M2 + cwd/ro bonus | 539 | 0.798 | 0.943 | 13 | 0.46 |

Paired vs M0 on the same turns (both predicted):

| X | all n | M0 all | X all | primary n | M0 prim | X prim |
|---|-------|--------|-------|-----------|---------|--------|
| M1 | 539 | 0.883 | 1.045 | 0 | - | - |
| M2 | 537 | 0.883 | 0.744 | 14 | 1.844 | 0.602 |
| M3 | 539 | 0.883 | 0.798 | 13 | 1.433 | 0.943 |

Diagnostics: qwen4 turns with pred_M1 >= 600 s: 0 (the same-model median never
reaches the long-task threshold). pred/actual ratio p25/med/p75: M0 0.50/1.22/
2.92, M2 0.59/1.19/2.55.

Sanity check: tablero's own live dsh history reports median |log| 0.994
(n=568); the backtest M0 gives 0.883 on qwen4 turns — same ballpark, so the
M0 reproduction is faithful.

## Verdict

Winner by primary-set median: **M2** (0.602). M1 is worse than M0 everywhere
and never predicts a long task; M3's cwd/read-only bonus hurts the primary set.

Adoption bar (err <= 0.8 * M0 on BOTH sets), paired same turns:
- primary: 0.602 <= 0.8 * 1.844 = 1.475 → PASS (M2 is 67% better on long tasks)
- all turns: 0.744 <= 0.8 * 0.883 = 0.706 → FAIL (M2 is only 15.7% better)

**Not adopted.** M2 wins clearly on the long-task set but misses the pre-
registered 20% bar on the all-turns set, so per the fixed rule we keep M0.
Caveats: the primary set is small (n=14) and noisy; p20-p80 coverage is 0.47,
under the ~60% target, because 7 neighbours under-sample the spread. M2 is the
right direction for long tasks if the bar is ever revisited; nothing is tuned
after seeing these numbers.