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
            # Time bonus saturates at 0.9/steps_total once the task is slower
            # than p50. While steps are known the step signal alone drives pct;
            # tool_calls must not push it past the step signal (max() made pct
            # freeze near 0.95 as soon as calls exceeded calls_p50).
            pct = base + min(max(elapsed / st["p50"] - base, 0), 0.9 / steps_total)
    elif st and st.get("calls_p50"):
        # No step signal: map the call ratio r = tool_calls/calls_p50 through
        # r/(r+1), a monotonic curve that keeps rising past p50 but never
        # reaches 1 (the min() below still caps a running task at 0.99).
        r = (task.get("tool_calls") or 0) / st["calls_p50"]
        pct = r / (r + 1)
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
