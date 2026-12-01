#!/usr/bin/env python3
"""STEP 1 (context ceiling) and STEP 2 (drafter length) driver; resumable through inkling_text_ctx.launch()."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from inkling_text_ctx import launch, NOTES

def note(t):
    if t not in open(NOTES).read(): open(NOTES, "a").write("\n" + t + "\n\n")
    print(t, flush=True)

launch("c131072-ub64", 131072, 64, ["marker"])
largest = (131072, 64)
fail = None
for ctx in (163840, 196608, 262144):
    if launch(f"c{ctx}-ub64", ctx, 64, ["marker"]): largest = (ctx, 64)
    else: fail = ctx; break
if fail is not None and launch(f"c{fail}-ub32", fail, 32, ["marker"]): largest = (fail, 32)
ctx, ub = largest
cert = largest == (131072, 64) or launch(f"c{ctx}-ub{ub}-r2", ctx, ub, ["marker"])
note(f"**STEP 1 result: largest surviving text config c{ctx} -ub {ub}; certified (2 launches): {'y' if cert else 'n'}**"
     + ("" if fail is None else f" (first failure at -ub 64: c{fail})"))
for n in (3, 2, 5):
    launch(f"c131072-ub64-nmax{n}", 131072, 64, ["code", "prose"], nmax=n)
print("DONE", flush=True)
