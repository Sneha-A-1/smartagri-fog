"""Measure the toolkit footprint for one configuration: python footprint_run.py FARMS INTENSITY POLICY SEED.

Run each configuration in a fresh process (see footprint_runs.sh) so that peak memory is per run.
"""

import json
import resource
import sys
import time

from smartagri_core import get_registry
from smartagri_core.sim.engine import simulate
from smartagri_core.sim.metrics import compute_metrics
from smartagri_core.sim.runner import ScenarioParams
from smartagri_core.sim.workload import generate_trace

farms, intensity, alg, seed = int(sys.argv[1]), float(sys.argv[2]), sys.argv[3], int(sys.argv[4])
reg = get_registry()
reg.ensure_loaded()
base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
sp = ScenarioParams(farms=farms, fog_nodes=max(1, farms // 2), intensity=intensity, duration_s=1800, stress="normal")
topo, spec, settings = sp.build()
t0 = time.perf_counter()
trace = generate_trace(spec, topo, seed)
t1 = time.perf_counter()
sim = simulate(
    topo,
    trace,
    reg.create(f"placement:{alg}"),
    reg.create("queue_discipline:" + ("aura" if alg == "aura" else "edf")),
    settings,
    seed=seed,
)
t2 = time.perf_counter()
m = compute_metrics(sim)
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print(
    json.dumps(
        {
            "farms": farms,
            "intensity": intensity,
            "alg": alg,
            "seed": seed,
            "nodes": len(topo.nodes),
            "tasks": len(trace.tasks),
            "trace_s": t1 - t0,
            "sim_s": t2 - t1,
            "peak_mb": peak / 1024,
            "base_mb": base / 1024,
            "urgent": m["urgent_deadline_success_rate"],
        }
    )
)
