import math

LEVELS = [("steps", ("source", "repo", "read_only", "steps_total")),
          ("repo", ("source", "repo", "read_only")),
          ("source", ("source",))]


def similar(history, query, min_n=3):
    eligible = [t for t in history if t.get("status") == "done"
                and t.get("start_ts") is not None and t.get("end_ts") is not None]
    for level_name, keys in LEVELS:
        kept = [t for t in eligible if all(t.get(k) == query.get(k) for k in keys)]
        if len(kept) >= min_n:
            return kept, level_name
    return [], "none"


def percentile(values, q):
    s = sorted(values)
    n = len(s)
    return s[math.floor(q * (n - 1) + 0.5)]


def stats(tasks):
    if not tasks:
        return None
    durations = [float(t["end_ts"] - t["start_ts"]) for t in tasks]
    calls = [t.get("tool_calls") or 0 for t in tasks]
    return {"n": len(tasks),
            "p25": percentile(durations, 0.25),
            "p50": percentile(durations, 0.5),
            "p75": percentile(durations, 0.75),
            "calls_p50": percentile(calls, 0.5)}


def progress(task, elapsed, st):
    if task.get("status") == "done":
        return 1.0
    pct = None
    if task.get("steps_total") and task.get("step"):
        steps_total = task["steps_total"]
        base = (task["step"] - 1) / steps_total
        if st is None:
            pct = base
        else:
            # The time bonus saturates at 0.9/steps_total once the task is
            # slower than p50, so past that point the step signal freezes;
            # tool_calls keep it moving (max of the two signals).
            pct = base + min(max(elapsed / st["p50"] - base, 0), 0.9 / steps_total)
    if st and st.get("calls_p50"):
        calls_pct = min((task.get("tool_calls") or 0) / st["calls_p50"], 0.95)
        pct = calls_pct if pct is None else max(pct, calls_pct)
    if pct is None:
        return None
    return min(pct, 0.99)  # a running task is never reported as finished


def eta(elapsed, pct, st):
    if pct is not None and pct >= 1:
        return 0
    if pct is None or pct < 0.15:
        return max(st["p50"] - elapsed, 0) if st else None
    return elapsed * (1 - pct) / pct


def fits(st, available_s):
    if st is None:
        return None
    return st["p75"] <= available_s
