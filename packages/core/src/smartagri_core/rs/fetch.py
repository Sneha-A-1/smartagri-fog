"""Find and download small Sentinel-2 Level-2A crops from Earth Search (Element 84, AWS Open Data).

Only the window around a farm is read from each band (cloud-optimised GeoTIFFs support partial reads), so a
farm-sized scene is a few hundred kilobytes rather than a 1 GB tile. Data: Copernicus Sentinel-2, free and open
under the Copernicus licence; outputs must say "Contains modified Copernicus Sentinel data [year]".
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from smartagri_core.rs.bands import EARTH_SEARCH_ASSETS, SCL, SCL_CLOUD, SCL_MASKED

STAC_URL = "https://earth-search.aws.element84.com/v1"
COLLECTION = "sentinel-2-l2a"
DEFAULT_BANDS = ("B02", "B03", "B04", "B08", "B11", SCL)
MAX_AREA_KM2 = 100.0
LICENCE = "Contains modified Copernicus Sentinel data {year}, accessed through Earth Search (Element 84) on AWS."


class FetchError(RuntimeError):
    """A search or download that could not be completed, with a message for the user."""


def ca_bundle() -> str | None:
    for var in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        if os.environ.get(var) and Path(os.environ[var]).is_file():
            return os.environ[var]
    try:
        import certifi

        return certifi.where()
    except ImportError:  # pragma: no cover - certifi comes with rasterio
        return None


@contextmanager
def gdal_http_env():
    import rasterio

    opts: dict[str, Any] = {
        "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
        "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
        "GDAL_HTTP_MAX_RETRY": 3,
        "GDAL_HTTP_RETRY_DELAY": 1,
        "GDAL_HTTP_TIMEOUT": 60,
    }
    if bundle := ca_bundle():
        opts["GDAL_CURL_CA_BUNDLE"] = bundle
    with rasterio.Env(**opts):
        yield


def bbox_area_km2(bbox: tuple[float, float, float, float]) -> float:
    w, s, e, n = bbox
    lat = math.radians((s + n) / 2)
    return abs(e - w) * 111.32 * math.cos(lat) * abs(n - s) * 110.57


def check_bbox(bbox: tuple[float, float, float, float]) -> None:
    w, s, e, n = bbox
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise FetchError("The area must be west < east and south < north, in degrees")
    if bbox_area_km2(bbox) > MAX_AREA_KM2:
        raise FetchError(f"The area is larger than {MAX_AREA_KM2:.0f} km²; choose a farm or a smaller area")


def _post(url: str, body: dict[str, Any], timeout: float = 60) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/geo+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - fixed https URL
            return json.load(r)
    except urllib.error.HTTPError as exc:
        raise FetchError(f"Earth Search answered {exc.code}; try again later") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchError(f"Could not reach Earth Search ({exc}); check the internet connection") from None


def _inside(lonlat: list[list[float]], x: float, y: float) -> bool:
    from matplotlib.path import Path as MplPath

    return bool(MplPath(np.asarray(lonlat)).contains_point((x, y)))


def _covers(geometry: dict[str, Any], bbox: tuple[float, float, float, float]) -> bool:
    """Whether the item's data footprint contains all four corners of the area."""
    w, s, e, n = bbox
    polys = geometry["coordinates"] if geometry["type"] == "Polygon" else [p[0] for p in geometry["coordinates"]]
    rings = [polys[0]] if geometry["type"] == "Polygon" else polys
    return all(any(_inside(r, x, y) for r in rings) for x, y in ((w, s), (w, n), (e, s), (e, n)))


@dataclass
class Item:
    id: str
    datetime: str
    tile_cloud_pct: float
    platform: str
    processing_baseline: str
    offset_dn: float
    covers: bool
    assets: dict[str, str]

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "date": self.datetime[:10],
            "datetime": self.datetime,
            "tile_cloud_pct": round(self.tile_cloud_pct, 2),
            "platform": self.platform,
            "processing_baseline": self.processing_baseline,
            "covers_area": self.covers,
        }


def _item(f: dict[str, Any], bbox: tuple[float, float, float, float]) -> Item:
    p = f["properties"]
    # Processing baseline 04.00 and later adds 1000 to the digital numbers. Earth Search removes it from the pixel
    # values when ``earthsearch:boa_offset_applied`` is true (checked on real items: the darkest red pixels then
    # read about 0.02 reflectance without any offset), even though raster:bands still lists offset -0.1.
    baseline = str(p.get("s2:processing_baseline", "0"))
    try:
        new_format = float(baseline) >= 4.0
    except ValueError:
        new_format = p["datetime"][:10] >= "2022-01-25"
    offset_dn = -1000.0 if new_format and not p.get("earthsearch:boa_offset_applied", False) else 0.0
    return Item(
        id=f["id"],
        datetime=p["datetime"],
        tile_cloud_pct=float(p.get("eo:cloud_cover", math.nan)),
        platform=str(p.get("platform", "")),
        processing_baseline=str(p.get("s2:processing_baseline", "")),
        offset_dn=offset_dn,
        covers=_covers(f["geometry"], bbox),
        assets={band: f["assets"][a]["href"] for band, a in EARTH_SEARCH_ASSETS.items() if a in f["assets"]},
    )


def search(
    bbox: tuple[float, float, float, float],
    start: str,
    end: str,
    max_cloud_pct: float = 20.0,
    limit: int = 100,
    url: str = STAC_URL,
) -> list[Item]:
    """Sentinel-2 L2A items over ``bbox`` between ``start`` and ``end`` (YYYY-MM-DD), one per day.

    Where several items cover the same day (two tiles, or a re-processed item) the one whose footprint contains
    the whole area is kept, then the newest processing.
    """
    check_bbox(bbox)
    body = {
        "collections": [COLLECTION],
        "bbox": list(bbox),
        "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
        "limit": max(1, min(limit, 200)),
        "query": {"eo:cloud_cover": {"lte": max_cloud_pct}},
        "sortby": [{"field": "properties.datetime", "direction": "asc"}],
    }
    data = _post(f"{url}/search", body)
    by_day: dict[str, Item] = {}
    for f in data.get("features", []):
        it = _item(f, bbox)
        day = it.datetime[:10]
        cur = by_day.get(day)
        if cur is None or (it.covers, it.id) > (cur.covers, cur.id):
            by_day[day] = it
    return [by_day[d] for d in sorted(by_day)]


def get_item(item_id: str, bbox: tuple[float, float, float, float], url: str = STAC_URL) -> Item:
    req = urllib.request.Request(
        f"{url}/collections/{COLLECTION}/items/{item_id}", headers={"Accept": "application/geo+json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 - fixed https URL
            return _item(json.load(r), bbox)
    except urllib.error.HTTPError as exc:
        raise FetchError(f"Item {item_id}: Earth Search answered {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchError(f"Could not reach Earth Search ({exc})") from None


def download(
    item: Item,
    bbox: tuple[float, float, float, float],
    out_zip: Path,
    bands: tuple[str, ...] = DEFAULT_BANDS,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Read the area from each band of ``item`` and write a scene ZIP (one GeoTIFF per band plus scene.json)."""
    import rasterio
    from rasterio.warp import transform_bounds
    from rasterio.windows import from_bounds

    check_bbox(bbox)
    missing = [b for b in bands if b not in item.assets]
    if missing:
        raise FetchError(f"Item {item.id} has no {', '.join(missing)}")
    out_zip = Path(out_zip)
    native_bounds = None
    scl = None
    with tempfile.TemporaryDirectory() as tmp, gdal_http_env():
        files = []
        for i, band in enumerate(bands):
            if progress:
                progress(f"{item.datetime[:10]}: band {band} ({i + 1} of {len(bands)})")
            try:
                with rasterio.open(f"/vsicurl/{item.assets[band]}") as ds:
                    if native_bounds is None:
                        native_bounds = transform_bounds("EPSG:4326", ds.crs, *bbox, densify_pts=21)
                    win = from_bounds(*native_bounds, ds.transform)
                    win = win.round_offsets(op="floor").round_lengths(op="ceil")
                    win = win.intersection(rasterio.windows.Window(0, 0, ds.width, ds.height))
                    data = ds.read(1, window=win)
                    profile = {
                        "driver": "GTiff",
                        "width": data.shape[1],
                        "height": data.shape[0],
                        "count": 1,
                        "dtype": data.dtype,
                        "crs": ds.crs,
                        "transform": ds.window_transform(win),
                        "nodata": 0,
                        "compress": "deflate",
                        "predictor": 2,
                    }
            except rasterio.errors.RasterioIOError as exc:
                raise FetchError(f"Could not read {band} of {item.id}: {exc}") from None
            except rasterio.errors.WindowError:
                raise FetchError(f"The area is outside item {item.id}") from None
            target = Path(tmp) / f"{band}.tif"
            with rasterio.open(target, "w", **profile) as dst:
                dst.write(data, 1)
                dst.set_band_description(1, band)
            files.append(target)
            if band == SCL:
                scl = data
        meta: dict[str, Any] = {
            "source": "earth-search",
            "stac_url": STAC_URL,
            "item_id": item.id,
            "datetime": item.datetime,
            "date": item.datetime[:10],
            "platform": item.platform,
            "processing_baseline": item.processing_baseline,
            "tile_cloud_pct": item.tile_cloud_pct,
            "boa_add_offset_dn": item.offset_dn,
            "quantification": 10000,
            "bbox_lonlat": list(bbox),
            "bands": list(bands),
            "licence": LICENCE.format(year=item.datetime[:4]),
        }
        if scl is not None:
            valid = scl > 0
            meta["area_cloud_pct"] = round(
                100 * float(np.isin(scl, list(SCL_CLOUD)).sum()) / max(int(valid.sum()), 1), 2
            )
            meta["area_masked_pct"] = round(100 * float(np.isin(scl, list(SCL_MASKED)).mean()), 2)
        (Path(tmp) / "scene.json").write_text(json.dumps(meta, indent=2))
        out_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_STORED) as zf:  # GeoTIFFs are already compressed
            for f in [*files, Path(tmp) / "scene.json"]:
                zf.write(f, f.name)
    return meta
