"""Hand-crafted leaf-image measurements that run quickly on a laptop CPU (no GPU, no downloaded weights).

Each photo is resized to ``size`` x ``size`` pixels and the leaf is separated from the background by how far its
colour is from the background colour (taken from the image border; Otsu threshold, holes filled, largest region
kept). This suits one leaf photographed on a plain background; cluttered field photos segment poorly.
Measurements are then taken on the leaf pixels only, in four families:

* colour: hue (circular mean), saturation, value and CIELAB a*/b* statistics, and hue/saturation/value histograms;
* lesions: shares of the leaf that are green, yellow, brown, dark or pale, and the number and size of spots;
* texture: uniform local binary patterns (8 neighbours, radius 1), grey-level co-occurrence statistics, gradients;
* shape: leaf share of the image, bounding-box aspect ratio and compactness.

These are classic plant-disease features (colour, spot and texture descriptors); a pre-trained CNN would usually be
more accurate but needs downloaded weights and more memory, and is planned separately.
"""

from __future__ import annotations

import base64
import io
import math
from typing import Any

import numpy as np
from PIL import Image, ImageOps
from scipy import ndimage

FEATURE_VERSION = 2
HUE_BINS = 12


def _names() -> tuple[list[str], dict[str, list[int]]]:
    groups: dict[str, list[str]] = {
        "colour": [
            "hue_cos_mean",
            "hue_sin_mean",
            "hue_concentration",
            "saturation_mean",
            "saturation_std",
            "value_mean",
            "value_std",
            "lab_a_mean",
            "lab_a_std",
            "lab_b_mean",
            "lab_b_std",
            *[f"hue_hist_{i * 360 // HUE_BINS:03d}" for i in range(HUE_BINS)],
            *[f"saturation_hist_{i}" for i in range(4)],
            *[f"value_hist_{i}" for i in range(4)],
        ],
        "lesions": [
            "green_share",
            "yellow_share",
            "brown_share",
            "dark_share",
            "pale_share",
            "spots_per_1000px",
            "spot_mean_size",
            "largest_spot_share",
        ],
        "texture": [
            *[f"lbp_{i}" for i in range(10)],
            "glcm_contrast",
            "glcm_homogeneity",
            "glcm_energy",
            "glcm_correlation",
            "gradient_mean",
            "gradient_std",
        ],
        "shape": ["leaf_share", "bbox_aspect", "compactness"],
    }
    names: list[str] = []
    index: dict[str, list[int]] = {}
    for g, cols in groups.items():
        index[g] = list(range(len(names), len(names) + len(cols)))
        names += cols
    return names, index


FEATURE_NAMES, FEATURE_GROUPS = _names()
GROUP_LABELS = {
    "colour": "Colour",
    "lesions": "Lesions and spots",
    "texture": "Texture",
    "shape": "Leaf shape and size",
}


def load_image(data: bytes, size: int) -> np.ndarray:
    """Decode, apply the EXIF orientation, drop transparency onto white, resize to size x size; RGB floats 0..1."""
    with Image.open(io.BytesIO(data)) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            im = Image.alpha_composite(bg, im)
        im = im.convert("RGB").resize((size, size), Image.Resampling.BILINEAR)
        return np.asarray(im, dtype=np.float64) / 255.0


def rgb_to_hsv(rgb: np.ndarray) -> np.ndarray:
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = rgb.max(axis=-1)
    mn = rgb.min(axis=-1)
    d = mx - mn
    h = np.zeros_like(mx)
    nz = d > 1e-12
    rr = nz & (mx == r)
    gg = nz & (mx == g) & ~rr
    bb = nz & ~rr & ~gg
    h[rr] = ((g - b)[rr] / d[rr]) % 6
    h[gg] = (b - r)[gg] / d[gg] + 2
    h[bb] = (r - g)[bb] / d[bb] + 4
    h = h / 6.0
    s = np.where(mx > 1e-12, d / np.maximum(mx, 1e-12), 0.0)
    return np.stack([h, s, mx], axis=-1)


def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    lin = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = lin @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1)


def otsu(values: np.ndarray, bins: int = 64) -> float:
    hist, edges = np.histogram(values, bins=bins, range=(0.0, 1.0))
    p = hist.astype(float) / max(hist.sum(), 1)
    centres = (edges[:-1] + edges[1:]) / 2
    w0 = np.cumsum(p)
    w1 = 1 - w0
    mu = np.cumsum(p * centres)
    mu_t = mu[-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (mu_t * w0 - mu) ** 2 / (w0 * w1)
    between[~np.isfinite(between)] = 0
    return float(centres[int(np.argmax(between))])


def leaf_mask(rgb: np.ndarray, border: int = 4) -> np.ndarray:
    """Leaf pixels: colour far from the background, estimated as the median CIELAB colour of the image border.

    Lightness differences count only 35%, so shadows (darker, same colour) mostly stay background. The threshold
    is Otsu's on the scaled distance (at least 0.15); then small specks are removed, holes (lesions) filled and the
    largest region kept.
    """
    lab = rgb_to_lab(rgb)
    b = border
    edge = np.concatenate(
        [lab[:b].reshape(-1, 3), lab[-b:].reshape(-1, 3), lab[:, :b].reshape(-1, 3), lab[:, -b:].reshape(-1, 3)]
    )
    d = lab - np.median(edge, axis=0)
    d[..., 0] *= 0.35
    dist = np.sqrt((d**2).sum(axis=-1))
    scale = float(np.percentile(dist, 99)) or 1.0
    scaled = np.clip(dist / scale, 0.0, 1.0)
    mask = scaled > max(otsu(scaled), 0.15)
    mask = ndimage.binary_opening(mask, iterations=1)
    mask = ndimage.binary_fill_holes(mask)
    labels, n = ndimage.label(mask)
    if n > 1:
        sizes = ndimage.sum(mask, labels, range(1, n + 1))
        mask = labels == (int(np.argmax(sizes)) + 1)
    return mask


_LBP_OFFSETS = [(-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1)]


def lbp_histogram(gray: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Uniform LBP (P=8, R=1): codes 0..8 for uniform patterns by number of set bits, 9 for non-uniform."""
    c = gray[1:-1, 1:-1]
    h, w = c.shape
    bits = [(gray[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w] >= c) for dy, dx in _LBP_OFFSETS]
    stack = np.stack(bits, axis=0).astype(np.int8)
    ones = stack.sum(axis=0)
    transitions = np.abs(np.diff(np.concatenate([stack, stack[:1]], axis=0), axis=0)).sum(axis=0)
    codes = np.where(transitions <= 2, ones, 9)
    m = mask[1:-1, 1:-1]
    hist = np.bincount(codes[m].ravel(), minlength=10).astype(float)
    return hist / max(hist.sum(), 1.0)


def glcm_stats(gray: np.ndarray, mask: np.ndarray, levels: int = 8) -> list[float]:
    """Contrast, homogeneity, energy and correlation of the grey-level co-occurrence matrix (right and down)."""
    q = np.minimum((gray * levels).astype(int), levels - 1)
    out = []
    for dy, dx in ((0, 1), (1, 0)):
        a = q[: q.shape[0] - dy, : q.shape[1] - dx]
        b = q[dy:, dx:]
        m = mask[: q.shape[0] - dy, : q.shape[1] - dx] & mask[dy:, dx:]
        if m.sum() < 2:
            out.append([0.0, 1.0, 1.0, 0.0])
            continue
        P = np.zeros((levels, levels))
        np.add.at(P, (a[m], b[m]), 1)
        P = P + P.T
        P /= P.sum()
        i, j = np.indices(P.shape)
        contrast = float((P * (i - j) ** 2).sum())
        homogeneity = float((P / (1 + np.abs(i - j))).sum())
        energy = float(np.sqrt((P**2).sum()))
        mi, mj = (P * i).sum(), (P * j).sum()
        si = math.sqrt(max((P * (i - mi) ** 2).sum(), 0))
        sj = math.sqrt(max((P * (j - mj) ** 2).sum(), 0))
        corr = float(((P * (i - mi) * (j - mj)).sum()) / (si * sj)) if si > 0 and sj > 0 else 0.0
        out.append([contrast, homogeneity, energy, corr])
    return list(np.mean(out, axis=0))


def extract(rgb: np.ndarray) -> tuple[np.ndarray, dict[str, Any]]:
    """Feature vector (len(FEATURE_NAMES)) and a small info dict (leaf share, whether a leaf was found)."""
    hsv = rgb_to_hsv(rgb)
    mask = leaf_mask(rgb)
    n_px = mask.size
    leaf_px = int(mask.sum())
    found = leaf_px >= 0.03 * n_px
    if not found:  # fall back to the whole image so the vector is still defined
        mask = np.ones_like(mask)
        leaf_px = n_px
    h, s, v = hsv[..., 0][mask], hsv[..., 1][mask], hsv[..., 2][mask]
    lab = rgb_to_lab(rgb)[mask]
    ang = 2 * np.pi * h
    w = s + 1e-6
    cos_m, sin_m = float((np.cos(ang) * w).sum() / w.sum()), float((np.sin(ang) * w).sum() / w.sum())
    colour = [
        cos_m,
        sin_m,
        math.hypot(cos_m, sin_m),
        float(s.mean()),
        float(s.std()),
        float(v.mean()),
        float(v.std()),
        float(lab[:, 1].mean() / 100),
        float(lab[:, 1].std() / 100),
        float(lab[:, 2].mean() / 100),
        float(lab[:, 2].std() / 100),
    ]
    hue_hist = np.histogram(h, bins=HUE_BINS, range=(0, 1), weights=w)[0]
    colour += list(hue_hist / max(hue_hist.sum(), 1e-12))
    colour += list(np.histogram(s, bins=4, range=(0, 1))[0] / leaf_px)
    colour += list(np.histogram(v, bins=4, range=(0, 1))[0] / leaf_px)

    deg = h * 360
    green = (deg >= 65) & (deg < 170) & (s > 0.15) & (v > 0.2)
    yellow = (deg >= 40) & (deg < 65) & (s > 0.2) & (v > 0.3)
    brown = ((deg < 40) | (deg >= 330)) & (s > 0.15) & (v <= 0.85) & (v > 0.12)
    dark = v <= 0.18
    pale = (s < 0.15) & (v > 0.6)
    full = np.zeros(mask.shape, dtype=bool)
    full[mask] = ~green
    spots, n_spots = ndimage.label(full & mask)
    sizes = ndimage.sum(full, spots, range(1, n_spots + 1)) if n_spots else np.zeros(0)
    sizes = sizes[sizes >= 3]
    lesions = [
        float(green.mean()),
        float(yellow.mean()),
        float(brown.mean()),
        float(dark.mean()),
        float(pale.mean()),
        1000.0 * sizes.size / leaf_px,
        float(sizes.mean() / leaf_px) if sizes.size else 0.0,
        float(sizes.max() / leaf_px) if sizes.size else 0.0,
    ]

    gray = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    grad = np.hypot(ndimage.sobel(gray, axis=0), ndimage.sobel(gray, axis=1))[mask]
    texture = list(lbp_histogram(gray, mask)) + glcm_stats(gray, mask) + [float(grad.mean()), float(grad.std())]

    ys, xs = np.nonzero(mask)
    hgt, wid = ys.max() - ys.min() + 1, xs.max() - xs.min() + 1
    edge = mask & ~ndimage.binary_erosion(mask)
    shape = [
        leaf_px / n_px,
        float(min(hgt, wid) / max(hgt, wid)),
        float(4 * math.pi * leaf_px / max(edge.sum(), 1) ** 2),
    ]

    vec = np.asarray(colour + lesions + texture + shape, dtype=np.float64)
    vec[~np.isfinite(vec)] = 0.0
    return vec, {"leaf_found": bool(found), "leaf_share": leaf_px / n_px if found else 0.0}


def features_from_bytes(data: bytes, size: int = 128) -> tuple[np.ndarray, dict[str, Any]]:
    return extract(load_image(data, size))


def overlay(data: bytes, size: int = 160) -> bytes:
    """What the measurements saw: background dimmed, leaf kept, non-green leaf pixels (possible lesions) in magenta."""
    rgb = load_image(data, size)
    hsv = rgb_to_hsv(rgb)
    mask = leaf_mask(rgb)
    deg = hsv[..., 0] * 360
    green = (deg >= 65) & (deg < 170) & (hsv[..., 1] > 0.15) & (hsv[..., 2] > 0.2)
    out = rgb.copy()
    out[~mask] = out[~mask] * 0.3 + 0.7
    spots = mask & ~green
    out[spots] = out[spots] * 0.35 + np.array([0.85, 0.0, 0.75]) * 0.65
    edge = mask & ~ndimage.binary_erosion(mask)
    out[edge] = [0.1, 0.35, 0.95]
    buf = io.BytesIO()
    Image.fromarray((np.clip(out, 0, 1) * 255).astype(np.uint8)).save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def thumbnail(data: bytes, size: int = 96) -> bytes:
    """A small JPEG preview (orientation applied) for pages and results."""
    with Image.open(io.BytesIO(data)) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((size, size))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=82)
        return buf.getvalue()


def data_uri(jpeg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()


assert len(FEATURE_NAMES) == sum(len(v) for v in FEATURE_GROUPS.values())
