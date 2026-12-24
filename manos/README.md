# manos

MCP server (stdio) that lets Claude in the Claude desktop app hand one task at a time to the local agent (dsh headless + Qwen4 35B-A3B NVFP4 on Basalt :8094) and verify the result.

Tools: `stack_status`, `task_start(repo, prompt, available_min, effort, wait_s, grant_dirs)`, `task_resume(task_id, prompt, grant_dirs, available_min, effort, wait_s)`, `task_status(task_id)`, `task_report(task_id)`, `task_wait(task_id)`, `task_final(task_id)`, `task_stop(task_id)`, `check(repo, command)`.

`dsh_sessions` / `dsh_session_timing` / `dsh_session_read` read the session logs of both apps — dsh (`~/.local/share/deepseek-harness/sessions`) and Rustia (`~/.local/share/dsh-rs/sessions`) — merged newest first, each row tagged with its app.

## How dsh runs

- Command (in `config.toml`): `dsh --profile headless --patch dsh-basalt.overlay.yml --json --permission-mode workspace-write --approval-policy never -`, with the prompt on stdin and the task repo as cwd.
- `effort` on `task_start`/`task_resume`: the headless profile has no reasoning-effort flag, so the `--patch` overlay is copied to `runs/<task_id>/overlay.yml` with the `agent-default-model` row's `reasoningEffort` replaced, for that task only. Valid values are the model's `reasoningEfforts` keys in the overlay; an unknown value is refused with the valid list. The value is recorded in the task's `meta.json`.
- dsh runs from `~/deepseek-harness-worktrees/manos-runtime`, a detached worktree at `42e00a3b652825931abdfc534dffc709f8194ed5`, the commit the installed desktop app (0.2.2-rc.5 port) was built from, so `~/deepseek-harness` can change branches freely. After moving it, run `pnpm install && pnpm run build:artifacts` there and rebuild `landlock-run` (below).
- `DSH_HOME=~/.local/share/deepseek-harness`, the desktop app's home. Its `.env` supplies `LLAMACPP_LOCAL_API_KEY`, and each task's Session lands in its `sessions/`.
- `profiles/headless/package.json` lists the desktop profile's plugin packages and bundles, with `@deepseek-ai/dsh-headless` in place of `@deepseek-ai/dsh-web-app`. Install them with `dsh plugin --profile headless install` from the pinned worktree. `dsh-basalt.overlay.yml` copies the desktop's Basalt provider and its non-UI rows.
- Composition: headless selects no agent preset (the headless bundle composes no preset roster), so the overlay's last section replicates the desktop's `standard-light` preset at root: system-prompt persona prefix and the desktop (Electron) suffix, `compaction-select` in place of `compaction-basic`, the host `tool-web` row as the preset's search-only row, a root `web-fetch-focus` row, and the goal, subagent, agent-team and workflow rows disabled. Measured 2026-12-02: the model gets the desktop's tools with identical schemas except `ask_user_question` (needs a user to answer). The system prompt lacks the desktop's web-GUI sections and tool-web's one-line `web_fetch` notice (that section comes only with tool-web's own `web_fetch`, which would collide with the focus one at root). The `sandbox-policy` row is the headless bundle's own, which has no `~/.docker/buildx` grant.
- Every task runs under `bwrap --dev-bind / / --tmpfs /tmp` (`[dsh] wrapper` in `config.toml`) with `TMPDIR=/tmp`. dsh's file tools may write `/tmp` under `workspace-write` (`packages/sandbox/sandbox/src/roots.ts`), so the wrapper gives the whole task a private tmpfs there and nothing reaches the host `/tmp`. Repos under `/tmp` are refused while the wrapper is on.
- Ubuntu's AppArmor `bwrap-userns-restrict` forbids a second bwrap inside the wrapper, so dsh's sandbox falls back to Landlock: bash then writes only inside the repo and the private `/tmp`. The pinned worktree had no `landlock-run` prebuilt, so it was compiled from `native/system/packages/entry/src/main.c` with `gcc -std=c11 -Os -Wall -Wextra -Werror -s` into `native/system/packages/linux-x64/bin/landlock-run` (git-ignored). Without it, every bash call fails closed with `SANDBOX_UNAVAILABLE`; rebuild it whenever the worktree moves.

## Config and read-only repos

- `config.toml` is re-read on every tool call, so edits (for example to `allowed_repos`) apply without restarting the Claude app. If the file stops parsing, the tools keep the last good config and add a `config_warning`.
- `read_only_repos` (now `~/deepseek-harness`, Juan's working checkout): `task_start` replaces the `--permission-mode` value with `[dsh] read_only_permission_mode` (`read-only`, the base bundle's preset with `sandbox: read-only`, `packages/bundle/base/cordis.patch.yml:269-270` in the pinned runtime). `check` accepts these repos too.
- manos writes nothing into a read-only repo: no snapshot objects and no index refresh (`GIT_OPTIONAL_LOCKS=0` on every git call). The report shows what the task actually did: the commits it made, the files those commits changed and the uncommitted changes at the end.

## Permission relay

Headless tasks run with `--approval-policy never`: there is no live approval channel, so a task that needs to write outside the repo just fails. `permission_denials` lists the denied paths, so Claude can see the wall.
- Only calls that FAILED are read (2026-12-17; before, any text a tool returned was scanned, so reading a source file that mentions `EACCES` produced dozens of false denials): the dsh sandbox marker `[sandbox: ...]`; a non-bash tool's error text; a bash call that exited non-zero; or, for a bash call that exited 0 (failing command before a pipe), only lines that END with `Permission denied`, `Operation not permitted` or `Read-only file system`. Paths come only from those lines, plus the `file_path` input of a denied file tool.
- `task_status` and `task_wait` carry the first 3 denials (no command, error clipped) and `permission_denials_total`; `task_final` and `task_report` carry all of them.
- Denied paths include RELATIVE ones (e.g. `'.git/FETCH_HEAD'` from a `git -C` fetch): they are resolved against the directory the command ran in — the `git -C <dir>` dir, a leading `cd <dir> &&`/`;`, or the task's repo — with `~` expanded; a denial whose path cannot be extracted at all is still reported with `path: null`, never dropped.
- Every entry carries a `suggested_grant`: the `git -C`/`cd` dir for paths resolved from one, otherwise the nearest existing parent directory of the denied path — that is the directory to pass to `task_resume` as a grant.
- A call whose ONLY denial lines contain one of `[grants].benign` (config.toml) is not reported: noise like bwrap's `unable to get credential storage lock` is not a wall the task needs a grant for, while real denials in the same transcript are. Each entry's `error` is the denial line(s) with one line of context before and after, clipped to 300 chars.

To get past it, Juan approves extra writable directories in the Claude chat, and Claude calls `task_resume(task_id, prompt, grant_dirs)`: the finished task is restarted under a new `task_id` in the same repo with `--session-id <old session>` (same dsh session, old transcript kept) and one `--add-dir <dir>` per grant, inserted before the final `-` of the dsh argv. The new task's meta records `resumed_from` and `grants`.

- Grants are per invocation: dsh applies `--add-dir` to one invocation only, so every resume must repeat the grants it needs.
- `task_start` takes `grant_dirs` too, so a task that is known to need a directory gets it from the start (same validation). `[grants.per_repo]` in `config.toml` lists default grants per repo (now `~/dsh-rs` -> `~/.cargo`, `~/.rustup`), added to every start and resume in that repo, never to a read-only repo.
- `validate_grants` refuses a grant that is not absolute or `~`, does not resolve to an existing directory, is not inside `$HOME`, is `$HOME` itself, or covers or sits inside a `[grants].deny` entry: `~`, `~/.ssh`, `~/.gnupg`, `~/.config/Claude`, `~/.config/claude-desktop`, `~/.dsh`, `~/.local/share/keyrings`, `/`.
- Flow: the task hits the wall -> `task_status` shows the denied paths -> Juan approves the directory in the chat -> Claude calls `task_resume` with that directory as a grant -> the resumed task writes there.

## Runs and limits

- Each task writes `runs/<task_id>/` (prompt.txt, transcript.jsonl, stderr.txt, report.txt, meta.json). The report's git part opens with `branch at start: X, branch at end: Y`, then lists `## Commits made during the task` (git log of `<start HEAD>..HEAD` on the branch current at the end; when HEAD moved to another branch, commits reachable from the final HEAD created since the task started), `## Files changed by those commits`, and `## Uncommitted changes at the end` (`git status --short`, `git diff --stat HEAD` and the full `git diff HEAD`, capped).
- `meta.json` stores `deadline_ts` (start + `task_timeout_min`). Every server instance enforces it on startup and on every status or report call: it kills the process group and marks the task failed.
- max-tokens recovery: a task whose final reason is `max-tokens` (the model ran out of output tokens mid-response, typically while drafting a big file) is resumed automatically in the same session with a "continue in small steps" message, up to `auto_continue_max` times per chain (default 2, 0 disables) — the pattern Qwen Code uses for truncated responses. The old meta gets `continued_as`, the new one `continued_from` and `auto_continue_count`; `task_status`, `task_wait`, `task_final` and `task_stop` on the old id follow the chain to the newest task. Until the continuation starts, the old task reads as `running`, so no caller sees a false `failed`.
- `task_status`/`task_final` carry `final_reason` (`completed`, `max-tokens`, ...). `task_wait` returns the `task_final` payload as soon as the task is finished (no second call), and while it runs it carries a `poll_hint`: call it again right away instead of ending the turn "waiting" (the failure mode the MCP Tasks proposal, SEP-1686, describes for agents that poll).
- `wait_s > 0` on `task_start`/`task_resume`: after starting, block like `task_wait` up to `min(wait_s, 110)` s; if the task finished in that time the `task_final` payload is returned instead of the start payload.
- When tablero's p75 estimate for similar past tasks exceeds the time budget (`available_min`, capped at `task_timeout_min`), the task still starts and the result carries a `warning` with the estimate; `force` is accepted but no longer changes anything.
- `check` runs without a shell; see `checker.py` for the allowlist and the secret-file exclusions. `rg` comes from the venv's `ripgrep` wheel.

## Journal

Every finished task (done/failed/stopped) appends exactly one plain-markdown entry to `~/local-llm-lab/notes/manos-log.md` (overridable with the `journal` config key): task id, status, elapsed, repo, effort, resumed_from, grants, the first real prompt line, up to 8 bash commands, the final text's first 300 chars, and the permission denials. It is written by manos itself in `_finish` — no model call — with a single append, and a journal error never fails the task (it is logged to the server's stderr instead).

Where time went in past runs: `python tools/measure_runs.py` (read-only over `runs/`).

## Setup and tests

```sh
python3 -m venv .venv && .venv/bin/pip install mcp pytest ripgrep
.venv/bin/python -m pytest tests -q
.venv/bin/python client.py          # live end-to-end run against Basalt
.venv/bin/python client.py --read-only-demo   # live read-only task in ~/deepseek-harness
```
