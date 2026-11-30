"""Proximal Policy Optimization (PPO) in pure numpy, sized for a laptop.

**Policy.** One small network scores each eligible node from the same (task, node) features as the DQN; a softmax
over the scores of the eligible nodes gives the probability of sending the task to each. Scoring nodes one at a time
keeps the policy independent of how many nodes are eligible.

**Value.** A second network estimates the value of a decision state from the mean, minimum and maximum of the
candidate features.

**Update** (Schulman et al., 2017). After each episode, advantages are computed with generalised advantage estimation
(GAE) over the episode's decisions in arrival order and normalised; the clipped surrogate objective with an entropy
bonus is maximised for a few epochs of shuffled minibatches, and the value network is fitted to the returns with the
squared error. Gradients are derived by hand (softmax over variable-size candidate sets) and applied with Adam.

Every source of randomness is a ``numpy.random.Generator`` passed in, so training is reproducible.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from smartagri_core.sched.dqn import MLP, Adam


@dataclass(frozen=True)
class PPOConfig:
    n_features: int
    hidden: int = 32
    lr_policy: float = 3e-4
    lr_value: float = 1e-3
    clip: float = 0.2
    epochs: int = 4
    minibatch: int = 256
    entropy: float = 0.01
    gamma: float = 0.5
    lam: float = 0.9
    max_grad_norm: float = 1.0


def state_of(feats: np.ndarray) -> np.ndarray:
    """Fixed-size summary of a decision: mean, minimum and maximum of every candidate feature."""
    return np.concatenate([feats.mean(axis=0), feats.min(axis=0), feats.max(axis=0)])


def _clip_norm(grads: list[np.ndarray], limit: float) -> list[np.ndarray]:
    norm = float(np.sqrt(sum(float((g * g).sum()) for g in grads)))
    return [g * (limit / norm) for g in grads] if norm > limit > 0 else grads


@dataclass
class Rollout:
    feats: list[np.ndarray]  # candidate features per decision
    actions: list[int]
    logp: list[float]
    values: list[float]
    rewards: list[float]


class PPOAgent:
    def __init__(self, cfg: PPOConfig, rng: np.random.Generator) -> None:
        self.cfg = cfg
        self.policy = MLP([cfg.n_features, cfg.hidden, cfg.hidden, 1], rng)
        self.value = MLP([3 * cfg.n_features, cfg.hidden, cfg.hidden, 1], rng)
        self.policy.W[-1] *= 0.01  # start close to uniform
        self.opt_p = Adam(self.policy.params(), cfg.lr_policy)
        self.opt_v = Adam(self.value.params(), cfg.lr_value)

    def probs(self, feats: np.ndarray) -> np.ndarray:
        s = self.policy.forward(np.asarray(feats, dtype=float))
        e = np.exp(s - s.max())
        return e / e.sum()

    def act(self, feats: np.ndarray, rng: np.random.Generator | None) -> tuple[int, float, float]:
        """(action, log-probability, value). Without ``rng`` the most probable node is chosen (evaluation)."""
        p = self.probs(feats)
        a = int(rng.choice(len(p), p=p)) if rng is not None else int(np.argmax(p))
        v = float(self.value.forward(state_of(np.asarray(feats, dtype=float))[None, :])[0])
        return a, float(np.log(max(p[a], 1e-12))), v

    def advantages(self, ro: Rollout) -> tuple[np.ndarray, np.ndarray]:
        cfg = self.cfg
        r = np.asarray(ro.rewards, dtype=float)
        v = np.asarray(ro.values, dtype=float)
        n = len(r)
        adv = np.zeros(n)
        last = 0.0
        for t in range(n - 1, -1, -1):
            nxt = v[t + 1] if t + 1 < n else 0.0
            delta = r[t] + cfg.gamma * nxt - v[t]
            last = delta + cfg.gamma * cfg.lam * last
            adv[t] = last
        return adv, adv + v

    def policy_loss_grad(
        self, feats: list[np.ndarray], acts: np.ndarray, old: np.ndarray, adv: np.ndarray
    ) -> tuple[float, list[np.ndarray], dict[str, float]]:
        """Mean of (-clipped surrogate - entropy bonus) over the decisions, and its gradient for the policy."""
        cfg = self.cfg
        sizes = np.array([len(f) for f in feats])
        offsets = np.concatenate([[0], np.cumsum(sizes)])
        X = np.concatenate(feats).astype(float)
        s, keep = self.policy.forward(X, keep=True)
        grad_s = np.zeros_like(s)
        total, ent, clipped = 0.0, 0.0, 0
        for k in range(len(feats)):
            lo, hi = offsets[k], offsets[k + 1]
            z = s[lo:hi] - s[lo:hi].max()
            p = np.exp(z) / np.exp(z).sum()
            logp = np.log(np.maximum(p, 1e-12))
            a = int(acts[k])
            ratio = float(np.exp(logp[a] - old[k]))
            A = float(adv[k])
            inactive = (A >= 0 and ratio > 1 + cfg.clip) or (A < 0 and ratio < 1 - cfg.clip)
            clipped += inactive
            surr = min(ratio * A, float(np.clip(ratio, 1 - cfg.clip, 1 + cfg.clip)) * A)
            H = float(-(p * logp).sum())
            total += -surr - cfg.entropy * H
            ent += H
            g_logp = 0.0 if inactive else -A * ratio  # d(-surrogate)/d(log p_a)
            onehot = np.zeros(hi - lo)
            onehot[a] = 1.0
            grad_s[lo:hi] = g_logp * (onehot - p) + cfg.entropy * p * (logp + H)
        n = len(feats)
        grads = self.policy.backward(keep, grad_s / n)
        return total / n, grads, {"entropy": ent / n, "clipped": clipped}

    def update(self, ro: Rollout, rng: np.random.Generator) -> dict[str, float]:
        cfg = self.cfg
        n = len(ro.actions)
        if n == 0:
            return {"policy_loss": float("nan"), "value_loss": float("nan"), "entropy": float("nan"), "clip_share": 0.0}
        adv, ret = self.advantages(ro)
        adv = (adv - adv.mean()) / (adv.std() + 1e-8)
        states = np.stack([state_of(np.asarray(f, dtype=float)) for f in ro.feats])
        old = np.asarray(ro.logp)
        acts = np.asarray(ro.actions)
        pl, vl, ent, clipped, batches = 0.0, 0.0, 0.0, 0, 0
        for _ in range(cfg.epochs):
            order = rng.permutation(n)
            for i in range(0, n, cfg.minibatch):
                b = order[i : i + cfg.minibatch]
                loss, grads, info = self.policy_loss_grad([ro.feats[j] for j in b], acts[b], old[b], adv[b])
                pl += loss * len(b)
                ent += info["entropy"] * len(b)
                clipped += info["clipped"]
                self.opt_p.step(self.policy.params(), _clip_norm(grads, cfg.max_grad_norm))
                vpred, vkeep = self.value.forward(states[b], keep=True)
                err = vpred - ret[b]
                vl += float((err**2).sum())
                vgrads = self.value.backward(vkeep, err / len(b))
                self.opt_v.step(self.value.params(), _clip_norm(vgrads, cfg.max_grad_norm))
                batches += len(b)
        return {
            "policy_loss": pl / batches,
            "value_loss": vl / batches,
            "entropy": ent / batches,
            "clip_share": clipped / batches,
        }

    def state_dict(self) -> dict[str, list]:
        return {
            "pW": [w.tolist() for w in self.policy.W],
            "pb": [b.tolist() for b in self.policy.b],
            "vW": [w.tolist() for w in self.value.W],
            "vb": [b.tolist() for b in self.value.b],
        }

    def load(self, state: dict[str, list]) -> None:
        self.policy.W = [np.array(w) for w in state["pW"]]
        self.policy.b = [np.array(b) for b in state["pb"]]
        self.value.W = [np.array(w) for w in state["vW"]]
        self.value.b = [np.array(b) for b in state["vb"]]
