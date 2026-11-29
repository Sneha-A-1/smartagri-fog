"""Splitting a dataset's rows across simulated farms (federated clients).

* ``column``: one farm per value of a column (for example ``field`` or ``farm``); the natural split when the data
  really comes from several places.
* ``iid``: rows dealt out at random in equal shares; the easy, unrealistic case.
* ``dirichlet``: each class is shared out with proportions drawn from Dirichlet(alpha) (Hsu, Qi & Brown 2019);
  small alpha (0.1-0.5) gives farms that mostly see a few classes, the realistic non-IID case.

Each farm keeps a seeded share of its own rows as its test set; the union of the farms' test sets is the common
test set every method is scored on.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Client:
    name: str
    train: np.ndarray  # row indices
    test: np.ndarray


def by_column(values: list[str], min_rows: int) -> tuple[list[tuple[str, np.ndarray]], list[str]]:
    groups: dict[str, list[int]] = {}
    for i, v in enumerate(values):
        groups.setdefault(v, []).append(i)
    keep = [(k, np.asarray(v)) for k, v in sorted(groups.items()) if len(v) >= min_rows]
    dropped = [k for k, v in sorted(groups.items()) if len(v) < min_rows]
    return keep, dropped


def iid(n: int, k: int, rng: np.random.Generator) -> list[tuple[str, np.ndarray]]:
    order = rng.permutation(n)
    return [(f"farm {i + 1}", np.sort(part)) for i, part in enumerate(np.array_split(order, k))]


def dirichlet(
    y: np.ndarray, k: int, alpha: float, rng: np.random.Generator, min_rows: int, tries: int = 200
) -> list[tuple[str, np.ndarray]]:
    classes = sorted(set(y.tolist()))
    for _ in range(tries):
        parts: list[list[int]] = [[] for _ in range(k)]
        for c in classes:
            idx = rng.permutation(np.flatnonzero(y == c))
            share = rng.dirichlet(np.full(k, alpha))
            cuts = (np.cumsum(share)[:-1] * idx.size).astype(int)
            for j, chunk in enumerate(np.split(idx, cuts)):
                parts[j] += chunk.tolist()
        if min(len(p) for p in parts) >= min_rows:
            return [(f"farm {j + 1}", np.sort(np.asarray(p))) for j, p in enumerate(parts)]
    raise ValueError(
        f"Could not give every one of {k} farms at least {min_rows} rows with alpha = {alpha}; "
        "use fewer farms or a larger alpha"
    )


def split_clients(parts: list[tuple[str, np.ndarray]], test_share: float, rng: np.random.Generator) -> list[Client]:
    out = []
    for name, rows in parts:
        rows = rng.permutation(rows)
        m = max(1, int(round(test_share * rows.size)))
        out.append(Client(name, np.sort(rows[m:]), np.sort(rows[:m])))
    return out
