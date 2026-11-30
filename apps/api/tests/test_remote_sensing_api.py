from __future__ import annotations

import io
import zipfile

import pytest
from conftest import wait_for_job
from fastapi.testclient import TestClient
from smartagri_api.routers.remote_sensing import SAMPLE_DIR


@pytest.mark.skipif(not SAMPLE_DIR.is_dir(), reason="sample scenes not present")
def test_sample_preview_analysis_and_cleanup(client: TestClient) -> None:
    r = client.post("/api/satellite-scenes/sample")
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["created"] and len(s["scenes"]) == 7
    first = s["scenes"][0]
    assert first["acquired_on"] == "2023-11-15" and first["origin"] == "real"
    assert {"B04", "B08", "SCL"} <= set(first["bands"]) and first["crs"] == "EPSG:32643"
    assert "Copernicus Sentinel data" in first["source_note"]
    again = client.post("/api/satellite-scenes/sample").json()  # loading twice adds nothing
    assert not again["created"] and len(again["scenes"]) == 7

    farm_scenes = client.get(f"/api/satellite-scenes?farm_id={s['farm_id']}").json()
    assert len(farm_scenes) == 7
    pv = client.get(f"/api/satellite-scenes/{first['id']}/preview").json()
    assert pv["image"].startswith("data:image/jpeg;base64,") and len(pv["outlines"]) == 5

    ids = [x["id"] for x in s["scenes"]]
    # a client cannot point the job at its own files: paths are always filled in by the server
    params = {"scene_ids": ids, "farm_id": s["farm_id"], "zones": 3, "scenes": [{"path": "/etc/passwd"}]}
    job = client.post("/api/jobs", json={"plugin_id": "analysis:remote_sensing", "params": params})
    assert job.status_code == 201, job.text
    done = wait_for_job(client, job.json()["id"], timeout=180)
    assert done["status"] == "succeeded", done
    res = client.get(f"/api/jobs/{done['id']}/result").json()
    assert res["kind"] == "analysis.remote_sensing" and res["data_origin"] == "real"
    assert len(res["scenes"]) == 7 and len(res["fields"]) == 5
    assert all("/etc/passwd" not in str(x) for x in res["provenance"]["scenes"])

    upd = client.patch(f"/api/satellite-scenes/{first['id']}", json={"name": "Sowing time"})
    assert upd.status_code == 200 and upd.json()["name"] == "Sowing time"
    assert client.delete(f"/api/satellite-scenes/{first['id']}").status_code == 204
    assert client.get(f"/api/satellite-scenes/{first['id']}").status_code == 404


def test_upload_and_errors(client: TestClient) -> None:
    src = sorted(SAMPLE_DIR.glob("S2_*.zip"))[0]
    up = client.post(
        "/api/satellite-scenes",
        files={"file": ("my_scene.zip", src.read_bytes(), "application/zip")},
        data={"origin": "real", "source_note": "Copernicus Browser download"},
    )
    assert up.status_code == 201, up.text
    assert up.json()["acquired_on"] == "2023-11-15" and up.json()["kind"] == "zip"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("notes.txt", "no rasters")
    bad = client.post("/api/satellite-scenes", files={"file": ("x.zip", buf.getvalue(), "application/zip")})
    assert bad.status_code == 422 and "GeoTIFF" in bad.json()["detail"]
    wrong = client.post("/api/satellite-scenes", files={"file": ("x.png", b"\x89PNG", "image/png")})
    assert wrong.status_code == 422

    none = client.post("/api/jobs", json={"plugin_id": "analysis:remote_sensing", "params": {}})
    assert none.status_code == 422
