"""manos: MCP server (stdio) that lets Claude hand tasks to the local dsh agent.

Tools: stack_status, task_start, task_status, task_report, task_stop, check.
Configuration lives in config.toml next to this file; run state in runs/.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

MANOS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(MANOS_DIR))

from mcp.server.mcpserver import MCPServer  # noqa: E402

from checker import CheckRejected, run_check, validate  # noqa: E402
from tasks import TaskError, TaskManager  # noqa: E402


def load_config(path: Path = MANOS_DIR / "config.toml") -> dict:
    with path.open("rb") as handle:
        config = tomllib.load(handle)
    for key in ("allowed_repos", "basalt_url", "dsh", "report_cap_chars", "task_timeout_min"):
        if key not in config:
            raise SystemExit(f"manos: config.toml is missing {key!r}")
    return config


CONFIG = load_config()
TASKS = TaskManager(CONFIG, MANOS_DIR)

mcp = MCPServer(
    name="manos",
    instructions=(
        "manos hands coding tasks to Juan's local agent (dsh + Inkling 2 Mini on Basalt) and lets you verify the result. "
        "Flow: stack_status -> task_start(repo, prompt) -> poll task_status every 30-60 s -> task_report -> verify with check. "
        "Only one task runs at a time. Repos must be in allowed_repos. The local model is small: give one concrete, "
        "self-contained task per prompt with explicit file paths and a clear stop condition."
    ),
)


@mcp.tool()
def stack_status() -> dict:
    """Report whether Basalt (the local model server) is up, its model id, and GPU memory use."""
    result: dict = {"basalt_url": CONFIG["basalt_url"]}
    key_file = Path(os.path.expanduser(CONFIG.get("api_key_file", "~/.config/llama/api_key")))
    request = urllib.request.Request(CONFIG["basalt_url"].rstrip("/") + "/v1/models")
    try:
        request.add_header("Authorization", "Bearer " + key_file.read_text().strip())
    except OSError as error:
        result["key_error"] = f"cannot read api key file: {error.strerror}"
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            body = json.loads(response.read())
        result["basalt"] = "up"
        result["models"] = [m.get("id") for m in body.get("data", [])]
    except urllib.error.HTTPError as error:
        result["basalt"] = f"error HTTP {error.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        result["basalt"] = "down"
        result["error"] = str(getattr(error, "reason", error))
    try:
        gpu = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=10,
        )
        result["gpu_memory"] = gpu.stdout.strip() or gpu.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as error:
        result["gpu_memory"] = f"nvidia-smi failed: {error}"
    result["running_task"] = TASKS.running_task()
    return result


@mcp.tool()
def task_start(repo: str, prompt: str) -> dict:
    """Start one dsh agent task in an allowed repo and return its task_id at once.

    repo: absolute path, ~ path, or bare name of a repo in allowed_repos.
    prompt: the full task for the local agent. Refused while another task runs.
    """
    try:
        return TASKS.start(repo, prompt)
    except TaskError as error:
        return {"error": str(error), "allowed_repos": CONFIG["allowed_repos"]}


@mcp.tool()
def task_status(task_id: str) -> dict:
    """Return running/done/failed/stopped, elapsed seconds, tool-call count and last tool name."""
    try:
        return TASKS.status(task_id)
    except TaskError as error:
        return {"error": str(error)}


@mcp.tool()
def task_report(task_id: str) -> str:
    """Return the final assistant message, one line per tool call, and the repo's git diff --stat and diff since the task started.

    Long sections are cut and marked TRUNCATED; the whole report fits report_cap_chars.
    """
    try:
        return TASKS.report(task_id)
    except TaskError as error:
        return f"error: {error}"


@mcp.tool()
def task_stop(task_id: str) -> dict:
    """Kill the dsh process tree of a running task."""
    try:
        return TASKS.stop(task_id)
    except TaskError as error:
        return {"error": str(error)}


@mcp.tool()
def check(repo: str, command: str) -> str:
    """Run one read-only command in an allowed repo to verify a task's result.

    Allowed programs: git (status, diff, log, show), grep, rg, head, tail, wc, ls, cat, find
    (no -delete/-exec). `|` may join allowed programs; no ;, &&, redirection or subshells.
    No shell: unquoted globs are expanded inside the repo; paths must stay inside it.
    Secret-looking files (.env*, *key*, *secret*, *token*, *.pem, credentials*) are refused,
    dropped from globs, and excluded from recursive grep/rg and from find output.
    Output is capped at 8000 chars.
    """
    try:
        validated = validate(repo, command, CONFIG["allowed_repos"])
    except CheckRejected as error:
        return f"REJECTED: {error}"
    return run_check(validated, int(CONFIG.get("check_output_cap_chars", 8000)), float(CONFIG.get("check_timeout_s", 30)))


if __name__ == "__main__":
    mcp.run("stdio")
