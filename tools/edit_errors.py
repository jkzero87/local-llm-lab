#!/usr/bin/env python3
# Usage: tools/edit_errors.py [--days N]   (default N=60)
# Read-only census of FAILED edit/apply_patch/write tool calls in DSH session
# logs. Same log discovery as tools/dsh_usage.py:
# ~/.local/share/deepseek-harness/sessions/*/*/session*.jsonl* (zstd), sessions
# with activity in the last N days. Groups error first-lines (normalizing paths,
# numbers, quoted snippets), profiles the failed call's arguments (sizes, keys,
# tabs / trailing spaces / CRLF in old_string), what the agent did next, and
# whether a later successful edit/write on the same file recovered the failure.
# Prints tables and writes the full output to scratch/edit_errors_out.txt.
# Never modifies any session log or any file outside scratch/.
"""Why do edit calls fail, and what does the agent do after a failure?

For every tool/result with isError true whose call was data.name in
{edit, apply_patch, write}:
  PART A.1  group by normalized first line of the error (table: group, count,
            one example)
  PART A.2  per group, two examples with: argument sizes (len old/new string,
            keys present), whitespace flags of old_string (tabs, trailing
            spaces, CRLF), and the next tool call (name + success)
  PART A.3  recovery: failed call followed within the next 3 tool calls by a
            successful edit/write on the same file_path (recovered vs not)
The same brief tables are produced for apply_patch and write.
"""
import argparse
import glob
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HOME = Path.home()
SESS_GLOB = str(HOME / ".local/share/deepseek-harness/sessions/*/*/session*.jsonl*")
OUT_FILE = Path(__file__).resolve().parent.parent / "scratch" / "edit_errors_out.txt"
TOOLS = ("edit", "apply_patch", "write")

FILES = sorted(set(glob.glob(SESS_GLOB)))


def iter_events(path):
    """Yield parsed events from one session log (zstd). Never writes."""
    try:
        proc = subprocess.run(
            ["timeout", "10", "zstd", "-dc", path],
            capture_output=True, timeout=15, check=True,
        )
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        return
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            continue


def session_created(path):
    """createdAt from the 'session' event, fallback file mtime (UTC)."""
    for ev in iter_events(path):
        if ev.get("type") == "session":
            ca = ev.get("createdAt")
            if isinstance(ca, (int, float)):
                ts = ca / 1000 if ca > 1e11 else ca
                return datetime.fromtimestamp(ts, timezone.utc)
            if isinstance(ca, str) and ca:
                try:
                    return datetime.fromisoformat(ca.replace("Z", "+00:00"))
                except ValueError:
                    pass
    return datetime.fromtimestamp(Path(path).stat().st_mtime, timezone.utc)


# ---------------------------------------------------------------- grouping ---

def normalize(text):
    """Normalize an error first line for grouping: quoted strings, numbers."""
    t = re.sub(r'"[^"]*"', "<s>", text)
    t = re.sub(r"'[^']*'", "<s>", t)
    t = re.sub(r"`[^`]*`", "<s>", t)
    t = re.sub(r"\d+", "N", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def classify(name, first):
    """Group label from the tool name and the normalized first line."""
    if "[sandbox: file access denied under" in first:
        mode = re.search(r"under (\S+) mode", first)
        return f"sandbox denied ({mode.group(1) if mode else '?'})"
    if name == "edit":
        if "old_string was not found in" in first:
            return "edit: old_string not found"
        if "old_string matched" in first and "times" in first:
            return "edit: ambiguous (multiple matches)"
        if "file changed since it was read" in first:
            return "edit: stale version (file changed since read)"
        if "must differ" in first:
            return "edit: args invalid (old_string == new_string)"
        if "must be a non-empty string" in first:
            return "edit: args invalid (empty/blank)"
    if name == "apply_patch":
        if "patch rejected before any change" in first:
            return "patch: rejected before any change"
        if "invalid patch at line" in first:
            return "patch: invalid format"
    return f"{name}: other -> {first[:90]}"


def patch_paths(text):
    """File paths touched by an apply_patch input (Update/Add/Delete File)."""
    return re.findall(r"\*\*\* (?:Update|Add|Delete) File: (\S+)", text or "")


def ws_flags(s):
    """Whitespace flags of a string: tabs, trailing spaces, CRLF."""
    if not isinstance(s, str):
        return None
    trailing = sum(1 for ln in s.split("\n") if ln != ln.rstrip())
    return {
        "tabs": "\t" in s,
        "trailing_ws": trailing > 0,
        "trailing_lines": trailing,
        "crlf": "\r\n" in s,
    }


def arg_sizes(args, name):
    """Sizes/keys of the failed call's arguments."""
    if not isinstance(args, dict):
        return {"keys": "(unparsed)", "sizes": ""}
    keys = ",".join(sorted(args.keys()))
    if name == "edit":
        old, new = args.get("old_string"), args.get("new_string")
        sizes = (f"old={len(old) if isinstance(old, str) else '?'} "
                 f"new={len(new) if isinstance(new, str) else '?'}")
    elif name == "write":
        c = args.get("content")
        sizes = f"content={len(c) if isinstance(c, str) else '?'}"
    else:
        i = args.get("input")
        sizes = f"input={len(i) if isinstance(i, str) else '?'}"
    return {"keys": keys, "sizes": sizes}


# ------------------------------------------------------------------ census ---

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--days", type=int, default=60)
    args = ap.parse_args()
    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)

    failures = []          # one dict per failed call, chronological per session
    sessions = 0
    for path in FILES:
        created = session_created(path)
        if created < cutoff:
            continue
        sessions += 1
        sid = Path(path).parent.name
        events = []        # ordered (type, data, time)
        call_at = {}       # callId -> (name, arguments-string, event index)
        for ev in iter_events(path):
            t = ev.get("type", "")
            if not t:
                continue
            d = ev.get("data") or {}
            idx = len(events)
            events.append((t, d, ev.get("time")))
            if t == "tool/call" and d.get("callId"):
                call_at[d["callId"]] = (d.get("name"), d.get("arguments"), idx)

        # results by callId (last one wins for status)
        result_at = {}
        for i, (t, d, _tm) in enumerate(events):
            if t != "tool/result":
                continue
            msg = d.get("message") or {}
            cid = msg.get("toolCallId") or (msg.get("source") or {}).get("callId")
            if cid:
                result_at[cid] = (i, msg)

        # tool/call order for "next call" and recovery window (call_at only
        # holds tool/call events, so every entry is a tool call)
        call_order = sorted(call_at, key=lambda c: call_at[c][2])

        for cid, (nm, argstr, cidx) in call_at.items():
            if nm not in TOOLS or cid not in result_at:
                continue
            ridx, msg = result_at[cid]
            if not msg.get("isError"):
                continue
            content = msg.get("content")
            if isinstance(content, list):
                txt = "".join(b.get("text", "") for b in content if isinstance(b, dict))
            else:
                txt = str(content or "")
            first = (txt.splitlines()[0].strip() if txt else "(empty result)")
            try:
                parsed = json.loads(argstr) if isinstance(argstr, str) else argstr
            except (json.JSONDecodeError, TypeError):
                parsed = None
            # next tool call after this one
            nxt = None
            for c2 in call_order:
                if call_at[c2][2] <= cidx:
                    continue
                nm2, argstr2, i2 = call_at[c2]
                res = result_at.get(c2)
                ok = None if res is None else (not res[1].get("isError"))
                nxt = {"name": nm2, "ok": ok}
                break
            # recovery: next 3 tool calls, successful edit/write on same file
            same_path = None
            if isinstance(parsed, dict):
                if nm in ("edit", "write"):
                    same_path = parsed.get("file_path")
                elif nm == "apply_patch":
                    ps = patch_paths(parsed.get("input") or "")
                    same_path = ps[0] if ps else None
            recovered = False
            window = []
            for c2 in call_order:
                if call_at[c2][2] <= cidx:
                    continue
                if len(window) >= 3:
                    break
                nm2, argstr2, _i2 = call_at[c2]
                res = result_at.get(c2)
                ok = res is not None and not res[1].get("isError")
                window.append(nm2)
                if not ok or nm2 not in ("edit", "write", "apply_patch"):
                    continue
                try:
                    a2 = json.loads(argstr2) if isinstance(argstr2, str) else argstr2
                except (json.JSONDecodeError, TypeError):
                    continue
                if not isinstance(a2, dict):
                    continue
                if nm2 == "apply_patch":
                    if same_path and same_path in patch_paths(a2.get("input") or ""):
                        recovered = True
                        break
                elif same_path and a2.get("file_path") == same_path:
                    recovered = True
                    break
            failures.append({
                "session": sid, "time": events[cidx][2], "tool": nm,
                "group": classify(nm, normalize(first)), "first": first,
                "full_len": len(txt), "args": parsed,
                "sizes": arg_sizes(parsed, nm),
                "ws": ws_flags(parsed.get("old_string")) if isinstance(parsed, dict) else None,
                "next": nxt, "window": window, "recovered": recovered,
                "same_path": same_path,
            })

    failures.sort(key=lambda f: f["time"] or 0)

    out = []

    def p(s=""):
        out.append(s)

    p(f"edit_errors.py — failed edit/apply_patch/write calls, last {args.days} days")
    p(f"sessions scanned: {sessions} (createdAt >= {cutoff:%Y-%m-%d})")
    p(f"failed calls: {Counter(f['tool'] for f in failures)}")

    for tool in TOOLS:
        fl = [f for f in failures if f["tool"] == tool]
        p(f"\n===== {tool}: {len(fl)} failed calls =====")
        if not fl:
            continue
        # A.1 group table
        groups = defaultdict(list)
        for f in fl:
            groups[f["group"]].append(f)
        p("\n-- A.1 groups (group | count | example first line) --")
        for g, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            p(f"  {len(items):4d}  {g}")
            p(f"        e.g. {items[0]['first'][:150]}")
        # A.2 two examples per group
        p("\n-- A.2 two examples per group --")
        for g, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            p(f"  [{g}] ({len(items)} total)")
            for f in items[:2]:
                a = f["args"] if isinstance(f["args"], dict) else {}
                ws = f["ws"]
                ws_s = ("n/a" if ws is None else
                        f"tabs={ws['tabs']} trailing_ws={ws['trailing_ws']}"
                        f"({ws['trailing_lines']} lines) crlf={ws['crlf']}")
                nx = f["next"]
                nx_s = ("(none after)" if nx is None else
                        f"{nx['name']} "
                        + ("(no result)" if nx["ok"] is None
                           else ("OK" if nx["ok"] else "ERROR")))
                ts = datetime.fromtimestamp((f["time"] or 0) / 1000,
                                            timezone.utc).strftime("%m-%d %H:%M")
                p(f"    - {ts} {f['session'][:24]}…")
                p(f"      args: keys={f['sizes']['keys']} | {f['sizes']['sizes']}")
                if tool == "edit":
                    p(f"      old_string ws: {ws_s}")
                p(f"      next call: {nx_s}")
                p(f"      err: {f['first'][:160]}")
        # A.3 recovery
        rec = sum(1 for f in fl if f["recovered"])
        p(f"\n-- A.3 recovery (successful edit/write on same file within next 3 calls) --")
        p(f"  recovered: {rec} / {len(fl)}   not recovered: {len(fl) - rec}")
        by_group = Counter((f["group"], f["recovered"]) for f in fl)
        for (g, r), n in sorted(by_group.items()):
            p(f"    {g}: {'recovered' if r else 'NOT recovered'} x{n}")

    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))
    print(f"\nfull output: {OUT_FILE}", file=sys.stderr)


if __name__ == "__main__":
    main()