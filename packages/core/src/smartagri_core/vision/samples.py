"""Synthetic leaf photos for trying the crop-health page and for tests. NOT real disease images.

Leaves are drawn as rotated green ovals with veins on a grey background; the five "classes" add drawn symptoms
that only loosely imitate real ones: small dark spots with yellow halos (``leaf_spot``), large brown patches
(``blight``), white powdery blobs (``powdery_mildew``) and overall yellowing (``chlorosis``). Each drawn leaf is
"photographed" twice (rotated, brighter or darker, slightly blurred) and ``labels.csv`` marks the two photos as one
group, so the folds keep them together. Regenerate with::

    uv run python -m smartagri_core.vision.samples docs/data/samples/synthetic-leaves.zip
"""

from __future__ import annotations

import colorsys
import csv
import io
import math
import sys
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

CLASSES = ["healthy", "leaf_spot", "blight", "powdery_mildew", "chlorosis"]
SIZE = 160


def _rgb(h: float, s: float, v: float) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, min(max(s, 0), 1), min(max(v, 0), 1))
    return int(r * 255), int(g * 255), int(b * 255)


def _leaf_polygon(cx: float, cy: float, length: float, width: float, angle: float) -> list[tuple[float, float]]:
    pts = []
    for t in np.linspace(0, 2 * math.pi, 60, endpoint=False):
        x = length * math.cos(t)
        y = width * math.sin(t) * (1 - 0.25 * math.cos(t))  # slightly egg-shaped
        pts.append((cx + x * math.cos(angle) - y * math.sin(angle), cy + x * math.sin(angle) + y * math.cos(angle)))
    return pts


def draw_leaf(cls: str, rng: np.random.Generator) -> Image.Image:
    bg = int(rng.integers(195, 230))
    noise = rng.normal(0, 4, (SIZE, SIZE, 3))
    background = Image.fromarray(np.clip(bg + noise, 0, 255).astype(np.uint8), "RGB")
    img = background.copy()
    d = ImageDraw.Draw(img, "RGBA")
    cx, cy = SIZE / 2 + rng.normal(0, 5), SIZE / 2 + rng.normal(0, 5)
    length, width = rng.uniform(52, 68), rng.uniform(24, 34)
    angle = rng.uniform(0, math.pi)
    hue = rng.normal(0.30, 0.02)
    sat, val = rng.uniform(0.55, 0.75), rng.uniform(0.45, 0.62)
    if cls == "chlorosis":
        hue, sat, val = rng.normal(0.17, 0.015), sat * 0.9, val * 1.25
    poly = _leaf_polygon(cx, cy, length, width, angle)
    d.polygon(poly, fill=_rgb(hue, sat, val))
    if cls == "chlorosis":  # patches that stay greener
        for _ in range(int(rng.integers(2, 5))):
            r = rng.uniform(6, 12)
            px, py = cx + rng.normal(0, length / 3), cy + rng.normal(0, width / 3)
            d.ellipse([px - r, py - r, px + r, py + r], fill=(*_rgb(0.25, sat, val * 0.85), 120))
    ca, sa = math.cos(angle), math.sin(angle)
    vein = (*_rgb(hue, sat * 0.8, val * 0.75), 200)
    d.line([(cx - length * ca, cy - length * sa), (cx + length * ca, cy + length * sa)], fill=vein, width=2)
    for k in np.linspace(-0.7, 0.7, 6):
        bx, by = cx + k * length * ca, cy + k * length * sa
        for side in (-1, 1):
            ex = bx + 0.25 * length * ca - side * 0.8 * width * sa
            ey = by + 0.25 * length * sa + side * 0.8 * width * ca
            d.line([(bx, by), (ex, ey)], fill=vein, width=1)

    def on_leaf(margin: float = 0.75) -> tuple[float, float]:
        u, v = rng.uniform(-margin, margin), rng.uniform(-margin, margin) * 0.8
        return cx + u * length * ca - v * width * sa, cy + u * length * sa + v * width * ca

    if cls == "leaf_spot":
        for _ in range(int(rng.integers(7, 16))):
            x, y = on_leaf()
            r = rng.uniform(1.8, 3.6)
            d.ellipse([x - r - 2, y - r - 2, x + r + 2, y + r + 2], fill=(*_rgb(0.15, 0.7, 0.85), 170))
            d.ellipse([x - r, y - r, x + r, y + r], fill=_rgb(0.07, 0.7, 0.3))
    elif cls == "blight":
        for _ in range(int(rng.integers(1, 4))):
            x, y = on_leaf(0.65)
            r = rng.uniform(9, 18)
            pts = [
                (x + r * rng.uniform(0.6, 1.2) * math.cos(t), y + r * rng.uniform(0.6, 1.2) * math.sin(t))
                for t in np.linspace(0, 2 * math.pi, 12, endpoint=False)
            ]
            d.polygon(pts, fill=_rgb(0.08, 0.65, 0.42))
            d.ellipse([x - r / 2, y - r / 2, x + r / 2, y + r / 2], outline=_rgb(0.06, 0.7, 0.25), width=2)
    elif cls == "powdery_mildew":
        layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        for _ in range(int(rng.integers(5, 11))):
            x, y = on_leaf()
            r = rng.uniform(5, 11)
            ld.ellipse([x - r, y - r, x + r, y + r], fill=(240, 240, 235, int(rng.integers(150, 210))))
        layer = layer.filter(ImageFilter.GaussianBlur(2.2))
        img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).polygon(poly, fill=255)
    return Image.composite(img, background, mask)  # veins and symptoms stay on the leaf


def _photo(leaf: Image.Image, rng: np.random.Generator) -> bytes:
    img = leaf.rotate(float(rng.uniform(-25, 25)), resample=Image.Resampling.BILINEAR, fillcolor=leaf.getpixel((2, 2)))
    img = ImageEnhance.Brightness(img).enhance(float(rng.uniform(0.88, 1.12)))
    img = img.filter(ImageFilter.GaussianBlur(float(rng.uniform(0, 0.8))))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def leaves_zip(leaves_per_class: int = 24, seed: int = 5, photos_per_leaf: int = 2) -> bytes:
    rng = np.random.default_rng(seed)
    out = io.BytesIO()
    rows = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for cls in CLASSES:
            for i in range(leaves_per_class):
                leaf = draw_leaf(cls, rng)
                for k in range(photos_per_leaf):
                    name = f"{cls}/{cls}_{i + 1:03d}_{k + 1}.jpg"
                    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                    zf.writestr(info, _photo(leaf, rng))
                    rows.append([name, cls, f"{cls}_{i + 1:03d}"])
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["file", "label", "group"])
        w.writerows(rows)
        zf.writestr(zipfile.ZipInfo("labels.csv", date_time=(1980, 1, 1, 0, 0, 0)), buf.getvalue())
    return out.getvalue()


if __name__ == "__main__":  # pragma: no cover
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "synthetic-leaves.zip")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(leaves_zip())
