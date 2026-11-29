"""A synthetic, seeded sample dataset for trying the ML and data processing labs.

It is NOT agronomic data. Crop "prototypes" (typical soil nutrients and climate) are rough, illustrative values,
rows are drawn around them with noise, yields follow a made-up response to water and pH stress, and about 4% of
rows get injected sensor faults (stuck, saturated or spiking readings) marked in ``sensor_fault``. Register it with
data origin "synthetic". Regenerate with::

    uv run python -m smartagri_core.ml.samples docs/data/samples/synthetic-crop-suitability.csv
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import numpy as np

COLUMNS = [
    "sample_id",
    "field",
    "soil_type",
    "nitrogen_kg_ha",
    "phosphorus_kg_ha",
    "potassium_kg_ha",
    "ph",
    "temperature_c",
    "humidity_pct",
    "rainfall_mm",
    "soil_moisture_pct",
    "crop",
    "yield_t_ha",
    "sensor_fault",
]

# crop: (N, P, K, pH, temperature, humidity, rainfall, soil moisture, base yield t/ha, soil weights clay/loam/sandy)
PROTOTYPES: dict[
    str, tuple[float, float, float, float, float, float, float, float, float, tuple[float, float, float]]
] = {
    "rice": (80, 45, 40, 6.2, 26, 82, 230, 38, 4.5, (0.6, 0.35, 0.05)),
    "maize": (90, 50, 30, 6.3, 23, 65, 90, 26, 5.5, (0.2, 0.6, 0.2)),
    "cotton": (115, 45, 20, 7.0, 25, 78, 80, 24, 2.2, (0.5, 0.4, 0.1)),
    "groundnut": (25, 55, 30, 6.4, 27, 60, 60, 18, 1.8, (0.05, 0.35, 0.6)),
    "sugarcane": (110, 60, 50, 6.8, 28, 75, 160, 33, 70.0, (0.3, 0.6, 0.1)),
    "millet": (30, 35, 25, 7.2, 30, 45, 45, 14, 1.5, (0.1, 0.3, 0.6)),
}
SOILS = ["clay", "loam", "sandy"]
SD = (24, 15, 13, 0.55, 3.2, 11, 45, 6)


def crop_suitability(
    n: int = 1200, seed: int = 7, fault_share: float = 0.04, missing_share: float = 0.02
) -> list[list[object]]:
    rng = np.random.default_rng(seed)
    crops = list(PROTOTYPES)
    rows: list[list[object]] = []
    for i in range(n):
        crop = crops[int(rng.integers(len(crops)))]
        proto = PROTOTYPES[crop]
        soil = SOILS[int(rng.choice(3, p=proto[9]))]
        vals = [float(rng.normal(m, s)) for m, s in zip(proto[:8], SD, strict=True)]
        if soil == "sandy":
            vals[7] -= 4  # sandy soils hold less water
        elif soil == "clay":
            vals[7] += 3
        n_, p_, k_, ph, temp, hum, rain, moist = vals
        n_, p_, k_, rain = max(n_, 0), max(p_, 0), max(k_, 0), max(rain, 0)
        hum, moist = min(max(hum, 10), 100), min(max(moist, 3), 60)
        water = max(0.0, 1 - abs(moist - proto[7]) / proto[7])
        acidity = max(0.0, 1 - abs(ph - proto[3]) / 2.5)
        nutrient = min(1.0, 0.6 + 0.4 * n_ / max(proto[0], 1))
        yld = proto[8] * (0.35 + 0.65 * water) * acidity * nutrient * float(rng.lognormal(0, 0.08))
        fault = 0
        if rng.random() < fault_share:
            fault = 1
            kind = int(rng.integers(3))
            if kind == 0:
                moist = 0.0  # disconnected probe
            elif kind == 1:
                moist = 99.9  # saturated / shorted probe
            else:
                temp = temp + float(rng.uniform(18, 30))  # radiation-shield failure spike
        row: list[object] = [
            f"S{i + 1:05d}",
            f"F{int(rng.integers(1, 13)):02d}",
            soil,
            round(n_, 1),
            round(p_, 1),
            round(k_, 1),
            round(ph, 2),
            round(temp, 1),
            round(hum, 1),
            round(rain, 1),
            round(moist, 1),
            crop,
            round(yld, 2),
            fault,
        ]
        for j in (3, 4, 5, 6, 8, 9):  # a few missing lab and weather values, never in the targets
            if rng.random() < missing_share:
                row[j] = ""
        rows.append(row)
    return rows


def write_csv(path: Path, n: int = 1200, seed: int = 7) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(COLUMNS)
        w.writerows(crop_suitability(n, seed))


if __name__ == "__main__":  # pragma: no cover
    write_csv(Path(sys.argv[1] if len(sys.argv) > 1 else "synthetic-crop-suitability.csv"))
