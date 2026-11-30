"""Phase 7f: PPO learner and the learned PPO placement."""

from __future__ import annotations

import numpy as np
from smartagri_core import get_registry
from smartagri_core.sched.ppo import PPOAgent, PPOConfig, Rollout
from smartagri_core.sim.ppo_placement import PPOParams, train_ppo
from smartagri_core.sim.runner import ScenarioParams
from smartagri_core.status import CapabilityStatus


def _agent(entropy: float = 0.05) -> tuple[PPOAgent, np.random.Generator]:
    rng = np.random.default_rng(0)
    ag = PPOAgent(PPOConfig(n_features=5, hidden=8, clip=0.2, entropy=entropy), rng)
    for W in ag.policy.W:
        W += rng.normal(0, 0.5, W.shape)
    return ag, rng


def test_policy_gradient_matches_finite_differences() -> None:
    ag, rng = _agent()
    feats = [rng.normal(size=(int(rng.integers(2, 6)), 5)) for _ in range(12)]
    acts = np.array([int(rng.integers(len(f))) for f in feats])
    old = np.array([np.log(ag.probs(f)[a]) + rng.normal(0, 0.1) for f, a in zip(feats, acts, strict=True)])
    adv = rng.normal(size=12)
    _, grads, info = ag.policy_loss_grad(feats, acts, old, adv)
    assert info["entropy"] > 0
    checked = 0
    for P, G in zip(ag.policy.params(), grads, strict=True):
        for idx in [tuple(int(rng.integers(s)) for s in P.shape) for _ in range(4)]:
            o = P[idx]
            P[idx] = o + 1e-5
            lp, _, _ = ag.policy_loss_grad(feats, acts, old, adv)
            P[idx] = o - 1e-5
            lm, _, _ = ag.policy_loss_grad(feats, acts, old, adv)
            P[idx] = o
            num = (lp - lm) / 2e-5
            assert abs(num - G[idx]) <= 1e-6 + 1e-4 * abs(num)
            checked += 1
    assert checked == 24


def test_clipping_stops_the_gradient_outside_the_trust_region() -> None:
    ag, rng = _agent(entropy=0.0)
    f = [rng.normal(size=(3, 5))]
    a = np.array([0])
    logp = np.log(ag.probs(f[0])[0])
    _, g_in, _ = ag.policy_loss_grad(f, a, np.array([logp]), np.array([1.0]))
    _, g_out, info = ag.policy_loss_grad(f, a, np.array([logp - 1.0]), np.array([1.0]))  # ratio e > 1.2
    assert any(np.abs(g).sum() > 0 for g in g_in)
    assert info["clipped"] == 1 and all(np.abs(g).sum() == 0 for g in g_out)


def test_generalised_advantages() -> None:
    ag, _ = _agent()
    ro = Rollout(feats=[], actions=[], logp=[], values=[1.0, 2.0, 0.5], rewards=[1.0, 0.0, 2.0])
    g, lam = ag.cfg.gamma, ag.cfg.lam
    d2 = 2.0 - 0.5
    d1 = 0.0 + g * 0.5 - 2.0
    d0 = 1.0 + g * 2.0 - 1.0
    adv, ret = ag.advantages(ro)
    expected = [d0 + g * lam * (d1 + g * lam * d2), d1 + g * lam * d2, d2]
    assert np.allclose(adv, expected) and np.allclose(ret, adv + np.array([1.0, 2.0, 0.5]))


def test_training_is_deterministic_and_the_placement_runs() -> None:
    topo, spec, settings = ScenarioParams(farms=2, duration_s=300).build()
    p = PPOParams(episodes=3, episode_s=120)
    a1, h1 = train_ppo(topo, spec, settings, p)
    a2, h2 = train_ppo(topo, spec, settings, p)
    assert h1 == h2 and a1.state_dict() == a2.state_dict()
    assert [h["episode"] for h in h1] == [1, 2, 3] and all(0 <= h["epsilon"] <= 1 for h in h1)
    reg = get_registry()
    assert reg.get("placement:ppo").status is CapabilityStatus.IMPLEMENTED
    assert reg.get("optimizer:ppo").status is CapabilityStatus.IMPLEMENTED
    r = reg.create(
        "simulation:ppo_training",
        {
            "farms": 2,
            "duration_s": 300,
            "episodes": 2,
            "episode_s": 120,
            "evaluation_replications": 3,
            "include_dqn": False,
        },
    ).run()
    assert r["policies"] == ["ppo", "mct", "edge_ward", "least_loaded", "random"]
    assert 0 <= r["table"]["ppo"]["deadline_success_rate"]["mean"] <= 100
    assert "verdict" in r["stats"]["deadline_success_rate"]
