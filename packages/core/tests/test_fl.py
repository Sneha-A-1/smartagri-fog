"""Phase 7a: federated learning lab."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError
from smartagri_core import get_registry
from smartagri_core.fl.federated import FederatedParams
from smartagri_core.fl.nn import Architecture, loss_and_grad, sgd
from smartagri_core.fl.partition import dirichlet, iid, split_clients
from smartagri_core.reports import build_report, export


@pytest.fixture
def source(tmp_path: Path) -> dict:
    rng = np.random.default_rng(0)
    rows = []
    for i in range(360):
        g = i % 3
        cx, cy = [(0, 0), (3, 0), (0, 3)][g]
        rows.append(
            [
                f"farm{i % 6}",
                round(float(rng.normal(cx, 0.8)), 3),
                round(float(rng.normal(cy, 0.8)), 3),
                "ab"[i % 2],
                f"c{g}",
            ]
        )
    path = tmp_path / "farms.csv"
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["farm", "x", "y", "kind", "label"])
        w.writerows(rows)
    return {"path": str(path), "origin": "synthetic", "name": "farms"}


def run(params: dict) -> dict:
    return json.loads(json.dumps(get_registry().create("analysis:federated", params).run()))


@pytest.mark.parametrize("kind", ["logistic", "mlp"])
def test_gradients_match_finite_differences(kind: str) -> None:
    rng = np.random.default_rng(1)
    arch = Architecture(kind, 4, 3, hidden=5)
    p = arch.init(rng)
    p = {k: v + rng.normal(0, 0.1, v.shape) for k, v in p.items()}
    X = rng.normal(size=(7, 4))
    Y = np.eye(3)[rng.integers(0, 3, 7)]
    _, g = loss_and_grad(p, X, Y, l2=0.01)
    for key in p:
        idx = tuple(rng.integers(0, s) for s in p[key].shape)
        up = {k: v.copy() for k, v in p.items()}
        dn = {k: v.copy() for k, v in p.items()}
        up[key][idx] += 1e-6
        dn[key][idx] -= 1e-6
        num = (loss_and_grad(up, X, Y, 0.01)[0] - loss_and_grad(dn, X, Y, 0.01)[0]) / 2e-6
        assert num == pytest.approx(g[key][idx], rel=1e-4, abs=1e-7)
    assert sum(v.size for v in p.values()) == arch.size()


def test_proximal_term_pulls_towards_the_anchor() -> None:
    rng = np.random.default_rng(2)
    arch = Architecture("logistic", 3, 2)
    X, Y = rng.normal(size=(40, 3)), np.eye(2)[rng.integers(0, 2, 40)]
    start = arch.init(rng)
    free, _ = sgd(start, X, Y, epochs=5, batch=8, lr=0.5, l2=0, rng=np.random.default_rng(3))
    held, _ = sgd(start, X, Y, epochs=5, batch=8, lr=0.5, l2=0, rng=np.random.default_rng(3), mu=1.0, anchor=start)
    assert np.linalg.norm(held["W"] - start["W"]) < np.linalg.norm(free["W"] - start["W"])


def test_partitions() -> None:
    rng = np.random.default_rng(4)
    y = np.repeat(np.arange(4), 100)
    for alpha, expect_skewed in ((0.1, True), (100.0, False)):
        parts = dirichlet(y, 5, alpha, np.random.default_rng(5), min_rows=10)
        rows = np.concatenate([r for _, r in parts])
        assert sorted(rows.tolist()) == list(range(400)) and min(r.size for _, r in parts) >= 10
        top_share = np.mean([np.bincount(y[r], minlength=4).max() / r.size for _, r in parts])
        assert (top_share > 0.6) == expect_skewed
    assert [r.size for _, r in iid(10, 3, rng)] == [4, 3, 3]
    clients = split_clients(iid(40, 2, rng), 0.25, rng)
    assert all(c.test.size == 5 and not set(c.test) & set(c.train) for c in clients)
    with pytest.raises(ValueError, match="fewer farms"):
        dirichlet(y, 50, 0.05, rng, min_rows=30, tries=5)


def test_federated_lab_is_reproducible_and_counts_traffic_exactly(source: dict) -> None:
    params = {
        "source": source,
        "target": "label",
        "features": ["x", "y", "kind"],
        "partition": "iid",
        "farms": 6,
        "rounds": 10,
        "runs": 3,
        "fog_nodes": 2,
        "strategy_params": {"fedprox": {"mu": 0.0}, "hierfavg": {"period": 5}},
    }
    a = run(params)
    b = run(params)
    strip = lambda r: {k: v for k, v in r.items() if k != "runtime_s"}  # noqa: E731
    assert strip(a) == strip(b)
    t = a["table"]
    assert t["fedprox"] == t["fedavg"]  # mu = 0: FedProx is FedAvg
    payload = a["model"]["payload_bytes"]
    assert payload == (4 * 3 + 3) * 4  # inputs x, y, kind=a, kind=b; 3 classes
    assert t["fedavg"]["backhaul_mb"]["mean"] == pytest.approx(10 * 2 * payload * 6 / 1e6)
    assert t["hierfavg"]["backhaul_mb"]["mean"] == pytest.approx(2 * 2 * payload * 2 / 1e6)  # rounds 5 and 10
    assert t["hierfavg"]["farm_mb"]["mean"] == t["fedavg"]["farm_mb"]["mean"]
    assert t["local"]["farm_mb"]["mean"] == 0.0 and t["local"]["backhaul_mb"]["mean"] == 0.0
    assert t["centralised"]["accuracy"]["mean"] > 0.85
    assert abs(t["fedavg"]["accuracy"]["mean"] - t["centralised"]["accuracy"]["mean"]) < 0.05
    assert len(a["curves"]["fedavg"]["accuracy"]) == 10 and a["rounds_to_target"]["centralised"]["reached"] == 3
    assert sum(a["partition"]["train_rows"]) + sum(a["partition"]["test_rows"]) == 360
    other = run(params | {"seed": 7})
    assert other["values"]["fedavg"]["accuracy"] != a["values"]["fedavg"]["accuracy"]


def test_column_partition_and_client_sampling(source: dict) -> None:
    r = run(
        {
            "source": source,
            "target": "label",
            "partition": "column",
            "partition_column": "farm",
            "strategies": ["fedavg", "local"],
            "client_fraction": 0.5,
            "rounds": 4,
            "runs": 2,
            "model": "mlp",
            "hidden": 8,
        }
    )
    assert r["partition"]["farms"] == [f"farm{i}" for i in range(6)]
    assert "farm" not in r["data"]["columns"]
    payload = r["model"]["payload_bytes"]
    assert r["table"]["fedavg"]["backhaul_mb"]["mean"] == pytest.approx(4 * 2 * payload * 3 / 1e6)  # 3 of 6 farms
    assert r["rounds_to_target"] is None and r["tests"] is not None
    assert any("cannot reach significance" in n for n in r["notes"])


def test_validation(source: dict) -> None:
    with pytest.raises(ValidationError, match="Unknown federated strategy"):
        FederatedParams(source=source, target="label", strategies=["fedsgd"])
    with pytest.raises(ValidationError, match="column that names the farm"):
        FederatedParams(source=source, target="label", partition="column")
    with pytest.raises(ValidationError, match="below 1"):
        FederatedParams(source=source, target="label", lr=0.5, strategy_params={"fedprox": {"mu": 4}})
    with pytest.raises(ValidationError, match="cannot be the target"):
        FederatedParams(source=source, target="farm", partition="column", partition_column="farm")


def test_report(source: dict) -> None:
    r = run({"source": source, "target": "label", "partition": "dirichlet", "farms": 4, "rounds": 5, "runs": 2})
    rep = build_report(r)
    assert rep.tables and rep.figures and any("estimate" in c.lower() for c in rep.caveats)
    data, _, name = export(r, "xlsx")
    assert name.endswith(".xlsx") and len(data) > 1000
