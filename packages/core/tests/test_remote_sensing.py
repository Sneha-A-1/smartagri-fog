"""Phase 7d: Sentinel-2 scenes, indices, field statistics, zones; synthetic scenes with known answers + real sample."""

from __future__ import annotations

import glob
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform as warp
from sklearn.metrics import adjusted_rand_score
from smartagri_core import get_registry
from smartagri_core.rs.bands import band_from_name
from smartagri_core.rs.fetch import _item
from smartagri_core.rs.fields import FieldShape, crop_stage, field_mask
from smartagri_core.rs.indices import compute
from smartagri_core.rs.scene import SceneError, inspect_scene, read_scene

SAMPLE = Path(__file__).resolve().parents[3] / "docs" / "data" / "samples" / "sentinel2-punjab"
CRS = "EPSG:32643"
X0, Y0, RES, N = 500_000.0, 3_350_000.0, 10.0, 120  # 1.2 km square, UTM 43N (Punjab)
RED = 0.05


def _lonlat(x: float, y: float) -> list[float]:
    lon, lat = warp(CRS, "EPSG:4326", [x], [y])
    return [lon[0], lat[0]]


def _box(c0: int, r0: int, c1: int, r1: int) -> list[list[float]]:
    """Field polygon over pixel columns c0..c1 and rows r0..r1 (edges on pixel boundaries)."""
    xa, xb = X0 + c0 * RES, X0 + c1 * RES
    ya, yb = Y0 - r0 * RES, Y0 - r1 * RES
    return [_lonlat(xa, ya), _lonlat(xb, ya), _lonlat(xb, yb), _lonlat(xa, yb)]


FIELD_A = FieldShape(id="a", name="A", boundary=_box(10, 10, 60, 60), crop="wheat", sowing_date="2023-11-10")
FIELD_B = FieldShape(id="b", name="B", boundary=_box(70, 10, 110, 100), crop="wheat", sowing_date="2023-11-10")


def _truth() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    ndvi = np.full((N, N), 0.15, dtype=np.float32)  # bare soil around
    ndvi[10:60, 10:60] = 0.8
    ndvi[10:30, 10:30] = 0.4  # stressed corner of A: 400 of 2500 pixels
    ndvi[10:100, 70:110] = 0.3
    cloud = np.zeros((N, N), dtype=bool)
    cloud[60:100, 70:110] = True  # lower part of B: 1600 of 3600 pixels
    stress = np.zeros((N, N), dtype=bool)
    stress[10:30, 10:30] = True
    return ndvi, cloud, stress


def _write_scene(
    out: Path,
    seed: int = 0,
    offset_dn: int = 0,
    metadata: dict | None = None,
    scl: bool = True,
    date: str = "2024-02-16",
) -> Path:
    rng = np.random.default_rng(seed)
    ndvi, cloud, _ = _truth()
    noise = rng.normal(0, 0.003, (N, N)).astype(np.float32)
    red = np.full((N, N), RED, dtype=np.float32)
    nir = red * (1 + ndvi) / (1 - ndvi) + noise
    refl = {"B02": red * 0.8, "B03": red * 1.4, "B04": red, "B08": nir, "B11": nir * 0.6}
    for b in refl:
        refl[b] = np.where(cloud, 0.6, refl[b])  # bright cloud
    tmp = out.parent / f"_{out.stem}"
    tmp.mkdir(parents=True, exist_ok=True)
    tf = from_origin(X0, Y0, RES, RES)
    files = []
    for b, a in refl.items():
        dn = np.clip(np.round(a * 10000) + offset_dn, 1, 65535).astype(np.uint16)
        p = tmp / f"T43REP_{date.replace('-', '')}_{b}_10m.tif"
        with rasterio.open(
            p, "w", driver="GTiff", width=N, height=N, count=1, dtype="uint16", crs=CRS, transform=tf, nodata=0
        ) as d:
            d.write(dn, 1)
        files.append(p)
    if scl:
        s = np.where(cloud, 9, 4).astype(np.uint8)[::2, ::2]  # 20 m
        p = tmp / f"T43REP_{date.replace('-', '')}_SCL_20m.tif"
        with rasterio.open(
            p,
            "w",
            driver="GTiff",
            width=N // 2,
            height=N // 2,
            count=1,
            dtype="uint8",
            crs=CRS,
            transform=from_origin(X0, Y0, 20, 20),
            nodata=0,
        ) as d:
            d.write(s, 1)
        files.append(p)
    with zipfile.ZipFile(out, "w") as zf:
        for f in files:
            zf.write(f, f.name)
        if metadata is not None:
            zf.writestr("scene.json", json.dumps({"date": date, **metadata}))
    return out


def _run(scenes: list[dict], fields: list[FieldShape], **kw) -> dict:
    p = {"scenes": scenes, "fields": [f.model_dump() for f in fields], **kw}
    return get_registry().create("analysis:remote_sensing", p).run()


def test_band_names() -> None:
    assert band_from_name("T43REP_20240216T053911_B04_10m.jp2") == "B04"
    assert band_from_name("2024-02-16-00_00_2024-02-16-23_59_Sentinel-2_L2A_B8A_(Raw).tiff") == "B8A"
    assert band_from_name("S2/SCL_20m.tif") == "SCL"
    assert band_from_name("nir.tif") == "B08"
    assert band_from_name("B1.tif") is None
    assert band_from_name("preview.png") is None


def test_indices_formulas() -> None:
    r = {"B04": np.array([0.05, 0.0]), "B08": np.array([0.45, 0.0]), "B02": np.array([0.04, 0.0])}
    assert compute("ndvi", r)[0] == pytest.approx(0.8)
    assert np.isnan(compute("ndvi", r)[1])  # 0 / 0 is no data, not 0
    assert compute("evi", r)[0] == pytest.approx(2.5 * 0.4 / (0.45 + 0.3 - 0.3 + 1))
    assert compute("savi", r)[0] == pytest.approx(1.5 * 0.4 / 1.0)


def test_field_statistics_zones_and_clouds(tmp_path: Path) -> None:
    z = _write_scene(tmp_path / "s.zip", metadata={"boa_add_offset_dn": 0})
    r = _run([{"name": "s", "path": str(z)}], [FIELD_A, FIELD_B], zones=2, indices=["ndvi"])
    a, b = r["fields"]
    sa, sb = a["per_scene"][0]["indices"]["ndvi"], b["per_scene"][0]["indices"]["ndvi"]
    assert sa["pixels"] == 2500 and sa["valid_pixels"] == 2500
    assert sa["area_ha"] == pytest.approx(25.0)
    assert sa["median"] == pytest.approx(0.8, abs=0.01)
    assert sa["mean"] == pytest.approx((2100 * 0.8 + 400 * 0.4) / 2500, abs=0.01)
    # clouds over the lower part of B are left out: statistics come from the clear 2000 pixels
    assert sb["valid_pixels"] == 2000 and sb["valid_share"] == pytest.approx(2000 / 3600, abs=1e-3)
    assert sb["median"] == pytest.approx(0.3, abs=0.01)
    assert r["scenes"][0]["cloud_share"] == pytest.approx(1600 / 6100, abs=1e-3)
    # the stressed corner is recovered as the low zone
    zs = a["zones"]
    assert zs["zones"][0]["mean"] == pytest.approx(0.4, abs=0.01) and zs["zones"][0]["pixels"] == 400
    assert zs["variance_explained"] > 0.99 and zs["coherence"] > 0.95


def test_zones_match_ground_truth_map(tmp_path: Path) -> None:
    from smartagri_core.rs.fields import zones

    info = inspect_scene(_write_scene(tmp_path / "s.zip", metadata={"boa_add_offset_dn": 0}))
    ras = read_scene(info)
    nd = compute("ndvi", ras.bands)
    m = field_mask(FIELD_A, ras.transform, ras.crs, ras.shape)
    z = zones(nd, m, ras.valid(), ras.pixel_area_m2, 2, seed=1)
    _, _, stress = _truth()
    assert adjusted_rand_score(stress[m], z["map"][m] == 0) == pytest.approx(1.0)


def test_no_cloud_mask_biases_the_cloudy_field(tmp_path: Path) -> None:
    z = _write_scene(tmp_path / "s.zip", metadata={"boa_add_offset_dn": 0})
    r = _run([{"name": "s", "path": str(z)}], [FIELD_B], zones=0, indices=["ndvi"], mask_clouds=False)
    sb = r["fields"][0]["per_scene"][0]["indices"]["ndvi"]
    assert sb["valid_pixels"] == 3600 and sb["mean"] < 0.25  # bright cloud has NDVI near 0


def test_offset_from_metadata_and_from_the_data(tmp_path: Path) -> None:
    ok = _write_scene(tmp_path / "meta.zip", offset_dn=1000, metadata={"boa_add_offset_dn": -1000})
    guess = _write_scene(tmp_path / "guess.zip", offset_dn=1000, metadata=None, date="2023-12-18")
    wrong = _write_scene(tmp_path / "wrong.zip", offset_dn=0, metadata={"boa_add_offset_dn": -1000})
    for z in (ok, guess, wrong):
        r = _run([{"name": z.name, "path": str(z)}], [FIELD_A], zones=0, indices=["ndvi"])
        s = r["scenes"][0]
        assert r["fields"][0]["per_scene"][0]["indices"]["ndvi"]["median"] == pytest.approx(0.8, abs=0.01), s[
            "offset_note"
        ]
    assert "darkest" in _run([{"name": "g", "path": str(guess)}], [FIELD_A], zones=0)["scenes"][0]["offset_note"]
    note = _run([{"name": "w", "path": str(wrong)}], [FIELD_A], zones=0)["scenes"][0]["offset_note"]
    assert "physically impossible" in note
    forced = _run([{"name": "f", "path": str(ok)}], [FIELD_A], zones=0, offset="none", indices=["ndvi"])
    assert forced["fields"][0]["per_scene"][0]["indices"]["ndvi"]["median"] == pytest.approx(
        4000 / 7000, abs=0.01
    )  # 0.57, not 0.8: the offset matters


def test_safe_layout_and_multiband(tmp_path: Path) -> None:
    src = _write_scene(tmp_path / "s.zip", offset_dn=1000, metadata=None)
    safe = tmp_path / "S2A_MSIL2A_20240216T053911_N0510_R005_T43REP_20240216T090000.zip"
    root = "S2A_MSIL2A_20240216T053911_N0510_R005_T43REP_20240216T090000.SAFE"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(safe, "w") as zout:
        for n in zin.namelist():
            band = band_from_name(n)
            res = "R20m" if band == "SCL" else "R10m"
            zout.writestr(f"{root}/GRANULE/L2A_T43REP/IMG_DATA/{res}/{n.replace('.tif', '.jp2')}", zin.read(n))
            if band == "B04":  # a coarser copy that must not be chosen
                with rasterio.open(f"/vsizip/{src}/{n}") as d:
                    small = d.read(1)[::2, ::2]
                    prof = {**d.profile, "width": N // 2, "height": N // 2, "transform": from_origin(X0, Y0, 20, 20)}
                p = tmp_path / "b04_20.tif"
                with rasterio.open(p, "w", **prof) as d:
                    d.write(small, 1)
                zout.write(p, f"{root}/GRANULE/L2A_T43REP/IMG_DATA/R20m/T43REP_20240216_B04_20m.jp2")
        zout.writestr(
            f"{root}/MTD_MSIL2A.xml",
            "<x><PRODUCT_START_TIME>2024-02-16T05:39:11Z</PRODUCT_START_TIME>"
            '<BOA_ADD_OFFSET band_id="0">-1000</BOA_ADD_OFFSET><PROCESSING_BASELINE>05.10</PROCESSING_BASELINE></x>',
        )
    info = inspect_scene(safe)
    assert info.kind == "safe" and info.acquired == "2024-02-16" and info.offset_dn == -1000
    assert info.bands["B04"].resolution_m == 10 and "R10m" in info.bands["B04"].path
    r = _run([{"name": "safe", "path": str(safe)}], [FIELD_A], zones=0, indices=["ndvi"])
    assert r["fields"][0]["per_scene"][0]["indices"]["ndvi"]["median"] == pytest.approx(0.8, abs=0.01)

    # one multi-band GeoTIFF: needs band names, from descriptions or the band order
    mb = tmp_path / "multi.tif"
    arrays = []
    for b in ("B02", "B03", "B04", "B08"):
        with rasterio.open(next(info.bands[b].path for _ in [0])) as d:
            arrays.append(d.read(1))
            prof = d.profile
    with rasterio.open(mb, "w", **{**prof, "driver": "GTiff", "count": 4}) as d:
        for i, a in enumerate(arrays, 1):
            d.write(a, i)
    with pytest.raises(SceneError, match="band order"):
        inspect_scene(mb)
    info2 = inspect_scene(mb, band_order=["B02", "B03", "B04", "B08"], acquired="2024-02-16")
    r2 = _run(
        [{"name": "mb", "path": str(mb), "band_order": ["B02", "B03", "B04", "B08"], "acquired": "2024-02-16"}],
        [FIELD_A],
        zones=0,
        indices=["ndvi"],
        offset="minus_1000",
    )
    assert info2.kind == "tiff" and r2["fields"][0]["per_scene"][0]["indices"]["ndvi"]["median"] == pytest.approx(
        0.8, abs=0.01
    )


def test_errors(tmp_path: Path) -> None:
    bad = tmp_path / "x.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("readme.txt", "hello")
    with pytest.raises(SceneError, match="no GeoTIFF"):
        inspect_scene(bad)
    z = _write_scene(tmp_path / "s.zip", metadata={})
    far = FieldShape(id="f", name="far", boundary=[[10.0, 50.0], [10.01, 50.0], [10.01, 50.01], [10.0, 50.01]])
    with pytest.raises(ValueError, match="outside"):
        _run([{"name": "s", "path": str(z)}], [far], zones=0)


def test_deterministic(tmp_path: Path) -> None:
    z1 = _write_scene(tmp_path / "a.zip", metadata={"boa_add_offset_dn": 0}, date="2024-01-27")
    z2 = _write_scene(tmp_path / "b.zip", seed=1, metadata={"boa_add_offset_dn": 0}, date="2024-02-16")
    sc = [{"name": "a", "path": str(z1)}, {"name": "b", "path": str(z2)}]
    r1, r2 = (_run(sc, [FIELD_A, FIELD_B], zones=3, seed=7) for _ in range(2))
    r1.pop("runtime_s"), r2.pop("runtime_s")
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    st = r1["fields"][0]["stability"]  # same zones on both dates despite different noise
    assert st["median_zone_agreement"] > 0.95 and st["median_pearson_r"] > 0.95


def test_crop_stage() -> None:
    f = FieldShape(id="x", name="x", boundary=FIELD_A.boundary, crop="wheat", sowing_date="2023-11-10")
    assert crop_stage(f, "2023-11-20") == {"day": 10, "stage": "initial"}
    assert crop_stage(f, "2024-01-27")["stage"] == "mid-season"  # day 78; wheat stages 20/25/50/30
    assert crop_stage(f, "2023-11-01")["stage"] == "before sowing"
    assert crop_stage(f.model_copy(update={"sowing_date": None}), "2024-01-27") is None


def test_earth_search_offset_flag() -> None:
    feat = {
        "id": "S2A_43REP_20240216_0_L2A",
        "geometry": {"type": "Polygon", "coordinates": [[[75, 30], [77, 30], [77, 31], [75, 31], [75, 30]]]},
        "properties": {
            "datetime": "2024-02-16T05:39:11Z",
            "eo:cloud_cover": 0.1,
            "s2:processing_baseline": "05.10",
            "earthsearch:boa_offset_applied": True,
        },
        "assets": {"red": {"href": "r.tif", "raster:bands": [{"offset": -0.1, "scale": 0.0001}]}},
    }
    bbox = (75.9, 30.2, 76.0, 30.3)
    assert _item(feat, bbox).offset_dn == 0.0 and _item(feat, bbox).covers
    feat["properties"]["earthsearch:boa_offset_applied"] = False
    assert _item(feat, bbox).offset_dn == -1000.0
    feat["properties"]["s2:processing_baseline"] = "03.01"
    assert _item(feat, bbox).offset_dn == 0.0
    assert not _item(feat, (74.0, 30.2, 74.1, 30.3)).covers


@pytest.mark.skipif(not SAMPLE.is_dir(), reason="sample scenes not present")
def test_real_punjab_sample() -> None:
    doc = json.loads((SAMPLE / "blocks.json").read_text())
    scenes = [{"name": Path(p).name, "path": p} for p in sorted(glob.glob(str(SAMPLE / "*.zip")))]
    r = get_registry().create("analysis:remote_sensing", {"scenes": scenes, "fields": doc["fields"], "zones": 3}).run()
    assert r["data_origin"] == "real" and len(r["scenes"]) == 7
    by_date = {s["date"]: s for s in r["scenes"]}
    assert all(s["offset_dn"] == 0 for s in r["scenes"])  # Earth Search pixels already have the offset removed
    assert by_date["2024-03-02"]["cloud_share"] > 0.3  # the partly cloudy date
    a = r["fields"][0]
    series = {p["date"]: p["ndvi"] for p in a["series"]}
    assert series["2023-11-15"] < 0.3 < 0.8 < series["2024-02-16"]  # bare at sowing, dense canopy in February
    assert series["2024-04-08"] < 0.5  # ripening
    assert r["scenes"][a["zone_scene"]]["date"] == "2024-02-16"  # zones from the peak-canopy clear date
    assert r["licences"] and "Copernicus Sentinel data" in r["licences"][0]
    from smartagri_core.reports import build_report, export

    rep = build_report(r)
    assert [t.key for t in rep.tables] == ["scenes", "series", "zones"] and rep.figures
    assert export(r, "pdf", "analysis:remote_sensing", {})[0][:4] == b"%PDF"
