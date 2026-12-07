import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from tablero.server import make_server, view
from tablero.store import Store


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


T0 = 1796250000.0  # 2026-12-02T19:00:00-05:00


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S-05:00", time.gmtime(ts - 5 * 3600))


def ev(kind, seq, ts, **kw):
    return {"v": 1, "ts": iso(ts), "source": "manos", "task_id": "live", "seq": seq, "kind": kind, **kw}


@pytest.fixture
def srv(tmp_path):
    store = Store(tmp_path / "t.db")
    for i, dur in enumerate([100, 200, 300]):
        tid = f"h{i}"
        store.ingest({"v": 1, "ts": iso(T0 - 5000 + i * 1000), "source": "manos", "task_id": tid, "seq": 1,
                      "kind": "start", "repo": "es-audit", "read_only": False, "steps_total": 4})
        store.ingest({"v": 1, "ts": iso(T0 - 5000 + i * 1000 + dur), "source": "manos", "task_id": tid, "seq": 2,
                      "kind": "end", "status": "done", "tool_calls": 20})
    clock = Clock(T0)
    server = make_server(store, port=0, now=clock)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    yield base, clock
    server.shutdown()
    server.server_close()


def get(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, json.loads(r.read())


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_binds_localhost_only(srv):
    base, _ = srv
    assert base.startswith("http://127.0.0.1:")


def test_post_events_new_duplicate_invalid(srv):
    base, _ = srv
    assert post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4)) == (200, {"ok": True, "new": True})
    assert post(base + "/events", ev("start", 1, T0)) == (200, {"ok": True, "new": False})
    code, body = post(base + "/events", {"v": 9})
    assert code == 400 and body["ok"] is False


def test_task_view(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4))
    post(base + "/events", ev("progress", 2, T0 + 60, step=2, tool_calls=5))
    clock.t = T0 + 70
    code, v = get(base + "/tasks/manos/live")
    assert code == 200
    assert v["status"] == "running"
    assert v["elapsed_s"] == pytest.approx(70)
    assert v["similar_n"] == 3 and v["similar_level"] == "steps"
    assert v["pct"] == pytest.approx(0.35)
    assert v["eta_s"] == pytest.approx(70 * 0.65 / 0.35)
    assert v["eta_range"] == [pytest.approx(130), pytest.approx(230)]


def test_task_404_and_active_list(srv):
    base, _ = srv
    with pytest.raises(urllib.error.HTTPError) as e:
        get(base + "/tasks/manos/nope")
    assert e.value.code == 404
    post(base + "/events", ev("start", 1, T0, repo="es-audit"))
    _, body = get(base + "/tasks?active=1")
    assert [t["task_id"] for t in body["tasks"]] == ["live"]
    _, body = get(base + "/tasks")
    assert len(body["tasks"]) == 4


def test_estimate(srv):
    base, _ = srv
    _, e = get(base + "/estimate?source=manos&repo=es-audit&read_only=0&steps=4&available_s=250")
    assert (e["n"], e["level"], e["p50"], e["p75"], e["calls_p50"], e["fits"]) == (3, "steps", 200.0, 300.0, 20, False)
    _, e = get(base + "/estimate?source=dsh&repo=x&read_only=0")
    assert (e["n"], e["level"], e["p50"], e["fits"]) == (0, "none", None, None)


def test_wait_timeout_and_early_return(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4))
    t = time.time()
    _, v = get(base + "/wait/manos/live?timeout=0.5")
    assert v["reason"] == "timeout" and time.time() - t >= 0.4

    def finish():
        time.sleep(0.3)
        post(base + "/events", ev("end", 2, T0 + 90, status="done"))
    threading.Thread(target=finish).start()
    t = time.time()
    _, v = get(base + "/wait/manos/live?timeout=10")
    assert v["reason"] == "status" and v["status"] == "done" and time.time() - t < 5


def test_wait_timeout_is_capped(srv):
    base, _ = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit"))
    from tablero import server as mod
    assert mod.MAX_WAIT_S == 180


def test_stream_first_message(srv):
    base, _ = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit"))
    with urllib.request.urlopen(base + "/stream", timeout=5) as r:
        assert r.headers["Content-Type"].startswith("text/event-stream")
        line = r.readline().decode()
        assert line.startswith("data: ")
        snap = json.loads(line[len("data: "):])
        assert [t["task_id"] for t in snap["tasks"]] == ["live"]


def test_wait_delta_one_ignores_progress(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4))

    def progress_later():
        time.sleep(0.3)
        post(base + "/events", ev("progress", 2, T0 + 60, step=2, tool_calls=5))
    threading.Thread(target=progress_later).start()
    t = time.time()
    _, v = get(base + "/wait/manos/live?timeout=1&delta=1")
    assert v["reason"] == "timeout" and time.time() - t >= 0.8


def test_wait_delta_progress(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4))

    def progress_later():
        time.sleep(0.3)
        post(base + "/events", ev("progress", 2, T0 + 60, step=2, tool_calls=5))
    threading.Thread(target=progress_later).start()
    t = time.time()
    _, v = get(base + "/wait/manos/live?timeout=1&delta=0.1")
    assert v["reason"] == "progress" and time.time() - t < 1


def test_task_view_no_eta_range_when_done(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4))
    post(base + "/events", ev("end", 2, T0 + 100, status="done", tool_calls=20))
    code, v = get(base + "/tasks/manos/live")
    assert code == 200
    assert v["status"] == "done"
    assert v["eta_range"] is None


def get_with_origin(url, origin):
    req = urllib.request.Request(url, headers={"Origin": origin})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, r.headers, json.loads(r.read())


def test_get_tasks_cors_allowed_127(srv):
    base, _ = srv
    status, headers, _ = get_with_origin(base + "/tasks", "http://127.0.0.1:5173")
    assert status == 200
    assert headers["Access-Control-Allow-Origin"] == "http://127.0.0.1:5173"
    assert headers["Vary"] == "Origin"


def test_get_tasks_cors_localhost(srv):
    base, _ = srv
    _, headers, _ = get_with_origin(base + "/tasks", "http://localhost")
    assert headers["Access-Control-Allow-Origin"] == "http://localhost"


def test_get_tasks_cors_disallowed_origin(srv):
    base, _ = srv
    _, headers, _ = get_with_origin(base + "/tasks", "https://evil.example")
    assert headers.get("Access-Control-Allow-Origin") is None


def test_get_tasks_cors_extra_origin_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TABLERO_ORIGINS", "app://dsh")
    store = Store(tmp_path / "t.db")
    server = make_server(store, port=0, now=lambda: T0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        _, headers, _ = get_with_origin(base + "/tasks", "app://dsh")
        assert headers["Access-Control-Allow-Origin"] == "app://dsh"
    finally:
        server.shutdown()
        server.server_close()


def test_get_tasks_cors_default_dsh_app_origin(monkeypatch, tmp_path):
    monkeypatch.delenv("TABLERO_ORIGINS", raising=False)
    store = Store(tmp_path / "t.db")
    server = make_server(store, port=0, now=lambda: T0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        _, headers, _ = get_with_origin(base + "/tasks", "dsh-app://app")
        assert headers["Access-Control-Allow-Origin"] == "dsh-app://app"
    finally:
        server.shutdown()
        server.server_close()


def test_options_tasks_allowed_origin(srv):
    base, _ = srv
    req = urllib.request.Request(base + "/tasks", method="OPTIONS",
                                 headers={"Origin": "http://127.0.0.1:5173"})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.status == 204
        assert r.headers["Access-Control-Allow-Origin"] == "http://127.0.0.1:5173"
        assert r.headers["Access-Control-Allow-Methods"] == "GET"
        assert r.headers["Access-Control-Allow-Headers"] == "Content-Type"


def test_post_events_no_cors_header(srv):
    base, _ = srv
    req = urllib.request.Request(
        base + "/events",
        data=json.dumps(ev("start", 1, T0, repo="es-audit")).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1:5173"})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.headers.get("Access-Control-Allow-Origin") is None
        assert r.headers.get("Vary") is None


def test_task_view_overrun_true(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4))
    post(base + "/events", ev("progress", 2, T0 + 60, step=2, tool_calls=5))
    clock.t = T0 + 400
    code, v = get(base + "/tasks/manos/live")
    assert code == 200
    assert v["status"] == "running"
    assert v["similar_n"] == 3 and v["similar_level"] == "steps"
    assert v["elapsed_s"] == pytest.approx(400)
    assert v["overrun"] is True
    # Past p75 the view must not freeze: eta_s stays a live number from pct,
    # eta_range (p25/p75) is dropped because it would be behind elapsed.
    assert v["pct"] == pytest.approx(0.475)
    assert v["eta_s"] == pytest.approx(400 * (1 - 0.475) / 0.475)
    assert v["eta_range"] is None


def test_task_view_overrun_false(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4))
    post(base + "/events", ev("progress", 2, T0 + 60, step=2, tool_calls=5))
    clock.t = T0 + 70
    code, v = get(base + "/tasks/manos/live")
    assert code == 200
    assert v["overrun"] is False
    assert v["eta_s"] is not None


def test_task_view_budget_overrun_around_threshold(srv):
    """Budget path: overrun = elapsed > 1.5 * B * m while running. Fixture
    history has no done task with a budget, so m = 1.0; B = 100 -> 150 s."""
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False,
                              steps_total=4, budget_s=100, step_budgets_s=[25, 25, 25, 25]))
    clock.t = T0 + 140
    _, v = get(base + "/tasks/manos/live")
    assert v["similar_level"] == "budget"
    assert v["overrun"] is False
    clock.t = T0 + 160
    _, v = get(base + "/tasks/manos/live")
    assert v["overrun"] is True


def test_view_budget_overrun_uses_calibration_and_step_sum():
    """B = sum(step_budgets) even when budget_s differs, and m scales the
    threshold: 3 done tasks with step_budgets summing to 100 (budget_s 999 is
    ignored) at 200 s -> m = 2.0, B = 50+50 = 100 -> threshold 1.5*100*2.0 =
    300 s."""
    history = []
    for i in range(3):
        start = T0 - 10000 + i * 1000
        history.append({"source": "manos", "task_id": f"b{i}", "status": "done",
                        "budget_s": 999.0, "step_budgets": [100.0],
                        "start_ts": start, "end_ts": start + 200.0})
    task = {"source": "manos", "task_id": "live", "status": "running",
            "start_ts": T0, "budget_s": 1000.0, "step_budgets": [50, 50]}
    v = view(dict(task), history, T0 + 299)
    assert v["overrun"] is False
    v = view(dict(task), history, T0 + 301)
    assert v["overrun"] is True
    # not running -> never overrun, however late
    v = view(dict(task, status="done", end_ts=T0 + 500), history, T0 + 500)
    assert v["overrun"] is False


def _seed_history(store, steps_total, durs, calls):
    """Seed done tasks matching (manos, es-audit, False, steps_total) for similar()."""
    for i, (dur, n_calls) in enumerate(zip(durs, calls)):
        tid = f"h{i}"
        store.ingest({"v": 1, "ts": iso(T0 - 9000 + i * 1000), "source": "manos", "task_id": tid, "seq": 1,
                      "kind": "start", "repo": "es-audit", "read_only": False, "steps_total": steps_total})
        store.ingest({"v": 1, "ts": iso(T0 - 9000 + i * 1000 + dur), "source": "manos", "task_id": tid, "seq": 2,
                      "kind": "end", "status": "done", "tool_calls": n_calls})


def test_overrun_view_task1_replay_2026_12_04(tmp_path):
    """Measured 2026-12-04: task 1 at 243 s, step 4/5, history p50 182 / p75 203.
    Past p75 eta_s must stay a positive number and eta_range must be null."""
    store = Store(tmp_path / "t1.db")
    _seed_history(store, 5, [100, 150, 182, 203, 260], [10, 14, 18, 22, 26])
    clock = Clock(T0)
    server = make_server(store, port=0, now=clock)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=5))
        post(base + "/events", ev("progress", 2, T0 + 122, step=4, tool_calls=12))
        clock.t = T0 + 243
        _, v = get(base + "/tasks/manos/live")
        assert v["status"] == "running"
        assert v["elapsed_s"] == pytest.approx(243)
        assert v["similar_level"] == "steps" and v["similar_n"] == 5
        assert v["overrun"] is True
        assert v["eta_range"] is None
        assert isinstance(v["eta_s"], (int, float)) and v["eta_s"] > 0
        # The step signal alone freezes at 0.6 + 0.9/5 = 0.78; while steps are
        # known tool_calls must not push pct past the step signal.
        assert v["pct"] == pytest.approx(0.78)
        post(base + "/events", ev("progress", 3, T0 + 243, step=4, tool_calls=17))
        _, v2 = get(base + "/tasks/manos/live")
        assert v2["pct"] == pytest.approx(0.78)
        assert v2["eta_s"] > 0 and v2["overrun"] is True and v2["eta_range"] is None
    finally:
        server.shutdown()
        server.server_close()


def test_overrun_view_task2_replay_2026_12_04(tmp_path):
    """Measured 2026-12-04: task 2 at 393 s, step 4/7, history p50 200 / p75 216.
    The step signal freezes at 3/7 + 0.9/7 ≈ 0.557; while steps are known
    tool_calls must not push pct past it."""
    store = Store(tmp_path / "t2.db")
    _seed_history(store, 7, [100, 160, 200, 216, 300], [8, 12, 16, 20, 24])
    clock = Clock(T0)
    server = make_server(store, port=0, now=clock)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=7))
        post(base + "/events", ev("progress", 2, T0 + 271, step=4, tool_calls=10))
        clock.t = T0 + 393
        _, v = get(base + "/tasks/manos/live")
        assert v["status"] == "running"
        assert v["elapsed_s"] == pytest.approx(393)
        assert v["overrun"] is True
        assert v["eta_range"] is None
        assert isinstance(v["eta_s"], (int, float)) and v["eta_s"] > 0
        assert v["pct"] == pytest.approx(3 / 7 + 0.9 / 7)
        post(base + "/events", ev("progress", 3, T0 + 393, step=4, tool_calls=15))
        _, v2 = get(base + "/tasks/manos/live")
        assert v2["pct"] == pytest.approx(3 / 7 + 0.9 / 7)
        assert v2["eta_s"] > 0 and v2["overrun"] is True and v2["eta_range"] is None
    finally:
        server.shutdown()
        server.server_close()


def test_view_hint_pct_capped_at_099(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4))
    post(base + "/events", ev("progress", 2, T0, step=4, tool_calls=5, eta_s=60))
    clock.t = T0 + 10
    _, v = get(base + "/tasks/manos/live")
    assert v["pct"] == pytest.approx(0.99)
    assert v["eta_s"] == pytest.approx(50)


def test_start_sets_prediction_from_similar(srv):
    base, _ = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4))
    _, v = get(base + "/tasks/manos/live")
    assert v["pred_p50"] == 200.0


def test_stats_math(tmp_path):
    store = Store(tmp_path / "t.db")
    for i, (dur, pred) in enumerate([(100, 100), (200, 100), (400, 100)]):
        tid = f"t{i}"
        store.ingest({"v": 1, "ts": iso(T0 + i * 10000), "source": "manos", "task_id": tid,
                      "seq": 1, "kind": "start", "repo": "es-audit", "read_only": False, "steps_total": 4})
        store.ingest({"v": 1, "ts": iso(T0 + i * 10000 + dur), "source": "manos", "task_id": tid,
                      "seq": 2, "kind": "end", "status": "done"})
        store.set_prediction("manos", tid, float(pred))
    server = make_server(store, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        code, body = get(base + "/stats")
        assert code == 200
        per = {"n": 3, "median_abs_error_pct": 50.0, "within_50pct": 0.67}
        assert body == {"sources": {"manos": per},
                        "methods": {"manos": {"history": per}}}
    finally:
        server.shutdown()
        server.server_close()


def test_stats_omits_empty_sources(tmp_path):
    store = Store(tmp_path / "t.db")
    store.ingest({"v": 1, "ts": iso(T0), "source": "dsh", "task_id": "x", "seq": 1,
                  "kind": "start", "repo": "es-audit"})
    store.ingest({"v": 1, "ts": iso(T0 + 50), "source": "dsh", "task_id": "x", "seq": 2,
                  "kind": "end", "status": "done"})
    server = make_server(store, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        _, body = get(base + "/stats")
        assert body == {"sources": {}, "methods": {}}
    finally:
        server.shutdown()
        server.server_close()


def test_stats_splits_by_method(tmp_path):
    """Done tasks with and without step budgets: /stats groups errors by
    (source, method) under "methods" and keeps the per-source totals under
    "sources" (backwards compatible). A manos-style task with only budget_s
    (a time cap, not an estimate) counts as "history"."""
    store = Store(tmp_path / "t.db")
    # b0: step-budget task, actual 100, pred 100 -> err 0%
    store.ingest({"v": 1, "ts": iso(T0), "source": "manos", "task_id": "b0", "seq": 1,
                  "kind": "start", "repo": "es-audit", "read_only": False, "steps_total": 4,
                  "budget_s": 100, "step_budgets_s": [25, 25, 25, 25]})
    store.ingest({"v": 1, "ts": iso(T0 + 100), "source": "manos", "task_id": "b0", "seq": 2,
                  "kind": "end", "status": "done"})
    store.set_prediction("manos", "b0", 100.0)
    # h0: history task, actual 200, pred 100 -> err 50%
    store.ingest({"v": 1, "ts": iso(T0 + 10000), "source": "manos", "task_id": "h0", "seq": 1,
                  "kind": "start", "repo": "es-audit", "read_only": False, "steps_total": 4})
    store.ingest({"v": 1, "ts": iso(T0 + 10200), "source": "manos", "task_id": "h0", "seq": 2,
                  "kind": "end", "status": "done"})
    store.set_prediction("manos", "h0", 100.0)
    # m0: manos-style task with only budget_s (time cap): actual 300,
    # pred 100 -> err 66.7%, must group under "history", not "budget"
    store.ingest({"v": 1, "ts": iso(T0 + 20000), "source": "manos", "task_id": "m0", "seq": 1,
                  "kind": "start", "repo": "es-audit", "read_only": False, "steps_total": 4,
                  "budget_s": 3600})
    store.ingest({"v": 1, "ts": iso(T0 + 20300), "source": "manos", "task_id": "m0", "seq": 2,
                  "kind": "end", "status": "done"})
    store.set_prediction("manos", "m0", 100.0)
    server = make_server(store, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        _, body = get(base + "/stats")
        # errors: b0 0%, h0 50%, m0 |300-100|/300 = 66.7%
        assert body == {"sources": {"manos": {"n": 3, "median_abs_error_pct": 50.0,
                                              "within_50pct": 0.67}},
                        "methods": {"manos": {"budget": {"n": 1, "median_abs_error_pct": 0.0,
                                                         "within_50pct": 1.0},
                                              "history": {"n": 2, "median_abs_error_pct": 58.3,
                                                          "within_50pct": 0.5}}}}
    finally:
        server.shutdown()
        server.server_close()


def test_stale_running_task_leaves_active_list(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit"))
    clock.t = T0 + 601
    _, body = get(base + "/tasks?active=1")
    assert body["tasks"] == []
    _, body = get(base + "/tasks")
    [t] = [t for t in body["tasks"] if t["task_id"] == "live"]
    assert t["status"] == "stale"


def test_view_uses_producer_eta_hint(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=250))
    post(base + "/events", ev("progress", 2, T0, step=37, tool_calls=5, eta_s=600))
    clock.t = T0 + 100
    _, v = get(base + "/tasks/manos/live")
    assert v["status"] == "running"
    assert v["eta_s"] == pytest.approx(500)
    assert v["eta_range"] is None
    assert v["pct"] == pytest.approx(37 / 250)


def test_view_late_flag_and_pct_at_stop(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=250))
    post(base + "/events", ev("progress", 2, T0, step=37, eta_s=1200,
                             stop_at=iso(T0 + 1000), pct_at_stop=0.4))
    clock.t = T0
    _, v = get(base + "/tasks/manos/live")
    assert v["eta_s"] == pytest.approx(1200)
    assert v["late"] is True
    assert v["pct_at_stop"] == pytest.approx(0.4)
    assert v["stop_at"] == iso(T0 + 1000)
    post(base + "/events", ev("progress", 3, T0, step=37, eta_s=600,
                             stop_at=iso(T0 + 1000), pct_at_stop=0.4))
    _, v = get(base + "/tasks/manos/live")
    assert v["late"] is False
    assert v["pct_at_stop"] == pytest.approx(0.4)


def test_view_without_eta_hint_keeps_old_estimate(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4))
    post(base + "/events", ev("progress", 2, T0 + 60, step=2, tool_calls=5))
    clock.t = T0 + 70
    _, v = get(base + "/tasks/manos/live")
    assert v["pct"] == pytest.approx(0.35)
    assert v["eta_s"] == pytest.approx(70 * 0.65 / 0.35)
    assert v["eta_range"] == [pytest.approx(130), pytest.approx(230)]
    assert v["stop_at"] is None
    assert v["late"] is False
    assert v["pct_at_stop"] is None


def test_start_prediction_uses_budget_not_similar(srv):
    base, _ = srv
    # history p50 is 200; a stated budget of 100 with calibration m=1.0 (no
    # done task in history has a budget) must predict 100, not 200.
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False,
                              steps_total=4, budget_s=100, step_budgets_s=[25, 25, 25, 25]))
    _, v = get(base + "/tasks/manos/live")
    assert v["pred_p50"] == pytest.approx(100.0)
    assert v["step_budgets"] == [25, 25, 25, 25]


def test_task_view_budget_path_pct_and_eta(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False,
                              steps_total=3, budget_s=240, step_budgets_s=[60, 60, 120]))
    post(base + "/events", ev("progress", 2, T0, step=3, tool_calls=5))
    clock.t = T0 + 60
    _, v = get(base + "/tasks/manos/live")
    assert v["pct"] == pytest.approx(0.5)
    # m=1.0: w=0.5, rate = 0.5*(60/120)+0.5 = 0.75, eta = 120*0.75 = 90
    assert v["eta_s"] == pytest.approx(90.0)
    assert v["eta_range"] is None
    assert v["similar_level"] == "budget"


def test_task_view_without_budget_uses_history(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4))
    post(base + "/events", ev("progress", 2, T0, step=2, tool_calls=5))
    clock.t = T0 + 100
    _, v = get(base + "/tasks/manos/live")
    assert v["step_budgets"] is None
    assert v["similar_level"] == "steps"  # old similar() path (history matches steps_total=4)
    assert v["pred_p50"] == 200.0  # similar() p50, not a budget


def test_manos_budget_s_alone_uses_history(srv):
    """manos tasks carry budget_s as a time cap, not an estimate: a task with
    only budget_s must go through the history path (start prediction from
    similar(), view via similar_level) and never the budget path."""
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False,
                              steps_total=4, budget_s=3600))
    post(base + "/events", ev("progress", 2, T0, step=2, tool_calls=5))
    clock.t = T0 + 100
    _, v = get(base + "/tasks/manos/live")
    assert v["step_budgets"] is None
    assert v["similar_level"] == "steps"  # history path, not "budget"
    assert v["pred_p50"] == 200.0  # similar() p50, not the 3600 s cap
    assert v["eta_s"] is not None
