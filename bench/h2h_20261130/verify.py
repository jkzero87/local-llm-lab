#!/usr/bin/env python3
"""Extract the largest fenced code block from an answer file and run the task's pytest file on it (30 s timeout).
Usage: verify.py <B|C> <answer.txt>  -> prints PASS/FAIL and the pytest summary; exit 0 on PASS."""
import os, re, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
def verify(task, text):
    blocks = re.findall(r"```(?:python|py)?[^\n]*\n(.*?)```", text, re.S)
    if not blocks: return False, "no code block"
    with tempfile.TemporaryDirectory() as tmp:
        open(os.path.join(tmp, "solution.py"), "w").write(max(blocks, key=len))
        shutil.copy(os.path.join(HERE, f"test_{task}.py"), tmp)
        try:
            p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"test_{task}.py"],
                               cwd=tmp, capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            return False, "timeout 30 s"
        return p.returncode == 0, p.stdout[-3000:] + p.stderr[-1000:]
if __name__ == "__main__":
    ok, out = verify(sys.argv[1], open(sys.argv[2]).read())
    print(out); print("PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
