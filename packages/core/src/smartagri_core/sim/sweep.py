"""Parameter sweeps: run the same algorithms while one setting takes a list of values.

The setting is either a scenario field (for example ``farms`` for scalability or ``intensity`` for load) or a
placement parameter (for example AURA's ``static_share``), which applies to every algorithm that has it and
leaves the others unchanged. At every value, each replication uses one seeded workload shared by all
algorithms. When a reference algorithm is named, every other algorithm is compared with it at every value by a
paired Wilcoxon test (Holm-corrected over the comparisons at that value) with the A12 effect size.
"""

from __future__ import annotations

import math
import time
from typing import Any, Literal

from pydantic import Field, model_validator

from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, PluginNotFoundError, get_registry, register
from smartagri_core.sim.engine import simulate
from smartagri_core.sim.metrics import METRIC_INFO, compute_metrics
from smartagri_core.sim.runner import ScenarioParams, _environment
from smartagri_core.sim.workload import generate_trace
from smartagri_core.stats import compare_to_reference, summarize
from smartagri_core.status import CapabilityStatus, DataOrigin

SWEEPABLE_SCENARIO = [
    "farms",
    "gateways_per_farm",
    "edge_per_farm",
    "fog_nodes",
    "intensity",
    "duration_s",
    "window_s",
    "wan_bandwidth_mbps",
    "mtbf_edge_s",
    "mtbf_fog_s",
    "mttr_s",
]


def parse_algorithm(entry: str) -> tuple[str, str]:
    """'placement' or 'placement@discipline'. AURA variants default to their own queue, the rest to EDF."""
    if "@" in entry:
        placement, discipline = entry.split("@", 1)
        return placement, discipline
    if entry == "aura_noaoi":
        return entry, "urgent_edf"
    if entry.startswith("aura"):
        return entry, "aura"
    return entry, "edf"


class SweepParams(ScenarioParams):
    target: Literal["scenario", "placement"] = Field(
        "scenario", description="Sweep a scenario setting, or a parameter of the placement policies."
    )
    parameter: str = Field("intensity", min_length=1, description="Name of the setting to vary.")
    values: list[float | int | str] = Field(
        default_factory=lambda: [20, 60, 100, 140], min_length=2, max_length=20, description="Values to try, in order."
    )
    algorithms: list[str] = Field(
        default_factory=lambda: ["aura", "mct", "edge_ward", "least_loaded"],
        min_length=1,
        description="Placements, optionally as placement@discipline.",
    )
    reference: str | None = Field("aura", description="Algorithm the others are tested against (empty: no tests).")
    metrics: list[str] = Field(
        default_factory=lambda: [
            "urgent_deadline_success_rate",
            "aoi_violation_rate",
            "decision_value_pct",
            "p95_response_s",
            "energy_dynamic_j",
            "cost",
        ],
        min_length=1,
    )
    replications: int = Field(
        10,
        ge=2,
        le=100,
        description="Seeded workloads per value. Tests need at least 6 (more with more comparisons); use 10+.",
    )
    base_seed: int = Field(1, title="Seed", ge=0)

    @model_validator(mode="after")
    def _check(self) -> SweepParams:
        if self.target == "scenario" and self.parameter not in SWEEPABLE_SCENARIO:
            raise ValueError(f"Scenario sweeps can vary: {', '.join(SWEEPABLE_SCENARIO)}")
        if self.reference and self.reference not in self.algorithms:
            raise ValueError("The reference algorithm must be one of the algorithms")
        if len(set(self.algorithms)) != len(self.algorithms):
            raise ValueError("Each algorithm may appear only once")
        unknown = [m for m in self.metrics if m not in METRIC_INFO]
        if unknown:
            raise ValueError(f"Unknown metrics: {', '.join(unknown)}")
        reg = get_registry()
        reg.ensure_loaded()
        takes_param = False
        for entry in self.algorithms:
            placement, discipline = parse_algorithm(entry)
            for kind, key in (("placement", placement), ("queue_discipline", discipline)):
                try:
                    spec = reg.get(f"{kind}:{key}")
                except (KeyError, PluginNotFoundError):
                    spec = None
                if spec is None or not spec.runnable:
                    raise ValueError(f"Unknown or unavailable {kind.replace('_', ' ')}: {key}")
            spec = reg.get(f"placement:{placement}")
            if self.target == "placement" and self.parameter in spec.params_model.model_fields:
                takes_param = True
        if self.target == "placement" and not takes_param:
            raise ValueError(f"None of the chosen placements has a parameter called {self.parameter!r}")
        if self.target == "scenario":
            for v in self.values:
                ScenarioParams(**(self.model_dump(include=set(ScenarioParams.model_fields)) | {self.parameter: v}))
        return self


@register(
    kind=PluginKind.SIMULATION,
    key="sweep",
    name="Parameter sweep",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Runs the same algorithms while one setting (farms, load, a policy parameter...) takes a list of values.",
    description=(
        "Scalability and sensitivity studies. Identical seeded workloads for every algorithm at each value; "
        "mean and 95% CI per value; optional many-to-one Wilcoxon tests against a reference algorithm at each "
        "value; simulator run time per value."
    ),
    params=SweepParams,
    layers=["edge", "fog", "cloud"],
    outputs=["Metric against parameter, with CIs", "Tests against the reference", "Simulator run time"],
    phase=5,
    tags=["simulation", "experiment", "sweep"],
)
class Sweep:
    def __init__(self, params: SweepParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        p = self.p
        reg = get_registry()
        reg.ensure_loaded()
        metrics = list(dict.fromkeys(p.metrics))
        samples: dict[str, dict[str, dict[str, list[float]]]] = {}
        runtime: dict[str, dict[str, list[float]]] = {}
        tasks: dict[str, int] = {}
        applies = {}
        for entry in p.algorithms:
            spec = reg.get(f"placement:{parse_algorithm(entry)[0]}")
            applies[entry] = p.target == "placement" and p.parameter in spec.params_model.model_fields
        total = len(p.values) * p.replications * len(p.algorithms)
        done = 0
        for value in p.values:
            vk = str(value)
            base = p.model_dump(include=set(ScenarioParams.model_fields))
            sp = ScenarioParams(**(base | ({p.parameter: value} if p.target == "scenario" else {})))
            topo, spec_w, settings = sp.build()
            samples[vk] = {a: {m: [] for m in metrics} for a in p.algorithms}
            runtime[vk] = {a: [] for a in p.algorithms}
            for r in range(p.replications):
                seed = p.base_seed + r
                trace = generate_trace(spec_w, topo, seed)
                tasks[vk] = len(trace.tasks)
                for a in p.algorithms:
                    placement_key, discipline = parse_algorithm(a)
                    params = {p.parameter: value} if applies[a] else {}
                    t0 = time.perf_counter()
                    sim = simulate(
                        topo,
                        trace,
                        reg.create(f"placement:{placement_key}", params),
                        reg.create(f"queue_discipline:{discipline}"),
                        settings,
                        seed=seed,
                    )
                    runtime[vk][a].append(time.perf_counter() - t0)
                    m_all = compute_metrics(sim)
                    for m in metrics:
                        v = m_all.get(m)
                        samples[vk][a][m].append(float(v) if v is not None else math.nan)
                    done += 1
                    progress(done / total, f"{p.parameter} = {value}: replication {r + 1}, {a}")
        names = {}
        for a in p.algorithms:
            placement_key, discipline = parse_algorithm(a)
            name = reg.get(f"placement:{placement_key}").name
            names[a] = f"{name} + {reg.get(f'queue_discipline:{discipline}').name} queue" if "@" in a else name
        table = {vk: {a: {m: summarize(samples[vk][a][m]) for m in metrics} for a in p.algorithms} for vk in samples}
        tests = None
        if p.reference and len(p.algorithms) > 1:
            tests = {
                vk: {
                    m: compare_to_reference(
                        {a: samples[vk][a][m] for a in p.algorithms}, p.reference, bool(METRIC_INFO[m][2])
                    )
                    for m in metrics
                }
                for vk in samples
            }
        return _finite(
            {
                "data_origin": str(DataOrigin.SYNTHETIC),
                "kind": "simulation.sweep",
                "params": p.model_dump(mode="json"),
                "parameter": p.parameter,
                "target": p.target,
                "values": [str(v) for v in p.values],
                "numeric_values": all(isinstance(v, (int, float)) for v in p.values),
                "algorithms": p.algorithms,
                "names": names,
                "applies": applies,
                "metrics": metrics,
                "metric_info": {m: list(METRIC_INFO[m]) for m in metrics},
                "table": table,
                "tests": tests,
                "runtime_s": {vk: {a: summarize(v) for a, v in runtime[vk].items()} for vk in runtime},
                "tasks_per_run": tasks,
                "provenance": _environment(),
                "summary": {
                    "values": len(p.values),
                    "algorithms": len(p.algorithms),
                    "replications": p.replications,
                    "runs": total,
                    "reference": p.reference,
                },
            }
        )


def _finite(x: Any) -> Any:
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_finite(v) for v in x]
    return x
