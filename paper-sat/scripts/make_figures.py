"""Figures and generated tables for the Smart Agricultural Technology manuscript.

Every value is read from the saved result files in docs/data; nothing is typed in by hand.
Run from the repository root:

    uv run python paper-sat/scripts/make_figures.py

Writes paper-sat/figures/fig2_scenarios.pdf, fig3_mechanisms.pdf, fig4_scale.pdf and
paper-sat/tables/*.tex. Plain matplotlib only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import to_rgb  # noqa: E402
from matplotlib.gridspec import GridSpec  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "data"
OUT_FIG = ROOT / "paper-sat" / "figures"
OUT_TAB = ROOT / "paper-sat" / "tables"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 9,
        "axes.titlesize": 9,
        "axes.labelsize": 9,
        "legend.fontsize": 8,
        "xtick.labelsize": 7,
        "ytick.labelsize": 7,
        "axes.titlelocation": "left",
        "axes.titleweight": "normal",
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.linewidth": 0.7,
        "xtick.direction": "out",
        "ytick.direction": "out",
        "legend.frameon": False,
        "savefig.dpi": 400,
        "savefig.bbox": "tight",
        "savefig.pad_inches": 0.03,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    }
)


def load(name: str) -> dict:
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


EV = load("aura-evaluation-30")
H2 = load("h2-static-reservation-30")
SW = load("scalability-farms-sweep")

SCEN = ["normal", "monsoon_burst", "heat_wave", "cloud_disconnection", "fog_failure"]
SCEN_LABEL = {
    "normal": "Normal load",
    "monsoon_burst": "Monsoon burst",
    "heat_wave": "Heat wave",
    "cloud_disconnection": "Cloud outage",
    "fog_failure": "Fog-server failure",
}
ALGS = ["aura", "mct", "mct@aura", "edge_ward", "cloud_only", "least_loaded", "dqn", "ppo"]
NAME = {
    "aura": "AURA (proposed)",
    "mct": "MCT",
    "mct@aura": "MCT + AURA queue",
    "edge_ward": "Edge-ward",
    "cloud_only": "Cloud-only",
    "least_loaded": "Least loaded",
    "dqn": "DQN",
    "ppo": "PPO",
}
FOCAL = "#0B4F9C"
# Okabe-Ito based hues for the comparators, desaturated towards grey so that AURA dominates.
_BASE = {
    "mct": "#E69F00",
    "mct@aura": "#CC79A7",
    "edge_ward": "#009E73",
    "cloud_only": "#7F7F7F",
    "least_loaded": "#D55E00",
    "dqn": "#56B4E9",
    "ppo": "#6A3D9A",
}


def _mute(hex_color: str, amount: float = 0.35) -> tuple[float, float, float]:
    r, g, b = to_rgb(hex_color)
    grey = 0.3 * r + 0.59 * g + 0.11 * b
    return tuple(c + (grey - c) * amount for c in (r, g, b))


COLOR = {"aura": FOCAL, **{a: _mute(c) for a, c in _BASE.items()}}
MARK = {
    "aura": "o",
    "mct": "s",
    "mct@aura": "D",
    "edge_ward": "^",
    "cloud_only": "v",
    "least_loaded": "P",
    "dqn": "X",
    "ppo": "*",
}
ENERGY_C, COST_C, STATIC_C = "#009E73", "#E69F00", "#7F7F7F"


def cell(sc: str, alg: str, metric: str) -> dict:
    return EV["table"][sc][alg][metric]


def panel_letter(ax, letter: str, dx: float = -0.18, dy: float = 1.02) -> None:
    ax.text(dx, dy, letter, transform=ax.transAxes, fontsize=10, fontweight="bold", va="bottom", ha="left")


def goodness(ax, text: str, loc: str) -> None:
    arrow = "→" if text.startswith("higher") else "←"
    x, ha = (0.02, "left") if loc == "left" else (0.98, "right")
    ax.text(x, 0.03, f"{arrow} {text}", transform=ax.transAxes, ha=ha, va="bottom", fontsize=8, color="#8A8A8A")


def _offsets(n: int, step: float) -> list[float]:
    return [(i - (n - 1) / 2) * step for i in range(n)]


FIG_W = 5.4  # inches: the text width of the Elsevier preprint layout the manuscript is submitted in


def fig2_scenarios() -> plt.Figure:
    """Urgent deadlines met and stale decisions per scenario, AURA against seven baselines."""
    fig, axes = plt.subplots(1, 2, figsize=(FIG_W, 3.9), sharey=True, gridspec_kw={"wspace": 0.08})
    offs = dict(zip(ALGS, _offsets(len(ALGS), 0.095), strict=True))
    for ax, metric, xl in [
        (axes[0], "urgent_deadline_success_rate", "Urgent deadlines met (%)"),
        (axes[1], "aoi_violation_rate", "Stale decisions (%)"),
    ]:
        for r, sc in enumerate(SCEN):
            y0 = len(SCEN) - 1 - r
            for a in ALGS[::-1]:
                c = cell(sc, a, metric)
                y = y0 - offs[a]
                focal = a == "aura"
                ax.errorbar(
                    c["mean"],
                    y,
                    xerr=[[c["mean"] - c["ci_low"]], [c["ci_high"] - c["mean"]]],
                    fmt="none",
                    ecolor=COLOR[a],
                    elinewidth=0.9,
                    capsize=0,
                    zorder=3 if focal else 2,
                )
                ax.plot(
                    c["mean"],
                    y,
                    MARK[a],
                    color=COLOR[a],
                    markersize=6.0 if focal else (5.6 if a == "ppo" else 4.2),
                    markeredgecolor="white" if focal else COLOR[a],
                    markeredgewidth=0.6,
                    zorder=4 if focal else 2,
                )
        for r in range(len(SCEN) - 1):
            ax.axhline(r + 0.5, color="#E3E3E3", linewidth=0.6, zorder=0)
        ax.set_xlabel(xl)
        ax.set_ylim(-0.55, len(SCEN) - 0.45)
        ax.margins(x=0.04)
        ax.tick_params(axis="y", length=0)
    axes[0].set_yticks(range(len(SCEN)))
    axes[0].set_yticklabels([SCEN_LABEL[s] for s in SCEN][::-1])
    axes[0].set_title("AURA pulls far ahead\nonly in the outage")
    axes[1].set_title("AURA's stale decisions\nare among the lowest")
    goodness(axes[0], "higher = better", "left")
    goodness(axes[1], "lower = better", "right")
    panel_letter(axes[0], "a", dx=-0.42, dy=1.16)
    panel_letter(axes[1], "b", dx=-0.07, dy=1.16)
    handles = [
        Line2D(
            [],
            [],
            linestyle="none",
            marker=MARK[a],
            color=COLOR[a],
            markersize=6.0 if a == "aura" else 4.6,
            markeredgecolor="white" if a == "aura" else COLOR[a],
            label=NAME[a],
        )
        for a in ALGS
    ]
    fig.legend(
        handles=handles,
        loc="lower center",
        ncol=4,
        bbox_to_anchor=(0.55, -0.01),
        handletextpad=0.25,
        columnspacing=1.0,
        fontsize=7,
    )
    fig.subplots_adjust(bottom=0.27, left=0.21, right=0.98, top=0.86)
    return fig


def _static_share_panel(ax, scenario: str, title: str) -> None:
    v = H2[scenario]
    au = v["table"][v["values"][0]]["aura"]["urgent_deadline_success_rate"]
    ax.axhspan(au["ci_low"], au["ci_high"], color=FOCAL, alpha=0.15, linewidth=0, zorder=0)
    ax.axhline(au["mean"], color=FOCAL, linewidth=1.4, zorder=1)
    for val in v["values"]:
        c = v["table"][val]["aura_staticreserve"]["urgent_deadline_success_rate"]
        ax.errorbar(
            100 * float(val),
            c["mean"],
            yerr=[[c["mean"] - c["ci_low"]], [c["ci_high"] - c["mean"]]],
            fmt="s",
            color=STATIC_C,
            markersize=4.8,
            elinewidth=0.9,
            capsize=0,
            zorder=3,
        )
    ax.set_xticks([30, 45, 60])
    ax.set_xlim(22, 68)
    ax.set_xlabel("Static reserved share (%)")
    ax.set_title(title)
    ax.margins(y=0.15)


def fig3_mechanisms() -> plt.Figure:
    """Data-age ablation, the strategic tier's energy-cost trade-off, and static versus anticipatory reservation."""
    fig = plt.figure(figsize=(FIG_W, 5.0))
    gs = GridSpec(
        2,
        2,
        figure=fig,
        width_ratios=[1.0, 1.05],
        height_ratios=[1.0, 0.9],
        wspace=0.08,
        hspace=1.05,
        left=0.21,
        right=0.98,
        bottom=0.13,
        top=0.91,
    )
    axa = fig.add_subplot(gs[0, 0])
    axb = fig.add_subplot(gs[0, 1], sharey=axa)
    gs2 = gs[1, :].subgridspec(1, 2, wspace=0.45)
    axc = fig.add_subplot(gs2[0, 0])
    axd = fig.add_subplot(gs2[0, 1])
    ys = {sc: len(SCEN) - 1 - i for i, sc in enumerate(SCEN)}
    for sc in SCEN:
        y = ys[sc]
        full = cell(sc, "aura", "aoi_violation_rate")
        noa = cell(sc, "aura_noaoi", "aoi_violation_rate")
        axa.plot([full["mean"], noa["mean"]], [y, y], color="#BDBDBD", linewidth=1.4, zorder=1)
        for c, col, fc in [(noa, "#6E6E6E", "white"), (full, FOCAL, FOCAL)]:
            axa.errorbar(
                c["mean"],
                y,
                xerr=[[c["mean"] - c["ci_low"]], [c["ci_high"] - c["mean"]]],
                fmt="none",
                ecolor=col,
                elinewidth=0.9,
                zorder=2,
            )
            axa.plot(
                c["mean"],
                y,
                "o",
                markersize=5.0,
                markerfacecolor=fc,
                markeredgecolor=col,
                markeredgewidth=1.1,
                zorder=3,
            )
    axa.set_xlim(0, 6.2)
    axa.set_xlabel("Stale decisions (%)")
    axa.set_yticks(range(len(SCEN)))
    axa.set_yticklabels([SCEN_LABEL[s] for s in SCEN][::-1])
    axa.tick_params(axis="y", length=0)
    axa.set_title("Data-age deadlines\ncut stale decisions")
    for sc in SCEN:
        y = ys[sc]
        a = EV["table"][sc]["aura"]
        s = EV["table"][sc]["aura_singletier"]
        d_energy = 100 * (a["energy_dynamic_j"]["mean"] / s["energy_dynamic_j"]["mean"] - 1)
        d_cost = 100 * (a["cost"]["mean"] / s["cost"]["mean"] - 1)
        axb.plot([d_energy, d_cost], [y, y], color="#E3E3E3", linewidth=1.2, zorder=1)
        axb.plot(d_energy, y, "o", color=ENERGY_C, markersize=5.0, zorder=3)
        axb.plot(d_cost, y, "s", color=COST_C, markersize=4.8, zorder=3)
    axb.axvline(0, color="#9A9A9A", linewidth=0.8, zorder=0)
    axb.set_xlim(-60, 220)
    axb.set_xlabel("Change vs single-tier AURA (%)")
    axb.tick_params(axis="y", length=0, labelleft=False)
    axb.set_title("The strategic tier trades\ncloud cost for energy")
    for ax in (axa, axb):
        for r in range(len(SCEN) - 1):
            ax.axhline(r + 0.5, color="#EFEFEF", linewidth=0.6, zorder=0)
        ax.set_ylim(-0.6, len(SCEN) - 0.4)
    _static_share_panel(axc, "heat_wave", "Heat wave: a 60% static\nshare matches AURA")
    _static_share_panel(axd, "monsoon_burst", "Monsoon burst: no static\nshare differs from AURA")
    axc.set_ylabel("Urgent deadlines met (%)")
    panel_letter(axa, "a", dx=-0.62, dy=1.18)
    panel_letter(axb, "b", dx=-0.07, dy=1.18)
    panel_letter(axc, "c", dx=-0.62, dy=1.18)
    panel_letter(axd, "d", dx=-0.30, dy=1.18)
    top = [
        Line2D([], [], linestyle="none", marker="o", markerfacecolor=FOCAL, markeredgecolor=FOCAL, label="AURA"),
        Line2D(
            [],
            [],
            linestyle="none",
            marker="o",
            markerfacecolor="white",
            markeredgecolor="#6E6E6E",
            label="AURA without data age",
        ),
        Line2D([], [], linestyle="none", marker="o", color=ENERGY_C, label="Dynamic energy"),
        Line2D([], [], linestyle="none", marker="s", color=COST_C, label="Cloud cost"),
    ]
    bottom = [
        Line2D([], [], color=FOCAL, linewidth=1.4, label="AURA, anticipatory (band: 95% CI)"),
        Line2D([], [], linestyle="none", marker="s", color=STATIC_C, label="Static reservation (95% CI)"),
    ]
    fig.legend(
        handles=top,
        loc="center",
        ncol=4,
        bbox_to_anchor=(0.58, 0.525),
        handletextpad=0.25,
        columnspacing=0.9,
        fontsize=7,
    )
    fig.legend(
        handles=bottom,
        loc="lower center",
        ncol=2,
        bbox_to_anchor=(0.58, -0.005),
        handletextpad=0.4,
        columnspacing=1.5,
        fontsize=7,
    )
    return fig


SWEEP_ALGS = ["aura", "mct", "edge_ward", "least_loaded"]


def fig4_scale() -> plt.Figure:
    """Urgent deadlines met, stale decisions and simulator run time as farms are added."""
    farms = [int(v) for v in SW["values"]]
    fig, axes = plt.subplots(1, 3, figsize=(FIG_W, 2.9), gridspec_kw={"wspace": 0.55})
    specs = [
        (axes[0], "urgent_deadline_success_rate", "Urgent deadlines met (%)", "Least loaded\nfalls first"),
        (axes[1], "aoi_violation_rate", "Stale decisions (%)", "AURA freshest at\nevery size"),
    ]
    for ax, metric, yl, title in specs:
        for a in SWEEP_ALGS[::-1]:
            rows = [SW["table"][v][a][metric] for v in SW["values"]]
            m = [r["mean"] for r in rows]
            lo = [r["ci_low"] for r in rows]
            hi = [r["ci_high"] for r in rows]
            ax.fill_between(farms, lo, hi, color=COLOR[a], alpha=0.15 if a == "aura" else 0.10, linewidth=0)
            ax.plot(
                farms,
                m,
                marker=MARK[a],
                color=COLOR[a],
                linewidth=1.8 if a == "aura" else 1.1,
                markersize=4.6 if a == "aura" else 3.8,
                zorder=3 if a == "aura" else 2,
            )
        ax.set_ylabel(yl)
        ax.set_title(title)
    for a in SWEEP_ALGS[::-1]:
        m = [SW["runtime_s"][v][a]["mean"] for v in SW["values"]]
        axes[2].plot(
            farms,
            m,
            marker=MARK[a],
            color=COLOR[a],
            linewidth=1.8 if a == "aura" else 1.1,
            markersize=4.6 if a == "aura" else 3.8,
            zorder=3 if a == "aura" else 2,
        )
    axes[2].set_yscale("log")
    axes[2].set_yticks([0.1, 1, 10])
    axes[2].set_yticklabels(["0.1", "1", "10"])
    axes[2].set_ylabel("Run time (s)")
    axes[2].set_title("AURA needs\n2\u201312 s per run")
    for ax, letter in zip(axes, "abc", strict=True):
        ax.set_xscale("log", base=2)
        ax.set_xticks(farms)
        ax.set_xticklabels([str(f) for f in farms])
        ax.set_xlabel("Farms")
        ax.margins(x=0.06)
        panel_letter(ax, letter, dx=-0.36 if letter == "c" else -0.45, dy=1.20)
    handles = [
        Line2D(
            [],
            [],
            marker=MARK[a],
            color=COLOR[a],
            linewidth=1.8 if a == "aura" else 1.1,
            markersize=4.6 if a == "aura" else 3.8,
            label=NAME[a],
        )
        for a in SWEEP_ALGS
    ]
    fig.legend(
        handles=handles,
        loc="lower center",
        ncol=4,
        bbox_to_anchor=(0.5, -0.02),
        fontsize=7,
        columnspacing=1.0,
        handlelength=1.8,
    )
    fig.subplots_adjust(bottom=0.30, left=0.12, right=0.985, top=0.80)
    return fig


def table_aura(path: Path) -> None:
    """Urgent deadlines met and stale decisions for all 13 algorithms, with significance marks against AURA."""
    order = [
        "aura",
        "aura_noaoi",
        "aura_noreserve",
        "aura_staticreserve",
        "aura_noreliability",
        "aura_singletier",
        "mct",
        "mct@aura",
        "edge_ward",
        "cloud_only",
        "least_loaded",
        "dqn",
        "ppo",
    ]
    label = {
        "aura": r"\textbf{AURA (proposed)}",
        "aura_noaoi": r"\quad without data age",
        "aura_noreserve": r"\quad without reservation",
        "aura_staticreserve": r"\quad static 30\% reservation",
        "aura_noreliability": r"\quad without reliability",
        "aura_singletier": r"\quad single tier",
        **{a: NAME[a] for a in ALGS if a != "aura"},
    }
    metrics = [("urgent_deadline_success_rate", True), ("aoi_violation_rate", False)]

    def mark(sc: str, a: str, m: str) -> str:
        if a == "aura":
            return ""
        for r in EV["tests"][sc][m]["rows"]:
            if r["other"] == EV["names"][a]:
                if r["outcome"] == "better":
                    return r"$^{\triangledown}$"
                if r["outcome"] == "worse":
                    return r"$^{\blacktriangle}$"
                return ""
        raise KeyError((sc, a, m))

    best = {}
    for sc in SCEN:
        for m, higher in metrics:
            vals = {a: round(cell(sc, a, m)["mean"], 2) for a in order}
            target = max(vals.values()) if higher else min(vals.values())
            best[(sc, m)] = {a for a, v in vals.items() if v == target}
    short = {
        "normal": "Normal",
        "monsoon_burst": "Monsoon",
        "heat_wave": "Heat wave",
        "cloud_disconnection": "Cloud outage",
        "fog_failure": "Fog failure",
    }
    lines = [r"\begin{tabular}{@{}l" + "rr" * len(SCEN) + "@{}}", r"\toprule"]
    lines.append(" & " + " & ".join(rf"\multicolumn{{2}}{{c}}{{{short[s]}}}" for s in SCEN) + r" \\")
    lines.append("".join(rf"\cmidrule(lr){{{2 + 2 * i}-{3 + 2 * i}}}" for i in range(len(SCEN))))
    lines.append("Algorithm & " + " & ".join(["Urg.", "Stale"] * len(SCEN)) + r" \\")
    lines.append(r"\midrule")
    for a in order:
        cells = []
        for sc in SCEN:
            for m, _ in metrics:
                v = f"{cell(sc, a, m)['mean']:.2f}"
                if a in best[(sc, m)]:
                    v = rf"\textbf{{{v}}}"
                cells.append(v + mark(sc, a, m))
        lines.append(label[a] + " & " + " & ".join(cells) + r" \\")
        if a == "aura_singletier":
            lines.append(r"\midrule")
    lines += [r"\bottomrule", r"\end{tabular}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _half_up(value: float, fmt: str) -> str:
    """Round half away from zero (0.725 -> 0.73), as in the text, instead of binary floating-point rounding."""
    from decimal import ROUND_HALF_UP, Decimal

    places = int(fmt.split(".")[1][0])
    q = Decimal(1).scaleb(-places)
    return str(Decimal(repr(value)).quantize(q, rounding=ROUND_HALF_UP))


def table_retrieval(path: Path, result: dict) -> None:
    """Data retrieval architectures: mean over the replications for each metric."""
    archs = ["cloud_raw", "cloud_periodic", "edge_sod", "edge_drf"]
    rows = [
        ("f1", "Alert F1 score", "{:.2f}", 1),
        ("false_alarms_per_day", "False alarms per day", "{:.2f}", 1),
        ("time_to_detect_min", "Time to detect frost or heat (min)", "{:.1f}", 1),
        ("early_warning_share", r"Events with an early warning (\%)", "{:.0f}", 100),
        ("early_warning_precision", r"Early warnings that came true (\%)", "{:.0f}", 100),
        ("fault_recall", r"Stuck-sensor episodes detected (\%)", "{:.0f}", 100),
        ("urgent_aoi_min", "Data age at the scheduler (min)", "{:.2f}", 1),
        ("transmitted_share", r"Readings transmitted (\%)", "{:.0f}", 100),
        ("soil_rmse", r"Soil reconstruction RMSE (m$^3$\,m$^{-3}$)", "{:.4f}", 1),
    ]
    lines = [
        r"\begin{tabular}{@{}>{\raggedright\arraybackslash}p{6.0cm}rrrr@{}}",
        r"\toprule",
        r"Metric & \shortstack[r]{Cloud\\raw} & \shortstack[r]{Cloud duty-\\cycled} & "
        r"\shortstack[r]{Edge send-\\on-delta} & \shortstack[r]{Edge\\DRF} \\",
        r"\midrule",
    ]
    for key, name, fmt, scale in rows:
        vals = []
        for a in archs:
            mean = result["summary"][key][a]["mean"]
            vals.append("n/a" if mean is None else _half_up(mean * scale, fmt))
        lines.append(name + " & " + " & ".join(vals) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    OUT_FIG.mkdir(parents=True, exist_ok=True)
    OUT_TAB.mkdir(parents=True, exist_ok=True)
    for name, make in [
        ("fig2_scenarios", fig2_scenarios),
        ("fig3_mechanisms", fig3_mechanisms),
        ("fig4_scale", fig4_scale),
    ]:
        fig = make()
        fig.savefig(OUT_FIG / f"{name}.pdf")
        plt.close(fig)
    table_aura(OUT_TAB / "aura_results.tex")
    table_retrieval(OUT_TAB / "retrieval.tex", load("retrieval-evaluation"))
    print("figures and tables written", file=sys.stderr)


if __name__ == "__main__":
    main()
