"""Inspect and read satellite scenes: a ZIP of band files (Earth Search download, Copernicus Browser export or a
SAFE product) or one multi-band GeoTIFF.

Values are converted to surface reflectance as ``(DN + offset) / 10000`` (ESA Level-2A formula). The offset comes
from the scene's metadata when it has any; otherwise ``offset="auto"`` decides from the data and says so.
"""

from __future__ import annotations

import json
import math
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np

from smartagri_core.rs.bands import (
    BANDS,
    OFFSET_BASELINE_DATE,
    QUANTIFICATION,
    SCL,
    SCL_CLOUD,
    SCL_MASKED,
    band_from_name,
)

RASTER_EXT = (".tif", ".tiff", ".jp2")
OffsetMode = Literal["auto", "none", "minus_1000"]
_DATE_RE = re.compile(r"(20\d{2})-?([01]\d)-?([0-3]\d)")


class SceneError(ValueError):
    """A scene that cannot be used, with a message for the user."""


@dataclass
class BandRef:
    path: str  # GDAL path
    index: int  # 1-based band index in that file
    resolution_m: float


@dataclass
class SceneInfo:
    path: str
    kind: str  # zip | safe | tiff
    bands: dict[str, BandRef]
    crs: str
    bounds_lonlat: tuple[float, float, float, float]
    width: int
    height: int
    resolution_m: float
    dtype: str
    acquired: str | None
    offset_dn: float | None  # None: not known from metadata
    sensor: str = "Sentinel-2 L2A"
    meta: dict[str, Any] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "bands": sorted(self.bands, key=_band_order),
            "crs": self.crs,
            "bounds_lonlat": [round(v, 6) for v in self.bounds_lonlat],
            "width": self.width,
            "height": self.height,
            "resolution_m": self.resolution_m,
            "dtype": self.dtype,
            "acquired": self.acquired,
            "offset_dn": self.offset_dn,
            "sensor": self.sensor,
            "meta": self.meta,
        }


def _band_order(b: str) -> int:
    order = [*BANDS, SCL]
    return order.index(b) if b in order else 99


def _gdal(path: Path, member: str | None = None) -> str:
    p = path.resolve().as_posix()
    return f"/vsizip/{p}/{member}" if member else p


def _date_from(text: str) -> str | None:
    for y, m, d in _DATE_RE.findall(text):
        try:
            mm, dd = int(m), int(d)
        except ValueError:
            continue
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            return f"{y}-{m}-{d}"
    return None


def _crs_text(crs: Any) -> str:
    if crs is None:
        return ""
    epsg = crs.to_epsg()
    return f"EPSG:{epsg}" if epsg else crs.to_string()


def _safe_meta(zf: zipfile.ZipFile) -> dict[str, Any]:
    """Acquisition date and BOA_ADD_OFFSET from a SAFE product's MTD_MSIL2A.xml."""
    names = [n for n in zf.namelist() if n.rsplit("/", 1)[-1].upper().startswith("MTD_MSIL2A")]
    if not names:
        return {}
    text = zf.read(names[0]).decode("utf-8", errors="replace")
    out: dict[str, Any] = {}
    if m := re.search(r"<PRODUCT_START_TIME>([^<]+)<", text):
        out["datetime"] = m.group(1)
    offsets = [float(v) for v in re.findall(r"<BOA_ADD_OFFSET[^>]*>\s*(-?\d+)\s*<", text)]
    if offsets:
        out["boa_add_offset_dn"] = offsets[0]
    if m := re.search(r"<PROCESSING_BASELINE>([^<]+)<", text):
        out["processing_baseline"] = m.group(1)
    return out


def inspect_scene(path: Path, band_order: list[str] | None = None, acquired: str | None = None) -> SceneInfo:
    """Find the bands, grid, date and offset of a scene file without reading the pixels."""
    import rasterio

    path = Path(path)
    name = path.name.lower()
    candidates: dict[str, list[BandRef]] = {}
    meta: dict[str, Any] = {}
    kind = "tiff"
    if name.endswith(".zip"):
        try:
            zf = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise SceneError("The file is not a valid ZIP archive") from None
        with zf:
            members = [n for n in zf.namelist() if n.lower().endswith(RASTER_EXT) and "/QI_DATA/" not in n.upper()]
            if "scene.json" in zf.namelist():
                meta = json.loads(zf.read("scene.json"))
                kind = "zip"
            else:
                meta = _safe_meta(zf)
                kind = "safe" if meta or any(".SAFE/" in n.upper() for n in members) else "zip"
        if not members:
            raise SceneError("The ZIP contains no GeoTIFF or JPEG 2000 band files")
        if len(members) == 1 and band_from_name(members[0]) is None:
            return _multiband(_gdal(path, members[0]), band_order, path, meta, acquired or _date_from(members[0]))
        for m in members:
            band = band_from_name(m)
            if band is None or (band not in BANDS and band != SCL):
                continue
            try:
                with rasterio.open(_gdal(path, m)) as ds:
                    res = float(abs(ds.res[0]))
            except rasterio.errors.RasterioIOError:
                continue
            candidates.setdefault(band, []).append(BandRef(_gdal(path, m), 1, res))
        if not candidates:
            raise SceneError(
                "No band could be recognised: band files must have the band in their name (B02, B03, B04, B08, B11, "
                "SCL...), as in Copernicus Browser and SAFE downloads"
            )
        bands = {b: min(refs, key=lambda r: r.resolution_m) for b, refs in candidates.items()}
        if acquired is None:
            acquired = (meta.get("date") or meta.get("datetime", "")[:10]) or _date_from(path.name)
            acquired = acquired or next((d for m in members if (d := _date_from(m))), None)
        return _finish(path, kind, bands, meta, acquired)
    if name.endswith(RASTER_EXT):
        return _multiband(_gdal(path), band_order, path, meta, acquired or _date_from(path.name))
    raise SceneError("Upload a ZIP of band files or one GeoTIFF (.tif)")


def _multiband(
    gdal_path: str, band_order: list[str] | None, path: Path, meta: dict[str, Any], acquired: str | None
) -> SceneInfo:
    import rasterio

    try:
        ds = rasterio.open(gdal_path)
    except rasterio.errors.RasterioIOError as exc:
        raise SceneError(f"Cannot read the image: {exc}") from None
    with ds:
        res = float(abs(ds.res[0]))
        names = list(band_order or [])
        if not names:
            names = [band_from_name(d or "") or "" for d in ds.descriptions]
        if len(names) != ds.count or not all(n in BANDS or n == SCL for n in names):
            raise SceneError(
                f"The image has {ds.count} band(s) without recognisable names; give the band order when uploading, "
                "for example B02,B03,B04,B08"
            )
        if len(set(names)) != len(names):
            raise SceneError("Each band may appear only once in the band order")
        scale, off = ds.scales[0], ds.offsets[0]
        if scale and not math.isclose(scale, 1.0) and math.isclose(scale, 1 / QUANTIFICATION, rel_tol=1e-6):
            meta = {**meta, "boa_add_offset_dn": round(off * QUANTIFICATION)}
    bands = {n: BandRef(gdal_path, i + 1, res) for i, n in enumerate(names)}
    return _finish(path, "tiff", bands, meta, acquired)


def _finish(path: Path, kind: str, bands: dict[str, BandRef], meta: dict[str, Any], acquired: str | None) -> SceneInfo:
    import rasterio
    from rasterio.warp import transform_bounds

    ref = _reference(bands)
    with rasterio.open(ref.path) as ds:
        if ds.crs is None:
            raise SceneError("The image has no coordinate reference system, so fields cannot be located on it")
        lonlat = transform_bounds(ds.crs, "EPSG:4326", *ds.bounds, densify_pts=21)
        info = SceneInfo(
            path=str(path),
            kind=kind,
            bands=bands,
            crs=_crs_text(ds.crs),
            bounds_lonlat=tuple(float(v) for v in lonlat),  # type: ignore[arg-type]
            width=ds.width,
            height=ds.height,
            resolution_m=ref.resolution_m,
            dtype=str(ds.dtypes[ref.index - 1]),
            acquired=acquired,
            offset_dn=meta.get("boa_add_offset_dn"),
            meta={k: v for k, v in meta.items() if k not in ("bands",)},
        )
    if info.crs != "EPSG:4326" and info.resolution_m > 1000:
        raise SceneError("The pixels are larger than 1 km; this is not a field-scale image")
    return info


def _reference(bands: dict[str, BandRef]) -> BandRef:
    for b in ("B04", "B08", "B03", "B02"):
        if b in bands:
            return bands[b]
    refl = [r for k, r in bands.items() if k != SCL]
    if not refl:
        raise SceneError("The scene has only a scene classification layer; reflectance bands are needed")
    return min(refl, key=lambda r: r.resolution_m)


@dataclass
class Raster:
    """Reflectance (float32, NaN where there is no data) on one grid, with the scene classification if present."""

    bands: dict[str, np.ndarray]
    scl: np.ndarray | None
    transform: Any
    crs: Any
    shape: tuple[int, int]
    pixel_area_m2: np.ndarray | float
    offset_dn: float
    offset_note: str
    decimated: int

    def valid(self, mask_clouds: bool = True, buffer_px: int = 0) -> np.ndarray:
        """Usable pixels: data in every band and, with ``mask_clouds``, not masked by the scene classification;
        cloud and shadow are grown by ``buffer_px`` pixels when asked."""
        ok = np.ones(self.shape, dtype=bool)
        for a in self.bands.values():
            ok &= np.isfinite(a)
        if mask_clouds and self.scl is not None:
            ok &= ~np.isin(self.scl, list(SCL_MASKED))
            if buffer_px > 0:
                from scipy.ndimage import binary_dilation

                ok &= ~binary_dilation(np.isin(self.scl, list(SCL_CLOUD)), iterations=buffer_px)
        return ok


def _pixel_area(transform: Any, crs: Any, shape: tuple[int, int]) -> np.ndarray | float:
    if crs is not None and crs.is_projected:
        unit = crs.linear_units_factor[1] if hasattr(crs, "linear_units_factor") else 1.0
        return float(abs(transform.a * transform.e)) * unit * unit
    # geographic: degrees; area per row by latitude (spherical approximation, R = 6371 km)
    rows = np.arange(shape[0])
    lat = np.radians(transform.f + (rows + 0.5) * transform.e)
    dx = np.radians(abs(transform.a)) * 6371000.0 * np.cos(lat)
    dy = np.radians(abs(transform.e)) * 6371000.0
    return np.repeat((dx * dy)[:, None], shape[1], axis=1)


def read_scene(
    info: SceneInfo,
    bbox_lonlat: tuple[float, float, float, float] | None = None,
    bands: list[str] | None = None,
    offset: OffsetMode = "auto",
    max_pixels: int = 4_000_000,
) -> Raster:
    """Read ``bands`` (default: all) within ``bbox_lonlat`` onto the grid of the finest reflectance band."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import Affine
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window, from_bounds

    wanted = [b for b in (bands or list(info.bands)) if b in info.bands]
    if SCL in info.bands and SCL not in wanted:
        wanted.append(SCL)
    ref = _reference({b: info.bands[b] for b in wanted})
    with rasterio.open(ref.path) as ds:
        crs = ds.crs
        full = Window(0, 0, ds.width, ds.height)
        if bbox_lonlat is not None:
            nb = transform_bounds("EPSG:4326", crs, *bbox_lonlat, densify_pts=21)
            win = from_bounds(*nb, ds.transform).round_offsets(op="floor").round_lengths(op="ceil")
            try:
                win = win.intersection(full)
            except rasterio.errors.WindowError:
                raise SceneError("The farm is outside this scene") from None
        else:
            win = full
        if win.width < 1 or win.height < 1:
            raise SceneError("The farm is outside this scene")
        bounds = ds.window_bounds(win)
        factor = max(1, math.ceil(math.sqrt(win.width * win.height / max(max_pixels, 1))))
        shape = (max(1, int(win.height // factor)), max(1, int(win.width // factor)))
        transform = ds.window_transform(win) @ Affine.scale(win.width / shape[1], win.height / shape[0])
    dn: dict[str, np.ndarray] = {}
    scl = None
    for b in wanted:
        r = info.bands[b]
        with rasterio.open(r.path) as ds:
            if ds.crs != crs:
                raise SceneError(f"Band {b} is in a different coordinate system from the other bands")
            w = from_bounds(*bounds, ds.transform)
            data = ds.read(
                r.index,
                window=w,
                out_shape=shape,
                resampling=Resampling.nearest if b == SCL or ds.res[0] <= ref.resolution_m else Resampling.bilinear,
                boundless=True,
                fill_value=ds.nodata if ds.nodata is not None else 0,
            )
            nodata = ds.nodata if ds.nodata is not None else (0 if np.issubdtype(data.dtype, np.integer) else None)
        if b == SCL:
            scl = data.astype(np.uint8)
            continue
        arr = data.astype(np.float32)
        if nodata is not None:
            arr[data == nodata] = np.nan
        dn[b] = arr
    if not dn:
        raise SceneError("No reflectance band was read")
    is_float = np.issubdtype(np.dtype(info.dtype), np.floating)
    offset_dn, note = _decide_offset(info, dn, scl, offset, is_float)
    refl = {b: a if is_float else (a + offset_dn) / QUANTIFICATION for b, a in dn.items()}
    return Raster(
        bands=refl,
        scl=scl,
        transform=transform,
        crs=crs,
        shape=shape,
        pixel_area_m2=_pixel_area(transform, crs, shape),
        offset_dn=0.0 if is_float else offset_dn,
        offset_note=note,
        decimated=factor,
    )


def _decide_offset(
    info: SceneInfo, dn: dict[str, np.ndarray], scl: np.ndarray | None, mode: OffsetMode, is_float: bool
) -> tuple[float, str]:
    if is_float:
        return 0.0, "The image holds reflectance values already; no scaling applied."
    dark = dn.get("B04", next(iter(dn.values())))
    vals = dark[np.isfinite(dark)]
    if scl is not None:
        keep = ~np.isin(scl, list(SCL_MASKED)) & np.isfinite(dark)
        vals = dark[keep] if keep.any() else vals
    p05 = float(np.percentile(vals, 0.5)) if vals.size else math.nan
    if mode == "none":
        return 0.0, "No offset subtracted (chosen)."
    if mode == "minus_1000":
        return -1000.0, "1000 subtracted from the digital numbers (chosen)."
    if info.offset_dn is not None:
        off = float(info.offset_dn)
        note = f"Offset {off:+.0f} from the scene's metadata."
        if off == 0 and p05 >= 1000:
            note += f" Check: the darkest 0.5% of red pixels read {p05:.0f}, which looks like the +1000 offset."
        if off < 0 and p05 + off < -200:
            return 0.0, (
                f"The metadata gives offset {off:+.0f}, but with it the darkest 0.5% of red pixels would be "
                f"{(p05 + off) / 1e4:.3f} reflectance, which is physically impossible; the values look offset-free, "
                "so no offset was subtracted. Choose the offset explicitly if you know better."
            )
        return off, note
    after = (info.acquired or "") >= OFFSET_BASELINE_DATE
    if p05 >= 1000 and (after or not info.acquired):
        return -1000.0, (
            f"Offset not in the metadata. The darkest 0.5% of red pixels read {p05:.0f} (about {p05 / 1e4:.2f} "
            "reflectance), which points to the +1000 offset of processing baseline 04.00, so 1000 was subtracted. "
            "Choose the offset explicitly if you know it."
        )
    return 0.0, (
        "Offset not in the metadata; none subtracted because the darkest red pixels read "
        f"{p05:.0f}, which is plausible without one. Choose the offset explicitly if you know it."
    )
