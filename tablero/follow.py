"""follow.py - read a long job's log as it grows and turn its lines into progress.

Understands the progress lines of the es-reasoning-finetune jobs (scripts/run_baseline.py, scripts/train_lora.py):
  [2026-11-12T17:59:45] (638/750) id=213 en finish=stop ...       -> item 638 of 750 (workers: lines may be out of order)
  [2026-12-01T19:04:54] step 33/250 loss=0.582 ...                 -> training step 33 of 250
  [...] ...; done=0 this run=300 stop_at=18:45                     -> run start (items), cut-off time
  [...] arm=control steps=250 start=60 stop_at=None                -> run start (training)
  [...] resumed from <ck> at step 60/250                           -> resumed training
  [...] run finished: ... / stop_at 18:45 reached ... / --stop-after-step 70 reached
Lines without the "[timestamp]" prefix (e.g. bitsandbytes warnings) are ignored. Times come from the log lines,
not from the wall clock, so following a log late catches up correctly.
"""
import re
from collections import deque
from datetime import datetime, timedelta

_TS = re.compile(r"^\[(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\]\s*(.*)$")
_ITEM = re.compile(r"^\((\d+)/(\d+)\)\s")
_STEP = re.compile(r"^step (\d+)/(\d+)\b")
_RESUME = re.compile(r"\bresumed from .* at step (\d+)/(\d+)")
_ITEM_START = re.compile(r"\bthis run=(\d+)\b")
_TRAIN_START = re.compile(r"\barm=\S+ steps=(\d+) start=(\d+)\b")
_STOP_AT = re.compile(r"\bstop_at=(\d{1,2}):(\d{2})\b")
_END_DONE = re.compile(r"\brun finished\b")
_END_STOPPED = re.compile(r"\bstop_at \S+ reached\b|--stop-after-step \d+ reached")


def parse_line(line):
    """One log line -> an event dict, or None when the line carries no progress information."""
    m = _TS.match(line.rstrip("\n"))
    if not m:
        return None
    ts = datetime.fromisoformat(m.group(1))
    body = m.group(2)
    if (g := _ITEM.match(body)) or (g := _STEP.match(body)):
        return {"ts": ts, "kind": "progress", "done": int(g.group(1)), "total": int(g.group(2))}
    if g := _RESUME.search(body):
        return {"ts": ts, "kind": "start", "done": int(g.group(1)), "total": int(g.group(2)), "stop_at": None}
    if (g := _ITEM_START.search(body)) or (g2 := _TRAIN_START.search(body)):
        if g:
            done, total = 0, int(g.group(1))
        else:
            done, total = int(g2.group(2)), int(g2.group(1))
        s = _STOP_AT.search(body)
        stop_at = None
        if s:
            stop_at = ts.replace(hour=int(s.group(1)), minute=int(s.group(2)), second=0)
            if stop_at <= ts:
                stop_at += timedelta(days=1)
        return {"ts": ts, "kind": "start", "done": done, "total": total, "stop_at": stop_at}
    if _END_DONE.search(body):
        return {"ts": ts, "kind": "end", "status": "done"}
    if _END_STOPPED.search(body):
        return {"ts": ts, "kind": "end", "status": "stopped"}
    return None


class Tracker:
    """Progress state of one followed job. Feed it events from parse_line; read view()."""

    def __init__(self, window_s=900):
        self.window_s = window_s
        self.status = "running"
        self.done = 0
        self.total = None
        self.stop_at = None
        self.last_ts = None
        self.points = deque()  # (ts, done) inside the current run

    def feed(self, ev):
        if ev is None:
            return
        self.last_ts = ev["ts"]
        if ev["kind"] == "start":
            self.status = "running"
            self.done, self.total = ev["done"], ev["total"]
            if ev.get("stop_at") is not None:
                self.stop_at = ev["stop_at"]
            self.points.clear()  # a new run: the time before it says nothing about its speed
            self.points.append((ev["ts"], self.done))
        elif ev["kind"] == "progress":
            self.status = "running"
            self.total = ev["total"]
            self.done = max(self.done, ev["done"])
            self.points.append((ev["ts"], self.done))
            while len(self.points) > 2 and (ev["ts"] - self.points[0][0]).total_seconds() > self.window_s:
                self.points.popleft()
        elif ev["kind"] == "end":
            self.status = ev["status"]

    def rate(self):
        """Units per second over the recent window, or None when it cannot be told yet."""
        if len(self.points) < 2:
            return None
        (t0, d0), (t1, d1) = self.points[0], self.points[-1]
        dt = (t1 - t0).total_seconds()
        if dt <= 0 or d1 <= d0:
            return None
        return (d1 - d0) / dt

    def view(self):
        pct = self.done / self.total if self.total else None
        out = {"status": self.status, "done": self.done, "total": self.total, "pct": pct,
               "eta_s": None, "finish": None, "stop_at": self.stop_at, "pct_at_stop": None}
        if self.status != "running":
            out["eta_s"] = 0
            return out
        r = self.rate()
        if r is None or not self.total:
            return out
        eta = (self.total - self.done) / r
        out["eta_s"] = eta
        out["finish"] = self.last_ts + timedelta(seconds=eta)
        if self.stop_at is not None and out["finish"] > self.stop_at:
            left = (self.stop_at - self.last_ts).total_seconds()
            out["pct_at_stop"] = min(1.0, (self.done + r * max(left, 0)) / self.total)
        return out
