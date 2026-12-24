"""manos: MCP server (stdio) that lets Claude hand tasks to the local dsh agent.

Tools: stack_status, task_start, task_resume, task_status, task_report, task_stop, check,
dsh_sessions, dsh_session_timing, dsh_session_read, elicit_test.
Configuration lives in config.toml next to this file and is re-read on every tool call;
run state in runs/.
"""

from __future__ import annotations

import asyncio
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
from mcp.server.mcpserver.context import Context  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from checker import CheckRejected, resolve_repo, run_check, validate  # noqa: E402
from sessions import SessionNotFound, list_sessions, read_session, timing  # noqa: E402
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
        "self-contained task per prompt with explicit file paths and a clear stop condition. task_start warns (but still starts) when tablero estimates the p75 duration exceeds the available time; pass effort (off, low, high or xhigh — the values the model in the overlay lists) to run this task at another reasoning effort, and wait_s > 0 to start and wait in one call. "
        "task_resume(task_id, prompt, grant_dirs) continues a finished task in the same dsh session: grant_dirs are extra writable directories Juan approved in the chat for that task; the grants last for that invocation only and must be repeated on every resume. "
        "dsh_sessions / dsh_session_timing / dsh_session_read inspect the session logs of both local agents read-only — dsh (desktop app and headless runs alike) and Rustia: list recent sessions (each tagged with its app), split their wall time into model vs tool time, or read a session's transcript."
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
def task_start(repo: str, prompt: str, available_min: float | None = None, force: bool = False,
               effort: str | None = None, wait_s: float = 0, grant_dirs: list[str] = []) -> dict:
    """Start one dsh agent task in an allowed repo and return its task_id at once.

    repo: absolute path, ~ path, or bare name of a repo in allowed_repos or read_only_repos.
    A repo in read_only_repos runs with dsh's read-only permission preset: reads and commands work, writes are refused.
    prompt: the full task for the local agent. Refused while another task runs.
    available_min: time you can give this task (default and cap: task_timeout_min).
    When tablero estimates (p75 of similar past tasks) that it will not fit, the task still
    starts and the result carries the warning; split it or pass a larger available_min to
    avoid the warning. force is accepted for compatibility and no longer changes anything.
    effort: reasoning effort for this task only (the values the model lists in the overlay,
    e.g. off, low, high, xhigh); unknown values are refused with the valid list. The headless
    profile has no flag for it, so the --patch overlay is copied to runs/<task_id>/overlay.yml
    with the value replaced, for this task only.
    wait_s: when > 0, block after starting like task_wait up to min(wait_s, 110) s; if the
    task finished in that time the task_final payload is returned instead of the start payload.
    grant_dirs: extra writable directories for this task (dsh --add-dir), approved by Juan in the
    chat; same rules as task_resume. The repo's [grants.per_repo] defaults in config.toml are
    always added (e.g. ~/.cargo and ~/.rustup for a Rust repo).
    A task that ends with final reason max-tokens is resumed automatically in the same session
    (up to auto_continue_max times); status, wait, final and stop on the old task_id follow it.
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
    try:
        result = TASKS.start(repo, prompt, effort=effort, grant_dirs=list(grant_dirs))
    except TaskError as error:
        return _warn({"error": str(error), **_repos()})
    if estimate is not None:
        result["estimate"] = estimate
    if warning:
        result["warning"] = warning
    if wait_s and wait_s > 0:
        return _warn(_start_and_wait(result, wait_s))
    return _warn(result)


@mcp.tool()
def task_resume(task_id: str, prompt: str, grant_dirs: list[str] = [], available_min: float | None = None,
                effort: str | None = None, wait_s: float = 0) -> dict:
    """Resume a finished task in the same dsh session with extra writable directories.

    task_id: the finished task to resume; it must not be running and must have a session_id.
    prompt: the follow-up instruction for the local agent; the old transcript stays in the session.
    grant_dirs: extra writable directories for this invocation only (dsh --add-dir). They must have
    been approved by Juan in the chat for this task. Grants last for this invocation only: repeat
    them on every resume. Each must be an existing directory inside $HOME, not $HOME itself, and
    must not cover or sit inside a [grants].deny entry.
    available_min: optional time budget for the fit estimate; when the estimated p75 duration
    exceeds it a warning is returned, but the task still starts.
    effort: reasoning effort for this invocation only, as in task_start.
    wait_s: when > 0, block after starting like task_wait up to min(wait_s, 110) s; if the
    task finished in that time the task_final payload is returned instead of the start payload.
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
        result = TASKS.resume(task_id, prompt, grant_dirs, effort=effort)
    except TaskError as error:
        return _warn({"error": str(error), **_repos()})
    if estimate is not None:
        result["estimate"] = estimate
    if warning:
        result["warning"] = warning
    if wait_s and wait_s > 0:
        return _warn(_start_and_wait(result, wait_s))
    return _warn(result)


@mcp.tool()
def task_status(task_id: str) -> dict:
    """Return running/done/failed/stopped, elapsed seconds, tool-call count and last tool name."""
    reload_config()
    try:
        return _warn(TASKS.status(task_id))
    except TaskError as error:
        return _warn({"error": str(error)})


def _wait(task_id: str, timeout_s: float, delta: float = 1.0) -> dict:
    """The task_wait wait loop, reusable: block up to timeout_s on the tablero wait view,
    or poll the task status when tablero is not configured or unreachable. Returns the view
    dict (status, pct, eta_s, ..., reason, source); {"error": ...} when the task is unknown."""
    try:
        task_id = TASKS.latest(task_id)
    except TaskError as error:
        return {"error": str(error)}
    url = (CONFIG.get("tablero") or {}).get("url")
    if url:
        view = wait_view(url, task_id, timeout_s, delta)
        if view is not None:
            keys = ("status", "pct", "eta_s", "eta_range", "elapsed_s", "tool_calls", "step", "steps_total", "overrun", "reason")
            st = TASKS.status(task_id)
            short = {k: st[k] for k in ("permission_denials", "permission_denials_total", "final_reason") if k in st}
            return {"task_id": task_id, **{k: view.get(k) for k in keys}, **short, "source": "tablero"}
    deadline = time.time() + timeout_s
    while True:
        try:
            status = TASKS.status(task_id)
        except TaskError as error:
            return {"error": str(error)}
        if status["status"] != "running":
            return {**status, "reason": "status", "source": "manos"}
        remaining = deadline - time.time()
        if remaining <= 0:
            return {**status, "reason": "timeout", "source": "manos"}
        time.sleep(min(5.0, remaining))


def _start_and_wait(result: dict, wait_s: float) -> dict:
    """wait_s > 0 after a start: block like task_wait up to min(wait_s, 110) s.
    Finished in time: the task_final payload (it carries task_id). Otherwise the
    normal start payload plus the latest status view."""
    task_id = result.get("task_id")
    if not task_id:
        return result
    view = _wait(task_id, min(float(wait_s), 110.0))
    if view and "error" not in view:
        if view.get("status") not in (None, "running"):
            try:
                return {**TASKS.final(task_id), "task_id": task_id}
            except TaskError:
                pass
        return {**result, **view}
    return result


@mcp.tool()
def task_wait(task_id: str, timeout_s: float = 120, delta: float = 1.0) -> dict:
    """Block until the task changes status or timeout_s passes (max 120 s: the remote bridge to this machine cuts calls at 140 s).

    delta: also return early when progress advances this much (0-1); default 1.0 = only on status change or timeout.

    Returns status, pct (0-1), eta_s, eta_range, elapsed_s, tool_calls, step, steps_total, overrun, reason,
    final_reason, permission_denials (first 3) with permission_denials_total, and source ("tablero", or
    "manos" when tablero is unreachable). When the task has finished, the task_final payload is returned
    instead. A max-tokens task resumed automatically is followed to its newest task_id.
    Use it instead of polling task_status.
    """
    reload_config()
    timeout_s = max(1.0, min(float(timeout_s), 120.0))
    view = _wait(task_id, timeout_s, delta)
    if "error" not in view and view.get("status") not in (None, "running"):
        # Finished: hand back the task_final payload at once, so no second call is needed.
        try:
            return _warn({**view, **TASKS.final(view.get("task_id") or task_id)})
        except TaskError:
            pass
    if "error" not in view:
        # Hint for the caller: call task_wait again right away (it blocks up to 120 s);
        # do not end the turn "waiting" without calling it.
        view["poll_hint"] = "call task_wait again now; it blocks until the task changes or 120 s pass"
    return _warn(view)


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


@mcp.tool()
def dsh_sessions(limit: int = 10) -> dict:
    """List the newest sessions of both local agents — dsh (desktop app and headless runs
    alike) and Rustia — merged newest first, each row tagged with its app ("dsh" or
    "rustia"): id, createdAt (ISO, America/Bogota), title (last session/title), cwd, preset,
    number of steps and wall seconds. Read-only; never writes to the sessions folder."""
    try:
        return _warn({"sessions": list_sessions(limit=max(1, min(int(limit), 100)))})
    except (OSError, RuntimeError) as error:
        return _warn({"error": str(error)})


@mcp.tool()
def dsh_session_timing(session_id: str) -> dict:
    """Measure one session (dsh or Rustia) from its per-event timestamps: active_s (the sum,
    over turns, of turn/start -> the turn's own turn/end: the time actually worked, idle
    gaps — before the first prompt or waiting for a permission grant — excluded),
    idle_inclusive_s (the old wall time, createdAt -> last event, kept so nothing is lost),
    model_share (model_s / active_s, 2 decimals), model_s (sum over steps of step/start ->
    assistant/message), tool_s (sum of tool/result - tool/call, each callId counted once),
    the 3 slowest steps with their tool names and the 3 slowest tool calls with their job
    label clipped to 100 chars. session_id comes from dsh_sessions (a bare uuid also works,
    searched in both dsh and Rustia); a direct log path is accepted too."""
    try:
        return _warn(timing(session_id))
    except SessionNotFound as error:
        return _warn({"error": str(error)})
    except (OSError, RuntimeError) as error:
        return _warn({"error": str(error)})


@mcp.tool()
def dsh_session_read(session_id: str, max_chars: int = 6000) -> str:
    """One session (dsh or Rustia) as plain text, in order: user prompts, assistant text
    (reasoning blocks excluded; a reply with no text and no tool call prints one line
    ``[assistant: only reasoning, N chars]``) and tool calls as one-liners. Longer than
    max_chars: clipped from the END (the tail — the report — is kept). Read-only."""
    try:
        return _warn(read_session(session_id, max_chars=max(200, int(max_chars))))
    except SessionNotFound as error:
        return _warn(f"error: {error}")
    except (OSError, RuntimeError) as error:
        return _warn(f"error: {error}")


ELICIT_TIMEOUT_S = 120.0  # how long elicit_test waits for the client's answer


class ApproveForm(BaseModel):
    """The one-boolean-field form the elicit_test tool shows the user."""

    approve: bool = Field(title="Approve", description="Approve?")


@mcp.tool()
async def elicit_test(ctx: Context, question: str = "Test: do you see this form?") -> dict:
    """Test whether this client supports MCP elicitation: sends an elicitation form with one
    boolean field ("approve", title "Approve") and the given question, then reports what the
    client did. Never raises: {"supported": bool, "action": "accept"|"decline"|"cancel"|None,
    "approve": bool|None, "error": str|None}. supported=False with the error text when the
    client does not support elicitation (or the call raises); action None on error/timeout."""
    try:
        result = await asyncio.wait_for(ctx.elicit(question, ApproveForm), timeout=ELICIT_TIMEOUT_S)
    except TimeoutError:
        return _warn({"supported": False, "action": None, "approve": None,
                      "error": f"no response within {ELICIT_TIMEOUT_S:.0f} s"})
    except Exception as error:  # a client without elicitation support answers with an error
        return _warn({"supported": False, "action": None, "approve": None, "error": str(error)})
    if result.action == "accept":
        return _warn({"supported": True, "action": "accept",
                      "approve": result.data.approve, "error": None})
    return _warn({"supported": True, "action": result.action, "approve": None, "error": None})


if __name__ == "__main__":
    mcp.run("stdio")
