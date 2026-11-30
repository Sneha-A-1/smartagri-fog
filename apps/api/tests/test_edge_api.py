from __future__ import annotations

from pathlib import Path

from conftest import wait_for_job
from fastapi.testclient import TestClient

SAMPLES = Path(__file__).resolve().parents[3] / "docs" / "data" / "samples"
SMALL = {"folds": 3, "repeats": 1, "rounds": 2, "calls": 10, "batch": 16}


def test_edge_profile_jobs(client: TestClient) -> None:
    csv = (SAMPLES / "synthetic-crop-suitability.csv").read_bytes()
    d = client.post("/api/datasets", files={"file": ("crop.csv", csv, "text/csv")}, data={"origin": "synthetic"}).json()
    params = {
        **SMALL,
        "dataset_id": d["id"],
        "target": "crop",
        "features": ["nitrogen_kg_ha", "rainfall_mm", "ph"],
        "models": ["logistic_regression"],
        "source": {"path": "/etc/passwd"},  # replaced by the server
        "device": {"name": "gateway", "latency_ms": 50},
    }
    job = client.post("/api/jobs", json={"plugin_id": "analysis:edge_profile", "params": params})
    assert job.status_code == 201, job.text
    done = wait_for_job(client, job.json()["id"], timeout=180)
    assert done["status"] == "succeeded", done
    r = client.get(f"/api/jobs/{done['id']}/result").json()
    assert r["kind"] == "analysis.edge_profile" and r["data_origin"] == "synthetic"
    assert [v["key"] for v in r["models"][0]["versions"]][:2] == ["full", "weights_float64"]
    assert r["models"][0]["versions"][0]["device"]["fits"] is not None
    assert "/etc/passwd" not in str(r["params"])

    zipped = (SAMPLES / "synthetic-leaves.zip").read_bytes()
    col = client.post(
        "/api/image-datasets", files={"file": ("leaves.zip", zipped, "application/zip")}, data={"origin": "synthetic"}
    ).json()
    job2 = client.post(
        "/api/jobs",
        json={
            "plugin_id": "analysis:edge_profile_images",
            "params": {
                **SMALL,
                "image_dataset_id": col["id"],
                "models": ["logistic_regression"],
                "photos": 5,
                "compress": False,
            },
        },
    )
    assert job2.status_code == 201, job2.text
    done2 = wait_for_job(client, job2.json()["id"], timeout=240)
    assert done2["status"] == "succeeded", done2
    r2 = client.get(f"/api/jobs/{done2['id']}/result").json()
    assert r2["pipeline"]["photos"] == 5 and r2["n_inputs"] == 58

    bad = client.post(
        "/api/jobs", json={"plugin_id": "analysis:edge_profile", "params": {**params, "device": {"slowdown": 3}}}
    )
    assert bad.status_code == 422 and "assumed" in bad.text
