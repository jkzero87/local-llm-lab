import argparse
import json
import sys
import time
import urllib.request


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


def main(argv=None):
    parser = argparse.ArgumentParser(description="tablero cli")
    parser.add_argument("--url", default="http://127.0.0.1:8097")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("line", help="print one-line status")
    w = sub.add_parser("watch", help="refresh table until Ctrl-C")
    w.add_argument("--interval", type=float, default=2)
    sub.add_parser("stats", help="print calibration stats per source")
    args = parser.parse_args(argv)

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
    main()
