# tablero

Local monitor of agent tasks — manos, Claude Code and the dsh desktop app —
showing percent done, ETA and status. It is a small HTTP service bound to
127.0.0.1:8097 only (never exposed beyond localhost), backed by a SQLite
database at `~/.local/share/tablero/tablero.db`.

## Run the service

```sh
systemctl --user link /home/jkzero/local-llm-lab/tablero/tablero.service
systemctl --user enable --now tablero
```

Logs: `journalctl --user -u tablero -f`

The service also backfills `manos/runs` on startup.

## API

Base URL: `http://127.0.0.1:8097`

- `POST /events` — ingest one event (see format below). Returns `{ok, new}`.
- `GET /tasks` — all tasks (with percent, ETA, elapsed, overrun flag).
  `?active=1` returns only running tasks.
- `GET /tasks/<source>/<id>` — one task (404 if unknown).
- `GET /estimate?source=&repo=&read_only=&steps=&available_s=` — estimate
  duration percentiles (p25/p50/p75), median tool calls and whether a task
  fits `available_s`.
- `GET /wait/<source>/<id>?timeout=&delta=` — long-poll: returns once the
  task status changes, progress advances by `delta` (default 0.10), or
  `timeout` (default/max 180s) elapses. Response includes `reason` and
  `waited_s`.
- `GET /stream` — SSE stream of active tasks (2s refresh).

### Event format (v1)

Posted as JSON to `/events`. Required:

- `v`: must be `1`
- `ts`: ISO timestamp (local time)
- `source`: `manos` | `dsh` | `claude-code`
- `task_id`: non-empty string
- `seq`: integer (monotonic per task; re-sent seqs are ignored)
- `kind`: `start` | `progress` | `end`

Optional fields: `repo`, `model`, `read_only` (bool), `steps_total`, `step`,
`tool_calls`, `last_tool`, `budget_s`, and `status` (`running` | `done` |
`failed` | `stopped`, used with `end`; defaults to `done`).

## Producers

- **manos** — a pulse thread posts start/progress/end events when
  `[tablero]` is configured in `manos/config.toml` (`url`, `pulse_s`). If the
  service is down, posts fail silently and tasks run as usual.
- **Claude Code hooks** — install with
  `manos/.venv/bin/python3 tablero/claude_code/install.py`. This writes
  `UserPromptSubmit` / `PostToolUse` / `Stop` hooks and a statusLine into
  `~/.claude/settings.json` (the previous file is backed up next to it).
- **dsh desktop plugin** — `plugins/dsh-tablero`. In the app:
  Plugins -> Add plugin -> `/home/jkzero/local-llm-lab/plugins/dsh-tablero`,
  then restart the app.

## Screens

- `tablero.cli watch` / `tablero.cli line` — table / one-line status
  (`manos/.venv/bin/python3 -m tablero.cli watch`).
- dsh session-header chip (plugin client, one span per active session).
- Claude Code statusLine (from the installed hooks).

## Estimation

Similar tasks are matched from history (completed tasks with start/end)
using the filter levels in order: (source, repo, read_only, steps_total),
then (source, repo, read_only), then (source) — each needs at least 3
matches (`n>=3`), otherwise no estimate is produced. Percent done comes
from `STEP k/N` markers (blended with elapsed/p50) or, when no markers
exist, from tool calls vs the history median. ETA is `elapsed * (1 - pct) / pct`
(falls back to `p50 - elapsed` early). A task is flagged `overrun` when it
is still running and elapsed exceeds the p75 of similar tasks.

## CORS

Allowed origins: loopback/localhost HTTP origins plus `dsh-app://app`
(the desktop UI origin). Extra origins can be added via the
`TABLERO_ORIGINS` environment variable (comma-separated).

## Tests

```sh
manos/.venv/bin/python3 -m pytest -q tablero/tests
```
