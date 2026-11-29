"""Sentinel-2 bands, scene classification classes and how band files are recognised."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Band:
    id: str
    name: str
    wavelength_nm: int
    resolution_m: int


# Sentinel-2 MSI bands used here (ESA Sentinel-2 User Handbook). B01, B09 and B10 are atmospheric bands.
BANDS: dict[str, Band] = {
    b.id: b
    for b in [
        Band("B02", "Blue", 490, 10),
        Band("B03", "Green", 560, 10),
        Band("B04", "Red", 665, 10),
        Band("B05", "Red edge 1", 705, 20),
        Band("B06", "Red edge 2", 740, 20),
        Band("B07", "Red edge 3", 783, 20),
        Band("B08", "Near infrared", 842, 10),
        Band("B8A", "Narrow near infrared", 865, 20),
        Band("B11", "Shortwave infrared 1", 1610, 20),
        Band("B12", "Shortwave infrared 2", 2190, 20),
    ]
}
SCL = "SCL"  # Level-2A scene classification layer, 20 m

# Earth Search (Element 84) asset names for each band.
EARTH_SEARCH_ASSETS = {
    "B02": "blue",
    "B03": "green",
    "B04": "red",
    "B05": "rededge1",
    "B06": "rededge2",
    "B07": "rededge3",
    "B08": "nir",
    "B8A": "nir08",
    "B11": "swir16",
    "B12": "swir22",
    SCL: "scl",
}

# Scene classification values (Sentinel-2 L2A Product Format Specification).
SCL_CLASSES = {
    0: "No data",
    1: "Saturated or defective",
    2: "Dark area pixels",
    3: "Cloud shadow",
    4: "Vegetation",
    5: "Not vegetated",
    6: "Water",
    7: "Unclassified",
    8: "Cloud, medium probability",
    9: "Cloud, high probability",
    10: "Thin cirrus",
    11: "Snow or ice",
}
SCL_MASKED = frozenset({0, 1, 3, 8, 9, 10, 11})  # left out of every statistic when the layer is present
SCL_CLOUD = frozenset({3, 8, 9, 10})

# Processing baseline 04.00 (from 25 January 2022) adds 1000 to Level-2A digital numbers (BOA_ADD_OFFSET).
OFFSET_BASELINE_DATE = "2022-01-25"
QUANTIFICATION = 10000.0

_BAND_RE = re.compile(r"(?<![A-Za-z0-9])(B0[2-8]|B8A|B1[12]|SCL)(?![0-9])", re.IGNORECASE)
_ALIAS = {v: k for k, v in EARTH_SEARCH_ASSETS.items()}


def band_from_name(filename: str) -> str | None:
    """Recognise a band from a file name: ``T43REP_20240216_B04_10m.jp2``, ``..._B8A_(Raw).tiff``, ``red.tif``."""
    stem = filename.rsplit("/", 1)[-1]
    m = _BAND_RE.search(stem.upper().replace("B8a", "B8A"))
    if m:
        return m.group(1).upper()
    base = stem.rsplit(".", 1)[0].lower()
    return _ALIAS.get(base)
