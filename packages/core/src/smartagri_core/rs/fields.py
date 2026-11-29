"""Fields on a raster: masks from boundary polygons, per-field statistics, management zones and crop stage."""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from smartagri_core.rs.indices import NDVI_CLASSES

MIN_PIXELS = 4
MIN_ZONE_PIXELS = 30


class FieldShape(BaseModel):
    id: str
    name: str
    boundary: list[list[float]] = Field(..., min_length=3, description="[[lon, lat], ...]")
    crop: str = ""
    sowing_date: str | None = None
    stages: list[int] | None = None
    area_ha: float = 0.0


def bbox_of(fields: list[FieldShape], margin_m: float = 100.0) -> tuple[float, float, float, float]:
    pts = np.array([p for f in fields for p in f.boundary], dtype=float)
    w, s = pts.min(axis=0)
    e, n = pts.max(axis=0)
    lat = np.radians((s + n) / 2)
    dlat = margin_m / 110_570.0
    dlon = margin_m / (111_320.0 * max(np.cos(lat), 0.01))
    return float(w - dlon), float(s - dlat), float(e + dlon), float(n + dlat)


def field_mask(f: FieldShape, transform: Any, crs: Any, shape: tuple[int, int]) -> np.ndarray:
    from rasterio.features import rasterize
    from rasterio.warp import transform_geom

    ring = [list(p[:2]) for p in f.boundary]
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    geom = transform_geom("EPSG:4326", crs, {"type": "Polygon", "coordinates": [ring]})
    return rasterize([(geom, 1)], out_shape=shape, transform=transform, fill=0, dtype="uint8", all_touched=False) == 1


def _r(v: float | None, nd: int = 4) -> float | None:
    return None if v is None or not np.isfinite(v) else round(float(v), nd)


def stats(values: np.ndarray, inside: np.ndarray, valid: np.ndarray, area: np.ndarray | float) -> dict[str, Any]:
    """Statistics of ``values`` over the valid pixels of a field (``inside``)."""
    area_arr = np.broadcast_to(np.asarray(area, dtype=float), inside.shape)
    use = inside & valid & np.isfinite(values)
    n_in, n_ok = int(inside.sum()), int(use.sum())
    out: dict[str, Any] = {
        "pixels": n_in,
        "valid_pixels": n_ok,
        "area_ha": _r(float(area_arr[inside].sum()) / 1e4, 3),
        "valid_share": _r(n_ok / n_in) if n_in else None,
    }
    if n_ok < MIN_PIXELS:
        return {**out, "mean": None, "median": None, "std": None, "p10": None, "p90": None}
    v = values[use].astype(float)
    p10, med, p90 = np.percentile(v, [10, 50, 90])
    return {
        **out,
        "mean": _r(v.mean()),
        "median": _r(med),
        "std": _r(v.std(ddof=1)),
        "p10": _r(p10),
        "p90": _r(p90),
    }


def ndvi_classes(ndvi: np.ndarray, inside: np.ndarray, valid: np.ndarray) -> dict[str, float] | None:
    use = inside & valid & np.isfinite(ndvi)
    n = int(use.sum())
    if n < MIN_PIXELS:
        return None
    v = ndvi[use]
    return {name: _r(float(((v >= lo) & (v < hi)).sum()) / n) for name, lo, hi in NDVI_CLASSES}  # type: ignore[misc]


def zones(
    values: np.ndarray, inside: np.ndarray, valid: np.ndarray, area: np.ndarray | float, k: int, seed: int
) -> dict[str, Any] | None:
    """Management zones: k-means on the index within the field, numbered from lowest to highest mean.

    Returns the zone map (-1 outside or invalid), per-zone mean and area, the share of variance the zones explain
    and their spatial coherence (share of neighbouring valid pixel pairs in the same zone; 1 = solid blocks).
    """
    from sklearn.cluster import KMeans

    use = inside & valid & np.isfinite(values)
    n = int(use.sum())
    if n < max(MIN_ZONE_PIXELS, 10 * k):
        return None
    v = values[use].astype(float)
    if np.ptp(v) < 1e-6:
        return None
    km = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(v[:, None])
    order = np.argsort(km.cluster_centers_.ravel())
    rank = np.empty(k, dtype=int)
    rank[order] = np.arange(k)
    lab = rank[km.labels_]
    zmap = np.full(values.shape, -1, dtype=np.int8)
    zmap[use] = lab
    area_arr = np.broadcast_to(np.asarray(area, dtype=float), values.shape)
    total_ss = float(((v - v.mean()) ** 2).sum())
    within = 0.0
    rows = []
    for z in range(k):
        sel = lab == z
        vz = v[sel]
        within += float(((vz - vz.mean()) ** 2).sum())
        rows.append(
            {
                "zone": z + 1,
                "pixels": int(sel.sum()),
                "share": _r(sel.mean()),
                "area_ha": _r(float(area_arr[zmap == z].sum()) / 1e4, 3),
                "mean": _r(vz.mean()),
                "min": _r(vz.min()),
                "max": _r(vz.max()),
            }
        )
    same = pairs = 0
    for a, b in ((zmap[:, :-1], zmap[:, 1:]), (zmap[:-1, :], zmap[1:, :])):
        both = (a >= 0) & (b >= 0)
        pairs += int(both.sum())
        same += int((both & (a == b)).sum())
    return {
        "map": zmap,
        "zones": rows,
        "variance_explained": _r(1 - within / total_ss) if total_ss > 0 else None,
        "coherence": _r(same / pairs) if pairs else None,
    }


STAGE_NAMES = ("initial", "development", "mid-season", "late season")


def crop_stage(f: FieldShape, day: str | None) -> dict[str, Any] | None:
    """Day of season and FAO-56 stage on ``day`` from the field's sowing date and stage lengths."""
    from smartagri_core.agro.fao56 import CROPS

    if not f.sowing_date or not day:
        return None
    crop = CROPS.get(f.crop)
    lengths = list(f.stages or (crop.stages if crop else []))
    if len(lengths) != 4:
        return None
    dos = (date.fromisoformat(day[:10]) - date.fromisoformat(f.sowing_date[:10])).days
    if dos < 0:
        return {"day": dos, "stage": "before sowing"}
    edge = 0
    for name, length in zip(STAGE_NAMES, lengths, strict=True):
        edge += length
        if dos < edge:
            return {"day": dos, "stage": name}
    return {"day": dos, "stage": "after the season"}


def stage_windows(f: FieldShape) -> list[dict[str, Any]]:
    """Calendar windows of the four FAO-56 stages, for shading a time series."""
    from datetime import timedelta

    from smartagri_core.agro.fao56 import CROPS

    crop = CROPS.get(f.crop)
    lengths = list(f.stages or (crop.stages if crop else []))
    if not f.sowing_date or len(lengths) != 4:
        return []
    start = date.fromisoformat(f.sowing_date[:10])
    out = []
    for name, length in zip(STAGE_NAMES, lengths, strict=True):
        end = start + timedelta(days=length)
        out.append({"stage": name, "start": start.isoformat(), "end": end.isoformat()})
        start = end
    return out
