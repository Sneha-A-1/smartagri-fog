"""Download the daily NASA POWER sample used by the forecasting lab.

    uv run python scripts/fetch_nasa_power.py docs/data/samples/nasa-power-india

Writes ``daily.csv`` (one row per site and day) and ``metadata.json`` (sites, variables, source, licence, download
date). Uses only the standard library. NASA POWER is free and needs no key; please keep its attribution.
"""

from __future__ import annotations

import csv
import json
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

API = "https://power.larc.nasa.gov/api/temporal/daily/point"
START, END = "20100101", "20241231"

SITES = [
    ("ludhiana", "Ludhiana, Punjab", 30.90, 75.85, "semi-arid, irrigated wheat and rice"),
    ("hisar", "Hisar, Haryana", 29.15, 75.72, "arid to semi-arid, wheat, mustard, cotton"),
    ("nashik", "Nashik, Maharashtra", 20.00, 73.79, "tropical wet and dry, grapes and onion"),
    ("dharwad", "Dharwad, Karnataka", 15.46, 75.01, "tropical savanna, rain-fed crops"),
    ("coimbatore", "Coimbatore, Tamil Nadu", 11.02, 76.96, "semi-arid, two monsoons"),
    ("cuttack", "Cuttack, Odisha", 20.46, 85.88, "humid tropical, rice"),
]

VARIABLES = {
    "T2M_MAX": ("tmax_c", "Maximum air temperature at 2 m", "°C"),
    "T2M_MIN": ("tmin_c", "Minimum air temperature at 2 m", "°C"),
    "PRECTOTCORR": ("rain_mm", "Precipitation (bias-corrected)", "mm/day"),
    "RH2M": ("rh_pct", "Relative humidity at 2 m", "%"),
    "WS2M": ("wind_2m_ms", "Wind speed at 2 m", "m/s"),
    "ALLSKY_SFC_SW_DWN": ("solar_mj_m2", "All-sky surface shortwave radiation", "MJ/m²/day"),
    "GWETTOP": ("soil_wetness_top", "Surface soil wetness, 0-5 cm (0 = dry, 1 = saturated)", "fraction"),
    "GWETROOT": ("soil_wetness_root", "Root-zone soil wetness, 0-100 cm (0 = dry, 1 = saturated)", "fraction"),
}


def fetch(lat: float, lon: float) -> dict:
    url = (
        f"{API}?parameters={','.join(VARIABLES)}&community=AG&longitude={lon}&latitude={lat}"
        f"&start={START}&end={END}&format=JSON"
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=120) as resp:
                return json.load(resp)
        except OSError:
            if attempt == 3:
                raise
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("unreachable")


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    header = None
    for key, name, lat, lon, _ in SITES:
        print(f"Downloading {name} ...", flush=True)
        data = fetch(lat, lon)
        header = data["header"]
        fill = header["fill_value"]
        params = data["properties"]["parameter"]
        for day in sorted(params["T2M_MAX"]):
            row = {"date": f"{day[:4]}-{day[4:6]}-{day[6:]}", "site": key}
            for code, (col, _, _) in VARIABLES.items():
                v = params[code][day]
                row[col] = "" if v == fill else v
            rows.append(row)
        time.sleep(2)
    cols = ["date", "site", *[c for c, _, _ in VARIABLES.values()]]
    with (out / "daily.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    meta = {
        "name": "NASA POWER daily agro-climate, six Indian farming districts, 2010-2024",
        "source": "NASA Langley Research Center (LaRC) POWER Project, Daily API (community AG)",
        "url": "https://power.larc.nasa.gov/",
        "api_version": header["api"]["version"] if header else None,
        "data_sources": header.get("sources") if header else None,
        "attribution": (
            "These data were obtained from the NASA Langley Research Center (LaRC) POWER Project funded through the "
            "NASA Earth Science/Applied Science Program."
        ),
        "nature": (
            "Gridded reanalysis and satellite products (soil wetness and meteorology from MERRA-2, radiation from "
            "CERES/FLASHFlux), about 0.5° x 0.625°: modelled from assimilated observations, not field sensors."
        ),
        "period": [START, END],
        "downloaded": date.today().isoformat(),
        "sites": [
            {"key": k, "name": n, "latitude": la, "longitude": lo, "climate_and_crops": c} for k, n, la, lo, c in SITES
        ],
        "columns": {col: {"code": code, "label": lab, "unit": unit} for code, (col, lab, unit) in VARIABLES.items()},
    }
    (out / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(rows)} rows to {out / 'daily.csv'}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "nasa-power-india"))
