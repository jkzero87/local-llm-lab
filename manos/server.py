"""manos: MCP server (stdio) that lets Claude hand tasks to the local dsh agent.

Tools: stack_status, task_start, task_resume, task_status, task_report, task_stop, check.
Configuration lives in config.toml next to this file and is re-read on every tool call;
run state in runs/.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

MANOS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(MANOS_DIR))

from mcp.server.mcpserver import MCPServer  # noqa: E402

from checker import CheckRejected, resolve_repo, run_check, validate  # noqa: E402
from tasks import TaskError, TaskManager  # noqa: E402
from tablero_emit import estimate_for, fit_warning, prompt_steps, wait_view  # noqa: E402


CONFIG_PATH = MANOS_DIR / "config.toml"


class ConfigError(ValueError):
    """config.toml cannot be read or lacks a required key."""


def load_config(path: Path | None = None) -> dict:
    try:
        with (path or CONFIG_PATH).open("rb") as handle:
            config = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"cannot read config.toml: {error}") from error
    for key in ("allowed_repos", "basalt_url", "dsh", "report_cap_chars", "task_timeout_min"):
        if key not in config:
            raise ConfigError(f"config.toml is missing {key!r}")
    config.setdefault("read_only_repos", [])
    return config


try:
    CONFIG = load_config()
except ConfigError as error:
    raise SystemExit(f"manos: {error}") from error
CONFIG_WARNING: str | None = None
TASKS = TaskManager(CONFIG, MANOS_DIR)


def reload_config() -> None:
    """Re-read config.toml (called by every tool), so edits apply without restarting the server.

    A broken file keeps the last good config and sets CONFIG_WARNING, which the tools report.
    """
    global CONFIG, CONFIG_WARNING
    try:
        CONFIG = load_config()
        CONFIG_WARNING = None
    except ConfigError as error:
        CONFIG_WARNING = f"{error}; using the last good config"
    TASKS.config = CONFIG


def _warn(result):
    if CONFIG_WARNING is None:
        return result
    if isinstance(result, dict):
        return {**result, "config_warning": CONFIG_WARNING}
    return f"config_warning: {CONFIG_WARNING}\n{result}"


def _repos() -> dict:
    return {"allowed_repos": CONFIG["allowed_repos"], "read_only_repos": CONFIG["read_only_repos"]}

mcp = MCPServer(
    name="manos",
    instructions=(
        "manos hands coding tasks to Juan's local agent (dsh + Qwen4 35B-A3B on Basalt) and lets you verify the result. "
        "Flow: stack_status -> task_start(repo, prompt) -> task_wait (blocks up to 120 s, returns status, percent and ETA; repeat while running) -> task_final (or task_report for the full call log) -> verify with check. "
        "Only one task runs at a time. Repos must be in allowed_repos or read_only_repos; in a read-only repo the "
        "agent can read and run commands but cannot write files. The local model is small: give one concrete, "
        "self-contained task per prompt with explicit file paths and a clear stop condition. task_start refuses a task whose estimated p75 duration exceeds the available time; split it, pass available_min, or retry with force=true. "
        "task_resume(task_id, prompt, grant_dirs) continues a finished task in the same dsh session: grant_dirs are extra writable directories Juan approved in the chat for that task; the grants last for that invocation only and must be repeated on every resume."
    ),
)


@mcp.tool()
def stack_status() -> dict:
    """Report whether Basalt (the local model server) is up, its model id, and GPU memory use."""
    reload_config()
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
    result.update(_repos())
    return _warn(result)


@mcp.tool()
def task_start(repo: str, prompt: str, available_min: float | None = None, force: bool = False) -> dict:
    """Start one dsh agent task in an allowed repo and return its task_id at once.

    repo: absolute path, ~ path, or bare name of a repo in allowed_repos or read_only_repos.
    A repo in read_only_repos runs with dsh's read-only permission preset: reads and commands work, writes are refused.
    prompt: the full task for the local agent. Refused while another task runs.
    available_min: time you can give this task (default and cap: task_timeout_min).
    If tablero estimates (p75 of similar past tasks) that it will not fit, the task is NOT started
    and a warning is returned; force=true starts it anyway.
    """
    reload_config()
    estimate = warning = None
    tablero = CONFIG.get("tablero") or {}
    if tablero.get("url"):
        try:
            repo_path = resolve_repo(repo, [*CONFIG["allowed_repos"], *CONFIG["read_only_repos"]])
        except CheckRejected:
            repo_path = None
        if repo_path is not None:
            available_s = float(CONFIG["task_timeout_min"]) * 60
            if available_min is not None:
                available_s = min(available_s, float(available_min) * 60)
            read_only = repo_path in TASKS._read_only_paths()
            estimate = estimate_for(tablero["url"], repo_path.name, read_only, prompt_steps(prompt), available_s)
            warning = fit_warning(estimate, available_s)
            if warning and not force:
                return _warn({"started": False, "warning": warning, "estimate": estimate,
                              "hint": "split the task, pass available_min, or call again with force=true"})
    try:
        result = TASKS.start(repo, prompt)
    except TaskError as error:
        return _warn({"error": str(error), **_repos()})
    if estimate is not None:
        result["estimate"] = estimate
    if warning:
        result["warning"] = warning
    return _warn(result)


@mcp.tool()
def task_resume(task_id: str, prompt: str, grant_dirs: list[str] = [], available_min: float | None = None) -> dict:
    """Resume a finished task in the same dsh session with extra writable directories.

    task_id: the finished task to resume; it must not be running and must have a session_id.
    prompt: the follow-up instruction for the local agent; the old transcript stays in the session.
    grant_dirs: extra writable directories for this invocation only (dsh --add-dir). They must have
    been approved by Juan in the chat for this task. Grants last for this invocation only: repeat
    them on every resume. Each must be an existing directory inside $HOME, not $HOME itself, and
    must not cover or sit inside a [grants].deny entry.
    available_min: optional time budget for the fit estimate; when the estimated p75 duration
    exceeds it a warning is returned, but the task still starts.
    """
    reload_config()
    grant_dirs = list(grant_dirs)
    estimate = warning = None
    tablero = CONFIG.get("tablero") or {}
    if tablero.get("url"):
        try:
            repo_path = resolve_repo(TASKS._read_meta(task_id)["repo"], [*CONFIG["allowed_repos"], *CONFIG["read_only_repos"]])
        except (CheckRejected, TaskError):
            repo_path = None
        if repo_path is not None:
            available_s = float(CONFIG["task_timeout_min"]) * 60
            if available_min is not None:
                available_s = min(available_s, float(available_min) * 60)
            read_only = repo_path in TASKS._read_only_paths()
            estimate = estimate_for(tablero["url"], repo_path.name, read_only, prompt_steps(prompt), available_s)
            warning = fit_warning(estimate, available_s)
    try:
        result = TASKS.resume(task_id, prompt, grant_dirs)
    except TaskError as error:
        return _warn({"error": str(error), **_repos()})
    if estimate is not None:
        result["estimate"] = estimate
    if warning:
        result["warning"] = warning
    return _warn(result)


@mcp.tool()
def task_status(task_id: str) -> dict:
    """Return running/done/failed/stopped, elapsed seconds, tool-call count and last tool name."""
    reload_config()
    try:
        return _warn(TASKS.status(task_id))
    except TaskError as error:
        return _warn({"error": str(error)})


@mcp.tool()
def task_wait(task_id: str, timeout_s: float = 120, delta: float = 1.0) -> dict:
    """Block until the task changes status or timeout_s passes (max 120 s: the remote bridge to this machine cuts calls at 140 s).

    delta: also return early when progress advances this much (0-1); default 1.0 = only on status change or timeout.

    Returns status, pct (0-1), eta_s, eta_range, elapsed_s, tool_calls, step, steps_total, overrun, reason
    and source ("tablero", or "manos" when tablero is unreachable). Use it instead of polling task_status.
    """
    reload_config()
    timeout_s = max(1.0, min(float(timeout_s), 120.0))
    url = (CONFIG.get("tablero") or {}).get("url")
    if url:
        view = wait_view(url, task_id, timeout_s, delta)
        if view is not None:
            keys = ("status", "pct", "eta_s", "eta_range", "elapsed_s", "tool_calls", "step", "steps_total", "overrun", "reason")
            denials = view.get("permission_denials")
            if denials is None:
                # Tablero's wait view may not carry it: read it from the task itself.
                denials = TASKS.status(task_id).get("permission_denials", [])
            return _warn({"task_id": task_id, **{k: view.get(k) for k in keys},
                          "permission_denials": denials or [], "source": "tablero"})
    deadline = time.time() + timeout_s
    while True:
        try:
            status = TASKS.status(task_id)
        except TaskError as error:
            return _warn({"error": str(error)})
        if status["status"] != "running":
            return _warn({**status, "reason": "status", "source": "manos"})
        remaining = deadline - time.time()
        if remaining <= 0:
            return _warn({**status, "reason": "timeout", "source": "manos"})
        time.sleep(min(5.0, remaining))


@mcp.tool()
def task_report(task_id: str) -> str:
    """Return the final assistant message, one line per tool call, and the repo's git diff --stat and diff since the task started.

    Long sections are cut and marked TRUNCATED; the whole report fits report_cap_chars.
    """
    reload_config()
    try:
        return _warn(TASKS.report(task_id))
    except TaskError as error:
        return _warn(f"error: {error}")


@mcp.tool()
def task_final(task_id: str) -> dict:
    """Return only the final assistant message (up to 6000 chars: first 1500 + last 4500 when longer, the omitted middle marked), the commits made during the task and uncommitted tracked changes. Cheaper than task_report when you do not need the per-call log."""
    reload_config()
    try:
        return _warn(TASKS.final(task_id))
    except TaskError as error:
        return _warn({"error": str(error)})


@mcp.tool()
def task_stop(task_id: str) -> dict:
    """Kill the dsh process tree of a running task."""
    reload_config()
    try:
        return _warn(TASKS.stop(task_id))
    except TaskError as error:
        return _warn({"error": str(error)})


@mcp.tool()
def check(repo: str, command: str) -> str:
    """Run one read-only command in a repo from allowed_repos or read_only_repos to verify a task's result.

    Allowed programs: git (status, diff, log, show), grep, rg, head, tail, wc, ls, cat, find,
    curl (GET http://127.0.0.1:8097/tasks... or /estimate... or /stats... only; quote URLs that contain &)
    (no -delete/-exec). `|` may join allowed programs; no ;, &&, redirection or subshells.
    No shell: unquoted globs are expanded inside the repo; paths must stay inside it.
    Secret-looking files (.env*, *key*, *secret*, *token*, *.pem, credentials*) are refused,
    dropped from globs, and excluded from recursive grep/rg and from find output.
    Output is capped at 8000 chars.
    """
    reload_config()
    try:
        validated = validate(repo, command, [*CONFIG["allowed_repos"], *CONFIG["read_only_repos"]])
    except CheckRejected as error:
        return _warn(f"REJECTED: {error}")
    return _warn(run_check(validated, int(CONFIG.get("check_output_cap_chars", 8000)), float(CONFIG.get("check_timeout_s", 30))))


if __name__ == "__main__":
    mcp.run("stdio")
