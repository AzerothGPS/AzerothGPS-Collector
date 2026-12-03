"""Draw the installer's pictures (tools/installer.iss) in the app's look: the dark window, the faded road map
(collector/ui/map.png, tools/make_background.py) and gold accents from the logo (tools/installer/logo.png).

    python tools/make_installer_images.py

Writes, in tools/installer/, each at the sizes Inno Setup 6.7 asks for at 100%, 150% and 200% DPI:
- side-<w>.png: the Welcome and Finished pages' picture (164:314): the map, the logo, a thin gold edge;
- small-<w>.png: the top right corner's logo (square, see-through);
- back-<w>.png: the pages' background (497:360): the map, faint, under a dark wash.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tools" / "installer"
MAP = ROOT / "collector" / "ui" / "map.png"
LOGO = OUT / "logo.png"
BG = (10, 11, 13)  # (the app's --bg)
GOLD = (242, 193, 78)  # (--gold)

SIDE = [(202, 386), (336, 643), (430, 824)]
SMALL = [58, 97, 124]
BACK = [(596, 432), (994, 720), (1272, 922)]


def crop_map(size: tuple[int, int], focus: tuple[float, float], zoom: float) -> Image.Image:
    """The map cut to size's aspect around focus (0-1), zoom the share of its height used."""
    m = Image.open(MAP).convert("RGB")
    w, h = size
    ch = int(m.height * zoom)
    cw = int(ch * w / h)
    if cw > m.width:
        cw = m.width
        ch = int(cw * h / w)
    cx = min(max(int(m.width * focus[0]) - cw // 2, 0), m.width - cw)
    cy = min(max(int(m.height * focus[1]) - ch // 2, 0), m.height - ch)
    return m.crop((cx, cy, cx + cw, cy + ch)).resize(size, Image.LANCZOS)


def wash(img: Image.Image, strength: float) -> Image.Image:
    """Darken toward the app's background, more at the edges (as the app's vignette)."""
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse((-w * 0.25, -h * 0.2, w * 1.25, h * 1.2), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(min(w, h) * 0.18))
    dark = Image.new("RGB", (w, h), BG)
    keep = mask.point(lambda v: int(v * (1 - strength) + 0))
    return Image.composite(img, dark, keep)


def logo(px: int) -> Image.Image:
    im = Image.open(LOGO).convert("RGBA")
    im = im.crop(im.getbbox())
    side = max(im.size)
    sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    return sq.resize((px, px), Image.LANCZOS)


def glow(size: tuple[int, int], center: tuple[int, int], r: int) -> Image.Image:
    g = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(g)
    d.ellipse((center[0] - r, center[1] - r, center[0] + r, center[1] + r), fill=GOLD + (70,))
    return g.filter(ImageFilter.GaussianBlur(r * 0.45))


FONT = Path("C:/Windows/Fonts/segoeuib.ttf")  # (Segoe UI Bold: the app's font)


def spaced(d: ImageDraw.ImageDraw, center_x: int, y: int, text: str, font, fill, gap: float) -> None:
    """Letter-spaced text centered on center_x (as the app's gold headings)."""
    widths = [d.textlength(ch, font=font) for ch in text]
    total = sum(widths) + gap * (len(text) - 1)
    x = center_x - total / 2
    for ch, cw in zip(text, widths):
        d.text((x, y), ch, font=font, fill=fill)
        x += cw + gap


def side(w: int, h: int) -> Image.Image:
    img = crop_map((w, h), (0.8, 0.5), 0.8)
    img = ImageEnhance.Brightness(img).enhance(0.85)
    img = wash(img, 0.3).convert("RGBA")
    lp = int(w * 0.84)
    c = (w // 2, int(h * 0.34))
    img = Image.alpha_composite(img, glow((w, h), c, int(lp * 0.55)))
    img.alpha_composite(logo(lp), (c[0] - lp // 2, c[1] - lp // 2))
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(FONT), max(10, round(w * 0.085)))
    spaced(d, w // 2, c[1] + lp // 2 + round(w * 0.02), "COLLECTOR", font, GOLD + (255,), w * 0.018)
    line = max(1, round(w / 202))
    d.rectangle((w - line, 0, w - 1, h - 1), fill=GOLD + (255,))  # (its edge against the page)
    return img.convert("RGB")


def back(w: int, h: int) -> Image.Image:
    img = crop_map((w, h), (0.6, 0.4), 0.95)
    img = ImageEnhance.Brightness(img).enhance(0.55)
    img = wash(img, 0.55)
    dark = Image.new("RGB", (w, h), BG)
    img = Image.blend(dark, img, 0.55).convert("RGBA")
    return img.convert("RGB")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for w, h in SIDE:
        side(w, h).save(OUT / f"side-{w}.png", optimize=True)
    for s in SMALL:
        logo(s).save(OUT / f"small-{s}.png", optimize=True)
    for w, h in BACK:
        back(w, h).save(OUT / f"back-{w}.png", optimize=True)
    for p in sorted(OUT.glob("*-*.png")):
        print(p.name, Image.open(p).size, p.stat().st_size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
