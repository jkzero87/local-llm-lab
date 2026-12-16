#!/usr/bin/env python3
"""Neon Nocturno wallpaper: original cyberpunk-noir alley (static SVG, no filters).
Usage: python3 gen_bg.py OUT.svg"""
import random, sys
W, H = 1600, 1000
VX, VY = 800, 430          # vanishing point (fog source)
STREET = 760               # street line
r = random.Random(87)
NEON = ["#22E4F2", "#FF2E88", "#FFB347", "#7FE8E0"]
o = []; a = o.append
a(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" preserveAspectRatio="xMidYMid slice">')
a('<defs>'
  '<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#03090D"/>'
  '<stop offset=".45" stop-color="#0B2A31"/><stop offset=".76" stop-color="#123E45"/><stop offset="1" stop-color="#02060A"/></linearGradient>'
  f'<radialGradient id="fog" cx="{VX/W:.3f}" cy="{VY/H:.3f}" r=".45"><stop offset="0" stop-color="#8FF5EC" stop-opacity=".55"/>'
  '<stop offset=".35" stop-color="#2FA7A6" stop-opacity=".28"/><stop offset="1" stop-color="#0B2A31" stop-opacity="0"/></radialGradient>'
  '<linearGradient id="street" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0E2F35"/><stop offset="1" stop-color="#010407"/></linearGradient>'
  '<linearGradient id="haze" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1B5A60" stop-opacity="0"/>'
  '<stop offset=".7" stop-color="#1B5A60" stop-opacity=".35"/><stop offset="1" stop-color="#1B5A60" stop-opacity="0"/></linearGradient>')
for i, c in enumerate(NEON):
    a(f'<radialGradient id="g{i}"><stop offset="0" stop-color="{c}" stop-opacity=".55"/><stop offset="1" stop-color="{c}" stop-opacity="0"/></radialGradient>'
      f'<linearGradient id="rf{i}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{c}" stop-opacity=".45"/><stop offset="1" stop-color="{c}" stop-opacity="0"/></linearGradient>')
a('<radialGradient id="vig" cx=".5" cy=".5" r=".75"><stop offset=".55" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".7"/></radialGradient>'
  '</defs>')
a(f'<rect width="{W}" height="{H}" fill="url(#sky)"/>')
# far skyline seen through the alley gap
x = 560
while x < 1040:
    w = r.randint(24, 60); h = r.randint(120, 330)
    a(f'<rect x="{x}" y="{STREET-60-h}" width="{w}" height="{h+60}" fill="#1E5F66" opacity=".55"/>')
    for wy in range(STREET-60-h+8, STREET-70, 12):
        if r.random() < .5:
            a(f'<rect x="{x+r.randint(3,max(4,w-8))}" y="{wy}" width="3" height="4" fill="#BDFCF5" opacity=".35"/>')
    x += w + r.randint(2, 10)
a(f'<rect width="{W}" height="{H}" fill="url(#fog)"/>')
signs = []
# building slabs on both sides, far (light, foggy) to near (dark)
layers = 6
for side in (0, 1):
    for i in range(layers):
        t = i / (layers - 1)                     # 0 far .. 1 near
        inner = 560 - t * 520                    # inner edge of the slab (left side)
        width = 70 + t * 140
        top = int(VY - 260 - t * 520)
        col = ["#17474D", "#123A40", "#0D2D33", "#09222A", "#061820", "#040F15"][i]
        x0 = inner - width if side == 0 else W - inner
        a(f'<rect x="{x0:.0f}" y="{top}" width="{width:.0f}" height="{STREET-top+5}" fill="{col}"/>')
        # window grid, dimmer when far
        step = int(10 + t * 14)
        for wy in range(top + 12, STREET - 20, step):
            for wx in range(int(x0) + 6, int(x0 + width) - 8, step):
                if r.random() < 0.10:
                    c = r.choice(["#BDFCF5", "#FFB347", "#22E4F2"])
                    a(f'<rect x="{wx}" y="{wy}" width="{max(2,int(step*.35))}" height="{max(3,int(step*.45))}" fill="{c}" opacity="{.15+.45*t:.2f}"/>')
        if i >= 2 and r.random() < .9:
            sw = int(10 + t * 26); sh = int(80 + t * 230)
            sx = x0 + width - sw - 10 if side == 0 else x0 + 10
            sy = r.randint(max(top + 20, 60), max(top + 21, STREET - sh - 120))
            signs.append((sx, sy, sw, sh, r.choice([0,1,1,2]), t))
# cables across the alley
for k in range(5):
    y1 = 90 + k * 55 + r.randint(-15, 15); sag = 30 + k * 8
    a(f'<path d="M0 {y1} Q{W/2} {y1+sag} {W} {y1-r.randint(-20,20)}" stroke="#02070A" stroke-width="{2+k*.6:.1f}" fill="none" opacity=".85"/>')
a(f'<rect x="0" y="{STREET}" width="{W}" height="{H-STREET}" fill="url(#street)" opacity=".92"/>')
# vertical neon signs: glow, frame, abstract glyph blocks
for sx, sy, sw, sh, ci, t in signs:
    c = NEON[ci]
    a(f'<ellipse cx="{sx+sw/2:.0f}" cy="{sy+sh/2:.0f}" rx="{sw*2.6:.0f}" ry="{sh*.75:.0f}" fill="url(#g{ci})" opacity="{.4+.5*t:.2f}"/>')
    a(f'<rect x="{sx:.0f}" y="{sy}" width="{sw}" height="{sh}" rx="{sw*.25:.0f}" fill="#04090C" stroke="{c}" stroke-width="{1.5+2*t:.1f}" opacity=".95"/>')
    gy = sy + sw * .5
    while gy < sy + sh - sw * .6:
        gh = sw * r.uniform(.45, .8)
        a(f'<rect x="{sx+sw*.25:.0f}" y="{gy:.0f}" width="{sw*.5:.0f}" height="{gh:.0f}" rx="1" fill="{c}" opacity="{r.uniform(.6,1):.2f}"/>')
        gy += gh + sw * .3
    # reflection on the wet street
    a(f'<rect x="{sx:.0f}" y="{STREET+4}" width="{sw}" height="{int(120+t*120)}" fill="url(#rf{ci})" opacity="{.5+.4*t:.2f}"/>')
# puddle shine
a(f'<ellipse cx="{VX}" cy="{STREET+30}" rx="380" ry="26" fill="#7FE8E0" opacity=".05"/>')
a(f'<rect x="0" y="{STREET-200}" width="{W}" height="260" fill="url(#haze)"/>')
# rain
for _ in range(260):
    rx = r.randint(-80, W + 40); ry = r.randint(-60, H); ln = r.randint(28, 60)
    a(f'<line x1="{rx}" y1="{ry}" x2="{rx-ln*.18:.0f}" y2="{ry+ln}" stroke="#CFF7FF" stroke-width="1" opacity="{r.uniform(.05,.16):.2f}"/>')
a(f'<rect width="{W}" height="{H}" fill="url(#vig)"/>')
a('</svg>')
open(sys.argv[1], "w").write("".join(o))
print("wrote", sys.argv[1], len("".join(o)), "bytes")