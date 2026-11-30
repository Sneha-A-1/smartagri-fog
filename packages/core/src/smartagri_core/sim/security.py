"""Security-aware scheduling: data sensitivity, node trust, encryption cost, and a placement wrapper.

The model (assumptions, all editable and recorded with every result):

* Each **node** belongs to an owner whose trust level, as seen by the farm a task comes from, depends on its
  layer: that farm's own edge devices ("farm", 3), other farms' edge devices ("neighbour", cooperative, 2 by
  default), the regional cooperative's fog servers ("cooperative", 2) and a public cloud provider ("public", 1).
  Gateways are on their farm's network. Farms are recognised from node ids ("farm3-edge-1", "farm3-gw-2").
* Each **task class** has a sensitivity: "open" (any node), "internal" (cooperative or better) or "private"
  (farm only). A task is **exposed in processing** when it runs on a node less trusted than it requires; only
  placement can prevent that, because the node must decrypt data to process it.
* A **link** is as trusted as the less trusted of its two ends. Data that crosses a link less trusted than the
  task requires is **exposed in transit** unless it is encrypted. Encryption costs time at both ends:
  bytes ÷ the AES-256-GCM throughput of the encrypting and decrypting devices.

Modes, applied to any base placement policy:

* ``none``: the base policy as it is (security-unaware).
* ``encrypt``: the base policy; data is encrypted wherever it crosses a less-trusted link.
* ``strict``: only nodes trusted enough for the task are offered to the base policy; a task with no such node
  available fails. Data is also encrypted wherever it crosses a less-trusted link: a trusted node can still be
  reached through an untrusted network (in the farm topology, two fog servers connect through the cloud).
* ``adaptive``: as ``strict``, but if the base policy's trusted choice is predicted to miss the task's effective
  deadline, the trusted node predicted to deliver first is tried; only if no trusted node is predicted on time
  and a less-trusted one is, the less-trusted node predicted to deliver first is used.
"""

from __future__ import annotations

import math
import re
import time
from collections import Counter
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field, field_validator

from smartagri_core.sim.policies import DEFER, ClusterView, Placement
from smartagri_core.sim.topology import Layer, Topology
from smartagri_core.sim.workload import Task

TRUST_LEVELS = {"public": 1, "cooperative": 2, "farm": 3}
SENSITIVITY_LEVELS = {"open": 1, "internal": 2, "private": 3}
Mode = Literal["none", "encrypt", "strict", "adaptive"]
MODES: tuple[Mode, ...] = ("none", "encrypt", "strict", "adaptive")

DEFAULT_TRUST = {"edge": "farm", "neighbour_edge": "cooperative", "fog": "cooperative", "cloud": "public"}
_FARM = re.compile(r"^(farm\d+)-")
DEFAULT_SENSITIVITY = {
    "irrigation_decision": "internal",  # one farm's operational data
    "soil_moisture_analysis": "internal",
    "leaf_disease_detection": "private",  # photos of fields; a disease report can move prices and land values
    "sensor_aggregation": "open",  # aggregated, not attributable to a farm
    "yield_prediction": "private",  # commercially sensitive
}
# AES-256 on a Raspberry Pi 4 (Cortex-A72, no ARMv8 crypto extensions): about 30 MB/s in OpenSSL's own benchmark
# (334,189 blocks of 256 bytes in 2.88 s; github.com/openssl/openssl/issues/11377). Fog and cloud servers have AES
# instructions, so the study uses the AES-256-GCM speed measured on the computer that runs it.
EDGE_AES_MBPS = 30.0


def measure_aes_gcm_mbps(megabytes: int = 1, repeats: int = 20) -> float | None:
    """AES-256-GCM throughput (MB/s, one direction: the mean of encrypting and decrypting) on this computer."""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:  # pragma: no cover - cryptography is a dependency
        return None
    import os

    aes = AESGCM(AESGCM.generate_key(bit_length=256))
    data, nonce = os.urandom(megabytes << 20), os.urandom(12)
    aes.decrypt(nonce, aes.encrypt(nonce, data, None), None)
    times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        aes.decrypt(nonce, aes.encrypt(nonce, data, None), None)
        times.append((time.perf_counter() - t0) / 2)
    return megabytes / float(np.median(times))


class SecuritySettings(BaseModel):
    trust: dict[str, Literal["public", "cooperative", "farm"]] = Field(
        default_factory=lambda: dict(DEFAULT_TRUST),
        description="Trust per owner: the task's own farm edge, other farms' edges, fog, cloud.",
    )
    sensitivity: dict[str, Literal["open", "internal", "private"]] = Field(
        default_factory=lambda: dict(DEFAULT_SENSITIVITY),
        description="Sensitivity per task class; classes not listed are 'internal'.",
    )
    aes_mbps: dict[str, float] = Field(
        default_factory=lambda: {"edge": EDGE_AES_MBPS},
        description="AES-256-GCM throughput per layer (MB/s); layers not listed use the speed measured here.",
    )

    @field_validator("trust")
    @classmethod
    def _layers(cls, v: dict[str, str]) -> dict[str, str]:
        bad = set(v) - {"edge", "neighbour_edge", "fog", "cloud"}
        if bad:
            raise ValueError(f"Unknown layer(s): {', '.join(sorted(bad))}")
        return {**DEFAULT_TRUST, **v}

    @field_validator("aes_mbps")
    @classmethod
    def _positive(cls, v: dict[str, float]) -> dict[str, float]:
        if any(x <= 0 for x in v.values()):
            raise ValueError("AES throughput must be positive")
        return v


class SecurityModel:
    def __init__(self, topology: Topology, s: SecuritySettings, measured_mbps: float | None) -> None:
        self.s = s
        self.layer = {n.id: n.layer for n in topology.nodes}
        self.farm = {n.id: (m.group(1) if (m := _FARM.match(n.id)) else None) for n in topology.nodes}
        self.measured = measured_mbps or 1000.0
        self._link_cache: dict[tuple[str | None, str, str], int] = {}

    def node_trust(self, node_id: str, farm: str | None = None) -> int:
        """Trust of a node as seen from ``farm`` (the farm a task comes from)."""
        layer = self.layer[node_id]
        if layer in (Layer.IOT, Layer.EDGE):
            own = farm is None or self.farm[node_id] is None or self.farm[node_id] == farm
            if layer == Layer.IOT:
                return TRUST_LEVELS["farm"] if own else TRUST_LEVELS[self.s.trust["neighbour_edge"]]
            return TRUST_LEVELS[self.s.trust["edge" if own else "neighbour_edge"]]
        return TRUST_LEVELS[self.s.trust[str(layer)]]

    def task_farm(self, task: Task) -> str | None:
        return self.farm.get(task.source)

    def task_node_trust(self, task: Task, node_id: str) -> int:
        return self.node_trust(node_id, self.task_farm(task))

    def required(self, task: Task) -> int:
        return SENSITIVITY_LEVELS[self.s.sensitivity.get(task.cls, "internal")]

    def allowed(self, task: Task, node_id: str) -> bool:
        return self.task_node_trust(task, node_id) >= self.required(task)

    def link_trust(self, a: str, b: str, farm: str | None) -> int:
        key = (farm, a, b)
        if key not in self._link_cache:
            self._link_cache[key] = min(self.node_trust(a, farm), self.node_trust(b, farm))
        return self._link_cache[key]

    def mbps(self, node_id: str) -> float:
        layer = "edge" if self.layer[node_id] in (Layer.IOT, Layer.EDGE) else str(self.layer[node_id])
        return self.s.aes_mbps.get(layer, self.measured)

    def path_trust(self, path: list[str], farm: str | None) -> int:
        if len(path) < 2:
            return TRUST_LEVELS["farm"]
        return min(self.link_trust(a, b, farm) for a, b in zip(path, path[1:], strict=False))

    def crypto_s(self, size_bytes: float, encryptor: str, decryptor: str) -> float:
        mb = size_bytes / 1e6
        return mb / self.mbps(encryptor) + mb / self.mbps(decryptor)


def finish_estimate(view: ClusterView, task: Task, node_id: str) -> float:
    """Delivery estimate for the deadline check: no wait if a core is free now, otherwise the committed backlog.
    (The shared fluid estimate spreads all committed work over every core and overstates waits on idle nodes.)"""
    spec = next(n for n in view.nodes if n.id == node_id)
    wait = 0.0 if view.free_cores(node_id) > 0 else view.backlog_s(node_id)
    tx_in = view.transfer_time(task.source, node_id, task.input_bytes)
    tx_out = view.transfer_time(node_id, task.source, task.output_bytes) if task.result_to_source else 0.0
    return view.now + tx_in + wait + task.length_mi / spec.mips + tx_out


class SecurityHook:
    """Attached to the simulator: adds encryption time on the way and records exposure per task."""

    def __init__(self, model: SecurityModel, view: ClusterView, encrypt: bool) -> None:
        self.m, self.view, self.encrypt = model, view, encrypt
        self.sent: dict[int, dict[str, Any]] = {}  # first copy of each task
        self.crypto_s = 0.0
        self.paths: dict[tuple[str, str, str | None], tuple[list[str], int]] = {}

    def _path(self, src: str, dst: str, farm: str | None) -> tuple[list[str], int]:
        key = (src, dst, farm)
        if key not in self.paths:
            path = self.view.path_nodes(src, dst)
            self.paths[key] = (path, self.m.path_trust(path, farm))
        return self.paths[key]

    def _boundary(self, path: list[str], req: int, farm: str | None) -> str:
        """The last device before data first crosses a link less trusted than ``req`` (it encrypts or decrypts)."""
        for a, b in zip(path, path[1:], strict=False):
            if self.m.link_trust(a, b, farm) < req:
                return a
        return path[-1]

    def input_delay(self, task: Task, node_id: str, replica: bool = False) -> float:
        req, farm = self.m.required(task), self.m.task_farm(task)
        path, ptrust = self._path(task.source, node_id, farm)
        needs = ptrust < req
        enc = needs and self.encrypt
        extra = 0.0
        if enc:
            extra = self.m.crypto_s(task.input_bytes, self._boundary(path, req, farm), node_id)
            self.crypto_s += extra
        if task.id not in self.sent:
            self.sent[task.id] = {
                "required": req,
                "node_trust": self.m.task_node_trust(task, node_id),
                "transit_needs": needs,
                "encrypted": enc,
                "crypto_s": extra,
                "node": node_id,
            }
        if replica and self.m.task_node_trust(task, node_id) < req:
            self.sent[task.id]["replica_exposed"] = True
        return extra

    def output_delay(self, task: Task, node_id: str) -> float:
        req, farm = self.m.required(task), self.m.task_farm(task)
        path, ptrust = self._path(task.source, node_id, farm)
        if ptrust < req and self.encrypt:
            # the node encrypts the result; the trusted device at the boundary on the source side decrypts it
            extra = self.m.crypto_s(task.output_bytes, node_id, self._boundary(path, req, farm))
            self.crypto_s += extra
            if task.id in self.sent:
                self.sent[task.id]["crypto_s"] += extra
            return extra
        return 0.0


class _TrustedView:
    """A ClusterView that offers only the nodes trusted enough for each task."""

    def __init__(self, view: ClusterView, model: SecurityModel) -> None:
        self._view, self._m = view, model

    def eligible(self, task: Task):  # noqa: ANN201
        return [n for n in self._view.eligible(task) if self._m.allowed(task, n.id)]

    def __getattr__(self, name: str) -> Any:
        return getattr(self._view, name)


def _first(decision: Any) -> str | None:
    if isinstance(decision, (list, tuple)):
        return decision[0] if decision else None
    return decision


class SecurityAwarePlacement(Placement):
    """Wraps any placement policy with one of the four security modes."""

    def __init__(self, base: Placement, mode: Mode, model: SecurityModel) -> None:
        self.base, self.mode, self.m = base, mode, model
        self.batch = getattr(base, "batch", False)
        self.hybrid = getattr(base, "hybrid", False)
        self.decisions: Counter[str] = Counter()

    def reset(self, view: ClusterView, rng: np.random.Generator) -> None:
        super().reset(view, rng)
        self.base.reset(view, rng)
        self.trusted = _TrustedView(view, self.m)

    def defer(self, task: Task) -> bool:
        return self.base.defer(task)

    def _keep_allowed(self, task: Task, decision: Any, view: ClusterView) -> Any:
        """Drop disallowed copies; if the primary is disallowed, the fastest allowed node instead (or None)."""
        nodes = decision if isinstance(decision, (list, tuple)) else ([decision] if decision else [])
        ok = [n for n in nodes if n and self.m.allowed(task, n)]
        if nodes and (not ok or ok[0] != nodes[0]):
            self.decisions["overridden"] += 1
            options = self.trusted.eligible(task)
            if not options:
                return None
            best = min(options, key=lambda n: finish_estimate(view, task, n.id)).id
            ok = [best] + [n for n in ok if n != best]
        if not ok:
            return None
        return ok if isinstance(decision, (list, tuple)) else ok[0]

    def place(self, task: Task, view: ClusterView) -> Any:
        if self.mode in ("none", "encrypt"):
            return self.base.place(task, view)
        if self.m.required(task) <= 1:
            return self.base.place(task, view)
        trusted = self._keep_allowed(task, self.base.place(task, self.trusted), view)
        if self.mode == "strict":
            if trusted is None:
                self.decisions["no_trusted_node"] += 1
            return trusted
        primary = _first(trusted)
        deadline = task.effective_deadline
        mine = finish_estimate(view, task, primary) if primary is not None else math.inf
        if mine <= deadline:
            self.decisions["trusted"] += 1
            return trusted
        # The base policy is asked only once per task (asking again would repeat its side effects, such as
        # AURA's arrival counts). First another trusted node that is predicted on time, then the less-trusted
        # node predicted to deliver first.
        trusted_ids = [n.id for n in self.trusted.eligible(task)]
        if trusted_ids:
            alt = min(trusted_ids, key=lambda n: finish_estimate(view, task, n))
            est = finish_estimate(view, task, alt)
            if est <= deadline:
                self.decisions["other_trusted"] += 1
                return alt
            mine = min(mine, est)
        others = [n.id for n in view.eligible(task) if not self.m.allowed(task, n.id)]
        if others:
            best = min(others, key=lambda n: finish_estimate(view, task, n))
            est = finish_estimate(view, task, best)
            if est <= deadline and est < mine:
                self.decisions["untrusted_for_deadline"] += 1
                return best
        self.decisions["trusted_late"] += 1
        return trusted

    def place_batch(self, tasks: list[Task], view: ClusterView) -> dict[int, str]:
        if self.mode in ("none", "encrypt"):
            return self.base.place_batch(tasks, view)
        mapping = self.base.place_batch(tasks, self.trusted)  # batch windows: adaptive behaves as strict
        out = {}
        for t in tasks:
            node = mapping.get(t.id)
            out[t.id] = node if node == DEFER else self._keep_allowed(t, node, view)
        return out


def exposure_metrics(hook: SecurityHook, records: dict[int, Any]) -> dict[str, Any]:
    """Shares over every task of the trace that needs more than open access (required level 2 or 3), including
    tasks that were never sent because no trusted node was available (they count as missed, not exposed)."""
    tasks = [r for tid, r in records.items() if tid >= 0 and r.replica_of is None]
    rows = []
    for r in tasks:
        sent = hook.sent.get(r.task.id)
        rows.append(
            {
                "required": hook.m.required(r.task),
                "exposed": bool(sent) and sent["node_trust"] < sent["required"],
                "plain": bool(sent) and sent["transit_needs"] and not sent["encrypted"],
                "encrypted": bool(sent) and sent["encrypted"],
                "crypto_s": sent["crypto_s"] if sent else 0.0,
                "unplaced": sent is None,
                "met": r.deadline_met,
            }
        )
    sens = [x for x in rows if x["required"] >= 2]
    n = len(sens)
    n_enc = sum(x["encrypted"] for x in sens)
    by_level: dict[str, dict[str, float | int | None]] = {}
    for name, lvl in SENSITIVITY_LEVELS.items():
        sub = [x for x in rows if x["required"] == lvl]
        by_level[name] = {
            "tasks": len(sub),
            "processing_exposed": _share(sum(x["exposed"] for x in sub), len(sub)),
            "deadline_met": _share(sum(x["met"] for x in sub), len(sub)),
            "unplaced": _share(sum(x["unplaced"] for x in sub), len(sub)),
        }
    return {
        "sensitive_tasks": n,
        "processing_exposure": _share(sum(x["exposed"] for x in sens), n),
        "transit_plain": _share(sum(x["plain"] for x in sens), n),
        "transit_encrypted": _share(n_enc, n),
        "unplaced": _share(sum(x["unplaced"] for x in sens), n),
        "crypto_s_total": round(hook.crypto_s, 6),
        "crypto_ms_per_encrypted_task": round(1000 * sum(x["crypto_s"] for x in sens if x["encrypted"]) / n_enc, 4)
        if n_enc
        else None,
        "by_sensitivity": by_level,
    }


def _share(k: float, n: int) -> float | None:
    return None if n == 0 else round(100.0 * k / n, 4)


def finite(x: float | None) -> float:
    return math.nan if x is None else float(x)
