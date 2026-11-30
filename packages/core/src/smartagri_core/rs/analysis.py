"""Remote-sensing analysis of registered scenes over a farm's fields.

For every scene (sorted by date): reflectance on the scene's own grid over the fields' area, the chosen indices,
clouds left out using the scene classification layer when the scene has one, statistics per field, and maps. Then
a time series per field with the FAO-56 crop stage at each date, management zones from one clear scene, and how
stable the within-field pattern is across dates (zones are only useful where the pattern repeats).
"""

from __future__ import annotations

import time
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from smartagri_core import __version__
from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, register
from smartagri_core.rs import render
from smartagri_core.rs.bands import SCL_CLOUD
from smartagri_core.rs.fields import (
    FieldShape,
    bbox_of,
    crop_stage,
    field_mask,
    ndvi_classes,
    stage_windows,
    stats,
    zones,
)
from smartagri_core.rs.indices import INDICES, compute
from smartagri_core.rs.scene import OffsetMode, SceneError, inspect_scene, read_scene
from smartagri_core.status import CapabilityStatus

GOOD_VALID_SHARE = 0.8  # a field counts as clearly seen on a date when at least 80% of its pixels are usable
SEASON_GAP_DAYS = 60  # dated scenes further apart than this start a new season
MAX_SCENES = 24


class SceneSource(BaseModel):
    """Where a scene's file is. The server fills this in from ``scene_ids``; never trusted from a browser."""

    model_config = ConfigDict(extra="forbid")

    scene_id: str | None = None
    name: str = ""
    path: str
    acquired: str | None = None
    origin: Literal["real", "synthetic", "derived"] = "real"
    sha256: str = ""
    band_order: list[str] | None = None


class RemoteSensingParams(BaseModel):
    scene_ids: list[str] = Field(default_factory=list, max_length=MAX_SCENES, description="Registered scenes.")
    scenes: list[SceneSource] | None = Field(None, description="Filled in by the server from scene_ids.")
    farm_id: str | None = Field(None, description="Farm whose fields are analysed.")
    fields: list[FieldShape] | None = Field(None, description="Filled in by the server from the farm.")
    bbox: tuple[float, float, float, float] | None = Field(
        None, description="Area (west, south, east, north in degrees) when there are no fields."
    )
    indices: list[str] = Field(default_factory=lambda: ["ndvi", "evi", "ndmi"], min_length=1)
    mask_clouds: bool = Field(True, description="Leave out cloud, shadow, snow and defective pixels (needs SCL).")
    cloud_buffer_m: float = Field(0.0, ge=0, le=500, description="Grow masked cloud and shadow by this distance.")
    offset: OffsetMode = Field("auto", description="Level-2A offset: from metadata or the data, none, or −1000.")
    zones: int = Field(3, ge=0, le=6, description="Management zones per field (0 = none).")
    zone_index: str = Field("ndvi", description="Index the zones are drawn from.")
    zone_scene: str | None = Field(None, description="Scene id or name for zones; default: latest clear scene.")
    maps: int = Field(6, ge=1, le=MAX_SCENES, description="Scenes with maps (evenly spread, first and last included).")
    max_pixels: int = Field(2_000_000, ge=10_000, le=20_000_000, description="Larger areas are read coarser.")
    seed: int = Field(1, description="Seed for the zone clustering.")

    @field_validator("indices")
    @classmethod
    def _known(cls, v: list[str]) -> list[str]:
        bad = [k for k in v if k not in INDICES]
        if bad:
            raise ValueError(f"Unknown index: {', '.join(bad)}; choose from {', '.join(INDICES)}")
        return list(dict.fromkeys(v))

    @field_validator("zones")
    @classmethod
    def _zones(cls, v: int) -> int:
        if v == 1:
            raise ValueError("Use 0 (no zones) or 2 to 6 zones")
        return v

    @model_validator(mode="after")
    def _zone_index(self) -> RemoteSensingParams:
        if self.zones and self.zone_index not in INDICES:
            raise ValueError(f"Unknown zone index {self.zone_index}")
        return self


def _origin(origins: list[str]) -> str:
    if "synthetic" in origins:
        return "synthetic"
    if "derived" in origins:
        return "derived"
    return "real"


def _spread(n: int, k: int) -> list[int]:
    if n <= k:
        return list(range(n))
    return sorted({round(i * (n - 1) / (k - 1)) for i in range(k)}) if k > 1 else [n - 1]


def _area_stats(values: np.ndarray, valid: np.ndarray) -> dict[str, Any]:
    v = values[valid & np.isfinite(values)]
    if v.size < 4:
        return {"mean": None, "p10": None, "median": None, "p90": None}
    p10, med, p90 = np.percentile(v, [10, 50, 90])
    return {
        "mean": round(float(v.mean()), 4),
        "p10": round(float(p10), 4),
        "median": round(float(med), 4),
        "p90": round(float(p90), 4),
    }


@register(
    kind=PluginKind.ANALYSIS,
    key="remote_sensing",
    name="Remote sensing of fields",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Vegetation indices from Sentinel-2 scenes per field over time, with crop stages and management zones.",
    description=(
        "NDVI, EVI, SAVI, GNDVI, NDMI and NDWI from Level-2A surface reflectance; clouds left out with the scene "
        "classification layer; per-field statistics and time series against FAO-56 crop stages; k-means "
        "management zones with variance explained, spatial coherence and stability of the pattern across dates."
    ),
    params=RemoteSensingParams,
    layers=["cloud"],
    references=[
        "Rouse et al., Monitoring vegetation systems in the Great Plains with ERTS, NASA SP-351 (1974).",
        "Huete et al., Overview of the radiometric and biophysical performance of the MODIS vegetation indices, "
        "Remote Sens. Environ. 83 (2002) 195-213.",
        "Gao, NDWI - a normalized difference water index for remote sensing of vegetation liquid water, Remote Sens. "
        "Environ. 58 (1996) 257-266.",
        "Main-Knorn et al., Sen2Cor for Sentinel-2, Proc. SPIE 10427 (2017).",
        "Khosla et al., Use of site-specific management zones to improve nitrogen management, J. Soil Water "
        "Conserv. 57 (2002) 513-518.",
    ],
    phase=7,
    tags=["remote sensing", "ndvi", "sentinel-2", "analysis"],
)
class RemoteSensing:
    def __init__(self, params: RemoteSensingParams) -> None:
        self.p = params

    def _buffer_px(self, r: Any) -> int:
        if self.p.cloud_buffer_m <= 0:
            return 0
        res = abs(r.transform.a) * (r.crs.linear_units_factor[1] if r.crs.is_projected else 111_320.0)
        return max(1, round(self.p.cloud_buffer_m / res))

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t0 = time.perf_counter()
        p = self.p
        if not p.scenes:
            raise ValueError("Choose at least one scene")
        fields = p.fields or []
        area = bbox_of(fields) if fields else p.bbox
        notes: list[str] = []
        progress(0.02, "Reading scene metadata")
        infos = []
        for s in p.scenes:
            try:
                info = inspect_scene(s.path, s.band_order, s.acquired)
            except SceneError as exc:
                raise ValueError(f"{s.name or s.path}: {exc}") from None
            infos.append((s, info))
        infos.sort(key=lambda si: (si[1].acquired or "9999", si[0].name))
        keys = list(dict.fromkeys([*p.indices, p.zone_index])) if p.zones else list(p.indices)
        need = sorted({b for k in keys for b in INDICES[k].bands} | {"B02", "B03", "B04"})
        map_at = set(_spread(len(infos), p.maps))
        map_index = p.indices[0]
        scenes_out: list[dict[str, Any]] = []
        per_field: dict[str, list[dict[str, Any]]] = {f.id: [] for f in fields}
        # zone-index values at each field's pixels (NaN where unusable); compared across dates only on one grid
        pixels: dict[str, dict[int, np.ndarray]] = {f.id: {} for f in fields}
        grids: list[tuple[Any, tuple[int, int], Any]] = []
        licences: list[str] = []
        for i, (src, info) in enumerate(infos):
            progress(0.05 + 0.75 * i / len(infos), f"Scene {i + 1} of {len(infos)}: {info.acquired or src.name}")
            missing = [k for k in keys if not set(INDICES[k].bands) <= set(info.bands)]
            try:
                r = read_scene(info, area, [b for b in need if b in info.bands], p.offset, p.max_pixels)
            except SceneError as exc:
                raise ValueError(f"{src.name or info.path}: {exc}") from None
            grids.append((r.crs, r.shape, r.transform))
            valid = r.valid(p.mask_clouds, self._buffer_px(r))
            ind = {k: compute(k, r.bands) for k in keys if k not in missing}
            zvals = ind.get(p.zone_index)
            masks = {f.id: field_mask(f, r.transform, r.crs, r.shape) for f in fields}
            union = np.zeros(r.shape, dtype=bool)
            for m in masks.values():
                union |= m
            region = union if fields else np.ones(r.shape, dtype=bool)
            has_scl = r.scl is not None
            cloud = (
                round(float(np.isin(r.scl[region], list(SCL_CLOUD)).mean()), 4) if has_scl and region.any() else None
            )
            if (lic := info.meta.get("licence")) and lic not in licences:
                licences.append(lic)
            entry: dict[str, Any] = {
                "scene_id": src.scene_id,
                "name": src.name or info.path.rsplit("/", 1)[-1],
                "date": info.acquired,
                "origin": src.origin,
                "sensor": info.sensor,
                "bands": sorted(info.bands),
                "missing_indices": missing,
                "crs": info.crs,
                "resolution_m": round(info.resolution_m * r.decimated, 2),
                "grid": list(r.shape),
                "decimated": r.decimated,
                "offset_dn": r.offset_dn,
                "offset_note": r.offset_note,
                "cloud_mask": "scene classification (SCL)" if has_scl and p.mask_clouds else "none",
                "cloud_share": cloud,
                "valid_share": round(float(valid[region].mean()), 4) if region.any() else None,
                "indices": {k: _area_stats(v, valid & region) for k, v in ind.items()},
            }
            if not has_scl and p.mask_clouds:
                entry["warning"] = "No scene classification layer: clouds and shadows are included in the statistics."
            if i in map_at:
                lo, hi = INDICES[map_index].low, INDICES[map_index].high
                entry["maps"] = {
                    "true_colour": render.true_colour(r.bands, valid),
                    map_index: render.index_map(ind[map_index], valid, lo, hi) if map_index in ind else None,
                }
                entry["outlines"] = render.outlines(fields, r.crs, r.transform, r.shape)
            scenes_out.append(entry)
            for f in fields:
                m = masks[f.id]
                row: dict[str, Any] = {
                    "scene": i,
                    "date": info.acquired,
                    "stage": crop_stage(f, info.acquired),
                    "indices": {k: stats(v, m, valid, r.pixel_area_m2) for k, v in ind.items()},
                }
                first = next(iter(row["indices"].values()), None) if row["indices"] else None
                row["valid_share"] = first["valid_share"] if first else None
                row["area_ha"] = first["area_ha"] if first else None
                if "ndvi" in ind:
                    row["ndvi_classes"] = ndvi_classes(ind["ndvi"], m, valid)
                per_field[f.id].append(row)
                if zvals is not None:
                    pixels[f.id][i] = np.where(valid[m], zvals[m], np.nan)
        progress(0.82, "Management zones")
        season_of = _seasons([s["date"] for s in scenes_out])
        same_grid = (
            all(g[0] == grids[0][0] and g[1] == grids[0][1] and g[2].almost_equals(grids[0][2]) for g in grids)
            if grids
            else False
        )
        fields_out = []
        zone_groups: dict[int, list[str]] = {}
        for f in fields:
            rows = per_field[f.id]
            good = [r["scene"] for r in rows if (r["valid_share"] or 0) >= GOOD_VALID_SHARE]
            chosen = None
            if p.zone_scene:
                chosen = next(
                    (j for j, s in enumerate(scenes_out) if p.zone_scene in (s["scene_id"], s["name"], s["date"])),
                    None,
                )
            zkey = p.zone_index
            latest = max((season_of[j] for j in good), default=None)
            this_season = [j for j in good if season_of[j] == latest]
            if chosen is None and this_season:  # peak canopy of the latest season with a clear date
                chosen = max(this_season, key=lambda j: _median(rows, j, zkey))
            elif chosen is not None:
                this_season = [j for j in good if season_of[j] == season_of[chosen]]
            others = [j for j in good if j not in this_season]
            other_canopy = [j for grp in _by_season(others, season_of) for j in _canopy(rows, grp, zkey)]
            if chosen is None and rows:
                chosen = max(rows, key=lambda r: r["valid_share"] or 0)["scene"]
            series = [
                {
                    "date": r["date"],
                    "scene": r["scene"],
                    "stage": r["stage"],
                    "valid_share": r["valid_share"],
                    "clear": (r["valid_share"] or 0) >= GOOD_VALID_SHARE,
                    **{k: r["indices"][k]["median"] for k in r["indices"]},
                }
                for r in rows
            ]
            info = {
                "id": f.id,
                "name": f.name,
                "crop": f.crop,
                "sowing_date": f.sowing_date,
                "recorded_area_ha": f.area_ha or None,
                "raster_area_ha": rows[0]["area_ha"] if rows else None,
                "stages": stage_windows(f),
                "series": series,
                "per_scene": rows,
                "clear_scenes": len(good),
                "zone_scene": chosen,
                "season_check": _season_check(f, series),
                "stability": _stability(pixels[f.id], _canopy(rows, this_season, zkey), chosen, p.zones, p.seed)
                if same_grid
                else None,
                "stability_other_seasons": _stability(pixels[f.id], other_canopy, chosen, p.zones, p.seed)
                if same_grid and other_canopy
                else None,
            }
            if p.zones and chosen is not None:
                zone_groups.setdefault(chosen, []).append(f.id)
            fields_out.append(info)
        if fields and not same_grid and len(infos) > 1:
            notes.append(
                "The scenes are on different grids, so the stability of within-field patterns across dates was not "
                "computed (it compares the same pixels)."
            )
        zone_maps = []
        if p.zones and zone_groups:
            by_id = {f.id: f for f in fields}
            info_by_index = dict(enumerate(infos))
            for j, fids in sorted(zone_groups.items()):
                src, info = info_by_index[j]
                r = read_scene(info, area, [b for b in need if b in info.bands], p.offset, p.max_pixels)
                valid = r.valid(p.mask_clouds, self._buffer_px(r))
                zv = compute(p.zone_index, r.bands)
                combined = np.full(r.shape, -1, dtype=np.int8)
                covered = np.zeros(r.shape, dtype=bool)
                for fid in fids:
                    f = by_id[fid]
                    m = field_mask(f, r.transform, r.crs, r.shape)
                    covered |= m
                    z = zones(zv, m, valid, r.pixel_area_m2, p.zones, p.seed)
                    target = next(o for o in fields_out if o["id"] == fid)
                    if z is None:
                        target["zones"] = None
                        target["zones_note"] = "Too few clear pixels or no variation for zones."
                        continue
                    combined[z["map"] >= 0] = z["map"][z["map"] >= 0]
                    target["zones"] = {k: v for k, v in z.items() if k != "map"}
                # crop the map to the fields drawn on it, with a small margin
                rows_, cols_ = np.nonzero(covered)
                r0, r1 = max(int(rows_.min()) - 4, 0), min(int(rows_.max()) + 5, r.shape[0])
                c0, c1 = max(int(cols_.min()) - 4, 0), min(int(cols_.max()) + 5, r.shape[1])
                from rasterio.transform import Affine

                crop_tf = r.transform @ Affine.translation(c0, r0)
                zone_maps.append(
                    {
                        "scene": j,
                        "date": info.acquired,
                        "fields": fids,
                        "map": render.zone_map(combined[r0:r1, c0:c1], p.zones),
                        "outlines": render.outlines([by_id[fid] for fid in fids], r.crs, crop_tf, (r1 - r0, c1 - c0)),
                    }
                )
        progress(0.97, "Summarising")
        origins = [s.origin for s, _ in infos]
        notes += [
            "Statistics leave out pixels marked as cloud, cloud shadow, cirrus, snow, saturated or no data by the "
            "scene classification layer (Sen2Cor), when the scene has it. Sen2Cor misses some thin cloud and haze.",
            "Field statistics use pixels whose centre is inside the boundary; field edges, roads and mixed pixels "
            "along the boundary are therefore partly included. Small fields (under about 0.5 ha at 10 m) have few "
            "pixels and noisy statistics.",
            "Index values describe canopy greenness and water content, not yield or nutrient status directly. Compare "
            "fields of the same crop at the same stage, and check differences in the field before acting.",
            "Management zones split one date's index values within each field; use them where the pattern is stable "
            "across dates (see 'pattern stability').",
        ]
        if fields and not any(f.sowing_date for f in fields):
            notes.append("No field has a sowing date, so crop stages are not shown.")
        offset_notes = sorted({s["offset_note"] for s in scenes_out})
        return {
            "kind": "analysis.remote_sensing",
            "title": "Remote sensing of fields",
            "data_origin": _origin(origins),
            "params": p.model_dump(mode="json", exclude={"scenes"}),
            "indices": [
                {
                    "key": k,
                    "name": INDICES[k].name,
                    "formula": INDICES[k].formula,
                    "reference": INDICES[k].reference,
                    "low": INDICES[k].low,
                    "high": INDICES[k].high,
                }
                for k in keys
            ],
            "map_index": map_index,
            "ramp": render.ramp_hex(7),
            "zone_colours": render.zone_colours(p.zones) if p.zones else [],
            "masked_colour": "#{:02x}{:02x}{:02x}".format(*render.MASKED_RGB),
            "area_bbox": list(area) if area else None,
            "scenes": scenes_out,
            "fields": fields_out,
            "zone_maps": zone_maps,
            "offset_notes": offset_notes,
            "licences": licences,
            "notes": notes,
            "summary": {
                "scenes": len(scenes_out),
                "fields": len(fields_out),
                "first": scenes_out[0]["date"] if scenes_out else None,
                "last": scenes_out[-1]["date"] if scenes_out else None,
            },
            "provenance": {
                "smartagri_core": __version__,
                "scenes": [{"name": s.name, "sha256": s.sha256, "origin": s.origin} for s, _ in infos],
            },
            "runtime_s": time.perf_counter() - t0,
        }


def _seasons(dates: list[str | None]) -> list[int]:
    """Season number of each scene (dates sorted): a new season starts after a gap of more than SEASON_GAP_DAYS."""
    from datetime import date as _date

    out, season, prev = [], 0, None
    for d in dates:
        if d and prev and (_date.fromisoformat(d[:10]) - _date.fromisoformat(prev[:10])).days > SEASON_GAP_DAYS:
            season += 1
        out.append(season)
        prev = d or prev
    return out


def _by_season(idx: list[int], season_of: list[int]) -> list[list[int]]:
    groups: dict[int, list[int]] = {}
    for j in idx:
        groups.setdefault(season_of[j], []).append(j)
    return list(groups.values())


def _median(rows: list[dict[str, Any]], scene: int, key: str) -> float:
    st = next((r["indices"].get(key) for r in rows if r["scene"] == scene), None)
    return st["median"] if st and st.get("median") is not None else -np.inf


def _canopy(rows: list[dict[str, Any]], good: list[int], key: str, share: float = 0.7) -> list[int]:
    """Clear scenes where the field's median is at least ``share`` of its peak: the crop is up, so pixel
    patterns are comparable (bare soil before sowing has a different pattern altogether)."""
    meds = {j: _median(rows, j, key) for j in good}
    top = max(meds.values(), default=-np.inf)
    if not np.isfinite(top) or top <= 0:
        return []
    return [j for j, m in meds.items() if m >= share * top]


def _season_check(f: FieldShape, series: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Where the observed NDVI peak falls relative to the expected FAO-56 stages (descriptive, not a test)."""
    from smartagri_core.agro.fao56 import CROPS

    crop = CROPS.get(f.crop)
    lengths = list(f.stages or (crop.stages if crop else []))
    if not f.sowing_date or len(lengths) != 4:
        return None
    last_day = sum(lengths) + 45  # the season plus a margin for late harvests; other seasons are left out
    pts = [
        s
        for s in series
        if s.get("ndvi") is not None and s["clear"] and s["stage"] and 0 <= s["stage"]["day"] <= last_day
    ]
    if len(pts) < 3:
        return None
    peak = max(pts, key=lambda s: s["ndvi"])
    return {
        "peak_date": peak["date"],
        "peak_ndvi": peak["ndvi"],
        "peak_stage": peak["stage"]["stage"],
        "peak_day": peak["stage"]["day"],
        "clear_dates": len(pts),
        "peak_in_expected_stage": peak["stage"]["stage"] in ("development", "mid-season"),
    }


def _labels(v: np.ndarray, k: int, seed: int) -> np.ndarray:
    from sklearn.cluster import KMeans

    km = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(v[:, None])
    rank = np.empty(k, dtype=int)
    rank[np.argsort(km.cluster_centers_.ravel())] = np.arange(k)
    return rank[km.labels_]


def _stability(
    values: dict[int, np.ndarray], canopy: list[int], chosen: int | None, k: int, seed: int
) -> dict[str, Any] | None:
    """Would the zones be the same on another date? For each other clear canopy date: zones drawn the same way on
    the pixels clear on both dates, their agreement with the chosen date's zones (adjusted Rand index: 1 = same
    zones, 0 = no better than chance) and the Pearson correlation of the index values."""
    from sklearn.metrics import adjusted_rand_score

    if chosen is None or chosen not in values or k < 2:
        return None
    base = values[chosen]
    out = []
    for j in canopy:
        if j == chosen or j not in values:
            continue
        other = values[j]
        ok = np.isfinite(base) & np.isfinite(other)
        if ok.sum() < max(30, 10 * k) or np.ptp(base[ok]) == 0 or np.ptp(other[ok]) == 0:
            continue
        ari = adjusted_rand_score(_labels(base[ok], k, seed), _labels(other[ok], k, seed))
        r = float(np.corrcoef(base[ok], other[ok])[0, 1])
        out.append(
            {"scene": j, "zone_agreement": round(float(ari), 3), "pearson_r": round(r, 3), "pixels": int(ok.sum())}
        )
    if not out:
        return None
    return {
        "median_zone_agreement": round(float(np.median([o["zone_agreement"] for o in out])), 3),
        "median_pearson_r": round(float(np.median([o["pearson_r"] for o in out])), 3),
        "pairs": out,
    }
