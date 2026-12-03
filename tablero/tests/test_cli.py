from tablero.cli import fmt_duration, render_line, render_table, fetch

T = {"source": "manos", "task_id": "20261202-193710-ad0cb3", "repo": "local-llm-lab",
     "status": "running", "pct": 0.42, "eta_s": 130.0, "eta_range": [60.0, 300.0],
     "elapsed_s": 95.0, "tool_calls": 12, "step": 3, "steps_total": 6}


def test_fmt_duration_exact():
    assert fmt_duration(None) == "?"
    assert fmt_duration(0) == "0s"
    assert fmt_duration(45.4) == "45s"
    assert fmt_duration(60) == "1m"
    assert fmt_duration(130) == "2m"
    assert fmt_duration(3600) == "1h00m"
    assert fmt_duration(3900) == "1h05m"


def test_render_line_exact():
    assert render_line([T]) == "manos > local-llm-lab 42% ~2m (3/6)"

    t2 = dict(T, pct=None, eta_s=None, step=None, steps_total=None)
    assert render_line([t2]) == "manos > local-llm-lab ? 1m elapsed"

    t3 = dict(T, source="claude-code", repo="es-audit", pct=0.1, eta_s=600,
              step=None, steps_total=None)
    assert render_line([T, t3]) == "manos > local-llm-lab 42% ~2m (3/6) | claude-code > es-audit 10% ~10m"

    assert render_line([]) == "tablero: idle"
    assert render_line(None) == "tablero: off"


def test_render_table_exact():
    lines = render_table([T]).split("\n")
    assert lines[0].split() == ["SOURCE", "REPO", "STATUS", "PCT", "ELAPSED", "ETA", "RANGE", "CALLS", "STEP", "TASK"]
    assert lines[1].split() == ["manos", "local-llm-lab", "running", "42%", "1m", "~2m", "1m-5m", "12", "3/6", "20261202-193710-ad0cb3"]

    t2 = dict(T, task_id="x2", status="done", pct=1.0, eta_s=0, eta_range=None,
              step=None, steps_total=None)
    lines = render_table([t2]).split("\n")
    assert lines[1].split() == ["manos", "local-llm-lab", "done", "100%", "1m", "0s", "-", "12", "-", "x2"]

    assert render_table([]) == "no tasks"


def test_fetch_error():
    assert fetch("http://127.0.0.1:9", "/tasks") is None


def test_render_stats_line_format():
    from tablero.cli import render_stats
    assert render_stats(None) == "no calibrated tasks yet"
    assert render_stats({}) == "no calibrated tasks yet"
    assert render_stats({"manos": {"n": 3, "median_abs_error_pct": 50.0, "within_50pct": 0.67}}) == \
        "manos: n=3 median error 50.0% within50%=0.67"
    two = {"manos": {"n": 3, "median_abs_error_pct": 50.0, "within_50pct": 0.67},
                     "dsh": {"n": 1, "median_abs_error_pct": 10.0, "within_50pct": 1.0}}
    assert render_stats(two) == \
        "manos: n=3 median error 50.0% within50%=0.67\ndsh: n=1 median error 10.0% within50%=1.0"
