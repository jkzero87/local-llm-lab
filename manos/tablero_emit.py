"""Emit task progress pulses to the tablero service.

Stdlib only. Pulse.run() sends a "start" event, then polls a snapshot of the
task (via the injected snapshot callable) and emits "progress" events when the
observed state changes, ending with an "end" event once the task is no longer
running/stopping.
"""

import json
import urllib.parse
import re
import time
from datetime import datetime
from urllib import request

_PROMPT_RE = re.compile(r"STEP\s+(?:\d+|k)\s*/\s*(\d+)|STEPS\s*\(\s*(\d+)\s*\)", re.IGNORECASE)
_SCAN_RE = re.compile(r"STEP\s+(\d+)\s*/\s*(\d+)")


def prompt_steps(prompt):
    """Return the max N in the given prompt, or None."""
    if not isinstance(prompt, str):
        return None
    matches = [m.group(1) or m.group(2) for m in _PROMPT_RE.finditer(prompt)]
    if not matches:
        return None
    return max(int(n) for n in matches)


def scan_steps(path):
    """Return (step, n) of the match with the largest step, or (None, None)."""
    best = None
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except Exception:
        return (None, None)
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("type") not in ("text", "final"):
            continue
        text = obj.get("text")
        if not isinstance(text, str):
            continue
        for m in _SCAN_RE.finditer(text):
            step, n = int(m.group(1)), int(m.group(2))
            if best is None or step > best[0]:
                best = (step, n)
    if best is None:
        return (None, None)
    return best


def post_event(url, event, timeout=1.0):
    """POST the event as JSON; True on HTTP 200, False on any error."""
    try:
        data = json.dumps(event).encode("utf-8")
        req = request.Request(
            url.rstrip("/") + "/events",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None)
            if status is None:
                status = resp.getcode()
            return int(status) == 200
    except Exception:
        return False


class Pulse:
    def __init__(self, url, task_id, transcript, repo, read_only, model,
                 steps_total, budget_s, snapshot, prompt_chars=None, interval=5.0,
                 clock=time.time, sleep=time.sleep, post=post_event,
                 max_errors=12):
        self.prompt_chars = prompt_chars
        self.url = url
        self.task_id = task_id
        self.transcript = transcript
        self.repo = repo
        self.read_only = read_only
        self.model = model
        self.steps_total = steps_total
        self.budget_s = budget_s
        self.snapshot = snapshot
        self.interval = interval
        self.clock = clock
        self.sleep = sleep
        self.post = post
        self.max_errors = max_errors
        self.seq = 0
        self.prev_current = None

    def _send(self, kind, **fields):
        self.seq += 1
        ts = datetime.fromtimestamp(self.clock()).astimezone().isoformat(timespec="seconds")
        self.post(self.url, {
            "v": 1,
            "ts": ts,
            "source": "manos",
            "task_id": self.task_id,
            "seq": self.seq,
            "kind": kind,
            **fields,
        })

    def run(self):
        self._send("start", repo=self.repo, read_only=self.read_only,
                   model=self.model, steps_total=self.steps_total,
                   budget_s=self.budget_s, prompt_chars=self.prompt_chars)
        errors = 0
        while True:
            try:
                snap = self.snapshot()
            except Exception:
                errors += 1
                if errors >= self.max_errors:
                    return
                self.sleep(self.interval)
                continue
            if not isinstance(snap, dict):
                errors += 1
                if errors >= self.max_errors:
                    return
                self.sleep(self.interval)
                continue
            status = snap.get("status")
            tool_calls = snap.get("tool_calls")
            last_tool = snap.get("last_tool")
            if status not in ("running", "stopping"):
                self._send("end", status=status, tool_calls=tool_calls)
                return
            step, n = scan_steps(self.transcript)
            current = (tool_calls, last_tool, step)
            if (current != self.prev_current
                    and isinstance(tool_calls, int)
                    and tool_calls > 0):
                fields = {"tool_calls": tool_calls, "last_tool": last_tool}
                if step is not None:
                    fields["step"] = step
                    fields["steps_total"] = n
                self._send("progress", **fields)
            self.prev_current = current
            self.sleep(self.interval)


def tablero_get(url, path, timeout=1.0):
    """GET url.rstrip("/") + path; return the parsed JSON on HTTP 200, None otherwise."""
    try:
        req = request.Request(url.rstrip("/") + path)
        with request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None)
            if status is None:
                status = resp.getcode()
            if int(status) != 200:
                return None
            return json.loads(resp.read())
    except Exception:
        return None


def estimate_for(url, repo, read_only, steps_total, available_s, timeout=1.0):
    """Query the tablero estimate endpoint; return the estimate dict or None."""
    query = {"source": "manos", "repo": repo, "read_only": "1" if read_only else "0",
             "available_s": str(available_s)}
    if steps_total is not None:
        query["steps"] = str(steps_total)
    return tablero_get(url, "/estimate?" + urllib.parse.urlencode(query), timeout)


def fit_warning(estimate, available_s):
    """Return a warning string when tablero estimates the task will not fit, else None."""
    if not isinstance(estimate, dict) or estimate.get("fits") is not False:
        return None
    return f"estimate p75 {estimate['p75'] / 60:.1f} min exceeds the available {available_s / 60:.1f} min (based on {estimate['n']} similar tasks, level {estimate['level']})"


def wait_view(url, task_id, timeout_s, delta=1.0):
    """GET the tablero wait view for a task; return the view dict or None."""
    return tablero_get(url, f"/wait/manos/{task_id}?timeout={timeout_s}&delta={delta}", timeout=timeout_s + 10)
