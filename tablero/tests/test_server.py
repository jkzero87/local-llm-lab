import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from tablero.server import make_server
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
    assert v["eta_s"] is None


def test_task_view_overrun_false(srv):
    base, clock = srv
    post(base + "/events", ev("start", 1, T0, repo="es-audit", read_only=False, steps_total=4))
    post(base + "/events", ev("progress", 2, T0 + 60, step=2, tool_calls=5))
    clock.t = T0 + 70
    code, v = get(base + "/tasks/manos/live")
    assert code == 200
    assert v["overrun"] is False
    assert v["eta_s"] is not None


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
        assert body == {"sources": {"manos": {"n": 3, "median_abs_error_pct": 50.0, "within_50pct": 0.67}}}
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
        assert body == {"sources": {}}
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
