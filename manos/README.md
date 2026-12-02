# manos

MCP server (stdio) that lets Claude in the Claude desktop app hand one task at a time to the local agent (dsh headless + Inkling 2 Mini on Basalt :8093) and verify the result.

Tools: `stack_status`, `task_start(repo, prompt)`, `task_status(task_id)`, `task_report(task_id)`, `task_stop(task_id)`, `check(repo, command)`.

- dsh runs as `dsh --profile headless --patch dsh-basalt.overlay.yml --json --approval-policy never -` from the `~/deepseek-harness` source checkout, with `DSH_HOME=~/.local/share/deepseek-harness` (the desktop app's home: its `.env` supplies `LLAMACPP_LOCAL_API_KEY`, and each task's Session lands in its `sessions/`). The command lives in `config.toml`.
- The shipped headless profile uses the `workspace-write` sandbox rooted at the task repo. It does not load the desktop profile's local plugins (auto-continue, output-cap, recall, ...).
- Each task writes `runs/<task_id>/` (prompt.txt, transcript.jsonl, stderr.txt, report.txt, meta.json). The diff in a report is taken against the working tree as it was when the task started (`git stash create` snapshot), plus new untracked files.
- `check` runs without a shell; see `checker.py` for the allowlist.

Setup and tests:

```sh
python3 -m venv .venv && .venv/bin/pip install mcp pytest
.venv/bin/python -m pytest tests -q
.venv/bin/python client.py          # live end-to-end run against Basalt
```
