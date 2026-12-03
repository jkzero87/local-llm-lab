"""Read-only command checker for the manos `check` tool.

`validate(repo, command, allowed_repos)` parses one command line without a shell
and returns the pipeline to run, or raises `CheckRejected` with the reason.
`run_check` executes a validated pipeline with no shell, inside the repository.

Rules:
- the repository must be one of `allowed_repos` (after resolving symlinks);
- programs: git (status, diff, log, show), grep, rg, head, tail, wc, ls, cat, find,
  curl (GET to the local tablero only: http://127.0.0.1:8097/tasks... or /estimate...);
- `|` may join allowed programs; `;`, `&&`, `||`, `&`, redirection, `(` `)` and
  newlines are rejected;
- path arguments must stay inside the repository; secret-looking names
  (SECRET_PATTERNS: .env*, *key*, *secret*, *token*, *.pem, credentials*, ...)
  are refused as arguments, dropped from globs, and excluded from recursive
  grep/rg searches and from find output;
- per-program write or exec flags are refused (find -delete/-exec, rg --pre,
  git --output/--ext-diff, tail -f, ...).
Globs (`*`, `?`, `[`) in unquoted arguments are expanded inside the repository;
quoted arguments are passed literally.
"""

from __future__ import annotations

import fnmatch
import glob
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PROGRAMS = {"git", "grep", "rg", "head", "tail", "wc", "ls", "cat", "find", "curl"}
GIT_SUBCOMMANDS = {"status", "diff", "log", "show"}
PUNCTUATION = set("();<>|&")

FORBIDDEN_FLAGS = {
    "find": {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"},
    "rg": {"--pre", "--pre-glob"},
    "tail": {"-f", "-F", "--follow", "--retry"},
    "git": {"--ext-diff", "--output", "--no-index", "-c", "-C", "--git-dir", "--work-tree", "--exec-path"},
}
# Secret-looking names, matched case-insensitively against every path component.
# They are refused as explicit arguments, dropped from glob expansions, and
# excluded from recursive grep/rg searches and find listings.
SECRET_PATTERNS = (".env*", "*key*", "*secret*", "*token*", "*.pem", "credentials*", "id_rsa*", "id_ed25519*")
FIND_GLOBAL_OPTIONS = {"-maxdepth": 1, "-mindepth": 1, "-depth": 0, "-xdev": 0, "-mount": 0, "-ignore_readdir_race": 0, "-noleaf": 0}
FIND_ACTIONS = {"-print", "-print0", "-printf", "-ls", "-quit", "-prune"}
# curl reads only the local tablero service: GET, http, 127.0.0.1:8097, /tasks... or /estimate...
TABLERO_PREFIX = "http://127.0.0.1:8097/"
CURL_FLAGS = {"-s", "-S", "-sS", "--silent", "--show-error"}
CURL_PATH = re.compile(r"^(tasks|estimate|stats)(/[A-Za-z0-9_-][A-Za-z0-9._-]*)*(\?[A-Za-z0-9._=&%-]*)?$")
CURL_HARDENED = ["curl", "--silent", "--show-error", "--max-time", "10", "--proto", "=http"]


def is_secret_name(name: str) -> bool:
    """Whether one path component looks like it holds secrets."""
    lowered = name.lower()
    return any(fnmatch.fnmatch(lowered, pattern) for pattern in SECRET_PATTERNS)


def _any_secret_part(path: str) -> bool:
    return any(is_secret_name(part) for part in Path(path).parts if part not in (".", "..", "/"))


def _nocase_glob(pattern: str) -> str:
    """Spell a glob case-insensitively for tools without a case-insensitive exclude (grep)."""
    return "".join(f"[{c.lower()}{c.upper()}]" if c.isalpha() else c for c in pattern)


class CheckRejected(ValueError):
    """A command or repository that the check tool refuses."""


@dataclass
class Validated:
    repo: Path
    pipeline: list[list[str]]
    command: str = ""


def resolve_repo(repo: str, allowed_repos: list[str]) -> Path:
    """Return the allowed repository that `repo` names, or raise CheckRejected.

    `repo` may be an absolute path, a `~` path, or the bare directory name of an
    allowed repository.
    """
    allowed = {Path(os.path.expanduser(r)).resolve(): r for r in allowed_repos}
    if not repo or not repo.strip():
        raise CheckRejected("repo is empty")
    raw = repo.strip()
    if "/" not in raw and raw != "~":
        for path in allowed:
            if path.name == raw:
                return path
        raise CheckRejected(f"repo {raw!r} is not in allowed_repos: {sorted(map(str, allowed))}")
    candidate = Path(os.path.expanduser(raw)).resolve()
    if candidate not in allowed:
        raise CheckRejected(f"repo {raw!r} is not in allowed_repos: {sorted(map(str, allowed))}")
    if not candidate.is_dir():
        raise CheckRejected(f"repo {candidate} does not exist")
    return candidate


def _tokens(command: str) -> list[tuple[str, bool]]:
    """Split one command line into (text, quoted) pairs.

    `quoted` is True when any part of the token came from inside quotes, so
    quoted tokens are never glob-expanded and never act as punctuation.
    Unbalanced quotes raise CheckRejected.
    """
    tokens: list[tuple[str, bool]] = []
    index = 0
    length = len(command)

    while index < length:
        ch = command[index]
        if ch.isspace():
            index += 1
            continue
        if ch in PUNCTUATION:
            # A run of punctuation characters is one unquoted operator token.
            run = []
            while index < length and command[index] in PUNCTUATION:
                run.append(command[index])
                index += 1
            tokens.append(("".join(run), False))
            continue
        text: list[str] = []
        quoted = False
        while index < length:
            ch = command[index]
            if ch.isspace() or ch in PUNCTUATION:
                break
            if ch == "'":
                # Single quotes: literal text, no escapes inside.
                quoted = True
                pos = index + 1
                while pos < length and command[pos] != "'":
                    text.append(command[pos])
                    pos += 1
                if pos >= length:
                    raise CheckRejected("unbalanced quotes in command")
                index = pos + 1
                continue
            if ch == '"':
                # Double quotes (bash rule): backslash escapes only $ ` " \ ; before any other character it stays literal.
                quoted = True
                pos = index + 1
                while pos < length and command[pos] != '"':
                    if command[pos] == "\\" and pos + 1 < length and command[pos + 1] in "$`\"\\":
                        text.append(command[pos + 1])
                        pos += 2
                        continue
                    if command[pos] == "\\":
                        text.append("\\")
                        pos += 1
                        continue
                    text.append(command[pos])
                    pos += 1
                if pos >= length:
                    raise CheckRejected("unbalanced quotes in command")
                index = pos + 1
                continue
            if ch == "\\":
                # Unquoted backslash escapes the next character.
                if index + 1 < length:
                    text.append(command[index + 1])
                    index += 2
                else:
                    text.append(ch)
                    index += 1
                continue
            text.append(ch)
            index += 1
        if text or quoted:
            tokens.append(("".join(text), quoted))
    return tokens


def _inside(repo: Path, value: str) -> bool:
    target = (repo / os.path.expanduser(value)).resolve()
    return target == repo or repo in target.parents


def _check_path_arg(repo: Path, value: str) -> None:
    if value.startswith("-"):
        if "=" not in value:
            return
        path_part = value.split("=", 1)[1]
    else:
        path_part = value
    if not path_part:
        return
    looks_like_path = path_part.startswith(("/", "~")) or ".." in Path(path_part).parts
    if looks_like_path or (repo / path_part).exists():
        if not _inside(repo, path_part):
            raise CheckRejected(f"path {path_part!r} is outside the repository")
        if _any_secret_part(os.path.relpath((repo / os.path.expanduser(path_part)).resolve(), repo)) or _any_secret_part(path_part):
            raise CheckRejected(f"path {path_part!r} looks like a secrets file")


def _expand(repo: Path, value: str, quoted: bool) -> list[str]:
    if quoted or not any(ch in value for ch in "*?["):
        return [value]
    if value.startswith(("/", "~")):
        raise CheckRejected(f"glob {value!r} must be relative to the repository")
    matches = sorted(m for m in glob.glob(value, root_dir=repo) if not _any_secret_part(m))
    return matches or [value]


def _check_curl(argv: list[str]) -> None:
    flags = [a for a in argv[1:] if a.startswith("-")]
    urls = [a for a in argv[1:] if not a.startswith("-")]
    if any(f not in CURL_FLAGS for f in flags) or len(urls) != 1:
        raise CheckRejected("curl takes only -s/-S and exactly one URL")
    url = urls[0]
    if not url.startswith(TABLERO_PREFIX) or not CURL_PATH.match(url[len(TABLERO_PREFIX):]):
        raise CheckRejected(f"curl may only GET {TABLERO_PREFIX}tasks... or {TABLERO_PREFIX}estimate... or {TABLERO_PREFIX}stats...")


def _check_segment(repo: Path, argv: list[str]) -> None:
    program = argv[0]
    if "/" in program or program not in PROGRAMS:
        raise CheckRejected(f"program {program!r} is not allowed; allowed: {sorted(PROGRAMS)}")
    if program == "curl":
        _check_curl(argv)
        return
    if program == "git":
        if len(argv) < 2 or argv[1] not in GIT_SUBCOMMANDS:
            sub = argv[1] if len(argv) > 1 else "(none)"
            raise CheckRejected(f"git subcommand {sub!r} is not allowed; allowed: {sorted(GIT_SUBCOMMANDS)}")
    forbidden = FORBIDDEN_FLAGS.get(program, set())
    for arg in argv[1:]:
        flag = arg.split("=", 1)[0]
        if flag in forbidden:
            raise CheckRejected(f"{program} flag {flag!r} is not allowed")
    for arg in argv[1:]:
        _check_path_arg(repo, arg)
    if program == "git" and argv[1] == "show":
        for arg in argv[2:]:
            if ":" in arg and not arg.startswith("-") and _any_secret_part(arg.split(":", 1)[1]):
                raise CheckRejected(f"git show {arg!r} names a secret-looking file")


def _harden(argv: list[str]) -> list[str]:
    """Add the secret exclusions to a validated grep, rg or find invocation."""
    program = argv[0]
    if program == "curl":
        return [*CURL_HARDENED, next(a for a in argv[1:] if not a.startswith("-"))]
    if program == "grep":
        excludes = []
        for pattern in SECRET_PATTERNS:
            excludes += [f"--exclude={_nocase_glob(pattern)}", f"--exclude-dir={_nocase_glob(pattern)}"]
        return _append_options(argv, excludes)
    if program == "rg":
        excludes = []
        for pattern in SECRET_PATTERNS:
            excludes += ["--iglob", f"!{pattern}"]
        return _append_options(argv, excludes)
    if program == "find":
        return _harden_find(argv)
    return argv


def _append_options(argv: list[str], options: list[str]) -> list[str]:
    """Put `options` last (before any `--`): grep and rg let the last matching include/exclude win."""
    if "--" in argv:
        cut = argv.index("--")
        return [*argv[:cut], *options, *argv[cut:]]
    return [*argv, *options]


def _harden_find(argv: list[str]) -> list[str]:
    """Rewrite `find PATHS [EXPR]` so secret-looking entries are pruned and never listed."""
    rest = argv[1:]
    leading = []
    while rest and rest[0] in ("-H", "-L", "-P"):
        leading.append(rest.pop(0))
    paths = []
    while rest and not rest[0].startswith("-") and rest[0] not in ("(", "!", ")"):
        paths.append(rest.pop(0))
    options, expr = [], []
    index = 0
    while index < len(rest):
        token = rest[index]
        if token in FIND_ACTIONS:
            raise CheckRejected(f"find action {token!r} is not allowed; find prints matches by default")
        if token in FIND_GLOBAL_OPTIONS:
            width = FIND_GLOBAL_OPTIONS[token]
            options += rest[index:index + 1 + width]
            index += 1 + width
            continue
        expr.append(token)
        index += 1
    secret = []
    for pattern in SECRET_PATTERNS:
        secret += (["-o"] if secret else []) + ["-iname", pattern]
    user = ["(", *expr, ")"] if expr else []
    return ["find", *leading, *(paths or ["."]), *options, "(", *secret, ")", "-prune", "-o", *user, "-print"]


def validate(repo: str, command: str, allowed_repos: list[str]) -> Validated:
    """Validate `command` for `repo` and return the pipeline to execute."""
    repo_path = resolve_repo(repo, allowed_repos)
    if not command or not command.strip():
        raise CheckRejected("command is empty")
    if any(ch in command for ch in "\n\r\x00"):
        raise CheckRejected("newlines and NUL bytes are not allowed")
    if "`" in command or "$(" in command:
        raise CheckRejected("command substitution is not allowed")
    pipeline: list[list[str]] = [[]]
    for text, quoted in _tokens(command):
        if not quoted and text and all(ch in PUNCTUATION for ch in text):
            if text != "|":
                raise CheckRejected(f"operator {text!r} is not allowed (no ;, &&, ||, &, redirection or subshells)")
            if not pipeline[-1]:
                raise CheckRejected("empty pipeline segment")
            pipeline.append([])
            continue
        pipeline[-1].extend(_expand(repo_path, text, quoted))
    if not pipeline[-1]:
        raise CheckRejected("empty pipeline segment")
    for index, segment in enumerate(pipeline):
        if index > 0 and segment[0] == "curl":
            raise CheckRejected("curl may only be the first command of a pipeline")
        _check_segment(repo_path, segment)
    return Validated(repo_path, [_harden(segment) for segment in pipeline], command.strip())


def run_check(validated: Validated, cap_chars: int, timeout_s: float) -> str:
    """Run a validated pipeline without a shell and return its capped output."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # GIT_OPTIONAL_LOCKS=0: git status must not refresh (write) the index of a read-only repo.
    env.update({"GIT_PAGER": "cat", "PAGER": "cat", "LC_ALL": "C.UTF-8", "GIT_OPTIONAL_LOCKS": "0"})
    # rg comes from the venv's ripgrep wheel; the desktop app starts the server without the venv on PATH.
    env["PATH"] = str(Path(sys.prefix) / "bin") + os.pathsep + env.get("PATH", "/usr/bin:/bin")
    procs: list[subprocess.Popen[bytes]] = []
    previous = subprocess.DEVNULL
    for index, argv in enumerate(validated.pipeline):
        if argv[0] == "git":
            argv = ["git", "--no-pager", *argv[1:]]
        last = index == len(validated.pipeline) - 1
        proc = subprocess.Popen(
            argv,
            cwd=validated.repo,
            stdin=previous,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if last else subprocess.DEVNULL,
            env=env,
        )
        if previous is not subprocess.DEVNULL:
            previous.close()
        previous = proc.stdout
        procs.append(proc)
    try:
        out, _ = procs[-1].communicate(timeout=timeout_s)
        timed_out = False
    except subprocess.TimeoutExpired:
        timed_out = True
        out = b""
    for proc in procs:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    text = out.decode("utf-8", errors="replace")
    header = f"$ {validated.command}\n(cwd {validated.repo}, exit {procs[-1].returncode}; secret-looking files excluded)\n"
    if timed_out:
        header += f"TIMED OUT after {timeout_s}s\n"
    if len(text) > cap_chars:
        omitted = len(text) - cap_chars
        text = text[:cap_chars] + f"\n... [TRUNCATED: {omitted} more chars]"
    return header + text
