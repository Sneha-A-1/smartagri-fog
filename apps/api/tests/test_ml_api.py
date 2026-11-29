from __future__ import annotations

import io
from pathlib import Path

from conftest import wait_for_job
from fastapi.testclient import TestClient
from smartagri_core.ml.samples import COLUMNS, crop_suitability

FEATURES = ["soil_type", "nitrogen_kg_ha", "phosphorus_kg_ha", "potassium_kg_ha", "ph", "rainfall_mm", "humidity_pct"]


def _sample_csv(n: int = 240) -> bytes:
    lines = [",".join(COLUMNS)] + [",".join(str(v) for v in row) for row in crop_suitability(n, seed=3)]
    return ("\n".join(lines) + "\n").encode()


def _upload(client: TestClient, origin: str = "synthetic") -> dict:
    r = client.post(
        "/api/datasets",
        files={"file": ("crops.csv", _sample_csv(), "text/csv")},
        data={"origin": origin, "source_note": "Synthetic sample (tests)"},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_ml_lab_job_reads_the_registered_dataset_and_saves_a_version(client: TestClient, tmp_path: Path) -> None:
    d = _upload(client)
    secret = tmp_path / "secret.csv"
    secret.write_text("a,b\n1,2\n3,4\n")
    params = {
        "dataset_id": d["id"],
        "target": "crop",
        "features": FEATURES,
        "models": ["majority", "logistic_regression", "random_forest"],
        "model_params": {"random_forest": {"n_estimators": 30}},
        "folds": 3,
        "repeats": 2,
        "importance": False,
        # A browser-supplied path must be ignored: the server always points the job at the dataset's own file.
        "source": {"path": str(secret), "origin": "real"},
    }
    r = client.post("/api/jobs", json={"plugin_id": "analysis:ml_lab", "params": params})
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["params"]["source"]["dataset_id"] == d["id"] and job["params"]["source"]["path"] != str(secret)
    done = wait_for_job(client, job["id"], timeout=180)
    assert done["status"] == "succeeded", done
    assert done["data_origin"] == "synthetic"
    result = client.get(f"/api/jobs/{job['id']}/result").json()
    assert result["kind"] == "ml.benchmark" and result["dataset"]["sha256"] == d["sha256"]
    assert result["cv"]["splits"] == 6 and set(result["table"]) == {"majority", "logistic_regression", "random_forest"}

    # Save two versions under one name, predict with one (JSON rows and a CSV file), then delete it.
    body = {"job_id": job["id"], "model_key": "random_forest", "name": "Crop recommender"}
    v1 = client.post("/api/ml/models", json=body)
    assert v1.status_code == 201, v1.text
    v2 = client.post("/api/ml/models", json=body | {"model_key": "logistic_regression"}).json()
    assert v1.json()["version"] == 1 and v2["version"] == 2 and v2["dataset_available"]
    assert v1.json()["features"] == FEATURES and "f1_macro" in v1.json()["metrics"]
    row = {"soil_type": "loam", "nitrogen_kg_ha": 90, "phosphorus_kg_ha": 50, "potassium_kg_ha": 30, "ph": 6.3}
    pred = client.post(f"/api/ml/models/{v1.json()['id']}/predict", json={"rows": [row, row | {"soil_type": "peat"}]})
    assert pred.status_code == 200, pred.text
    out = pred.json()
    assert out["predictions"][0]["prediction"] in v1.json()["classes"]
    assert 0 < out["predictions"][0]["confidence"] <= 1 and len(out["predictions"][0]["top"]) == 3
    assert any("rainfall_mm" in w for w in out["warnings"]) and any("peat" in w for w in out["warnings"])
    again = client.post(f"/api/ml/models/{v1.json()['id']}/predict", json={"rows": [row]}).json()
    assert again["predictions"][0] == out["predictions"][0]  # deterministic re-training
    csv = "soil_type,nitrogen_kg_ha,ph\nclay,80,6.2\nsandy,25,6.4\n"
    f = client.post(
        f"/api/ml/models/{v1.json()['id']}/predict-file", files={"file": ("rows.csv", csv.encode(), "text/csv")}
    )
    assert f.status_code == 200 and len(f.json()["predictions"]) == 2
    assert client.delete(f"/api/ml/models/{v1.json()['id']}").status_code == 204
    assert [m["version"] for m in client.get("/api/ml/models").json()] == [2]


def test_dataset_jobs_need_a_dataset_and_models_need_a_finished_lab_run(client: TestClient) -> None:
    r = client.post("/api/jobs", json={"plugin_id": "analysis:clustering", "params": {}})
    assert r.status_code == 422 and "dataset" in r.text
    r = client.post("/api/jobs", json={"plugin_id": "analysis:clustering", "params": {"dataset_id": "nope"}})
    assert r.status_code == 404
    r = client.post("/api/jobs", json={"plugin_id": "classifier:random_forest", "params": {}})
    assert r.status_code == 409  # a building block, not a job
    r = client.post("/api/ml/models", json={"job_id": "nope", "model_key": "knn", "name": "x"})
    assert r.status_code == 404


def test_processing_jobs_run_on_a_dataset(client: TestClient) -> None:
    d = _upload(client, origin="real")
    cols = ["temperature_c", "soil_moisture_pct", "humidity_pct"]
    jobs = {
        "analysis:dimensionality_reduction": {"dataset_id": d["id"], "color_by": "crop"},
        "analysis:clustering": {"dataset_id": d["id"], "features": cols, "k_values": [2, 3], "runs": 3},
        "analysis:anomaly_detection": {
            "dataset_id": d["id"],
            "features": cols,
            "label_column": "sensor_fault",
            "runs": 3,
        },
    }
    ids = {}
    for plugin, params in jobs.items():
        r = client.post("/api/jobs", json={"plugin_id": plugin, "params": params})
        assert r.status_code == 201, r.text
        ids[plugin] = r.json()["id"]
    for plugin, job_id in ids.items():
        done = wait_for_job(client, job_id, timeout=180)
        assert done["status"] == "succeeded", (plugin, done)
        assert done["data_origin"] == "real"
        assert client.get(f"/api/reports/{job_id}/preview").status_code == 200
    for fmt in ("xlsx", "pdf"):
        r = client.get(f"/api/reports/{ids['analysis:anomaly_detection']}/export/{fmt}")
        assert r.status_code == 200 and len(io.BytesIO(r.content).getvalue()) > 1000
