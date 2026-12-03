# Basalt generation speed variance (2026-12-03)

Question: why does Inkling 2 Mini on Basalt generate at ~90 tok/s some times and ~160 at others?

Data: 1627 requests from ~/logs/basalt_20261202_1435.log, basalt_20261202_1956.log, basalt_20261203_0958.log
(per-request "s1 done" lines; no per-request timestamps). Launch: --parallel 1, --spec 8 (DSpark drafter).
Analysis rows: tg_n >= 50 (n=1496). Raw rows: scratch/basalt_requests.csv (not committed).

| factor | Spearman rho vs tg_rate | median tg/s, worst -> best bucket |
|---|---|---|
| draft acceptance (acc) | 0.49 | 98.6 (50-69%) -> 134.5 (>=95%) |
| expert cache hit (hit_pct) | 0.38 | 103.9 (90-97%) -> 115.7 (>=99%) |
| context size (pp_total) | -0.34 | 117.3 (8-16k) -> 101.3 (>=32k) |

Findings:
- Speed is driven first by how predictable the output is (drafter acceptance), then by how much of the model fits in VRAM at that moment, then by context length.
- No concurrency: --parallel 1, one request at a time.
- The tablero monitor and the biblioteca cue plugin are not a factor (no model calls; cue only adds context).
- Caveat: the three factors are correlated with each other; the ranking is reliable, the per-factor sizes are not isolated.
- Requests with tg_n < 50 (short auxiliary calls) are slow (median 42.6 tok/s) and were excluded.
