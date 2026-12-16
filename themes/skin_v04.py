#!/usr/bin/env python3
"""neon-nocturno 0.4: same look, no per-frame cost. Usage: skin_v04.py skin.css"""
import sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
R = [
("""/* faint scanlines over everything, never catches clicks */
body[data-ds-dark-theme]::after {
  content:""; position:fixed; inset:0; pointer-events:none; z-index:2147483000;
  background:repeating-linear-gradient(0deg,#FFFFFF05 0 1px,transparent 1px 3px);
}
""", ""),
("  background:linear-gradient(rgba(3,9,13,var(--nn-dim)),rgba(3,9,13,var(--nn-dim))), var(--nn-wall) center 55%/cover no-repeat, var(--nn-bg);",
 "  /* scanlines are a static background layer now, not a full-window overlay that is recomposited every frame */\n"
 "  background:repeating-linear-gradient(0deg,#FFFFFF05 0 1px,transparent 1px 3px), linear-gradient(rgba(3,9,13,var(--nn-dim)),rgba(3,9,13,var(--nn-dim))), var(--nn-wall) center 55%/cover no-repeat, var(--nn-bg);"),
("  background-color:var(--nn-sidebar); backdrop-filter:blur(10px) saturate(1.1); text-shadow:0 1px 2px #000000CC;",
 "  /* pre-blurred copy of the wallpaper, pinned to the window like the body one: looks like frosted glass, costs no live blur */\n"
 "  background:linear-gradient(#040E14C7,#040E14C7), url(assets/wallpaper-blur.jpg) center 55%/cover no-repeat fixed; text-shadow:0 1px 2px #000000CC;"),
]
for i, (old, new) in enumerate(R, 1):
    n = s.count(old)
    if n != 1:
        sys.exit(f"anchor {i} found {n} times (expected 1); file left unchanged")
for old, new in R:
    s = s.replace(old, new)
open(p, "w", encoding="utf-8").write(s)
print("patched", p, "with", len(R), "edits")
