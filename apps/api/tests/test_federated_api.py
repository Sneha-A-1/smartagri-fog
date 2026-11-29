from __future__ import annotations

from conftest import wait_for_job
from fastapi.testclient import TestClient
from smartagri_core.ml.samples import COLUMNS, crop_suitability


def test_federated_job_on_a_registered_dataset(client: TestClient) -> None:
    lines = [",".join(COLUMNS)] + [",".join(str(v) for v in row) for row in crop_suitability(300, seed=5)]
    up = client.post(
        "/api/datasets",
        files={"file": ("crops.csv", ("\n".join(lines) + "\n").encode(), "text/csv")},
        data={"origin": "synthetic"},
    )
    assert up.status_code == 201, up.text
    params = {
        "dataset_id": up.json()["id"],
        "target": "crop",
        "features": ["nitrogen_kg_ha", "phosphorus_kg_ha", "potassium_kg_ha", "ph", "rainfall_mm", "humidity_pct"],
        "partition": "column",
        "partition_column": "field",
        "strategies": ["centralised", "fedavg", "hierfavg"],
        "rounds": 5,
        "runs": 2,
    }
    r = client.post("/api/jobs", json={"plugin_id": "analysis:federated", "params": params})
    assert r.status_code == 201, r.text
    done = wait_for_job(client, r.json()["id"], timeout=180)
    assert done["status"] == "succeeded", done
    result = client.get(f"/api/jobs/{done['id']}/result").json()
    assert result["kind"] == "federated.benchmark" and len(result["partition"]["farms"]) >= 2
    assert result["table"]["hierfavg"]["backhaul_mb"]["mean"] < result["table"]["fedavg"]["backhaul_mb"]["mean"]
    assert client.get(f"/api/reports/{done['id']}/preview").status_code == 200
    bad = client.post(
        "/api/jobs", json={"plugin_id": "analysis:federated", "params": params | {"strategies": ["fedsgd"]}}
    )
    assert bad.status_code == 422
