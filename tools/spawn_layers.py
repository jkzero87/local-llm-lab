#!/usr/bin/env python3
"""Time each layer of the chain dsh uses to launch a bash tool command on Linux.

Run it in a normal terminal, NOT inside a dsh agent task: the agent's bash
already runs inside bwrap, where bwrap cannot nest and the numbers would be
wrong.

Layers (each runs `bash -c true`, the same payload as the tool-timing probes):

  bash          bash -c true
  bwrap         bwrap <dsh's args> -- bash -c true
  scope         systemd-run --user --scope ... -- bash -c true
  scope+bwrap   systemd-run --user --scope ... -- bwrap <dsh's args> -- bash -c true

bwrap args are the ones dsh builds (packages/util/bwrap/src/index.ts:38-41):
--ro-bind / / --dev /dev --unshare-pid --proc /proc --die-with-parent, plus
one --bind per writable root (here: the repo and /tmp).
systemd-run options are the ones dsh passes (subprocess-local/src/linux-scope.ts):
--user --scope --quiet --collect [--expand-environment=no] --unit=<unique>.

The dsh runner (~0.7 ms, measured before) is left out.
Rounds are interleaved (every layer once per round) so load drift hits all
layers alike. Times include Python's own spawn cost; the `bash` row is that
baseline.

Usage: spawn_layers.py [rounds]   (default 30)
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

PAYLOAD = ["bash", "-c", "true"]
REPO = str(Path(__file__).resolve().parent.parent)


def bwrap_args():
    args = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--unshare-pid", "--proc", "/proc", "--die-with-parent"]
    for root in (REPO, "/tmp"):
        args += ["--bind", root, root]
    return args + ["--"]


def scope_options():
    base = ["systemd-run", "--user", "--scope", "--quiet", "--collect"]
    trial = subprocess.run(base + ["--expand-environment=no", f"--unit=dsh-layers-probe-{os.getpid()}", "--", "true"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return base + (["--expand-environment=no"] if trial.returncode == 0 else [])


def nearest_rank(values, q):
    ordered = sorted(values)
    index = -(-len(ordered) * q // 100) - 1
    return ordered[max(0, min(len(ordered) - 1, int(index)))]


def main(argv):
    rounds = int(argv[1]) if len(argv) > 1 else 30
    counter = 0
    layers = [("bash", lambda: PAYLOAD)]
    if shutil.which("bwrap"):
        layers.append(("bwrap", lambda: bwrap_args() + PAYLOAD))
    if shutil.which("systemd-run"):
        scope = scope_options()

        def unit():
            nonlocal counter
            counter += 1
            return f"--unit=dsh-layers-{os.getpid()}-{counter}"

        layers.append(("scope", lambda: scope + [unit(), "--"] + PAYLOAD))
        if shutil.which("bwrap"):
            layers.append(("scope+bwrap", lambda: scope + [unit(), "--"] + bwrap_args() + PAYLOAD))
    missing = [name for name, cmd in (("bwrap", "bwrap"), ("systemd-run", "systemd-run")) if not shutil.which(cmd)]
    if missing:
        print("WARNING: not found, layers skipped:", ", ".join(missing))

    times = {name: [] for name, _ in layers}
    failures = {name: 0 for name, _ in layers}
    for _ in range(rounds):
        for name, build in layers:
            command = build()
            start = time.perf_counter()
            result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            elapsed = (time.perf_counter() - start) * 1000
            if result.returncode != 0:
                failures[name] += 1
                if failures[name] == 1:
                    print(f"WARNING: {name} failed (exit {result.returncode}): {result.stderr.decode(errors='replace').strip()[:300]}")
                continue
            times[name].append(elapsed)

    print(f"spawn_layers: {rounds} interleaved rounds, payload: {' '.join(PAYLOAD)}")
    print(f"  {'layer':<12} {'n':>3} {'p50':>9} {'p90':>9} {'max':>9}   (ms)")
    for name, _ in layers:
        values = times[name]
        if values:
            print(f"  {name:<12} {len(values):>3} {nearest_rank(values, 50):9.3f} "
                  f"{nearest_rank(values, 90):9.3f} {max(values):9.3f}")
        else:
            print(f"  {name:<12}   0  (all failed)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
