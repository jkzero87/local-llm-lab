#!/usr/bin/env python3
"""Tests for tools/eta.py.

Run:  python3 -m pytest tools/test_eta.py -q     (needs numpy; system python3)
  or: python3 tools/test_eta.py

1. The fixed kind rules on a tiny fixture (plus heredoc/patch/shell parsing).
2. `update` run twice on a fixture session gives the same model file.
3. The additive fit recovers known prices from made-up data within 15%.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eta  # noqa: E402

# ---------------------------------------------------------------- 1. rules --

def _sizes(code=0, doc=0, files=0, read=0, searches=0, commands=0,
           builds=0, tests=0, web=0):
    return {"code_lines": code, "doc_lines": doc, "files_touched": files,
            "read_lines": read, "searches": searches, "commands": commands,
            "builds": builds, "tests": tests, "web_calls": web}


def test_kind_rules():
    cases = [
        # (expected kind, sizes)
        ("build-install", _sizes(commands=6, builds=3, tests=1)),
        ("build-install", _sizes(commands=4, builds=1, tests=1, code=10)),
        ("research", _sizes(web=3, read=500, commands=4)),
        ("docs", _sizes(doc=60, code=5, files=2)),
        ("docs", _sizes(doc=40, code=0, files=1)),
        ("analysis", _sizes(commands=8, read=900, searches=3)),
        ("analysis", _sizes(commands=5, doc=5)),
        ("write-code", _sizes(code=200, files=5, commands=12)),
        ("write-code", _sizes(code=100, doc=30, files=3)),
        ("fix-code", _sizes(code=30, files=2, commands=9)),
        ("fix-code", _sizes(code=10, doc=10, files=3)),
        # rule order wins: builds+tests with little writing is build-install
        ("build-install", _sizes(commands=5, builds=2, doc=20)),
        # 2 web calls but wrote code -> not research
        ("fix-code", _sizes(code=20, web=2)),
        # doc >= 30 and doc >= 2*code beats write-code only if code < 80
        ("docs", _sizes(code=14, doc=30)),
        # nothing much happened
        ("other", _sizes(commands=2, read=10)),
        ("other", _sizes(code=100, doc=500)),  # doc >= 2*code? 500 >= 200 -> docs
    ]
    # the last case actually classifies as docs; check the rule engine directly
    for want, s in cases[:-1]:
        got = eta.classify_kind(s)
        assert got == want, f"{s} -> {got}, expected {want}"
    assert eta.classify_kind(cases[-1][1]) == "docs"


def test_heredoc_and_patch_and_shell_parsing():
    cmd = "cd /tmp && cat > notes.md <<'EOF'\n# hi\nline2\nEOF\n"
    assert eta.heredoc_writes(cmd) == [("notes.md", 2)]
    cmd2 = "cat <<'EOF' > app.py\nx = 1\ny = 2\nz = 3\nEOF\n"
    assert eta.heredoc_writes(cmd2) == [("app.py", 3)]
    # heredoc to a command (python3 -) is not a file write
    assert eta.heredoc_writes("python3 - <<'EOF'\nprint(1)\nEOF") == []
    # unclosed heredoc: unparseable, no lines counted
    assert eta.heredoc_writes("cat > x.py <<'EOF'\nno end here\n") == []

    patch = ("*** Begin Patch\n*** Add File: tools/new.py\n"
             "+import os\n+def f():\n+    pass\n*** End Patch\n")
    assert eta.patch_writes(patch) == (3, 1)
    patch2 = ("*** Begin Patch\n*** Update File: a.md\n@@\n-old\n+new1\n"
              "+new2\n*** End Patch\n")
    assert eta.patch_writes(patch2) == (2, 1)

    b, t = eta.shell_builds_tests("cargo build && pytest -q && make")
    assert (b, t) == (2, 1), (b, t)
    b, t = eta.shell_builds_tests("ls && git status")
    assert (b, t) == (0, 0)
    b, t = eta.shell_builds_tests("formatter.py x")  # word-boundary, not substring
    assert b == 0


def test_sizes_from_calls():
    calls = [
        (1, "c1", "write", {"file_path": "/x/tools/a.py",
                            "content": "l1\nl2\nl3\n"}),
        (2, "c2", "edit", {"file_path": "/x/docs/n.md",
                           "old_string": "a", "new_string": "b\nc\n"}),
        (3, "c3", "apply_patch", {"input": "*** Begin Patch\n"
                                           "*** Update File: /x/tools/b.py\n@@\n-x\n+y\n+z\n"
                                           "*** End Patch\n"}),
        (4, "c4", "bash", {"command": "cat > /x/scratch.py <<'EOF'\nq\nEOF\nmake\n"}),
        (5, "c5", "read", {}),
        (6, "c6", "grep", {"pattern": "x"}),
        (7, "c7", "web_fetch", {"url": "http://e.org"}),
    ]
    s = eta.sizes_from_calls(calls, {"c5": 12})
    assert s["code_lines"] == 3 + 2 + 1, s  # a.py 3 + b.py patch 2 ... scratch.py 1?
    assert s["doc_lines"] == 2, s
    assert s["files_touched"] == 4, s
    assert s["read_lines"] == 12
    assert s["searches"] == 1 and s["web_calls"] == 1
    assert s["commands"] == 1 and s["builds"] == 1


# ------------------------------------------------------- 2. idempotence -----

def _fake_session_text():
    ev = [
        {"type": "session", "cwd": "/tmp/fake", "id": "session-test"},
        {"type": "model/selection", "time": 1000,
         "data": {"model": "qwen4-35b-a3b-nvfp4", "reasoningEffort": "high"}},
        {"type": "turn/start", "time": 1000, "data": {"turn": 1}},
        {"type": "user/message", "time": 1001,
         "data": {"source": {"kind": "user"},
                  "content": [{"type": "text",
                               "text": "Planner estimate: 5-9 min, 40 lines\n"
                                       "Task: write a thing"}]}},
        {"type": "step/start", "time": 1002, "data": {}},
        {"type": "step/start", "time": 1003, "data": {}},
        {"type": "step/start", "time": 1004, "data": {}},
        {"type": "tool/call", "time": 1005,
         "data": {"turn": 1, "step": 1, "callId": "c1", "name": "write",
                  "arguments": json.dumps({"file_path": "/tmp/fake/app.py",
                                           "content": "a\n" * 30})}},
        {"type": "tool/call", "time": 1006,
         "data": {"turn": 1, "step": 2, "callId": "c2", "name": "bash",
                  "arguments": json.dumps({"command": "python3 -m pytest -q"})}},
        {"type": "tool/result", "time": 1007,
         "data": {"message": {"role": "tool",
                              "source": {"kind": "tool", "callId": "c2"},
                              "content": [{"type": "text", "text": "ok\n"}]}}},
        {"type": "turn/end", "time": 61000, "data": {"reason": {"kind": "done"}}},
    ]
    # compact separators: task_times matches lines on '"type":"..."' markers
    return "".join(json.dumps(e, separators=(",", ":")) + "\n" for e in ev)


def _make_fake_session(dirpath):
    sess_dir = Path(dirpath) / "sessions" / "--fake--" / "session-test"
    sess_dir.mkdir(parents=True)
    raw = Path(dirpath) / "raw.jsonl"
    raw.write_text(_fake_session_text(), encoding="utf-8")
    zst = sess_dir / "session.v4.jsonl.zstd"
    subprocess.run(["zstd", "-q", "-f", "-o", str(zst), str(raw)], check=True)
    return str(Path(dirpath) / "sessions" / "*/*/session.v4.jsonl.zstd")


def test_update_twice_same_file():
    with tempfile.TemporaryDirectory() as td:
        data_dir = Path(td) / "data"
        glob_pat = _make_fake_session(td)
        s1 = eta.run_update(data_dir=data_dir, glob_pat=glob_pat, verbose=False)
        model1 = (data_dir / "eta_model.json").read_bytes()
        rows1 = (data_dir / "eta_rows.jsonl").read_bytes()
        s2 = eta.run_update(data_dir=data_dir, glob_pat=glob_pat, verbose=False)
        model2 = (data_dir / "eta_model.json").read_bytes()
        rows2 = (data_dir / "eta_rows.jsonl").read_bytes()
        assert s1["n_rows"] == 1 and s2["n_rows"] == 1, (s1, s2)
        assert s2["n_new"] == 0, s2
        assert model1 == model2, "model file changed between two updates"
        assert rows1 == rows2, "rows file changed between two updates"
        out = json.loads(model2)
        assert out["n_tasks"] == 1
        # the fake task: 30 written code lines -> fix-code; 1 test run
        assert out["kind_counts"]["fix-code"] == 1, out["kind_counts"]


def test_row_content():
    with tempfile.TemporaryDirectory() as td:
        glob_pat = _make_fake_session(td)
        eta._DECODE_CACHE.clear()
        files = __import__("glob").glob(glob_pat)
        rows = eta.parse_session_rows(list(files)[0])
        assert len(rows) == 1
        r = rows[0]
        assert r["code_lines"] == 30 and r["doc_lines"] == 0
        assert r["files_touched"] == 1
        assert r["commands"] == 1 and r["tests"] == 1
        assert r["active_s"] == 60.0, r["active_s"]
        assert r["model"] == "qwen4-35b-a3b-nvfp4"
        assert (r["est_lo"], r["est_hi"], r["est_lines"]) == (5.0, 9.0, 40.0)
        assert r["kind"] == "fix-code"


# ---------------------------------------------------- 3. price recovery -----

def test_additive_recovers_known_prices():
    rng = np.random.default_rng(7)
    base_true = {k: 2.0 + 3.0 * i for i, k in enumerate(eta.KINDS)}
    p_true = np.array([0.5, 2.0, 1.5, 0.25, 0.8])  # code/100, read/1000, build, cmd, file
    rows = []
    for i in range(160):
        kind = eta.KINDS[i % len(eta.KINDS)]
        code = float(rng.integers(0, 600))
        read = float(rng.integers(0, 4000))
        builds = float(rng.integers(0, 6))
        cmds = float(rng.integers(0, 40))
        files = float(rng.integers(0, 12))
        x = np.array([code / 100.0, read / 1000.0, builds, cmds, files])
        minutes = base_true[kind] + float(p_true @ x)
        rows.append({"kind": kind, "model": "m1", "start_ts": 1000.0 + i,
                     "active_s": minutes * 60.0,
                     "code_lines": code, "doc_lines": 0, "files_touched": files,
                     "read_lines": read, "searches": 0, "commands": cmds,
                     "builds": builds, "tests": 0, "web_calls": 0})
    y = np.array([r["active_s"] / 60.0 for r in rows])
    w = eta._weights(len(rows))
    bases, prices = eta.fit_additive_core(rows, y, w, iters=2000)
    for j, name in enumerate(eta.PRICE_NAMES):
        assert abs(prices[j] - p_true[j]) <= 0.15 * p_true[j], \
            f"{name}: {prices[j]} vs {p_true[j]}"
    for i, k in enumerate(eta.KINDS):
        assert abs(bases[i] - base_true[k]) <= 0.15 * base_true[k], \
            f"base {k}: {bases[i]} vs {base_true[k]}"
    pred = eta.predict_additive((bases, prices), rows, {})
    assert np.max(np.abs(np.log(pred / y))) < 0.02


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as e:
                fails += 1
                print(f"FAIL {name}: {e}")
    sys.exit(1 if fails else 0)
