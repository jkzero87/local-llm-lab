#!/usr/bin/env python3
"""ETA regression: learn how long agent tasks take from their size and kind.

Offline, CPU only, numpy. No LLM calls, no text similarity, no tablero change.
Times come from tools/task_times.py (active_s = wall minus user waits); sizes
come from the tool calls in the session logs, never from the words of a prompt
(except the optional "Planner estimate: A-B min, N lines" line, stored as-is).

Commands
  eta.py update    read only new/changed session logs, add rows, refit,
                   walk-forward evaluate, write data/eta_model.json. Safe to
                   run many times (atomic writes, fingerprinted state).
  eta.py predict   --kind K --code-lines N [--read-lines N --files N
                   --builds N --commands N]  -> low / typical / high minutes.
                   Sizes not given use the median of that kind.
  eta.py score     for tasks with a planner estimate: my error vs the model's,
                   and my bias in lines and in minutes.

Dataset: one row per finished turn with >= 3 steps (same filter as
task_times.py). Evaluation judges only qwen4-35b-a3b-nvfp4.

FIXED KIND RULES (written before fitting; first match wins; not tuned after)
  Inputs per turn, all counted from tool calls:
    code   = code lines written/changed (write/edit/apply_patch + bash
             heredocs that write a parseable file; code extensions below)
    doc    = lines written to .md/.txt files
    files  = distinct files touched by write/edit/apply_patch/heredocs
    read   = lines in `read` tool results (max result per call id)
    searches = grep/glob/web_search/advanced_search/extra_search/platform_search
    commands = bash + run_as_root calls
    builds / tests = shell segments starting with a build/test command
    web    = web_fetch/web_search/advanced_search/extra_search/platform_search
  Rules (written = code + doc):
    1. build-install: builds+tests >= 2 and written <= 30 and commands >= 3
    2. research:      web >= 2 and written == 0
    3. docs:          doc >= 30 and doc >= 2*code
    4. analysis:      written <= 10 and commands >= 5
    5. write-code:    code >= 80 and code >= doc
    6. fix-code:      0 < written < 80   (small edits to existing files)
    7. other

MODELS (the only two candidates)
  A additive: minutes = factor(model) * (base(kind) + p_code*code/100
                    + p_read*read/1000 + p_build*builds + p_cmd*commands
                    + p_file*files);  all coefficients >= 0; fitted on squared
                    log error (relative error) by projected gradient descent.
  B multiplicative: ridge (lambda=1, fixed) on log(minutes) with kind dummies
                    and log(1+each size) (all 9 size columns).
  Both: weight halves every 60 tasks (relative to the newest task), and a
  multiplicative factor per model name (two-pass: fit, then factor = weighted
  geometric mean of y/pred per model, clamped to [1/3, 3], refit). In the
  walk-forward the factors are frozen at their warm-up values (documented).

WALK-FORWARD TEST
  Time order; predict each task, then learn from it; first 100 rows warm-up;
  judge only qwen4-35b-a3b-nvfp4 with active_s > 0. Per method: median error
  as a factor = exp(median |log(pred/actual)|), on all judged tasks and on the
  subset where that method predicts >= 10 min. Methods: running median of the
  last 30 judged tasks; kind-only median of the last 30 of that kind; A and B
  with real sizes ("best case"); the chosen model with sizes replaced by the
  running median sizes of that kind ("no size given"). Coverage: actual inside
  the running q20..q80 band of earlier predictions of the same variant (>= 10
  earlier, target ~60%). Error per block of 50 judged tasks (best case).
  Choice: A vs B by best-case error on all tasks; within 5% -> A. No tuning
  afterwards.

Python: needs numpy (system python3 has it). Stdlib otherwise.
"""
import argparse
import bisect
import json
import math
import os
import random
import re
import sys
import time
from collections import Counter, deque
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import task_times  # noqa: E402  (timing: active_s, waits, filters)

DATA_DIR = ROOT / "data"
MODEL_JSON = DATA_DIR / "eta_model.json"
ROWS_JSONL = DATA_DIR / "eta_rows.jsonl"
STATE_JSON = DATA_DIR / "eta_state.json"
SESSION_GLOB = task_times.SESS_GLOB

JUDGED_MODEL = "qwen4-35b-a3b-nvfp4"
HALF_LIFE = 60.0          # weight halves every 60 tasks
WARMUP = 100              # rows before the first prediction
RIDGE_LAMBDA = 1.0        # fixed for model B
KINDS = ("write-code", "fix-code", "analysis", "research",
         "build-install", "docs", "other")
KIND_IDX = {k: i for i, k in enumerate(KINDS)}

CODE_EXTS = {".py", ".rs", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs",
             ".c", ".h", ".cpp", ".hpp", ".cc", ".go", ".rb", ".java", ".sh",
             ".bash", ".zsh", ".pl", ".lua", ".php", ".swift", ".kt", ".cs",
             ".scala", ".hs", ".ex", ".exs", ".erl", ".clj", ".jl", ".r",
             ".sql"}
DOC_EXTS = {".md", ".txt"}

WEB_TOOLS = {"web_fetch", "web_search", "advanced_search", "extra_search",
             "platform_search"}
SEARCH_TOOLS = {"grep", "glob", "web_search", "advanced_search",
                "extra_search", "platform_search"}
SHELL_TOOLS = {"bash", "run_as_root"}

SIZE_COLS = ("code_lines", "doc_lines", "files_touched", "read_lines",
             "searches", "commands", "builds", "tests", "web_calls")
# Model A price terms, in this order:
PRICE_COLS = ("code_lines", "read_lines", "builds", "commands", "files_touched")
PRICE_NAMES = ("per_100_code_lines", "per_1000_read_lines", "per_build",
               "per_command", "per_file_touched")

RE_PLANNER = re.compile(
    r"Planner estimate:\s*(\d+(?:\.\d+)?)\s*[-\u2013\u2014]\s*(\d+(?:\.\d+)?)\s*min,?\s*(\d+(?:\.\d+)?)\s*lines")
RE_PATCH_FILE = re.compile(r"^\*\*\* (Add File|Update File|Delete File): ?(.*)$")
RE_PATCH_PATH = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.*)$", re.M)
RE_BUILD_SEG = re.compile(
    r"(?:make|cmake|ninja|meson)(?:\s|$)|cargo\s+(?:build|check|install)|"
    r"pip3?\s+install|"
    r"python3?\s+(?:-m\s+pip\s+)?install|npm\s+(?:install|ci|i)(?:\s|$)|"
    r"pnpm\s+(?:install|add)|yarn(?:\s+install)?(?:\s|$)|apt(?:-get)?\s+install|"
    r"docker\s+(?:build|compose\s+build)|go\s+(?:build|install)|gcc(?:\s|$)|"
    r"g\+\+(?:\s|$)|clang(?:\s|$)|rustc(?:\s|$)|mvn(?:\s|$)|gradle(?:\s|$)")
RE_TEST_SEG = re.compile(
    r"(?:pytest|python3?\s+-m\s+(?:pytest|unittest)|unittest|cargo\s+test|"
    r"go\s+test|npm\s+(?:run\s+)?test|yarn\s+test|pnpm\s+(?:run\s+)?test|"
    r"jest|mocha|ctest|bazel\s+test)(?:\s|$)")
RE_HEREDOC_A = re.compile(  # cat/tee > file <<'EOF'
    r"(?:cat|tee)\s+(?:-a\s+)?(?:>>?|1>)\s*([^\s;|&<>]+)\s*"
    r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\2")
RE_HEREDOC_B = re.compile(  # cat/tee <<'EOF' > file
    r"(?:cat|tee)\s+(?:-a\s+)?<<-?\s*(['\"]?)([A-Za-z_]\w*)\1"
    r"\s*(?:>>?|1>)\s*([^\s;|&<>]+)")

# Decode cache so task_times.parse_session and the tool-call pass share work.
_DECODE_CACHE = {}
_ORIG_DECODE = task_times.decode  # keep the real one before patching


def _decode(path):
    if path not in _DECODE_CACHE:
        if len(_DECODE_CACHE) >= 16:  # bound memory: keep a small LRU window
            for old in list(_DECODE_CACHE)[:-8]:
                _DECODE_CACHE.pop(old, None)
        _DECODE_CACHE[path] = _ORIG_DECODE(path)
    return _DECODE_CACHE[path]


task_times.decode = _decode


# ---------------------------------------------------------------- rules ----

def classify_kind(s):
    """Fixed rules from the module docstring. s: dict of size columns."""
    written = s["code_lines"] + s["doc_lines"]
    if s["builds"] + s["tests"] >= 2 and written <= 30 and s["commands"] >= 3:
        return "build-install"
    if s["web_calls"] >= 2 and written == 0:
        return "research"
    if s["doc_lines"] >= 30 and s["doc_lines"] >= 2 * s["code_lines"]:
        return "docs"
    if written <= 10 and s["commands"] >= 5:
        return "analysis"
    if s["code_lines"] >= 80 and s["code_lines"] >= s["doc_lines"]:
        return "write-code"
    if 0 < written < 80:
        return "fix-code"
    return "other"


def _path_class(path):
    ext = os.path.splitext(str(path))[1].lower()
    if ext in CODE_EXTS:
        return "code"
    if ext in DOC_EXTS:
        return "doc"
    return "other"


def _until_delim(rest, delim):
    lines = rest.split("\n")
    if lines and lines[0] == "":
        lines = lines[1:]  # remainder of the opener line, not content
    out = []
    for ln in lines:
        if ln.strip() == delim:
            return "\n".join(out)
        out.append(ln)
    return None  # unparseable: no closing delimiter


def heredoc_writes(cmd):
    """[(path, n_lines)] for bash heredocs that write a file, if parseable."""
    out = []
    for m in RE_HEREDOC_A.finditer(cmd):
        block = _until_delim(cmd[m.end():], m.group(3))
        if block is not None:
            out.append((m.group(1), len(block.splitlines())))
    for m in RE_HEREDOC_B.finditer(cmd):
        block = _until_delim(cmd[m.end():], m.group(2))
        if block is not None:
            out.append((m.group(3), len(block.splitlines())))
    return out


def patch_writes(patch_text):
    """(added_lines, files) from an apply_patch input, best effort."""
    added = files = 0
    for ln in patch_text.splitlines():
        if RE_PATCH_FILE.match(ln):
            files += 1
            continue
        if ln.startswith("***"):
            continue
        if ln.startswith("+"):
            added += 1
    return added, files


def shell_builds_tests(cmd):
    builds = tests = 0
    for seg in re.split(r"&&|\|\||;|\n", cmd):
        seg = re.sub(r"^(sudo\s+|env\s+\S+\s+)+", "", seg.strip())
        if not seg:
            continue
        if RE_BUILD_SEG.match(seg):
            builds += 1
        if RE_TEST_SEG.match(seg):
            tests += 1
    return builds, tests


def sizes_from_calls(calls, read_result_lines):
    """calls: [(time, callId, name, args)]; read_result_lines: {cid: lines}."""
    s = {c: 0 for c in SIZE_COLS}
    files = set()
    for _ms, cid, name, args in calls:
        if name == "write":
            path = str(args.get("file_path") or "")
            n = len(str(args.get("content") or "").splitlines())
            cls = _path_class(path)
            if cls == "code":
                s["code_lines"] += n
            elif cls == "doc":
                s["doc_lines"] += n
            if path:
                files.add(path)
        elif name == "edit":
            path = str(args.get("file_path") or "")
            n = len(str(args.get("new_string") or "").splitlines())
            cls = _path_class(path)
            if cls == "code":
                s["code_lines"] += n
            elif cls == "doc":
                s["doc_lines"] += n
            if path:
                files.add(path)
        elif name == "apply_patch":
            text = str(args.get("input") or "")
            added, _nf = patch_writes(text)
            paths = RE_PATCH_PATH.findall(text)
            if any(_path_class(p) == "code" for p in paths):
                s["code_lines"] += added
            else:
                s["doc_lines"] += added
            files.update(paths)
        elif name in SHELL_TOOLS:
            s["commands"] += 1
            cmd = str(args.get("command") or "")
            b, t = shell_builds_tests(cmd)
            s["builds"] += b
            s["tests"] += t
            for path, n in heredoc_writes(cmd):
                cls = _path_class(path)
                if cls == "code":
                    s["code_lines"] += n
                elif cls == "doc":
                    s["doc_lines"] += n
                files.add(path)
        elif name in SEARCH_TOOLS:
            s["searches"] += 1
        elif name in WEB_TOOLS:
            s["web_calls"] += 1
    # `read` lines come from results, matched by call id (max per call).
    for _cid, n in read_result_lines.items():
        s["read_lines"] += n
    s["files_touched"] = len(files)
    return s


def parse_session_rows(path):
    """Rows for one session file: timing from task_times, sizes from tools."""
    turns = []
    excl = Counter()
    task_times.parse_session(path, turns, excl)
    text = _DECODE_CACHE.get(path)
    if text is None:
        return []
    kept = [t for t in turns
            if t.get("no_end") is None and t.get("prompt") is not None
            and t.get("reason") != "aborted" and t.get("steps", 0) >= 3]
    kept.sort(key=lambda t: t["start_ms"])
    starts = [t["start_ms"] for t in kept]

    calls = []          # (time, callId, name, args)
    read_ids = set()
    read_lines = {}     # callId -> max result lines
    for line in text.splitlines():
        if '"type":"tool/call"' in line:
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            d = ev.get("data") or {}
            nm = d.get("name")
            ms = ev.get("time")
            if not nm or not isinstance(ms, (int, float)):
                continue
            a = d.get("arguments")
            if isinstance(a, str):
                try:
                    a = json.loads(a)
                except json.JSONDecodeError:
                    a = {}
            if not isinstance(a, dict):
                a = {}
            if nm == "read" and d.get("callId"):
                read_ids.add(d["callId"])
            calls.append((ms, d.get("callId"), nm, a))
        elif '"type":"tool/result"' in line and read_ids:
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            d = ev.get("data") or {}
            msg = d.get("message") or {}
            src = msg.get("source") or {}
            cid = src.get("callId") or d.get("toolCallId")
            if cid in read_ids:
                txt = "".join(c.get("text", "") for c in (msg.get("content") or [])
                              if isinstance(c, dict) and c.get("type") == "text")
                n = len(txt.splitlines())
                if n > read_lines.get(cid, 0):
                    read_lines[cid] = n

    calls.sort(key=lambda c: c[0])  # events are chronological; be safe
    taken = set()
    out = []
    for t in kept:
        lo, hi = t["start_ms"], t["end_ms"]
        turn_calls = []
        for idx, c in enumerate(calls):
            if idx in taken:
                continue
            if c[0] < lo:
                continue
            if c[0] > hi:
                break  # calls are time-sorted; later calls belong to later turns
            taken.add(idx)
            turn_calls.append(c)
        sizes = sizes_from_calls(turn_calls, read_lines)
        sizes["kind"] = classify_kind(sizes)
        prompt = t.get("prompt") or ""
        m = RE_PLANNER.search(prompt)
        est = (float(m.group(1)), float(m.group(2)), float(m.group(3))) if m else (None, None, None)
        out.append({
            "file": str(path),
            "session": t.get("session") or Path(path).parent.name,
            "turn": t.get("turn"),
            "start_ts": t["start_ms"] / 1000.0,
            "end_ts": t["end_ms"] / 1000.0,
            "model": t.get("model") or "",
            "effort": t.get("effort") or "",
            "active_s": round(t["active"], 2),
            "steps": t["steps"],
            "cwd": t.get("cwd") or "",
            "title": (t.get("title") or "")[:120],
            "est_lo": est[0], "est_hi": est[1], "est_lines": est[2],
            **sizes,
        })
    return out


# ---------------------------------------------------------------- models ----

def _weights(n, half_life=HALF_LIFE):
    """Weight halves every `half_life` tasks; newest row has weight 1."""
    return np.array([0.5 ** ((n - 1 - i) / half_life) for i in range(n)])


def _row_sizes(r):
    return [float(r.get(c, 0) or 0) for c in SIZE_COLS]


def _additive_design(rows):
    """kind one-hot (7) + price columns (5), in rows order."""
    n = len(rows)
    X = np.zeros((n, len(KINDS) + len(PRICE_COLS)))
    for i, r in enumerate(rows):
        X[i, KIND_IDX.get(r.get("kind"), len(KINDS) - 1)] = 1.0
        for j, c in enumerate(PRICE_COLS):
            X[i, len(KINDS) + j] = _price_value(r, c)
    return X


def _price_value(r, col):
    v = float(r.get(col, 0) or 0)
    if col == "code_lines":
        return v / 100.0
    if col == "read_lines":
        return v / 1000.0
    return v


def fit_additive_core(rows, y, w, warm=None, iters=80):
    """Gauss-Newton on sum w (log yhat - log y)^2 with coefficients >= 0.

    y: adjusted minutes (model factor already divided out). The model is
    linear in (bases, prices); only the log loss makes it nonlinear. Returns
    (bases[7], prices[5]), both >= 0. Deterministic: fixed init, fixed order.
    """
    X = _additive_design(rows)
    n_k, n_p = len(KINDS), len(PRICE_COLS)
    kidx = np.array([KIND_IDX.get(r.get("kind"), n_k - 1) for r in rows])
    y = np.maximum(np.asarray(y, float), 1e-6)
    logy = np.log(y)
    onehot = X[:, :n_k]
    x5 = X[:, n_k:]

    def parts(v):
        return v[:n_k], v[n_k:]

    def yhat_of(v):
        b, p = parts(v)
        return np.maximum(onehot @ b + x5 @ p, 1e-3)

    def obj(v):
        r = np.log(yhat_of(v)) - logy
        return float(np.sum(w * r * r))

    if warm is None:
        v = np.zeros(n_k + n_p)
        gy = float(np.mean(y))
        for k in range(n_k):
            m = kidx == k
            v[k] = float(np.mean(y[m])) if np.any(m) else gy
        v[n_k:] = 1e-3
    else:
        if isinstance(warm, tuple):  # (bases, prices) from a previous fit
            warm = np.concatenate([np.asarray(warm[0], float),
                                   np.asarray(warm[1], float)])
        v = np.maximum(np.asarray(warm, float).copy(), 0.0)
    f = obj(v)
    for _ in range(iters):
        yh = yhat_of(v)
        r = np.log(yh) - logy
        c = w / yh  # weights folded into the Jacobian scale
        g = np.concatenate([onehot.T @ (c * r), x5.T @ (c * r)])
        if np.max(np.abs(g)) < 1e-11:
            break
        # Gauss-Newton Hessian, block by block (bases are one-hot per kind).
        H = np.zeros((n_k + n_p, n_k + n_p))
        dkk = np.bincount(kidx, weights=c, minlength=n_k)
        np.fill_diagonal(H[:n_k, :n_k], dkk)
        for j in range(n_p):
            H[:n_k, n_k + j] = np.bincount(kidx, weights=c * x5[:, j], minlength=n_k)
            H[n_k + j, :n_k] = H[:n_k, n_k + j]
        H[n_k:, n_k:] = x5.T @ (c[:, None] * x5)
        H[np.diag_indices_from(H)] += 1e-9
        try:
            delta = np.linalg.solve(H, -g)
        except np.linalg.LinAlgError:
            delta = -np.linalg.lstsq(H, g, rcond=None)[0]
        improved = False
        alpha = 1.0
        for _ls in range(12):
            vn = np.maximum(v + alpha * delta, 0.0)
            fn = obj(vn)
            if fn < f - 1e-13:
                v, f = vn, fn
                improved = True
                break
            alpha *= 0.5
        if not improved:
            break
    bases, prices = parts(v)
    return bases, prices


def fit_multiplicative_core(rows, logy_adj, w):
    """Weighted ridge on log minutes: intercept + kind dummies + log1p sizes."""
    n = len(rows)
    D = np.zeros((n, 1 + len(KINDS) + len(SIZE_COLS)))
    D[:, 0] = 1.0
    for i, r in enumerate(rows):
        D[i, 1 + KIND_IDX.get(r.get("kind"), len(KINDS) - 1)] = 1.0
        for j, c in enumerate(SIZE_COLS):
            D[i, 1 + len(KINDS) + j] = math.log1p(float(r.get(c, 0) or 0))
    sw = np.sqrt(w)
    Dw = D * sw[:, None]
    yw = logy_adj * sw
    # Ridge: augment with sqrt(lambda) * I on all columns except the intercept.
    pen = np.zeros((D.shape[1], D.shape[1]))
    for j in range(1, D.shape[1]):
        pen[j, j] = math.sqrt(RIDGE_LAMBDA)
    A = np.vstack([Dw, pen])
    b = np.concatenate([yw, np.zeros(D.shape[1])])
    coef, *_ = np.linalg.lstsq(A, b, rcond=None)
    return coef


def _kind_of_row(r):
    return r.get("kind") if r.get("kind") in KIND_IDX else "other"


def predict_additive(params, rows, factors):
    bases, prices = params
    out = []
    for r in rows:
        v = bases[KIND_IDX[_kind_of_row(r)]]
        for j, c in enumerate(PRICE_COLS):
            v += prices[j] * _price_value(r, c)
        out.append(v * factors.get(r.get("model") or "", 1.0))
    return np.array(out)


def predict_multiplicative(params, rows, factors):
    coef = params
    out = []
    for r in rows:
        v = coef[0] + coef[1 + KIND_IDX[_kind_of_row(r)]]
        for j, c in enumerate(SIZE_COLS):
            v += coef[1 + len(KINDS) + j] * math.log1p(float(r.get(c, 0) or 0))
        out.append(math.exp(v) * factors.get(r.get("model") or "", 1.0))
    return np.array(out)


def _model_factors(rows, pred):
    """factor(m) = exp(weighted geomean of log(y/pred)) per model, clamped."""
    y = np.array([r["active_s"] / 60.0 for r in rows])
    w = _weights(len(rows))
    pred = np.maximum(pred, 1e-6)
    lr = np.log(y) - np.log(pred)
    factors = {}
    by_model = {}
    for i, r in enumerate(rows):
        by_model.setdefault(r.get("model") or "", []).append(i)
    for m, idx in by_model.items():
        idx = np.array(idx)
        if len(idx) < 5:
            factors[m] = 1.0
            continue
        fw = w[idx]
        f = math.exp(float(np.sum(fw * lr[idx]) / np.sum(fw)))
        factors[m] = min(max(f, 1.0 / 3.0), 3.0)
    return factors


def fit_model(rows):
    """Two-pass fit of both models with per-model factors. Returns dict."""
    rows = [r for r in rows if r.get("active_s", 0) > 0]
    rows.sort(key=lambda r: r["start_ts"])
    y = np.array([r["active_s"] / 60.0 for r in rows])
    w = _weights(len(rows))
    logy = np.log(np.maximum(y, 1e-6))

    # pass 1: no factors
    pa = fit_additive_core(rows, y, w)
    fa = _model_factors(rows, predict_additive(pa, rows, {}))
    pb = fit_multiplicative_core(rows, logy, w)
    fb = _model_factors(rows, predict_multiplicative(pb, rows, {}))

    # pass 2: refit with factors divided out
    y2 = y / np.array([fa.get(r.get("model") or "", 1.0) for r in rows])
    pa = fit_additive_core(rows, y2, w, warm=pa)
    l2 = logy - np.log(np.array([fb.get(r.get("model") or "", 1.0) for r in rows]))
    pb = fit_multiplicative_core(rows, l2, w)
    return {"additive": pa, "mult": pb, "fac_a": fa, "fac_b": fb, "rows": rows}


def err_factor(pred, actual):
    """exp(median |log(pred/actual)|); None if nothing to score."""
    pred = np.asarray(pred, float)
    actual = np.asarray(actual, float)
    ok = (pred > 0) & (actual > 0)
    if not np.any(ok):
        return None
    return float(math.exp(np.median(np.abs(np.log(pred[ok] / actual[ok])))))


# ------------------------------------------------------- walk-forward ------

def _median_size_vector(hist_rows, global_med):
    if not hist_rows:
        return list(global_med)
    arr = np.array(hist_rows, float)
    return list(np.median(arr, axis=0))


def walk_forward(rows):
    """Time-order test of item 4. rows: active_s > 0, any model."""
    rs = sorted(rows, key=lambda r: r["start_ts"])
    n = len(rs)
    res = {"n_rows": n, "warmup": WARMUP, "judged_model": JUDGED_MODEL,
           "half_life": HALF_LIFE}
    if n <= WARMUP + 10:
        res["error"] = f"need more than {WARMUP + 10} rows, have {n}"
        return res

    frozen = fit_model(rs[:WARMUP])
    fac_a, fac_b = frozen["fac_a"], frozen["fac_b"]
    pa, pb = frozen["additive"], frozen["mult"]
    fvec_a = np.array([fac_a.get(r.get("model") or "", 1.0) for r in rs[:WARMUP]])
    fvec_b = np.array([fac_b.get(r.get("model") or "", 1.0) for r in rs[:WARMUP]])
    y_warm = np.array([r["active_s"] / 60.0 for r in rs[:WARMUP]])
    glob_med = list(np.median(np.array([_row_sizes(r) for r in rs[:WARMUP]]), axis=0))

    def refit(train):
        nonlocal pa, pb
        y = np.array([r["active_s"] / 60.0 for r in train])
        w = _weights(len(train))
        fva = np.array([fac_a.get(r.get("model") or "", 1.0) for r in train])
        fvb = np.array([fac_b.get(r.get("model") or "", 1.0) for r in train])
        pa = fit_additive_core(train, y / fva, w, warm=pa)
        pb = fit_multiplicative_core(train, np.log(y / fvb), w)

    jud_hist = deque(maxlen=30)          # minutes of judged tasks
    kind_hist = {k: deque(maxlen=30) for k in KINDS}
    kind_size_hist = {k: deque(maxlen=30) for k in KINDS}
    ratio_hist = {"A_best": [], "B_best": [], "A_nosize": [], "B_nosize": []}
    recs = []

    for i, r in enumerate(rs):
        kind = _kind_of_row(r)
        sizes = _row_sizes(r)
        if i >= WARMUP:
            pred = {}
            pred["baseline"] = (float(np.median(jud_hist)) if len(jud_hist) >= 5
                                else None)
            kh = kind_hist[kind]
            pred["kind_only"] = float(np.median(kh)) if len(kh) >= 5 else None
            pred["A_best"] = float(predict_additive(pa, [r], fac_a)[0])
            pred["B_best"] = float(predict_multiplicative(pb, [r], fac_b)[0])
            med = _median_size_vector(kind_size_hist[kind], glob_med)
            r_ns = dict(r)
            for j, c in enumerate(SIZE_COLS):
                r_ns[c] = med[j]
            pred["A_nosize"] = float(predict_additive(pa, [r_ns], fac_a)[0])
            pred["B_nosize"] = float(predict_multiplicative(pb, [r_ns], fac_b)[0])
            rec = {"start_ts": r["start_ts"], "kind": kind, "model": r.get("model"),
                   "active_min": r["active_s"] / 60.0, "pred": pred}
            if r.get("model") == JUDGED_MODEL:
                rec["judged"] = True
                # coverage bands from earlier judged predictions of same variant
                for var in ("A_best", "B_best", "A_nosize", "B_nosize"):
                    hist = ratio_hist[var]
                    p = pred[var]
                    if p > 0 and len(hist) >= 10:
                        lo, hi = np.percentile(hist, [20, 80])
                        rec.setdefault("cover", {})[var] = bool(lo * p <= r["active_s"] / 60.0 <= hi * p)
                    ratio_hist[var].append(r["active_s"] / 60.0 / p if p > 0 else 0.0)
                recs.append(rec)
            if r.get("model") == JUDGED_MODEL:
                jud_hist.append(r["active_s"] / 60.0)
        kind_hist[kind].append(r["active_s"] / 60.0)
        kind_size_hist[kind].append(sizes)
        if i >= WARMUP:
            refit(rs[:i + 1])

    judged = [rec for rec in recs if rec.get("judged")]
    res["n_judged"] = len(judged)
    methods = ("baseline", "kind_only", "A_best", "B_best", "A_nosize", "B_nosize")
    errs = {}
    for m in methods:
        all_p = [rec["pred"][m] for rec in judged if rec["pred"][m]]
        all_y = [rec["active_min"] for rec in judged if rec["pred"][m]]
        sub = [(rec["pred"][m], rec["active_min"]) for rec in judged
               if rec["pred"][m] and rec["pred"][m] >= 10.0]
        errs[m] = {
            "all": err_factor(all_p, all_y),
            "ge10min": err_factor([p for p, _ in sub], [y for _, y in sub]),
            "n_ge10min": len(sub),
        }
    res["errors"] = errs

    ea, eb = errs["A_best"]["all"], errs["B_best"]["all"]
    if ea is None or eb is None:
        res["error"] = "not enough judged predictions to choose a model"
        res["recs"] = recs
        return res
    chosen = "A" if max(ea, eb) <= 1.05 * min(ea, eb) else ("A" if ea < eb else "B")
    res["chosen"] = chosen
    res["chosen_reason"] = (f"errA={ea:.4f} errB={eb:.4f}; within 5% -> A"
                            if max(ea, eb) <= 1.05 * min(ea, eb)
                            else f"errA={ea:.4f} errB={eb:.4f}")
    cv = chosen + "_best"
    cvn = chosen + "_nosize"
    cov = {}
    for var in (cv, cvn):
        vals = [rec["cover"].get(var) for rec in judged if rec.get("cover", {}).get(var) is not None]
        cov[var] = {"coverage": (float(np.mean(vals)) if vals else None), "n": len(vals)}
    res["coverage"] = cov

    blocks = []
    for b0 in range(0, len(judged), 50):
        chunk = judged[b0:b0 + 50]
        bp = [rec["pred"][cv] for rec in chunk]
        by = [rec["active_min"] for rec in chunk]
        np_ = [rec["pred"][cvn] for rec in chunk]
        blocks.append({"block": b0 // 50 + 1, "n": len(chunk),
                       "err_best": err_factor(bp, by),
                       "err_nosize": err_factor(np_, by)})
    res["blocks_of_50"] = blocks
    res["recs"] = recs
    return res


# ------------------------------------------------------------- output ------

def _jr(x, nd=4):
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return round(float(x), nd)
    return x


def _kind_counts(rows):
    c = Counter(_kind_of_row(r) for r in rows)
    return {k: c.get(k, 0) for k in KINDS}


def typical_minutes_table(rows, bucket_small=50, bucket_medium=300):
    """Per kind: p25/p50/p75 of actual minutes at small/medium/large size."""
    table = {}
    for k in KINDS:
        kr = [r for r in rows if _kind_of_row(r) == k and r.get("active_s", 0) > 0]
        table[k] = {}
        for name, pick in (
                ("small", lambda w: w <= bucket_small),
                ("medium", lambda w: bucket_small < w <= bucket_medium),
                ("large", lambda w: w > bucket_medium)):
            mins = sorted(r["active_s"] / 60.0 for r in kr
                          if pick(r.get("code_lines", 0) + r.get("doc_lines", 0)))
            mins_arr = np.array(mins) if mins else np.array([])
            table[k][name] = {
                "n": int(len(mins)),
                "p25_min": _jr(np.percentile(mins_arr, 25), 1) if len(mins) else None,
                "p50_min": _jr(np.percentile(mins_arr, 50), 1) if len(mins) else None,
                "p75_min": _jr(np.percentile(mins_arr, 75), 1) if len(mins) else None,
            }
    return table


def size_medians(rows):
    med = {}
    for k in KINDS:
        kr = [r for r in rows if _kind_of_row(r) == k]
        if kr:
            med[k] = [float(np.median([r.get(c, 0) or 0 for r in kr])) for c in SIZE_COLS]
    all_med = [float(np.median([r.get(c, 0) or 0 for r in rows])) for c in SIZE_COLS] if rows else [0.0] * len(SIZE_COLS)
    return {"by_kind": med, "all": all_med}


def chosen_predict_params(rows):
    """Refit everything from rows; return JSON-ready dict for both models."""
    fit = fit_model(rows)
    pa, pb, fa, fb = fit["additive"], fit["mult"], fit["fac_a"], fit["fac_b"]
    wf = walk_forward(rows)
    chosen = wf.get("chosen", "A")
    # in-sample ratio bands per kind for predict low/high (chosen model)
    if chosen == "A":
        pred = predict_additive(pa, rows, fa)
    else:
        pred = predict_multiplicative(pb, rows, fb)
    y = np.array([r["active_s"] / 60.0 for r in rows])
    ratios = y / np.maximum(pred, 1e-6)
    bands = {}
    for k in KINDS:
        rk = ratios[[i for i, r in enumerate(rows) if _kind_of_row(r) == k]]
        if len(rk) >= 5:
            bands[k] = [float(np.percentile(rk, 20)), float(np.percentile(rk, 80))]
    g = [float(np.percentile(ratios, 20)), float(np.percentile(ratios, 80))]
    for k in KINDS:
        bands.setdefault(k, g)

    out = {
        "generated": datetime.now().astimezone().date().isoformat(),
        "n_tasks": len(rows),
        "n_fitted": int(np.sum(y > 0)),
        "kind_counts": _kind_counts(rows),
        "half_life_tasks": HALF_LIFE,
        "walk_forward_warmup": WARMUP,
        "judged_model": JUDGED_MODEL,
        "chosen": chosen,
        "chosen_reason": wf.get("chosen_reason"),
        "additive": {
            "kind_base_minutes": {k: _jr(pa[0][i]) for i, k in enumerate(KINDS)},
            "prices": {name: _jr(pa[1][j]) for j, name in enumerate(PRICE_NAMES)},
            "model_factors": {m: _jr(f, 3) for m, f in sorted(fa.items())},
        },
        "multiplicative": {
            "intercept_log_minutes": _jr(pb[0]),
            "kind_log_offsets": {k: _jr(pb[1 + i]) for i, k in enumerate(KINDS)},
            "log_size_coefficients": {c: _jr(pb[1 + len(KINDS) + j])
                                      for j, c in enumerate(SIZE_COLS)},
            "model_factors": {m: _jr(f, 3) for m, f in sorted(fb.items())},
        },
        "errors_walk_forward": wf.get("errors"),
        "coverage_walk_forward": wf.get("coverage"),
        "blocks_of_50": wf.get("blocks_of_50"),
        "n_judged_walk_forward": wf.get("n_judged"),
        "sizes": {"columns": list(SIZE_COLS), **size_medians(rows)},
        "kind_bands_p20_p80_ratio": {k: [_jr(b[0]), _jr(b[1])] for k, b in bands.items()},
        "typical_minutes": typical_minutes_table(rows),
        "typical_buckets_written_lines": {"small_max": 50, "medium_max": 300},
    }
    # raw chosen params for predict (exact, unrounded)
    if chosen == "A":
        out["chosen_params"] = {"type": "A",
                                "bases": [float(v) for v in pa[0]],
                                "prices": [float(v) for v in pa[1]]}
    else:
        out["chosen_params"] = {"type": "B", "coef": [float(v) for v in pb]}
    return out, wf


def _atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load_rows(data_dir=DATA_DIR):
    p = Path(data_dir) / "eta_rows.jsonl"
    if not p.exists():
        return []
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def run_update(data_dir=DATA_DIR, glob_pat=SESSION_GLOB, verbose=True):
    """Idempotent: fingerprint session files, re-parse only new/changed ones."""
    t0 = time.time()
    data_dir = Path(data_dir)
    rows_path = data_dir / "eta_rows.jsonl"
    state_path = data_dir / "eta_state.json"
    model_path = data_dir / "eta_model.json"

    import glob as _glob
    files = sorted(_glob.glob(glob_pat))
    fp = {}
    for f in files:
        try:
            st = os.stat(f)
        except OSError:
            continue
        fp[str(f)] = {"mtime_ns": st.st_mtime_ns, "size": st.st_size}

    state = {"files": {}}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            state = {"files": {}}
    old_files = state.get("files") or {}
    changed = {p for p in fp if p not in old_files or old_files[p] != fp[p]}
    gone = {p for p in old_files if p not in fp}

    rows = load_rows(data_dir)
    n_before = len(rows)
    if changed or gone:
        drop = changed | gone
        rows = [r for r in rows if r.get("file") not in drop]
        for p in sorted(changed):
            try:
                rows.extend(parse_session_rows(p))
            except Exception as e:  # a bad file must not kill the update
                if verbose:
                    print(f"warn: {p}: {e}", file=sys.stderr)
    rows.sort(key=lambda r: (r["start_ts"], r.get("file", ""), r.get("turn") or 0))
    _atomic_write(rows_path, "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    _atomic_write(state_path, json.dumps({"files": fp}, sort_keys=True))

    summary = {"n_rows": len(rows), "n_new": len(rows) - n_before,
               "n_files_changed": len(changed), "elapsed_s": round(time.time() - t0, 2)}
    if not rows:
        summary["error"] = "no rows yet"
        return summary

    out, wf = chosen_predict_params(rows)
    _atomic_write(model_path, json.dumps(out, indent=2, sort_keys=True) + "\n")
    summary["kind_counts"] = out["kind_counts"]
    summary["chosen"] = out["chosen"]
    summary["errors"] = out.get("errors_walk_forward")
    summary["model_path"] = str(model_path)
    if verbose:
        _print_summary(rows, out, wf, summary)
    return summary


def _print_summary(rows, out, wf, summary):
    print(f"rows: {summary['n_rows']} (+{summary['n_new']} new), "
          f"{summary['n_files_changed']} session file(s) re-parsed, "
          f"{summary['elapsed_s']} s")
    print("kind counts:")
    for k, c in out["kind_counts"].items():
        print(f"  {k:14s} {c}")
    rng = random.Random(20261218)
    print("examples per kind (5 random, seed 20261218):")
    by_kind = {k: [] for k in KINDS}
    for r in rows:
        by_kind.setdefault(_kind_of_row(r), []).append(r)
    for k in KINDS:
        pool = by_kind.get(k, [])
        if not pool:
            print(f"  {k}: (none)")
            continue
        for r in rng.sample(pool, min(5, len(pool))):
            day = datetime.fromtimestamp(r["start_ts"]).strftime("%Y-%m-%d")
            print(f"  {k:13s} {r['session'][:8]} t{r['turn']} {day} "
                  f"{r['active_s'] / 60.0:7.1f} min | code={r['code_lines']} "
                  f"doc={r['doc_lines']} files={r['files_touched']} "
                  f"read={r['read_lines']} cmd={r['commands']} "
                  f"build={r['builds']} test={r['tests']} "
                  f"web={r['web_calls']} search={r['searches']}")
    if wf.get("errors"):
        print("walk-forward errors (exp median |log ratio|):")
        for m, e in wf["errors"].items():
            g = f"{e['ge10min']:.3f} (n={e['n_ge10min']})" if e["ge10min"] else "-"
            a = f"{e['all']:.3f}" if e["all"] else "-"
            print(f"  {m:10s} all {a}   >=10min {g}")
        print(f"chosen: {out['chosen']} — {out['chosen_reason']}")
    print(f"model: {summary['model_path']}")


# ------------------------------------------------------------- CLI ---------

def cmd_predict(args):
    model_path = Path(args.data_dir) / "eta_model.json"
    if not model_path.exists():
        print("no model yet: run 'eta.py update' first", file=sys.stderr)
        return 2
    out = json.loads(model_path.read_text(encoding="utf-8"))
    if args.kind not in KINDS:
        print(f"unknown kind {args.kind!r}; kinds: {', '.join(KINDS)}", file=sys.stderr)
        return 2
    med = out["sizes"]["by_kind"].get(args.kind) or out["sizes"]["all"]
    sizes = {
        "code_lines": args.code_lines if args.code_lines is not None else med[0],
        "doc_lines": args.doc_lines if args.doc_lines is not None else med[1],
        "files_touched": args.files if args.files is not None else med[2],
        "read_lines": args.read_lines if args.read_lines is not None else med[3],
        "searches": med[4],
        "commands": args.commands if args.commands is not None else med[5],
        "builds": args.builds if args.builds is not None else med[6],
        "tests": med[7],
        "web_calls": med[8],
    }
    row = {"kind": args.kind, "model": args.model, **sizes}
    cp = out["chosen_params"]
    fac = out["additive" if cp["type"] == "A" else "multiplicative"]["model_factors"]
    f = fac.get(args.model, 1.0)
    if cp["type"] == "A":
        pa = (np.array(cp["bases"]), np.array(cp["prices"]))
        typical = float(predict_additive(pa, [row], {args.model: f})[0])
    else:
        pb = np.array(cp["coef"])
        typical = float(predict_multiplicative(pb, [row], {args.model: f})[0])
    lo_q, hi_q = out["kind_bands_p20_p80_ratio"].get(args.kind, [0.5, 2.0])
    given = [n for n, v in (("code-lines", args.code_lines), ("doc-lines", args.doc_lines),
                            ("read-lines", args.read_lines),
                            ("files", args.files), ("builds", args.builds),
                            ("commands", args.commands)) if v is not None]
    used = [n for n in ("code", "doc", "files", "read", "search", "commands",
                        "build", "test", "web") if True]
    print(f"kind={args.kind} model={args.model} sizes: "
          + " ".join(f"{k}={int(v)}" for k, v in sizes.items())
          + ("" if given else " (all from kind medians)"))
    print(f"low {typical * lo_q:.1f} min | typical {typical:.1f} min | "
          f"high {typical * hi_q:.1f} min  (band p20-p80 of {args.kind} ratios)")
    return 0


def cmd_score(args):
    rows = load_rows(args.data_dir)
    if not rows:
        print("no rows yet: run 'eta.py update' first", file=sys.stderr)
        return 2
    model_path = Path(args.data_dir) / "eta_model.json"
    chosen = "A"
    if model_path.exists():
        chosen = json.loads(model_path.read_text(encoding="utf-8")).get("chosen", "A")
    est = [r for r in rows if r.get("est_lo") is not None and r.get("active_s", 0) > 0]
    print(f"rows with a planner estimate: {len(est)} (of {len(rows)})")
    if not est:
        return 0
    fit = fit_model([r for r in rows if r.get("active_s", 0) > 0])
    if chosen == "A":
        pred = predict_additive(fit["additive"], est, fit["fac_a"])
    else:
        pred = predict_multiplicative(fit["mult"], est, fit["fac_b"])
    actual = np.array([r["active_s"] / 60.0 for r in est])
    pmid = np.array([(r["est_lo"] + r["est_hi"]) / 2.0 for r in est])
    mine = err_factor(pmid, actual)
    models_e = err_factor(pred, actual)
    bias_min = float(np.median(np.log(pmid / actual)))
    inside = float(np.mean([(lo <= a <= hi) for lo, hi, a in
                            zip([r["est_lo"] for r in est],
                                [r["est_hi"] for r in est], actual)]))
    line_rows = [(r["est_lines"], r["code_lines"]) for r in est
                 if r.get("est_lines") and r.get("code_lines", 0) > 0]
    bias_lines = (float(np.median(np.log([e / c for e, c in line_rows])))
                  if line_rows else None)
    print(f"model used for comparison: {chosen}")
    print(f"my error   (planner midpoint vs actual): {mine:.3f}" if mine else "my error: -")
    print(f"model error (model vs actual):           {models_e:.3f}" if models_e else "model error: -")
    print(f"my bias in minutes (planner/actual, median log): {bias_min:+.3f}")
    if bias_lines is not None:
        print(f"my bias in lines (est/code written, median log, n={len(line_rows)}): {bias_lines:+.3f}")
    else:
        print("my bias in lines: no task with both an estimate and written code")
    print(f"actual inside [lo, hi] of my estimate: {inside:.0%}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data-dir", default=str(DATA_DIR))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("update", help="rebuild dataset from new sessions, refit, evaluate")
    p = sub.add_parser("predict", help="predict minutes for a task size")
    p.add_argument("--kind", required=True)
    p.add_argument("--code-lines", type=float)
    p.add_argument("--doc-lines", type=float)
    p.add_argument("--read-lines", type=float)
    p.add_argument("--files", type=float)
    p.add_argument("--builds", type=float)
    p.add_argument("--commands", type=float)
    p.add_argument("--model", default=JUDGED_MODEL)
    sub.add_parser("score", help="planner estimates vs the model")
    args = ap.parse_args(argv)
    if args.cmd == "update":
        run_update(data_dir=args.data_dir)
        return 0
    if args.cmd == "predict":
        return cmd_predict(args)
    if args.cmd == "score":
        return cmd_score(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
