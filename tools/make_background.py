"""Draw the window's background: a faded, stylized map of Azeroth, our own drawing.

It isn't Blizzard's map art: it's drawn from numbers AzerothGPS ships, laid out as on the Azeroth map (Data/Maps.lua's
worldFrames for uiMap 947). AzerothGPS's road network (Data/Roads.lua) is drawn as thin gold lines over a soft glow
where the zones are (Data/Zones.lua, blurred well past its blocky tile edges). Run it again when AzerothGPS's data
changes:

    python tools/make_background.py <AzerothGPS addon folder> collector/ui/map.png
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

TILE = 533.3333
W, H = 2000, 1334  # (the Azeroth map's 1002 x 668, doubled)
GOLD = (214, 176, 84)


def zone_grids(text: str) -> dict[int, dict[int, list[int]]]:
    """ns.Zones[continent].rows: {continent: {row: [uiMap, run, ...]}}."""
    out: dict[int, dict[int, list[int]]] = {}
    for m in re.finditer(r"ns\.Zones\[(\d+)\] = \{ chunk = [\d.]+, rows = \{(.*?)\n\} \}", text, re.S):
        out[int(m.group(1))] = {int(r): [int(v) for v in runs.split(",")]
                                for r, runs in re.findall(r"\[(\d+)\] = \{([\d,]+)\}", m.group(2))}
    return out


def world_frames(text: str) -> dict[int, list[float]]:
    """The Azeroth map's worldFrames: {continent: [minX, minY, maxX, maxY, left, top, right, bottom]}."""
    m = re.search(r"\[947\] = \{.*?worldFrames = \{(.*?)\},\n", text, re.S)
    return {int(c): [float(v) for v in vals.split(",")]
            for c, vals in re.findall(r"\[(\d+)\] = \{([^}]*)\}", m.group(1))}


def roads(text: str) -> dict[int, list[list[float]]]:
    """ns.Roads[continent].e: each edge {from, to, length, flag, x, y, x, y, ...} as its points [x, y, ...]."""
    body = text[:text.index("ns.Walls")]
    out: dict[int, list[list[float]]] = {}
    for m in re.finditer(r"\n  \[(\d+)\] = \{\n    n = \{[^}]*\},\n    e = \{\n(.*?)\n    \}", body, re.S):
        out[int(m.group(1))] = [[float(v) for v in e.split(",")[4:]]
                                for e in re.findall(r"\{([-\d.,]+)\}", m.group(2))]
    return out


def land_mask(rows: dict[int, list[int]]) -> Image.Image:
    """Where a continent has zones (white), 1024 x 1024 cells, north up."""
    land = Image.new("L", (1024, 1024), 0)
    lp = land.load()
    for row, runs in rows.items():
        col = 0
        for i in range(0, len(runs) - 1, 2):
            if runs[i]:
                for c in range(col, min(1024, col + runs[i + 1])):
                    lp[c, row] = 255
            col += runs[i + 1]
    return land


def place(img: Image.Image, f: list[float]) -> Image.Image:
    """A continent's 1024-cell image laid onto the W x H canvas where the Azeroth map shows it (cell (col, row) is
    world y = (32 - (col + 0.5) / 16) tiles, x likewise from row; the canvas is linear in both)."""
    min_x, min_y, max_x, max_y, left, top, right, bottom = f
    step = TILE / 16
    ku = W * (right - left) * step / (max_y - min_y)
    u0 = W * left + W * (right - left) * (max_y - 32 * TILE) / (max_y - min_y)
    kv = H * (bottom - top) * step / (max_x - min_x)
    v0 = H * top + H * (bottom - top) * (max_x - 32 * TILE) / (max_x - min_x)
    return img.transform((W, H), Image.AFFINE, (1 / ku, 0, -u0 / ku - 0.5, 0, 1 / kv, -v0 / kv - 0.5),
                         resample=Image.BILINEAR)


def to_canvas(f: list[float], x: float, y: float) -> tuple[float, float]:
    min_x, min_y, max_x, max_y, left, top, right, bottom = f
    return (W * (left + (max_y - y) / (max_y - min_y) * (right - left)),
            H * (top + (max_x - x) / (max_x - min_x) * (bottom - top)))


def draw(addon: Path) -> Image.Image:
    data = addon / "Data"
    grids = zone_grids((data / "Zones.lua").read_text(encoding="utf-8"))
    frames = world_frames((data / "Maps.lua").read_text(encoding="utf-8"))
    edges = roads((data / "Roads.lua").read_text(encoding="utf-8"))
    land = Image.new("L", (W, H), 0)
    lines = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(lines)
    for cont, f in frames.items():
        if cont in grids:
            land = ImageChops.lighter(land, place(land_mask(grids[cont]), f))
        for pts in edges.get(cont, []):
            xy = [to_canvas(f, pts[i], pts[i + 1]) for i in range(0, len(pts) - 1, 2)]
            if len(xy) > 1:
                d.line(xy, fill=255, width=2, joint="curve")
    glow = land.filter(ImageFilter.GaussianBlur(30)).point(lambda v: v * 95 // 255)
    halo = lines.filter(ImageFilter.GaussianBlur(5))

    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    out.paste(Image.new("RGBA", (W, H), (120, 124, 132, 255)), (0, 0), glow)
    out.paste(Image.new("RGBA", (W, H), GOLD + (255,)), (0, 0), halo.point(lambda v: min(255, v * 70 // 255)))
    out.paste(Image.new("RGBA", (W, H), GOLD + (255,)), (0, 0), lines.point(lambda v: v * 200 // 255))
    return out


if __name__ == "__main__":
    addon, dest = Path(sys.argv[1]), Path(sys.argv[2])
    img = draw(addon)
    img.save(dest, optimize=True)
    print(dest, img.size, dest.stat().st_size // 1024, "KB")
