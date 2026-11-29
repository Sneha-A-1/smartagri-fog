# Machine learning lab (Phase 6a)

The ML lab compares classifiers or regressors on a dataset you registered on the Data acquisition page. You can save a model as a version and predict new rows with it.

- **In the platform:** Agri-intelligence → **Machine learning lab**. There are two tabs: *Compare models* and *Model versions*.
- **Command line:** `uv run smartagri plugins run analysis:ml_lab --params docs\data\samples\ml-lab-crop.json --out results\ml-crop`
- **Report:** a finished comparison exports like any job, from the Reports page or with `smartagri report`. The export contains:
  - a leaderboard table with significance marks;
  - a cost table;
  - per-class scores and a confusion matrix;
  - a dot-and-whisker figure of the main metric;
  - an importance figure.

## What it does

1. **Reads the registered file.** The server points the job at the dataset's own file and records its SHA-256. Paths sent from a browser are ignored.
2. **Types the columns.** It uses the same profiler as the Data acquisition page:
   - Number columns stay numbers.
   - Text columns become categories.
   - These are left out, and each one is listed with the reason: date/time columns, empty columns, text columns with more than 50 distinct values or almost all values distinct (identifiers, free text), and number columns named like identifiers (`id`, `*_id`, …) whose values are almost all distinct.
3. **Decides the task.** A text target, or a whole-number target with at most 10 distinct values, is classification. Anything else is regression. The page shows the decision, and you can override it.
4. **Splits the rows into folds.** It builds one set of seeded folds that every model uses: `folds`-fold cross-validation repeated `repeats` times. For classification the folds are stratified.
   - Rows without a target are left out.
   - Classes with fewer rows than folds are also left out, because each fold needs at least one row of each class.
   - Both are reported in the notes.
5. **Preprocesses inside each training fold.** The following are learned from the training rows only, so the test fold never influences them (no leakage):
   - filling missing numbers with the median or mean;
   - one-hot encoding of categories, where a missing value counts as its own category and categories not seen in training are ignored;
   - scaling (standardise, min-max or none).
6. **Fits and scores every model on every fold.**
   - Classification metrics: macro F1 (the main metric), accuracy, balanced accuracy, ROC AUC (one-vs-rest macro for more than two classes).
   - Regression metrics: RMSE (the main metric), MAE, R².
7. **Measures cost.** For each model it records training time per fold, prediction time per 1000 rows, and the size of the fitted model in memory (a rough guide to whether it fits on a fog or edge device).
8. **Records diagnostics.**
   - Classification: confusion matrices and per-class precision, recall and F1, from the out-of-fold predictions of the first repetition (every row is predicted exactly once by a model that did not see it).
   - Regression: predicted against actual values.
   - Permutation importance of each input column for the reference model.

## Statistics

Fold scores from cross-validation are not independent, because the training sets overlap. A plain t-interval or t-test treats them as independent, which makes it too optimistic: the intervals come out too narrow and too many differences look significant.

- **Intervals:** mean over all folds with a *corrected* 95% CI (Nadeau & Bengio 2003). The variance is multiplied by (1/n + n_test/n_train) instead of 1/n.
- **Tests:** every model is compared with the reference model on the same folds by the *corrected resampled t-test*, Holm-corrected over the comparisons. Bouckaert & Frank (2004) show this test has an acceptable false-positive rate on repeated k-fold.
- **Reference:** the model you choose, or by default the best by the main metric.
- **Baselines:** the majority class (classification) and the mean value (regression) are included by default. If the best model is *not* significantly better than the baseline, the page says so in red: the inputs may not predict the target.
- **How much data:** 5 folds × 5 repeats gives 25 paired scores per model, which is a reasonable default.
  - 10 × 10 is the most studied setting and takes four times as long.
  - With 1 repeat (5 scores) the tests have very little power.

## Honest limits

- **No hyperparameter tuning.** Tuning on the same folds and then reporting those folds would bias the comparison toward the tuned model. Nested cross-validation is planned. Until then, the parameters in the settings (or `model_params`) are used as given and recorded in the result.
- **Leakage through your choice of inputs.** Leave out columns that are only known after the outcome, for example yield when predicting the crop. The lab cannot detect this for you.
- **Cross-validation estimates performance on rows like the training rows.** It says nothing about other farms, seasons or sensors unless the data covers them.
- **XGBoost and LightGBM are not installed.** They stay *planned* in the catalogue. The lab offers scikit-learn's histogram gradient boosting, which uses a similar algorithm.
- **Deep models** (CNN, LSTM and so on) are planned for later phases. The small MLP here is a fully connected network on tabular inputs.

## Models

| Classification | Regression | Notes |
| --- | --- | --- |
| Majority class (baseline) | Mean value (baseline) | A model must beat these |
| Logistic regression | Ridge regression | Linear, L2-regularised |
| Decision tree | Decision tree | Seeded |
| Random forest | Random forest | 200 trees by default, seeded, one CPU core |
| Gradient boosting (histogram) | Gradient boosting (histogram) | Seeded |
| K-nearest neighbours | K-nearest neighbours | Needs scaling |
| Naive Bayes (Gaussian) | | Simple, fast reference |
| Support vector machine | Support vector regression | Slow above about 10 000 rows; class probabilities by Platt scaling on 5 internal folds |
| Neural network (MLP) | Neural network (MLP) | Off by default |

Each model's parameters are listed on its catalogue page (Research → Algorithm catalogue, kinds *Classification* and *Regression*). Override them with `model_params`, for example `{"random_forest": {"n_estimators": 500}}`.

## Model versions and predictions

- **Saving a version.** In the leaderboard, *Save version* stores the model under a name. Saving the same name again creates version 2, 3, and so on. A version records:
  - the dataset and its SHA-256;
  - the lab settings and the seed;
  - the model's cross-validated scores.
- **No fitted model file is stored.** Loading pickled models can run arbitrary code, so the platform never does it. Instead, a version is re-trained on all usable rows when it is first used. The same data, settings and seed give the same model; a test checks this.
- **Predicting.** On the *Model versions* tab, type values for one row, or upload a CSV or Excel file with the same column names. For classification you get the predicted class with the model's probabilities for the top three classes.
  - The page warns about columns you did not give (they are treated as missing) and category values the model never saw.
  - The probabilities are model outputs, not guarantees.
- **When a version can no longer predict.** If its dataset has been deleted or changed, the version refuses to predict, because it can no longer be reproduced.
- API endpoints:
  - `GET /api/ml/models`
  - `POST /api/ml/models` (job id, model key, name)
  - `POST /api/ml/models/{id}/predict` (JSON rows)
  - `POST /api/ml/models/{id}/predict-file` (CSV or Excel)
  - `DELETE /api/ml/models/{id}`

## Sample dataset

The file is `docs/data/samples/synthetic-crop-suitability.csv`. It has 1200 rows and is regenerated with `uv run python -m smartagri_core.ml.samples <file>`.

- **It is synthetic and not agronomic data.** Register it with data origin **synthetic**. Every result and report built on it is then marked as synthetic.
- **How it was made:**
  - Six crops have rough "prototype" nutrient and climate values; rows are drawn around them with noise.
  - Yield follows a made-up response to water and pH stress.
  - About 4% of rows have injected sensor faults (a disconnected or shorted soil probe, or a temperature spike). They are marked in `sensor_fault`.
  - About 2% of the nutrient and weather values are missing.
- **Columns:** `sample_id`, `field`, `soil_type`, `nitrogen_kg_ha`, `phosphorus_kg_ha`, `potassium_kg_ha`, `ph`, `temperature_c`, `humidity_pct`, `rainfall_mm`, `soil_moisture_pct`, `crop`, `yield_t_ha`, `sensor_fault`.

### Example result on the sample (synthetic data)

The full result is in `docs/data/ml-lab-crop-sample.json`.

- **Setup:** predict `crop` from the ten soil, weather and field columns (not yield or the fault flag); 5 folds × 5 repeats, seed 1; all eight default classifiers.
- **Run time:** 129 s on the development machine.

| Model | Macro F1 (mean ± corrected 95% CI) | ROC AUC | Against SVM (corrected t-test, Holm) | Training per fold | Fitted size |
| --- | --- | --- | --- | --- | --- |
| Support vector machine (reference) | 0.854 ± 0.021 | 0.970 ± 0.005 | – | 0.16 s | 128 kB |
| Random forest | 0.850 ± 0.024 | 0.978 ± 0.005 | no significant difference (p = 0.72) | 0.49 s | 8.6 MB |
| Logistic regression | 0.845 ± 0.024 | 0.980 ± 0.005 | no significant difference (p = 0.54) | 0.03 s | 4 kB |
| Gradient boosting (histogram) | 0.826 ± 0.029 | 0.975 ± 0.006 | SVM better (p = 0.039) | 4.0 s | 2.4 MB |
| K-nearest neighbours | 0.803 ± 0.029 | 0.951 ± 0.010 | SVM better (p < 0.001) | 0.01 s | 182 kB |
| Naive Bayes | 0.737 ± 0.032 | 0.941 ± 0.014 | SVM better (p < 0.001) | 0.01 s | 5 kB |
| Decision tree | 0.715 ± 0.027 | 0.829 ± 0.017 | SVM better (p < 0.001) | 0.02 s | 37 kB |
| Majority class (baseline) | 0.051 ± 0.000 | 0.500 | SVM better (p < 0.001) | – | 2 kB |

What this shows:

- **Three models tie.** SVM, random forest and logistic regression cannot be told apart on this data.
- **Size matters for deployment.** Logistic regression is about 2000 times smaller than the random forest, which matters on a fog node.
- **Importance follows how the data was made.** Nitrogen (0.18 drop in macro F1), rainfall (0.14), pH and humidity matter most. `field` is about 0, as it should be: it was drawn at random.

These numbers describe the synthetic generator, not real crops.

## References

- Nadeau, C. & Bengio, Y. (2003). Inference for the generalization error. *Machine Learning* 52, 239–281.
- Bouckaert, R. R. & Frank, E. (2004). Evaluating the replicability of significance tests for comparing learning algorithms. *PAKDD 2004*.
- Pedregosa, F. et al. (2011). Scikit-learn: Machine learning in Python. *JMLR* 12, 2825–2830.
- Breiman, L. (2001). Random forests. *Machine Learning* 45, 5–32.
