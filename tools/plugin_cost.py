#!/usr/bin/env python3
"""plugin_cost.py — per-bundle token, hook and mount cost for the desktop profile.

One row per bundle in ~/.local/share/deepseek-harness/profiles/desktop package.json
("dsh.profile.bundles", 20 bundles):

    bundle, version, tools (names), schema_tokens, prompt_tokens, hooks, mount_ms

Data sources (all read-only):
  * the profile package.json (bundle list) and each bundle's package.json (version);
  * a session-log capture of the wire request: the first `request/header` event's
    `header.tools` (the 26 tool schemas sent to the model) and the first
    `system/message` event's parts (the 18 assembled system-prompt sections).
    Default capture: scratch/plugin-cost-2/prev_session.jsonl — the log of session
    5783c5f5 the known 6,092 figure was measured from. Override with --log.
  * Basalt /tokenize (http://127.0.0.1:8094/tokenize, key from ~/.config/llama/api_key)
    — the same tokenizer/method that produced the 6,092 figure (each tool counted as
    json.dumps(tool), the system prompt as its assembled text). If Basalt is
    unreachable the script falls back to chars/4 and says so in the header line.

Attribution: each wire tool and each system-prompt section is mapped to the bundle
whose registration produced it. Citations below are file:line in the harness source
(~/deepseek-harness, 0.3.0-rc.3 = the running build) or in the plugin's installed lib.
mount_ms is "n/a" for every bundle: no component logs per-bundle mount/startup time
(cordis loader, app-boot, desktop logs and .plugin-manager logs checked — STEP 1d).

Usage:
    python3 tools/plugin_cost.py            # print the table
    python3 tools/plugin_cost.py --csv      # also write tools/plugin_cost.csv
"""

import argparse
import csv
import json
import pathlib
import re
import sys
import urllib.request

HOME = pathlib.Path.home()
PROFILE = HOME / ".local/share/deepseek-harness/profiles/desktop"
BUILD_TARGET = (HOME / "deepseek-harness/apps/desktop/.desktop-build/targets"
                "/linux-x64/dsh/node_modules")
DEFAULT_LOG = pathlib.Path(__file__).resolve().parent.parent / "scratch/plugin-cost-2/prev_session.jsonl"
TOKENIZE_URL = "http://127.0.0.1:8094/tokenize"
API_KEY_FILE = HOME / ".config/llama/api_key"
KNOWN_TOTAL = 6092  # fixed per-request cost of preset standard-light-qwen4 (1,401 prompt + 4,691 tools)

# ---------------------------------------------------------------------------
# Tool ownership: wire tool name -> (bundle, citation).
# Preset children (tool-bash, tool-fs, ...) are rows of the
# dsh-preset-standard-light bundle's cordis.patch.yml, so they fold into that row.
# ---------------------------------------------------------------------------
PRESET = "dsh-preset-standard-light"
TOOL_OWNER = {
    # dsh-free-search (profile dep, tgz 1.3.2-cooldown)
    "advanced_search": ("dsh-free-search", "node_modules/dsh-free-search/lib/index.js:4744 (defineTool name)"),
    "extra_search": ("dsh-free-search", "lib/toolbox.js:85 defineExtraSearch; registered lib/index.js:5049"),
    # dsh-recall (profile dep, tgz 0.1.1)
    "recall": ("dsh-recall", "node_modules/dsh-recall/lib/index.js:35-37"),
    "recall_index": ("dsh-recall", "node_modules/dsh-recall/lib/index.js:138-140"),
    # dsh-root-terminal (link dep)
    "run_as_root": ("dsh-root-terminal", "plugins/dsh-root-terminal/lib/index.js:12 (name), :50 (register)"),
    # dsh-base: global mcp-resources row, base/cordis.patch.yml:536 (not disabled by web-app)
    "list_mcp_resources": ("@deepseek-ai/dsh-base", "packages/mcp/mcp-resources/src/tools.ts:34-35; row base/cordis.patch.yml:536"),
    "list_mcp_resource_templates": ("@deepseek-ai/dsh-base", "packages/mcp/mcp-resources/src/tools.ts:44-45"),
    "read_mcp_resource": ("@deepseek-ai/dsh-base", "packages/mcp/mcp-resources/src/tools.ts:54-55"),
    # preset children (dsh-preset-standard-light/cordis.patch.yml, preset-standard-light-qwen4 at :217)
    "apply_patch": (PRESET, "packages/fs/tool-fs/src/apply-patch.ts:20-21 (tool-fs child)"),
    "ask_user_question": (PRESET, "packages/interaction/tool-ask-user/src/index.ts:39-40"),
    "bash": (PRESET, "packages/shell/tool-bash/src/index.ts:489-490, registered :665"),
    "edit": (PRESET, "packages/fs/tool-fs/src/edit.ts:78-79"),
    "glob": (PRESET, "packages/fs/tool-fs-search/src/glob.ts:324, registered :391"),
    "grep": (PRESET, "packages/fs/tool-fs-search/src/grep.ts:287, registered :363"),
    "job_kill": (PRESET, "packages/jobs/tool-jobs/src/index.ts:573-574"),
    "job_list": (PRESET, "packages/jobs/tool-jobs/src/index.ts:550-551"),
    "job_output": (PRESET, "packages/jobs/tool-jobs/src/index.ts:434-435"),
    "read": (PRESET, "packages/fs/tool-fs/src/read.ts:95-96"),
    "read_image": (PRESET, "packages/fs/tool-fs/src/read-image.ts:292-293"),
    "todo_write": (PRESET, "packages/todo/tool-todo/src/index.ts:179-180"),
    "write": (PRESET, "packages/fs/tool-fs/src/write.ts:65-66"),
    "web_search": (PRESET, "packages/web/tool-web/src/search.ts:357-358 applyWebSearchTool (preset tool-web child, fetch:false)"),
    # web_fetch: the preset's web-fetch-focus row shadows the global tool-web fetch
    "web_fetch": (PRESET, "plugins/dsh-preset-standard-light/lib/web-fetch-focus.mjs:363-371"),
    # mcp__biblioteca__*: dynamic MCP tools loaded by dsh-mcp-client (mcp-biblioteca child)
    "mcp__biblioteca__library_browse": (PRESET, "packages/mcp/mcp-client/src/tool-loading.ts:84-90 (namespace :17); preset mcp-biblioteca row cordis.patch.yml:226"),
    "mcp__biblioteca__library_open": (PRESET, "packages/mcp/mcp-client/src/tool-loading.ts:84-90; preset row :226"),
    "mcp__biblioteca__library_search": (PRESET, "packages/mcp/mcp-client/src/tool-loading.ts:84-90; preset row :226"),
}

# ---------------------------------------------------------------------------
# System-prompt section ownership: (regex on the part text, bundle, citation).
# The 18 parts arrive in assembly order; signatures are matched, order ignored.
# ---------------------------------------------------------------------------
SECTION_SIGS = [
    (r"^You are an AI agent powered by DeepSeek Harness\.", "@deepseek-ai/dsh-base",
     "packages/core/system-prompt/src/index.ts (identity section)"),
    (r"^You are a coding agent powered by the .* model\.", PRESET,
     "dsh-persona prefix, preset cordis.patch.yml:253-258"),
    (r"^Current mode: .*Enabled engines", "dsh-free-search",
     "node_modules/dsh-free-search/lib/index.js:5068 (section free-search:engines, order 500)"),
    (r"^Tokens prefixed with @", "@deepseek-ai/dsh-web-app",
     "packages/context/file-reference/src/index.ts; row web-app/cordis.patch.yml:104-105"),
    (r"^Check the \[exit code", PRESET, "packages/shell/tool-bash/src/index.ts (tool-bash child)"),
    (r"^Use the read tool", PRESET, "packages/fs/tool-fs/src/read.ts"),
    (r"^Read an existing file before overwriting", PRESET, "packages/fs/tool-fs/src/write.ts"),
    (r"^Read a file before editing", PRESET, "packages/fs/tool-fs/src/edit.ts"),
    (r"^Prefer apply_patch", PRESET, "packages/fs/tool-fs/src/apply-patch.ts"),
    (r"^Use the glob tool", PRESET, "packages/fs/tool-fs-search/src/glob.ts"),
    (r"^Use the grep tool", PRESET, "packages/fs/tool-fs-search/src/grep.ts"),
    (r"^Track every background job", PRESET, "packages/jobs/tool-jobs/src/index.ts"),
    (r"^web_search results are external", PRESET, "packages/web/tool-web/src/search.ts:416 (preset tool-web child)"),
    (r"^web_fetch returns external", "@deepseek-ai/dsh-base",
     "packages/web/tool-web/src/fetch.ts:542; global tool-web row base/cordis.patch.yml:530 re-enabled fetch:true by profile cordis.patch.yml:190"),
    (r"^## MCP resource servers", "@deepseek-ai/dsh-base",
     "packages/mcp/mcp-resources/src/index.ts:62-68; row base/cordis.patch.yml:536"),
    (r"^### MCP server: biblioteca", PRESET,
     "mcp-biblioteca child (dsh-mcp-client) server instructions; preset row :226"),
    (r"^Prefer showing the primary results", "@deepseek-ai/dsh-web-app",
     "packages/deliverables/deliverable-file-references/src/index.ts; row web-app/cordis.patch.yml:442-443"),
    (r"^QWEN4 PROFILE", PRESET, "dsh-persona suffix (electron branch), preset cordis.patch.yml:253-258"),
]

# ---------------------------------------------------------------------------
# Hook subscriptions (STEP 1c), as (table cell, citation) tuples.
# Frequencies: per step = every agent step; per event = every session event;
# per tool call/result = every tool execution; per approval = every approval
# gate; per request = every model request; per turn = every agent turn;
# once per session/agent = lifecycle.
# ---------------------------------------------------------------------------
HOOKS = {
    "@deepseek-ai/dsh-base": [],  # framework core: 0 ctx.on in lib; owns the event bus itself
    "@deepseek-ai/dsh-web-app": [],  # file-reference/deliverable children add sections only, no hooks
    "@deepseek-ai/dsh-desktop-host": [
        ("plugin-manager/operation:per-plugin-operation", "apps/desktop-host/src/operation-diagnostics.ts:19"),
        ("connection/request:per-connection-request", "apps/desktop-host/src/update-tasks.ts:34"),
    ],
    "dsh-output-cap": [("tools/post-execute:per-tool-call — DISABLED in profile, inactive", "lib/index.js:21")],
    PRESET: [
        # children of preset-standard-light-qwen4 (cordis.patch.yml:217+)
        ("agent/pre-step:per-step ×4 children", "biblioteca-cue lib/index.js:208; compaction-select lib/index.js:1508; plan-mode src/index.ts:236; agent-instructions src/index.ts:500"),
        ("agent/created:once-per-agent", "plan-mode src/index.ts:255"),
        ("session/event:per-event ×3 children", "compaction-select lib/index.js:1525; plan-mode src/index.ts:257; agent-instructions src/index.ts:492"),
        ("tools/result:per-tool-result", "agent-instructions src/index.ts:528"),
        ("agent/status:on-status-change", "compaction-select lib/index.js:1522"),
        ("agent/request-error:per-request-error", "compaction-select lib/index.js:1530"),
    ],
    "dsh-free-search": [
        ("tools/execute:per-tool-call", "lib/index.js:4303"),
        ("tools/result:per-tool-result", "lib/index.js:4344"),
        ("tools/post-execute:per-tool-call", "lib/parallel_fetch_tool.js:255"),
        ("session/event:per-event", "lib/research_host.js:201"),
        ("settings/document-updated:on-settings-change", "lib/index.js:3404"),
        ("locale/change:on-locale-change, UI", "lib/client.js:7393"),
    ],
    "dsh-recall": [("agent/pre-step:per-step", "lib/index.js:220")],
    "dsh-cite-sources": [
        ("tools/post-execute:per-tool-call", "lib/index.js:98"),
        ("agent/request:per-request", "lib/index.js:111"),
        ("llm/stream:per-stream", "lib/index.js:117"),
        ("agent/assistant-stream:per-assistant-message", "lib/index.js:139"),
        ("agent/turn-stopping:per-turn", "lib/index.js:147"),
    ],
    "dsh-vision-context": [
        ("system-prompt/assemble:per-prompt-assembly", "lib/index.js:59; also a dynamic runtime-context line (order 220), outside the fixed 6,092 scope"),
    ],
    "dsh-image-pricing": [],  # injects ["llm"] only; imageTokens consumed by the UI
    "dsh-read-edit-whitespace": [("tools/post-execute:per-tool-call", "lib/index.js:66")],
    "dsh-auto-continue": [
        ("session/event:per-event", "lib/index.js:116"),
        ("session/disposed:once-per-session", "lib/index.js:174"),
    ],
    "dsh-tablero": [("session/event:per-event", "lib/index.js:45; plus UI client")],
    "dsh-root-terminal": [],  # tool only; approval happens in its own terminal window, no ctx.on
    "dshmarket": [],  # skills + UI client; 0 server-side ctx.on
    "dsh-context": [
        ("agent/pre-step:per-step", "minified lib/index.js"),
        ("session/event:per-event", "minified lib/index.js; also prompt-prefix/prompt-suffix sections, empty by default (0 tokens)"),
    ],
    "dsh-rhine-lab-theme": [],  # UI theme + locale assets only
    "dsh-notify": [
        ("session/event:per-event", "lib/index.js:38"),
        ("session/disposed:once-per-session", "lib/index.js:56"),
        ("approval/request:per-approval", "lib/index.js:60"),
    ],
    "dsh-sandbox-hint": [("tools/post-execute:per-tool-call", "lib/index.js:80")],
    "dsh-auto-approve": [("approval/request:per-approval", "lib/index.js:202; writes ~/.local/share/deepseek-harness/auto-approve.log")],
}


def bundle_list():
    pkg = json.loads((PROFILE / "package.json").read_text())
    return pkg["dsh"]["profile"]["bundles"]


def bundle_version(name):
    for base in (PROFILE / "node_modules", BUILD_TARGET):
        p = base / name / "package.json"
        if p.exists():
            try:
                return json.loads(p.read_text()).get("version", "?")
            except (json.JSONDecodeError, OSError):
                pass
    return "?"


class Tokenizer:
    """Basalt /tokenize when reachable, else chars/4 (flagged in the header)."""

    def __init__(self):
        self.method = None
        self._key = None
        if API_KEY_FILE.exists():
            self._key = API_KEY_FILE.read_text().strip()
        self._probe()

    def _probe(self):
        try:
            self._basalt("")
            self.method = f"Basalt /tokenize ({TOKENIZE_URL})"
        except Exception as exc:  # noqa: BLE001 - fall back, say so
            self.method = f"chars/4 (Basalt unreachable: {exc})"

    def _basalt(self, text):
        req = urllib.request.Request(
            TOKENIZE_URL,
            data=json.dumps({"content": text}).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + (self._key or "")})
        resp = json.load(urllib.request.urlopen(req, timeout=30))
        return len(resp["tokens"])

    def count(self, text):
        if self.method.startswith("Basalt"):
            return self._basalt(text)
        return max(1, len(text) // 4)


def load_capture(log_path):
    """Return (tools, system_parts) from the first events carrying them."""
    tools = parts = None
    with open(log_path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if tools is None and ev.get("type") == "request/header":
                hdr = ev.get("data", {}).get("header", {})
                if isinstance(hdr.get("tools"), list) and hdr["tools"]:
                    tools = hdr["tools"]
            if parts is None and ev.get("type") == "system/message":
                content = ev.get("data", {}).get("message", {}).get("content")
                if isinstance(content, list):
                    parts = [p.get("text", "") for p in content if p.get("type") == "text"]
                elif isinstance(content, str) and content:
                    parts = [content]
            if tools is not None and parts is not None:
                break
    return tools, parts


def tool_name(tool):
    if isinstance(tool, dict):
        if "name" in tool:
            return tool["name"]
        fn = tool.get("function")
        if isinstance(fn, dict) and "name" in fn:
            return fn["name"]
    return "<unknown>"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--log", default=str(DEFAULT_LOG),
                    help="session JSONL capture with request/header tools + system/message parts "
                         "(default: %(default)s)")
    ap.add_argument("--csv", action="store_true",
                    help="also write tools/plugin_cost.csv")
    args = ap.parse_args()

    bundles = bundle_list()
    tools, parts = load_capture(pathlib.Path(args.log))
    if tools is None or parts is None:
        sys.exit(f"capture incomplete in {args.log}: "
                 f"{'no request/header tools' if tools is None else ''}"
                 f"{' ' if tools is None and parts is None else ''}"
                 f"{'no system/message parts' if parts is None else ''}")

    tok = Tokenizer()
    print(f"# tokenizer: {tok.method}")
    print(f"# capture: {args.log} — {len(tools)} tools, {len(parts)} system-prompt parts")

    # Per-tool schema tokens, attributed by name.
    schema_by_bundle = {b: 0 for b in bundles}
    tool_names_by_bundle = {b: [] for b in bundles}
    unattributed_tools = []
    for tool in tools:
        name = tool_name(tool)
        owner = TOOL_OWNER.get(name)
        tokens = tok.count(json.dumps(tool))
        if owner is None or owner[0] not in schema_by_bundle:
            unattributed_tools.append((name, tokens))
            continue
        schema_by_bundle[owner[0]] += tokens
        tool_names_by_bundle[owner[0]].append(name)

    # Per-section prompt tokens, attributed by signature.
    prompt_by_bundle = {b: 0 for b in bundles}
    unattributed_parts = []
    for part in parts:
        match = next(((sig, bundle, cite) for sig, bundle, cite in SECTION_SIGS
                      if re.search(sig, part)), None)
        tokens = tok.count(part)
        if match is None or match[1] not in prompt_by_bundle:
            unattributed_parts.append((part[:60], tokens))
            continue
        prompt_by_bundle[match[1]] += tokens

    # Table.
    header = ["bundle", "version", "tools", "schema_tokens", "prompt_tokens",
              "hooks (event:frequency)", "mount_ms"]
    rows = []
    for b in bundles:
        names = sorted(tool_names_by_bundle[b])
        # Table cells carry event:frequency only; file:line citations live in HOOKS above.
        hooks = "; ".join(cell for cell, _ in HOOKS.get(b, []))
        rows.append([b, bundle_version(b), ", ".join(names) if names else "—",
                     schema_by_bundle[b], prompt_by_bundle[b],
                     hooks if hooks else "—", "n/a"])

    def render(rows, header):
        widths = [max(len(str(r[i])) for r in [header] + rows) for i in range(len(header))]
        def line(cells):
            return " | ".join(str(c).ljust(w) for c, w in zip(cells, widths))
        out = [line(header), "-+-".join("-" * w for w in widths)]
        out += [line(r) for r in rows]
        return "\n".join(out)

    total_schema = sum(schema_by_bundle.values())
    total_prompt = sum(prompt_by_bundle.values())
    rows.append(["TOTAL", "", f"{len(tools)} tools", total_schema, total_prompt, "", ""])
    print(render(rows, header))

    total = total_schema + total_prompt
    tol = KNOWN_TOTAL * 0.05
    print(f"\nTOTAL schema_tokens + prompt_tokens = {total}")
    if abs(total - KNOWN_TOTAL) <= tol:
        print(f"reconciliation: {total} is within 5% of {KNOWN_TOTAL:,} (tolerance ±{tol:.0f}) — OK")
    else:
        print(f"reconciliation: {total} differs from {KNOWN_TOTAL:,} by more than 5% — MISSING/EXTRA:")
        for name, t in unattributed_tools:
            print(f"  unattributed tool: {name} ({t} tokens)")
        for text, t in unattributed_parts:
            print(f"  unattributed prompt part: {text!r} ({t} tokens)")

    joined_tokens = tok.count("\n\n".join(parts))
    print(f"reference: the joined system prompt tokenizes to {joined_tokens} as one text "
          f"(the 6,092 method); per-part attribution sums to {total_prompt} — "
          f"section-boundary tokenization accounts for the difference")

    if args.csv:
        out = pathlib.Path(__file__).resolve().parent / "plugin_cost.csv"
        with open(out, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(header)
            w.writerows(rows)
        print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
