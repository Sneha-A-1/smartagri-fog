# Parameter sweeps (Phase 5b)

A sweep runs the same algorithms while one setting takes a list of values. Use it for scalability (how
results and the simulator's run time change with network size), load sensitivity, and policy-parameter studies.

- **In the platform:** Research → Performance evaluation → **Parameter sweep** tab.
- **Command line:** `uv run smartagri plugins run simulation:sweep --params my-sweep.json --out results\my-sweep`
- **Report:** results export like any job (Reports page, or `smartagri report`). Each metric becomes a line figure with 95% confidence bands, plus a table with significance marks and a run-time figure.

## What can be swept

- **Scenario settings:** `farms`, `gateways_per_farm`, `edge_per_farm`, `fog_nodes`, `intensity`, `duration_s`,
  `window_s`, `wan_bandwidth_mbps`, `mtbf_edge_s`, `mtbf_fog_s`, `mttr_s`.
- **Placement parameters**, for example AURA's `static_share`, `kappa` or `r_max`, or an optimiser's `budget`.
  - The value is passed to every chosen algorithm that has that parameter. The others run unchanged at every value, which makes them a fixed reference line.
  - AURA's anticipatory variant also accepts `static_share` but does not use it, so its line is flat.

## How it is run

- **Identical workloads.** At every value, each replication uses one seeded workload that every algorithm runs on (seed = base seed + replication).
- **Statistics.** Results are the mean and 95% CI per value.
- **Tests.** With a reference algorithm, each other algorithm is compared with it at every value by a paired Wilcoxon test (Holm-corrected over the comparisons at that value) with A12.
  - **Too few workloads make significance impossible.** A paired Wilcoxon test needs at least 6 workloads per value to reach p < 0.05 at all. With the Holm correction it needs more: 7 for 3 comparisons, 9 for 12. The default is 10, and the page warns when the chosen number is too small.
- **Simulator run time** per run is recorded at every value. This is the scalability measure for the simulator itself, on the machine that ran it.

## Example results

These two sweeps used 5 workloads per value, which is too few for any test to be significant. Read them as trends with
confidence intervals. The data is in `docs/data/`.

### Scalability: 1 to 16 farms

- **Setup:** normal scenario with data freshness, intensity 60, 15 simulated minutes.
- **Only the farms grow:** each farm adds 2 gateways and 1 edge device, while the 2 fog servers and the cloud stay fixed.

| Farms | Tasks per run | Urgent deadlines met: AURA / MCT / Edge-ward / Least loaded | Stale decisions: AURA / MCT / Edge-ward / Least loaded | Simulator run time (s): AURA / MCT |
| --- | --- | --- | --- | --- |
| 1 | 3,341 | 100 / 100 / 100 / 100% | 0.72 / 0.80 / 0.84 / 0.95% | 2.1 / 0.1 |
| 2 | 6,398 | 100 / 100 / 100 / 100% | 0.90 / 1.23 / 1.02 / 1.23% | 3.6 / 0.3 |
| 4 | 12,991 | 99.97 / 100 / 100 / 99.997% | 1.04 / 1.72 / 1.07 / 1.41% | 4.3 / 0.7 |
| 8 | 26,210 | 99.91 / 100 / 100 / 99.84% | 1.04 / 1.80 / 1.06 / 1.53% | 6.0 / 1.8 |
| 16 | 51,473 | 98.8 / 98.4 / 99.9 / 94.6% | 2.08 / 5.88 / 2.50 / 4.57% | 12.1 / 4.6 |

- **At 16 farms the shared fog and cloud saturate.**
  - Least-loaded drops to 94.6% of urgent deadlines.
  - AURA has the fewest stale decisions and the lowest 95th-percentile response (20 s, against 29–36 s for the others).
  - Edge-ward meets the most urgent deadlines but uses about half of AURA's energy and 1.7× its cloud cost.
- **AURA's run time grows roughly in proportion to the number of tasks**, plus a fixed cost of about 2 s for the NSGA-II windows. A 15-minute, 16-farm run with 51,000 tasks takes 12 s.

### Load: intensity 20 to 140

- **Setup:** 4 farms, normal scenario, 15 simulated minutes.
- **MCT collapses at intensity 140.** It met 84% of urgent deadlines and made 7.8% stale decisions, while AURA, edge-ward and least-loaded stayed above 99.7%.
- **AURA's stale decisions stay near 1% at every load.**
- **AURA's 95th-percentile response is high at light load** (15 s at intensity 20). The tail most likely comes from strategic tasks waiting for their batch window and being sent to the cloud. Urgent deadlines were still all met.

### The H2 check: static against anticipatory reservation

A sweep of AURA's `static_share` (30%, 45%, 60%) settled the open question from Phase 4d. A static reservation at
60% performs the same as AURA's anticipatory reservation in the monsoon burst and the heat wave, and also at
lighter load. See the H2 section of [aura.md](aura.md).
