#!/usr/bin/env python3
# Usage: tools/dsh_usage.py [--days N]   (default N=60)
# Read-only feature inventory of DSH session logs. Same log discovery as
# tools/token_stats.py: ~/.local/share/deepseek-harness/sessions/*/*/session*.jsonl*
# (zstd), sessions with activity in the last N days. Prints tables and writes
# the full output to scratch/dsh_usage_out.txt. Never modifies any session log.
"""Which parts of dsh my sessions actually use.

For each session in the window (default last 60 days) it counts:
  1. tool calls by name (tool/call data.name; errors via tool/result isError)
  2. MCP tools (mcp__*) grouped by server prefix
  3. every event "type" with count and sessions (feature visibility)
  4. approvals: approval/asked + approval/decided (fields: id, toolName,
     callId, reason / outcome) and approval/policy values
  5. models/providers: model/selection and request/header config
  6. subagents: session delegationDepth>0 and agent-related tool calls
  7. plugins/presets: session agentPreset, agent-preset/selected, and any
     plugins/bundles keys on session / request/context events
Also reports image/attachment content blocks in user/assistant messages.
"""
import argparse
import glob
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HOME = Path.home()
SESS_GLOB = str(HOME / ".local/share/deepseek-harness/sessions/*/*/session*.jsonl*")
OUT_FILE = Path(__file__).resolve().parent.parent / "scratch" / "dsh_usage_out.txt"

# tools that would indicate subagent/team usage if ever called
AGENT_TOOLS = {
    "subagent", "subagent_fork", "list_agents", "wait_agent",
    "interrupt_agent", "send_message",
    "team_task_create", "team_task_get", "team_task_list", "team_task_update",
}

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
    return datetime.fromtimestamp(os.path.getmtime(path), timezone.utc)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--days", type=int, default=60)
    args = ap.parse_args()

    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)

    # accumulators
    tool_calls = Counter()                       # name -> calls
    tool_sessions = defaultdict(set)             # name -> session ids
    tool_errors = Counter()                      # name -> isError results
    mcp_servers = defaultdict(lambda: {"calls": 0, "errors": 0,
                                       "sessions": set(), "tools": Counter()})
    type_count = Counter()                       # event type -> count
    type_sessions = defaultdict(set)             # event type -> session ids
    asked = Counter()                            # approval/asked per toolName
    asked_total = 0
    decided_outcomes = Counter()
    decided_total = 0
    policies = Counter()
    model_sessions = defaultdict(set)            # "provider/model" -> session ids
    model_hdr_reqs = Counter()                   # request/header count per model
    model_sel_events = Counter()                 # model/selection count per model
    subagent_sessions = set()                    # delegationDepth>0 or agent tool call
    delegated_sessions = set()                   # delegationDepth>0 on session event
    agent_tool_calls = Counter()
    team_mode_sessions = set()
    preset_events = Counter()                    # session agentPreset values
    preset_selected = Counter()                  # agent-preset/selected values
    plugin_key_hits = Counter()                  # plugins/bundles keys on session/ctx events
    content_block_types = Counter()              # message content block types
    image_sessions = set()
    sessions = 0
    skipped = 0
    first = last = None

    for path in FILES:
        created = session_created(path)
        if created is None or created < cutoff:
            continue
        sessions += 1
        if first is None or created < first:
            first = created
        if last is None or created > last:
            last = created
        sid = Path(path).parent.name
        call_names = {}                          # callId -> tool name (this session)

        for ev in iter_events(path):
            t = ev.get("type", "")
            if not t:
                continue
            type_count[t] += 1
            type_sessions[t].add(sid)
            d = ev.get("data") or {}

            if t == "session":
                preset_events[ev.get("agentPreset") or "(none)"] += 1
                if (ev.get("delegationDepth") or 0) > 0:
                    subagent_sessions.add(sid)
                    delegated_sessions.add(sid)
                for k in ("plugins", "bundles", "plugin", "bundle"):
                    if k in ev:
                        plugin_key_hits[f"session.{k}"] += 1

            elif t == "request/context":
                for k in ("plugins", "bundles", "plugin", "bundle"):
                    if k in d:
                        plugin_key_hits[f"request/context.{k}"] += 1

            elif t == "request/header":
                cfg = (d.get("header") or {}).get("config") or {}
                if cfg.get("model"):
                    key = f"{cfg.get('provider', '?')}/{cfg['model']}"
                    model_sessions[key].add(sid)
                    model_hdr_reqs[key] += 1

            elif t == "model/selection":
                if d.get("model"):
                    key = f"{d.get('provider', '?')}/{d['model']}"
                    model_sessions[key].add(sid)
                    model_sel_events[key] += 1

            elif t == "tool/call":
                name = d.get("name") or "(unknown)"
                tool_calls[name] += 1
                tool_sessions[name].add(sid)
                if d.get("callId"):
                    call_names[d["callId"]] = name
                if name in AGENT_TOOLS:
                    agent_tool_calls[name] += 1
                    subagent_sessions.add(sid)

            elif t == "tool/result":
                msg = d.get("message") or {}
                cid = msg.get("toolCallId") or (msg.get("source") or {}).get("callId")
                name = call_names.get(cid, "(unmatched)")
                if msg.get("isError"):
                    tool_errors[name] += 1
                    if name.startswith("mcp__"):
                        parts = name.split("__")
                        mcp_servers[parts[1] if len(parts) > 1 else "(unknown)"]["errors"] += 1

            elif t == "approval/asked":
                asked_total += 1
                asked[d.get("toolName") or "(unknown)"] += 1

            elif t == "approval/decided":
                decided_total += 1
                decided_outcomes[d.get("outcome") or "(none)"] += 1

            elif t == "approval/policy":
                policies[d.get("policy") or "(none)"] += 1

            elif t == "agent-preset/selected":
                preset_selected[d.get("agentPreset") or "(none)"] += 1

            elif t == "team/mode":
                if d.get("enabled"):
                    team_mode_sessions.add(sid)

            elif t in ("user/message", "assistant/message"):
                blocks = d.get("content") or (d.get("message") or {}).get("content") or []
                for c in blocks:
                    if isinstance(c, dict):
                        bt = c.get("type") or "(none)"
                        content_block_types[bt] += 1
                        if bt in ("image", "file", "attachment", "input_image",
                                  "input_audio", "input_file"):
                            image_sessions.add(sid)

    # MCP call/error tallies (calls from tool_calls, errors from tool_errors)
    for name, n in tool_calls.items():
        if name.startswith("mcp__"):
            parts = name.split("__")
            server = parts[1] if len(parts) > 1 else "(unknown)"
            s = mcp_servers[server]
            s["calls"] += n
            s["tools"][name] += n
            s["sessions"] |= tool_sessions[name]

    out = []

    def p(line=""):
        out.append(line)
        print(line)

    p(f"DSH USAGE INVENTORY — last {args.days} days")
    p(f"window: {first} .. {last} (UTC)" if first else "window: empty")
    p(f"sessions scanned in window: {sessions} (of {len(FILES)} log files found)")
    p(f"log discovery: {SESS_GLOB} (zstd, read-only)")

    p("\n== 1. TOOL CALLS BY NAME (tool/call data.name; errors = tool/result isError) ==")
    p(f"{'tool':<42}{'calls':>8}{'sessions':>10}{'errors':>8}{'err%':>8}")
    for name, n in sorted(tool_calls.items(), key=lambda kv: -kv[1]):
        errs = tool_errors.get(name, 0)
        p(f"{name:<42}{n:>8}{len(tool_sessions[name]):>10}{errs:>8}"
          f"{(100.0 * errs / n if n else 0):>8.1f}")
    unmatched = tool_errors.get("(unmatched)", 0)
    p(f"(tool/results with no matching callId in-session: {unmatched} errors flagged)")

    p("\n== 2. MCP TOOLS (mcp__*) GROUPED BY SERVER PREFIX ==")
    if mcp_servers:
        p(f"{'server':<25}{'calls':>8}{'sessions':>10}{'errors':>8}{'err%':>8}")
        for server, s in sorted(mcp_servers.items(), key=lambda kv: -kv[1]["calls"]):
            p(f"{server:<25}{s['calls']:>8}{len(s['sessions']):>10}{s['errors']:>8}"
              f"{(100.0 * s['errors'] / s['calls'] if s['calls'] else 0):>8.1f}")
            for tool, n in sorted(s["tools"].items(), key=lambda kv: -kv[1]):
                errs = tool_errors.get(tool, 0)
                p(f"  {tool:<41}{n:>6}{len(tool_sessions[tool]):>8}{errs:>8}"
                  f"{(100.0 * errs / n if n else 0):>8.1f}")
    else:
        p("(no mcp__* tool calls found)")

    p("\n== 3. EVENT TYPES (count, sessions) ==")
    p(f"{'type':<40}{'count':>9}{'sessions':>10}")
    for t, c in type_count.most_common():
        p(f"{t:<40}{c:>9}{len(type_sessions[t]):>10}")

    p("\n== 4. APPROVALS ==")
    p(f"approval/asked events: {asked_total}")
    p(f"approval/decided events: {decided_total}")
    p("fields used — asked: data.id, data.toolName, data.callId, data.reason; "
      "decided: data.id, data.outcome")
    if asked:
        p("asked by toolName:")
        for name, n in asked.most_common():
            p(f"  {name:<30}{n:>6}")
    p("decided outcomes:")
    for o, n in decided_outcomes.most_common():
        p(f"  {o:<30}{n:>6}")
    p("approval/policy values (approval/policy data.policy):")
    for pol, n in policies.most_common():
        p(f"  {pol:<30}{n:>6}")

    p("\n== 5. MODELS / PROVIDERS (model/selection + request/header config) ==")
    p(f"{'provider/model':<70}{'sessions':>10}{'hdr reqs':>10}{'selections':>12}")
    for key, ss in sorted(model_sessions.items(), key=lambda kv: -len(kv[1])):
        p(f"{key:<70}{len(ss):>10}{model_hdr_reqs[key]:>10}{model_sel_events[key]:>12}")

    p("\n== 6. SUBAGENTS ==")
    p(f"sessions with delegationDepth>0 (session event field): {len(delegated_sessions)}")
    p(f"sessions that called agent/team tools {sorted(AGENT_TOOLS)}: "
      f"{len(subagent_sessions)}")
    if agent_tool_calls:
        for name, n in agent_tool_calls.most_common():
            p(f"  {name:<30}{n:>6}")
    p(f"sessions with team/mode enabled: {len(team_mode_sessions)}")
    p("note: agent tools (subagent, subagent_fork, list_agents, wait_agent, "
      "interrupt_agent, send_message, team_task_*) appear in request/header "
      "tool lists; counts above are actual tool/call invocations.")

    p("\n== 7. PLUGINS / BUNDLES / PRESETS ==")
    p("session event agentPreset values:")
    for v, n in preset_events.most_common():
        p(f"  {v:<30}{n:>6}")
    p("agent-preset/selected events:")
    for v, n in preset_selected.most_common():
        p(f"  {v:<30}{n:>6}")
    p("plugins/bundles keys on session or request/context events: "
      + (str(dict(plugin_key_hits)) if plugin_key_hits else "none found"))
    p("note: plugin/bundle names (e.g. @deepseek-ai/dsh-base) appear only inside "
      "free-text message content, not as structured fields; session events carry "
      "agentPreset, request/context carries provider/model/contextWindow only.")

    p("\n== EXTRA. MESSAGE CONTENT BLOCK TYPES (attachments/images check) ==")
    for bt, n in content_block_types.most_common():
        p(f"  {bt:<30}{n:>8}")
    p(f"sessions with image/attachment content blocks: {len(image_sessions)}")

    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"\nfull output: {OUT_FILE}", file=sys.stderr)


if __name__ == "__main__":
    main()
