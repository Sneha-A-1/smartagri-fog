"""Build the paper's result figures and tables from the saved result files in docs/data.

Run from the repository root:  uv run python paper/scripts/make_figures.py
Every number drawn here is read from a JSON file in docs/data; nothing is typed in by hand.
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "data"
OUT_FIG = ROOT / "paper" / "figures"
OUT_TAB = ROOT / "paper" / "tables"

AURA = "#257de0"  # categorical slot 1
ORANGE = "#f47230"  # slot 2
AQUA = "#00b894"  # slot 3
INK = "#3a3a3a"
GRID = "#e4e4e4"
MUTED = "#8a8a8a"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 7,
        "axes.titlesize": 7.5,
        "axes.labelsize": 7,
        "xtick.labelsize": 6.5,
        "ytick.labelsize": 6.5,
        "axes.edgecolor": "#9a9a9a",
        "axes.linewidth": 0.6,
        "xtick.color": INK,
        "ytick.color": INK,
        "text.color": INK,
        "axes.labelcolor": INK,
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "pdf.fonttype": 42,
    }
)


def load(name: str) -> dict:
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def style(ax, grid_axis: str = "x") -> None:
    ax.grid(axis=grid_axis, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)


def dotplot(ax, labels, means, lows, highs, highlight, xlabel, title):
    """Horizontal dot-and-interval plot; the highlighted row is drawn in the AURA colour."""
    ys = list(range(len(labels)))[::-1]
    for y, lab, m, lo, hi in zip(ys, labels, means, lows, highs, strict=True):
        col = AURA if lab == highlight else INK
        ax.plot([lo, hi], [y, y], color=col, linewidth=1.6, solid_capstyle="round")
        ax.plot([m], [y], "o", color=col, markersize=4.2, markeredgecolor="white", markeredgewidth=0.6)
    ax.set_yticks(ys)
    ax.set_yticklabels(labels)
    for t in ax.get_yticklabels():
        if t.get_text() == highlight:
            t.set_fontweight("bold")
    ax.set_xlabel(xlabel)
    ax.set_title(title, loc="left")
    style(ax)


# ---------------------------------------------------------------------------------------------------------
# AURA evaluation
# ---------------------------------------------------------------------------------------------------------
ev = load("aura-evaluation-30")
NAMES = {
    "aura": "AURA",
    "aura_noaoi": "  without AoI",
    "aura_noreserve": "  without reservation",
    "aura_staticreserve": "  static reservation",
    "aura_noreliability": "  without reliability",
    "aura_singletier": "  single tier",
    "mct": "MCT",
    "mct@aura": "MCT + AURA queue",
    "edge_ward": "Edge-ward",
    "cloud_only": "Cloud-only",
    "least_loaded": "Least loaded",
    "dqn": "DQN",
    "ppo": "PPO",
}
BASELINES = ["mct", "mct@aura", "edge_ward", "cloud_only", "least_loaded", "dqn", "ppo"]
SCEN = ["normal", "monsoon_burst", "heat_wave", "cloud_disconnection", "fog_failure"]
SCEN_LABEL = {
    "normal": "Normal",
    "monsoon_burst": "Monsoon burst",
    "heat_wave": "Heat wave",
    "cloud_disconnection": "Cloud disconnection",
    "fog_failure": "Fog failure",
}


def cell(sc: str, alg: str, metric: str) -> dict:
    return ev["table"][sc][alg][metric]


fig, axes = plt.subplots(1, 4, figsize=(7.16, 2.05), gridspec_kw={"width_ratios": [1, 1, 1, 1.15]})
order = ["aura"] + BASELINES
labels = [NAMES[a] for a in order]
for ax, metric, xl, ttl in [
    (axes[0], "urgent_deadline_success_rate", "Urgent deadlines met (%)", "(a) Urgent deadlines"),
    (axes[1], "aoi_violation_rate", "Stale decisions (%)", "(b) Stale decisions"),
    (axes[2], "autonomy_ratio", "Urgent tasks on edge or fog (%)", "(c) Autonomy"),
]:
    rows = [cell("cloud_disconnection", a, metric) for a in order]
    dotplot(
        ax,
        labels,
        [r["mean"] for r in rows],
        [r["ci_low"] for r in rows],
        [r["ci_high"] for r in rows],
        "AURA",
        xl,
        ttl,
    )
for ax in axes[1:3]:
    ax.set_yticklabels([])

ax = axes[3]
for a in ev["algorithms"]:
    e = cell("normal", a, "energy_dynamic_j")["mean"] / 1000
    c = cell("normal", a, "cost")["mean"]
    col = AURA if a == "aura" else (INK if a in BASELINES else MUTED)
    ax.plot(
        [c],
        [e],
        "o",
        color=col,
        markersize=4.6 if a == "aura" else 3.4,
        markeredgecolor="white",
        markeredgewidth=0.6,
        zorder=5 if a == "aura" else 3,
    )
label_pos = {
    "aura": (6, -2),
    "aura_singletier": (5, -2),
    "edge_ward": (5, -2),
    "cloud_only": (-40, -2),
    "mct": (-8, 5),
    "ppo": (5, -3),
    "least_loaded": (5, -2),
    "dqn": (-25, 3),
}
for a, (dx, dy) in label_pos.items():
    e = cell("normal", a, "energy_dynamic_j")["mean"] / 1000
    c = cell("normal", a, "cost")["mean"]
    name = NAMES[a].strip() if a != "aura_singletier" else "AURA single tier"
    ax.annotate(
        name,
        (c, e),
        xytext=(dx, dy),
        textcoords="offset points",
        fontsize=6,
        color=AURA if a == "aura" else INK,
        fontweight="bold" if a == "aura" else "normal",
    )
ax.set_xlabel("Cloud cost ($ per run)")
ax.set_ylabel("Dynamic energy (kJ)")
ax.set_title("(d) Normal load", loc="left")
style(ax, "both")
ax.set_xlim(0.04, 0.50)
fig.tight_layout(w_pad=0.6)
fig.savefig(OUT_FIG / "aura_results.pdf")
plt.close(fig)


# Table: urgent deadlines and stale decisions per scenario, with significance marks against AURA.
def mark(sc: str, alg: str, metric: str) -> str:
    if alg == "aura":
        return ""
    for r in ev["tests"][sc][metric]["rows"]:
        if r["other"] == ev["names"][alg]:
            if r["outcome"] == "better":  # AURA significantly better than this algorithm
                return r"$^{\triangledown}$"
            if r["outcome"] == "worse":  # this algorithm significantly better than AURA
                return r"$^{\blacktriangle}$"
            return ""
    raise KeyError((sc, alg, metric))


metrics = [("urgent_deadline_success_rate", True), ("aoi_violation_rate", False)]
best = {}
for sc in SCEN:
    for m, higher in metrics:
        vals = {a: round(cell(sc, a, m)["mean"], 2) for a in ev["algorithms"]}
        target = max(vals.values()) if higher else min(vals.values())
        best[(sc, m)] = {a for a, v in vals.items() if v == target}

lines = [r"\begin{tabular}{@{}l" + "rr" * len(SCEN) + "@{}}", r"\toprule"]
lines.append(" & " + " & ".join(rf"\multicolumn{{2}}{{c}}{{{SCEN_LABEL[s]}}}" for s in SCEN) + r" \\")
lines.append("".join(rf"\cmidrule(lr){{{2 + 2 * i}-{3 + 2 * i}}}" for i in range(len(SCEN))))
lines.append("Algorithm & " + " & ".join(["Urgent", "Stale"] * len(SCEN)) + r" \\")
lines.append(r"\midrule")
for group in (
    ["aura", "aura_noaoi", "aura_noreserve", "aura_staticreserve", "aura_noreliability", "aura_singletier"],
    BASELINES,
):
    for a in group:
        cells = []
        for sc in SCEN:
            for m, _ in metrics:
                c = cell(sc, a, m)
                v = f"{c['mean']:.2f}"
                if a in best[(sc, m)]:
                    v = rf"\textbf{{{v}}}"
                cells.append(rf"{v}{{\tiny$\pm${c['half_width']:.2f}}}{mark(sc, a, m)}")
        name = NAMES[a].strip()
        if a.startswith("aura_"):
            name = r"\quad " + name
        if a == "aura":
            name = r"\textbf{AURA (proposed)}"
        lines.append(name + " & " + " & ".join(cells) + r" \\")
    if group[0] == "aura":
        lines.append(r"\midrule")
lines += [
    r"\bottomrule",
    r"\end{tabular}",
    "",
    r"\vspace{2pt}\par\footnotesize Mean {\tiny$\pm$ 95\% CI half-width}. $^{\triangledown}$: significantly worse "
    r"than AURA; $^{\blacktriangle}$: significantly better than AURA (paired Wilcoxon, Holm-corrected over 12 "
    r"comparisons, $\alpha = 0.05$). Higher is better for urgent deadlines, lower for stale decisions.",
]
(OUT_TAB / "aura_main.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")

# ---------------------------------------------------------------------------------------------------------
# Forecasting and crop health
# ---------------------------------------------------------------------------------------------------------
fc = load("forecasting-soil-wetness")
lf = load("leaf-deep-plantvillage-tomato")
fig, axes = plt.subplots(2, 1, figsize=(3.45, 3.25), gridspec_kw={"height_ratios": [7, 7]})
f_names = {
    "transformer": "Transformer",
    "gru": "GRU",
    "lstm": "LSTM",
    "lightgbm": "LightGBM",
    "ridge": "Ridge",
    "mlp": "MLP",
    "persistence": "Persistence",
}
f_order = sorted(f_names, key=lambda k: fc["table"][k]["rmse"]["mean"])
rows = [fc["table"][k]["rmse"] for k in f_order]
dotplot(
    axes[0],
    [f_names[k] for k in f_order],
    [r["mean"] for r in rows],
    [r["ci_low"] for r in rows],
    [r["ci_high"] for r in rows],
    "Transformer",
    "RMSE, 7-day horizon (soil wetness, 0-1)",
    "(a) Soil-wetness forecast",
)
l_names = {
    "resnet_finetune": "ResNet-18 fine-tuned",
    "efficientnet_finetune": "EfficientNet fine-tuned",
    "efficientnet": "EfficientNet frozen",
    "resnet": "ResNet-18 frozen",
    "cnn": "CNN from scratch",
    "measurements:hist_gradient_boosting": "Measurements + boosting",
    "measurements:svm": "Measurements + SVM",
}
l_order = sorted(l_names, key=lambda k: -lf["table"][k]["f1_macro"]["mean"])
rows = [lf["table"][k]["f1_macro"] for k in l_order]
dotplot(
    axes[1],
    [l_names[k] for k in l_order],
    [r["mean"] for r in rows],
    [r["ci_low"] for r in rows],
    [r["ci_high"] for r in rows],
    "",
    "Macro F1",
    "(b) Leaf-disease classification",
)
fig.tight_layout(h_pad=0.8)
fig.savefig(OUT_FIG / "forecast_leaf.pdf")
plt.close(fig)

# ---------------------------------------------------------------------------------------------------------
# Toolkit footprint
# ---------------------------------------------------------------------------------------------------------
fp = load("toolkit-footprint")
runs = fp["runs"]
alg_style = {"aura": (AURA, "AURA"), "mct": (ORANGE, "MCT"), "edge_ward": (AQUA, "Edge-ward")}
fig, axes = plt.subplots(1, 2, figsize=(3.45, 1.85))
for alg, (col, name) in alg_style.items():
    for intensity, ls, mk in [(20.0, (0, (3, 2)), "s"), (100.0, "-", "o")]:
        pts = {}
        for r in runs:
            if r["alg"] == alg and r["intensity"] == intensity:
                pts.setdefault(r["farms"], []).append(r)
        xs = sorted(pts)
        tasks = [sum(p["tasks"] for p in pts[f]) / len(pts[f]) for f in xs]
        secs = [sum(p["sim_s"] for p in pts[f]) / len(pts[f]) for f in xs]
        axes[0].plot(
            tasks,
            secs,
            linestyle=ls,
            marker=mk,
            color=col,
            markersize=2.8,
            linewidth=1.2,
            label=f"{name}, intensity {int(intensity)}",
        )
axes[0].set_xscale("log")
axes[0].set_yscale("log")
axes[0].set_xlabel("Tasks per run")
axes[0].set_ylabel("Simulation time (s)")
axes[0].set_title("(a) Run time", loc="left")
style(axes[0], "both")
for intensity, ls, mk in [(20.0, (0, (3, 2)), "s"), (100.0, "-", "o")]:
    pts = {}
    for r in runs:
        if r["intensity"] == intensity:
            pts.setdefault(r["farms"], []).append(r)
    xs = sorted(pts)
    tasks = [sum(p["tasks"] for p in pts[f]) / len(pts[f]) for f in xs]
    mem = [max(p["peak_mb"] for p in pts[f]) for f in xs]
    axes[1].plot(
        tasks,
        mem,
        linestyle=ls,
        marker=mk,
        color=INK,
        markersize=2.8,
        linewidth=1.2,
        label=f"intensity {int(intensity)}",
    )
base = min(r["base_mb"] for r in runs)
axes[1].axhline(base, color=MUTED, linewidth=0.8, linestyle=":")
axes[1].annotate("after start-up", (60000, base), xytext=(0, -8), textcoords="offset points", fontsize=5.8, color=MUTED)
axes[1].set_ylim(120, None)
axes[1].set_xscale("log")
axes[1].set_xlabel("Tasks per run")
axes[1].set_ylabel("Peak memory (MB)")
axes[1].set_title("(b) Memory", loc="left")
axes[1].legend(frameon=False, fontsize=5.8, loc="upper left")
style(axes[1], "both")
handles, labs = axes[0].get_legend_handles_labels()
fig.legend(
    handles,
    labs,
    frameon=False,
    fontsize=5.6,
    ncol=3,
    loc="lower center",
    bbox_to_anchor=(0.5, -0.02),
    columnspacing=0.8,
    handlelength=2.2,
)
fig.tight_layout(rect=(0, 0.13, 1, 1), w_pad=0.8)
fig.savefig(OUT_FIG / "footprint.pdf")
plt.close(fig)

print("figures and tables written")

# Footprint table (intensity 100), generated so the numbers match the figure.
lines = [
    r"\begin{tabular}{@{}rrrrrrr@{}}",
    r"\toprule",
    r"& & & \multicolumn{3}{c}{Simulation time (s)} & Peak \\",
    r"\cmidrule(lr){4-6}",
    r"Farms & Nodes & Tasks & Edge-ward & MCT & AURA & MB \\",
    r"\midrule",
]
for farms in sorted({r["farms"] for r in runs}):
    sel = [r for r in runs if r["farms"] == farms and r["intensity"] == 100.0]

    def avg(alg, key, sel=sel):
        v = [r[key] for r in sel if r["alg"] == alg]
        return sum(v) / len(v)

    tasks = avg("mct", "tasks")
    peak = max(r["peak_mb"] for r in sel)
    lines.append(
        f"{farms} & {sel[0]['nodes']} & {tasks:,.0f} & {avg('edge_ward', 'sim_s'):.2f} & "
        f"{avg('mct', 'sim_s'):.2f} & {avg('aura', 'sim_s'):.2f} & {peak:.0f} \\\\"
    )
lines += [r"\bottomrule", r"\end{tabular}"]
(OUT_TAB / "footprint.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("footprint table written")
