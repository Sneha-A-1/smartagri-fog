# Forecasting lab (Phase 7f, part 2)

Status: **implemented**. Compares forecasters on daily series: a persistence baseline, ridge regression, XGBoost,
LightGBM and an MLP on the look-back window, and three deep sequence models (LSTM, GRU, Transformer) in PyTorch on
the CPU. A real sample from NASA POWER for six Indian farming districts is included.

- **Web:** Machine learning lab → **Forecasting** tab.
- **Command line:** `uv run smartagri plugins run analysis:forecasting --params docs\data\samples\forecast-soil-wetness.json --out results\forecast`

## Turning on the deep models

The LSTM, GRU and Transformer need PyTorch, which is optional because it is large. Install it once:

```powershell
cd D:\dev\smartagri-fog
uv sync --group deep
```

This downloads the CPU build of PyTorch (about 200 MB on Windows; no graphics card is needed or used).
`scripts\start.ps1` and `scripts\setup.ps1` keep it once installed. Without it, the three models are listed as
*Needs integration* in the catalogue, greyed out in the form, and refused if asked for; nothing silently runs another
model in their place.

## What it does

1. **Series.** One daily series per group (for example per site) from a registered table with a date column, the
   column to forecast and optional input columns. Several rows on one day are averaged. Missing days are gaps and
   are never filled in.
2. **Windows.** Each forecast reads the last *L* days (default 30) of every input, the target itself and the day of
   year (sine and cosine), and forecasts each of the next *H* days (default 7). Windows touching a gap or a
   missing value are skipped.
3. **Rolling origin by calendar year.** For each of the last *K* years (default 3), every model is trained on the
   windows whose last forecast day is before 1 January of that year, and tested on the windows that start in it.
   The latest 10% of the training windows are held back for early stopping; every model trains on the same rows.
   Nothing from the test year, or after it, is seen in training.
4. **Same target for every model.** Models forecast the change from the last observed value, standardised with
   the training data. Persistence ("no change") is therefore the natural zero, and a model scores better than it
   only if it learned something.
5. **Past inputs only.** Future weather is not given to the models, because it would not be known when the forecast
   is made. A model with a real weather forecast as input would do better; that is not what is measured here.

## Models

| Model | Kind | Notes |
| --- | --- | --- |
| Persistence | baseline | The last value for every day ahead |
| Ridge regression on the window | linear | One model per day ahead on all L × F window values |
| XGBoost / LightGBM on the window | boosted trees | One model per day ahead; 200 rounds, learning rate 0.05, row and column subsampling 0.8, seeded |
| MLP on the window | neural network | scikit-learn, 64 and 32 units, its own early stopping |
| LSTM / GRU | recurrent network | 64 units, 1 layer, dropout 0.1; forecast from the last state |
| Transformer | self-attention encoder | width 32, 2 layers, 4 heads, learned positions; forecast from the last day |

The deep models use Adam (learning rate 0.001, batches of 256) on the mean squared error, at most 60 epochs, and
stop after 8 epochs without improvement on the held-back windows, keeping the best epoch. They run on one CPU thread
with PyTorch's deterministic algorithms, so the same seed gives the same model on the same machine and library
versions (tested). Change any setting in `model_params`, for example `{"lstm": {"hidden": 32, "layers": 2}}`.

## Statistics

- **Unit of comparison:** one group in one test year (a "site-year"). Every model is scored on exactly the same
  windows of each site-year.
- **Scores:** RMSE and MAE over all windows and days ahead, RMSE for each day ahead, and *skill* against persistence
  (1 − RMSE / RMSE of persistence on the same site-year).
- **Tests:** paired Wilcoxon signed-rank tests over site-years against a reference model (by default the one with the
  lowest RMSE), Holm-corrected, with the Vargha–Delaney A12 effect size; and a Friedman test over all models.
  At least 6 site-years are needed for any difference to reach significance after correction.
- **Cost:** training time per test year, prediction time per 1000 windows, stored size and number of weights, all
  measured on the computer that ran the comparison.

## Sample data: NASA POWER, six Indian districts, 2010–2024 (real data)

The file is `docs/data/samples/nasa-power-india/daily.csv` (32,874 rows, 2 MB), with `metadata.json` beside it.
Re-download it with `uv run python scripts/fetch_nasa_power.py docs/data/samples/nasa-power-india`.

- **Sites:** Ludhiana (Punjab), Hisar (Haryana), Nashik (Maharashtra), Dharwad (Karnataka), Coimbatore (Tamil Nadu)
  and Cuttack (Odisha): six different climates and cropping systems.
- **Columns:** `date`, `site`, maximum and minimum temperature, bias-corrected rain, relative humidity, wind speed at
  2 m, solar radiation, surface soil wetness (`soil_wetness_top`, 0–5 cm) and root-zone soil wetness
  (`soil_wetness_root`, 0–100 cm). Soil wetness runs from 0 (dry) to 1 (saturated) and is stored to two decimals.
- **What kind of data it is:** gridded reanalysis and satellite products (MERRA-2, CERES) at about 0.5° × 0.625°.
  They are built from assimilated observations, so they are real data, but they describe a grid cell of about
  50 km and are modelled, not field-sensor readings. Results on them say how the forecasters compare on realistic
  regional dynamics, not how they would do on one field's probe.
- **Source and attribution:** *These data were obtained from the NASA Langley Research Center (LaRC) POWER Project
  funded through the NASA Earth Science/Applied Science Program* (https://power.larc.nasa.gov/).

## Results on the sample

Forecast surface soil wetness 1–7 days ahead from 30 days of all eight weather and soil columns; test years 2022,
2023 and 2024 (18 site-years); seed 1. Run time 15 minutes on the 2-core development machine. Full result:
`docs/data/forecasting-soil-wetness.json`.

| Model | RMSE | MAE | Skill vs persistence | Against Transformer (Wilcoxon, Holm) | Training per year | Size |
| --- | --- | --- | --- | --- | --- | --- |
| Transformer (reference) | 0.0494 ± 0.0044 | 0.0318 | 14.6% ± 2.8 | – | 188 s | 82 kB |
| GRU | 0.0506 ± 0.0045 | 0.0318 | 12.5% ± 2.8 | Transformer better (p = 0.034) | 40 s | 61 kB |
| LSTM | 0.0507 ± 0.0041 | 0.0323 | 12.2% ± 2.1 | Transformer better (p = 0.024) | 26 s | 80 kB |
| LightGBM on the window | 0.0510 ± 0.0046 | 0.0309 | 11.8% ± 3.3 | Transformer better (p = 0.007) | 48 s | 4.1 MB |
| Ridge regression | 0.0531 ± 0.0044 | 0.0339 | 8.2% ± 2.2 | Transformer better (p = 0.002) | 0.05 s | 9 kB |
| MLP on the window | 0.0545 ± 0.0053 | 0.0339 | 5.9% ± 4.5 | Transformer better (p < 0.001) | 4 s | 261 kB |
| Persistence (baseline) | 0.0579 ± 0.0049 | 0.0352 | 0 | Transformer better (p < 0.001) | – | – |

RMSE 1 day ahead / 7 days ahead: persistence 0.030 / 0.074, LightGBM 0.025 / 0.063, LSTM 0.028 / 0.063,
Transformer 0.027 / 0.061. Friedman test over the seven models: p < 0.001; mean ranks Transformer 1.7, LightGBM 3.1,
LSTM and GRU 3.2, ridge 4.9, MLP 5.4, persistence 6.6.

**Second seed.** The same comparison with seed 2 for persistence, LightGBM and the three deep models
(`docs/data/forecasting-soil-wetness-seed2.json`) gave the same order: Transformer RMSE 0.0496 (skill 14.2%),
LightGBM 0.0511 (11.7%), GRU 0.0512 (11.3%), LSTM 0.0514 (11.2%), persistence 0.0579. The Transformer was again
significantly better than each of them (Holm-corrected p ≤ 0.03). Between the two seeds, the deep models' skill
moved by up to 1.2 points; the Transformer's lead held with both seeds.

What this shows:

- **Every model beats persistence**, and the gap grows with the days ahead: one day ahead, soil wetness changes
  little; a week ahead, the learned drying and wetting patterns matter.
- **The Transformer has the lowest RMSE**, better than every other model on paired site-years (it wins 14 of 18
  against LightGBM). The margin over the GRU, LSTM and LightGBM is small, about 2–3 points of skill.
- **LightGBM has the lowest MAE and the best 1-day forecasts.** The deep models are better further ahead, where
  RMSE is dominated by large changes after rain.
- **Cost differs far more than accuracy.** The Transformer took 7 times longer to train than the LSTM, and LightGBM
  is 50 times larger on disk than any deep model. Ridge regression trains in 45 ms and keeps about half of the
  Transformer's skill.
- These numbers come from regional reanalysis data with past inputs only; see the data section for what that
  means.

## Tests

`packages/core/tests/test_forecasting.py` checks that:

- windows touching a gap are dropped, the last input is the origin day and the first target the next day;
- training windows always end before the test year begins;
- scaling round-trips exactly and persistence forecasts the last value;
- on a synthetic series driven by rain, ridge regression beats persistence, persistence gets worse with each day
  ahead, and the whole comparison is identical when repeated with the same seed;
- unknown models, a deep model that is not a forecaster and a reference outside the chosen models are refused;
- each deep model (when PyTorch is installed) gives identical predictions for the same seed and learns a pattern
  from the window far better than predicting no change.

## Limits

- No hyperparameter tuning: all models use the defaults above, so this is a default-to-default comparison.
- One seed per run. The deep models' results depend on their random start; run again with another seed to see by
  how much (see the second run above).
- Calendar-year folds need at least `test_years + min_train_years` years of data.
- The deep models are trained, not saved: there is no "model version" for forecasters yet.
- Future weather is not used (see "Past inputs only").

## References

- Hochreiter, S. & Schmidhuber, J. (1997). Long short-term memory. *Neural Computation* 9, 1735–1780.
- Cho, K. et al. (2014). Learning phrase representations using RNN encoder–decoder for statistical machine translation. *EMNLP 2014*.
- Vaswani, A. et al. (2017). Attention is all you need. *NeurIPS 2017*.
- Paszke, A. et al. (2019). PyTorch: an imperative style, high-performance deep learning library. *NeurIPS 2019*.
- Tashman, L. J. (2000). Out-of-sample tests of forecasting accuracy: an analysis and review. *International Journal of Forecasting* 16, 437–450.
- Hyndman, R. J. & Athanasopoulos, G. (2021). *Forecasting: Principles and Practice*, 3rd ed. OTexts.
- Demšar, J. (2006). Statistical comparisons of classifiers over multiple data sets. *JMLR* 7, 1–30.
- Gelaro, R. et al. (2017). The Modern-Era Retrospective Analysis for Research and Applications, Version 2 (MERRA-2). *Journal of Climate* 30, 5419–5454.
