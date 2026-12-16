# Neon Nocturno — personal DSH desktop skin

Dark-mode skin for the DeepSeek Harness desktop app (Skin Center, manifest v2). CSS only, no animations.

- Wallpaper behind the whole app with a dark veil (`--nn-dim` in `skin.css`).
- Frosted sidebar without live blur: it uses a pre-blurred copy of the wallpaper.
- Scanlines as a static background layer (no full-window overlay).
- JKZERO sidebar mark (`assets/brand.svg`), neon New Session button, cyan focus glow on the composer.

## Wallpaper
The photo is not in this repo. Put any image at `assets/wallpaper.jpg`, then make the blurred copy:

    python3 -c 'from PIL import Image, ImageFilter; Image.open("assets/wallpaper.jpg").filter(ImageFilter.GaussianBlur(18)).save("assets/wallpaper-blur.jpg", quality=85)'

No photo? `gen_bg.py` draws an original cyberpunk-noir alley as SVG: `python3 gen_bg.py assets/bg.svg`, then point `--nn-wall` to `assets/bg.svg`.

## Install
Copy this folder to `~/.local/share/deepseek-harness/skins/neon-nocturno/`, restart the app, then Settings → Skin Center → Neon Nocturno → Apply.

## Performance note
Version 0.4 removed `backdrop-filter` and a fixed full-window `::after` overlay: with those, the renderer process used about 2.5× more CPU while a session was running.
