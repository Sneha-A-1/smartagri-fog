"""Model-agnostic explanations: Shapley values of single predictions, and partial dependence.

Shapley values (Shapley 1953; Lundberg & Lee 2017; Štrumbelj & Kononenko 2014) split one prediction f(x) into
contributions of the inputs, so that ``base + sum(contributions) = f(x)`` exactly, where ``base`` is the average
prediction over a background sample of training rows. The value of a set S of inputs is the average prediction
when the inputs in S take x's values and the others take each background row's values ("interventional"; it
treats inputs as independent, so with strongly correlated inputs some evaluated rows are unrealistic).

* up to ``EXACT_LIMIT`` inputs (or groups of inputs): exact, by enumerating every subset;
* more: Monte Carlo over seeded random orderings, each paired with its reverse (antithetic sampling). Every
  ordering's contributions add up to f(x) - base, so the sum is still exact; single values have sampling error,
  reported as a standard error.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from itertools import combinations
from typing import Any

import numpy as np

EXACT_LIMIT = 10
Predict = Callable[[np.ndarray], np.ndarray]  # rows (n, d) -> outputs (n,)


def _value_rows(x: np.ndarray, background: np.ndarray, groups: list[list[int]], members: Sequence[int]) -> np.ndarray:
    rows = background.copy()
    for g in members:
        rows[:, groups[g]] = x[groups[g]]
    return rows


def shapley(
    f: Predict,
    x: np.ndarray,
    background: np.ndarray,
    groups: list[list[int]] | None = None,
    *,
    permutations: int = 100,
    seed: int = 0,
) -> dict[str, Any]:
    """Shapley values of f at x. ``groups`` lists column indices per player (default: one column each)."""
    d = x.shape[0]
    groups = groups or [[j] for j in range(d)]
    G = len(groups)
    m = background.shape[0]
    if G <= EXACT_LIMIT:
        subsets = [s for k in range(G + 1) for s in combinations(range(G), k)]
        batch = np.concatenate([_value_rows(x, background, groups, s) for s in subsets])
        values = f(batch).reshape(len(subsets), m).mean(axis=1)
        v = dict(zip(subsets, values, strict=True))
        phi = np.zeros(G)
        for s in subsets:
            k = len(s)
            for i in range(G):
                if i in s:
                    continue
                w = math.factorial(k) * math.factorial(G - k - 1) / math.factorial(G)
                with_i = tuple(sorted((*s, i)))
                phi[i] += w * (v[with_i] - v[s])
        base, fx = float(v[()]), float(v[tuple(range(G))])
        return {
            "phi": phi,
            "se": np.zeros(G),
            "base": base,
            "fx": fx,
            "method": "exact",
            "evaluations": len(subsets) * m,
        }
    rng = np.random.default_rng([seed, 0x5A])
    half = max(1, permutations // 2)
    orders = []
    for _ in range(half):
        o = rng.permutation(G)
        orders += [o, o[::-1]]
    samples = np.zeros((len(orders), G))
    base = fx = 0.0
    for r, order in enumerate(orders):
        batch = np.concatenate([_value_rows(x, background, groups, order[:k]) for k in range(G + 1)])
        vals = f(batch).reshape(G + 1, m).mean(axis=1)
        base, fx = float(vals[0]), float(vals[-1])
        samples[r, order] = np.diff(vals)
    # Average antithetic pairs first so the standard error reflects independent draws.
    pairs = samples.reshape(half, 2, G).mean(axis=1)
    phi = pairs.mean(axis=0)
    se = pairs.std(axis=0, ddof=1) / math.sqrt(half) if half > 1 else np.full(G, math.nan)
    return {
        "phi": phi,
        "se": se,
        "base": base,
        "fx": fx,
        "method": f"sampling ({2 * half} orderings)",
        "evaluations": len(orders) * (G + 1) * m,
    }


def grid_for(values: np.ndarray, numeric: bool, points: int = 15) -> list[Any]:
    """Grid for partial dependence: quantiles 5-95% for numbers, the categories seen otherwise."""
    if numeric:
        v = np.asarray(values, dtype=float)
        v = v[~np.isnan(v)]
        if v.size == 0:
            return []
        grid = np.unique(np.quantile(v, np.linspace(0.05, 0.95, points)))
        return [float(g) for g in grid]
    seen = sorted({str(x) for x in values if x is not None})
    return seen[:30]


def partial_dependence(
    f_multi: Callable[[np.ndarray], np.ndarray],
    background: np.ndarray,
    column: int,
    grid: list[Any],
    ice_rows: int = 25,
) -> dict[str, Any]:
    """Average outputs (columns of f_multi) when one input is set to each grid value for all background rows,
    plus individual (ICE) curves of the first output for up to ``ice_rows`` rows."""
    m = background.shape[0]
    batch = np.concatenate([_set(background, column, g) for g in grid])
    out = f_multi(batch)
    out = out.reshape(len(grid), m, -1)
    return {
        "grid": grid,
        "mean": out.mean(axis=1).tolist(),  # grid x outputs
        "ice": out[:, :ice_rows, 0].T.tolist(),  # rows x grid
    }


def _set(rows: np.ndarray, column: int, value: Any) -> np.ndarray:
    r = rows.copy()
    r[:, column] = value
    return r
