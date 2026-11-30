# AURA: final evaluation with 30 workloads (Phase 7g)

Status: **complete**. This is the evaluation for the paper. It repeats the Phase 4d evaluation
([aura.md](aura.md)) with **30 seeded workloads per scenario** instead of 10, adds the two learned schedulers
(DQN and PPO) as baselines, and repeats the H2 follow-up (anticipatory against static reservation) with 30
workloads. All workloads are synthetic (see [scenarios.md](scenarios.md)); results are labelled *Synthetic data*.

Results: [data/aura-evaluation-30.json](data/aura-evaluation-30.json) (all five scenarios, merged) and
[data/h2-static-reservation-30.json](data/h2-static-reservation-30.json) (H2 follow-up).

## Set-up

- **Network:** the default farm network: 4 farms, 8 gateways, 4 edge devices, 2 fog servers, 1 cloud.
- **Load:** intensity 100 (busy season), 30 simulated minutes per run (44,012 tasks in a normal run, 68,305 in a
  monsoon burst and 72,912 in a heat wave for seed 1).
- **Scenarios:** normal load with data freshness, monsoon burst, heat wave, cloud disconnection, fog server failure.
- **Workloads:** seeds 1–30 in every scenario, identical for every algorithm.
- **Algorithms (13):** AURA; its five ablations (without AoI, without reservation, with static 30% reservation,
  without reliability, single tier); MCT, MCT with AURA's queue, edge-ward, cloud-only, least-loaded; and the DQN
  and PPO learned schedulers, each trained on fresh workloads of the same scenario (20 and 40 episodes as long as the
  test, seeds disjoint from the test seeds).
- **Runs:** 13 algorithms × 5 scenarios × 30 workloads = **1,950 simulations**, about 2¼ hours on the 2-core
  development machine (two scenarios at a time), run one scenario at a time and merged with `smartagri_proposed.merge` (tested to give exactly
  the tables, tests and verdicts of a single run).
- **Statistics:** for each scenario and metric, AURA against each other algorithm with a paired Wilcoxon
  signed-rank test over the 30 workloads, Holm-corrected over the 12 comparisons, with the Vargha–Delaney A12
  effect size.

**Left out at 30 workloads:** the batch schedulers Min-Min and NSGA-II. One 30-minute Min-Min run takes about 8
times as long as an AURA run (56 s against 7 s on the earlier server), so including them would have tripled the
run time. In the 10-workload evaluation they met only 59–77% of urgent deadlines even under normal load, far
below every online scheduler, because their 5-second batch window delays tasks with 2-second deadlines; see
[aura.md](aura.md). Their results are not repeated here.

In the tables, values are mean ± 95% confidence interval over the 30 workloads:

- ▼ means AURA is significantly better than that algorithm on that metric;
- ▲ means that algorithm is significantly better than AURA.

The marks come from the paired tests, so with very small differences they can disagree with the means: a few
outlying workloads can move a mean while AURA still wins most pairs (for example decision value against static
reservation in the monsoon burst).

## Results

### Normal load (with data freshness)

| Algorithm | Urgent deadlines met (%) | Stale decisions (%) | Decision value (%) | 95th pct response (s) | Dynamic energy (kJ) | Cloud cost ($) | Autonomy (%) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **AURA (proposed)** | 99.93 ± 0.02 | 1.04 ± 0.02 | 99.96 ± 0.00 | 8.05 ± 0.04 | 95.40 ± 0.56 | 0.235 ± 0.005 | 72.95 ± 0.31 |
| AURA without AoI | 99.96 ± 0.01 | 1.92 ± 0.03 ▼ | 99.85 ± 0.00 ▼ | 8.40 ± 0.04 ▼ | 100.0 ± 0.6 ▼ | 0.221 ± 0.005 ▲ | 75.35 ± 0.28 ▲ |
| AURA without reservation | 99.98 ± 0.01 ▲ | 1.05 ± 0.02 | 99.96 ± 0.00 ▲ | 8.07 ± 0.03 | 94.87 ± 0.53 ▲ | 0.237 ± 0.005 ▼ | 73.05 ± 0.32 |
| AURA with static reservation | 99.94 ± 0.02 | 1.04 ± 0.02 | 99.96 ± 0.00 | 8.08 ± 0.04 | 95.23 ± 0.55 ▲ | 0.236 ± 0.005 ▼ | 72.91 ± 0.28 |
| AURA without reliability | 99.94 ± 0.02 | 1.04 ± 0.02 | 99.96 ± 0.00 | 8.05 ± 0.03 | 95.41 ± 0.58 | 0.235 ± 0.005 | 73.03 ± 0.27 |
| AURA single tier | 97.46 ± 0.10 ▼ | 1.26 ± 0.03 ▼ | 99.50 ± 0.03 ▼ | 14.37 ± 0.22 ▼ | 146.5 ± 0.7 ▼ | 0.078 ± 0.004 ▲ | 49.48 ± 0.58 ▼ |
| MCT | 99.99 ± 0.00 ▲ | 2.66 ± 0.04 ▼ | 99.78 ± 0.00 ▼ | 8.39 ± 0.07 ▼ | 99.20 ± 0.59 ▼ | 0.222 ± 0.005 ▲ | 99.80 ± 0.03 ▲ |
| MCT + AURA queue | 99.98 ± 0.00 ▲ | 2.02 ± 0.03 ▼ | 99.85 ± 0.00 ▼ | 8.33 ± 0.07 ▼ | 99.20 ± 0.59 ▼ | 0.222 ± 0.005 ▲ | 99.80 ± 0.03 ▲ |
| Edge-ward | 100.0 ± 0.0 ▲ | 1.00 ± 0.02 ▲ | 99.95 ± 0.00 ▼ | 4.66 ± 0.02 ▲ | 47.17 ± 0.30 ▲ | 0.385 ± 0.005 ▼ | 14.04 ± 0.43 ▼ |
| Cloud-only | 100.0 ± 0.0 ▲ | 0.93 ± 0.02 ▲ | 99.96 ± 0.00 ▲ | 4.59 ± 0.02 ▲ | 27.77 ± 0.31 ▲ | 0.446 ± 0.005 ▼ | 0.00 ± 0.00 ▼ |
| Least loaded | 99.94 ± 0.01 | 1.34 ± 0.03 ▼ | 99.90 ± 0.01 ▼ | 5.30 ± 0.04 ▲ | 65.63 ± 0.69 ▲ | 0.328 ± 0.005 ▼ | 26.65 ± 0.73 ▼ |
| DQN (learned) | 100.0 ± 0.0 ▲ | 1.12 ± 0.02 ▼ | 99.93 ± 0.00 ▼ | 4.63 ± 0.02 ▲ | 53.34 ± 0.48 ▲ | 0.358 ± 0.005 ▼ | 28.88 ± 0.70 ▼ |
| PPO (learned) | 99.99 ± 0.01 ▲ | 1.96 ± 0.05 ▼ | 99.87 ± 0.01 ▼ | 9.73 ± 0.17 ▼ | 126.4 ± 1.4 ▼ | 0.141 ± 0.002 ▲ | 27.21 ± 0.62 ▼ |

### Monsoon burst

| Algorithm | Urgent deadlines met (%) | Stale decisions (%) | Decision value (%) | 95th pct response (s) | Dynamic energy (kJ) | Cloud cost ($) | Autonomy (%) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **AURA (proposed)** | 99.86 ± 0.09 | 1.10 ± 0.04 | 99.87 ± 0.09 | 8.58 ± 0.44 | 110.4 ± 0.5 | 0.340 ± 0.005 | 36.35 ± 0.20 |
| AURA without AoI | 99.85 ± 0.11 | 1.94 ± 0.07 ▼ | 99.72 ± 0.12 ▼ | 9.33 ± 0.80 ▼ | 113.7 ± 0.6 ▼ | 0.330 ± 0.005 ▲ | 37.23 ± 0.17 ▲ |
| AURA without reservation | 99.87 ± 0.06 | 1.18 ± 0.05 ▼ | 99.88 ± 0.05 ▼ | 8.63 ± 0.39 ▼ | 110.7 ± 0.6 ▼ | 0.339 ± 0.005 | 36.09 ± 0.19 ▼ |
| AURA with static reservation | 99.88 ± 0.06 | 1.11 ± 0.03 ▼ | 99.90 ± 0.04 ▼ | 8.50 ± 0.35 | 110.5 ± 0.5 | 0.340 ± 0.005 | 36.18 ± 0.21 ▼ |
| AURA without reliability | 99.86 ± 0.09 | 1.10 ± 0.03 | 99.88 ± 0.09 | 8.60 ± 0.45 | 110.4 ± 0.5 | 0.340 ± 0.005 | 36.34 ± 0.21 |
| AURA single tier | 98.72 ± 0.07 ▼ | 1.13 ± 0.02 ▼ | 99.72 ± 0.02 ▼ | 10.84 ± 0.20 ▼ | 154.8 ± 0.4 ▼ | 0.203 ± 0.005 ▲ | 24.95 ± 0.40 ▼ |
| MCT | 70.91 ± 1.75 ▼ | 12.48 ± 0.99 ▼ | 75.76 ± 0.97 ▼ | 23.21 ± 1.62 ▼ | 113.3 ± 0.5 ▼ | 0.330 ± 0.005 ▲ | 91.19 ± 0.42 ▲ |
| MCT + AURA queue | 77.60 ± 0.62 ▼ | 8.98 ± 0.79 ▼ | 79.56 ± 0.97 ▼ | 20.51 ± 1.51 ▼ | 113.3 ± 0.5 ▼ | 0.330 ± 0.005 ▲ | 91.39 ± 0.35 ▲ |
| Edge-ward | 99.75 ± 0.12 | 1.92 ± 0.14 ▼ | 99.76 ± 0.07 ▼ | 12.03 ± 1.21 ▼ | 56.02 ± 0.39 ▲ | 0.508 ± 0.005 ▼ | 10.55 ± 0.35 ▼ |
| Cloud-only | 74.82 ± 4.32 ▼ | 9.28 ± 1.41 ▼ | 85.75 ± 2.91 ▼ | 27.51 ± 1.98 ▼ | 35.65 ± 0.33 ▲ | 0.573 ± 0.005 ▼ | 0.00 ± 0.00 ▼ |
| Least loaded | 98.45 ± 0.36 ▼ | 2.40 ± 0.13 ▼ | 99.23 ± 0.17 ▼ | 10.07 ± 0.86 ▼ | 83.62 ± 0.80 ▲ | 0.424 ± 0.005 ▼ | 25.71 ± 0.55 ▼ |
| DQN (learned) | 95.53 ± 2.29 ▼ | 3.32 ± 0.76 ▼ | 97.60 ± 1.13 ▼ | 13.81 ± 2.27 ▼ | 117.9 ± 2.4 ▼ | 0.317 ± 0.010 ▲ | 44.12 ± 3.04 ▲ |
| PPO (learned) | 99.38 ± 0.62 | 2.37 ± 0.24 ▼ | 99.42 ± 0.60 ▼ | 32.66 ± 2.12 ▼ | 137.3 ± 1.3 ▼ | 0.256 ± 0.003 ▲ | 23.82 ± 0.54 ▼ |

### Heat wave

| Algorithm | Urgent deadlines met (%) | Stale decisions (%) | Decision value (%) | 95th pct response (s) | Dynamic energy (kJ) | Cloud cost ($) | Autonomy (%) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **AURA (proposed)** | 99.94 ± 0.01 | 1.05 ± 0.01 | 99.95 ± 0.00 | 8.37 ± 0.06 | 117.9 ± 0.5 | 0.346 ± 0.005 | 28.21 ± 0.31 |
| AURA without AoI | 99.97 ± 0.01 ▲ | 1.81 ± 0.02 ▼ | 99.83 ± 0.00 ▼ | 9.34 ± 0.14 ▼ | 120.3 ± 0.5 ▼ | 0.339 ± 0.005 ▲ | 26.59 ± 0.13 ▼ |
| AURA without reservation | 99.85 ± 0.02 ▼ | 1.28 ± 0.03 ▼ | 99.85 ± 0.01 ▼ | 9.74 ± 0.25 ▼ | 118.7 ± 0.5 ▼ | 0.344 ± 0.005 ▲ | 27.13 ± 0.31 ▼ |
| AURA with static reservation | 99.88 ± 0.02 ▼ | 1.14 ± 0.02 ▼ | 99.91 ± 0.01 ▼ | 8.76 ± 0.10 ▼ | 118.4 ± 0.5 ▼ | 0.345 ± 0.005 ▲ | 27.53 ± 0.30 ▼ |
| AURA without reliability | 99.93 ± 0.02 | 1.05 ± 0.01 | 99.95 ± 0.00 | 8.38 ± 0.06 | 118.0 ± 0.5 | 0.346 ± 0.005 | 28.20 ± 0.31 |
| AURA single tier | 99.01 ± 0.07 ▼ | 1.09 ± 0.02 ▼ | 99.77 ± 0.02 ▼ | 12.52 ± 0.29 ▼ | 156.4 ± 0.5 ▼ | 0.228 ± 0.005 ▲ | 18.83 ± 0.34 ▼ |
| MCT | 68.38 ± 0.69 ▼ | 10.03 ± 0.38 ▼ | 77.48 ± 0.94 ▼ | 21.74 ± 0.78 ▼ | 120.3 ± 0.5 ▼ | 0.338 ± 0.005 ▲ | 94.34 ± 0.17 ▲ |
| MCT + AURA queue | 81.11 ± 0.92 ▼ | 6.17 ± 0.24 ▼ | 88.81 ± 0.77 ▼ | 17.47 ± 0.55 ▼ | 120.3 ± 0.5 ▼ | 0.338 ± 0.005 ▲ | 94.30 ± 0.16 ▲ |
| Edge-ward | 99.98 ± 0.01 ▲ | 1.43 ± 0.10 ▼ | 99.92 ± 0.01 ▼ | 6.40 ± 0.67 ▲ | 58.01 ± 0.32 ▲ | 0.531 ± 0.005 ▼ | 10.63 ± 0.29 ▼ |
| Cloud-only | 99.82 ± 0.17 | 1.92 ± 0.09 ▼ | 99.84 ± 0.04 ▼ | 11.72 ± 0.84 ▼ | 37.17 ± 0.31 ▲ | 0.597 ± 0.005 ▼ | 0.00 ± 0.00 ▼ |
| Least loaded | 99.79 ± 0.03 ▼ | 1.57 ± 0.03 ▼ | 99.81 ± 0.02 ▼ | 5.46 ± 0.05 ▲ | 83.55 ± 0.59 ▲ | 0.453 ± 0.005 ▼ | 23.93 ± 0.64 ▼ |
| DQN (learned) | 99.94 ± 0.00 | 1.31 ± 0.02 ▼ | 99.92 ± 0.00 ▼ | 4.98 ± 0.04 ▲ | 97.57 ± 1.16 ▲ | 0.407 ± 0.005 ▼ | 17.17 ± 0.50 ▼ |
| PPO (learned) | 100.00 ± 0.00 ▲ | 1.56 ± 0.02 ▼ | 99.90 ± 0.00 ▼ | 6.32 ± 0.22 ▲ | 127.0 ± 2.3 ▼ | 0.315 ± 0.004 ▲ | 9.73 ± 2.34 ▼ |

### Cloud disconnection

| Algorithm | Urgent deadlines met (%) | Stale decisions (%) | Decision value (%) | 95th pct response (s) | Dynamic energy (kJ) | Cloud cost ($) | Autonomy (%) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **AURA (proposed)** | 93.93 ± 0.63 | 4.43 ± 0.40 | 94.92 ± 0.62 | 45.39 ± 2.92 | 129.4 ± 1.2 | 0.126 ± 0.003 | 82.84 ± 0.39 |
| AURA without AoI | 94.93 ± 0.67 | 5.29 ± 0.42 ▼ | 95.30 ± 0.71 | 44.25 ± 3.16 | 131.4 ± 1.2 ▼ | 0.120 ± 0.003 ▲ | 83.38 ± 0.39 ▲ |
| AURA without reservation | 94.32 ± 0.72 | 4.36 ± 0.43 | 95.19 ± 0.72 | 44.11 ± 3.14 | 129.8 ± 1.2 ▼ | 0.125 ± 0.003 ▲ | 83.24 ± 0.39 |
| AURA with static reservation | 94.23 ± 0.75 | 4.32 ± 0.43 | 95.11 ± 0.68 | 43.39 ± 2.16 | 129.8 ± 1.2 ▼ | 0.125 ± 0.003 ▲ | 83.03 ± 0.41 |
| AURA without reliability | 94.60 ± 0.60 | 4.11 ± 0.31 | 95.52 ± 0.54 | 44.27 ± 2.56 | 129.4 ± 1.2 | 0.127 ± 0.003 | 82.71 ± 0.35 |
| AURA single tier | 86.67 ± 1.07 ▼ | 9.13 ± 0.38 ▼ | 90.69 ± 0.74 ▼ | 167.8 ± 26.5 ▼ | 148.3 ± 0.7 ▼ | 0.072 ± 0.004 ▲ | 77.00 ± 0.64 ▼ |
| MCT | 56.46 ± 0.26 ▼ | 41.67 ± 0.25 ▼ | 57.98 ± 0.21 ▼ | 432.1 ± 18.6 ▼ | 118.7 ± 1.3 ▲ | 0.166 ± 0.003 ▼ | 75.22 ± 0.22 ▼ |
| MCT + AURA queue | 55.94 ± 0.27 ▼ | 41.79 ± 0.43 ▼ | 57.53 ± 0.28 ▼ | 367.2 ± 50.0 ▼ | 118.7 ± 1.3 ▲ | 0.166 ± 0.003 ▼ | 75.29 ± 0.24 ▼ |
| Edge-ward | 67.44 ± 1.40 ▼ | 19.99 ± 1.03 ▼ | 74.78 ± 1.30 ▼ | 94.05 ± 6.12 ▼ | 106.0 ± 1.3 ▲ | 0.206 ± 0.003 ▼ | 53.65 ± 0.19 ▼ |
| Cloud-only | 50.01 ± 0.09 ▼ | 50.46 ± 0.08 ▼ | 49.99 ± 0.09 ▼ | 4.56 ± 0.02 ▲ | 13.79 ± 0.18 ▲ | 0.222 ± 0.003 ▼ | 0.00 ± 0.00 ▼ |
| Least loaded | 67.43 ± 1.10 ▼ | 19.99 ± 0.79 ▼ | 74.68 ± 1.03 ▼ | 89.36 ± 5.48 ▼ | 110.8 ± 1.3 ▲ | 0.191 ± 0.003 ▼ | 57.25 ± 0.36 ▼ |
| DQN (learned) | 53.36 ± 0.46 ▼ | 44.59 ± 0.98 ▼ | 54.91 ± 0.78 ▼ | 5346.4 ± 278.2 ▼ | 108.8 ± 1.2 ▲ | 0.188 ± 0.003 ▼ | 73.37 ± 0.50 ▼ |
| PPO (learned) | 51.19 ± 0.18 ▼ | 43.92 ± 0.61 ▼ | 53.76 ± 0.36 ▼ | 1189.5 ± 56.0 ▼ | 140.9 ± 1.9 ▼ | 0.091 ± 0.001 ▲ | 54.88 ± 0.17 ▼ |

### Fog server failure

| Algorithm | Urgent deadlines met (%) | Stale decisions (%) | Decision value (%) | 95th pct response (s) | Dynamic energy (kJ) | Cloud cost ($) | Autonomy (%) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **AURA (proposed)** | 99.88 ± 0.02 | 1.06 ± 0.02 | 99.94 ± 0.01 | 9.05 ± 0.11 | 92.34 ± 0.50 | 0.244 ± 0.005 | 72.84 ± 0.45 |
| AURA without AoI | 99.92 ± 0.02 ▲ | 2.26 ± 0.04 ▼ | 99.78 ± 0.01 ▼ | 10.86 ± 0.17 ▼ | 95.35 ± 0.57 ▼ | 0.235 ± 0.005 ▲ | 71.61 ± 0.58 ▼ |
| AURA without reservation | 99.71 ± 0.03 ▼ | 1.50 ± 0.05 ▼ | 99.73 ± 0.02 ▼ | 10.84 ± 0.21 ▼ | 93.21 ± 0.52 ▼ | 0.241 ± 0.005 ▲ | 71.69 ± 0.52 ▼ |
| AURA with static reservation | 99.75 ± 0.04 ▼ | 1.26 ± 0.04 ▼ | 99.84 ± 0.02 ▼ | 10.12 ± 0.18 ▼ | 93.03 ± 0.52 ▼ | 0.242 ± 0.005 ▲ | 72.18 ± 0.50 ▼ |
| AURA without reliability | 99.89 ± 0.02 | 1.07 ± 0.02 ▼ | 99.94 ± 0.01 | 8.52 ± 0.06 ▲ | 91.44 ± 0.52 ▲ | 0.246 ± 0.005 ▼ | 64.78 ± 0.48 ▼ |
| AURA single tier | 92.83 ± 0.36 ▼ | 2.30 ± 0.14 ▼ | 97.98 ± 0.19 ▼ | 19.56 ± 0.89 ▼ | 126.2 ± 0.4 ▼ | 0.139 ± 0.005 ▲ | 46.86 ± 0.72 ▼ |
| MCT | 99.90 ± 0.06 | 3.19 ± 0.08 ▼ | 99.71 ± 0.02 ▼ | 13.57 ± 0.81 ▼ | 94.47 ± 0.53 ▼ | 0.236 ± 0.005 ▲ | 98.98 ± 0.07 ▲ |
| MCT + AURA queue | 99.97 ± 0.01 ▲ | 2.21 ± 0.05 ▼ | 99.81 ± 0.01 ▼ | 12.63 ± 0.74 ▼ | 94.47 ± 0.53 ▼ | 0.236 ± 0.005 ▲ | 98.99 ± 0.06 ▲ |
| Edge-ward | 100.0 ± 0.0 ▲ | 1.00 ± 0.02 ▲ | 99.95 ± 0.00 ▲ | 4.65 ± 0.02 ▲ | 45.07 ± 0.31 ▲ | 0.391 ± 0.005 ▼ | 12.60 ± 0.37 ▼ |
| Cloud-only | 100.0 ± 0.0 ▲ | 0.93 ± 0.02 ▲ | 99.96 ± 0.00 ▲ | 4.59 ± 0.02 ▲ | 27.77 ± 0.31 ▲ | 0.446 ± 0.005 ▼ | 0.00 ± 0.00 ▼ |
| Least loaded | 99.93 ± 0.02 ▲ | 1.34 ± 0.04 ▼ | 99.89 ± 0.01 ▼ | 5.28 ± 0.05 ▲ | 61.47 ± 0.65 ▲ | 0.341 ± 0.005 ▼ | 23.93 ± 0.80 ▼ |
| DQN (learned) | 100.00 ± 0.00 ▲ | 1.48 ± 0.03 ▼ | 99.92 ± 0.00 ▼ | 4.86 ± 0.06 ▲ | 80.38 ± 0.83 ▲ | 0.279 ± 0.004 ▼ | 62.72 ± 0.42 ▼ |
| PPO (learned) | 100.00 ± 0.00 ▲ | 1.28 ± 0.05 ▼ | 99.93 ± 0.01 | 7.96 ± 1.71 | 116.7 ± 1.2 ▼ | 0.169 ± 0.004 ▲ | 10.21 ± 0.57 ▼ |

## Hypotheses

**H1: AURA raises urgent deadline success and freshness compliance over the baselines under burst and failure
scenarios.** Verdict: **mixed** (unchanged from 10 workloads).

- **Cloud disconnection: supported.** AURA met 93.9% of urgent deadlines; the best baselines, edge-ward and
  least-loaded, met 67.4%, the DQN 53.4% and PPO 51.2%. AURA's stale decisions were 4.4% against 20.0% for the
  best baseline. AURA was significantly better than all seven baselines on both measures.
- **Monsoon burst: partly supported.** On urgent deadlines AURA (99.86%) was significantly better than MCT, MCT with
  AURA's queue, cloud-only, least-loaded and the DQN, and not significantly different from edge-ward (99.75%) or
  PPO (99.38%). It had fewer stale decisions than every baseline (1.10% against 1.92% for edge-ward, the next best).
- **Heat wave: not supported.** Edge-ward (99.98%) and PPO (100.00%) met slightly more urgent deadlines than AURA
  (99.94%), significantly. AURA still had fewer stale decisions than every baseline.
- **Fog server failure: not supported.** Six baselines met slightly more urgent deadlines (99.93–100% against
  99.88%), and edge-ward and cloud-only had slightly fewer stale decisions. The cloud absorbs the lost fog capacity
  easily in this network.

**H2: anticipatory reservation beats static reservation during surges.** Verdict: **not supported** against a
static reservation of the right size; see the follow-up below.

- Against the ablation's static 30% reservation, AURA was better in the heat wave (urgent deadlines A12 0.81,
  decision value A12 1.00) and better on decision value in the monsoon burst (A12 0.75; urgent deadlines not
  different).

- **Follow-up with 30 workloads:** AURA against AURA with static reservation at 30%, 45% and 60% of edge and fog
  capacity (same settings, seeds 1–30; result in `data/h2-static-reservation-30.json`):

  | Static share | Heat wave: urgent deadlines | Heat wave: decision value | Monsoon burst: urgent deadlines | Monsoon burst: decision value |
  | --- | --- | --- | --- | --- |
  | 30% | AURA better (99.94% vs 99.88%, A12 0.81) | AURA better (A12 1.00) | no difference | AURA better (A12 0.75) |
  | 45% | AURA better (99.94% vs 99.91%, A12 0.70) | AURA better (A12 0.88) | no difference | no difference |
  | 60% | **no difference** (99.94% vs 99.94%) | **no difference** | no difference | no difference |

  At 60%, static reservation matches AURA on urgent deadlines, decision value, energy and cost in both scenarios. In
  the heat wave it even had slightly fewer stale decisions (1.045% against 1.049%, Holm p = 0.03, A12 0.46).
  Thirty workloads separate AURA from the 45% static share in the heat wave, which ten workloads could not, but the
  conclusion is unchanged: **at this load, the benefit comes from reserving a large share of edge and fog capacity;
  anticipating surges from early warnings adds nothing measurable once the static share is large enough.** The
  anticipation claim should not be made from these results.

**H3: under cloud disconnection AURA completes more urgent work locally.** Verdict: **supported.**

- AURA's autonomy ratio was 82.8%, significantly higher than every baseline (A12 = 1.00 against each): MCT 75.2%,
  DQN 73.4%, least-loaded 57.3%, PPO 54.9%, edge-ward 53.7%, cloud-only 0%.
- At 10 workloads this was "partly supported" only because NSGA-II tied with AURA on autonomy (while meeting 48% of
  urgent deadlines); NSGA-II is not in this evaluation.

**H4: the strategic tier lowers energy and cost compared with single-tier AURA and edge-ward without hurting urgent
deadlines.** Verdict: **not supported** as stated (unchanged).

- Against single-tier AURA, the strategic tier lowered energy by 13–35% and raised urgent deadline success in every
  scenario (by 0.9–7.3 points), but raised cloud cost by 52–202%.
- Against edge-ward, AURA used 1.2–2.1 times the energy (edge-ward runs most work in the more efficient cloud) at
  33–39% lower cloud cost.
- The tier trades cloud cost for energy and urgent performance; it does not lower both.

## Other findings

- **Data freshness matters.** Without the AoI term, AURA made 73–113% more stale decisions in the normal, monsoon,
  heat-wave and fog-failure scenarios and 19% more under cloud disconnection, all significant, and (except under
  cloud disconnection) lower decision value.
- **AURA's queue alone is not enough.** MCT with AURA's queue improved on MCT in the heat wave (68.4% → 81.1% urgent
  deadlines) and the monsoon burst (70.9% → 77.6%) but stayed far below AURA.
- **Reliability weighting matters only after a failure.** In the fog-failure scenario, AURA without reliability kept
  8.1 points less work local (64.8% against 72.8% autonomy); elsewhere it made no significant difference to
  deadlines.
- **The learned schedulers are strong when nothing breaks and weak when the cloud disappears.** In the normal, heat
  wave and fog failure scenarios the DQN and PPO met 99.9–100% of urgent deadlines, and the DQN had among the lowest
  95th-percentile response times. Under cloud disconnection both collapsed to 51–53%, below every greedy baseline,
  even though they were trained on that scenario. PPO used the most energy of the seven baselines in every scenario
  (only single-tier AURA used more) and the least cloud money of them, the same reward-design effect as in
  [optimisation.md](optimisation.md).
- **Run time per 30-minute simulation** (mean over all runs on the development machine): AURA 8.1 s, its ablations
  2.9–8.1 s, MCT 1.9 s, edge-ward 1.2 s, cloud-only 1.1 s, least-loaded 1.3 s. The DQN (10.1 s) and PPO (28.0 s)
  means include their training, which happens once per scenario in the first run.

## Compared with the 10-workload evaluation

Every verdict for H1 (mixed), H2 against static 30% (mixed) and H4 (not supported) is unchanged. H3 moves from
"partly supported" to "supported" only because NSGA-II is not included. The main numbers moved little: AURA's
urgent deadline success under cloud disconnection 94.5% → 93.9%, and stale decisions 4.3% → 4.4%. Confidence
intervals are 40–57% narrower, as expected with three times as many workloads.

## Limitations

- **All workloads are synthetic**, on one network at one load level (intensity 100).
- **Min-Min and NSGA-II were not rerun** at 30 workloads (see Set-up).
- **The learned schedulers were not tuned** and share a reward that does not weigh energy by task size.
- **Replication was never triggered** in these scenarios (success probability never fell below 0.95), as before.
- **α and β are design choices** that place AURA on the energy–cost trade-off; other weights would move it.

## Running it yourself

From PowerShell, one scenario at a time (each took 40–65 minutes on the development machine), then merge:

```powershell
cd D:\dev\smartagri-fog
$algs = '"aura","aura_noaoi","aura_noreserve","aura_staticreserve","aura_noreliability","aura_singletier","mct","mct@aura","edge_ward","cloud_only","least_loaded","dqn","ppo"'
foreach ($s in "normal","monsoon_burst","heat_wave","cloud_disconnection","fog_failure") {
  Set-Content -Path "aura-$s.json" -Value ('{"replications": 30, "scenarios": ["' + $s + '"], "algorithms": [' + $algs + ']}')
  uv run smartagri plugins run simulation:aura_evaluation --params "aura-$s.json" --out "results\aura-$s"
}
uv run python -m smartagri_proposed.merge results\aura-normal\result.json results\aura-monsoon_burst\result.json results\aura-heat_wave\result.json results\aura-cloud_disconnection\result.json results\aura-fog_failure\result.json --out results\aura-30.json
```

The H2 follow-up is a parameter sweep of the static share (0.3, 0.45, 0.6) with 30 workloads:

```powershell
uv run smartagri plugins run simulation:sweep --params docs\data\samples\h2-sweep-heat-wave-30.json --out results\h2-heat
```
