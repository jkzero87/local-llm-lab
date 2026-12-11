#!/usr/bin/env python3
"""render_answer.py — render a markdown file to PNG(s) styled like the dsh app.

Look: dark background #1e1e1e, light text, ~900 px content width, system sans
font, real headings, tables with borders, code blocks in monospace.

Pipeline:
  1. markdown -> HTML   (python-markdown, else pandoc, else built-in minimal
                         converter for headings, lists, tables, code, bold)
  2. HTML -> PNG        engines checked in this order (first found wins):
                         a. chromium / chromium-browser / google-chrome /
                            google-chrome-stable  --headless --screenshot
                         b. wkhtmltoimage
                         c. python playwright
  3. If the page is taller than --max-height (default 2000 px), split into
     numbered PNGs (PIL crop; for chrome without PIL, chunked re-render).

Usage:
  render_answer.py INPUT.md [-o OUTDIR] [--width 900] [--max-height 2000]

Prints the engine/converter check and every output path with size in bytes
and pixel dimensions.
"""

import argparse
import html as html_mod
import os
import re
import shutil
import subprocess
import sys
import tempfile

BG = "#1e1e1e"
FG = "#d4d4d4"

CSS = """
html{background:%(bg)s}
body{margin:0;background:%(bg)s;color:%(fg)s;
  font:15px/1.55 system-ui,-apple-system,"Segoe UI",Ubuntu,"Noto Sans","Helvetica Neue",Arial,sans-serif;}
.page{max-width:__WIDTH__px;margin:0 auto;padding:28px 24px 40px;}
h1,h2,h3,h4,h5,h6{color:#ffffff;line-height:1.3;margin:1.4em 0 .6em;}
h1{font-size:26px;border-bottom:1px solid #3f3f46;padding-bottom:8px;margin-top:.2em}
h2{font-size:21px;border-bottom:1px solid #333336;padding-bottom:6px}
h3{font-size:17px}
h4,h5,h6{font-size:15px}
p{margin:10px 0}
ul,ol{margin:10px 0;padding-left:26px}
li{margin:4px 0}
strong{color:#ffffff}
a{color:#4fc1ff;text-decoration:none}
hr{border:none;border-top:1px solid #3f3f46;margin:24px 0}
blockquote{margin:10px 0;padding:2px 14px;border-left:3px solid #4f4f52;color:#a9a9a9}
code{font:13px ui-monospace,"Cascadia Mono","JetBrains Mono",Consolas,"DejaVu Sans Mono",monospace;
  background:#2d2d30;color:#e5c07b;padding:1px 5px;border-radius:4px}
pre{background:#252526;border:1px solid #3f3f46;border-radius:6px;padding:12px 14px;
  overflow-x:auto;margin:12px 0}
pre code{background:none;color:#d4d4d4;padding:0}
table{border-collapse:collapse;width:100%%;margin:12px 0;font-size:14px}
th,td{border:1px solid #3f3f46;padding:6px 10px;text-align:left;vertical-align:top}
th{background:#2d2d30;color:#ffffff}
tr:nth-child(even) td{background:#232324}
""" % {"bg": BG, "fg": FG}


def log(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- markdown -> HTML

def md_via_python_markdown(text):
    import markdown  # noqa: F401
    return markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists"])


def md_via_pandoc(text, tmpdir):
    src = os.path.join(tmpdir, "in.md")
    out = os.path.join(tmpdir, "out.html")
    with open(src, "w", encoding="utf-8") as f:
        f.write(text)
    r = subprocess.run(["pandoc", "-f", "markdown", "-t", "html", src, "-o", out],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError("pandoc failed: " + r.stderr[:300])
    with open(out, encoding="utf-8") as f:
        return f.read()


def _inline(s):
    s = html_mod.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>', s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", s)
    return s


def md_minimal(text):
    """Minimal converter: headings, lists, tables, fenced code, bold/italic/code."""
    lines = text.splitlines()
    out, i, n = [], 0, len(lines)
    while i < n:
        line = lines[i]
        if line.startswith("```"):
            buf = []
            i += 1
            while i < n and not lines[i].startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>" + html_mod.escape("\n".join(buf)) + "</code></pre>")
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            lvl = len(m.group(1))
            out.append("<h%d>%s</h%d>" % (lvl, _inline(m.group(2).strip()), lvl))
            i += 1
            continue
        if re.match(r"^\s*(\*\s*){3,}$|^\s*(-\s*){3,}$|^\s*(_\s*){3,}$", line):
            out.append("<hr>")
            i += 1
            continue
        if line.lstrip().startswith("|") and i + 1 < n and \
                re.match(r"^\s*\|?[\s:|-]+\|?\s*$", lines[i + 1]) and "-" in lines[i + 1]:
            def cells(row):
                return [c.strip() for c in row.strip().strip("|").split("|")]
            head = cells(line)
            i += 2
            rows = []
            while i < n and lines[i].lstrip().startswith("|"):
                rows.append(cells(lines[i]))
                i += 1
            t = ["<table><thead><tr>"]
            t += ["<th>%s</th>" % _inline(c) for c in head]
            t.append("</tr></thead><tbody>")
            for row in rows:
                t.append("<tr>" + "".join("<td>%s</td>" % _inline(c) for c in row) + "</tr>")
            t.append("</tbody></table>")
            out.append("".join(t))
            continue
        if re.match(r"^\s*[-*+]\s+", line):
            items = []
            while i < n and re.match(r"^\s*[-*+]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*+]\s+", "", lines[i]))
                i += 1
            out.append("<ul>" + "".join("<li>%s</li>" % _inline(it) for it in items) + "</ul>")
            continue
        if re.match(r"^\s*\d+\.\s+", line):
            items = []
            while i < n and re.match(r"^\s*\d+\.\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+\.\s+", "", lines[i]))
                i += 1
            out.append("<ol>" + "".join("<li>%s</li>" % _inline(it) for it in items) + "</ol>")
            continue
        if line.lstrip().startswith(">"):
            buf = []
            while i < n and lines[i].lstrip().startswith(">"):
                buf.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append("<blockquote><p>%s</p></blockquote>" % _inline(" ".join(buf)))
            continue
        if line.strip():
            buf = [line]
            i += 1
            while i < n and lines[i].strip() and not re.match(
                    r"^\s*(#{1,6}\s|[-*+]\s|\d+\.\s|>|```|\||(\*\s*){3,}$)", lines[i]):
                buf.append(lines[i])
                i += 1
            out.append("<p>%s</p>" % _inline(" ".join(buf)))
            continue
        i += 1
    return "\n".join(out)


def to_html(text, tmpdir):
    try:
        import markdown  # noqa: F401
        log("markdown converter: python-markdown %s" % markdown.__version__)
        return md_via_python_markdown(text)
    except ImportError:
        log("markdown converter: python-markdown not installed, trying pandoc")
    if shutil.which("pandoc"):
        try:
            log("markdown converter: pandoc (%s)" % shutil.which("pandoc"))
            return md_via_pandoc(text, tmpdir)
        except Exception as e:  # noqa: BLE001
            log("markdown converter: pandoc failed (%s), using minimal" % e)
    else:
        log("markdown converter: pandoc not found, using minimal")
    log("markdown converter: built-in minimal")
    return md_minimal(text)


def page_html(body, width, measure=False):
    css = CSS.replace("__WIDTH__", str(width))
    measure_js = ("<script>document.title=String(Math.ceil("
                  "document.documentElement.scrollHeight));</script>" if measure else "")
    return ("<!DOCTYPE html>\n<html>\n<head>\n<meta charset=\"utf-8\">\n"
            "<title>render</title>\n<style>%s</style>\n</head>\n<body>\n"
            "<div class=\"page\">\n%s\n</div>\n%s\n</body>\n</html>\n"
            % (css, body, measure_js))


# ---------------------------------------------------------------- render engines

CHROME_CANDIDATES = ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable"]


def find_chrome():
    found = []
    for name in CHROME_CANDIDATES:
        path = shutil.which(name)
        log("engine check: %-20s %s" % (name, path or "not found"))
        if path:
            found.append(path)
    log("engine check: %-20s %s" % ("wkhtmltoimage", shutil.which("wkhtmltoimage") or "not found"))
    try:
        import playwright  # noqa: F401
        pw = "playwright module present"
    except ImportError:
        pw = "not found"
    log("engine check: %-20s %s" % ("python playwright", pw))
    return found[0] if found else None


class ChromeRenderer:
    name = "chrome-headless"

    def __init__(self, binary):
        self.binary = binary
        self.profile = tempfile.mkdtemp(prefix="render_answer_")

    def _run(self, args, timeout=120):
        cmd = [self.binary, "--headless", "--disable-gpu", "--no-sandbox",
               "--user-data-dir=" + self.profile] + args
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r

    def measure(self, html_path):
        r = self._run(["--dump-dom", html_path])
        m = re.search(r"<title>(\d+)</title>", r.stdout or "")
        if not m:
            raise RuntimeError("chrome measure failed: " + (r.stderr or "")[-300:])
        return int(m.group(1))

    def screenshot(self, html_path, png_path, w, h):
        r = self._run(["--hide-scrollbars", "--force-device-scale-factor=1",
                       "--window-size=%d,%d" % (w, h),
                       "--screenshot=" + png_path, html_path])
        if r.returncode != 0 or not os.path.exists(png_path):
            raise RuntimeError("chrome screenshot failed: " + (r.stderr or "")[-300:])


class WkRenderer:
    name = "wkhtmltoimage"

    def __init__(self):
        self.binary = shutil.which("wkhtmltoimage")

    def measure(self, html_path):
        raise NotImplementedError

    def screenshot(self, html_path, png_path, w, h):
        r = subprocess.run([self.binary, "--width", str(w), "--height", str(h),
                            html_path, png_path], capture_output=True, text=True, timeout=180)
        if r.returncode != 0 or not os.path.exists(png_path):
            raise RuntimeError("wkhtmltoimage failed: " + (r.stderr or "")[-300:])


def render_pngs(md_path, outdir, width, max_height):
    stem = os.path.splitext(os.path.basename(md_path))[0]
    os.makedirs(outdir, exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix="render_answer_md_")

    with open(md_path, encoding="utf-8") as f:
        text = f.read()
    body = to_html(text, tmpdir)

    chrome = find_chrome()
    if chrome:
        renderer = ChromeRenderer(chrome)
        log("engine chosen: %s (%s)" % (renderer.name, chrome))
    elif shutil.which("wkhtmltoimage"):
        renderer = WkRenderer()
        log("engine chosen: wkhtmltoimage")
    else:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            log("ERROR: no render engine found (chrome family, wkhtmltoimage, playwright)")
            sys.exit(1)
        renderer = ("playwright", sync_playwright)
        log("engine chosen: python playwright")

    win_w = width + 48
    page = page_html(body, width)
    html_path = os.path.join(tmpdir, "page.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(page)

    outputs = []
    try:
        if isinstance(renderer, tuple):  # playwright
            with renderer[1]() as pw:
                b = pw.chromium.launch()
                pg = b.new_page(viewport={"width": win_w, "height": 800})
                pg.goto("file://" + html_path)
                h = pg.evaluate("Math.ceil(document.documentElement.scrollHeight)")
                full = os.path.join(tmpdir, "full.png")
                pg.screenshot(path=full, full_page=True)
                b.close()
            outputs = split_png(full, outdir, stem, win_w, h, max_height)
        elif renderer.name == "wkhtmltoimage":
            h = 20000  # wkhtmltoimage captures full page; give it room
            full = os.path.join(tmpdir, "full.png")
            renderer.screenshot(html_path, full, win_w, h)
            h = png_size(full)[1] if png_size(full) else h
            outputs = split_png(full, outdir, stem, win_w, h, max_height)
        else:  # chrome
            measure_html = os.path.join(tmpdir, "measure.html")
            with open(measure_html, "w", encoding="utf-8") as f:
                f.write(page_html(body, width, measure=True))
            h = renderer.measure(measure_html)
            log("measured page height: %d px (split threshold %d)" % (h, max_height))
            if h <= max_height:
                out = os.path.join(outdir, stem + ".png")
                renderer.screenshot(html_path, out, win_w, max(h, 100))
                outputs = [out]
            elif h > 16000:
                # too tall for one window: chunked re-render with shifted content
                outputs = chunked_render(renderer, measure_html, html_path, tmpdir,
                                         outdir, stem, win_w, h, max_height)
            else:
                full = os.path.join(tmpdir, "full.png")
                renderer.screenshot(html_path, full, win_w, h)
                outputs = split_png(full, outdir, stem, win_w, h, max_height)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
        if hasattr(renderer, "profile"):
            shutil.rmtree(renderer.profile, ignore_errors=True)

    for p in outputs:
        size = png_size(p)
        log("OUTPUT %s  %dx%d  %d bytes" % (p, size[0], size[1], os.path.getsize(p)))
    return outputs


def png_size(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except ImportError:
        pass  # PIL missing: fall back to reading the PNG header with struct
    except Exception:  # noqa: BLE001
        return None
    # PNG IHDR: signature 8 bytes, then length+type, then width/height (big-endian).
    try:
        import struct
        with open(path, "rb") as f:
            header = f.read(24)
        if header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
            return None
        w, h = struct.unpack(">II", header[16:24])
        return (w, h)
    except Exception:  # noqa: BLE001
        return None


def split_png(full_path, outdir, stem, w, h, max_height):
    try:
        from PIL import Image
    except ImportError:
        log("WARNING: PIL not available; cannot split, keeping single PNG")
        out = os.path.join(outdir, stem + ".png")
        shutil.copyfile(full_path, out)
        return [out]
    if h <= max_height:
        out = os.path.join(outdir, stem + ".png")
        shutil.copyfile(full_path, out)
        return [out]
    outs = []
    with Image.open(full_path) as im:
        n = (h + max_height - 1) // max_height
        for i in range(n):
            top = i * max_height
            bot = min(top + max_height, h)
            p = os.path.join(outdir, "%s-page-%02d.png" % (stem, i + 1))
            im.crop((0, top, w, bot)).save(p)
            outs.append(p)
    return outs


def chunked_render(renderer, measure_html, html_path, tmpdir, outdir, stem,
                   win_w, h, max_height):
    """Chrome fallback without PIL for very tall pages: re-render per chunk."""
    outs = []
    n = (h + max_height - 1) // max_height
    with open(html_path, encoding="utf-8") as f:
        base = f.read()
    for i in range(n):
        top = i * max_height
        chunk_html = os.path.join(tmpdir, "chunk-%02d.html" % i)
        with open(chunk_html, "w", encoding="utf-8") as f:
            f.write(base.replace("</head>",
                                 "<style>.page{position:relative;top:-%dpx}</style></head>" % top))
        p = os.path.join(outdir, "%s-page-%02d.png" % (stem, i + 1))
        renderer.screenshot(chunk_html, p, win_w, max_height)
        outs.append(p)
    return outs


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("input", help="markdown file")
    ap.add_argument("-o", "--outdir", default=None, help="output directory (default: input's)")
    ap.add_argument("--width", type=int, default=900, help="content width in px (default 900)")
    ap.add_argument("--max-height", type=int, default=2000,
                    help="split into numbered PNGs above this page height (default 2000)")
    args = ap.parse_args()

    md_path = os.path.abspath(args.input)
    if not os.path.exists(md_path):
        log("ERROR: no such file: " + md_path)
        sys.exit(1)
    outdir = os.path.abspath(args.outdir) if args.outdir else os.path.dirname(md_path)
    render_pngs(md_path, outdir, args.width, args.max_height)


if __name__ == "__main__":
    main()