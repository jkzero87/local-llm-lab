#!/usr/bin/env python3
"""Backtest ETA methods M0-M3 on past DSH turns.

Rule fixed in notes/2026-12-18-eta-backtest.md BEFORE running; this script
implements exactly that rule. Target: active_s. History for a turn: rows with
end_ts < start_ts (no future data, including the TF-IDF idf, which is built
per query from the candidate pool + query only).

Methods
  M0  current tablero method, reused as-is from tablero/estimate.py
      (similar/stats/calibration). History durations are active_s, achieved
      by presenting history tasks with end_ts = start_ts + active_s so
      stats()/calibration() compute active_s without any change to the
      module. Mapping: source="dsh", repo=cwd, read_only=False (the
      dsh-tablero plugin always posts false), steps_total = prompt-parsed.
      Prompts with [~N min] budgets: B * calibration(history).
  M1  median active_s of the last 30 earlier turns of the same model; if
      fewer than 5 earlier turns share the model, last 30 of all earlier
      turns.
  M2  7 most similar earlier prompts of the same model (same <5 fallback),
      TF-IDF cosine over words, code fences included. Prediction = weighted
      median of the 7 active_s (weights = similarity); range = p20..p80 of
      the 7 (tablero.estimate.percentile).
  M3  M2 with sim3 = cos + 0.25*(same cwd) + 0.25*(same read-only class).

Judgment: rows with model qwen4-35b-a3b-nvfp4 and active_s > 0 only.
Metric: median |log(pred/actual)|. Primary set per method X: turns where
pred_M1 >= 600 s or pred_X >= 600 s. Winner: X in {M1,M2,M3} with the lowest
primary-set median. Adopt only if err_X <= 0.8 * err_M0 on BOTH the primary
set and the all-turns set.
"""
import bisect
import csv
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tablero"))
from estimate import similar, stats, calibration, percentile  # noqa: E402

CSV = ROOT / "scratch" / "task_times.csv"
OUT = ROOT / "scratch" / "eta_backtest_results.json"
JUDGE_MODEL = "qwen4-35b-a3b-nvfp4"
THRESHOLD = 600.0
NEIGHBORS = 7

RE_STEP_BUDGET = re.compile(r"\[~(\d+(?:\.\d+)?)\s*min\]")
WORD = re.compile(r"[a-z0-9_]+")


def load_rows():
    with open(CSV, newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["start_ts"] = float(r["start_ts"])
        r["end_ts"] = float(r["end_ts"])
        r["active_s"] = float(r["active_s"])
        r["stated_estimate_s"] = (float(r["stated_estimate_s"])
                                  if r["stated_estimate_s"] else None)
        r["steps_total_parsed"] = (int(r["steps_total_parsed"])
                                   if r["steps_total_parsed"] else None)
        r["read_only"] = r["read_only"] == "1"
        budgets = RE_STEP_BUDGET.findall(r["prompt"])
        r["step_budgets"] = ([float(b) * 60.0 for b in budgets] if budgets
                             else None)
        r["tokens"] = WORD.findall(r["prompt"].lower())
        r["tf"] = Counter(r["tokens"])
    rows.sort(key=lambda r: r["start_ts"])
    return rows


def m0_history_dict(r):
    """A CSV row as a tablero task dict, with active_s as the duration
    (end_ts = start_ts + active_s so stats() computes active_s)."""
    return {"status": "done",
            "start_ts": r["start_ts"],
            "end_ts": r["start_ts"] + r["active_s"],
            "source": "dsh",
            "repo": r["cwd"],
            "read_only": False,          # plugin always posts false
            "steps_total": r["steps_total_parsed"],
            "step_budgets": r["step_budgets"],
            "tool_calls": int(r["tool_calls"])}


def m0_predict(row, history):
    if row["step_budgets"]:
        B = float(sum(row["step_budgets"]))
        if B > 0:
            return B * calibration(history)
    query = {"source": "dsh", "repo": row["cwd"], "read_only": False,
             "steps_total": row["steps_total_parsed"]}
    found, _level = similar(history, query)
    st = stats(found)
    return st["p50"] if st else None


def m1_predict(row, earlier):
    same = [r for r in earlier if r["model"] == row["model"]]
    pool = same if len(same) >= 5 else earlier
    if not pool:
        return None
    return median([r["active_s"] for r in pool[-30:]])


def weighted_median(pairs):
    """pairs: (value, weight), weight > 0. First value whose cumulative
    weight reaches >= 50% of the total."""
    pairs = sorted(pairs)
    total = sum(w for _, w in pairs)
    cum = 0.0
    for v, w in pairs:
        cum += w
        if cum >= total / 2.0:
            return v
    return pairs[-1][0]


def similar_scores(query_row, pool, df_counter):
    """TF-IDF cosine of query_row against each row in pool. The pool's df is
    passed in and already includes only earlier rows; the query document is
    counted in N and in df, per the fixed rule."""
    qtf = query_row["tf"]
    n = len(pool) + 1
    qset = set(qtf)

    def idf(df):
        return math.log((1 + n) / (1 + df)) + 1.0

    idf2_cache = {}

    def idf2(df):
        v = idf2_cache.get(df)
        if v is None:
            x = idf(df)
            v = x * x
            idf2_cache[df] = v
        return v

    qv = {}
    qnorm = 0.0
    for t, c in qtf.items():
        i2 = idf2(df_counter.get(t, 0) + 1)
        qv[t] = c * math.sqrt(i2)
        qnorm += qv[t] * qv[t]
    qnorm = math.sqrt(qnorm)
    scores = []
    for r in pool:
        dtf = r["tf"]
        dot = 0.0
        for t, qc in qv.items():
            dc = dtf.get(t)
            if dc:
                dot += qc * dc * math.sqrt(idf2_cache[df_counter.get(t, 0) + 1])
        if dot <= 0.0 or qnorm <= 0.0:
            scores.append(0.0)
            continue
        dnorm_sq = 0.0
        for t, dc in dtf.items():
            base = df_counter.get(t, 0) + (1 if t in qset else 0)
            dnorm_sq += dc * dc * idf2(base)
        dnorm = math.sqrt(dnorm_sq)
        scores.append(dot / (qnorm * dnorm) if dnorm > 0 else 0.0)
    return scores


def neighbor_predict(row, pool, df_counter, bonus):
    """M2/M3 prediction. Returns (pred, lo, hi, n_neigh) or (None,)*4."""
    scores = similar_scores(row, pool, df_counter)
    if bonus:
        scored = [(s + 0.25 * (1 if r["cwd"] == row["cwd"] else 0)
                   + 0.25 * (1 if r["read_only"] == row["read_only"] else 0), r)
                  for s, r in zip(scores, pool)]
    else:
        scored = list(zip(scores, pool))
    ranked = sorted(scored, key=lambda x: (-x[0], x[1]["start_ts"]))
    neigh = [(s, r) for s, r in ranked if s > 0.0][:NEIGHBORS]
    if not neigh:
        return None, None, None, 0
    pred = weighted_median([(r["active_s"], s) for s, r in neigh])
    durs = [r["active_s"] for _, r in neigh]
    return pred, percentile(durs, 0.2), percentile(durs, 0.8), len(neigh)


def main():
    rows = load_rows()
    starts = [r["start_ts"] for r in rows]

    # Eligibility: row j joins a query's pool at the first query index whose
    # start_ts is strictly greater than end_j (pools only grow, queries run in
    # start_ts order, so df can be maintained incrementally).
    join_at = [bisect.bisect_right(starts, r["end_ts"]) for r in rows]
    incoming = {}
    for j, idx in enumerate(join_at):
        incoming.setdefault(idx, []).append(j)

    df_counter = Counter()      # df over the "all earlier" pool
    df_same = Counter()         # df over the "same-model earlier" pool
    loaded = 0
    preds = {m: {} for m in ("M0", "M1", "M2", "M3")}
    ranges = {"M2": {}, "M3": {}}

    for i, row in enumerate(rows):
        for j in incoming.get(i, []):
            r = rows[j]
            df_counter.update(r["tf"])
            if r["model"] == JUDGE_MODEL:
                df_same.update(r["tf"])
        earlier = [r for r in rows[:i] if r["end_ts"] < row["start_ts"]]
        if row["model"] != JUDGE_MODEL or row["active_s"] <= 0:
            continue
        hist = [m0_history_dict(r) for r in earlier]
        preds["M0"][i] = m0_predict(row, hist)
        preds["M1"][i] = m1_predict(row, earlier)
        same = [r for r in earlier if r["model"] == row["model"]]
        pool = same if len(same) >= 5 else earlier
        if pool:
            dc = df_same if len(same) >= 5 else df_counter
            p2, lo2, hi2, n2 = neighbor_predict(row, pool, dc, bonus=False)
            p3, lo3, hi3, n3 = neighbor_predict(row, pool, dc, bonus=True)
            preds["M2"][i] = p2
            preds["M3"][i] = p3
            if lo2 is not None:
                ranges["M2"][i] = (lo2, hi2)
            if lo3 is not None:
                ranges["M3"][i] = (lo3, hi3)

    def err_set(method, rows_idx, primary):
        errs = []
        for i in rows_idx:
            pm = preds[method].get(i)
            if pm is None or pm <= 0:
                continue
            if primary:
                pm1 = preds["M1"].get(i)
                if not ((pm1 is not None and pm1 >= THRESHOLD)
                        or (pm is not None and pm >= THRESHOLD)):
                    continue
            errs.append(abs(math.log(pm / rows[i]["active_s"])))
        return errs

    all_idx = list(preds["M0"].keys())
    results = {"rows_total": len(rows), "qwen4_rows": len(all_idx),
               "methods": {}}
    for m in ("M0", "M1", "M2", "M3"):
        scored = [i for i in all_idx if preds[m].get(i) is not None]
        all_errs = err_set(m, scored, primary=False)
        prim = [i for i in scored
                if (preds["M1"].get(i) or 0) >= THRESHOLD
                or preds[m].get(i) >= THRESHOLD]
        prim_errs = err_set(m, prim, primary=True)
        entry = {"n_scored": len(scored),
                 "median_err_all": median(all_errs) if all_errs else None,
                 "n_all": len(all_errs),
                 "median_err_primary": median(prim_errs) if prim_errs else None,
                 "n_primary": len(prim_errs)}
        if m in ("M2", "M3"):
            cov = [i for i in scored if ranges[m].get(i)]
            inside = sum(1 for i in cov
                         if ranges[m][i][0] <= rows[i]["active_s"] <= ranges[m][i][1])
            entry["range_coverage"] = (inside / len(cov)) if cov else None
            entry["n_range"] = len(cov)
        results["methods"][m] = entry

    # Paired comparison M0 vs X (same turns for both).
    results["paired_vs_M0"] = {}
    for x in ("M1", "M2", "M3"):
        pair = {}
        for label, primary in (("all", False), ("primary", True)):
            both = [i for i in all_idx
                    if preds["M0"].get(i) is not None and preds[x].get(i) is not None]
            if primary:
                # X's primary set: pred_M1 >= 600 or pred_X >= 600 (frozen
                # rule), intersected with the turns where both predicted.
                both = [i for i in both
                        if (preds["M1"].get(i) or 0) >= THRESHOLD
                        or preds[x].get(i) >= THRESHOLD]
            e0 = [abs(math.log(preds["M0"][i] / rows[i]["active_s"])) for i in both]
            ex = [abs(math.log(preds[x][i] / rows[i]["active_s"])) for i in both]
            pair[label] = {"n": len(both),
                           "err_M0": median(e0) if e0 else None,
                           "err_X": median(ex) if ex else None}
        results["paired_vs_M0"][x] = pair

    cands = {x: results["methods"][x]["median_err_primary"]
             for x in ("M1", "M2", "M3")
             if results["methods"][x]["median_err_primary"] is not None}
    winner = min(cands, key=cands.get) if cands else None
    results["winner"] = winner
    if winner:
        pa = results["paired_vs_M0"][winner]
        adopt = (pa["all"]["err_X"] is not None and pa["primary"]["err_X"] is not None
                 and pa["all"]["err_M0"] and pa["primary"]["err_M0"]
                 and pa["all"]["err_X"] <= 0.8 * pa["all"]["err_M0"]
                 and pa["primary"]["err_X"] <= 0.8 * pa["primary"]["err_M0"])
        results["adopt"] = bool(adopt)
    else:
        results["adopt"] = False

    with open(OUT, "w") as f:
        json.dump(results, f, indent=2)

    # Report.
    print(f"rows total: {len(rows)}; judged (qwen4, active>0): {len(all_idx)}")
    hdr = f"{'method':6} {'n':>4} {'err_all':>8} {'n_all':>6} {'err_prim':>9} {'n_prim':>7} {'cover':>6}"
    print(hdr)
    for m in ("M0", "M1", "M2", "M3"):
        e = results["methods"][m]
        cov = f"{e['range_coverage']:.2f}" if e.get("range_coverage") is not None else "-"
        fa = f"{e['median_err_all']:.3f}" if e["median_err_all"] is not None else "-"
        fp = (f"{e['median_err_primary']:.3f}"
              if e["median_err_primary"] is not None else "-")
        print(f"{m:6} {e['n_scored']:>4} {fa:>8} {e['n_all']:>6} {fp:>9} "
              f"{e['n_primary']:>7} {cov:>6}")
    print("paired vs M0 (same turns both sides):")
    for x, pair in results["paired_vs_M0"].items():
        a, p = pair["all"], pair["primary"]

        def fmt(e):
            return f"{e:.3f}" if e is not None else "-"

        print(f"  {x}: all n={a['n']} M0={fmt(a['err_M0'])} {x}={fmt(a['err_X'])} | "
              f"primary n={p['n']} M0={fmt(p['err_M0'])} {x}={fmt(p['err_X'])}")
    print(f"winner: {results['winner']}  adopt: {results['adopt']}")
    # Diagnostics.
    n_m1_hi = sum(1 for i in all_idx
                  if (preds["M1"].get(i) or 0) >= THRESHOLD)
    print(f"qwen4 turns with pred_M1 >= {THRESHOLD:.0f}s: {n_m1_hi}")
    for m in ("M0", "M2"):
        ratios = sorted(preds[m][i] / rows[i]["active_s"]
                        for i in all_idx if preds[m].get(i))
        if ratios:
            print(f"{m} pred/actual ratio: p25={ratios[len(ratios)//4]:.2f} "
                  f"median={median(ratios):.2f} p75={ratios[3*len(ratios)//4]:.2f}")
    print(f"results: {OUT}")


if __name__ == "__main__":
    main()
