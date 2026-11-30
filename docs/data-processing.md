# Data processing lab (Phase 6a)

The data processing lab analyses a dataset you registered on the Data acquisition page in three ways: data quality with principal component analysis (PCA), clustering, and anomaly detection. In the comparisons, every algorithm sees identical inputs, and results are reported as statistics over repeated runs.

- **In the platform:** Data → **Data processing lab**. There are three tabs: *Data quality and PCA*, *Clustering*, *Anomaly detection*.
- **Command line:** for example `uv run smartagri plugins run analysis:clustering --params docs\data\samples\clustering-soil.json --out results\clusters`. There is also `anomaly-sensors.json` in the same folder.
- **Report:** every result exports to PDF, Excel, LaTeX and figures from the Reports page or with `smartagri report`.

Columns are typed and preprocessed exactly as in the [ML lab](ml-lab.md):

- missing numbers are filled with the median or mean;
- categories are one-hot encoded;
- number columns are standardised, scaled to 0–1, or left as they are;
- columns that cannot be used are listed with the reason.

Anomaly detection uses number columns only.

## How the comparisons are run

- **Same subsamples for everyone.** Clustering and anomaly detection run each algorithm on the same `runs` seeded random subsamples (by default 10 subsamples of 80% of the rows).
  - Randomness inside an algorithm uses the run's seed.
  - Deterministic algorithms (hierarchical clustering, DBSCAN, LOF) therefore still vary with the data, so every algorithm gets a distribution of results, not a single number.
- **Statistics.** Results are the mean and 95% CI over the subsamples. Algorithms are compared with the Friedman test and Holm-corrected pairwise Wilcoxon tests, paired by subsample (the same procedure as the simulation experiments).
- **Stability.** How similar an algorithm's result is between two subsamples, on the rows they share:
  - clustering: adjusted Rand index (Hennig 2007);
  - anomaly detection: Jaccard index of the flagged rows.

  An unstable result depends on which rows happened to be sampled.
- **Final result.** A last run on all rows with the base seed gives the cluster labels, the cluster profiles and the list of flagged rows.

## Data quality and PCA

`analysis:dimensionality_reduction`

- **Per column:** missing values and their share, and the mean, SD, minimum and maximum before any filling or scaling. Category columns show the number of values and the most common one.
- **Correlations:** Pearson correlations between number columns (up to 30), each pair computed on the rows where both values are present.
- **PCA:**
  - explained variance per component, and the number of components needed for 80%, 90% and 95%;
  - the inputs with the largest loadings on the first three components;
  - a 2-D map of the rows (up to 3000, a seeded sample when there are more), optionally coloured by a column such as the crop.
- **Scale first.** Use standardisation for PCA. Otherwise the columns with the largest units (for example rainfall in mm) dominate the components.

## Clustering

`analysis:clustering`

- **Algorithms:**
  - *k-means* (k-means++ start, 10 seeded restarts);
  - *hierarchical* (Ward linkage by default);
  - *fuzzy c-means* (Bezdek; every row gets a membership in each cluster, and the largest membership gives its label);
  - *DBSCAN*, which finds the number of clusters itself and marks sparse rows as noise. Its neighbourhood radius `eps` is estimated from the elbow of the sorted k-distance curve unless you set it.
- **Scores per algorithm and number of clusters k:**
  - silhouette (higher is better);
  - Davies-Bouldin (lower is better);
  - Calinski-Harabasz;
  - number of clusters found and share of noise;
  - stability.
- **Known groups (optional).** With *compare with known groups* (for example soil type), the adjusted Rand index and normalised mutual information say how well the clusters match that column. The column is not used for clustering.
- **Best setting.** For each algorithm, the best k is the one with the highest mean silhouette. The best settings are then compared by the Friedman and Wilcoxon tests.
  - An algorithm that found fewer than two clusters in some run has undefined scores and is left out of the tests, with a note.
- **Cluster profiles.** The mean of each number column and the most common category, per cluster, on all clustered rows. This is where clusters become useful, for example as candidate management zones.
- **Size limit.** Larger datasets are reduced to `max_rows` (default 5000) seeded rows, because hierarchical clustering and the silhouette need memory that grows with the square of the number of rows.

**Limits.** Silhouette and Davies-Bouldin reward compact, round clusters. A high score does not mean the groups are agronomically meaningful, and a low score does not mean they are useless. Check the profiles against field knowledge.

## Anomaly detection

`analysis:anomaly_detection`

- **Detectors:**
  - *Robust z-score* (baseline): a row is flagged when any value is far from its column median, measured in median absolute deviations (Iglewicz & Hoaglin).
  - *Isolation forest* (seeded).
  - *Local outlier factor*.
  - *One-class SVM*, fitted on at most 5000 seeded rows because it is slow.
  - *Autoencoder* (Phase 7f): a small neural network (scikit-learn MLP, tanh, Adam, CPU) learns to rebuild the standardised rows through a narrow middle layer (by default 2×columns, columns÷2, 2×columns neurons, at least 8, 2, 8). The score is each row's mean squared rebuilding error. Seeded; trained on at most 20 000 seeded rows. Its own rule (share set to 0) flags rows whose log error has a robust z-score above 3.5. It learns from all rows, so it assumes anomalies are rare.
- **Same share flagged.** By default every detector flags the same share of rows (5%), so their numbers of flagged rows are comparable. Set the share to 0 to let each detector use its own rule.
- **Known anomalies (optional).** With a column that marks known anomalies (`1/0`, `true/false`, `yes/no`, `fault/normal`, `anomaly/normal`), each detector gets:
  - ROC AUC and PR AUC of its scores;
  - precision, recall and F1 of its flagged rows.

  These are reported as mean and CI over the subsamples, with Friedman and Wilcoxon tests. PR AUC matters more than ROC AUC when anomalies are rare.
- **Without known anomalies** there is no ground truth. Detectors are compared only by stability and by agreement (Jaccard index of their flagged rows on all rows). A detector that flags rows the others ignore is not necessarily wrong.
- **Most anomalous rows.** The rows with the highest average rank across detectors, with their values, which detectors flagged them, and the known label if there is one. Row numbers count data rows from 1, as in the dataset preview.

## Example results on the sample dataset (synthetic data)

These results use `docs/data/samples/synthetic-crop-suitability.csv`, with 10 subsamples and seed 1. The full results are in `docs/data/clustering-sample.json`, `docs/data/anomaly-sample.json` and `docs/data/pca-sample.json`. They describe the synthetic generator, not real fields.

### PCA

Ten columns become 23 inputs after encoding. The first component explains 28% of the variance; 7, 10 and 15 components keep 80%, 90% and 95%.

PC1 is a "wet" axis: rainfall, humidity, soil moisture and nitrogen all load on it positively.

### Clustering

- **Inputs:** the eight nutrient and weather columns, with k from 2 to 6, compared with `soil_type`.
- **Results:**
  - All three k-based algorithms score best at k = 2: silhouette 0.215 for k-means, 0.208 for hierarchical and 0.205 for fuzzy c-means.
  - The differences are significant (Friedman p = 0.002); k-means has the best mean rank.
  - k-means is far more stable than hierarchical clustering (adjusted Rand 0.95 against 0.69).
- **The two k-means clusters** split wet, high-nitrogen rows (rainfall about 146 mm, soil moisture 33%) from dry, low-nitrogen rows (57 mm, 15%).
- **Soil type is not recovered.** Agreement with `soil_type` is low (adjusted Rand 0.14).
- **DBSCAN** found a single cluster with 3% noise, because the crop groups overlap in density. It was left out of the tests.

### Anomaly detection

- **Inputs:** temperature, humidity, rainfall and soil moisture, flagging 5%. 54 known faults are marked in `sensor_fault`.

| Detector | ROC AUC | PR AUC | F1 | Stability (Jaccard) |
| --- | --- | --- | --- | --- |
| Local outlier factor | 0.971 ± 0.006 | 0.845 ± 0.011 | 0.762 ± 0.015 | 0.867 ± 0.013 |
| Isolation forest | 0.964 ± 0.003 | 0.725 ± 0.012 | 0.627 ± 0.021 | 0.810 ± 0.018 |
| One-class SVM | 0.948 ± 0.005 | 0.539 ± 0.018 | 0.511 ± 0.027 | 0.568 ± 0.017 |
| Robust z-score (baseline) | 0.939 ± 0.005 | 0.720 ± 0.014 | 0.607 ± 0.018 | 0.932 ± 0.011 |
| Autoencoder (Phase 7f) | 0.937 ± 0.010 | 0.732 ± 0.023 | 0.617 ± 0.029 | 0.807 ± 0.030 |

- **Best at finding faults:** LOF ranks best on ROC AUC and F1 (Friedman p < 0.001).
- **Most stable:** the simple robust z-score is the most stable detector, and it beats the one-class SVM on PR AUC and F1.
- **Autoencoder:** about as good as the robust z-score here (no significant difference in ROC AUC), and worse than LOF and Isolation Forest (Holm-corrected Wilcoxon p = 0.02 each). The injected faults are single-column spikes and stuck values, which per-column and neighbourhood methods catch directly; an autoencoder is suited to faults that break the relations between columns. The other detectors' rows are unchanged from the earlier run (same seeds); the five-detector result is in `docs/data/anomaly-autoencoder.json`.

## References

- Rousseeuw, P. J. (1987). Silhouettes. *J. Comput. Appl. Math.* 20, 53–65.
- Hennig, C. (2007). Cluster-wise assessment of cluster stability. *Comput. Stat. Data Anal.* 52, 258–271.
- Bezdek, J. C. (1981). *Pattern Recognition with Fuzzy Objective Function Algorithms*. Plenum.
- Ester, M. et al. (1996). A density-based algorithm for discovering clusters. *KDD 1996*.
- Liu, F. T., Ting, K. M. & Zhou, Z.-H. (2008). Isolation forest. *ICDM 2008*.
- Breunig, M. M. et al. (2000). LOF: identifying density-based local outliers. *SIGMOD 2000*.
- Schölkopf, B. et al. (2001). Estimating the support of a high-dimensional distribution. *Neural Computation* 13, 1443–1471.
- Hinton, G. E. & Salakhutdinov, R. R. (2006). Reducing the dimensionality of data with neural networks. *Science* 313, 504–507.
- Sakurada, M. & Yairi, T. (2014). Anomaly detection using autoencoders with nonlinear dimensionality reduction. *MLSDA 2014*.
- Iglewicz, B. & Hoaglin, D. (1993). *How to Detect and Handle Outliers*. ASQC.
- Chandola, V., Banerjee, A. & Kumar, V. (2009). Anomaly detection: a survey. *ACM Comput. Surv.* 41.
