"""Daily time series from a table: one series per group (for example per site), cut into forecasting windows.

A window ends on its *origin* day ``t``. Its inputs are the ``lookback`` days ``t-L+1 .. t`` (every input column
plus the target itself and the day of year as sine and cosine); its targets are the ``horizon`` days
``t+1 .. t+H``. Days missing from the table are gaps, and a window that touches a gap or a missing value is not
used, so nothing is filled in silently.

Folds are calendar years (rolling origin): for test year *Y*, the models train on windows whose last target day is
before 1 January of *Y* and are tested on windows whose origin is in *Y*. Training data therefore never overlaps
the test period, and every fold uses only the past, as a real forecast would.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

import numpy as np

from smartagri_core.data.tables import Table, detect_datetime_format, to_datetime, to_number


@dataclass
class Series:
    group: str
    start: date
    target: np.ndarray  # [T], NaN where missing
    inputs: np.ndarray  # [T, f], NaN where missing

    @property
    def days(self) -> int:
        return len(self.target)


@dataclass
class SeriesSet:
    series: list[Series]
    target: str
    inputs: list[str]
    notes: list[str] = field(default_factory=list)

    @property
    def feature_names(self) -> list[str]:
        return [self.target, *self.inputs, "day_of_year_sin", "day_of_year_cos"]


def load_series(
    table: Table, date_column: str, target: str, inputs: list[str], group_column: str | None = None
) -> SeriesSet:
    """Read daily series. Several rows on the same day of the same group are averaged (with a note)."""
    cols = table.columns
    for c in [date_column, target, *inputs, *([group_column] if group_column else [])]:
        if c not in cols:
            raise ValueError(f"Column not found: {c}")
    if target in inputs:
        raise ValueError("The target cannot also be an input column")
    if group_column and (group_column in inputs or group_column in (target, date_column)):
        raise ValueError("The group column must be different from the date, target and input columns")
    jd, jt = cols.index(date_column), cols.index(target)
    ji = [cols.index(c) for c in inputs]
    jg = cols.index(group_column) if group_column else None
    fmt = detect_datetime_format([r[jd] for r in table.rows[:500]])
    if fmt is None:
        raise ValueError(f"'{date_column}' does not look like a date column")

    sums: dict[str, dict[date, np.ndarray]] = {}
    counts: dict[str, Counter] = {}
    bad_dates = 0
    for r in table.rows:
        d = to_datetime(r[jd], fmt)
        if d is None:
            bad_dates += 1
            continue
        day = d.date() if isinstance(d, datetime) else d
        g = "all" if jg is None else str(r[jg]).strip() or "(blank)"
        vals = [to_number(r[jt]), *[to_number(r[j]) for j in ji]]
        row = np.array([math.nan if v is None else v for v in vals], dtype=float)
        acc = sums.setdefault(g, {})
        cnt = counts.setdefault(g, Counter())
        if day in acc:
            acc[day] = np.nansum(np.vstack([acc[day], row]), axis=0)
            cnt[day] += 1
        else:
            acc[day] = row
            cnt[day] = 1
    notes: list[str] = []
    if bad_dates:
        notes.append(f"{bad_dates} rows without a readable date were left out.")
    series = []
    merged = 0
    for g in sorted(sums):
        acc, cnt = sums[g], counts[g]
        first, last = min(acc), max(acc)
        T = (last - first).days + 1
        data = np.full((T, 1 + len(inputs)), math.nan)
        for day, row in acc.items():
            n = cnt[day]
            merged += n > 1
            data[(day - first).days] = row / n
        series.append(Series(g, first, data[:, 0].copy(), data[:, 1:].copy()))
    if merged:
        notes.append(f"{merged} group-days had several rows; their values were averaged.")
    gaps = sum(int(np.isnan(s.target).sum()) for s in series)
    if gaps:
        notes.append(
            f"{gaps} group-days have no target value (missing rows or values); windows touching them are skipped."
        )
    return SeriesSet(series, target, list(inputs), notes)


@dataclass
class Windows:
    X: np.ndarray  # [n, L, F] raw feature values
    Y: np.ndarray  # [n, H] raw targets
    group: np.ndarray  # [n] group index into SeriesSet.series
    origin: np.ndarray  # [n] origin day as numpy datetime64[D]

    def __len__(self) -> int:
        return len(self.Y)

    def take(self, mask: np.ndarray) -> Windows:
        return Windows(self.X[mask], self.Y[mask], self.group[mask], self.origin[mask])


def make_windows(ss: SeriesSet, lookback: int, horizon: int) -> Windows:
    Xs, Ys, Gs, Os = [], [], [], []
    for gi, s in enumerate(ss.series):
        T = s.days
        if lookback + horizon > T:
            continue
        days = np.array([date.fromordinal(s.start.toordinal() + k).timetuple().tm_yday for k in range(T)])
        ang = 2 * np.pi * (days - 1) / 365.25
        feat = np.column_stack([s.target, s.inputs, np.sin(ang), np.cos(ang)])
        n = T - lookback - horizon + 1
        idx = np.arange(lookback)[None, :] + np.arange(n)[:, None]
        X = feat[idx]  # [n, L, F]
        tidx = lookback + np.arange(horizon)[None, :] + np.arange(n)[:, None]
        Y = s.target[tidx]
        ok = ~(np.isnan(X).any(axis=(1, 2)) | np.isnan(Y).any(axis=1))
        origin = np.datetime64(s.start, "D") + (np.arange(n) + lookback - 1)
        Xs.append(X[ok])
        Ys.append(Y[ok])
        Gs.append(np.full(int(ok.sum()), gi))
        Os.append(origin[ok])
    if not Xs or sum(len(y) for y in Ys) == 0:
        raise ValueError("No complete windows: the series are too short or have too many gaps for this look-back")
    return Windows(np.concatenate(Xs), np.concatenate(Ys), np.concatenate(Gs), np.concatenate(Os))


def year_of(origin: np.ndarray) -> np.ndarray:
    return origin.astype("datetime64[Y]").astype(int) + 1970


@dataclass
class Fold:
    year: int
    train: np.ndarray  # boolean masks over the windows
    test: np.ndarray


def year_folds(w: Windows, horizon: int, test_years: int, min_train_years: int) -> list[Fold]:
    years = year_of(w.origin)
    available = sorted(set(years.tolist()))
    if len(available) < test_years + min_train_years:
        raise ValueError(
            f"The data covers {len(available)} year(s); {test_years} test year(s) after at least {min_train_years} "
            "training year(s) are needed"
        )
    last_target = w.origin + horizon
    folds = []
    for y in available[-test_years:]:
        start = np.datetime64(f"{y}-01-01")
        folds.append(Fold(y, last_target < start, years == y))
    return folds


@dataclass
class Scaler:
    """Standardises features with training statistics; the target is forecast as a change from the last value,
    in units of the target's training standard deviation."""

    mean: np.ndarray
    std: np.ndarray
    target_std: float

    @classmethod
    def fit(cls, X: np.ndarray) -> Scaler:
        flat = X[:, -1, :]
        std = flat.std(axis=0)
        return cls(flat.mean(axis=0), np.where(std > 0, std, 1.0), float(std[0] if std[0] > 0 else 1.0))

    def x(self, X: np.ndarray) -> np.ndarray:
        return ((X - self.mean) / self.std).astype(np.float32)

    def delta(self, X: np.ndarray, Y: np.ndarray) -> np.ndarray:
        return ((Y - X[:, -1:, 0]) / self.target_std).astype(np.float32)

    def back(self, X: np.ndarray, D: np.ndarray) -> np.ndarray:
        return X[:, -1:, 0] + np.asarray(D, dtype=float) * self.target_std
