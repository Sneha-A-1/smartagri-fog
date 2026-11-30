# Edge AI profiling (Phase 7d, part 2)

Status: **implemented**. Timings are **measured** on the computer that runs the profile. Accuracy comes from
seeded cross-validation on a registered dataset or photo collection. Nothing about other devices is assumed: a
device's slowdown factor is either measured with the calibration workload or entered and labelled as your
assumption.

The **Edge AI** tab (Advanced modules page) answers the question: will this model run on a farm's edge device,
and what does a smaller version cost in accuracy?

## What it measures

For each chosen model (table dataset) or crop-health classifier (leaf photos):

- **Accuracy**: macro F1 (classification) or RMSE (regression) from seeded repeated k-fold cross-validation, 2×5 by
  default, with preprocessing inside each fold as in the ML lab. Every smaller version is scored on **the same
  folds** as the full model. The paired difference is reported with its corrected 95% interval and a corrected
  resampled t-test (Nadeau & Bengio 2003), Holm-corrected within each model.
- **Size**: the pickled model with its preprocessing, which is what a Python device would load. For quantised
  weights, the bytes of the stored weights, scales, biases and preprocessing.
- **Time for one prediction**: one row through the whole pipeline, which is how an edge device answering one
  sensor reading would run it. 5 rounds × 100 calls; the median, the 95th percentile and the range of the
  per-round medians. Rounds are **interleaved** across a model's versions, so slow periods of the machine (other
  programs, power saving) affect every version alike. Preprocessing alone is timed too.
- **Throughput**: rows per second in batches of 256.
- **Peak memory**: Python allocations during one batch (tracemalloc). The Python runtime itself is not included.
- **Leaf photos only**: time per photo for each step, from decoding and resizing through leaf segmentation to the
  58 measurements. The end-to-end time is this plus the model's prediction time; it is a sum of separately
  measured medians.
- **The machine**: CPU, cores, RAM, operating system and library versions, plus a **calibration** workload that is
  the same on every device: 20 products of 256×256 matrices, a 300,000-step Python loop, and 200 single-row
  predictions of a depth-8 decision tree.

## Smaller versions

| Model | Smaller versions |
|---|---|
| Logistic regression, ridge | weights only, as float64 / float32 / float16 / int8 |
| Neural network (MLP) | weights only, as float64 / float32 / float16 / int8 |
| Random forest | the first 50%, 25% and 10% of the trees |
| XGBoost, LightGBM (Phase 7f) | the first 50%, 25% and 10% of the boosting rounds; the cut booster is stored and measured on its own |
| k-nearest neighbours | a seeded, class-stratified 50% or 25% of the stored training points |
| Decision tree, histogram gradient boosting, naive Bayes, SVM | none (only the full model is profiled) |

int8 is symmetric, with one scale per output unit; biases stay float32. The **float64 weights-only** version is
the honest baseline for quantisation. The full pickled MLP also holds training-only state (optimiser moments,
loss history), and dropping that state saves more than changing precision does. Prediction dequantises once, so
lower precision saves storage, not time (NumPy has no int8 kernels).

## Checking a device

Enter a device's memory, storage and the longest acceptable time for one prediction. Each version is checked as
follows:

- time for one prediction × slowdown factor ≤ the limit;
- file size ≤ storage;
- file size + peak prediction memory ≤ memory.

The slowdown factor defaults to 1 (as measured here). To get a real one, run the calibration on the device and on
this computer, and divide the two `sklearn_predict_ms` values:

```powershell
uv run smartagri edge calibrate --out calibration.json
```

A factor other than 1 must be labelled **measured** or **assumed**, and the results say which.

## Results

Measured on the development machine: Intel Xeon @ 2.10 GHz, 2 logical CPUs, 8 GB RAM, Linux, Python 3.12,
scikit-learn 1.9.1. Calibration: 16 ms for 200 single-row tree predictions. Timings on your laptop will differ;
the calibration number lets you compare.

### Real photos: PlantVillage tomato (685 photos, leaf-grouped folds, 2×5 folds)

| Model | Version | Macro F1 | Versus full (95% CI) | Size | One prediction |
|---|---|---|---|---|---|
| Logistic regression | full | 0.786 ± 0.058 | | 6.8 kB | 0.74 ms |
| | weights int8 | 0.785 ± 0.057 | −0.0008 (−0.004 to 0.003) | 4.4 kB | 0.69 ms |
| Random forest | full, 200 trees | 0.794 ± 0.058 | | 3.7 MB | 9.4 ms |
| | 100 trees | 0.799 ± 0.058 | +0.005 (−0.024 to 0.033) | 1.9 MB | 5.4 ms |
| | 50 trees | 0.786 ± 0.053 | −0.008 (−0.039 to 0.023) | 0.95 MB | 3.2 ms |
| | 20 trees | 0.771 ± 0.043 | −0.023 (−0.074 to 0.027) | 0.38 MB | 1.9 ms |
| Gradient boosting | full | 0.822 ± 0.046 | | 1.5 MB | 8.3 ms |
| Neural network (MLP) | full | 0.835 ± 0.058 | | 146.8 kB | 0.81 ms |
| | weights float64 | 0.835 ± 0.058 | 0 | 35.9 kB | 0.66 ms |
| | weights float32 | 0.835 ± 0.058 | 0 | 20.1 kB | 0.65 ms |
| | weights int8 | 0.835 ± 0.058 | −0.0001 (−0.005 to 0.005) | 8.6 kB | 0.66 ms |

No smaller version differed significantly from its full model after Holm correction.

Time per photo, before the model: 11.9 ms in total (decoding and resizing 1.4 ms; measurements 10.5 ms, of which
leaf segmentation 3.2 ms). Peak memory of the measurement step: about 2.9 MB. End to end: 12.7 ms with the MLP
or logistic regression, 20–21 ms with gradient boosting or the random forest.

Findings:

1. **The MLP is both the most accurate model and the easiest to shrink.** Its weights fit in 8.6 kB as int8, 6% of
   the pickled model, with no measurable loss: −0.0001 macro F1, interval ±0.005. Most of the reduction (146.8 →
   35.9 kB) comes from dropping training-only state; precision then takes it from 35.9 to 8.6 kB.
2. **Trees cost time and space.** The 200-tree forest is 3.7 MB and takes 9.4 ms per prediction. Halving it
   halves both with no measurable loss. At 20 trees the point estimate drops by 0.023, with an interval too wide
   to call.
3. **On photos, the measurement step dominates.** Measuring a leaf takes about 12 ms, 15 to 18 times the MLP's
   prediction (0.65–0.81 ms). Speeding up the edge pipeline means speeding up feature extraction (smaller images, fewer texture
   features), not the classifier.
4. **For small models, preprocessing dominates the prediction time.** Preprocessing alone (median imputation and
   scaling) takes 0.6 ms of the 0.65–0.8 ms, so on a device it is worth folding scaling into the weights.

### Synthetic table: crop suitability (1,200 rows, 10 inputs, 2×5 folds)

Command-line run with `docs/data/edge-profile-demo.json`. The same pattern holds: weights-only and quantised
logistic regression and MLP versions match their full models (differences within ±0.005). The 200-tree forest is
10.8 MB. At 20 trees it loses 0.038 macro F1; the unadjusted interval (−0.070 to −0.005) excludes zero, but the
Holm-corrected test does not count it as significant. Halving the stored points of k-nearest neighbours halves its
size with no measurable loss. Here preprocessing (with one-hot encoding of the soil type) takes about 1.1 ms of
every prediction.

### Boosted trees on the synthetic table (Phase 7f; 1,200 rows, 2×5 folds)

Macro F1 for `crop`, single-row time per prediction (median) and stored size, measured on the development machine
(result in `docs/data/edge-profile-boosting.json`):

| Model | Version | Macro F1 | Size | Time per prediction |
|---|---|---|---|---|
| Random forest | full, 200 trees | 0.848 ± 0.031 | 10.6 MB | 8.3 ms |
| Random forest | 50 trees | 0.842 ± 0.033 | 2.6 MB | 3.0 ms |
| Histogram gradient boosting | full | 0.827 ± 0.036 | 2.6 MB | 10.1 ms |
| XGBoost | full, 200 rounds | 0.829 ± 0.035 | 1.8 MB | 1.8 ms |
| XGBoost | 50 rounds | 0.822 ± 0.037 | 664 kB | 1.6 ms |
| XGBoost | 20 rounds | 0.809 ± 0.045 | 306 kB | 1.4 ms |
| LightGBM | full, 200 rounds | 0.833 ± 0.039 | 3.0 MB | 1.3 ms |
| LightGBM | 50 rounds | 0.828 ± 0.038 | 1.0 MB | 1.1 ms |
| LightGBM | 20 rounds | 0.822 ± 0.032 | 404 kB | 1.1 ms |

The XGBoost and LightGBM boosters answer a single row 6–8 times faster than scikit-learn's histogram boosting and
5–6 times faster than the full forest. A quarter of the rounds keeps F1 within 0.01 at a third of
the size. All F1 differences in this table are within the confidence intervals.

## Run it

Web: **Advanced research modules → Edge AI**. Choose a table dataset, or a photo collection from the Crop health
page, and pick the models. Optionally tick "Check against a device's limits". Then click **Profile** (about a
minute).

Command line:

```powershell
uv run smartagri plugins run analysis:edge_profile --params docs\data\edge-profile-demo.json --out results\edge
uv run smartagri edge calibrate
```

## Tests

`packages/core/tests/test_edge.py` checks:

- the weights-only forward pass reproduces the models' predictions exactly (multiclass, binary and regression;
  logistic regression, ridge and MLP);
- int8 errors are within half a quantisation step;
- the forest subsets equal averaging their trees;
- the k-NN subsets are class-stratified and seeded;
- the device checks;
- the calibration;
- profiles are deterministic apart from timings;
- the photo pipeline timing;
- every registered model builds and fits.

That last test caught a real bug: with scikit-learn 1.9, the platform's MLP regressor passed its layer sizes as
the new first argument `loss`, so it could not be trained. It is fixed in this PR.

`apps/api/tests/test_edge_api.py` runs both profiles through the job API, checking that file paths are always
filled in by the server and that a slowdown factor must say where it came from.

## Limits

- Timings are for this computer and this Python stack. A microcontroller or a C/C++ runtime would behave
  differently; use the calibration factor only as a first-order guide for similar CPUs running Python.
- The memory check leaves out the Python runtime (tens of MB on any device).
- int8 saves storage here, not time: there are no integer kernels in NumPy. Real integer inference needs a runtime
  such as TensorFlow Lite or ONNX Runtime, which this platform does not include.
- Gradient boosting, decision trees, SVM and naive Bayes have no smaller versions here.
- The development machine is a shared cloud VM, so its round-to-round timing spread (shown in the table) is larger
  than on a quiet laptop.
