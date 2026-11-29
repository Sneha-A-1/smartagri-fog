"""Small numpy classifiers whose weights can be averaged: softmax regression and a one-hidden-layer MLP.

Federated averaging needs every participant to hold the same parameter vector, which scikit-learn models do not
expose for training, so these two models are written out here (forward pass, cross-entropy loss with L2, and
minibatch SGD). FedProx's proximal term mu/2 * ||w - w_global||^2 is added to the gradient when ``mu`` > 0.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

Params = dict[str, np.ndarray]


@dataclass(frozen=True)
class Architecture:
    kind: str  # "logistic" | "mlp"
    inputs: int
    classes: int
    hidden: int = 32

    def init(self, rng: np.random.Generator) -> Params:
        if self.kind == "logistic":
            return {"W": np.zeros((self.inputs, self.classes)), "b": np.zeros(self.classes)}
        s1 = np.sqrt(2.0 / self.inputs)
        s2 = np.sqrt(1.0 / self.hidden)
        return {
            "W1": rng.normal(0, s1, (self.inputs, self.hidden)),
            "b1": np.zeros(self.hidden),
            "W2": rng.normal(0, s2, (self.hidden, self.classes)),
            "b2": np.zeros(self.classes),
        }

    def size(self) -> int:
        if self.kind == "logistic":
            return self.inputs * self.classes + self.classes
        return self.inputs * self.hidden + self.hidden + self.hidden * self.classes + self.classes


def _softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def predict_proba(p: Params, X: np.ndarray) -> np.ndarray:
    if "W" in p:
        return _softmax(X @ p["W"] + p["b"])
    h = np.maximum(X @ p["W1"] + p["b1"], 0.0)
    return _softmax(h @ p["W2"] + p["b2"])


def loss_and_grad(p: Params, X: np.ndarray, Y: np.ndarray, l2: float) -> tuple[float, Params]:
    """Mean cross-entropy (+ l2/2 * ||weights||^2) and its gradient. ``Y`` is one-hot."""
    n = max(X.shape[0], 1)
    if "W" in p:
        P = _softmax(X @ p["W"] + p["b"])
        loss = -float(np.sum(Y * np.log(P + 1e-12))) / n + 0.5 * l2 * float(np.sum(p["W"] ** 2))
        d = (P - Y) / n
        return loss, {"W": X.T @ d + l2 * p["W"], "b": d.sum(axis=0)}
    a = X @ p["W1"] + p["b1"]
    h = np.maximum(a, 0.0)
    P = _softmax(h @ p["W2"] + p["b2"])
    loss = -float(np.sum(Y * np.log(P + 1e-12))) / n
    loss += 0.5 * l2 * float(np.sum(p["W1"] ** 2) + np.sum(p["W2"] ** 2))
    d2 = (P - Y) / n
    dh = (d2 @ p["W2"].T) * (a > 0)
    return loss, {
        "W1": X.T @ dh + l2 * p["W1"],
        "b1": dh.sum(axis=0),
        "W2": h.T @ d2 + l2 * p["W2"],
        "b2": d2.sum(axis=0),
    }


def sgd(
    p: Params,
    X: np.ndarray,
    Y: np.ndarray,
    *,
    epochs: int,
    batch: int,
    lr: float,
    l2: float,
    rng: np.random.Generator,
    mu: float = 0.0,
    anchor: Params | None = None,
) -> tuple[Params, int]:
    """Minibatch SGD from ``p`` (copied). Returns the new parameters and the number of steps."""
    q = {k: v.copy() for k, v in p.items()}
    n = X.shape[0]
    steps = 0
    for _ in range(epochs):
        order = rng.permutation(n)
        for start in range(0, n, batch):
            idx = order[start : start + batch]
            _, g = loss_and_grad(q, X[idx], Y[idx], l2)
            for k in q:
                step = g[k]
                if mu > 0 and anchor is not None:
                    step = step + mu * (q[k] - anchor[k])
                q[k] -= lr * step
            steps += 1
    return q, steps


def average(models: list[Params], weights: list[float]) -> Params:
    w = np.asarray(weights, dtype=float)
    w = w / w.sum()
    return {k: sum(wi * m[k] for wi, m in zip(w, models, strict=True)) for k in models[0]}
