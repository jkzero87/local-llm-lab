"""Pre-registered 2026-11-30 tests for task_C. Input issues are flat dicts with status/created/resolutiondate."""
from pytest import approx
from solution import median_resolution_days

def iss(status, created, resolved="__absent__"):
    d = {"status": status, "created": created}
    if resolved != "__absent__": d["resolutiondate"] = resolved
    return d

T0 = "2024-01-01T00:00:00+00:00"

def test_two_statuses():
    r = median_resolution_days([iss("Done", T0, "2024-01-03T00:00:00+00:00"), iss("Closed", T0, "2024-01-02T00:00:00+00:00")])
    assert r == approx({"Done": 2.0, "Closed": 1.0})

def test_odd_and_even_counts():
    done = [iss("Done", T0, f"2024-01-{1 + d:02d}T00:00:00+00:00") for d in (1, 2, 10)]
    closed = [iss("Closed", T0, f"2024-01-{1 + d:02d}T00:00:00+00:00") for d in (1, 4)]
    assert median_resolution_days(done + closed) == approx({"Done": 2.0, "Closed": 2.5})

def test_missing_dates_ignored():
    r = median_resolution_days([iss("Done", T0, "2024-01-03T00:00:00+00:00"), iss("Done", T0),
                                iss("Done", T0, None), iss("Open", T0)])
    assert r == approx({"Done": 2.0})

def test_fractional_days():
    assert median_resolution_days([iss("Done", T0, "2024-01-01T12:00:00+00:00")]) == approx({"Done": 0.5})

def test_empty_input():
    assert median_resolution_days([]) == {}
