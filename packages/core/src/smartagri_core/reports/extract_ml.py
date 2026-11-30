"""Report extractors for the ML lab and the data processing lab (Phase 6a)."""

from __future__ import annotations

from typing import Any

from smartagri_core.reports.extract import KIND_TITLES, _mark, extractor
from smartagri_core.reports.model import Column, Figure, Report, Series, Table, summary_to_ci

KIND_TITLES.update(
    {
        "ml.benchmark": "ML lab: model comparison",
        "processing.reduction": "Data quality and PCA",
        "processing.clustering": "Clustering comparison",
        "processing.anomaly": "Anomaly detection comparison",
    }
)
MAX_GROUPS = 8


def _dataset_line(r: dict[str, Any]) -> str:
    d = r.get("dataset") or {}
    data = r.get("data") or {}
    if r.get("input") == "images":
        im = r.get("images") or {}
        fam = ", ".join(f"{k.lower()} ({v})" for k, v in (im.get("families") or {}).items())
        return (
            f"Photo collection “{d.get('name', '?')}” (data origin: {d.get('origin', '?')}; SHA-256 "
            f"{str(d.get('sha256', ''))[:12]}…): {im.get('count', '?')} photos used, resized to {im.get('size')} px, "
            f"each described by {im.get('features')} measurements: {fam}."
        )
    return (
        f"Dataset “{d.get('name', '?')}” (data origin: {d.get('origin', r.get('data_origin', '?'))}; "
        f"SHA-256 {str(d.get('sha256', ''))[:12]}…): "
        f"{data.get('rows_used', '?')} of {data.get('rows_total', '?')} rows "
        f"used, inputs: {', '.join(data.get('columns', [])) or '?'}."
    )


def _groups(xy: list[list[float]], keys: list[Any], label: str) -> list[Series]:
    """Scatter series per group (the largest groups; the rest pooled as 'other')."""
    counts: dict[str, int] = {}
    for k in keys:
        counts[str(k)] = counts.get(str(k), 0) + 1
    top = [k for k, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))][: MAX_GROUPS - 1]
    series: dict[str, tuple[list[float], list[float | None]]] = {}
    for (x, y), k in zip(xy, keys, strict=True):
        name = str(k) if str(k) in top else "other"
        xs, ys = series.setdefault(name, ([], []))
        xs.append(x)
        ys.append(y)
    order = sorted(series, key=lambda n: (n == "other", n))
    return [Series(f"{label} {n}" if label else n, series[n][0], series[n][1]) for n in order]


def _verdict(test: dict[str, Any], names: dict[str, str]) -> str:
    text = str(test.get("verdict", ""))
    for key in sorted(names, key=len, reverse=True):
        text = text.replace(key, names[key])
    return text


def _flagged(by: list[str], names: dict[str, str]) -> str:
    if len(by) == len(names):
        return "all"
    return ", ".join(names[d] for d in by) or "none"


def _caveats(r: dict[str, Any]) -> list[str]:
    return [str(n) for n in r.get("notes", [])]


# --- ML lab ----------------------------------------------------------------------------------------------


@extractor("ml.benchmark")
def ml_benchmark(r: dict[str, Any]) -> Report:
    models = [m["key"] for m in r["models"]]
    names = {m["key"]: m["name"] for m in r["models"]}
    ref = r["reference"]
    metrics = r["metrics"]
    primary = r["primary"]
    cv = r["cv"]
    tests = r.get("tests") or {}
    label = {m["key"]: m["label"] for m in metrics}
    summary = [
        _dataset_line(r),
        f"Task: {r['task']} of “{r['target']}”. {len(models)} models on identical seeded folds: {cv['folds']}-fold "
        f"cross-validation{' (stratified)' if cv.get('stratified') else ''} repeated {cv['repeats']} times "
        f"({cv['splits']} folds, seed {cv['seed']}); preprocessing fitted inside each training fold.",
        f"Reference model: {names[ref]}. Every other model was compared with it by the corrected resampled t-test "
        "(Nadeau & Bengio 2003), Holm-corrected; intervals are corrected 95% CIs over the folds.",
    ]
    if primary in tests:
        rows = tests[primary]["rows"]
        better = [names[t["other"]] for t in rows if t["outcome"] == "better"]
        same = [names[t["other"]] for t in rows if t["outcome"] == "no significant difference"]
        worse = [names[t["other"]] for t in rows if t["outcome"] == "worse"]
        summary.append(
            f"On {label[primary]}, {names[ref]} was significantly better than: {', '.join(better) or 'none'}; "
            f"not significantly different from: {', '.join(same) or 'none'}"
            + (f"; significantly worse than: {', '.join(worse)}" if worse else "")
            + "."
        )
    base = r.get("baseline")
    if base and base != ref and primary in tests:
        t = next((x for x in tests[primary]["rows"] if x["other"] == base), None)
        if t:
            summary.append(f"Against the {names[base]}: {t['outcome']} (p_Holm = {t['p_holm']:.3g}).")

    def mark(m: str, k: str) -> str:
        if m == ref or k not in tests:
            return ""
        t = next((x for x in tests[k]["rows"] if x["other"] == m), None)
        return _mark(t["outcome"] if t else None)

    cols = [Column("Model", kind="text")] + [Column(x["label"], kind="ci", decimals=3) for x in metrics]
    tables = [
        Table(
            "leaderboard",
            "Cross-validated scores (mean ± corrected 95% CI over all folds).",
            cols,
            [[names[m]] + [summary_to_ci(r["table"][m][x["key"]], mark(m, x["key"])) for x in metrics] for m in models],
            notes=(
                f"▼: {names[ref]} significantly better than this model; "
                f"▲: this model significantly better than {names[ref]}."
            ),
            highlight_row=models.index(ref),
        )
    ]
    tm = r["timing"]
    tables.append(
        Table(
            "cost",
            "Training time per fold, prediction time and model size (on the machine that ran the job).",
            [
                Column("Model", kind="text"),
                Column("Training", "s", "ci", decimals=3),
                Column("Prediction per 1000 rows", "ms", "ci"),
                Column("Fitted size", "kB", decimals=1),
            ],
            [
                [
                    names[m],
                    summary_to_ci(tm[m]["fit_s"]),
                    summary_to_ci(tm[m]["predict_ms_per_1000"]),
                    tm[m]["size_bytes"] / 1024,
                ]
                for m in models
            ],
        )
    )
    figures = [
        Figure(
            "primary",
            f"{label[primary]} per model (mean and corrected 95% CI over {cv['splits']} folds).",
            "dotwhisker",
            xlabel=label[primary],
            labels=[names[m] for m in models],
            series=[
                Series(
                    label[primary],
                    list(range(len(models))),
                    [r["table"][m][primary]["mean"] for m in models],
                    [r["table"][m][primary]["ci_low"] for m in models],
                    [r["table"][m][primary]["ci_high"] for m in models],
                )
            ],
            note=names[ref],
        )
    ]
    if r["task"] == "classification":
        classes = r["classes"]
        pc = r["per_class"][ref]
        tables.append(
            Table(
                "per_class",
                f"Per-class scores of {names[ref]} (out-of-fold predictions of the first repetition).",
                [
                    Column("Class", kind="text"),
                    Column("Precision", decimals=3),
                    Column("Recall", decimals=3),
                    Column("F1", decimals=3),
                    Column("Rows", decimals=0),
                ],
                [[c, pc[c]["precision"], pc[c]["recall"], pc[c]["f1"], pc[c]["support"]] for c in classes],
            )
        )
        if len(classes) <= 12:
            cm = r["confusion"][ref]
            tables.append(
                Table(
                    "confusion",
                    f"Confusion matrix of {names[ref]} (rows: true class, columns: predicted class; first repetition).",
                    [Column("True \\ predicted", kind="text")] + [Column(c, decimals=0) for c in classes],
                    [[c] + list(row) for c, row in zip(classes, cm, strict=True)],
                )
            )
    else:
        pts = r.get("points") or {}
        pred = (pts.get("predicted") or {}).get(ref)
        if pred:
            figures.append(
                Figure(
                    "predicted_vs_actual",
                    f"Predicted against actual {r['target']} for {names[ref]} (out-of-fold, first repetition).",
                    "scatter",
                    xlabel=f"Actual {r['target']}",
                    ylabel=f"Predicted {r['target']}",
                    series=[Series(names[ref], pts["actual"], pred)],
                )
            )
    imp = r.get("importance")
    if imp:
        feats = imp["features"][:15]
        tables.append(
            Table(
                "importance",
                f"Permutation importance for {names[imp['model']]}: drop in {label[imp['metric']]} when "
                f"{'a family of measurements' if imp.get('grouped') else 'an input'} is shuffled "
                f"(mean ± SD over {imp['folds']} held-out folds × {imp['repeats']} shuffles).",
                [Column("Input", kind="text"), Column("Mean drop", decimals=4), Column("SD", decimals=4)],
                [[f["name"], f["mean"], f["std"]] for f in feats],
            )
        )
        top = imp["features"][:10]
        figures.append(
            Figure(
                "importance",
                f"Permutation importance of the inputs for {names[imp['model']]}.",
                "bars",
                ylabel=f"Drop in {label[imp['metric']]}",
                labels=[f["name"] for f in top],
                series=[
                    Series(
                        "Importance",
                        list(range(len(top))),
                        [f["mean"] for f in top],
                        [f["mean"] - f["std"] for f in top],
                        [f["mean"] + f["std"] for f in top],
                    )
                ],
            )
        )
    caveats = _caveats(r) + [
        "No hyperparameter tuning was done; all models used the parameters listed in the settings."
    ]
    if r.get("input") == "images":
        caveats.append(
            "Measurements are hand-crafted colour, lesion, texture and shape descriptors of a leaf on a plain "
            "background; accuracy on field photos with other backgrounds, cameras or crops is unknown."
        )
        if r["cv"].get("grouped"):
            summary.append("Folds kept every group of photos (for example one leaf) on one side of each split.")
        title = r.get("title", KIND_TITLES["ml.benchmark"])
        return Report(title, "Leaf-image classification", "", summary, tables, figures, caveats=caveats)
    return Report(
        KIND_TITLES["ml.benchmark"],
        f"Predicting {r['target']} ({r['task']})",
        "",
        summary,
        tables,
        figures,
        caveats=caveats,
    )


# --- data quality and PCA ------------------------------------------------------------------------------


@extractor("processing.reduction")
def reduction(r: dict[str, Any]) -> Report:
    q = r["quality"]
    need = r["components_needed"]
    summary = [
        _dataset_line(r),
        f"{len(r['inputs'])} model inputs after encoding and {r['params'].get('scaling')} scaling. The first principal "
        f"component explains {100 * r['explained'][0]:.1f}% of the variance; "
        f"{need['80']}, {need['90']} and {need['95']} "
        "components are needed for 80%, 90% and 95%.",
    ]
    tables = [
        Table(
            "quality",
            "Input columns: missing values and ranges (before imputation and scaling).",
            [
                Column("Column", kind="text"),
                Column("Type", kind="text"),
                Column("Missing", decimals=0),
                Column("Mean"),
                Column("SD"),
                Column("Min"),
                Column("Max"),
            ],
            [
                [c["name"], c["type"], c["missing"], c.get("mean"), c.get("std"), c.get("min"), c.get("max")]
                if c["type"] == "number"
                else [c["name"], f"category ({c['distinct']} values)", c["missing"], None, None, None, None]
                for c in q
            ],
        ),
        Table(
            "explained",
            "Explained variance per principal component.",
            [Column("Component", kind="text"), Column("Share", decimals=3), Column("Cumulative", decimals=3)],
            [
                [f"PC{i + 1}", e, c]
                for i, (e, c) in enumerate(zip(r["explained"][:10], r["cumulative"][:10], strict=True))
            ],
        ),
    ]
    for ld in r["loadings"]:
        tables.append(
            Table(
                f"loadings_pc{ld['component']}",
                f"Inputs with the largest loadings on PC{ld['component']} "
                f"({100 * ld['explained']:.1f}% of the variance).",
                [Column("Input", kind="text"), Column("Loading", decimals=3)],
                [[t["input"], t["loading"]] for t in ld["top"]],
            )
        )
    n = min(10, len(r["explained"]))
    figures = [
        Figure(
            "explained",
            "Explained variance of the first principal components.",
            "bars",
            ylabel="Share of variance",
            labels=[f"PC{i + 1}" for i in range(n)],
            series=[Series("Explained", list(range(n)), r["explained"][:n])],
        )
    ]
    pts = r["points"]
    color = pts.get("color")
    series = (
        _groups(pts["xy"], [v if v is not None else "missing" for v in color["values"]], "")
        if color
        else [Series("Rows", [p[0] for p in pts["xy"]], [p[1] for p in pts["xy"]])]
    )
    figures.append(
        Figure(
            "projection",
            "Rows projected on the first two principal components"
            + (f", coloured by {color['column']}" if color else "")
            + f" ({len(pts['xy'])} rows).",
            "scatter",
            xlabel=f"PC1 ({100 * r['explained'][0]:.1f}%)",
            ylabel=f"PC2 ({100 * r['explained'][1]:.1f}%)" if len(r["explained"]) > 1 else "PC2",
            series=series,
        )
    )
    corr = r.get("correlation")
    if corr and len(corr["columns"]) <= 12:
        tables.append(
            Table(
                "correlation",
                "Pearson correlations of the number columns (pairwise complete rows).",
                [Column("", kind="text")] + [Column(c, decimals=2) for c in corr["columns"]],
                [[c] + row for c, row in zip(corr["columns"], corr["r"], strict=True)],
            )
        )
    return Report(
        KIND_TITLES["processing.reduction"], r["dataset"]["name"], "", summary, tables, figures, caveats=_caveats(r)
    )


# --- clustering ------------------------------------------------------------------------------------------


@extractor("processing.clustering")
def clustering(r: dict[str, Any]) -> Report:
    names = r["names"]
    settings = r["settings"]
    labelled = any("ari" in s["summary"] for s in settings)
    summary = [
        _dataset_line(r),
        f"{len(names)} algorithms, {r['runs']} seeded subsamples of {round(100 * r['subsample'])}% of "
        f"{r['rows_clustered']} rows per setting (the same subsamples for every algorithm). Stability is the mean "
        "adjusted Rand index between the runs' labels on shared rows.",
        "Best setting per algorithm by mean silhouette: "
        + "; ".join(f"{names[a]}: {b['label']}" for a, b in r["best"].items())
        + ".",
    ]
    tests = r.get("tests")
    if tests:
        summary.append(f"Silhouette at the best settings: {_verdict(tests['silhouette'], names)}")
    cols = [
        Column("Setting", kind="text"),
        Column("Silhouette", kind="ci", decimals=3),
        Column("Davies-Bouldin", kind="ci", decimals=3),
        Column("Clusters", kind="ci", decimals=1),
        Column("Noise share", kind="ci", decimals=3),
        Column("Stability (ARI)", kind="ci", decimals=3),
    ]
    if labelled:
        cols.append(Column("ARI vs known groups", kind="ci", decimals=3))
    rows = []
    for s in settings:
        su = s["summary"]
        row: list[Any] = [
            s["label"],
            summary_to_ci(su["silhouette"]),
            summary_to_ci(su["davies_bouldin"]),
            summary_to_ci(su["clusters"]),
            summary_to_ci(su["noise_share"]),
            summary_to_ci(s["stability"]),
        ]
        if labelled:
            row.append(summary_to_ci(su.get("ari")))
        rows.append(row)
    best_label = r["best"][r["overall"]]["label"]
    tables = [
        Table(
            "settings",
            "Clustering scores per algorithm and number of clusters (mean ± 95% CI over the subsamples).",
            cols,
            rows,
            highlight_row=next((i for i, s in enumerate(settings) if s["label"] == best_label), None),
        )
    ]
    final = r["final"][r["overall"]]
    profiles = final["profiles"]
    num_cols = list(profiles[0]["means"]) if profiles else []
    if profiles and num_cols:
        tables.append(
            Table(
                "profiles",
                f"Cluster profiles of {best_label} on all clustered rows (mean of each number column).",
                [Column("Cluster", kind="text"), Column("Rows", decimals=0)] + [Column(c) for c in num_cols[:10]],
                [[str(p["cluster"]), p["size"]] + [p["means"][c] for c in num_cols[:10]] for p in profiles],
            )
        )
    figures = []
    by_alg: dict[str, list[dict[str, Any]]] = {}
    for s in settings:
        if s["k"] is not None:
            by_alg.setdefault(s["algorithm"], []).append(s)
    if by_alg:
        figures.append(
            Figure(
                "silhouette_k",
                "Mean silhouette against the number of clusters (95% CI band over the subsamples).",
                "lines",
                xlabel="Number of clusters k",
                ylabel="Silhouette",
                series=[
                    Series(
                        names[a],
                        [float(s["k"]) for s in ss],
                        [s["summary"]["silhouette"]["mean"] for s in ss],
                        [s["summary"]["silhouette"]["ci_low"] for s in ss],
                        [s["summary"]["silhouette"]["ci_high"] for s in ss],
                        emphasis=a == r["overall"],
                    )
                    for a, ss in by_alg.items()
                ],
            )
        )
    pts = r["points"]
    figures.append(
        Figure(
            "clusters_map",
            f"Clusters of {best_label} on the first two principal components ({len(pts['xy'])} rows).",
            "scatter",
            xlabel="PC1",
            ylabel="PC2",
            series=_groups(pts["xy"], ["noise" if v < 0 else v for v in final["labels"]], "cluster"),
        )
    )
    return Report(
        KIND_TITLES["processing.clustering"], r["dataset"]["name"], "", summary, tables, figures, caveats=_caveats(r)
    )


# --- anomaly detection ---------------------------------------------------------------------------------


@extractor("processing.anomaly")
def anomaly(r: dict[str, Any]) -> Report:
    names = r["names"]
    dets = list(names)
    info = r["metrics"]
    contamination = r["params"].get("contamination")
    summary = [
        _dataset_line(r),
        f"{len(dets)} detectors, each flagging "
        + (f"{100 * contamination:.1f}% of rows" if contamination else "rows by its own rule")
        + f"; {r['runs']} seeded subsamples of {round(100 * r['subsample'])}% of the rows, "
        "the same for every detector.",
    ]
    if r["labelled"]:
        summary.append(
            f"{r['known_anomalies']} rows are marked as known anomalies in “{r['params'].get('label_column')}”."
        )
    tests = r.get("tests") or {}
    for m, t in tests.items():
        summary.append(f"{info[m]['label']}: {_verdict(t, names)}")
    keys = list(info)
    tables = [
        Table(
            "detectors",
            "Detector scores (mean ± 95% CI over the subsamples).",
            [Column("Detector", kind="text")] + [Column(info[k]["label"], kind="ci", decimals=3) for k in keys],
            [[names[d]] + [summary_to_ci(r["table"][d][k]) for k in keys] for d in dets],
        ),
        Table(
            "agreement",
            "Agreement between detectors on all rows (Jaccard index of the flagged rows).",
            [Column("", kind="text")] + [Column(names[d], decimals=2) for d in dets],
            [[names[a]] + row for a, row in zip(dets, r["agreement"], strict=True)],
        ),
        Table(
            "top",
            "Most anomalous rows (score: mean rank of the detectors' scores scaled to 0-1; 1 = most anomalous).",
            [Column("Row", kind="text"), Column("Score", decimals=3), Column("Flagged by", kind="text")]
            + ([Column("Known anomaly", kind="text")] if r["labelled"] else []),
            [
                [str(t["row"]), t["score"], _flagged(t["flagged_by"], names)]
                + (["yes" if t["label"] == 1 else "no" if t["label"] == 0 else ""] if r["labelled"] else [])
                for t in r["top"][:15]
            ],
        ),
    ]
    main = "roc_auc" if r["labelled"] else "stability"
    figures = [
        Figure(
            main,
            f"{info[main]['label']} per detector (mean and 95% CI over the subsamples).",
            "dotwhisker",
            xlabel=info[main]["label"],
            labels=[names[d] for d in dets],
            series=[
                Series(
                    info[main]["label"],
                    list(range(len(dets))),
                    [r["table"][d][main]["mean"] for d in dets],
                    [r["table"][d][main]["ci_low"] for d in dets],
                    [r["table"][d][main]["ci_high"] for d in dets],
                )
            ],
        )
    ]
    pts = r["points"]
    figures.append(
        Figure(
            "votes_map",
            "Rows on the first two principal components, by the number of detectors flagging them "
            f"({len(pts['xy'])} rows).",
            "scatter",
            xlabel="PC1",
            ylabel="PC2",
            series=_groups(pts["xy"], [f"{v} flagged" if v != 1 else "1 flagged" for v in pts["votes"]], ""),
        )
    )
    return Report(
        KIND_TITLES["processing.anomaly"], r["dataset"]["name"], "", summary, tables, figures, caveats=_caveats(r)
    )


# --- federated learning ------------------------------------------------------------------------------------

KIND_TITLES["federated.benchmark"] = "Federated learning lab"


@extractor("federated.benchmark")
def federated(r: dict[str, Any]) -> Report:
    names = r["names"]
    strategies = list(names)
    p = r["params"]
    part = r["partition"]
    how = {
        "column": f"one farm per value of “{p.get('partition_column')}”",
        "iid": "rows dealt out at random (IID)",
        "dirichlet": f"non-IID, class shares drawn from Dirichlet(α = {p.get('alpha')})",
    }[p["partition"]]
    summary = [
        _dataset_line(r),
        f"{len(part['farms'])} farms, {how}; {round(100 * p['test_share'])}% of each farm's rows kept for testing. "
        f"Model: {'softmax regression' if r['model']['kind'] == 'logistic' else 'MLP'} with {r['model']['parameters']} "
        f"parameters ({r['model']['payload_bytes']} bytes per transfer).",
        f"{p['rounds']} rounds of {p['local_epochs']} local epochs, {round(100 * p['client_fraction'])}% of farms per "
        f"round, {p['runs']} seeded runs with identical splits, initial weights, schedules and shuffles for every "
        "strategy.",
    ]
    tests = r.get("tests") or {}
    for m, t in tests.items():
        summary.append(f"{r['metrics'][m]['label']}: {_verdict(t, names)}")
    keys = ["accuracy", "f1", "worst_farm", "farm_mb", "backhaul_mb", "time_s"]
    decimals = {"farm_mb": 3, "backhaul_mb": 3, "time_s": 2}
    tables = [
        Table(
            "strategies",
            "Final results per strategy (mean ± 95% CI over the runs). Time is an estimate from assumed speeds.",
            [Column("Strategy", kind="text")]
            + [Column(r["metrics"][k]["label"], kind="ci", decimals=decimals.get(k, 3)) for k in keys],
            [[names[s]] + [summary_to_ci(r["table"][s][k]) for k in keys] for s in strategies],
        )
    ]
    rt = r.get("rounds_to_target")
    if rt:
        tables.append(
            Table(
                "rounds_to_target",
                f"Rounds needed to reach {round(100 * p['target_share'])}% of the centralised accuracy of the "
                "same run.",
                [
                    Column("Strategy", kind="text"),
                    Column("Runs reaching it", decimals=0),
                    Column("Rounds", kind="ci", decimals=1),
                ],
                [[names[s], v["reached"], summary_to_ci(v["summary"])] for s, v in rt.items()],
            )
        )
    rounds = list(range(1, p["rounds"] + 1))
    figures = [
        Figure(
            "accuracy_rounds",
            "Accuracy on the common test set per round (mean and 95% CI band over the runs).",
            "lines",
            xlabel="Round",
            ylabel="Accuracy",
            series=[
                Series(
                    names[s],
                    [float(x) for x in rounds],
                    [c["mean"] for c in r["curves"][s]["accuracy"]],
                    [c["ci_low"] for c in r["curves"][s]["accuracy"]],
                    [c["ci_high"] for c in r["curves"][s]["accuracy"]],
                )
                for s in strategies
            ],
        )
    ]
    with_traffic = [s for s in strategies if r["curves"][s]["backhaul_mb"][-1] > 0]
    if with_traffic:
        figures.append(
            Figure(
                "backhaul",
                "Cumulative fog-cloud traffic per round (mean over the runs).",
                "lines",
                xlabel="Round",
                ylabel="Fog-cloud traffic (MB)",
                series=[
                    Series(names[s], [float(x) for x in rounds], r["curves"][s]["backhaul_mb"]) for s in with_traffic
                ],
            )
        )
    caveats = _caveats(r) + [
        "Training times are estimates from the assumed device and link speeds in the settings, not measurements.",
        "Farms are simulated by splitting one dataset; real farms differ in more ways than their class mix.",
    ]
    return Report(
        KIND_TITLES["federated.benchmark"], f"Predicting {r['target']}", "", summary, tables, figures, caveats=caveats
    )


# --- explainable AI ----------------------------------------------------------------------------------------

KIND_TITLES["xai.global"] = "Model explanation"


@extractor("xai.global")
def xai_global(r: dict[str, Any]) -> Report:
    feats = r["features"]
    summary = [
        _dataset_line(r),
        f"Model: {r['model']['key']} ({r['model']['estimator']}), trained on all usable rows as a saved ML lab "
        f"version. Explained output: {r['explained']}.",
        f"Shapley values ({r['method']}) for {r['rows']} seeded rows against a background of {r['background']} "
        f"training rows; contributions add up to each prediction (largest discrepancy {r['residual']:.1e}).",
    ]
    if feats:
        top = ", ".join(f"{f['name']} ({f['importance']:.3g})" for f in feats[:3])
        summary.append(f"Inputs with the largest mean absolute contribution: {top}.")
    tables = [
        Table(
            "importance",
            "Mean absolute and mean signed Shapley contribution per input.",
            [
                Column("Input", kind="text"),
                Column("Mean |contribution|", decimals=4),
                Column("Mean contribution", decimals=4),
            ],
            [[f["name"], f["importance"], f["mean_contribution"]] for f in feats],
        )
    ]
    top10 = feats[:10]
    figures = [
        Figure(
            "importance",
            "Mean absolute Shapley contribution per input.",
            "bars",
            ylabel="Mean |contribution|",
            labels=[f["name"] for f in top10],
            series=[Series("Importance", list(range(len(top10))), [f["importance"] for f in top10])],
        )
    ]
    for pd in r.get("pdp", []):
        if pd["type"] != "number":
            continue
        outs = list(zip(*pd["mean"], strict=True))
        labels = r.get("classes") or [r["target"]]
        figures.append(
            Figure(
                f"pdp_{pd['feature']}",
                f"Partial dependence on {pd['feature']}: average model output as {pd['feature']} varies.",
                "lines",
                xlabel=pd["feature"],
                ylabel="Probability" if r.get("classes") else f"Predicted {r['target']}",
                series=[
                    Series(str(lbl), [float(g) for g in pd["grid"]], list(vals))
                    for lbl, vals in zip(labels[:8], outs[:8], strict=False)
                ],
            )
        )
    return Report(KIND_TITLES["xai.global"], r.get("title", ""), "", summary, tables, figures, caveats=_caveats(r))


# --- decision trace ------------------------------------------------------------------------------------------

KIND_TITLES["simulation.trace"] = "Decision trace and resource timeline"

_TRACE_METRICS = [
    ("deadline_success_rate", "Deadlines met (%)", 1),
    ("urgent_deadline_success_rate", "Urgent deadlines met (%)", 1),
    ("mean_response_s", "Mean response (s)", 3),
    ("p95_response_s", "95th pct response (s)", 3),
    ("energy_dynamic_j", "Dynamic energy (J)", 0),
]


@extractor("simulation.trace")
def simulation_trace(r: dict[str, Any]) -> Report:
    names = r["names"]
    algs = r["algorithms"]
    p = r["params"]
    summary = [
        f"One simulated run per algorithm on the same generated workload: scenario {p['stress']}, {p['farms']} farms, "
        f"{p['fog_nodes']} fog nodes, intensity {p['intensity']}, {p['duration_s']:.0f} s, seed {p['seed']}. "
        "A single run per algorithm shows behaviour, not statistics; use a comparison or sweep for that.",
    ]
    for a in algs:
        s = r["runs"][a]["decision_summary"]
        if s.get("chose_fastest_share") is not None:
            summary.append(
                f"{names[a]}: chose the node with the earliest estimated delivery in "
                f"{100 * s['chose_fastest_share']:.0f}% of {s['online']} traced online decisions; "
                f"by that estimate, {100 * (s['late_at_decision_share'] or 0):.0f}% were expected to miss the "
                "freshness bound when made."
                + (
                    f" The estimate was off by a median of {s['median_estimate_error_s']:+.2f} s against the actual "
                    f"response ({s['estimate_checked']} tasks; positive means the estimate was pessimistic)."
                    if s.get("median_estimate_error_s") is not None
                    else ""
                )
            )
    tables = [
        Table(
            "metrics",
            "Results of the traced runs (single runs).",
            [Column("Algorithm", kind="text")] + [Column(lbl, decimals=d) for _, lbl, d in _TRACE_METRICS],
            [[names[a]] + [r["runs"][a]["metrics"].get(k) for k, _, _ in _TRACE_METRICS] for a in algs],
        ),
        Table(
            "decisions",
            "Traced decisions per algorithm.",
            [
                Column("Algorithm", kind="text"),
                Column("Traced tasks", decimals=0),
                Column("Online decisions", decimals=0),
                Column("Batch decisions", decimals=0),
                Column("Chose earliest estimate", "%", decimals=1),
                Column("Estimated late at decision", "%", decimals=1),
                Column("Median estimate error", "s", decimals=2),
                Column("Deadline met", "%", decimals=1),
            ],
            [
                [
                    names[a],
                    s["traced"],
                    s["online"],
                    s["batch"],
                    None if s["chose_fastest_share"] is None else 100 * s["chose_fastest_share"],
                    None if s["late_at_decision_share"] is None else 100 * s["late_at_decision_share"],
                    s.get("median_estimate_error_s"),
                    None if s["deadline_met_share"] is None else 100 * s["deadline_met_share"],
                ]
                for a in algs
                for s in [r["runs"][a]["decision_summary"]]
            ],
        ),
    ]
    c = r.get("comparison")
    if c:
        cnt = c["counts"]
        tables.append(
            Table(
                "outcomes",
                f"Deadline outcome of the same {c['tasks']} traced tasks under {names[c['a']]} and {names[c['b']]}.",
                [Column("Outcome", kind="text"), Column("Tasks", decimals=0)],
                [
                    ["Met by both", cnt["both"]],
                    [f"Met only by {names[c['a']]}", cnt["only_a"]],
                    [f"Met only by {names[c['b']]}", cnt["only_b"]],
                    ["Missed by both", cnt["neither"]],
                ],
            )
        )
    first = r["runs"][algs[0]]["timeline"]
    t = [round((i + 0.5) * first["bin_s"], 2) for i in range(len(first["nodes"][0]["util"]))] if first["nodes"] else []
    figures = []
    for a in algs[:2]:
        tl = r["runs"][a]["timeline"]
        layers: dict[str, list[list[float]]] = {}
        for n in tl["nodes"]:
            layers.setdefault(n["layer"], []).append(n["util"])
        figures.append(
            Figure(
                f"util_{a}",
                f"Mean utilisation per layer over time under {names[a]}.",
                "lines",
                xlabel="Time (s)",
                ylabel="Utilisation",
                series=[
                    Series(layer, t, [float(sum(v) / len(v)) for v in zip(*rows, strict=True)])
                    for layer, rows in layers.items()
                ],
            )
        )
    return Report(
        KIND_TITLES["simulation.trace"],
        ", ".join(names[a] for a in algs),
        "",
        summary,
        tables,
        figures,
        caveats=r.get("notes", []),
    )


KIND_TITLES["analysis.remote_sensing"] = "Remote sensing of fields"


@extractor("analysis.remote_sensing")
def remote_sensing(r: dict[str, Any]) -> Report:
    from datetime import date as _date

    scenes, fields = r["scenes"], r["fields"]
    keys = [i["key"] for i in r["indices"]]
    names = {i["key"]: i["name"] for i in r["indices"]}
    s0 = r["summary"]
    summary = [
        f"{s0['scenes']} scene(s) from {s0['first']} to {s0['last']}, {s0['fields']} field(s). Indices: "
        + ", ".join(f"{i['name']} = {i['formula']} ({i['reference']})" for i in r["indices"])
        + ".",
        *r.get("licences", []),
        *r.get("offset_notes", []),
    ]
    for f in fields:
        sc, st = f.get("season_check"), f.get("stability")
        parts = [f"{f['name']}: {f['clear_scenes']} clear date(s)"]
        if sc:
            parts.append(
                f"NDVI peak {sc['peak_ndvi']:.2f} on {sc['peak_date']} (day {sc['peak_day']}, {sc['peak_stage']})"
            )
        if st:
            parts.append(f"zone agreement across canopy dates {st['median_zone_agreement']:.2f}")
        summary.append("; ".join(parts) + ".")
    tables = [
        Table(
            "scenes",
            "Scenes: cloud over the fields, usable share and area medians.",
            [Column("Date", kind="text"), Column("Cloud", "%", decimals=1), Column("Usable", "%", decimals=1)]
            + [Column(names[k], decimals=3) for k in keys],
            [
                [
                    s["date"] or s["name"],
                    None if s["cloud_share"] is None else 100 * s["cloud_share"],
                    None if s["valid_share"] is None else 100 * s["valid_share"],
                ]
                + [s["indices"].get(k, {}).get("median") for k in keys]
                for s in scenes
            ],
        )
    ]
    if fields:
        dates = [s["date"] or s["name"] for s in scenes]
        tables.append(
            Table(
                "series",
                "Median NDVI per field and date (blank: fewer than 4 usable pixels).",
                [Column("Field", kind="text")] + [Column(d, decimals=3) for d in dates],
                [[f["name"]] + [p.get("ndvi") for p in f["series"]] for f in fields],
                notes="Dates where less than 80% of a field was clear are less reliable.",
            )
        )
        zrows = [
            [f["name"], z["zone"], z["mean"], z["area_ha"], None if z["share"] is None else 100 * z["share"]]
            for f in fields
            if f.get("zones")
            for z in f["zones"]["zones"]
        ]
        if zrows:
            tables.append(
                Table(
                    "zones",
                    "Management zones per field (k-means on the zone index at peak canopy).",
                    [
                        Column("Field", kind="text"),
                        Column("Zone", decimals=0),
                        Column("Mean", decimals=3),
                        Column("Area", "ha", decimals=2),
                        Column("Share", "%", decimals=1),
                    ],
                    zrows,
                )
            )
    figures = []
    if fields and "ndvi" in keys:
        pts = [(s["date"], i) for i, s in enumerate(scenes) if s["date"]]
        if len(pts) >= 2:
            t0 = _date.fromisoformat(pts[0][0])
            figures.append(
                Figure(
                    "ndvi_series",
                    f"Median NDVI per field; days since {t0.isoformat()}.",
                    "lines",
                    xlabel="Days",
                    ylabel="NDVI",
                    series=[
                        Series(
                            f["name"],
                            [float((_date.fromisoformat(p["date"]) - t0).days) for p in f["series"] if p["date"]],
                            [p.get("ndvi") for p in f["series"] if p["date"]],
                        )
                        for f in fields[:8]
                    ],
                )
            )
    return Report(
        KIND_TITLES["analysis.remote_sensing"],
        f"{s0['scenes']} scenes, {s0['fields']} fields",
        "",
        summary,
        tables,
        figures,
        caveats=r.get("notes", []),
    )


KIND_TITLES["analysis.edge_profile"] = "Edge AI profiling"


@extractor("analysis.edge_profile")
def edge_profile(r: dict[str, Any]) -> Report:
    h, cal = r["host"], r["calibration"]
    summary = [
        f"Measured on {h['cpu']} ({h['logical_cpus']} logical CPUs, {h['ram_mb']} MB RAM, {h['system']}), "
        f"Python {h['python']}, scikit-learn {h['scikit_learn']}. Calibration: {cal['sklearn_predict_ms']} ms for 200 "
        f"single-row tree predictions, {cal['numpy_matmul_ms']} ms for 20 matrix products.",
        f"{r['metric_label']} from {r['repeats']}×{r['folds']}-fold cross-validation on {r['n_rows']} rows "
        f"({r['n_inputs']} inputs); compressed versions are scored on the same folds as the full model (corrected "
        "resampled t-test, Holm-corrected within each model).",
    ]
    pl = r.get("pipeline")
    if pl:
        summary.append(
            f"Leaf-measurement pipeline: {pl['per_photo']['median_ms']} ms per photo (median; p95 "
            f"{pl['per_photo']['p95_ms']} ms) at {pl['image_size']} px, of which segmentation "
            f"{pl['segmentation']['median_ms']} ms; peak {pl['peak_kb']} kB."
        )
    dev = r.get("device")
    cols = [
        Column("Model", kind="text"),
        Column("Version", kind="text"),
        Column(r["metric_label"], kind="ci"),
        Column("Difference to full", decimals=4),
        Column("Outcome", kind="text"),
        Column("Size", "kB", decimals=1),
        Column("Latency", "µs", decimals=0),
        Column("p95", "µs", decimals=0),
        Column("Throughput", "rows/s", decimals=0),
    ]
    if dev:
        cols.append(Column("Fits device", kind="text"))
    rows = []
    for m in r["models"]:
        for v in m["versions"]:
            vf = v.get("vs_full") or {}
            row = [
                m["name"],
                v["label"],
                summary_to_ci(v["metric"]),
                vf.get("mean_difference"),
                vf.get("outcome", ""),
                v["size_bytes"] / 1024,
                v["latency"]["median_us"],
                v["latency"]["p95_us"],
                v["throughput"]["rows_per_s"],
            ]
            if dev:
                fit = (v.get("device") or {}).get("fits")
                row.append("–" if fit is None else ("yes" if fit else "no"))
            rows.append(row)
    tables = [Table("versions", "Accuracy, size and speed of each model and its compressed versions.", cols, rows)]
    figures = [
        Figure(
            "size_accuracy",
            f"{r['metric_label']} against size (kB) for every version.",
            "scatter",
            xlabel="Size (kB)",
            ylabel=r["metric_label"],
            series=[
                Series(
                    m["name"],
                    [v["size_bytes"] / 1024 for v in m["versions"]],
                    [v["metric"]["mean"] for v in m["versions"]],
                )
                for m in r["models"]
            ],
        )
    ]
    return Report(
        r.get("title", KIND_TITLES["analysis.edge_profile"]),
        f"{len(r['models'])} models on {h['cpu']}",
        "",
        summary,
        tables,
        figures,
        caveats=r.get("notes", []),
    )


KIND_TITLES["simulation.security"] = "Security-aware scheduling"


def _vs_unaware(r: dict[str, Any], algo: str, metric: str, mode: str) -> str:
    """The paired test's verdict for ``mode`` against the unaware mode, from the mode's side."""
    t = (r.get("tests") or {}).get(algo, {}).get(metric)
    if not t:
        return ""
    row = next((x for x in t["rows"] if x["other"] == mode), None)
    if row is None:
        return ""
    if not row["significant"]:
        return f"no significant difference (p = {row['p_holm']:.3g})"
    return f"{'worse' if row['outcome'] == 'better' else 'better'} (p = {row['p_holm']:.3g})"


@extractor("simulation.security")
def security_study(r: dict[str, Any]) -> Report:
    p, m = r["params"], r["model"]
    reps = p["replications"]
    summary = [
        f"Scenario '{p['stress']}', {p['farms']} farms, {p['duration_s']:.0f} s, intensity {p['intensity']:g}; "
        f"{reps} workloads (seeds {p['base_seed']} to {p['base_seed'] + reps - 1}), every mode of every algorithm "
        "on the same workloads; each mode compared with the unaware mode by paired Wilcoxon tests (Holm-corrected).",
        "Trust: "
        + ", ".join(f"{k.replace('_', ' ')} = {v}" for k, v in m["trust"].items())
        + ". Sensitivity: "
        + ", ".join(f"{k.replace('_', ' ')} = {v}" for k, v in m["sensitivity"].items())
        + ".",
        f"AES-256-GCM: edge {m['aes_mbps']['edge']:g} MB/s ({m['aes_sources']['edge']}); fog and cloud "
        + (
            f"{m['aes_measured_here_mbps']:g} MB/s ({m['aes_sources']['fog_cloud']})."
            if m.get("aes_measured_here_mbps")
            else f"{m['aes_sources']['fog_cloud']}."
        ),
    ]
    for a in r["algorithms"]:
        for mode, pr in r["price"][a].items():
            summary.append(
                f"{r['names'][a]}, {r['mode_names'][mode]}: deadlines met {pr['deadline_points']:+.2f} points, private "
                f"tasks {pr['private_deadline_points']:+.2f} points, processing exposure {pr['exposure_points']:+.2f} "
                "points against the unaware mode."
            )
    cols = [
        Column("Algorithm", kind="text"),
        Column("Mode", kind="text"),
        Column("Deadlines met", "%", kind="ci"),
        Column("Versus unaware", kind="text"),
        Column("Private tasks on time", "%", decimals=2),
        Column("Processed on less-trusted nodes", "%", decimals=2),
        Column("Sent in clear", "%", decimals=2),
        Column("Encryption time", "s", decimals=3),
        Column("Dynamic energy", "J", decimals=0),
    ]
    rows = []
    for a in r["algorithms"]:
        for mode in r["modes"]:
            t = r["table"][a][mode]
            rows.append(
                [
                    r["names"][a],
                    r["mode_names"][mode],
                    summary_to_ci(t["deadline_success_rate"]),
                    "reference" if mode == "none" else _vs_unaware(r, a, "deadline_success_rate", mode),
                    t["private_deadline_met"]["mean"],
                    t["processing_exposure"]["mean"],
                    t["transit_plain"]["mean"],
                    t["crypto_s_total"]["mean"],
                    t["energy_dynamic_j"]["mean"],
                ]
            )
    tables = [Table("modes", "Deadlines, exposure and cost of each security mode (means over workloads).", cols, rows)]
    figures = [
        Figure(
            "exposure_deadlines",
            "Deadlines met against sensitive tasks processed on less-trusted nodes, one point per mode.",
            "scatter",
            xlabel="Processed on less-trusted nodes (%)",
            ylabel="Deadlines met (%)",
            series=[
                Series(
                    r["names"][a],
                    [r["table"][a][mode]["processing_exposure"]["mean"] for mode in r["modes"]],
                    [r["table"][a][mode]["deadline_success_rate"]["mean"] for mode in r["modes"]],
                )
                for a in r["algorithms"]
            ],
        )
    ]
    return Report(
        KIND_TITLES["simulation.security"],
        f"{len(r['algorithms'])} algorithms × {len(r['modes'])} modes, {reps} workloads",
        "",
        summary,
        tables,
        figures,
        caveats=r.get("notes", []),
    )
