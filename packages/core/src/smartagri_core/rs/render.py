"""Small PNG maps for results: true colour, an index on a one-hue ramp, management zones, with field outlines."""

from __future__ import annotations

import base64
import io
from typing import Any

import numpy as np

# One-hue green ramp, light (low) to dark (high); sequential encoding of a single magnitude.
_RAMP = np.array(
    [
        [0xE8, 0xF3, 0xE1],
        [0xC5, 0xE3, 0xB5],
        [0x95, 0xCC, 0x83],
        [0x5F, 0xAE, 0x55],
        [0x2E, 0x8B, 0x34],
        [0x0F, 0x5E, 0x1E],
        [0x06, 0x3A, 0x12],
    ],
    dtype=float,
)
MASKED_RGB = (0xBF, 0xBF, 0xBF)  # clouds, shadow, snow, defective
MAX_SIDE = 1000


def ramp_hex(n: int = 7) -> list[str]:
    cols = _interp(np.linspace(0, 1, n))
    return ["#{:02x}{:02x}{:02x}".format(*tuple(int(c) for c in row)) for row in cols]


def _interp(t: np.ndarray) -> np.ndarray:
    x = np.clip(t, 0, 1) * (len(_RAMP) - 1)
    i = np.minimum(np.floor(x).astype(int), len(_RAMP) - 2)
    f = (x - i)[..., None]
    return _RAMP[i] * (1 - f) + _RAMP[i + 1] * f


def _to_png(rgba: np.ndarray, jpeg: bool = False) -> str:
    """Encode at native resolution; the browser enlarges it without smoothing and draws field outlines on top."""
    from PIL import Image

    step = max(1, int(np.ceil(max(rgba.shape[:2]) / MAX_SIDE)))
    img = Image.fromarray(rgba[::step, ::step].astype(np.uint8), "RGBA")
    buf = io.BytesIO()
    if jpeg:  # photographic content: far smaller than PNG
        img.convert("RGB").save(buf, "JPEG", quality=90)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    img.save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


LEVELS = 32  # colour steps in index maps (statistics use exact values)


def _palette_png(levels: np.ndarray, colours: np.ndarray) -> str:
    """Palette PNG: ``levels`` holds a colour number per pixel, 255 = transparent."""
    from PIL import Image

    step = max(1, int(np.ceil(max(levels.shape) / MAX_SIDE)))
    img = Image.fromarray(levels[::step, ::step].astype(np.uint8), "P")
    pal = np.zeros((256, 3), dtype=np.uint8)
    pal[: len(colours)] = np.clip(colours, 0, 255).astype(np.uint8)
    img.putpalette(pal.ravel().tolist())
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True, transparency=255)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def index_map(values: np.ndarray, valid: np.ndarray, low: float, high: float) -> str:
    t = np.clip((np.nan_to_num(values, nan=low) - low) / (high - low), 0, 1)
    lev = np.round(t * (LEVELS - 1)).astype(np.uint8)
    lev[~valid] = LEVELS  # masked: grey
    colours = np.vstack([_interp(np.linspace(0, 1, LEVELS)), [MASKED_RGB]])
    return _palette_png(lev, colours)


def true_colour(refl: dict[str, np.ndarray], valid: np.ndarray) -> str | None:
    if not {"B04", "B03", "B02"} <= set(refl):
        return None
    rgb = np.dstack([refl["B04"], refl["B03"], refl["B02"]]).astype(float)
    ok = valid & np.all(np.isfinite(rgb), axis=2)
    if not ok.any():
        ok = np.all(np.isfinite(rgb), axis=2)
    lo, hi = np.percentile(rgb[ok], [2, 98]) if ok.any() else (0.0, 0.3)
    img = np.clip((np.nan_to_num(rgb) - lo) / max(hi - lo, 1e-6), 0, 1) ** 0.9 * 255
    rgba = np.dstack([img, np.where(np.all(np.isfinite(rgb), axis=2), 255.0, 0.0)])
    return _to_png(rgba, jpeg=True)


def zone_map(zmap: np.ndarray, k: int) -> str:
    lev = np.where(zmap >= 0, zmap.astype(np.int16), 255).astype(np.uint8)
    return _palette_png(lev, _interp(np.linspace(0.22, 1.0, k)))  # ordinal: the lightest zone stands off the surface


def zone_colours(k: int) -> list[str]:
    cols = _interp(np.linspace(0.22, 1.0, k))
    return ["#{:02x}{:02x}{:02x}".format(*tuple(int(c) for c in row)) for row in cols]


def outlines(fields: list[Any], crs: Any, transform: Any, shape: tuple[int, int]) -> list[dict[str, Any]]:
    """Field boundaries as fractions of the map's width and height (0-1), for an SVG overlay."""
    from rasterio.warp import transform as warp

    inv = ~transform
    out = []
    for f in fields:
        xs, ys = warp("EPSG:4326", crs, [p[0] for p in f.boundary], [p[1] for p in f.boundary])
        pts = [inv @ (x, y) for x, y in zip(xs, ys, strict=True)]
        out.append(
            {"id": f.id, "name": f.name, "points": [[round(c / shape[1], 5), round(r / shape[0], 5)] for c, r in pts]}
        )
    return out
