"""Phase 7c: decision trace and resource timeline."""

from __future__ import annotations

import json

import pytest
from smartagri_core import get_registry
from smartagri_core.sim.engine import Simulator
from smartagri_core.sim.metrics import compute_metrics
from smartagri_core.sim.runner import ScenarioParams
from smartagri_core.sim.sweep import parse_algorithm
from smartagri_core.sim.trace import DecisionTracer, TraceParams, _step_series
from smartagri_core.sim.workload import generate_trace


def _sim(alg: str, traced: bool, **scenario: object) -> Simulator:
    reg = get_registry()
    topo, spec, settings = ScenarioParams(duration_s=600, intensity=60, **scenario).build()
    trace = generate_trace(spec, topo, 3)
    pk, dk = parse_algorithm(alg)
    sim = Simulator(topo, trace, reg.create(f"placement:{pk}"), reg.create(f"queue_discipline:{dk}"), settings, seed=3)
    if traced:
        sim.tracer = DecisionTracer(len(trace.tasks), 100)
    return sim.run()


@pytest.mark.parametrize(
    ("alg", "scenario"),
    [("aura", {"stress": "cloud_disconnection"}), ("mct", {}), ("min_min", {}), ("edge_ward", {"mtbf_edge_s": 120.0})],
)
def test_tracing_never_changes_the_simulation(alg: str, scenario: dict) -> None:
    plain = compute_metrics(_sim(alg, False, **scenario))
    traced = _sim(alg, True, **scenario)
    a = {k: v for k, v in plain.items() if "overhead" not in k}
    b = {k: v for k, v in compute_metrics(traced).items() if "overhead" not in k}
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert traced.tracer.decisions and traced.tracer.intervals and traced.tracer.states


def test_aura_candidates_explain_its_choice() -> None:
    sim = _sim("aura", True, stress="normal")
    online = [a for d in sim.tracer.decisions.values() for a in d["attempts"] if a["mode"] == "online"]
    assert online
    for a in online:
        scores = [r["score"] for r in a["candidates"]]
        assert scores == sorted(scores, reverse=True)
        assert a["chosen"][0] == a["candidates"][0]["node"]  # AURA takes the top-scored node
        assert {"success_probability", "value", "energy_penalty", "cost_penalty"} <= set(a["candidates"][0])
    deferred = [a for d in sim.tracer.decisions.values() for a in d["attempts"] if a["mode"] != "online"]
    assert any(a["mode"] == "deferred to batch window" for a in deferred)
    assert any(a["mode"] == "batch window" and a["rule"].startswith("Tier 2") for a in deferred)


def test_step_series() -> None:
    # value 1 from t=2 to t=6 on a 10 s horizon in 5 bins of 2 s
    assert _step_series([(2.0, 1.0), (6.0, 0.0)], 10.0, 5) == [0.0, 1.0, 1.0, 0.0, 0.0]
    assert _step_series([(1.0, 2.0), (3.0, 0.0)], 4.0, 2) == [1.0, 1.0]


def test_decision_trace_plugin() -> None:
    params = {
        "duration_s": 600,
        "intensity": 40,
        "algorithms": ["aura", "mct"],
        "traced_tasks": 50,
        "stress": "monsoon_burst",
    }
    a = json.loads(json.dumps(get_registry().create("simulation:decision_trace", params).run()))
    b = json.loads(json.dumps(get_registry().create("simulation:decision_trace", params).run()))
    for r in (a, b):
        for run in r["runs"].values():
            run["metrics"] = {k: v for k, v in run["metrics"].items() if "overhead" not in k}
    assert a["runs"]["mct"]["decisions"] == b["runs"]["mct"]["decisions"] and a["comparison"] == b["comparison"]
    mct = a["runs"]["mct"]
    assert mct["decision_summary"]["chose_fastest_share"] == 1.0  # MCT always takes the earliest estimate
    assert [d["task"] for d in mct["decisions"]] == [d["task"] for d in a["runs"]["aura"]["decisions"]]
    assert sum(a["comparison"]["counts"].values()) == a["comparison"]["tasks"] <= 50
    tl = mct["timeline"]
    assert len(tl["nodes"][0]["util"]) == 120 and all(0 <= u <= 1 for n in tl["nodes"] for u in n["util"])
    assert tl["links"] and all(link["total_mb"] >= 0 for link in tl["links"])
    g = mct["gantt"]
    assert g["start_s"] == pytest.approx(max(0.0, a["scenario_events"][0]["start_s"] - 10))
    assert all(bar["start_s"] < g["end_s"] and bar["end_s"] > g["start_s"] for bar in g["bars"])
    with pytest.raises(ValueError, match="Unknown or unavailable"):
        TraceParams(algorithms=["teleport"])


def test_estimate_error_is_estimated_minus_actual() -> None:
    from smartagri_core.sim.trace import decision_summary

    cand = [{"node": "fog-1", "finish_in_s": 3.0}, {"node": "edge-1", "finish_in_s": 5.0}]
    decisions = [
        {  # decided 1 s after arrival, estimate 3 s more, actually done 2.5 s after arrival: error +1.5
            "arrival_s": 10.0,
            "fresh_deadline_s": 3.5,
            "attempts": [{"mode": "online", "time_s": 11.0, "chosen": ["fog-1"], "candidates": cand}],
            "outcome": {"status": "completed", "node": "fog-1", "replicas": 0, "response_s": 2.5, "deadline_met": True},
        },
        {  # re-placed after a failure: not used for the error
            "arrival_s": 0.0,
            "fresh_deadline_s": 10.0,
            "attempts": [
                {"mode": "online", "time_s": 0.0, "chosen": ["edge-1"], "candidates": cand},
                {"mode": "online", "time_s": 4.0, "chosen": ["fog-1"], "candidates": cand},
            ],
            "outcome": {"status": "completed", "node": "fog-1", "replicas": 0, "response_s": 9.0, "deadline_met": True},
        },
    ]
    s = decision_summary(decisions)
    assert s["online"] == 3
    assert s["estimate_checked"] == 1
    assert s["median_estimate_error_s"] == pytest.approx(1.5)
    assert s["late_at_decision_share"] == pytest.approx(1 / 3, abs=1e-4)  # first: 1 + 3 > 3.5
    assert s["chose_fastest_share"] == pytest.approx(2 / 3, abs=1e-4)
