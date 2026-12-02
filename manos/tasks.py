"""Background dsh headless tasks for manos.

One task runs at a time. Each task gets `runs/<task_id>/` with prompt.txt,
transcript.jsonl (the `dsh --json` event stream), stderr.txt, report.txt and
meta.json. The dsh process runs in its own process group so `stop` can kill the
whole tree, and it survives a restart of the MCP server; a later server reads
the state back from meta.json and the transcript.

A repo in `read_only_repos` runs with dsh's read-only permission preset, and
manos itself writes nothing there: no `git stash create` snapshot (that would
add objects to its .git) and no index refresh (GIT_OPTIONAL_LOCKS=0). Its
report compares `git diff HEAD` and the untracked files at the end with the
copies saved at the start (runs/<task_id>/baseline.diff).
"""

from __future__ import annotations

import datetime as dt
import difflib
import json
import os
import re
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path

from checker import CheckRejected, resolve_repo

EXIT_MARKER = re.compile(r"\[exit code: (-?\d+)\]")


class TaskError(ValueError):
    """A task request that manos refuses."""


def _now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        state = Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0]
    except OSError:
        return True
    return state != "Z"


def _git(repo: Path, *args: str) -> tuple[int, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_PAGER"] = "cat"
    # No opportunistic index refresh: manos must not write into a read-only repo's .git.
    env["GIT_OPTIONAL_LOCKS"] = "0"
    proc = subprocess.run(["git", "--no-pager", *args], cwd=repo, capture_output=True, text=True, env=env, errors="replace")
    return proc.returncode, proc.stdout + (proc.stderr if proc.returncode else "")


def _untracked(repo: Path) -> list[str]:
    code, out = _git(repo, "ls-files", "--others", "--exclude-standard")
    return out.splitlines() if code == 0 else []


def _per_file(diff: str) -> dict[str, str]:
    """Split `git diff` output into {path: that file's section}."""
    sections: dict[str, str] = {}
    for chunk in re.split(r"^(?=diff --git )", diff, flags=re.M):
        match = re.match(r"diff --git a/(.*?) b/", chunk)
        if match:
            sections[match.group(1)] = chunk
    return sections


def parse_transcript(path: Path) -> dict:
    """Fold the dsh --json event stream into calls, final text and reason."""
    calls: dict[str, dict] = {}
    order: list[str] = []
    info: dict = {"session_id": None, "final_text": None, "final_reason": None, "last_text": None, "errors": []}
    if not path.exists():
        info["calls"] = []
        return info
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = event.get("type")
            if kind == "session":
                info["session_id"] = event.get("sessionId")
            elif kind == "tool_call":
                call_id = event.get("callId") or f"anon-{len(order)}"
                calls[call_id] = {"tool": event.get("tool"), "input": event.get("input"), "status": None, "result": None, "error": None}
                order.append(call_id)
            elif kind == "tool_result":
                call = calls.get(event.get("callId"))
                if call is not None:
                    call["status"] = event.get("status")
                    call["result"] = event.get("result")
                    call["error"] = event.get("error")
            elif kind == "text":
                info["last_text"] = event.get("text")
            elif kind == "final":
                info["final_text"] = event.get("text")
                info["final_reason"] = event.get("reason")
            elif kind == "error":
                info["errors"].append(event.get("message") or json.dumps(event)[:300])
    info["calls"] = [calls[c] for c in order]
    return info


def _clip(text: str, limit: int) -> str:
    text = text.replace("\n", "\\n")
    if len(text) <= limit:
        return text
    return text[:limit] + f"…[TRUNCATED {len(text) - limit}]"


def _section(title: str, body: str, budget: int) -> str:
    """Return the section, cut to `budget` chars with a TRUNCATED marker."""
    head = f"## {title}\n"
    if len(head) + len(body) + 2 <= budget:
        return head + body + "\n\n"
    room = max(budget - len(head) - 70, 0)
    omitted = len(body) - room
    return head + body[:room] + f"\n... [TRUNCATED: {omitted} more chars of {title}]\n\n"


def call_line(index: int, call: dict) -> str:
    args = call["input"]
    args_text = json.dumps(args, ensure_ascii=False) if not isinstance(args, str) else args
    result = call["result"]
    result_text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    if call["status"] is None:
        outcome = "pending"
    elif call["error"]:
        code = call["error"].get("code") if isinstance(call["error"], dict) else None
        outcome = f"error[{code}]" if code else "error"
    elif call["status"] == "completed":
        outcome = "ok"
    else:
        outcome = str(call["status"])
    match = EXIT_MARKER.search(result_text or "")
    if call["tool"] in ("bash", "pwsh") and call["status"] == "completed":
        outcome += f" exit={match.group(1) if match else 0}"
    return f"{index}. {call['tool']} {_clip(args_text, 200)} -> {outcome} | {_clip(result_text or '', 300)}"


class TaskManager:
    def __init__(self, config: dict, manos_dir: Path):
        self.config = config
        self.manos_dir = manos_dir
        self.runs = manos_dir / "runs"
        self.runs.mkdir(exist_ok=True)
        self.procs: dict[str, subprocess.Popen] = {}
        self.lock = threading.RLock()
        # Enforce deadlines and settle tasks a previous server instance left running.
        self.running_task()

    # ----- metadata -------------------------------------------------------
    def _dir(self, task_id: str) -> Path:
        if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}", task_id or ""):
            raise TaskError(f"unknown task_id {task_id!r}")
        path = self.runs / task_id
        if not (path / "meta.json").exists():
            raise TaskError(f"unknown task_id {task_id!r}")
        return path

    def _read_meta(self, task_id: str) -> dict:
        return json.loads((self._dir(task_id) / "meta.json").read_text())

    def _write_meta(self, task_id: str, meta: dict) -> None:
        path = self.runs / task_id / "meta.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
        tmp.replace(path)

    def _deadline(self, meta: dict) -> float:
        fallback = meta["start_ts"] + float(self.config["task_timeout_min"]) * 60
        return float(meta.get("deadline_ts") or fallback)

    def _refresh(self, task_id: str) -> dict:
        """Enforce the stored deadline and settle a task whose process ended unwatched.

        Any server instance calls this on startup and on every status/report,
        so a task outlives neither its deadline nor the server that started it.
        """
        with self.lock:
            meta = self._read_meta(task_id)
            if meta["status"] in ("running", "stopping") and time.time() > self._deadline(meta):
                if _pid_alive(meta.get("pid")):
                    self._kill_group(meta["pid"])
                meta["status"] = "failed"
                meta["end"] = _now_iso()
                meta["end_ts"] = time.time()
                meta["note"] = f"deadline {meta.get('deadline') or 'start + task_timeout_min'} passed; manos killed the process group"
                self._finish(task_id, meta)
                return self._read_meta(task_id)
            if meta["status"] == "running" and task_id not in self.procs and not _pid_alive(meta.get("pid")):
                info = parse_transcript(self.runs / task_id / "transcript.jsonl")
                reason = (info["final_reason"] or {}).get("kind")
                meta["status"] = "done" if reason == "completed" else "failed"
                meta["end"] = meta.get("end") or _now_iso()
                meta["end_ts"] = meta.get("end_ts") or time.time()
                meta["note"] = "process ended while no manos server was watching; exit code unknown"
                self._finish(task_id, meta)
            return meta

    def running_task(self) -> str | None:
        for meta_path in sorted(self.runs.glob("*/meta.json")):
            task_id = meta_path.parent.name
            try:
                if self._refresh(task_id)["status"] == "running":
                    return task_id
            except (TaskError, json.JSONDecodeError):
                continue
        return None

    # ----- lifecycle ------------------------------------------------------
    def _read_only_paths(self) -> set[Path]:
        return {Path(os.path.expanduser(r)).resolve() for r in self.config.get("read_only_repos", [])}

    def _command(self, read_only: bool) -> list[str]:
        """The dsh argv; for a read-only repo, `--permission-mode` is switched to the read-only preset."""
        dsh = self.config["dsh"]
        command = [a.replace("{manos_dir}", str(self.manos_dir)) for a in dsh["command"]]
        if read_only:
            if "--permission-mode" not in command[:-1]:
                raise TaskError("read-only repo, but the dsh command has no --permission-mode to override")
            command[command.index("--permission-mode") + 1] = dsh.get("read_only_permission_mode", "read-only")
        return [*dsh.get("wrapper", []), *command]

    def start(self, repo: str, prompt: str) -> dict:
        try:
            repo_path = resolve_repo(repo, [*self.config["allowed_repos"], *self.config.get("read_only_repos", [])])
        except CheckRejected as error:
            raise TaskError(str(error)) from error
        read_only = repo_path in self._read_only_paths()
        if not prompt or not prompt.strip():
            raise TaskError("prompt is empty")
        wrapper = self.config["dsh"].get("wrapper", [])
        if "--tmpfs" in wrapper and Path("/tmp") in (repo_path, *repo_path.parents):
            raise TaskError(f"repo {repo_path} is under /tmp, which the task wrapper replaces with a private tmpfs")
        with self.lock:
            running = self.running_task()
            if running:
                raise TaskError(f"task {running} is still running; wait for it or call task_stop first")
            task_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
            run_dir = self.runs / task_id
            run_dir.mkdir(parents=True)
            (run_dir / "prompt.txt").write_text(prompt)

            code, head = _git(repo_path, "rev-parse", "HEAD")
            head = head.strip() if code == 0 else None
            if read_only:
                snapshot = None
                (run_dir / "baseline.diff").write_text(_git(repo_path, "diff", "--binary", head)[1] if head else "")
            else:
                code, snapshot = _git(repo_path, "stash", "create")
                snapshot = snapshot.strip() if code == 0 and snapshot.strip() else head
            _, dirty = _git(repo_path, "status", "--porcelain")

            dsh = self.config["dsh"]
            argv = self._command(read_only)
            command = argv[len(dsh.get("wrapper", [])):]
            env = dict(os.environ)
            env.update(dsh.get("env", {}))
            env["PATH"] = str(Path(command[0]).parent) + os.pathsep + env.get("PATH", "/usr/bin:/bin")
            with (run_dir / "prompt.txt").open("rb") as stdin, \
                    (run_dir / "transcript.jsonl").open("wb") as stdout, \
                    (run_dir / "stderr.txt").open("wb") as stderr:
                proc = subprocess.Popen(argv, cwd=repo_path, stdin=stdin, stdout=stdout, stderr=stderr, env=env, start_new_session=True)
            meta = {
                "task_id": task_id,
                "repo": str(repo_path),
                "read_only": read_only,
                "start": _now_iso(),
                "start_ts": time.time(),
                "end": None,
                "end_ts": None,
                "status": "running",
                "deadline_ts": None,
                "deadline": None,
                "pid": proc.pid,
                "exit_code": None,
                "tool_calls": 0,
                "report_chars": None,
                "session_id": None,
                "baseline_head": head,
                "baseline_snapshot": snapshot,
                "baseline_dirty": dirty.splitlines(),
                "baseline_untracked": _untracked(repo_path),
                "command": argv,
            }
            deadline_ts = meta["start_ts"] + float(self.config["task_timeout_min"]) * 60
            meta["deadline_ts"] = deadline_ts
            meta["deadline"] = dt.datetime.fromtimestamp(deadline_ts).astimezone().isoformat(timespec="seconds")
            self._write_meta(task_id, meta)
            self.procs[task_id] = proc
            threading.Thread(target=self._watch, args=(task_id, proc), daemon=True).start()
        return {"task_id": task_id, "repo": str(repo_path), "read_only": read_only, "status": "running", "pid": proc.pid}

    def _watch(self, task_id: str, proc: subprocess.Popen) -> None:
        try:
            proc.wait(timeout=max(self._deadline(self._read_meta(task_id)) - time.time(), 0))
        except subprocess.TimeoutExpired:
            self._refresh(task_id)
            proc.wait()
        with self.lock:
            meta = self._read_meta(task_id)
            info = parse_transcript(self.runs / task_id / "transcript.jsonl")
            meta["exit_code"] = proc.returncode
            if meta["status"] not in ("running", "stopping"):
                # The deadline already settled it.
                self.procs.pop(task_id, None)
                self._write_meta(task_id, meta)
                return
            meta["end"] = _now_iso()
            meta["end_ts"] = time.time()
            if meta["status"] == "stopping":
                meta["status"] = "stopped"
            elif proc.returncode == 0 and (info["final_reason"] or {}).get("kind") == "completed":
                meta["status"] = "done"
            else:
                meta["status"] = "failed"
            self.procs.pop(task_id, None)
            self._finish(task_id, meta)

    def _finish(self, task_id: str, meta: dict) -> None:
        info = parse_transcript(self.runs / task_id / "transcript.jsonl")
        meta["tool_calls"] = len(info["calls"])
        meta["session_id"] = info["session_id"]
        self._write_meta(task_id, meta)
        report = self.report(task_id)
        meta = self._read_meta(task_id)
        meta["report_chars"] = len(report)
        self._write_meta(task_id, meta)

    @staticmethod
    def _kill_group(pid: int) -> None:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(pid, sig)
            except ProcessLookupError:
                return
            for _ in range(50):
                if not _pid_alive(pid):
                    return
                time.sleep(0.1)

    def stop(self, task_id: str) -> dict:
        with self.lock:
            meta = self._refresh(task_id)
            if meta["status"] != "running":
                return {"task_id": task_id, "status": meta["status"], "note": "task was not running"}
            meta["status"] = "stopping"
            self._write_meta(task_id, meta)
            proc = self.procs.get(task_id)
        self._kill_group(meta["pid"])
        if proc is not None:
            for _ in range(100):
                if task_id not in self.procs:
                    break
                time.sleep(0.1)
        else:
            with self.lock:
                meta = self._read_meta(task_id)
                meta.update(status="stopped", end=_now_iso(), end_ts=time.time())
                self._finish(task_id, meta)
        return self.status(task_id)

    # ----- views ----------------------------------------------------------
    def status(self, task_id: str) -> dict:
        meta = self._refresh(task_id)
        info = parse_transcript(self.runs / task_id / "transcript.jsonl")
        with self.lock:
            if meta["status"] in ("running", "stopping") and (meta["tool_calls"] != len(info["calls"]) or meta["session_id"] != info["session_id"]):
                meta["tool_calls"] = len(info["calls"])
                meta["session_id"] = info["session_id"]
                self._write_meta(task_id, meta)
        end = meta["end_ts"] or time.time()
        result = {
            "task_id": task_id,
            "repo": meta["repo"],
            "read_only": bool(meta.get("read_only")),
            "status": "running" if meta["status"] == "stopping" else meta["status"],
            "elapsed_s": round(end - meta["start_ts"], 1),
            "tool_calls": len(info["calls"]),
            "last_tool": info["calls"][-1]["tool"] if info["calls"] else None,
            "session_id": info["session_id"],
        }
        if meta.get("note"):
            result["note"] = meta["note"]
        if meta["status"] == "failed":
            stderr = (self.runs / task_id / "stderr.txt").read_text(errors="replace").strip().splitlines()
            result["stderr_tail"] = stderr[-5:]
            result["exit_code"] = meta.get("exit_code")
        return result

    @staticmethod
    def _read_only_diff(run_dir: Path, repo: Path, meta: dict) -> tuple[str, str]:
        """Changes since start in a read-only repo, found without writing to it.

        The tracked part is a diff between the `git diff HEAD` saved at start and the
        current one; new untracked files are added by the caller. Both should be empty.
        """
        head = meta.get("baseline_head")
        if not head:
            return "(no baseline commit; repository has no HEAD)", ""
        notes = []
        code, now_head = _git(repo, "rev-parse", "HEAD")
        if code == 0 and now_head.strip() != head:
            notes.append(f"HEAD moved during the task: {head[:12]} -> {now_head.strip()[:12]}")
        before = (run_dir / "baseline.diff").read_text(errors="replace")
        after = _git(repo, "diff", "--binary", head)[1]
        if before == after:
            return "\n".join(notes), ""
        old, new = _per_file(before), _per_file(after)
        changed = sorted(name for name in old.keys() | new.keys() if old.get(name) != new.get(name))
        diff = "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                            "git diff HEAD at task start", "git diff HEAD now"))
        notes.append("tracked files changed during the task (diff of `git diff HEAD` at start vs now):")
        notes += [f"  {name}" for name in changed]
        return "\n".join(notes), diff

    def report(self, task_id: str) -> str:
        meta = self._refresh(task_id)
        run_dir = self.runs / task_id
        repo = Path(meta["repo"])
        cap = int(self.config["report_cap_chars"])
        info = parse_transcript(run_dir / "transcript.jsonl")
        end = meta["end_ts"] or time.time()

        header = (
            f"# manos task {task_id}\n"
            f"repo: {repo}{'  (read-only)' if meta.get('read_only') else ''}\nstatus: {meta['status']}  exit_code: {meta.get('exit_code')}  "
            f"elapsed_s: {round(end - meta['start_ts'], 1)}\n"
            f"session: {info['session_id']}  final_reason: {json.dumps(info['final_reason'])}\n"
        )
        if meta.get("note"):
            header += f"note: {meta['note']}\n"
        if meta["status"] in ("running", "stopping"):
            header += "PARTIAL: the task is still running\n"
        if info["errors"]:
            header += "runner errors: " + " | ".join(info["errors"])[:500] + "\n"
        if meta["status"] == "failed":
            stderr = (run_dir / "stderr.txt").read_text(errors="replace").strip().splitlines()
            header += "stderr tail:\n" + "\n".join(stderr[-5:])[:800] + "\n"
        header += "\n"

        final = info["final_text"] if info["final_text"] is not None else (info["last_text"] or "(no assistant message)")
        tools = "\n".join(call_line(i, c) for i, c in enumerate(info["calls"], 1)) or "(none)"

        base = meta.get("baseline_snapshot") or meta.get("baseline_head")
        if meta.get("read_only"):
            stat, diff = self._read_only_diff(run_dir, repo, meta)
        elif base:
            _, stat = _git(repo, "diff", "--stat", base)
            _, diff = _git(repo, "diff", base)
        else:
            stat, diff = "(no baseline commit; repository has no HEAD)", ""
        new_files = sorted(set(_untracked(repo)) - set(meta.get("baseline_untracked") or []))
        if new_files:
            stat += "\nnew untracked files:\n" + "\n".join(f"  {f}" for f in new_files)
            for name in new_files:
                _, file_diff = _git(repo, "diff", "--no-index", "--", "/dev/null", name)
                diff += file_diff
        stat = stat.strip() or "(no changes)"
        diff = diff.strip() or "(no changes)"
        if meta.get("baseline_dirty") and not meta.get("read_only"):
            stat = (f"baseline: diff is against the working tree as it was at task start; "
                    f"{len(meta['baseline_dirty'])} paths were already dirty then.\n") + stat

        budget = cap - len(header)
        parts = [header]
        for title, body, share in (
            ("Final assistant message", final, 0.30),
            (f"Tool calls ({len(info['calls'])})", tools, 0.35),
            ("git diff --stat", stat, 0.10),
        ):
            section = _section(title, body, int(cap * share))
            parts.append(section)
            budget -= len(section)
        parts.append(_section("git diff", diff, max(budget, 0)))
        report = "".join(parts)
        if len(report) > cap:
            report = report[: cap - 40] + "\n... [TRUNCATED: report cap]\n"
        (run_dir / "report.txt").write_text(report)
        return report
