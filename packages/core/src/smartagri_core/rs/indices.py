"""Vegetation and water indices from surface reflectance."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Index:
    key: str
    name: str
    bands: tuple[str, ...]
    formula: str
    reference: str
    low: float  # display range
    high: float
    fn: Callable[..., np.ndarray]


def _nd(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        s = a + b
        out = np.where(s > 0, (a - b) / s, np.nan)
    return np.clip(out, -1.0, 1.0).astype(np.float32)


def _evi(nir: np.ndarray, red: np.ndarray, blue: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        d = nir + 6.0 * red - 7.5 * blue + 1.0
        out = np.where(d > 0, 2.5 * (nir - red) / d, np.nan)
    return np.clip(out, -1.0, 2.5).astype(np.float32)


def _savi(nir: np.ndarray, red: np.ndarray, soil: float = 0.5) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        d = nir + red + soil
        out = np.where(d > 0, (1.0 + soil) * (nir - red) / d, np.nan)
    return np.clip(out, -1.5, 1.5).astype(np.float32)


INDICES: dict[str, Index] = {
    i.key: i
    for i in [
        Index(
            "ndvi",
            "NDVI",
            ("B08", "B04"),
            "(NIR − Red) / (NIR + Red)",
            "Rouse et al. (1974)",
            0.0,
            1.0,
            lambda b: _nd(b["B08"], b["B04"]),
        ),
        Index(
            "evi",
            "EVI",
            ("B08", "B04", "B02"),
            "2.5 (NIR − Red) / (NIR + 6 Red − 7.5 Blue + 1)",
            "Huete et al. (2002)",
            0.0,
            1.0,
            lambda b: _evi(b["B08"], b["B04"], b["B02"]),
        ),
        Index(
            "savi",
            "SAVI",
            ("B08", "B04"),
            "1.5 (NIR − Red) / (NIR + Red + 0.5)",
            "Huete (1988)",
            0.0,
            1.0,
            lambda b: _savi(b["B08"], b["B04"]),
        ),
        Index(
            "gndvi",
            "GNDVI",
            ("B08", "B03"),
            "(NIR − Green) / (NIR + Green)",
            "Gitelson et al. (1996)",
            0.0,
            1.0,
            lambda b: _nd(b["B08"], b["B03"]),
        ),
        Index(
            "ndmi",
            "NDMI",
            ("B08", "B11"),
            "(NIR − SWIR1) / (NIR + SWIR1)",
            "Gao (1996)",
            -0.2,
            0.6,
            lambda b: _nd(b["B08"], b["B11"]),
        ),
        Index(
            "ndwi",
            "NDWI",
            ("B03", "B08"),
            "(Green − NIR) / (Green + NIR)",
            "McFeeters (1996)",
            -1.0,
            0.5,
            lambda b: _nd(b["B03"], b["B08"]),
        ),
    ]
}

# NDVI classes used for the share of each field in each state. Broad, crop-agnostic bands for reading a map, not
# agronomic thresholds; what is "good" depends on the crop and its stage.
NDVI_CLASSES = [
    ("bare or water", -1.0, 0.2),
    ("sparse", 0.2, 0.4),
    ("moderate", 0.4, 0.6),
    ("dense", 0.6, 1.01),
]


def available(bands: set[str]) -> list[str]:
    return [k for k, i in INDICES.items() if set(i.bands) <= bands]


def compute(key: str, refl: dict[str, np.ndarray]) -> np.ndarray:
    idx = INDICES[key]
    missing = [b for b in idx.bands if b not in refl]
    if missing:
        raise KeyError(f"{idx.name} needs {', '.join(missing)}")
    return idx.fn(refl)
