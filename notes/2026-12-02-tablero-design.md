# tablero — design (approved 2026-12-02)

Graphical monitor of all agent work (dsh desktop agent, Claude Code, manos):
percent done, estimated time left, status, history. Branch: `tablero`.

## Findings that shape the design (verified file:line in ~/deepseek-harness)
- Slot registry: packages/client/ui-slots/src/index.ts:26 (`SlotMap`), :1266 (`register`).
  Packages join a slot with `ctx.slots.inject('<slot>', () => ctx.slots.register({...}, Component))`.
- Right sidebar tab types: packages/client/ui-sidebar-right/src/client/tab-registry.ts:253
  (`ctx.sidebarRightTabs.register(def)`); tab body goes in slot `sidebar.right.pane.tab`
  (contract/slots.ts:59).
- Session header chip slot `conversation.session.header.actions`: used by
  ui-agent-preset/src/client/index.ts:232 and ui-jobs/src/client/index.ts:38.
- Live-state pattern: ui-jobs/src/client/index.ts:44 reads `ctx.jobs.state` (pushed by host).
- External packages can ship a client half: `dsh.client` in package.json,
  packages/client/modules/src/client/manifest.ts:148-219.

## Service
`~/local-llm-lab/tablero`, Python stdlib only (http.server + sqlite3), bound to
127.0.0.1:8097. On start it backfills history from manos/runs/*/meta.json.

## Event format (v1)
{"v":1,"ts":"<iso>","source":"manos|dsh|claude-code","task_id":"...","seq":3,
 "kind":"start|progress|end","repo":"...","read_only":false,"model":"...",
 "steps_total":6,"step":2,"tool_calls":14,"last_tool":"bash",
 "status":"running|done|failed|stopped","budget_s":3600}
Fields optional by kind. Duplicate (source, task_id, seq) is ignored.

## API
- POST /events
- GET /tasks?active=1, GET /tasks/<id>  -> pct, eta_s, eta_range, status
- GET /estimate?source&repo&read_only&steps -> p50/p75 duration and calls, n similar
- GET /wait/<id>?timeout=180 -> returns on status change, +10 pct, or timeout
- GET /stream (SSE) for screens

## Producers
- manos: tasks.py sends start on launch, progress every ~5 s (from the transcript it
  already parses), end in _finish. 1 s timeout, fire-and-forget; backfill covers gaps.
  New tool `task_wait`. `task_start` warns (does not block) when p75 exceeds the
  available time (manos deadline or a given cut-off).
- Claude Code: hooks call `tablero-emit` (reads hook JSON on stdin):
  UserPromptSubmit=start, PostToolUse=progress, Stop/SubagentStop=end. Unit = one turn.
- dsh desktop: plugin `plugins/dsh-tablero`, server half observes session/turn/tool
  events and posts them.

## Screens
- dsh: client half of dsh-tablero: right-sidebar tab (task list) + header chip.
- Claude Code: statusLine -> `tablero line` ("manos > es-audit 42% ~2m"). Side panel mod later.
- Terminal: `tablero watch` (table refreshed from /stream).

## Estimation
- Similar = same source, repo, read_only, steps_total. Need n>=3; otherwise relax
  steps -> repo -> source. Still <3: show "no history" with elapsed and calls only.
- pct with "STEP k/N" markers: (k-1)/N + in-step progress capped at 90% of the step.
  Without markers: calls / median calls of similar, capped at 95%.
- ETA: pct<15% -> historical median - elapsed; else elapsed*(1-p)/p.
- Calibration: store predicted vs actual at end; `tablero stats` shows mean error.
- "Print STEP k/N before each step" goes as one line in the common agent rule base.

## Verification
manos `check` gets a GET-only `curl` restricted to http://127.0.0.1:8097 so the live
service is verified directly.

## Build order (one change at a time, each verified)
1. Service + backfill. 2. manos producer + task_wait + warning (+ check curl).
3. tablero watch. 4. Claude Code hooks + statusLine.
5. Read-only dsh task (unknowns below), then dsh-tablero.

## Unknowns
- Which session/turn/tool events a dsh server-side plugin can observe.
- How to build the client half outside the dsh monorepo.
- Whether the desktop webview may fetch 127.0.0.1:8097 (fallback: server half proxies).
- manos `check` splits on `|` even inside quotes (breaks grep "a\|b"). Small fix.
- Tokens: tracked later from Basalt logs; v1 uses time and tool calls.

## Resolved on 2026-12-02 (build day)
- dsh server plugins observe turns via ctx.on('session/event') filtering 'turn/start', 'tool/call', 'turn/end' (packages/core/session/src/types.ts:294,303); plugins/dsh-tablero reports only inside the desktop app (process.versions.electron) because manos already reports headless tasks.
- The client half is built with the harness preset from outside the monorepo: tsdown.config.ts imports clientBundle from ~/deepseek-harness/packages/client/tsdown.client.ts, keeps only the client config and overrides its entry; run the .bin/tsdown shim directly (it is a shell script, not JS).
- The desktop UI origin is dsh-app://app; tablero allows it by default (CORS).
- The remote bridge to this machine cuts tool calls at 140 s, so task_wait is capped at 120 s and waits for status changes only by default (delta=1.0).
- manos tests need manos/.venv/bin/python3; inside the task sandbox only the two bwrap-nesting tests fail. Repo facts and the task protocol live in AGENTS.md, which dsh loads automatically.
- Calibration: pred_p50 is stored at task start; GET /stats and `tablero.cli stats` report median absolute error per source.
- Corrected: headless manos tasks DO get the Inkling profile: manos/dsh-basalt.overlay.yml copies it as personaSuffix (headless selects no preset); manos/tests/test_profile_sync.py fails if the copy drifts from the preset.
