from __future__ import annotations

from conftest import wait_for_job
from fastapi.testclient import TestClient
from smartagri_core.ml.samples import COLUMNS, crop_suitability

FEATURES = ["soil_type", "nitrogen_kg_ha", "ph", "rainfall_mm", "humidity_pct"]


def test_explain_one_prediction_and_run_a_global_explanation(client: TestClient) -> None:
    lines = [",".join(COLUMNS)] + [",".join(str(v) for v in row) for row in crop_suitability(200, seed=4)]
    d = client.post(
        "/api/datasets",
        files={"file": ("c.csv", ("\n".join(lines) + "\n").encode(), "text/csv")},
        data={"origin": "synthetic"},
    ).json()
    params = {
        "dataset_id": d["id"],
        "target": "crop",
        "features": FEATURES,
        "models": ["logistic_regression"],
        "folds": 3,
        "repeats": 1,
    }
    job = client.post("/api/jobs", json={"plugin_id": "analysis:ml_lab", "params": params}).json()
    assert wait_for_job(client, job["id"], timeout=120)["status"] == "succeeded"
    m = client.post(
        "/api/ml/models", json={"job_id": job["id"], "model_key": "logistic_regression", "name": "x"}
    ).json()
    row = {"soil_type": "clay", "nitrogen_kg_ha": 80, "ph": 6.2, "rainfall_mm": 230, "humidity_pct": 82}
    r = client.post(f"/api/ml/models/{m['id']}/explain", json={"row": row})
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["method"] == "exact" and abs(e["residual"]) < 1e-9 and len(e["contributions"]) == 5
    assert e["target_class"] in m["classes"]
    other = [c for c in m["classes"] if c != e["target_class"]][0]
    assert (
        client.post(f"/api/ml/models/{m['id']}/explain", json={"row": row, "class": other}).json()["target_class"]
        == other
    )
    assert client.post(f"/api/ml/models/{m['id']}/explain", json={"row": row, "class": "banana"}).status_code == 422
    g = client.post(
        "/api/jobs",
        json={"plugin_id": "analysis:explain_model", "params": {**m["params"], "model": m["model_key"], "rows": 10}},
    )
    assert g.status_code == 201, g.text
    done = wait_for_job(client, g.json()["id"], timeout=180)
    assert done["status"] == "succeeded", done
    res = client.get(f"/api/jobs/{done['id']}/result").json()
    assert res["kind"] == "xai.global" and len(res["features"]) == 5
    assert client.get(f"/api/reports/{done['id']}/preview").status_code == 200
