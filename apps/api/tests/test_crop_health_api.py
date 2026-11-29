from __future__ import annotations

import io
import zipfile
from pathlib import Path

from conftest import wait_for_job
from fastapi.testclient import TestClient
from smartagri_core.vision.samples import leaves_zip


def _upload(client: TestClient, data: bytes, name: str = "leaves.zip", origin: str = "synthetic"):
    return client.post(
        "/api/image-datasets",
        files={"file": (name, data, "application/zip")},
        data={"origin": origin, "source_note": "Synthetic leaves (tests)"},
    )


def test_upload_browse_advice_train_save_and_diagnose(client: TestClient, tmp_path: Path) -> None:
    archive = leaves_zip(leaves_per_class=6, seed=2)
    r = _upload(client, archive)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["images"] == 60 and d["grouped"] and d["groups"] == 30 and len(d["classes"]) == 5
    ex = client.get(f"/api/image-datasets/{d['id']}/examples?per_class=2").json()
    assert len(ex) == 10 and ex[0]["thumbnail"].startswith("data:image/jpeg;base64,")

    bad = client.patch(f"/api/image-datasets/{d['id']}", json={"advice": {"rust": "x"}})
    assert bad.status_code == 422
    ok = client.patch(f"/api/image-datasets/{d['id']}", json={"advice": {"blight": "Advice written by an expert."}})
    assert ok.json()["advice"] == {"blight": "Advice written by an expert."}

    secret = tmp_path / "other.zip"
    secret.write_bytes(archive)
    params = {
        "image_dataset_id": d["id"],
        "models": ["majority", "logistic_regression"],
        "folds": 3,
        "repeats": 1,
        "images": {"path": str(secret), "origin": "real"},  # must be replaced by the server
    }
    r = client.post("/api/jobs", json={"plugin_id": "analysis:crop_health", "params": params})
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["params"]["images"]["path"] != str(secret)
    done = wait_for_job(client, job["id"], timeout=180)
    assert done["status"] == "succeeded", done
    assert done["data_origin"] == "synthetic"
    result = client.get(f"/api/jobs/{job['id']}/result").json()
    assert result["input"] == "images" and result["cv"]["grouped"] and result["images"]["count"] == 60
    assert client.get(f"/api/reports/{job['id']}/preview").status_code == 200

    v = client.post(
        "/api/ml/models", json={"job_id": job["id"], "model_key": "logistic_regression", "name": "Leaf model"}
    )
    assert v.status_code == 201, v.text
    m = v.json()
    assert m["input"] == "images" and m["image_dataset_id"] == d["id"] and m["dataset_available"]
    assert m["dataset_name"] == d["name"]

    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        photo = zf.read("blight/blight_001_1.jpg")
    files = [("files", ("leaf.jpg", photo, "image/jpeg")), ("files", ("notes.txt", b"not an image", "text/plain"))]
    out = client.post(f"/api/ml/models/{m['id']}/diagnose", files=files)
    assert out.status_code == 200, out.text
    res = out.json()["results"]
    assert res[0]["prediction"] in d["classes"] and 0 < res[0]["confidence"] <= 1
    assert res[0]["leaf_found"] and "advice" in res[0] and res[0]["thumbnail"].startswith("data:image/jpeg")
    fams = res[0]["explanation"]["families"]
    assert len(fams) == 4 and res[0]["overlay"].startswith("data:image/jpeg")
    total = res[0]["explanation"]["base"] + sum(f["contribution"] for f in fams)
    assert abs(total - res[0]["confidence"]) < 1e-6  # family contributions add up to the probability
    if res[0]["prediction"] == "blight":
        assert res[0]["advice_source"] == "collection"
    assert "error" in res[1]
    # Image models refuse table predictions, and table predictions refuse image models.
    assert client.post(f"/api/ml/models/{m['id']}/predict", json={"rows": [{"a": 1}]}).status_code == 422
    assert client.delete(f"/api/image-datasets/{d['id']}").status_code == 204
    assert client.get(f"/api/ml/models/{m['id']}").json()["dataset_available"] is False


def test_bad_archives_are_rejected(client: TestClient) -> None:
    assert _upload(client, b"not a zip").status_code == 422
    assert _upload(client, b"x", name="photos.rar").status_code == 422
    one_class = io.BytesIO()
    with zipfile.ZipFile(one_class, "w") as zf, zipfile.ZipFile(io.BytesIO(leaves_zip(leaves_per_class=2))) as src:
        for n in src.namelist():
            if n.startswith("healthy/"):
                zf.writestr(n, src.read(n))
    r = _upload(client, one_class.getvalue())
    assert r.status_code == 422 and "two classes" in r.text
    assert client.get("/api/image-datasets").json() == []
    r = client.post("/api/jobs", json={"plugin_id": "analysis:crop_health", "params": {}})
    assert r.status_code == 422
