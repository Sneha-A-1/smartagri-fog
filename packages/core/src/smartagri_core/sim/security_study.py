"""Security-aware scheduling study: the price of keeping sensitive farm data on trusted nodes.

Every algorithm runs in every security mode on the same generated workloads (one frozen trace per replication
seed). Each mode is compared with the security-unaware mode ``none`` of the same algorithm, paired by seed
(Wilcoxon signed-rank, Holm-corrected; Vargha-Delaney A12).
"""

from __future__ import annotations

import math
import time
from typing import Any

from pydantic import Field, model_validator

from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, PluginNotFoundError, get_registry, register
from smartagri_core.sim.engine import Simulator
from smartagri_core.sim.metrics import METRIC_INFO, compute_metrics
from smartagri_core.sim.runner import ScenarioParams, _environment
from smartagri_core.sim.security import (
    MODES,
    Mode,
    SecurityAwarePlacement,
    SecurityHook,
    SecurityModel,
    SecuritySettings,
    exposure_metrics,
    measure_aes_gcm_mbps,
)
from smartagri_core.sim.sweep import parse_algorithm
from smartagri_core.sim.workload import generate_trace
from smartagri_core.stats import compare_to_reference, summarize
from smartagri_core.status import CapabilityStatus, DataOrigin

MODE_NAMES = {
    "none": "Unaware",
    "encrypt": "Encrypt in transit",
    "strict": "Trusted nodes only (+ encryption)",
    "adaptive": "Trusted first, deadline fallback (+ encryption)",
}
SIM_METRICS = ["deadline_success_rate", "urgent_deadline_success_rate", "mean_response_s", "energy_dynamic_j"]
SEC_METRICS = {
    "processing_exposure": ("Sensitive tasks processed on less-trusted nodes", "%", False),
    "transit_plain": ("Sensitive tasks sent in clear over less-trusted links", "%", False),
    "unplaced": ("Sensitive tasks with no trusted node available", "%", False),
    "crypto_s_total": ("Encryption time, all tasks", "s", False),
}
LEVEL_METRICS = {
    f"{lvl}_deadline_met": (f"Deadlines met, {lvl} tasks", "%", True) for lvl in ("open", "internal", "private")
}


class SecurityStudyParams(ScenarioParams):
    stress: Any = Field("normal", title="Scenario", description="Workload and stress event (see docs/scenarios.md).")
    duration_s: float = Field(1800.0, ge=60, le=86400, title="Duration", json_schema_extra={"x-unit": "s"})
    algorithms: list[str] = Field(
        default_factory=lambda: ["aura", "mct", "edge_ward"],
        min_length=1,
        max_length=4,
        description="Base placement policies (each wrapped in every mode).",
    )
    modes: list[Mode] = Field(default_factory=lambda: list(MODES), min_length=2, description="Must include 'none'.")
    replications: int = Field(10, ge=2, le=50, description="Workloads (seeds); every mode runs on each.")
    base_seed: int = Field(1, ge=0)
    security: SecuritySettings = Field(default_factory=SecuritySettings)
    measure_aes: bool = Field(True, description="Measure AES-256-GCM on this computer for fog and cloud servers.")

    @model_validator(mode="after")
    def _check(self) -> SecurityStudyParams:
        if "none" not in self.modes:
            raise ValueError("Include the mode 'none': every mode is compared with it")
        if len(set(self.modes)) != len(self.modes) or len(set(self.algorithms)) != len(self.algorithms):
            raise ValueError("Each mode and algorithm may appear only once")
        reg = get_registry()
        reg.ensure_loaded()
        for a in self.algorithms:
            placement, discipline = parse_algorithm(a)
            for kind, key in (("placement", placement), ("queue_discipline", discipline)):
                try:
                    spec = reg.get(f"{kind}:{key}")
                except (KeyError, PluginNotFoundError):
                    spec = None
                if spec is None or not spec.runnable:
                    raise ValueError(f"Unknown or unavailable {kind.replace('_', ' ')}: {key}")
        return self


def run_one(topo, trace, settings, seed, algorithm: str, mode: str, model: SecurityModel) -> tuple[dict, dict, Any]:
    reg = get_registry()
    placement, discipline = parse_algorithm(algorithm)
    wrapper = SecurityAwarePlacement(reg.create(f"placement:{placement}"), mode, model)  # type: ignore[arg-type]
    sim = Simulator(topo, trace, wrapper, reg.create(f"queue_discipline:{discipline}"), settings, seed)
    sim.security = SecurityHook(model, sim.view, encrypt=mode != "none")
    sim.run()
    return compute_metrics(sim), exposure_metrics(sim.security, sim.records), wrapper.decisions


@register(
    kind=PluginKind.SIMULATION,
    key="security_study",
    name="Simulation: security-aware scheduling",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="What keeping sensitive farm data on trusted nodes costs in deadlines, with and without encryption.",
    description=(
        "Each base placement policy runs unaware, with encryption in transit, restricted to trusted nodes, and "
        "trusted-first with a deadline fallback, on the same workloads. Reports deadlines met overall and per "
        "sensitivity level, exposure in processing and in transit, encryption time and energy, compared with the "
        "unaware mode by paired tests over seeds."
    ),
    params=SecurityStudyParams,
    layers=["edge", "fog", "cloud"],
    references=[
        "Patwary et al., Towards secure fog computing: a survey on trust management, privacy, authentication, "
        "threats and access control, Electronics 10 (2021) 1171.",
        "Ben Daoud et al., TACRM: trust access control and resource management mechanism in fog computing, "
        "Human-centric Computing and Information Sciences (2019), doi:10.1186/s13673-019-0188-3.",
        "Performance and security aware distributed service placement in fog computing, arXiv:2601.01125 (2026).",
        "Dworkin, Recommendation for block cipher modes of operation: Galois/Counter Mode (GCM), NIST SP 800-38D "
        "(2007).",
    ],
    phase=7,
    tags=["simulation", "security", "scheduling", "privacy"],
)
class SecurityStudy:
    def __init__(self, params: SecurityStudyParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        t0 = time.perf_counter()
        p = self.p
        reg = get_registry()
        topo, spec, settings = p.build()
        measured = measure_aes_gcm_mbps() if p.measure_aes else None
        model = SecurityModel(topo, p.security, measured)
        keys = [*SIM_METRICS, *SEC_METRICS, *LEVEL_METRICS]
        samples: dict[str, dict[str, dict[str, list[float]]]] = {
            a: {m: {k: [] for k in keys} for m in p.modes} for a in p.algorithms
        }
        decisions: dict[str, dict[str, dict[str, int]]] = {a: {m: {} for m in p.modes} for a in p.algorithms}
        crypto_ms: dict[str, dict[str, list[float]]] = {a: {m: [] for m in p.modes} for a in p.algorithms}
        tasks_per_run = []
        total = p.replications * len(p.algorithms) * len(p.modes)
        done = 0
        for r in range(p.replications):
            seed = p.base_seed + r
            trace = generate_trace(spec, topo, seed)
            tasks_per_run.append(len(trace.tasks))
            for a in p.algorithms:
                for mode in p.modes:
                    sim_m, sec, dec = run_one(topo, trace, settings, seed, a, mode, model)
                    row = samples[a][mode]
                    for k in SIM_METRICS:
                        row[k].append(_f(sim_m.get(k)))
                    for k in SEC_METRICS:
                        row[k].append(_f(sec.get(k)))
                    for lvl in ("open", "internal", "private"):
                        row[f"{lvl}_deadline_met"].append(_f(sec["by_sensitivity"][lvl]["deadline_met"]))
                    if sec.get("crypto_ms_per_encrypted_task") is not None:
                        crypto_ms[a][mode].append(sec["crypto_ms_per_encrypted_task"])
                    for k, v in dec.items():
                        decisions[a][mode][k] = decisions[a][mode].get(k, 0) + v
                    done += 1
                    progress(done / total, f"Workload {r + 1} of {p.replications}: {a}, {MODE_NAMES[mode]}")
        info = {**{k: METRIC_INFO[k] for k in SIM_METRICS}, **SEC_METRICS, **LEVEL_METRICS}
        table = {a: {m: {k: summarize(samples[a][m][k]) for k in keys} for m in p.modes} for a in p.algorithms}
        tests = {
            a: {
                k: compare_to_reference({m: samples[a][m][k] for m in p.modes}, "none", bool(info[k][2]))
                for k in keys
                if k not in ("transit_plain", "unplaced", "crypto_s_total")
            }
            for a in p.algorithms
        }
        names = {a: reg.get(f"placement:{parse_algorithm(a)[0]}").name for a in p.algorithms}
        price = {
            a: {
                m: {
                    "deadline_points": _mean_diff(
                        samples[a][m]["deadline_success_rate"], samples[a]["none"]["deadline_success_rate"]
                    ),
                    "private_deadline_points": _mean_diff(
                        samples[a][m]["private_deadline_met"], samples[a]["none"]["private_deadline_met"]
                    ),
                    "exposure_points": _mean_diff(
                        samples[a][m]["processing_exposure"], samples[a]["none"]["processing_exposure"]
                    ),
                }
                for m in p.modes
                if m != "none"
            }
            for a in p.algorithms
        }
        s = p.security
        return _finite(
            {
                "kind": "simulation.security",
                "title": "Security-aware scheduling",
                "data_origin": str(DataOrigin.SYNTHETIC),
                "params": p.model_dump(mode="json"),
                "algorithms": p.algorithms,
                "names": names,
                "modes": p.modes,
                "mode_names": {m: MODE_NAMES[m] for m in p.modes},
                "metrics": {k: {"label": v[0], "unit": v[1], "higher_is_better": v[2]} for k, v in info.items()},
                "table": table,
                "tests": tests,
                "price": price,
                "decisions": decisions,
                "crypto_ms_per_encrypted_task": {
                    a: {m: summarize(v) if v else None for m, v in crypto_ms[a].items()} for a in p.algorithms
                },
                "model": {
                    "trust": s.trust,
                    "sensitivity": s.sensitivity,
                    "aes_mbps": {
                        "edge": s.aes_mbps.get("edge", measured),
                        "fog": s.aes_mbps.get("fog", measured),
                        "cloud": s.aes_mbps.get("cloud", measured),
                    },
                    "aes_measured_here_mbps": round(measured, 1) if measured else None,
                    "aes_sources": {
                        "edge": "Raspberry Pi 4 AES-256 in OpenSSL's benchmark, about 30 MB/s "
                        "(github.com/openssl/openssl/issues/11377)"
                        if "edge" not in p.security.model_fields_set or s.aes_mbps.get("edge") == 30.0
                        else "set by you",
                        "fog_cloud": "measured on this computer (AES-256-GCM, cryptography library)"
                        if measured
                        else "default 1000 MB/s",
                    },
                },
                "tasks_per_run": {"min": min(tasks_per_run), "max": max(tasks_per_run)},
                "notes": _notes(p),
                "environment": _environment(),
                "runtime_s": time.perf_counter() - t0,
            }
        )


def _f(x: Any) -> float:
    return math.nan if x is None else float(x)


def _mean_diff(a: list[float], b: list[float]) -> float | None:
    d = [x - y for x, y in zip(a, b, strict=True) if not (math.isnan(x) or math.isnan(y))]
    return round(sum(d) / len(d), 4) if d else None


def _finite(x: Any) -> Any:
    if isinstance(x, float):
        return None if math.isnan(x) or math.isinf(x) else x
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_finite(v) for v in x]
    return x


def _notes(p: SecurityStudyParams) -> list[str]:
    return [
        "Simulated: trust levels, task sensitivities and the workload are modelling assumptions (listed with the "
        "results and editable); only the fog and cloud AES-GCM speed is measured on this computer.",
        "Exposure in processing means a task ran on a node less trusted than its sensitivity requires; encryption "
        "in transit cannot prevent it, because that node must decrypt the data to process it.",
        "Exposure in transit counts sensitive data crossing a link less trusted than it requires without encryption "
        "(a link is as trusted as the less trusted of its two ends).",
        "Encryption time is added to the transfer: bytes ÷ the encrypting device's AES speed plus bytes ÷ the "
        "decrypting device's, for inputs and results. Key exchange and TLS handshakes are not modelled.",
        "Tasks with no trusted node available in the strict mode fail and count as missed deadlines.",
        "Batch windows (Min-Min, Max-Min, metaheuristics and AURA's strategic tier) see only trusted nodes in the "
        "strict and adaptive modes; the deadline fallback applies to online decisions.",
    ]
