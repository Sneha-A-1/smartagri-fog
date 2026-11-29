"""Parameter sweeps: scenario and placement-parameter targets, shared workloads, tests and reports."""

from __future__ import annotations

import pytest
import smartagri_core.plugins  # noqa: F401
from smartagri_core.reports import build_report, export
from smartagri_core.sim.sweep import Sweep, SweepParams, parse_algorithm


def _run(**kw):
    base = {"duration_s": 120, "replications": 2, "metrics": ["deadline_success_rate", "energy_dynamic_j"]}
    return Sweep(SweepParams(**(base | kw))).run()


def test_scenario_sweep_scales_the_workload_and_tests_against_the_reference():
    out = _run(parameter="farms", values=[1, 2], algorithms=["mct", "edge_ward"], reference="mct")
    assert out["kind"] == "simulation.sweep" and out["values"] == ["1", "2"]
    assert out["tasks_per_run"]["2"] > out["tasks_per_run"]["1"]
    assert set(out["table"]["1"]) == {"mct", "edge_ward"}
    assert out["tests"]["2"]["deadline_success_rate"]["rows"][0]["other"] == "edge_ward"
    assert out["runtime_s"]["1"]["mct"]["n"] == 2
    assert out["names"]["mct"]


def test_placement_parameter_reaches_only_the_algorithms_that_have_it():
    out = _run(
        target="placement", parameter="budget", values=[20, 60], algorithms=["ga", "mct"], reference=None, window_s=5
    )
    assert out["applies"] == {"ga": True, "mct": False}
    assert out["tests"] is None
    # MCT does not take the parameter, so its results are identical at both values (same workloads).
    assert out["table"]["20"]["mct"] == out["table"]["60"]["mct"]


def test_sweep_is_reproducible():
    a = _run(parameter="intensity", values=[10, 30], algorithms=["mct"], reference=None)
    b = _run(parameter="intensity", values=[10, 30], algorithms=["mct"], reference=None)
    assert a["table"] == b["table"]


def test_validation():
    with pytest.raises(ValueError, match="Scenario sweeps can vary"):
        SweepParams(parameter="colour", values=[1, 2], algorithms=["mct"], reference=None)
    with pytest.raises(ValueError, match="reference"):
        SweepParams(parameter="farms", values=[1, 2], algorithms=["mct"], reference="edge_ward")
    with pytest.raises(ValueError, match="has a parameter called"):
        SweepParams(target="placement", parameter="kappa", values=[1, 2], algorithms=["mct"], reference=None)
    with pytest.raises(ValueError):
        SweepParams(parameter="farms", values=[0, 2], algorithms=["mct"], reference=None)
    assert parse_algorithm("aura_noaoi") == ("aura_noaoi", "urgent_edf")
    assert parse_algorithm("mct@aura") == ("mct", "aura")


def test_sweep_report():
    out = _run(parameter="farms", values=[1, 2], algorithms=["mct", "edge_ward"], reference="mct")
    report = build_report(out)
    assert [t.key for t in report.tables] == ["sweep_deadline_success_rate", "sweep_energy_dynamic_j", "runtime"]
    assert {f.key for f in report.figures} == {"sweep_deadline_success_rate", "sweep_energy_dynamic_j", "sweep_runtime"}
    assert export(out, "pdf")[0].startswith(b"%PDF")
