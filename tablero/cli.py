import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from tablero.follow import parse_line, Tracker

DEFAULT_URL = "http://127.0.0.1:8097"


def post_event(url, event, timeout=1.0):
    """POST the event as JSON to url/events; True on HTTP 200, False on any error."""
    try:
        data = json.dumps(event).encode("utf-8")
        req = urllib.request.Request(
            url.rstrip("/") + "/events",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None)
            if status is None:
                status = resp.getcode()
            return int(status) == 200
    except Exception:
        return False


def fmt_duration(x):
    if x is None:
        return "?"
    seconds = round(x)
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    return f"{hours}h{minutes % 60:02d}m"


def _pct_str(pct):
    if pct is None:
        return "?"
    return f"{round(pct * 100)}%"


def render_line(tasks):
    if tasks is None:
        return "tablero: off"
    if len(tasks) == 0:
        return "tablero: idle"
    segs = []
    for t in tasks:
        seg = f"{t.get('source')} > {t.get('repo')} {_pct_str(t.get('pct'))}"
        eta = t.get("eta_s")
        if eta is not None:
            seg += f" ~{fmt_duration(eta)}"
        else:
            seg += f" {fmt_duration(t.get('elapsed_s'))} elapsed"
        step = t.get("step")
        steps_total = t.get("steps_total")
        if step is not None and steps_total is not None:
            seg += f" ({step}/{steps_total})"
        segs.append(seg)
    return " | ".join(segs)


def render_table(tasks):
    if not tasks:
        return "no tasks"
    header = ["SOURCE", "REPO", "STATUS", "PCT", "ELAPSED", "ETA", "RANGE", "CALLS", "STEP", "TASK"]
    rows = []
    for t in tasks:
        pct = _pct_str(t.get("pct"))
        elapsed = fmt_duration(t.get("elapsed_s"))
        eta = t.get("eta_s")
        if eta is None:
            eta_str = "-"
        elif eta > 0:
            eta_str = f"~{fmt_duration(eta)}"
        else:
            eta_str = fmt_duration(eta)
        r = t.get("eta_range")
        range_str = "-" if not r else f"{fmt_duration(r[0])}-{fmt_duration(r[1])}"
        calls = t.get("tool_calls")
        calls_str = "-" if calls is None else str(calls)
        step = t.get("step")
        steps_total = t.get("steps_total")
        step_str = f"{step}/{steps_total}" if (step is not None and steps_total is not None) else "-"
        rows.append([
            str(t.get("source")),
            str(t.get("repo")),
            str(t.get("status")),
            pct,
            elapsed,
            eta_str,
            range_str,
            calls_str,
            step_str,
            str(t.get("task_id")),
        ])
    widths = [max(len(header[i]), *(len(row[i]) for row in rows)) for i in range(len(header))]
    lines = []
    for row in [header] + rows:
        lines.append("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip())
    return "\n".join(lines)


def fetch(url, path, timeout=2.0):
    try:
        with urllib.request.urlopen(url.rstrip("/") + path, timeout=timeout) as resp:
            return json.loads(resp.read())
    except Exception:
        return None


def _timestamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _finished_recent(tasks, n=5):
    finished = [t for t in tasks if t.get("status") not in (None, "running")]
    finished.sort(key=lambda t: t.get("end_ts") or t.get("start_ts") or 0, reverse=True)
    return finished[:n]


def render_stats(sources):
    if not sources:
        return "no calibrated tasks yet"
    return "\n".join(
        f"{src}: n={st['n']} median error {st['median_abs_error_pct']}% within50%={st['within_50pct']}"
        for src, st in sources.items())



def _read_complete_lines(state, path):
    """Read new bytes from the log; return only complete lines (newline-terminated).

    A trailing partial line is kept in state["pending"] and parsed once it is complete.
    """
    with open(path, "rb") as f:
        f.seek(state["pos"])
        chunk = f.read()
    state["pos"] += len(chunk)
    if not chunk:
        return []
    buf = state["pending"] + chunk.decode("utf-8", "replace")
    if buf.endswith("\n"):
        complete, state["pending"] = buf, ""
    else:
        nl = buf.rfind("\n")
        if nl == -1:
            state["pending"] = buf
            return []
        complete, state["pending"] = buf[:nl + 1], buf[nl + 1:]
    return [line for line in complete.splitlines() if line.strip()]


def follow(log, name=None, repo=None, url=DEFAULT_URL, poll=2.0, post=post_event,
            sleep=time.sleep, clock=time.time, max_polls=None):
    """Follow a long job's log and emit start/progress/end events to the tablero service.

    Returns 0 once the log carries an end line (in the live tail) or it is interrupted.

    The backlog (the lines already in the file when follow starts) is always fed to
    the tracker without sending events: a log that holds several runs appended one
    after another ends with an end line for an earlier run, so that line must not
    decide the outcome. Once the backlog is consumed, if the tracker reports
    done/stopped an end event is sent (after the start and the last progress) and 0
    is returned; otherwise the start and the last progress are sent and following
    continues live. max_polls, when set, stops the live loop after that many polls
    (used by tests; default None = never stop).
    """
    path = Path(log)
    name = name or path.stem
    tracker = Tracker()
    st = {"pos": 0, "pending": "", "seq": 0, "start_sent": False, "task_id": None,
          "last_progress_at": None, "last_done": None, "ended": False}
    pending_progress = None  # last progress of the backlog, sent once the backlog is done

    def send(kind, **fields):
        st["seq"] += 1
        fields = {k: v for k, v in fields.items() if v is not None}
        event = {"v": 1,
                 "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
                 "source": "job",
                 "task_id": st["task_id"],
                 "seq": st["seq"],
                 "kind": kind,
                 **fields}
        post(url, event)

    def iso_stop():
        return tracker.stop_at.isoformat(timespec="seconds") if tracker.stop_at else None

    def start_fields():
        fields = {"steps_total": tracker.total}
        if repo:
            fields["repo"] = repo
        if tracker.stop_at is not None:
            fields["stop_at"] = iso_stop()
        return fields

    def progress_fields():
        view = tracker.view()
        fields = {"step": tracker.done, "steps_total": tracker.total}
        if view.get("eta_s") is not None:
            fields["eta_s"] = view["eta_s"]
        if view.get("pct_at_stop") is not None:
            fields["pct_at_stop"] = view["pct_at_stop"]
        if tracker.stop_at is not None:
            fields["stop_at"] = iso_stop()
        return fields

    def handle(lines, catching_up):
        nonlocal pending_progress
        for line in lines:
            ev = parse_line(line)
            if ev is None:
                continue
            if st["task_id"] is None:
                st["task_id"] = f"{name}-{ev['ts'].strftime('%Y%m%d-%H%M%S')}"
            tracker.feed(ev)
            if catching_up:
                # backlog: never send events, never exit on end lines. Remember the
                # last progress to send once the backlog is consumed.
                if ev["kind"] != "end":
                    pending_progress = progress_fields()
                st["last_done"] = tracker.done
                continue
            if ev["kind"] == "end":
                send("end", status=ev["status"])
                st["ended"] = True
                return True
            if ev["kind"] == "start":
                if not st["start_sent"]:
                    send("start", **start_fields())
                    st["start_sent"] = True
                else:
                    # a new run: progress event with the new numbers, same task_id
                    send("progress", **progress_fields())
                    st["last_progress_at"] = clock()
                st["last_done"] = tracker.done
                continue
            # progress line
            if not st["start_sent"]:
                send("start", **start_fields())
                st["start_sent"] = True
            if tracker.done != st["last_done"]:
                now = clock()
                if st["last_progress_at"] is None or now - st["last_progress_at"] >= 5.0:
                    send("progress", **progress_fields())
                    st["last_progress_at"] = now
            st["last_done"] = tracker.done
        return False

    try:
        # catch-up: read everything available, never sleep
        while True:
            lines = _read_complete_lines(st, path)
            if not lines:
                break
            handle(lines, True)
        # backlog consumed: decide what the job looks like now
        if st["task_id"] is not None:
            send("start", **start_fields())
            st["start_sent"] = True
            if pending_progress is not None:
                send("progress", **pending_progress)
                pending_progress = None
            st["last_done"] = tracker.done
            if tracker.status in ("done", "stopped"):
                send("end", status=tracker.status)
                st["ended"] = True
                return 0
        # live tail
        polls = 0
        while not st["ended"]:
            sleep(poll)
            polls += 1
            if max_polls is not None and polls >= max_polls:
                return 0
            lines = _read_complete_lines(st, path)
            if not lines:
                continue
            handle(lines, False)
        return 0
    except KeyboardInterrupt:
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="tablero cli")
    parser.add_argument("--url", default=DEFAULT_URL)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("line", help="print one-line status")
    w = sub.add_parser("watch", help="refresh table until Ctrl-C")
    w.add_argument("--interval", type=float, default=2)
    sub.add_parser("stats", help="print calibration stats per source")
    f = sub.add_parser("follow", help="follow a long-job log and emit progress events")
    f.add_argument("log", help="the log file to follow")
    f.add_argument("--name", default=None, help="task name (default: the log file name without extension)")
    f.add_argument("--repo", default=None, help="repo to send in the start event")
    f.add_argument("--url", default=argparse.SUPPRESS, help="tablero URL (default: " + DEFAULT_URL + ")")
    f.add_argument("--poll", type=float, default=2.0, help="seconds between polls for new lines (default: 2)")
    args = parser.parse_args(argv)

    if args.cmd == "follow":
        try:
            return follow(args.log, name=args.name, repo=args.repo,
                         url=args.url, poll=args.poll)
        except OSError as e:
            print(f"tablero: {e}", file=sys.stderr)
            return 2

    if args.cmd == "stats":
        data = fetch(args.url, "/stats")
        sources = data.get("sources") if isinstance(data, dict) else None
        print(render_stats(sources))
        return

    if args.cmd == "line":
        data = fetch(args.url, "/tasks?active=1")
        if data is None or not isinstance(data, dict) or data.get("tasks") is None:
            print(render_line(None))
        else:
            print(render_line(data["tasks"]))
        return

    if args.cmd == "watch":
        try:
            while True:
                sys.stdout.write("\033[H\033[2J")
                print(_timestamp())
                active_data = fetch(args.url, "/tasks?active=1")
                active_tasks = active_data.get("tasks", []) if isinstance(active_data, dict) else []
                all_data = fetch(args.url, "/tasks")
                all_tasks = all_data.get("tasks", []) if isinstance(all_data, dict) else []
                recent = _finished_recent(all_tasks, 5)
                print(render_table(active_tasks + recent))
                time.sleep(args.interval)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    sys.exit(main())
