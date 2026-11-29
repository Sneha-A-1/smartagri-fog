# Federated learning lab (Phase 7a)

The federated learning lab simulates several farms training one shared classifier without sending their raw data anywhere. It compares that with pooling everything in the cloud and with each farm training alone.

- **In the platform:** Research → **Advanced modules** → *Federated learning*.
- **Command line:**
  ```powershell
  uv run smartagri plugins run analysis:federated --params docs\data\samples\federated-crop.json --out results\fl
  ```
- **Report:** results export to PDF, Excel and LaTeX like any job (Reports page or `smartagri report`).

## What is simulated, and what is exact

Farms are simulated by splitting one registered dataset. Everything else is computed from that split:

- **Exact:** accuracy, traffic in bytes, and the statistics.
- **Estimated:** time. It comes from speeds you state, and the result marks it as an estimate.

### Splitting the rows across farms

- **By a column:** one farm per value, for example `field` or `farm`. Use this when the data really comes from several places. The farm column is never used as a model input.
- **Evenly at random (IID):** the easy, unrealistic case.
- **Uneven class mix (non-IID):** for each class, the farms' shares are drawn from a Dirichlet(α) distribution (Hsu, Qi & Brown 2019).
  - Small α (0.1–0.5) gives farms that mostly see a few classes, as when farms grow different crops.
  - α = 100 is close to IID.

Each farm keeps a seeded 25% of its rows as its own test set. The union of the farms' test sets is the **common test set** every strategy is scored on.

### Strategies

| Strategy | What travels | Reference |
| --- | --- | --- |
| Centralised (reference) | Every farm uploads its raw training rows once; the cloud trains | Best case for accuracy; no privacy |
| Local only (reference) | Nothing; each farm trains alone | Scored as the average farm model on the common test set |
| FedAvg | Each round, the chosen farms download the model, train a few epochs and upload it. The cloud averages the uploads, weighted by rows | McMahan et al. 2017 |
| FedProx | As FedAvg, plus a term that keeps each farm's update close to the global model (μ) | Li et al. 2020 |
| Hierarchical FedAvg (fog) | Farms send their models to their fog node every round. The cloud averages the fog models only every *period* rounds | Liu et al. 2020 |

- **Farms on fog nodes.** Farms are spread evenly over the fog nodes.
- **How hierarchical FedAvg is scored.** Between cloud synchronisations, it is scored with the model the cloud *would* hold if it averaged the fog models at that round.
- **What "worst farm" means.** The lowest accuracy on one farm's own test rows. For local training this is each farm's own model, which only has to handle that farm's own class mix. That is why local training can have a good "worst farm" score while being poor on the common test set.

### Models

Two models, written in numpy so that their weights can be averaged:

- softmax regression;
- a one-hidden-layer MLP (32 units by default).

Both use cross-entropy with a little L2 regularisation and minibatch SGD. A test checks their gradients against finite differences.

Classification targets only.

### Preprocessing

Missing values are filled with the mean, categories are one-hot encoded, and columns are standardised. All three are fitted on the union of the farms' training rows. This gives the same result as each farm sharing only its row counts, sums, sums of squares and category names, so no raw rows move for it. The category names are a small disclosure, and the result says so.

### What is fair between strategies

Within a run, every strategy uses the same:

- split and test sets;
- starting weights;
- schedule of which farms take part in each round;
- SGD shuffles per farm and round.

As a check, FedProx with μ = 0 gives exactly the FedAvg result (tested).

The whole comparison is repeated over `runs` seeds (default 10), each with a new split, starting weights and schedule. Final metrics are compared with the Friedman test and Holm-corrected Wilcoxon tests, paired by run.

### Traffic and time

- **Traffic.** Counted exactly as parameters × 4 bytes per transfer (float32).
  - FedAvg and FedProx: every participating farm downloads and uploads the model each round. That traffic crosses the farm–fog link and the fog–cloud backhaul.
  - Hierarchical FedAvg: the backhaul carries only the fog models at cloud synchronisations.
  - Centralised: the raw training rows cross both links once.
- **Time is an estimate.** It is not measured.
  - Training costs about 6 floating-point operations per parameter per example. That is divided by an assumed device speed: 1 GFLOP/s for a farm device and 50 GFLOP/s for the cloud by default.
  - Transfers use assumed link speeds: 2 Mbit/s per farm link and 20 Mbit/s for the shared backhaul by default.
  - A round lasts as long as the slowest participating farm, plus the time for the backhaul to carry the round's traffic.
  - Change the assumptions under *More settings*. They affect only the times.
- **Rounds to target.** The first round at which a strategy reaches 95% of the same run's centralised accuracy.

## Example results on the sample dataset (synthetic data)

- **Data:** `docs/data/samples/synthetic-crop-suitability.csv`. Predict `crop` (6 classes) from nine soil and weather columns.
- **Setup:** 10 farms, 30 rounds of 2 local epochs, all farms every round, 3 fog nodes with cloud synchronisation every 5 rounds, FedProx μ = 0.01, 10 runs.
- **Run time:** 13–19 s per study on the development machine.
- **Full results:** `docs/data/federated-*.json`.
- These numbers describe the synthetic generator, not real farms.

Softmax regression (72 parameters, 288 bytes per transfer):

| Split | Centralised | Local only | FedAvg | Hierarchical FedAvg | Fog-cloud MB (FedAvg / hierarchical / centralised) |
| --- | --- | --- | --- | --- | --- |
| IID | 0.843 ± 0.009 | 0.791 ± 0.008 | 0.827 ± 0.011 | 0.827 ± 0.010 | 0.173 / 0.010 / 0.032 |
| Non-IID, α = 0.5 | 0.845 ± 0.014 | 0.567 ± 0.021 | 0.833 ± 0.021 | 0.828 ± 0.022 | 0.173 / 0.010 / 0.032 |
| Non-IID, α = 0.1 | 0.850 ± 0.013 | 0.365 ± 0.027 | 0.835 ± 0.020 | 0.830 ± 0.018 | 0.173 / 0.010 / 0.032 |

Values are accuracy on the common test set, mean ± 95% CI over 10 runs.

What the runs show:

- **Federated training stays close to pooling.** FedAvg is within 1–2 accuracy points of centralised training. On IID data the gap is significant (Holm p = 0.02); with α = 0.5 and α = 0.1 it is not (p = 0.06 and 0.23).
- **Local training collapses on uneven data.** It falls from 0.79 (IID) to 0.57 (α = 0.5) and 0.37 (α = 0.1). Farms that see only a few crops cannot recognise the others. This is the case for federated learning.
- **The fog hierarchy cuts backhaul traffic about 17-fold.** It goes from 0.173 MB to 0.010 MB, because 3 fog models cross the backhaul every 5 rounds instead of 10 farm models every round.
  - With softmax regression, the accuracy cost is small and not significant (FedAvg against hierarchical: p = 1.0, 0.14 and 1.0).
  - On uneven data it takes more rounds to reach the target: 8.2 against 5.8 rounds at α = 0.1.
- **The MLP shows a real cost.** With the MLP (582 parameters, α = 0.5), FedAvg reached 0.831 and hierarchical FedAvg 0.822; that difference is significant (Holm p = 0.02). Backhaul traffic was 1.397 MB against 0.084 MB.
- **FedProx with μ = 0.01 was indistinguishable from FedAvg here** (p = 1.0). A larger μ helps only when farms drift apart during local training. Note that learning rate × μ must stay below 1, or the updates diverge; the form refuses such settings.
- **Federated learning does not save bandwidth on small tabular data.** Uploading the raw training rows once (0.032 MB) is less traffic than 30 rounds of FedAvg (0.173 MB for softmax regression, 1.4 MB for the MLP). What federated learning buys here is that **raw farm data never leaves the farm**. The fog hierarchy is what brings the traffic down, to about a third of the raw upload with softmax regression.

## Honest limits

- **One dataset split many ways.** Real farms also differ in sensors, units, label quality and timing, which this does not capture.
- **Privacy is structural only.** Model updates can still leak information about the training data. Secure aggregation and differential privacy are not implemented yet.
- **Simple models.** Softmax regression and a small MLP only. No deep networks, no dropped farms or stragglers, and every selected farm finishes every round.
- **Time is not measured.** Times are estimates from assumed speeds; only traffic is exact.

## References

- McMahan, B. et al. (2017). Communication-efficient learning of deep networks from decentralized data. *AISTATS 2017*.
- Li, T. et al. (2020). Federated optimization in heterogeneous networks. *MLSys 2020*.
- Liu, L., Zhang, J., Song, S. H. & Letaief, K. B. (2020). Client-edge-cloud hierarchical federated learning. *IEEE ICC 2020*.
- Hsu, T.-M. H., Qi, H. & Brown, M. (2019). Measuring the effects of non-identical data distribution for federated visual classification. *arXiv:1909.06335*.
