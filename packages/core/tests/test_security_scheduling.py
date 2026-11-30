"""Phase 7e part 2: security-aware scheduling (trust, sensitivity, encryption cost, placement modes)."""

from __future__ import annotations

import json
import math

import pytest
from pydantic import ValidationError
from smartagri_core import get_registry
from smartagri_core.sim.engine import Simulator
from smartagri_core.sim.metrics import compute_metrics
from smartagri_core.sim.security import (
    SecurityAwarePlacement,
    SecurityHook,
    SecurityModel,
    SecuritySettings,
    exposure_metrics,
)
from smartagri_core.sim.security_study import SecurityStudyParams
from smartagri_core.sim.workload import generate_trace

MEASURED = 5000.0  # fixed instead of measured, so results are deterministic
OVERHEAD = {"scheduling_overhead_us"}


@pytest.fixture(scope="module")
def setup():
    reg = get_registry()
    reg.ensure_loaded()
    p = SecurityStudyParams(duration_s=300, replications=2, algorithms=["mct"], intensity=20)
    topo, spec, settings = p.build()
    return reg, topo, generate_trace(spec, topo, 3), settings, SecurityModel(topo, SecuritySettings(), MEASURED)


def _run(setup, algo: str, mode: str, encrypt: bool | None = None):
    reg, topo, trace, settings, model = setup
    w = SecurityAwarePlacement(reg.create(f"placement:{algo}"), mode, model)
    sim = Simulator(topo, trace, w, reg.create("queue_discipline:fcfs"), settings, 3)
    sim.security = SecurityHook(model, sim.view, encrypt=(mode != "none") if encrypt is None else encrypt)
    sim.run()
    return sim, w


def _metrics(sim) -> dict:
    return {k: v for k, v in compute_metrics(sim).items() if k not in OVERHEAD}


def test_unaware_mode_changes_nothing(setup) -> None:
    reg, topo, trace, settings, _ = setup
    for algo in ("mct", "aura", "min_min"):
        plain = Simulator(
            topo, trace, reg.create(f"placement:{algo}"), reg.create("queue_discipline:fcfs"), settings, 3
        ).run()
        wrapped, _ = _run(setup, algo, "none")
        assert _metrics(plain) == _metrics(wrapped), algo


def test_trust_is_relative_to_the_task_farm(setup) -> None:
    *_, model = setup
    assert model.node_trust("farm1-edge-1", "farm1") == 3
    assert model.node_trust("farm2-edge-1", "farm1") == 2  # a neighbour's device
    assert model.node_trust("fog-1", "farm1") == 2 and model.node_trust("cloud-1", "farm1") == 1
    assert model.node_trust("farm1-gw-1", "farm1") == 3
    assert (
        model.link_trust("fog-1", "cloud-1", "farm1") == 1
        and model.link_trust("farm1-gw-1", "farm1-edge-1", "farm1") == 3
    )
    assert model.crypto_s(1e6, "farm1-edge-1", "cloud-1") == pytest.approx(1 / 30 + 1 / MEASURED)


def test_modes_keep_their_promises(setup) -> None:
    reg, *_ = setup
    results = {}
    for mode in ("none", "encrypt", "strict", "adaptive"):
        sim, w = _run(setup, "mct", mode)
        results[mode] = (exposure_metrics(sim.security, sim.records), sim, w)
    none, enc, strict, adapt = (results[m][0] for m in ("none", "encrypt", "strict", "adaptive"))
    assert none["transit_plain"] > 0 and none["processing_exposure"] > 0 and none["crypto_s_total"] == 0
    # encryption: same placements, nothing in clear, a cost paid
    assert enc["processing_exposure"] == none["processing_exposure"] and enc["transit_plain"] == 0
    assert enc["crypto_s_total"] > 0
    # strict: never on a less-trusted node, never in clear
    sim_s, model = results["strict"][1], setup[4]
    for r in sim_s.records.values():
        if r.node is not None:
            assert model.allowed(r.task, r.node)
    assert strict["processing_exposure"] == 0 and strict["transit_plain"] == 0
    # adaptive: in clear never; exposure only through the deadline fallback
    dec = results["adaptive"][2].decisions
    assert adapt["transit_plain"] == 0
    assert adapt["processing_exposure"] < none["processing_exposure"]
    sim_a = results["adaptive"][1]
    untrusted = sum(
        1
        for r in sim_a.records.values()
        if r.node is not None and r.replica_of is None and not model.allowed(r.task, r.node)
    )
    assert untrusted == dec["untrusted_for_deadline"]
    assert set(dec) <= {
        "trusted",
        "other_trusted",
        "untrusted_for_deadline",
        "trusted_late",
        "overridden",
        "no_trusted_node",
    }


def test_encryption_time_matches_the_formula(setup) -> None:
    sim, _ = _run(setup, "mct", "encrypt")
    model = setup[4]
    task_id, sent = next(
        (t, v) for t, v in sim.security.sent.items() if v["encrypted"] and v["node"].startswith("cloud")
    )
    task = sim.records[task_id].task
    # input: encrypted at the fog server before the public link (for internal data) or at the farm edge (private)
    expected_in = sum(
        model.crypto_s(task.input_bytes, enc, sent["node"])
        for enc in [
            sim.security._boundary(
                sim.view.path_nodes(task.source, sent["node"]), sent["required"], model.task_farm(task)
            )
        ]
    )
    expected_out = model.crypto_s(
        task.output_bytes,
        sent["node"],
        sim.security._boundary(sim.view.path_nodes(task.source, sent["node"]), sent["required"], model.task_farm(task)),
    )
    assert sent["crypto_s"] == pytest.approx(expected_in + expected_out)


def test_base_policy_is_asked_once_per_task(setup) -> None:
    reg, topo, trace, settings, model = setup
    base = reg.create("placement:mct")
    calls: list[int] = []
    original = base.place

    def spy(task, view):  # noqa: ANN001, ANN202
        calls.append(task.id)
        return original(task, view)

    base.place = spy  # type: ignore[method-assign]
    w = SecurityAwarePlacement(base, "adaptive", model)
    sim = Simulator(topo, trace, w, reg.create("queue_discipline:fcfs"), settings, 3)
    sim.security = SecurityHook(model, sim.view, encrypt=True)
    sim.run()
    assert len(calls) == len(set(calls)) == len(trace.tasks)


def test_study_is_deterministic_and_validated() -> None:
    reg = get_registry()
    p = {"duration_s": 240, "replications": 2, "algorithms": ["mct"], "measure_aes": False}
    r1, r2 = (reg.create("simulation:security_study", p).run() for _ in range(2))
    for r in (r1, r2):
        r.pop("runtime_s")
        for a in r["table"].values():
            for m in a.values():
                m.pop("scheduling_overhead_us", None)
    assert json.dumps(r1["table"], sort_keys=True) == json.dumps(r2["table"], sort_keys=True)
    assert r1["kind"] == "simulation.security" and r1["data_origin"] == "synthetic"
    assert r1["model"]["aes_mbps"]["edge"] == 30.0 and r1["model"]["aes_mbps"]["cloud"] is None
    t = r1["table"]["mct"]
    assert t["strict"]["processing_exposure"]["mean"] == 0 and t["encrypt"]["transit_plain"]["mean"] == 0
    assert set(r1["price"]["mct"]) == {"encrypt", "strict", "adaptive"}
    assert not math.isnan(r1["price"]["mct"]["strict"]["deadline_points"])
    with pytest.raises(ValidationError, match="none"):
        SecurityStudyParams(modes=["strict", "adaptive"])
    with pytest.raises(ValidationError, match="Unknown"):
        SecurityStudyParams(algorithms=["no_such_policy"])
    with pytest.raises(ValidationError, match="layer"):
        SecuritySettings(trust={"basement": "farm"})
