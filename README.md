# SmartAgri-Fog

**Intelligent Cloud-Enabled Framework for Smart Agriculture**: a research platform for designing, simulating,
comparing and evaluating cloud–fog–edge computing strategies for agriculture.

Developed for the PhD research *"Design and Development of an Efficient Cloud-Enabled Framework for Smart
Agriculture."*

> **Status: Phase 1 in progress (1a simulator, 1b experiments and 1c network designer done).** Every feature carries an explicit status: *Implemented*, *Simulated*,
> *Needs integration* or *Planned*. Planned features are listed with the phase they arrive in and never
> produce results. Synthetic data is always labelled as synthetic.

## Quick start (Windows, PowerShell)

```powershell
cd D:\dev\smartagri-fog
.\scripts\setup.ps1     # install everything and build the interface
.\scripts\start.ps1     # start the platform; rebuilds the interface automatically after git pull
```

Full instructions: [docs/getting-started.md](docs/getting-started.md).

## What works so far

| Area | What works |
| --- | --- |
| Web interface | Grouped navigation for all 27 planned pages, light/dark themes, English/Hindi, beginner and researcher modes, Ctrl+K search |
| Algorithm catalogue | 100 entries (88 implemented) with status badges and roadmap phases; forms generated from parameter schemas |
| Jobs | Background execution in worker processes, live progress over WebSocket, cancellation, results on disk |
| Data | SQLite database with automatic migrations; projects; per-user settings; audit log |
| Access | Local single-user mode; roles and permissions (admin, researcher, farmer, expert) for shared deployments |
| Demo | A synthetic soil-moisture generator that exercises the whole pipeline |
| Simulator (Phase 1a) | Discrete-event simulation of farm IoT-edge-fog-cloud networks; 22 placement policies and 6 queue disciplines; replicated comparisons with 95% confidence intervals; validated against M/M/1 queueing theory. See [docs/simulation-model.md](docs/simulation-model.md) |
| Experiments (Phase 1b) | Saved, frozen experiment definitions; 30-replication runs with Friedman, Nemenyi, Holm-corrected Wilcoxon and A12 effect sizes; CSV, LaTeX and YAML exports. See [docs/experiments.md](docs/experiments.md) |
| Network designer (Phase 1c) | Drag-and-drop topology designer (Cytoscape.js) with generator, validation and JSON import/export; workload editor with load preview; simulations and experiments on saved designs with per-device results. See [docs/designing-networks.md](docs/designing-networks.md) |
| Literature review (Phase 1d) | Import BibTeX or CSL JSON from Zotero and databases with duplicate detection; PRISMA 2020 screening with live flow counts; tagging by layer, technique, metric, domain and evaluation; research-gap matrix; BibTeX, CSV and LaTeX exports. See [docs/literature-review.md](docs/literature-review.md) |
| iFogSim reproduction (Phase 1e) | Module-based simulator following iFogSim's model; the paper's EEG game case study with results next to the published figures, including the parts that don't match. See [docs/ifogsim-reproduction.md](docs/ifogsim-reproduction.md) |
| Task-graph scheduling | HEFT and CPOP, validated against the published example (schedule lengths 80 and 86); seeded random-graph experiments with significance tests. See [docs/dag-scheduling.md](docs/dag-scheduling.md) |
| Farms and irrigation (Phase 2a) | Farms and fields drawn on a satellite map; daily weather from Open-Meteo, station CSV or a synthetic generator; FAO-56 ET₀ and soil-water balance with irrigation advice, validated against FAO-56 worked examples. See [docs/farms-and-irrigation.md](docs/farms-and-irrigation.md) |
| Devices and digital twin (Phase 2b) | Simulated and real soil-moisture sensors, weather stations, valves and gateways; token-based HTTP ingestion; sensor-corrected FAO-56 balance; a digital-twin map of field water status; a closed-loop experiment comparing model-only, sensor and Kalman-filter irrigation. See [docs/devices-and-twin.md](docs/devices-and-twin.md) |
| Data retrieval framework (Phase 3a) | Edge processing of sensor streams: validation (range, Hampel spikes, stuck), smoothing, alerts with persistence, hysteresis and cool-down, trend-based early warnings, send-on-delta, and task emission for the scheduler; ground-truth scenarios and an experiment comparing cloud and edge architectures. See [docs/retrieval-framework.md](docs/retrieval-framework.md) |
| Data acquisition (Phase 3b) | Upload CSV, Excel or JSON datasets with declared origin and source; column profiling, mapping to sensor metrics, data-quality report, tidy export, and processing by the retrieval framework. See [docs/data-acquisition.md](docs/data-acquisition.md) |
| Metaheuristic schedulers (Phase 4a) | GA, PSO, ACO, Grey Wolf, Whale and NSGA-II (plus random search) as batch schedulers with an equal evaluation budget, validated against brute force; a benchmark on frozen scheduling windows with convergence curves, a Pareto front and statistics; the Optimization lab page. See [docs/optimisation.md](docs/optimisation.md) |
| Learned scheduler (Phase 4b) | A Deep Q-Network online scheduler in numpy (no GPU), trained on fresh simulated workloads and tested on held-out ones against MCT, edge-ward, least-loaded and random placement, with learning curves and statistics. See [docs/optimisation.md](docs/optimisation.md) |
| PPO scheduler (Phase 7f) | A second learned online scheduler trained with Proximal Policy Optimization (clipped surrogate, GAE, entropy bonus) in numpy, on the same features and reward as the DQN; trained and compared with the DQN and greedy baselines on held-out workloads. See [docs/optimisation.md](docs/optimisation.md) |
| Stress scenarios (Phase 4c) | Data age and freshness bounds (AoI) on tasks; monsoon-burst and heat-wave surges with imperfect early warnings; scheduled cloud disconnection and fog failure; metrics for stale decisions, decision value and autonomy; a Scenario choice on every simulation form. See [docs/scenarios.md](docs/scenarios.md) |
| AURA, the proposed scheduler (Phase 4d) | Two tiers (online urgent placement by AoI-aware decision value; NSGA-II for strategic tasks), anticipatory reservation from early warnings, replication of critical tasks; five ablations; a Performance evaluation page that runs AURA against the baselines on every scenario and checks hypotheses H1 to H4. See [docs/aura.md](docs/aura.md) |
| AURA final evaluation (Phase 7g) | 30 seeded workloads per scenario × 5 scenarios × 13 algorithms (AURA, five ablations, five greedy baselines, DQN and PPO) = 1,950 simulations, with Holm-corrected Wilcoxon tests and A12, hypothesis verdicts H1–H4, a 30-workload repeat of the H2 static-reservation follow-up, and a tool to merge per-scenario runs (`python -m smartagri_proposed.merge`). See [docs/aura-evaluation.md](docs/aura-evaluation.md) |
| Reports and exports (Phase 5a) | For any finished job: a PDF report, LaTeX tables and vector figures for Overleaf, an Excel workbook, and a reproducibility bundle with data, versions and the re-run command; also `smartagri report` on the command line. See [docs/reports.md](docs/reports.md) |
| Parameter sweeps (Phase 5b) | Vary one scenario setting (farms, load, fog servers...) or a policy parameter and compare algorithms at every value with CIs, tests against a reference and simulator run time; a Parameter sweep tab on the Performance evaluation page. Includes the H2 follow-up on static against anticipatory reservation. See [docs/sweeps.md](docs/sweeps.md) |
| ML lab (Phase 6a, 7f) | Compare 11 classifiers or 10 regressors, including XGBoost and LightGBM and the majority and mean baselines, on a registered dataset with seeded repeated k-fold cross-validation, preprocessing inside each fold, corrected confidence intervals and corrected resampled t-tests; confusion matrices, permutation importance, training time and model size; saved model versions that re-train reproducibly and predict new rows. See [docs/ml-lab.md](docs/ml-lab.md) |
| Forecasting lab (Phase 7f) | Daily series forecasting with rolling-origin, year-by-year evaluation: persistence, ridge, XGBoost, LightGBM and MLP on the look-back window, and LSTM, GRU and Transformer in PyTorch (optional, CPU: `uv sync --group deep`); RMSE/MAE by day ahead, skill against persistence, paired Wilcoxon and Friedman tests over site-years, training time and model size. Real sample: NASA POWER soil wetness and weather for six Indian districts, 2010–2024. See [docs/forecasting.md](docs/forecasting.md) |
| Data processing lab (Phase 6a) | Data quality, correlations and PCA; k-means, hierarchical, fuzzy c-means and DBSCAN compared over the same seeded subsamples with silhouette, stability and agreement with known groups; robust z-score, Isolation Forest, LOF, One-Class SVM and an autoencoder compared against known faults or by agreement and stability. A synthetic sample dataset is included. See [docs/data-processing.md](docs/data-processing.md) |
| Crop health (Phase 6b) | Upload labelled leaf photos as a ZIP (folders or labels.csv with leaf groups); 58 colour, lesion, texture and shape measurements per photo on the CPU; classifiers compared with the ML lab's protocol, with grouped folds against near-duplicate photos; saved versions diagnose new photos with probabilities, cautions (no leaf, unlike the training photos, uncertain, seen in training) and only human-written advice. Synthetic leaves included, and a helper for PlantVillage. See [docs/crop-health.md](docs/crop-health.md) |
| Deep image models (Phase 7f) | A small CNN trained from scratch and ImageNet ResNet-18 and EfficientNet-B0 (frozen + logistic regression, or last stage fine-tuned) in PyTorch on the CPU, compared with the hand-crafted measurements on the same leaf-grouped folds with corrected t-tests, per-class recall and cost per photo (optional: `uv sync --group deep`). YOLO stays planned: it needs photos with boxes drawn around pests. See [docs/crop-health.md](docs/crop-health.md) |
| Federated learning (Phase 7a) | Split a registered dataset across simulated farms (by a column, IID or non-IID Dirichlet) and compare centralised, local-only, FedAvg, FedProx and fog-hierarchical FedAvg on identical splits and seeds: accuracy per round, worst farm, exact farm-fog and fog-cloud traffic, estimated time, repeated runs with tests; on the Advanced modules page. See [docs/federated-learning.md](docs/federated-learning.md) |
| Explainable AI (Phase 7b) | Shapley values (exact up to 10 inputs, seeded sampling above) for any saved model: "why this prediction?" in the ML lab, model-wide importance, contribution-by-value plots and partial dependence with individual curves on the Advanced modules page; crop-health diagnoses split by measurement family, with a picture of what was measured. See [docs/explainable-ai.md](docs/explainable-ai.md) |
| Scheduling decisions and resources (Phase 7c) | Run up to four schedulers on the same simulated workload and see why each placed a task where it did: the candidates it weighed (AURA's own scores, or a shared estimate), the node chosen and the outcome; a comparison of tasks one scheduler saved and the other missed; a per-core task timeline; node utilisation, queue, power and link heatmaps on the Resources page. Tracing never changes the results (tested). See [docs/scheduling-trace.md](docs/scheduling-trace.md) |
| Remote sensing (Phase 7d) | Sentinel-2 images of a farm: find and download only the farm's area from the free Earth Search archive, upload a scene (band ZIP, SAFE product or GeoTIFF), or load the bundled real sample (7 dates over wheat near Sangrur, Punjab). NDVI, EVI, SAVI, GNDVI, NDMI and NDWI per field with clouds left out, time series against FAO-56 crop stages, management zones with a check on whether they are stable across dates and seasons. See [docs/remote-sensing.md](docs/remote-sensing.md) |
| Edge AI profiling (Phase 7d) | Will a model run on a farm's edge device? Accuracy (repeated cross-validation), file size, time per prediction, throughput and memory measured on this computer, for each model and its smaller versions (float32/float16/int8 weights, fewer trees, fewer stored points) scored on the same folds; time per photo for the leaf-measurement pipeline; a calibration workload to compare devices; an optional device-limits check. See [docs/edge-ai.md](docs/edge-ai.md) |
| Security & privacy (Phase 7e) | Checks of this installation (local mode, secret, HTTPS, devices, stored data, failed attempts) with what to do; device identities with token age, rotation, disabling and signed readings (HMAC-SHA256 with replay protection) plus a standard-library device script; optional HTTPS with a self-signed certificate (`uv run smartagri-api --make-cert`); passwords hashed with scrypt at the OWASP setting and upgraded at login; role and permission matrix and a filterable audit log. See [docs/security.md](docs/security.md) |
| Security-aware scheduling (Phase 7e) | Simulation study of the privacy/deadline trade-off: trust levels relative to each farm, task sensitivities, AES-256-GCM cost (edge from a published Raspberry Pi 4 benchmark, fog/cloud measured here), and four modes on top of any scheduler (unaware, encrypt in transit, trusted nodes only, trusted first with deadline fallback), compared on identical workloads with paired tests. See [docs/security-scheduling.md](docs/security-scheduling.md) |
| Command line | `uv run smartagri plugins list`, `uv run smartagri experiment run experiments/rural-baseline.yaml --out results/x`, `uv run smartagri plugins run simulation:ifogsim_eeg --out results/eeg` |

## Architecture

```text
apps/web            React + TypeScript interface
apps/api            FastAPI: routes, database, jobs (thin layer)
packages/core       smartagri_core: all science, no web code
packages/proposed   the proposed AURA algorithm (separate package)
docs/               guides and architecture decision records
```

Design decisions are recorded in [docs/adr](docs/adr). To add an algorithm, see
[docs/adding-an-algorithm.md](docs/adding-an-algorithm.md).
