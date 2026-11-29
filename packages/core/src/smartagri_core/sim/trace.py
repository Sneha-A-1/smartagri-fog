"""Decision trace and resource timeline of a simulation.

A :class:`DecisionTracer` attached to the simulator records, without changing any result (tested):

* for a seeded, evenly spread sample of tasks (every k-th task id), each placement decision with the table of
  candidate nodes the policy weighed (AURA's Tier-1 scores, or for other policies the estimated delivery time,
  backlog, free cores and latency of every eligible node), and afterwards what actually happened to the task;
* for every computing node, its busy cores, queue length and up/down state over time, and the time each task
  started and finished on it;
* the bytes sent over every link over time.

``simulation:decision_trace`` runs one or more algorithms on the same generated workload with a tracer and
packages the decisions, per-node and per-link time series, a Gantt window, and a comparison of outcomes.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

import numpy as np
from pydantic import Field, model_validator

from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, PluginNotFoundError, get_registry, register
from smartagri_core.sim.engine import Simulator
from smartagri_core.sim.metrics import compute_metrics, node_stats
from smartagri_core.sim.policies import DEFER
from smartagri_core.sim.runner import ScenarioParams, _clean, _environment
from smartagri_core.sim.sweep import parse_algorithm
from smartagri_core.sim.workload import Task, generate_trace
from smartagri_core.status import CapabilityStatus, DataOrigin


def _r(x: float, nd: int = 4) -> float | None:
    return None if x is None or not math.isfinite(x) else round(float(x), nd)


MAX_CANDIDATES = 8
MAX_BARS = 3000


def _top(rows: list[dict[str, Any]], chosen: list[str]) -> list[dict[str, Any]]:
    """The best ``MAX_CANDIDATES`` rows, plus any chosen node ranked lower."""
    top = rows[:MAX_CANDIDATES]
    extra = [r for r in rows[MAX_CANDIDATES:] if r["node"] in chosen]
    return top + extra


def candidate_rows(placement: Any, task: Task, view: Any) -> list[dict[str, Any]]:
    """What the policy weighed for this task. Policies may provide ``candidates``; otherwise the generic table."""
    if hasattr(placement, "candidates"):
        rows = placement.candidates(task, view)
        return [{k: (_r(v) if isinstance(v, float) else v) for k, v in row.items()} for row in rows]
    rows = []
    for n in view.eligible(task):
        rows.append(
            {
                "node": n.id,
                "layer": str(n.layer),
                "finish_in_s": _r(view.estimate_finish(task, n.id) - view.now),
                "backlog_s": _r(view.backlog_s(n.id)),
                "free_cores": view.free_cores(n.id),
                "latency_ms": _r(1000 * view.path_latency(task.source, n.id), 2),
            }
        )
    rows.sort(key=lambda r: (r["finish_in_s"] if r["finish_in_s"] is not None else math.inf, r["node"]))
    return rows


class DecisionTracer:
    def __init__(self, tasks_total: int, limit: int) -> None:
        self.every = max(1, math.ceil(tasks_total / max(limit, 1)))
        self.limit = limit
        self.decisions: dict[int, dict[str, Any]] = {}
        self.states: dict[str, list[tuple[float, int, int, bool]]] = defaultdict(list)
        self.intervals: list[list[Any]] = []  # node, task, class, urgent, start, end, interrupted
        self._open: dict[tuple[str, int], int] = {}
        self.link_bytes: list[tuple[float, str, float]] = []

    def _want(self, task: Task) -> bool:
        return (
            task.id >= 0
            and task.id % self.every == 0
            and (task.id in self.decisions or len(self.decisions) < self.limit)
        )

    def _entry(self, task: Task) -> dict[str, Any]:
        if task.id not in self.decisions:
            self.decisions[task.id] = {
                "task": task.id,
                "class": task.cls,
                "priority": task.priority,
                "urgent": task.urgent,
                "source": task.source,
                "arrival_s": _r(task.arrival_s, 3),
                "deadline_s": _r(task.deadline_s, 3),
                "fresh_deadline_s": _r(task.effective_deadline - task.arrival_s, 3),
                "length_mi": _r(task.length_mi, 1),
                "attempts": [],
            }
        return self.decisions[task.id]

    def deferred(self, task: Task, now: float) -> None:
        if self._want(task):
            self._entry(task)["attempts"].append({"time_s": _r(now, 3), "mode": "deferred to batch window"})

    def online(self, task: Task, decision: Any, view: Any, placement: Any) -> None:
        if not self._want(task):
            return
        chosen = [d for d in (decision if isinstance(decision, (list, tuple)) else [decision]) if d is not None]
        self._entry(task)["attempts"].append(
            {
                "time_s": _r(view.now, 3),
                "mode": "online",
                "chosen": chosen,
                "rule": getattr(placement, "criterion", ""),
                "candidates": _top(candidate_rows(placement, task, view), chosen),
                "eligible": len(view.eligible(task)),
            }
        )

    def batch(self, tasks: list[Task], mapping: dict[int, Any], view: Any, placement: Any) -> None:
        rule = getattr(placement, "batch_criterion", "batch window")
        for task in tasks:
            if not self._want(task):
                continue
            node = mapping.get(task.id)
            self._entry(task)["attempts"].append(
                {
                    "time_s": _r(view.now, 3),
                    "mode": "batch window" if node != DEFER else "held for the next window",
                    "chosen": [] if node in (None, DEFER) else [node],
                    "rule": rule,
                    "window_tasks": len(tasks),
                    # Generic estimates at the window (the batch method itself weighs whole assignments).
                    "candidates": _top(candidate_rows(_Generic(), task, view), [] if node in (None, DEFER) else [node]),
                }
            )

    def state(self, node: str, t: float, busy: int, queue: int, up: bool) -> None:
        self.states[node].append((t, busy, queue, up))

    def start(self, node: str, task_id: int, task: Task, t: float) -> None:
        self._open[(node, task_id)] = len(self.intervals)
        self.intervals.append([node, task_id, task.cls, task.urgent, t, None, False])

    def finish(self, node: str, task_id: int, t: float) -> None:
        i = self._open.pop((node, task_id), None)
        if i is not None:
            self.intervals[i][5] = t

    def interrupt(self, node: str, task_ids: list[int], t: float) -> None:
        for tid in task_ids:
            i = self._open.pop((node, tid), None)
            if i is not None:
                self.intervals[i][5], self.intervals[i][6] = t, True

    def transfer(self, t: float, hops: Any, size: float) -> None:
        for h in hops:
            self.link_bytes.append((t, f"{h.a}–{h.b}", size))


class _Generic:
    """Stand-in placement that has no ``candidates`` method, so the generic table is used."""


def _step_series(points: list[tuple[float, float]], horizon: float, bins: int) -> list[float]:
    """Time average per bin of a step function given as (time, value) changes, starting at value 0."""
    width = horizon / bins
    acc = np.zeros(bins)
    pts = sorted(points, key=lambda p: p[0])
    t_prev, v_prev = 0.0, 0.0
    for t, v in [*pts, (horizon, 0.0)]:
        t = min(t, horizon)
        if t > t_prev and v_prev:
            b0, b1 = int(t_prev // width), min(int(math.ceil(t / width)), bins)
            for b in range(b0, b1):
                lo, hi = max(t_prev, b * width), min(t, (b + 1) * width)
                if hi > lo:
                    acc[b] += v_prev * (hi - lo)
        t_prev, v_prev = max(t_prev, t), v
    return [round(float(x / width), 4) for x in acc]


def timelines(sim: Simulator, tracer: DecisionTracer, bins: int) -> dict[str, Any]:
    horizon = max(sim.now, 1e-9)
    nodes = []
    for row in node_stats(sim):
        nid = row["id"]
        spec = sim.topology.node[nid]
        states = tracer.states.get(nid, [])
        cores = max(spec.cores, 1)
        util = _step_series([(t, b / cores) for t, b, _, _ in states], horizon, bins)
        queue = _step_series([(t, float(q)) for t, _, q, _ in states], horizon, bins)
        down = _step_series([(t, 0.0 if up else 1.0) for t, _, _, up in states], horizon, bins)
        power = [
            round((1 - d) * (spec.p_idle_w + (spec.p_max_w - spec.p_idle_w) * u), 3)
            for u, d in zip(util, down, strict=True)
        ]
        nodes.append({**row, "util": util, "queue": queue, "down": down, "power_w": power})
    width = horizon / bins
    per_link: dict[str, np.ndarray] = defaultdict(lambda: np.zeros(bins))
    for t, key, size in tracer.link_bytes:
        per_link[key][min(int(t // width), bins - 1)] += size
    bw = {f"{lk.a}–{lk.b}": lk for lk in sim.topology.links}
    links = []
    for key, arr in per_link.items():
        lk = bw.get(key)
        mbps = arr * 8 / width / 1e6
        links.append(
            {
                "link": key,
                "kind": lk.kind if lk else "",
                "bandwidth_mbps": lk.bandwidth_mbps if lk else None,
                "mbps": [round(float(x), 4) for x in mbps],
                "total_mb": round(float(arr.sum() / 1e6), 4),
                "peak_share": _r(float(mbps.max() / lk.bandwidth_mbps), 4) if lk else None,
            }
        )
    links.sort(key=lambda link: -link["total_mb"])
    return {"bin_s": width, "horizon_s": horizon, "nodes": nodes, "links": links[:40]}


def fill_outcomes(sim: Simulator, tracer: DecisionTracer) -> list[dict[str, Any]]:
    out = []
    for tid in sorted(tracer.decisions):
        d = tracer.decisions[tid]
        rec = sim.records[tid]
        resp = rec.response_s
        d["outcome"] = {
            "status": rec.status,
            "reason": rec.reason,
            "node": rec.node,
            "response_s": _r(resp, 4) if resp is not None else None,
            "deadline_met": rec.deadline_met,
            "fresh": bool(rec.delivered_s is not None and rec.delivered_s <= rec.task.effective_deadline + 1e-9),
            "replicas": len(sim._replicas_of.get(tid, [])),
        }
        out.append(d)
    return out


def decision_summary(decisions: list[dict[str, Any]]) -> dict[str, Any]:
    online = [(d, a) for d in decisions for a in d["attempts"] if a["mode"] == "online" and a.get("candidates")]
    fastest = later = late = 0
    extra: list[float] = []
    errors: list[float] = []  # estimated minus actual response, where the task ran once where it was placed
    for d, a in online:
        rows = a["candidates"]
        finishes = [r["finish_in_s"] for r in rows if r.get("finish_in_s") is not None]
        chosen = next((r for r in rows if a["chosen"] and r["node"] == a["chosen"][0]), None)
        if not finishes or chosen is None or chosen.get("finish_in_s") is None:
            continue
        best = min(finishes)
        if chosen["finish_in_s"] <= best + 1e-9:
            fastest += 1
        else:
            later += 1
            extra.append(chosen["finish_in_s"] - best)
        remaining = d["fresh_deadline_s"] - (a["time_s"] - d["arrival_s"])
        if chosen["finish_in_s"] > remaining + 1e-9:
            late += 1
        out = d.get("outcome") or {}
        if (
            len(d["attempts"]) == 1
            and out.get("status") == "completed"
            and out.get("node") == chosen["node"]
            and not out.get("replicas")
            and out.get("response_s") is not None
        ):
            errors.append(a["time_s"] - d["arrival_s"] + chosen["finish_in_s"] - out["response_s"])
    n = fastest + later
    met = [d["outcome"]["deadline_met"] for d in decisions if "outcome" in d]
    return {
        "traced": len(decisions),
        "online": n,
        "batch": sum(1 for d in decisions for a in d["attempts"] if a["mode"] == "batch window"),
        "chose_fastest_share": _r(fastest / n, 4) if n else None,
        "mean_extra_s_when_not_fastest": _r(float(np.mean(extra)), 4) if extra else None,
        "late_at_decision_share": _r(late / n, 4) if n else None,
        "median_estimate_error_s": _r(float(np.median(errors)), 4) if errors else None,
        "estimate_checked": len(errors),
        "deadline_met_share": _r(sum(met) / len(met), 4) if met else None,
    }


class TraceParams(ScenarioParams):
    algorithms: list[str] = Field(
        default_factory=lambda: ["aura", "mct"],
        min_length=1,
        max_length=4,
        description="Placements (placement@discipline).",
    )
    traced_tasks: int = Field(200, ge=20, le=3000, description="Decisions recorded per algorithm (evenly spread).")
    bins: int = Field(120, ge=20, le=600, description="Time steps in the resource charts.")
    gantt_start_s: float | None = Field(None, ge=0, description="Start of the task timeline window (empty: automatic).")
    gantt_width_s: float = Field(120.0, gt=0, le=3600, description="Width of the task timeline window.")
    seed: int = Field(1, ge=0)

    @model_validator(mode="after")
    def _check(self) -> TraceParams:
        reg = get_registry()
        reg.ensure_loaded()
        if len(set(self.algorithms)) != len(self.algorithms):
            raise ValueError("Each algorithm may appear only once")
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


@register(
    kind=PluginKind.SIMULATION,
    key="decision_trace",
    name="Simulation: decision trace and resource timeline",
    version="1.0.0",
    status=CapabilityStatus.IMPLEMENTED,
    summary="Records why each placement policy put sampled tasks where it did, and every node's load over time.",
    description=(
        "Runs each algorithm on the same generated workload with a tracer that does not change the results: the "
        "candidate table behind each sampled decision and the task's outcome, per-node utilisation, queue length, "
        "power and down time, per-link traffic, a task timeline (Gantt) window and a comparison of outcomes on the "
        "same tasks."
    ),
    params=TraceParams,
    layers=["edge", "fog", "cloud"],
    outputs=["Decision trace", "Node and link time series", "Task timeline", "Outcome comparison"],
    phase=7,
    tags=["simulation", "xai", "scheduling"],
)
class DecisionTrace:
    def __init__(self, params: TraceParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        p = self.p
        reg = get_registry()
        topo, spec, settings = p.build()
        trace = generate_trace(spec, topo, p.seed)
        runs: dict[str, Any] = {}
        events = p.scenario_events()
        start = p.gantt_start_s
        if start is None:
            start = max(0.0, float(events[0]["start_s"]) - 10.0) if events else 0.0
        for i, alg in enumerate(p.algorithms):
            placement_key, discipline_key = parse_algorithm(alg)
            placement = reg.create(f"placement:{placement_key}")
            discipline = reg.create(f"queue_discipline:{discipline_key}")
            sim = Simulator(topo, trace, placement, discipline, settings, seed=p.seed)
            tracer = DecisionTracer(len(trace.tasks), p.traced_tasks)
            sim.tracer = tracer

            def prog(f: float, m: str = "", i: int = i, alg: str = alg) -> None:
                progress((i + f) / len(p.algorithms), f"{alg}: {m}")

            sim.run(prog)
            decisions = fill_outcomes(sim, tracer)
            end = start + p.gantt_width_s
            bars = [
                {
                    "node": iv[0],
                    "task": iv[1],
                    "class": iv[2],
                    "urgent": iv[3],
                    "start_s": _r(iv[4], 4),
                    "end_s": _r(iv[5] if iv[5] is not None else sim.now, 4),
                    "interrupted": iv[6],
                    "met": sim.records[iv[1]].deadline_met if iv[1] in sim.records else None,
                }
                for iv in tracer.intervals
                if iv[4] < end and (iv[5] if iv[5] is not None else sim.now) > start
            ]
            truncated = len(bars) > MAX_BARS
            bars = bars[:MAX_BARS]
            runs[alg] = {
                "placement": placement_key,
                "discipline": discipline_key,
                "rule": getattr(placement, "criterion", "") or getattr(placement, "batch_criterion", ""),
                "batch_rule": getattr(placement, "batch_criterion", None),
                "metrics": _clean(compute_metrics(sim)),
                "decisions": decisions,
                "decision_summary": decision_summary(decisions),
                "timeline": timelines(sim, tracer, p.bins),
                "gantt": {"start_s": start, "end_s": end, "bars": bars, "truncated": truncated},
                "sample_every": tracer.every,
            }
        names = {a: reg.get(f"placement:{parse_algorithm(a)[0]}").name for a in p.algorithms}
        comparison = None
        if len(p.algorithms) >= 2:
            a, b = p.algorithms[0], p.algorithms[1]
            da = {d["task"]: d for d in runs[a]["decisions"]}
            db = {d["task"]: d for d in runs[b]["decisions"]}
            common = sorted(set(da) & set(db))
            counts = {"both": 0, "only_a": 0, "only_b": 0, "neither": 0}
            differ = []
            for t in common:
                ma, mb = da[t]["outcome"]["deadline_met"], db[t]["outcome"]["deadline_met"]
                key = "both" if ma and mb else "only_a" if ma else "only_b" if mb else "neither"
                counts[key] += 1
                if ma != mb and len(differ) < 60:
                    differ.append(
                        {
                            "task": t,
                            "class": da[t]["class"],
                            "priority": da[t]["priority"],
                            "a_node": da[t]["outcome"]["node"],
                            "b_node": db[t]["outcome"]["node"],
                            "a_response_s": da[t]["outcome"]["response_s"],
                            "b_response_s": db[t]["outcome"]["response_s"],
                            "deadline_s": da[t]["deadline_s"],
                            "a_met": ma,
                        }
                    )
            comparison = {"a": a, "b": b, "tasks": len(common), "counts": counts, "differing": differ}
        first = runs[p.algorithms[0]]
        return {
            "data_origin": str(DataOrigin.SYNTHETIC),
            "kind": "simulation.trace",
            "title": "Decision trace and resource timeline",
            "params": p.model_dump(mode="json"),
            "provenance": {"topology_sha256": topo.sha256, "trace_sha256": trace.sha256, **_environment()},
            "names": names,
            "algorithms": p.algorithms,
            "scenario_events": events,
            "runs": runs,
            "comparison": comparison,
            "notes": [
                f"Every {first['sample_every']}th task (by id) was traced, up to {p.traced_tasks} per algorithm, "
                "the same tasks for every algorithm. Tracing does not change the simulation.",
                "Candidate tables show what the policy weighed at the moment of decision; for batch methods they show "
                "generic estimates at the window, because the method weighs whole assignments, not single tasks.",
                "All values come from the simulator with a synthetic workload.",
            ],
            "summary": {
                "algorithms": len(p.algorithms),
                "tasks": len(trace.tasks),
                **{f"{a}_deadline_success": runs[a]["metrics"].get("deadline_success_rate") for a in p.algorithms},
            },
        }
