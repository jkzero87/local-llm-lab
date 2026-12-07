import argparse
import json
import os
from datetime import datetime
from statistics import median
import re
import sys
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote

from tablero.estimate import stats, progress, eta, fits, similar, calibration, budget_view
from tablero.store import Store

MAX_WAIT_S = 180

LOCAL_ORIGIN_RE = re.compile(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$")

DEFAULT_ORIGINS = {"dsh-app://app"}


def allowed_origin(origin, extra):
    if LOCAL_ORIGIN_RE.match(origin) or origin in extra or origin in DEFAULT_ORIGINS:
        return origin
    return None


def view(task, history, now_ts):
    end_ts = task.get("end_ts")
    end_ts = end_ts if end_ts is not None else now_ts
    start_ts = task.get("start_ts")
    elapsed = max(end_ts - start_ts, 0) if start_ts is not None else 0
    sb = task.get("step_budgets")
    if sb:
        # The task carries its own step budgets: pct/eta come from them, not
        # from similar-task history. budget_s alone is a time cap (manos),
        # not an estimate, so such tasks stay on the history path. eta_range
        # stays None; overrun compares elapsed against 1.5 * B * m (B =
        # sum(step_budgets), m = calibration(history)) while running.
        m = calibration(history)
        pct, eta_b = budget_view(task, elapsed, m)
        B = float(sum(sb))
        overrun = bool(task.get("status") == "running" and B > 0
                       and elapsed > 1.5 * B * m)
        out = dict(task)
        out["elapsed_s"] = elapsed
        out["pct"] = pct
        out["overrun"] = overrun
        out["eta_s"] = eta_b
        out["eta_range"] = None
        out["similar_n"] = 0
        out["similar_level"] = "budget"
    else:
        found, level = similar(
            [t for t in history
             if not (t.get("source") == task.get("source") and t.get("task_id") == task.get("task_id"))],
            task)
        st = stats(found)
        pct = progress(task, elapsed, st)
        out = dict(task)
        out["elapsed_s"] = elapsed
        out["pct"] = pct
        overrun = bool(task.get("status") == "running" and st is not None and elapsed > st["p75"])
        out["overrun"] = overrun
        hint_eta_s = task.get("hint_eta_s")
        if task.get("status") == "running" and hint_eta_s is not None:
            hint_ts = task.get("hint_ts")
            elapsed_since_hint = (now_ts - hint_ts) if hint_ts is not None else 0
            out["eta_s"] = max(0.0, hint_eta_s - max(elapsed_since_hint, 0))
            out["eta_range"] = None
            if task.get("steps_total") and task.get("step") is not None:
                out["pct"] = min(task["step"] / task["steps_total"], 0.99)
        elif overrun:
            # Past p75 the p25/p75 range is behind elapsed (it would be [0, 0])
            # and eta_s must not freeze: keep a live estimate from pct while the
            # task still has progress signal; null only when pct < 0.1.
            out["eta_s"] = elapsed * (1 - pct) / pct if pct is not None and pct >= 0.1 else None
            out["eta_range"] = None
        else:
            out["eta_s"] = eta(elapsed, pct, st)
            out["eta_range"] = ([max(st["p25"] - elapsed, 0), max(st["p75"] - elapsed, 0)] if st and task.get("status") == "running" else None)
        out["similar_n"] = len(found)
        out["similar_level"] = level
    stop_at_ts = task.get("stop_at_ts")
    out["stop_at"] = (datetime.fromtimestamp(stop_at_ts).astimezone().isoformat(timespec="seconds")
                      if stop_at_ts is not None else None)
    eta_s = out["eta_s"]
    out["late"] = bool(stop_at_ts is not None and eta_s is not None and now_ts + eta_s > stop_at_ts)
    out["pct_at_stop"] = task.get("pct_at_stop")
    return out


def make_server(store, host="127.0.0.1", port=8097, now=time.time):
    cond = threading.Condition()
    extra = set(o.strip() for o in os.environ.get("TABLERO_ORIGINS", "").split(",") if o.strip())
    bad_seen = set()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _allowed_origin_header(self):
            origin = self.headers.get("Origin")
            if not origin:
                return None
            if allowed_origin(origin, extra):
                return origin
            if origin not in bad_seen:
                bad_seen.add(origin)
                print(f"tablero: origin not allowed: {origin}", file=sys.stderr, flush=True)
            return None

        def send_json(self, status, obj, extra_headers=None):
            body = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            headers = dict(extra_headers or {})
            if self.command == "GET":
                origin = self._allowed_origin_header()
                if origin:
                    headers["Access-Control-Allow-Origin"] = origin
                    headers["Vary"] = "Origin"
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def read_json_body(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            raw = self.rfile.read(length) if length > 0 else b""
            return json.loads(raw)

        def do_OPTIONS(self):
            self.send_response(204)
            origin = self._allowed_origin_header()
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Methods", "GET")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_POST(self):
            parts = urlsplit(self.path)
            if parts.path == "/events":
                self.handle_events()
            else:
                self.send_json(404, {"ok": False, "error": "not found"})

        def do_GET(self):
            parts = urlsplit(self.path)
            path = parts.path
            qs = parse_qs(parts.query)
            if path == "/tasks":
                self.handle_tasks(qs)
            elif path.startswith("/tasks/"):
                segs = path.split("/")
                if len(segs) == 4 and segs[2] and segs[3]:
                    self.handle_task_one(unquote(segs[2]), unquote(segs[3]))
                else:
                    self.send_json(404, {"ok": False, "error": "not found"})
            elif path == "/stats":
                self.handle_stats()
            elif path == "/estimate":
                self.handle_estimate(qs)
            elif path.startswith("/wait/"):
                segs = path.split("/")
                if len(segs) == 4 and segs[2] and segs[3]:
                    self.handle_wait(unquote(segs[2]), unquote(segs[3]), qs)
                else:
                    self.send_json(404, {"ok": False, "error": "not found"})
            elif path == "/stream":
                self.handle_stream()
            else:
                self.send_json(404, {"ok": False, "error": "not found"})

        def handle_events(self):
            try:
                body = self.read_json_body()
            except json.JSONDecodeError as e:
                return self.send_json(400, {"ok": False, "error": str(e)})
            except (ValueError, TypeError) as e:
                return self.send_json(400, {"ok": False, "error": str(e) or type(e).__name__})
            try:
                with cond:
                    new = store.ingest(body)
                    if new and body.get("kind") == "start":
                        task = store.task(body.get("source"), body.get("task_id"))
                        history = [t for t in store.tasks(now=now())
                                   if not (t.get("source") == task.get("source")
                                           and t.get("task_id") == task.get("task_id"))]
                        # Only step_budgets counts as a stated budget:
                        # budget_s alone is a time cap (manos), not an
                        # estimate, so it falls through to the history path.
                        sb = body.get("step_budgets_s")
                        B = float(sum(sb)) if isinstance(sb, list) and sb else None
                        if B and B > 0:
                            # The task states its own budget: predict from it,
                            # corrected by the observed actual/budget ratio.
                            store.set_prediction(task["source"], task["task_id"],
                                                 B * calibration(history))
                        else:
                            found, _level = similar(history, task)
                            st = stats(found)
                            if st:
                                store.set_prediction(task["source"], task["task_id"], st["p50"])
                    cond.notify_all()
            except (ValueError, KeyError, TypeError) as e:
                msg = str(e) or type(e).__name__
                return self.send_json(400, {"ok": False, "error": msg})
            return self.send_json(200, {"ok": True, "new": bool(new)})

        def handle_tasks(self, qs):
            active = qs.get("active", ["0"])[0] == "1"
            with cond:
                now_ts = now()
                tasks = store.tasks(active=active, now=now_ts)
                history = store.tasks(now=now_ts)
                views = [view(t, history, now_ts) for t in tasks]
            return self.send_json(200, {"tasks": views})

        def handle_task_one(self, source, task_id):
            with cond:
                task = store.task(source, task_id)
                if task is None:
                    return self.send_json(404, {"ok": False})
                v = view(task, store.tasks(now=now()), now())
            return self.send_json(200, v)

        def handle_stats(self):
            with cond:
                tasks = store.tasks(now=now())
            errors = {}
            by_method = {}
            for t in tasks:
                if t.get("status") != "done":
                    continue
                if t.get("pred_p50") is None:
                    continue
                if t.get("start_ts") is None or t.get("end_ts") is None:
                    continue
                actual = t["end_ts"] - t["start_ts"]
                if actual <= 0:
                    continue
                err = abs(actual - t["pred_p50"]) / actual * 100
                src = t.get("source")
                errors.setdefault(src, []).append(err)
                # method = "budget" when the task carried step budgets,
                # "history" when pred_p50 came from similar-task history
                # (budget_s alone is a time cap in manos, not an estimate).
                method = "budget" if t.get("step_budgets") else "history"
                by_method.setdefault((src, method), []).append(err)

            def summarize(errs):
                n = len(errs)
                return {"n": n,
                        "median_abs_error_pct": round(median(errs), 1),
                        "within_50pct": round(sum(1 for e in errs if e <= 50) / n, 2)}

            sources = {src: summarize(errs) for src, errs in errors.items() if errs}
            methods = {}
            for (src, method), errs in by_method.items():
                if not errs:
                    continue
                methods.setdefault(src, {})[method] = summarize(errs)
            return self.send_json(200, {"sources": sources, "methods": methods})

        def handle_estimate(self, qs):
            source = qs.get("source", [None])[0]
            repo = qs.get("repo", [None])[0]
            ro = qs.get("read_only", [None])[0]
            read_only = (ro == "1") if ro is not None else False
            steps_raw = qs.get("steps", [None])[0]
            steps_total = None
            if steps_raw not in (None, ""):
                try:
                    steps_total = int(steps_raw)
                except ValueError:
                    return self.send_json(400, {"ok": False, "error": "invalid steps"})
            avail_raw = qs.get("available_s", [None])[0]
            available_s = None
            if avail_raw not in (None, ""):
                try:
                    available_s = float(avail_raw)
                except ValueError:
                    return self.send_json(400, {"ok": False, "error": "invalid available_s"})
            query = {"source": source, "repo": repo, "read_only": read_only, "steps_total": steps_total}
            with cond:
                history = store.tasks(now=now())
                found, level = similar(history, query)
                st = stats(found)
            resp = {"n": len(found), "level": level,
                    "p25": st["p25"] if st else None,
                    "p50": st["p50"] if st else None,
                    "p75": st["p75"] if st else None,
                    "calls_p50": st["calls_p50"] if st else None,
                    "fits": (fits(st, available_s) if available_s is not None else None)}
            return self.send_json(200, resp)

        def handle_wait(self, source, task_id, qs):
            timeout_raw = qs.get("timeout", [None])[0]
            if timeout_raw is None:
                timeout = MAX_WAIT_S
            else:
                try:
                    timeout = min(float(timeout_raw), MAX_WAIT_S)
                except ValueError:
                    timeout = MAX_WAIT_S
            delta_raw = qs.get("delta", [None])[0]
            if delta_raw is None:
                delta = 0.10
            else:
                try:
                    delta = float(delta_raw)
                except ValueError:
                    delta = 0.10
            with cond:
                initial = store.task(source, task_id)
                if initial is None:
                    return self.send_json(404, {"ok": False})
                start = time.time()
                deadline = start + timeout
                v0 = view(initial, store.tasks(now=now()), now())
                reason = None
                v = v0
                while True:
                    task = store.task(source, task_id)
                    v = view(task, store.tasks(now=now()), now())
                    if v["status"] != v0["status"]:
                        reason = "status"
                        break
                    if delta < 1 and v["pct"] is not None and v["pct"] >= (v0["pct"] or 0) + delta:
                        reason = "progress"
                        break
                    remaining = deadline - time.time()
                    if remaining <= 0:
                        reason = "timeout"
                        break
                    cond.wait(min(remaining, 1.0))
                waited = time.time() - start
            return self.send_json(200, {**v, "reason": reason, "waited_s": waited})

        def handle_stream(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            origin = self._allowed_origin_header()
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.end_headers()
            while True:
                with cond:
                    views = [view(t, store.tasks(now=now()), now()) for t in store.tasks(active=True, now=now())]
                payload = "data: " + json.dumps({"tasks": views}) + "\n\n"
                try:
                    self.wfile.write(payload.encode())
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    return
                with cond:
                    cond.wait(2.0)

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


def main():
    parser = argparse.ArgumentParser(description="tablero HTTP service")
    parser.add_argument("--db", default=str(Path.home() / ".local/share/tablero/tablero.db"))
    parser.add_argument("--runs", default="/home/jkzero/local-llm-lab/manos/runs")
    parser.add_argument("--port", type=int, default=8097)
    args = parser.parse_args()
    db_path = Path(args.db)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with Store(db_path) as store:
        count = store.backfill_manos(args.runs)
        print(f"backfilled {count}", flush=True)
        server = make_server(store, host="127.0.0.1", port=args.port)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
