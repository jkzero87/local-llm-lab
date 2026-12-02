# manos

MCP server (stdio) that lets Claude in the Claude desktop app hand one task at a time to the local agent (dsh headless + Inkling 2 Mini on Basalt :8093) and verify the result.

Tools: `stack_status`, `task_start(repo, prompt)`, `task_status(task_id)`, `task_report(task_id)`, `task_stop(task_id)`, `check(repo, command)`.

## How dsh runs

- Command (in `config.toml`): `dsh --profile headless --patch dsh-basalt.overlay.yml --json --permission-mode workspace-write --approval-policy never -`, with the prompt on stdin and the task repo as cwd.
- dsh runs from `~/deepseek-harness-worktrees/manos-runtime`, a detached worktree at `42e00a3b652825931abdfc534dffc709f8194ed5`, the commit the installed desktop app (0.2.2-rc.5 port) was built from, so `~/deepseek-harness` can change branches freely. After moving it, run `pnpm install && pnpm run build:artifacts` there and rebuild `landlock-run` (below).
- `DSH_HOME=~/.local/share/deepseek-harness`, the desktop app's home. Its `.env` supplies `LLAMACPP_LOCAL_API_KEY`, and each task's Session lands in its `sessions/`.
- `profiles/headless/package.json` lists the desktop profile's plugin packages and bundles, with `@deepseek-ai/dsh-headless` in place of `@deepseek-ai/dsh-web-app`. Install them with `dsh plugin --profile headless install` from the pinned worktree. `dsh-basalt.overlay.yml` copies the desktop's Basalt provider and its non-UI rows.
- Differences from the desktop: headless selects no agent preset, so tasks run on the base composition and not on `standard-light` (no `ask_user_question` or plan mode; subagent, goal and workflow tools are present). The host `tool-web` row also serves `web_search`. The `sandbox-policy` row is the headless bundle's own, which has no `~/.docker/buildx` grant.
- Every task runs under `bwrap --dev-bind / / --tmpfs /tmp` (`[dsh] wrapper` in `config.toml`) with `TMPDIR=/tmp`. dsh's file tools may write `/tmp` under `workspace-write` (`packages/sandbox/sandbox/src/roots.ts`), so the wrapper gives the whole task a private tmpfs there and nothing reaches the host `/tmp`. Repos under `/tmp` are refused while the wrapper is on.
- Ubuntu's AppArmor `bwrap-userns-restrict` forbids a second bwrap inside the wrapper, so dsh's sandbox falls back to Landlock: bash then writes only inside the repo and the private `/tmp`. The pinned worktree had no `landlock-run` prebuilt, so it was compiled from `native/system/packages/entry/src/main.c` with `gcc -std=c11 -Os -Wall -Wextra -Werror -s` into `native/system/packages/linux-x64/bin/landlock-run` (git-ignored). Without it, every bash call fails closed with `SANDBOX_UNAVAILABLE`; rebuild it whenever the worktree moves.

## Runs and limits

- Each task writes `runs/<task_id>/` (prompt.txt, transcript.jsonl, stderr.txt, report.txt, meta.json). The diff in a report is taken against the working tree as it was when the task started (`git stash create` snapshot), plus new untracked files.
- `meta.json` stores `deadline_ts` (start + `task_timeout_min`). Every server instance enforces it on startup and on every status or report call: it kills the process group and marks the task failed.
- `check` runs without a shell; see `checker.py` for the allowlist and the secret-file exclusions. `rg` comes from the venv's `ripgrep` wheel.

## Setup and tests

```sh
python3 -m venv .venv && .venv/bin/pip install mcp pytest ripgrep
.venv/bin/python -m pytest tests -q
.venv/bin/python client.py          # live end-to-end run against Basalt
```
