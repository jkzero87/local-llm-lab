import pytest

from tablero.estimate import similar, stats, progress, eta, fits, calibration, budget_view


def done(task_id, dur, calls, repo="es-audit", read_only=False, steps=None, source="manos"):
    return {"source": source, "task_id": task_id, "repo": repo, "read_only": read_only,
            "steps_total": steps, "status": "done", "start_ts": 1000.0,
            "end_ts": 1000.0 + dur, "tool_calls": calls}


HIST = [
    done("a", 100, 10, steps=4), done("b", 200, 20, steps=4), done("c", 300, 30, steps=4),
    done("d", 50, 5), done("e", 60, 6, read_only=True), done("f", 400, 40, repo="jira-rag"),
    {**done("g", 999, 99, steps=4), "status": "failed"},
]


def test_similar_exact_level():
    found, level = similar(HIST, {"source": "manos", "repo": "es-audit", "read_only": False, "steps_total": 4})
    assert level == "steps"
    assert sorted(t["task_id"] for t in found) == ["a", "b", "c"]


def test_similar_relaxes_steps_then_repo():
    found, level = similar(HIST, {"source": "manos", "repo": "es-audit", "read_only": False, "steps_total": 6})
    assert level == "repo"
    assert sorted(t["task_id"] for t in found) == ["a", "b", "c", "d"]
    found, level = similar(HIST, {"source": "manos", "repo": "jira-rag", "read_only": True, "steps_total": None})
    assert level == "source"
    assert len(found) == 6


def test_similar_none():
    found, level = similar(HIST, {"source": "claude-code", "repo": "x", "read_only": False, "steps_total": None})
    assert (found, level) == ([], "none")


def test_stats_nearest_rank():
    st = stats([done("a", 100, 10), done("b", 200, 20), done("c", 300, 30), done("d", 400, 40)])
    assert st == {"n": 4, "p25": 200.0, "p50": 300.0, "p75": 300.0, "calls_p50": 30}
    assert stats([]) is None


ST = {"n": 3, "p25": 100.0, "p50": 200.0, "p75": 300.0, "calls_p50": 20}


def test_progress_with_steps():
    task = {"status": "running", "steps_total": 4, "step": 2, "tool_calls": 3}
    assert progress(task, elapsed=50, st=ST) == pytest.approx(0.25)
    assert progress(task, elapsed=70, st=ST) == pytest.approx(0.35)
    assert progress(task, elapsed=190, st=ST) == pytest.approx(0.25 + 0.9 / 4)
    assert progress(task, elapsed=10, st=None) == pytest.approx(0.25)


def test_progress_with_calls_and_unknown():
    # No steps: pct = r/(r+1) with r = tool_calls/calls_p50 (20 -> 1 call unit).
    task = {"status": "running", "steps_total": None, "step": None, "tool_calls": 10}
    assert progress(task, elapsed=10, st=ST) == pytest.approx(0.5 / 1.5)
    # Past calls_p50 the curve keeps rising instead of saturating at 0.95.
    assert progress({**task, "tool_calls": 50}, elapsed=10, st=ST) == pytest.approx(2.5 / 3.5)
    assert progress({**task, "tool_calls": 10**6}, elapsed=10, st=ST) == 0.99
    assert progress(task, elapsed=10, st=None) is None
    assert progress({**task, "status": "done"}, elapsed=10, st=None) == 1.0


def test_progress_steps_ignore_tool_calls():
    """2026-12-04 replay: task 1 at 243 s (step 4/5, p50 182, calls_p50 18) and
    task 2 at 393 s (step 4/7, p50 200, calls_p50 16). The step signal saturates
    at base + 0.9/steps_total (0.78 and 0.557); while steps are known pct comes
    from the step signal only - tool_calls must not push it past it."""
    st1 = {"n": 5, "p25": 150.0, "p50": 182.0, "p75": 203.0, "calls_p50": 18}
    task1 = {"status": "running", "steps_total": 5, "step": 4, "tool_calls": 0}
    assert progress(task1, elapsed=243, st=st1) == pytest.approx(0.78)  # step branch alone freezes here
    assert progress({**task1, "tool_calls": 17}, elapsed=243, st=st1) == pytest.approx(0.78)
    assert progress({**task1, "tool_calls": 10**6}, elapsed=243, st=st1) <= 0.99

    st2 = {"n": 5, "p25": 160.0, "p50": 200.0, "p75": 216.0, "calls_p50": 16}
    task2 = {"status": "running", "steps_total": 7, "step": 4, "tool_calls": 0}
    assert progress(task2, elapsed=393, st=st2) == pytest.approx(3 / 7 + 0.9 / 7)
    assert progress({**task2, "tool_calls": 10}, elapsed=393, st=st2) == pytest.approx(3 / 7 + 0.9 / 7)
    assert progress({**task2, "tool_calls": 10**6}, elapsed=393, st=st2) <= 0.99


def test_progress_replay_2026_12_04_with_steps():
    """Measured 2026-12-04 (task 20261204-193103-c3ae1a, calls_p50=25): at 999 s
    step 6/8, the old max(step signal, tool_calls/calls_p50) froze pct at 0.95
    (eta_s 52 vs ~170 s true remaining). With steps known, pct comes from the
    step signal only: 5/8 + saturated 0.9/8 = 0.7375, between 0.65 and 0.85."""
    st = {"n": 5, "p25": 300.0, "p50": 400.0, "p75": 500.0, "calls_p50": 25}
    task = {"status": "running", "steps_total": 8, "step": 6, "tool_calls": 101}
    pct = progress(task, elapsed=999, st=st)
    assert 0.65 < pct < 0.85
    assert pct == pytest.approx(5 / 8 + 0.9 / 8)
    # tool_calls alone must not lift pct above the step signal.
    assert progress({**task, "tool_calls": 10**6}, elapsed=999, st=st) == pytest.approx(pct)


def test_progress_replay_2026_12_04_no_steps():
    """Same task, earlier sample: 456 s, 64 calls, no step yet. The old
    min(ratio, 0.95) cap froze pct at 0.95; r/(r+1) must stay below 0.95 and
    keep rising when calls go from 64 to 101."""
    st = {"n": 5, "p25": 300.0, "p50": 400.0, "p75": 500.0, "calls_p50": 25}
    task = {"status": "running", "steps_total": None, "step": None, "tool_calls": 64}
    pct = progress(task, elapsed=456, st=st)
    assert pct < 0.95
    pct_more = progress({**task, "tool_calls": 101}, elapsed=999, st=st)
    assert pct_more > pct


def test_eta():
    assert eta(elapsed=20, pct=0.1, st=ST) == pytest.approx(180)
    assert eta(elapsed=300, pct=0.1, st=ST) == 0
    assert eta(elapsed=60, pct=0.5, st=ST) == pytest.approx(60)
    assert eta(elapsed=20, pct=None, st=None) is None
    assert eta(elapsed=20, pct=1.0, st=ST) == 0


def test_fits():
    assert fits(ST, available_s=300) is True
    assert fits(ST, available_s=299) is False
    assert fits(None, available_s=10) is None


def _btask(task_id, budget_s, start, dur, status="done", step_budgets=None, step=None):
    t = {"source": "manos", "task_id": task_id, "status": status,
         "start_ts": start, "end_ts": start + dur if status == "done" else None,
         "budget_s": budget_s, "step_budgets": step_budgets, "step": step}
    return t


def test_calibration_fewer_than_3_returns_1():
    hist = [_btask("a", None, 0.0, 50, step_budgets=[50]),
            _btask("b", None, 0.0, 200, step_budgets=[100])]
    assert calibration(hist) == 1.0


def test_calibration_median_of_log_ratios():
    # B = sum(step_budgets) = 100 regardless of budget_s (999 here);
    # ratios 2, 2, 8 -> median log = ln(2) -> m = 2.0
    hist = [_btask("a", 999, 0.0, 200, step_budgets=[100]),
            _btask("b", 999, 0.0, 200, step_budgets=[100]),
            _btask("c", 999, 0.0, 800, step_budgets=[100])]
    assert calibration(hist) == pytest.approx(2.0)


def test_calibration_ignores_done_tasks_without_step_budgets():
    # budget_s alone is a time cap (manos), not an estimate: done tasks with
    # only budget_s must not enter the calibration.
    hist = [_btask("a", 100, 0.0, 200), _btask("b", 100, 0.0, 200),
            _btask("c", 100, 0.0, 200), _btask("d", 100, 0.0, 200)]
    assert calibration(hist) == 1.0


def test_calibration_ignores_running_and_nonpositive_step_budgets():
    hist = [_btask("a", None, 0.0, 200, status="running", step_budgets=[100]),
            _btask("b", None, 0.0, 200, step_budgets=[]),
            _btask("c", None, 0.0, 200, step_budgets=[0]),
            _btask("d", None, 0.0, 200, step_budgets=[100]),
            _btask("e", None, 0.0, 200, step_budgets=[100])]
    # only d and e have step_budgets+done+start/end: n=2 < 3 -> 1.0
    assert calibration(hist) == 1.0


def test_budget_view_budget_s_alone_is_not_a_budget():
    # budget_s alone is a time cap (manos), not an estimate: without
    # step_budgets the budget path does not apply.
    task = {"status": "running", "budget_s": 240}
    pct, eta_s = budget_view(task, 60, 1.0)
    assert (pct, eta_s) == (None, None)


def test_budget_view_with_steps():
    # EV = 60+60 = 120, B = 240 -> pct 0.5; w=0.5, rate = 0.5*(60/120) + 0.5*1 = 0.75
    # eta = (240-120)*0.75 = 90
    task = {"status": "running", "step_budgets": [60, 60, 120], "step": 3}
    pct, eta_s = budget_view(task, 60, 1.0)
    assert pct == pytest.approx(0.5)
    assert eta_s == pytest.approx(90.0)


def test_budget_view_running_pct_capped_and_done_full():
    task = {"status": "running", "step_budgets": [60, 60, 120], "step": 4}
    pct, eta_s = budget_view(task, 300, 1.0)
    assert pct == pytest.approx(0.99)  # EV=240 -> 1.0 capped while running
    done = {"status": "done", "step_budgets": [100]}
    assert budget_view(done, 50, 1.0) == (1.0, 0.0)
