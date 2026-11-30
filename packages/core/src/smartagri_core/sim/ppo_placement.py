"""PPO placement: a learned online scheduler trained with Proximal Policy Optimization in the simulator.

It sees the same scale-free (task, node) features as the DQN
(:func:`smartagri_core.sim.dqn_placement.candidate_features`) and gets the same reward per decision: +w if the task
met its deadline and -w otherwise (w is the priority weight), minus ``lambda_energy`` times the relative energy and
``lambda_cost`` times the relative cost of the chosen node.

**Training.** Each episode simulates ``episode_s`` seconds of a fresh workload from the evaluation's generator, with
seeds ``train_seed + episode``, disjoint from the small seeds experiments use. The policy samples a node for each task
(its own exploration; there is no epsilon); after the episode the rewards are known and the agent makes a PPO update
on that episode's decisions. Training is deterministic for given parameters, and a trained policy is cached per
(network, workload generator, settings, parameters). At evaluation the most probable node is chosen.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from smartagri_core.progress import ProgressReporter, null_progress
from smartagri_core.registry import PluginKind, get_registry, register
from smartagri_core.sched.batchopt import PRIORITY_WEIGHT
from smartagri_core.sched.ppo import PPOAgent, PPOConfig, Rollout
from smartagri_core.sim.dqn_placement import (
    DQN_BASELINES,
    DQN_METRICS,
    FEATURES,
    POLICY_NAMES,
    DQNParams,
    candidate_features,
)
from smartagri_core.sim.engine import SimSettings, simulate
from smartagri_core.sim.metrics import compute_metrics
from smartagri_core.sim.opt_benchmark import _clean
from smartagri_core.sim.policies import ALL_LAYERS, ClusterView, Placement
from smartagri_core.sim.runner import ScenarioParams, _environment
from smartagri_core.sim.topology import Topology
from smartagri_core.sim.workload import Task, WorkloadSpec, generate_trace
from smartagri_core.stats import compare, summarize
from smartagri_core.status import CapabilityStatus, DataOrigin

IMPL = CapabilityStatus.IMPLEMENTED
PPO_REF = (
    "Schulman, Wolski, Dhariwal, Radford & Klimov, Proximal policy optimization algorithms, arXiv:1707.06347 (2017)."
)
GAE_REF = "Schulman et al., High-dimensional continuous control using generalized advantage estimation, ICLR 2016."


class PPOParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episodes: int = Field(60, ge=1, le=5000, description="Training episodes, each on a fresh workload.")
    episode_s: float = Field(
        600.0,
        title="Episode length",
        ge=60,
        le=86_400,
        description="Simulated time per training episode.",
        json_schema_extra={"x-unit": "s"},
    )
    hidden: int = Field(32, ge=4, le=256, description="Neurons in each of the two hidden layers.")
    gamma: float = Field(0.5, ge=0.0, le=0.99, description="Discount on the value of the next decision.")
    lam: float = Field(0.9, title="GAE lambda", ge=0.0, le=1.0, json_schema_extra={"x-advanced": True})
    clip: float = Field(0.2, ge=0.01, le=0.5, description="PPO clipping of the probability ratio.")
    entropy: float = Field(0.01, ge=0.0, le=0.5, description="Entropy bonus (keeps exploring).")
    epochs: int = Field(
        4, ge=1, le=50, description="Passes over each episode's decisions.", json_schema_extra={"x-advanced": True}
    )
    minibatch: int = Field(256, ge=16, le=8192, json_schema_extra={"x-advanced": True})
    lr_policy: float = Field(1e-3, gt=0, le=0.1, json_schema_extra={"x-advanced": True})
    lr_value: float = Field(1e-3, gt=0, le=0.1, json_schema_extra={"x-advanced": True})
    lambda_energy: float = Field(0.1, ge=0, description="Reward penalty for relative energy of the chosen node.")
    lambda_cost: float = Field(0.1, ge=0, description="Reward penalty for relative cloud cost of the chosen node.")
    train_seed: int = Field(
        2_000_003,
        ge=0,
        description="First training-workload seed (episodes use train_seed + episode).",
        json_schema_extra={"x-advanced": True},
    )


def _config(p: PPOParams) -> PPOConfig:
    return PPOConfig(
        n_features=len(FEATURES),
        hidden=p.hidden,
        lr_policy=p.lr_policy,
        lr_value=p.lr_value,
        clip=p.clip,
        epochs=p.epochs,
        minibatch=p.minibatch,
        entropy=p.entropy,
        gamma=p.gamma,
        lam=p.lam,
    )


class _Actor(Placement):
    """Online placement driven by the PPO policy; samples and records decisions when training."""

    def __init__(self, agent: PPOAgent, rng: np.random.Generator | None = None) -> None:
        self.agent, self.rng = agent, rng
        self.decisions: list[tuple[int, np.ndarray, int, float, float]] = []
        self.greedy = 0

    def place(self, task: Task, view: ClusterView) -> str | None:
        ids, x = candidate_features(task, view)
        if not ids:
            return None
        a, logp, v = self.agent.act(x, self.rng)
        if self.rng is not None:
            self.decisions.append((task.id, x.astype(np.float32), a, logp, v))
            self.greedy += int(a == int(np.argmax(self.agent.probs(x))))
        return ids[a]


def _reward(rec, feats: np.ndarray, p: PPOParams) -> float:
    w = PRIORITY_WEIGHT.get(rec.task.priority, 1.0)
    base = w if rec.deadline_met else -w
    return base - p.lambda_energy * float(feats[8]) - p.lambda_cost * float(feats[9])


def train_ppo(
    topology: Topology,
    spec: WorkloadSpec,
    settings: SimSettings,
    p: PPOParams,
    progress: Callable[[float, str], None] | None = None,
) -> tuple[PPOAgent, list[dict[str, float]]]:
    reg = get_registry()
    agent = PPOAgent(_config(p), np.random.default_rng([p.train_seed, 1]))
    update_rng = np.random.default_rng([p.train_seed, 2])
    ep_spec = spec.model_copy(update={"duration_s": p.episode_s})
    history: list[dict[str, float]] = []
    for e in range(p.episodes):
        trace = generate_trace(ep_spec, topology, p.train_seed + e)
        actor = _Actor(agent, np.random.default_rng([p.train_seed, 3, e]))
        sim = simulate(topology, trace, actor, reg.create("queue_discipline:fcfs"), settings, seed=p.train_seed + e)
        decisions = sorted(actor.decisions, key=lambda d: sim.records[d[0]].task.arrival_s)
        ro = Rollout(
            feats=[d[1] for d in decisions],
            actions=[d[2] for d in decisions],
            logp=[d[3] for d in decisions],
            values=[d[4] for d in decisions],
            rewards=[_reward(sim.records[d[0]], d[1][d[2]], p) for d in decisions],
        )
        stats = agent.update(ro, update_rng)
        m = compute_metrics(sim)
        history.append(
            {
                "episode": e + 1,
                "epsilon": 1.0 - actor.greedy / max(1, len(decisions)),  # share of non-greedy (exploring) decisions
                "mean_reward": float(np.mean(ro.rewards)) if ro.rewards else float("nan"),
                "deadline_success_rate": m["deadline_success_rate"],
                "energy_dynamic_j": m["energy_dynamic_j"],
                "loss": stats["policy_loss"] + 0.5 * stats["value_loss"],
                "entropy": stats["entropy"],
                "clip_share": stats["clip_share"],
            }
        )
        if progress:
            progress((e + 1) / p.episodes, f"Training episode {e + 1} of {p.episodes}")
    return agent, history


_CACHE: dict[str, tuple[dict[str, list], list[dict[str, float]]]] = {}


def _cache_key(topology: Topology, spec: WorkloadSpec, settings: SimSettings, p: PPOParams) -> str:
    payload = json.dumps(
        [
            "ppo",
            topology.sha256,
            spec.model_dump(mode="json"),
            settings.model_dump(mode="json"),
            p.model_dump(mode="json"),
        ],
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def trained_policy(
    topology: Topology,
    spec: WorkloadSpec,
    settings: SimSettings,
    p: PPOParams,
    progress: Callable[[float, str], None] | None = None,
) -> tuple[PPOAgent, list[dict[str, float]]]:
    key = _cache_key(topology, spec, settings, p)
    if key not in _CACHE:
        agent, history = train_ppo(topology, spec, settings, p, progress)
        _CACHE[key] = (agent.state_dict(), history)
    state, history = _CACHE[key]
    agent = PPOAgent(_config(p), np.random.default_rng(0))
    agent.load(state)
    return agent, history


@register(
    kind=PluginKind.PLACEMENT,
    key="ppo",
    name="PPO (learned)",
    version="1.0.0",
    status=IMPL,
    summary="Online scheduler learned with Proximal Policy Optimization, trained on fresh simulated workloads.",
    description=(
        "A softmax policy over the eligible nodes, scored one node at a time by a small network over the DQN's "
        "scale-free features, trained with PPO's clipped objective, generalised advantage estimation and an entropy "
        "bonus on workloads with seeds disjoint from evaluation seeds; the most probable node is chosen. Needs a "
        "generated workload (it trains on new samples from the same generator)."
    ),
    references=[PPO_REF, GAE_REF],
    params=PPOParams,
    layers=ALL_LAYERS,
    tags=["baseline", "learned", "reinforcement-learning"],
    phase=7,
)
class PPOPlacement(Placement):
    criterion = "the most probable node under a policy learned with PPO on simulated workloads"

    def __init__(self, params: PPOParams | None = None) -> None:
        self.p = params or PPOParams()

    def reset(self, view: ClusterView, rng: np.random.Generator) -> None:
        super().reset(view, rng)
        topology, spec, settings = view.training_context()
        if spec is None:
            raise ValueError(
                "The PPO placement trains on fresh workloads from the workload generator, so it cannot run on a fixed "
                "trace (for example retrieval or dataset tasks)."
            )
        agent, _ = trained_policy(topology, spec, settings, self.p)
        self._inner = _Actor(agent)

    def place(self, task: Task, view: ClusterView) -> str | None:
        return self._inner.place(task, view)


@register(
    kind=PluginKind.OPTIMIZER,
    key="ppo",
    name="Proximal Policy Optimization",
    version="1.0.0",
    status=IMPL,
    summary="Policy-gradient learner (clipped surrogate, GAE, entropy bonus) in numpy, behind placement:ppo. No GPU.",
    description="The learner behind placement:ppo and the PPO training experiment.",
    references=[PPO_REF, GAE_REF],
    params=PPOParams,
    layers=["fog", "cloud"],
    tags=["baseline", "learned", "reinforcement-learning"],
    phase=7,
)
class PPOOptimizer:
    def __init__(self, params: PPOParams | None = None) -> None:
        self.p = params or PPOParams()

    def train(self, topology: Topology, spec: WorkloadSpec, settings: SimSettings):
        return train_ppo(topology, spec, settings, self.p)


class PPOTrainingParams(ScenarioParams, PPOParams):
    evaluation_replications: int = Field(
        10, ge=2, le=100, description="Held-out workloads the trained policy and the baselines are compared on."
    )
    base_seed: int = Field(1, title="Evaluation seed", ge=0, description="Evaluation workloads use base_seed + r.")
    include_dqn: bool = Field(True, description="Also train the DQN (its default settings) and compare it.")


@register(
    kind=PluginKind.SIMULATION,
    key="ppo_training",
    name="PPO training and evaluation",
    version="1.0.0",
    status=IMPL,
    summary="Trains the PPO scheduler on fresh workloads, then compares it with the DQN and online baselines.",
    description=(
        "Learning curve per episode, then a replicated comparison with the DQN, MCT, edge-ward, least-loaded and "
        "random placement on identical held-out workloads, with Friedman and Holm-corrected Wilcoxon tests."
    ),
    params=PPOTrainingParams,
    layers=["edge", "fog", "cloud"],
    outputs=["Learning curve", "Comparison with baselines", "Statistics"],
    phase=7,
    tags=["simulation", "learned", "experiment"],
)
class PPOTraining:
    def __init__(self, params: PPOTrainingParams) -> None:
        self.p = params

    def run(self, progress: ProgressReporter = null_progress) -> dict[str, Any]:
        from smartagri_core.sim.dqn_placement import trained_policy as dqn_policy

        p = self.p
        topo, spec, settings = p.build()
        ppo_p = PPOParams(**{k: getattr(p, k) for k in PPOParams.model_fields})
        t0 = time.perf_counter()
        share = 0.45 if p.include_dqn else 0.6
        _, history = trained_policy(topo, spec, settings, ppo_p, lambda f, m: progress(0.02 + share * f, m))
        train_s = time.perf_counter() - t0
        dqn_s = None
        if p.include_dqn:
            t0 = time.perf_counter()
            dqn_policy(topo, spec, settings, DQNParams(), lambda f, m: progress(0.47 + 0.15 * f, f"DQN: {m}"))
            dqn_s = time.perf_counter() - t0
        reg = get_registry()
        policies = ["ppo", *(["dqn"] if p.include_dqn else []), *DQN_BASELINES]
        names = {"ppo": "PPO (learned)", **POLICY_NAMES}
        per: dict[str, list[dict[str, float]]] = {k: [] for k in policies}
        total = p.evaluation_replications * len(policies)
        done = 0
        for r in range(p.evaluation_replications):
            seed = p.base_seed + r
            trace = generate_trace(spec, topo, seed)
            for k in policies:
                if k == "ppo":
                    placement = reg.create("placement:ppo", ppo_p.model_dump())
                else:
                    placement = reg.create(f"placement:{k}")
                sim = simulate(topo, trace, placement, reg.create("queue_discipline:fcfs"), settings, seed=seed)
                per[k].append(compute_metrics(sim))
                done += 1
                progress(0.62 + 0.36 * done / total, f"Evaluation run {done} of {total}")
        table = {k: {m: summarize([x[m] for x in per[k]]) for m in DQN_METRICS} for k in policies}
        stats = {
            m: compare({names[k]: [x[m] for x in per[k]] for k in policies}, higher_is_better=hib)
            for m, hib in (("deadline_success_rate", True), ("energy_dynamic_j", False), ("mean_response_s", False))
        }
        out = {
            "data_origin": str(DataOrigin.SYNTHETIC),
            "kind": "simulation.ppo_training",
            "learner": "ppo",
            "title": "PPO training and evaluation",
            "params": p.model_dump(mode="json"),
            "features": FEATURES,
            "history": history,
            "training_seconds": round(train_s, 2),
            "dqn_training_seconds": None if dqn_s is None else round(dqn_s, 2),
            "policies": policies,
            "names": {k: names[k] for k in policies},
            "metrics": DQN_METRICS,
            "table": table,
            "stats": stats,
            "provenance": {"topology_sha256": topo.sha256, **_environment()},
            "summary": {
                "episodes": p.episodes,
                "evaluation_replications": p.evaluation_replications,
                "final_training_deadline_rate": history[-1]["deadline_success_rate"],
                "learner_deadline_rate": table["ppo"]["deadline_success_rate"]["mean"],
                "verdict": stats["deadline_success_rate"]["verdict"],
            },
        }
        return _clean(out)
