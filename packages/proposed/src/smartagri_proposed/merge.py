"""Merge AURA evaluations run one scenario at a time into one result.

Long evaluations (30 workloads per scenario) are best run scenario by scenario, so a restart loses little. Each
scenario's tables and tests are self-contained (workload seeds are ``base_seed + r`` in every scenario), so merging
only gathers them and re-derives the hypothesis verdicts, which span scenarios. Runs must share every setting except
the scenario list.

    uv run python -m smartagri_proposed.merge results\\aura-normal\\result.json `
        results\\aura-heat_wave\\result.json --out merged.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from smartagri_proposed.evaluation import AuraEvaluation, AuraEvaluationParams

PER_SCENARIO = ("scenario_info", "events", "table", "tests", "aura_logs")


def merge(results: list[dict[str, Any]]) -> dict[str, Any]:
    if not results:
        raise ValueError("Nothing to merge")
    first = results[0]
    for r in results:
        if r.get("kind") != "simulation.aura_evaluation":
            raise ValueError("Only AURA evaluation results can be merged")
    base = {k: v for k, v in first["params"].items() if k != "scenarios"}
    scenarios: list[str] = []
    for r in results:
        other = {k: v for k, v in r["params"].items() if k != "scenarios"}
        if other != base:
            diff = sorted(k for k in base if base.get(k) != other.get(k))
            raise ValueError(f"The runs differ in more than their scenarios: {', '.join(diff)}")
        for sc in r["params"]["scenarios"]:
            if sc in scenarios:
                raise ValueError(f"Scenario {sc} appears in more than one run")
            scenarios.append(sc)
    out: dict[str, Any] = {k: v for k, v in first.items() if k not in PER_SCENARIO}
    for key in PER_SCENARIO:
        out[key] = {}
        for r in results:
            out[key].update(r.get(key, {}))
    out["params"] = {**first["params"], "scenarios": scenarios}
    out["runtime_s_by_scenario"] = {sc: r["runtime_s"] for r in results for sc in r["params"]["scenarios"]}
    out["runtime_s"] = {
        a: {
            "n": sum(r["runtime_s"][a]["n"] for r in results),
            "mean": sum(r["runtime_s"][a]["mean"] * r["runtime_s"][a]["n"] for r in results)
            / sum(r["runtime_s"][a]["n"] for r in results),
        }
        for a in first["algorithms"]
    }
    ev = AuraEvaluation(AuraEvaluationParams(**out["params"]))
    hypotheses = ev._hypotheses(out["tests"], out["names"], out["table"])
    out["hypotheses"] = hypotheses
    out["summary"] = {
        **first["summary"],
        "scenarios": len(scenarios),
        "runs": sum(r["summary"]["runs"] for r in results),
        "hypotheses": {h["id"]: h["verdict"] for h in hypotheses},
    }
    out["merged_from"] = len(results)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("results", nargs="+", type=Path, help="result.json files, one per scenario run")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    merged = merge([json.loads(p.read_text(encoding="utf-8")) for p in a.results])
    a.out.write_text(json.dumps(merged, indent=1), encoding="utf-8")
    print(f"Merged {len(a.results)} runs ({', '.join(merged['params']['scenarios'])}) into {a.out}")
    for h in merged["hypotheses"]:
        print(f"  {h['id']}: {h['verdict']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
