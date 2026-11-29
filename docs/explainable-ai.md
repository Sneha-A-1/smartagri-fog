# Explainable AI (Phase 7b)

These features explain what the platform's models do: why one prediction came out as it did, which inputs matter across many rows, and how predictions change as one input changes.

## Where to find it

| What | Where |
| --- | --- |
| Why one table row got its prediction | Machine learning lab → *Model versions* → predict one row → **Why this prediction?** |
| How a saved model behaves across many rows | Research → Advanced modules → **Explainable AI** → choose a saved model → *Explain this model* |
| Why a leaf photo got its diagnosis | Crop health → *Diagnose* → **Why …? Which measurements drove it**, and **Show what was measured** |
| From the command line | `uv run smartagri plugins run analysis:explain_model --params my-params.json --out results\xai` (the ML lab parameters plus `model`) |

Explanation results export to PDF, Excel and LaTeX like any job.

## Method

**Shapley values** (Shapley 1953; Štrumbelj & Kononenko 2014; Lundberg & Lee 2017) split one prediction into contributions of the inputs.

- **What the output is.** For classification, the explained output is the probability of a class: the predicted class unless you choose another. For regression, it is the predicted value.
- **They add up.** `average prediction + sum of contributions = this prediction`, exactly. The *average prediction* is taken over a seeded sample of training rows: 50 for single predictions, 30 by default for model explanations.
- **How the value of a set of inputs is measured.** It is the average prediction when those inputs take the row's values and every other input takes each reference row's values. This is the "interventional" definition, and it works for any model.
- **Exact or sampled:**
  - **Exact** for up to 10 inputs (or groups of inputs): every subset is evaluated.
  - **Sampled** above 10 inputs: seeded random orderings, each paired with its reverse. The total still adds up exactly; single contributions get a standard error. The same seed gives the same explanation.
- **Tests:**
  - For a linear model, exact values match the closed form `wᵢ (xᵢ − mean xᵢ)`.
  - An input the model ignores gets exactly zero.
  - Sampling agrees with exact values within its error.
  - Contributions always add up to the prediction.

**Model explanation** (`analysis:explain_model`) trains the model exactly as the saved version, then shows:

- **Which inputs matter:** the mean absolute contribution over a seeded sample of rows (60 by default).
- **Contributions per row:** each row's contribution for each input, coloured by the input's value. It shows direction, for example "high rainfall pushes towards rice".
- **Partial dependence** (Friedman 2001) for the three most important inputs, or ones you choose: the average output as one input moves across its observed range (5th–95th percentile). *Individual curves* (Goldstein et al. 2015) show single rows; if they are not parallel, the input interacts with others.

**Crop health** splits a diagnosis between the four measurement families (colour, lesions and spots, texture, leaf shape). With four players this is exact.

- **Show what was measured** draws what the measurements saw: the leaf outline in blue, the background dimmed, and non-green leaf areas (possible lesions) in magenta.
- If the outline misses the leaf, the measurements, and so the diagnosis, describe the wrong pixels.

## Example (synthetic sample data)

Random forest predicting the crop from the sample dataset, with 60 rows explained exactly against 30 reference rows. It took 26 s.

| Input | Mean absolute contribution to the probability of the predicted crop |
| --- | --- |
| nitrogen_kg_ha | 0.149 |
| rainfall_mm | 0.131 |
| soil_moisture_pct | 0.093 |
| humidity_pct | 0.075 |
| ph | 0.069 |
| … | … |
| field | 0.018 |

- **This matches how the generator made the data.** `field` was drawn at random and gets almost nothing, which is a good sign that the method works.
- **A single prediction.** Clay soil, 82 kg/ha nitrogen, pH 6.1, 220 mm rainfall and 80% humidity gave rice (60%) against an average of 21%.
  - Rainfall added 30 points.
  - The missing soil moisture, filled with the training mean, took away 8.

## Honest limits

- **Correlated inputs.** Inputs are treated as independent. With strongly correlated inputs (rainfall and humidity, for example), some evaluated combinations are unrealistic, and the credit is shared between the correlated inputs in a way that depends on the model.
- **Model, not world.** Explanations describe the model. A large contribution means the model relies on that input. It does not show that the input *causes* the outcome in the field.
- **Missing values count too.** A missing input is filled with the training mean (or a "missing" category) before the model sees it. Its contribution is the effect of that filled-in value.
- **Cost.** Exact values for 10 inputs need 1024 × reference-rows predictions per explained row. For slow models (SVM on large data), use fewer rows.

## Still to come

A **decision trace** for the schedulers, showing why AURA and the baselines placed each task where they did. It comes with the Scheduling page in Phase 7c.

## References

- Shapley, L. S. (1953). A value for n-person games. *Contributions to the Theory of Games* II, 307–317.
- Štrumbelj, E. & Kononenko, I. (2014). Explaining prediction models and individual predictions with feature contributions. *Knowledge and Information Systems* 41, 647–665.
- Lundberg, S. M. & Lee, S.-I. (2017). A unified approach to interpreting model predictions. *NeurIPS 2017*.
- Friedman, J. H. (2001). Greedy function approximation: a gradient boosting machine. *Annals of Statistics* 29, 1189–1232.
- Goldstein, A., Kapelner, A., Bleich, J. & Pitkin, E. (2015). Peeking inside the black box: visualizing statistical learning with plots of individual conditional expectation. *JCGS* 24, 44–65.
