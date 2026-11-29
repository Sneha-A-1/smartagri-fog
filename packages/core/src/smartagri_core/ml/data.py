"""Registered tabular datasets as model inputs: loading, column typing, and leakage-free preprocessing.

Columns are typed with the same profiler as the Data acquisition page. Number columns become floats (missing
values as NaN), text columns become categories, and date/time and empty columns are left out with a note.
Text columns that look like identifiers (almost every value distinct) are also left out, because a model can
memorise them without learning anything that carries over to new rows.

Imputation, one-hot encoding and scaling live in :class:`TabularPreprocessor`, an sklearn transformer that is
fitted inside every cross-validation training fold, so the test fold never influences them.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import MinMaxScaler, OneHotEncoder, StandardScaler

from smartagri_core.data.tables import Table, _missing, profile, read_table, to_number

MISSING_CATEGORY = "(missing)"
MAX_CATEGORIES = 50
_ID_NAME = re.compile(r"^(id|index|row|row_?id|.*_id|uuid|key)$", re.IGNORECASE)


class DatasetSource(BaseModel):
    """Where a dataset's file is. The server fills this in from ``dataset_id``; never trusted from a browser."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str | None = None
    name: str = ""
    path: str
    sheet: str | None = None
    origin: Literal["real", "synthetic", "derived"] = "real"
    sha256: str = ""


class TabularParams(BaseModel):
    """Settings shared by every analysis that reads a registered dataset."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str | None = Field(
        None, title="Dataset", description="A dataset registered on the Data acquisition page."
    )
    source: DatasetSource | None = Field(
        None,
        description="Filled in by the server from the dataset; set it yourself only from the command line.",
    )
    features: list[str] = Field(
        default_factory=list, description="Columns to use as inputs. Empty: every usable column."
    )
    impute: Literal["median", "mean"] = Field(
        "median", description="How missing numbers are filled (learned from the training rows only)."
    )
    scaling: Literal["standard", "minmax", "none"] = Field(
        "standard", description="Rescaling of number columns (learned from the training rows only)."
    )
    seed: int = Field(1, ge=0, description="Seed for every random choice; the same seed gives the same result.")


@dataclass
class Frame:
    """Typed input columns of a dataset: one object array, numbers as floats and categories as strings."""

    X: np.ndarray
    columns: list[str]
    numeric: list[int]
    categorical: list[int]
    rows_total: int
    keep: np.ndarray  # indices of the dataset rows that are in X
    notes: list[str] = field(default_factory=list)
    excluded: dict[str, str] = field(default_factory=dict)  # column -> reason

    @property
    def n(self) -> int:
        return int(self.X.shape[0])

    def numeric_matrix(self) -> np.ndarray:
        return self.X[:, self.numeric].astype(float) if self.numeric else np.zeros((self.n, 0))

    def describe(self) -> dict[str, Any]:
        return {
            "rows_total": self.rows_total,
            "rows_used": self.n,
            "columns": list(self.columns),
            "numeric": [self.columns[i] for i in self.numeric],
            "categorical": [self.columns[i] for i in self.categorical],
            "excluded": self.excluded,
            "missing_values": int(sum(_count_missing(self.X[:, j]) for j in range(self.X.shape[1]))),
            "notes": self.notes,
        }


def _count_missing(col: np.ndarray) -> int:
    return sum(1 for v in col if v is None or (isinstance(v, float) and math.isnan(v)))


def load_source(source: DatasetSource | None) -> tuple[Table, str]:
    """Read the dataset file and check it is the one that was registered."""
    if source is None:
        raise ValueError("Choose a registered dataset (Data acquisition page) or, from the command line, give 'source'")
    path = Path(source.path)
    if not path.is_file():
        raise ValueError(f"The dataset file is missing: {path.name}")
    content = path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    if source.sha256 and digest != source.sha256:
        raise ValueError("The dataset file has changed since it was registered; register it again")
    return read_table(content, path.name, source.sheet), digest


def dataset_info(source: DatasetSource, digest: str, table: Table) -> dict[str, Any]:
    return {
        "id": source.dataset_id,
        "name": source.name or Path(source.path).name,
        "origin": source.origin,
        "sha256": digest,
        "rows": len(table.rows),
        "columns": len(table.columns),
    }


def column_types(table: Table) -> dict[str, str]:
    return {c["name"]: c["type"] for c in profile(table)}


def build_frame(
    table: Table,
    features: list[str],
    *,
    exclude: tuple[str, ...] = (),
    numeric_only: bool = False,
    row_mask: np.ndarray | None = None,
) -> Frame:
    """Type the chosen input columns. ``exclude`` removes columns (such as the target) from the default set."""
    prof = {c["name"]: c for c in profile(table)}
    unknown = [f for f in features if f not in prof]
    if unknown:
        raise ValueError(f"Unknown columns: {', '.join(unknown)}")
    explicit = bool(features)
    candidates = features or [c for c in table.columns if c not in exclude]
    rows = table.rows if row_mask is None else [r for r, k in zip(table.rows, row_mask, strict=True) if k]
    keep = np.arange(len(table.rows)) if row_mask is None else np.flatnonzero(row_mask)
    n = len(rows)
    excluded: dict[str, str] = {}
    cols: list[str] = []
    data: list[list[Any]] = []
    numeric: list[int] = []
    categorical: list[int] = []
    for name in candidates:
        if name in exclude:
            excluded[name] = "it is the target or label column"
            continue
        info = prof[name]
        j = table.columns.index(name)
        kind = info["type"]
        if kind in ("empty", "datetime"):
            excluded[name] = "empty column" if kind == "empty" else "date/time column (not used as a model input)"
            continue
        if kind == "number":
            if not explicit and _ID_NAME.match(name) and info.get("unique", 0) >= 0.95 * max(info["count"], 1):
                excluded[name] = "looks like a row identifier"
                continue
            values = [to_number(r[j]) for r in rows]
            data.append([math.nan if v is None else v for v in values])
            numeric.append(len(cols))
            cols.append(name)
            continue
        if numeric_only:
            excluded[name] = "text column (this analysis uses number columns only)"
            continue
        values_s = [None if _missing(r[j]) else str(r[j]).strip() for r in rows]
        distinct = len({v for v in values_s if v is not None})
        if distinct > MAX_CATEGORIES or (n >= 20 and distinct >= 0.9 * n):
            excluded[name] = f"text column with {distinct} distinct values (looks like free text or an identifier)"
            continue
        data.append(values_s)
        categorical.append(len(cols))
        cols.append(name)
    if not cols:
        raise ValueError("None of the chosen columns can be used as model inputs" + _reasons(excluded))
    X = np.empty((n, len(cols)), dtype=object)
    for j, col in enumerate(data):
        X[:, j] = col
    notes = [f"Left out '{c}': {why}." for c, why in excluded.items() if why != "it is the target or label column"]
    return Frame(X, cols, numeric, categorical, len(table.rows), keep, notes, excluded)


def _reasons(excluded: dict[str, str]) -> str:
    return (": " + "; ".join(f"{c} ({w})" for c, w in excluded.items())) if excluded else ""


def column_values(table: Table, name: str) -> list[Any]:
    if name not in table.columns:
        raise ValueError(f"Unknown column: {name}")
    j = table.columns.index(name)
    return [None if _missing(r[j]) else r[j] for r in table.rows]


def label_text(v: Any) -> str:
    """Class labels as text; whole numbers lose their '.0' so 1 and 1.0 are the same class."""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int | float) and float(v).is_integer():
        return str(int(v))
    if isinstance(v, str) and re.fullmatch(r"-?\d+(\.0+)?", v.strip()):
        return str(int(float(v)))
    return str(v).strip()


class TabularPreprocessor(TransformerMixin, BaseEstimator):
    """Imputes and scales number columns and one-hot encodes category columns of a :class:`Frame` array."""

    def __init__(
        self,
        numeric: tuple[int, ...] = (),
        categorical: tuple[int, ...] = (),
        impute: str = "median",
        scaling: str = "standard",
        names: tuple[str, ...] = (),
    ) -> None:
        self.numeric = numeric
        self.categorical = categorical
        self.impute = impute
        self.scaling = scaling
        self.names = names

    def _num(self, X: np.ndarray) -> np.ndarray:
        return np.asarray(X[:, list(self.numeric)], dtype=float)

    def _cat(self, X: np.ndarray) -> np.ndarray:
        sub = np.asarray(X[:, list(self.categorical)], dtype=object)
        out = np.empty(sub.shape, dtype=object)
        for idx, v in np.ndenumerate(sub):
            out[idx] = MISSING_CATEGORY if v is None or (isinstance(v, float) and math.isnan(v)) else str(v)
        return out

    def fit(self, X: Any, y: Any = None) -> TabularPreprocessor:
        X = np.asarray(X, dtype=object)
        if self.numeric:
            xn = self._num(X)
            self.imputer_ = SimpleImputer(strategy=self.impute, keep_empty_features=True).fit(xn)
            xi = self.imputer_.transform(xn)
            self.scaler_ = (
                StandardScaler().fit(xi)
                if self.scaling == "standard"
                else MinMaxScaler().fit(xi)
                if self.scaling == "minmax"
                else None
            )
        if self.categorical:
            self.encoder_ = OneHotEncoder(handle_unknown="ignore", sparse_output=False).fit(self._cat(X))
        return self

    def transform(self, X: Any) -> np.ndarray:
        X = np.asarray(X, dtype=object)
        parts = []
        if self.numeric:
            xi = self.imputer_.transform(self._num(X))
            parts.append(self.scaler_.transform(xi) if self.scaler_ is not None else xi)
        if self.categorical:
            parts.append(self.encoder_.transform(self._cat(X)))
        return np.hstack(parts) if parts else np.zeros((X.shape[0], 0))

    def get_feature_names_out(self, input_features: Any = None) -> np.ndarray:
        names = list(self.names) or [f"x{i}" for i in range(max([*self.numeric, *self.categorical], default=-1) + 1)]
        out = [names[i] for i in self.numeric]
        if self.categorical:
            for i, cats in zip(self.categorical, self.encoder_.categories_, strict=True):
                out += [f"{names[i]}={c}" for c in cats]
        return np.asarray(out, dtype=object)


def preprocessor(frame: Frame, impute: str, scaling: str) -> TabularPreprocessor:
    return TabularPreprocessor(tuple(frame.numeric), tuple(frame.categorical), impute, scaling, tuple(frame.columns))


def subsample(n: int, limit: int, seed: int) -> np.ndarray:
    """Sorted indices of at most ``limit`` rows, chosen with the seed (all rows when n <= limit)."""
    if n <= limit:
        return np.arange(n)
    return np.sort(np.random.default_rng(seed).choice(n, size=limit, replace=False))


def finite(x: float | None) -> float | None:
    return None if x is None or not math.isfinite(float(x)) else float(x)
