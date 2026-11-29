import { useState } from "react";
import {
  Area, Bar, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { ci, DataLine, diverging, DotWhisker, GroupScatter, heat, Notes, type Point, SERIES } from "@/components/AnalysisKit";
import { fmt, type Summary } from "@/components/SimulationResults";
import { cn } from "@/lib/cn";

type Base = {
  title: string;
  data_origin: string;
  dataset: { id: string | null; name: string; sha256: string; origin: string };
  data: { rows_used: number; rows_total: number; columns: string[]; excluded: Record<string, string> };
  notes: string[];
  runtime_s: number;
};

type Compare = { verdict: string; significant: boolean; mean_ranks: Record<string, number | null>; n: number };

const tooltipStyle = { background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 };
const axis = { tick: { fill: "var(--ink-3)", fontSize: 11 }, stroke: "var(--line)" };

function named(text: string, names: Record<string, string>): string {
  return Object.keys(names).sort((a, b) => b.length - a.length).reduce((t, k) => t.split(k).join(names[k]), text);
}

// --- data quality and PCA --------------------------------------------------------------------------------

export type ReductionResult = Base & {
  kind: "processing.reduction";
  params: { scaling: string; color_by: string | null };
  quality: { name: string; type: string; missing: number; mean?: number | null; std?: number | null; min?: number | null; max?: number | null; distinct?: number; top?: string | null }[];
  correlation: { columns: string[]; r: (number | null)[][] } | null;
  inputs: string[];
  explained: number[];
  cumulative: number[];
  components_needed: Record<string, number>;
  loadings: { component: number; explained: number; top: { input: string; loading: number }[] }[];
  points: { xy: [number, number][]; rows: number[]; color: { column: string; values: (string | null)[] } | null };
};

export function ReductionView({ result: r }: { result: ReductionResult }) {
  const n = Math.min(12, r.explained.length);
  const bars = r.explained.slice(0, n).map((e, i) => ({ pc: `PC${i + 1}`, share: e, cumulative: r.cumulative[i] }));
  const color = r.points.color;
  const points: Point[] = r.points.xy.map(([x, y], i) => ({ x, y, row: r.points.rows[i], group: color ? (color.values[i] ?? "missing") : "rows" }));
  const total = r.data.rows_used;
  return (
    <div className="space-y-10">
      <section>
        <h2 className="text-lg font-semibold">Data quality and principal components</h2>
        <DataLine r={r} />
        <p className="mt-2 max-w-3xl text-sm text-ink-2">
          After filling missing values, encoding categories and {r.params.scaling === "none" ? "no scaling" : `${r.params.scaling} scaling`}, the data has {r.inputs.length} model
          inputs. The first component explains {fmt(100 * r.explained[0])}% of the variance; {r.components_needed["80"]}, {r.components_needed["90"]} and{" "}
          {r.components_needed["95"]} components keep 80%, 90% and 95%.
        </p>
      </section>
      <Notes notes={r.notes} />

      <section>
        <h3 className="font-semibold">Columns</h3>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-ink-3">
              <tr className="border-b border-line">
                {["Column", "Type", "Missing", "Mean", "SD", "Min", "Max"].map((h) => <th key={h} className="py-1.5 pr-4 font-normal">{h}</th>)}
              </tr>
            </thead>
            <tbody className="divide-y divide-line tabular-nums [&_td]:whitespace-nowrap">
              {r.quality.map((c) => (
                <tr key={c.name}>
                  <td className="py-1.5 pr-4">{c.name}</td>
                  <td className="py-1.5 pr-4 text-ink-2">{c.type === "number" ? "number" : `category (${c.distinct} values, most often ${c.top ?? "–"})`}</td>
                  <td className={cn("py-1.5 pr-4", c.missing > 0 && "text-[var(--st-simulated)]")}>{c.missing} {c.missing > 0 && <span className="text-xs text-ink-3">({((100 * c.missing) / total).toFixed(1)}%)</span>}</td>
                  {c.type === "number" ? [c.mean, c.std, c.min, c.max].map((v, i) => <td key={i} className="py-1.5 pr-4">{fmt(v)}</td>) : <td colSpan={4} />}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="grid gap-10 2xl:grid-cols-2">
        <div>
          <h3 className="text-sm font-medium">Explained variance</h3>
          <p className="text-xs text-ink-3">Bars: share per component. Line: cumulative share.</p>
          <div className="mt-2 h-64">
            <ResponsiveContainer>
              <ComposedChart data={bars} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
                <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" vertical={false} />
                <XAxis dataKey="pc" {...axis} />
                <YAxis {...axis} width={44} domain={[0, 1]} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} />
                <Tooltip contentStyle={tooltipStyle} formatter={(v, k) => [`${fmt(100 * Number(v))}%`, k === "share" ? "Share" : "Cumulative"]} />
                <Bar dataKey="share" fill="var(--series-1)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                <Line dataKey="cumulative" stroke="var(--series-2)" strokeWidth={2} dot={{ r: 3 }} isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div>
          <h3 className="text-sm font-medium">Rows on the first two components{color ? `, coloured by ${color.column}` : ""}</h3>
          <p className="text-xs text-ink-3">{points.length.toLocaleString()} rows{points.length < total ? " (seeded sample)" : ""}. Rows close together have similar inputs.</p>
          <GroupScatter points={points} xLabel={`PC1 (${fmt(100 * r.explained[0])}%)`} yLabel={`PC2 (${fmt(100 * (r.explained[1] ?? 0))}%)`} height={300} />
        </div>
      </section>

      <section>
        <h3 className="font-semibold">What each component is made of</h3>
        <p className="mt-1 text-sm text-ink-2">Inputs with the largest loadings; inputs with the same sign move together along the component.</p>
        <div className="mt-3 grid gap-6 md:grid-cols-3">
          {r.loadings.map((l) => (
            <table key={l.component} className="text-sm">
              <caption className="pb-1 text-left text-xs text-ink-3">PC{l.component} ({fmt(100 * l.explained)}%)</caption>
              <tbody className="divide-y divide-line tabular-nums [&_td]:whitespace-nowrap">
                {l.top.slice(0, 6).map((t) => (
                  <tr key={t.input}><td className="py-1 pr-3">{t.input}</td><td className="py-1 text-right" style={{ color: t.loading < 0 ? "var(--series-2)" : "var(--series-1)" }}>{t.loading.toFixed(2)}</td></tr>
                ))}
              </tbody>
            </table>
          ))}
        </div>
      </section>

      {r.correlation && (
        <section>
          <h3 className="font-semibold">Correlations between number columns</h3>
          <p className="mt-1 text-sm text-ink-2">Pearson r on rows where both values are present. Blue: rise together; orange: one rises as the other falls.</p>
          <div className="mt-3 overflow-x-auto">
            <table className="text-xs">
              <thead><tr><th />{r.correlation.columns.map((c) => <th key={c} className="whitespace-nowrap px-1.5 py-1 align-bottom font-normal text-ink-3">{c}</th>)}</tr></thead>
              <tbody>
                {r.correlation.columns.map((c, i) => (
                  <tr key={c}>
                    <td className="py-1 pr-2 text-ink-2">{c}</td>
                    {r.correlation!.r[i].map((v, j) => <td key={j} className="min-w-10 px-1.5 py-1 text-center tabular-nums" style={diverging(v)}>{v === null ? "–" : v.toFixed(2)}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

// --- clustering --------------------------------------------------------------------------------------------

type Setting = { algorithm: string; k: number | null; label: string; summary: Record<string, Summary>; stability: Summary; extra: Record<string, number> };

export type ClusteringResult = Base & {
  kind: "processing.clustering";
  params: { compare_with: string | null };
  names: Record<string, string>;
  metrics: Record<string, { label: string; higher_is_better: boolean }>;
  runs: number;
  subsample: number;
  rows_clustered: number;
  settings: Setting[];
  best: Record<string, { k: number | null; label: string }>;
  overall: string;
  tests: Record<string, Compare> | null;
  points: { xy: [number, number][]; explained: number[]; rows: number[] };
  final: Record<string, { k: number | null; labels: number[]; profiles: { cluster: number; size: number; means: Record<string, number | null>; top: Record<string, string | null> }[] }>;
};

function SilhouetteChart({ r }: { r: ClusteringResult }) {
  const algs = Object.keys(r.names).filter((a) => r.settings.some((s) => s.algorithm === a && s.k !== null));
  const ks = [...new Set(r.settings.filter((s) => s.k !== null).map((s) => s.k as number))].sort((a, b) => a - b);
  const data = ks.map((k) => {
    const row: Record<string, number | [number, number] | null> = { k };
    for (const a of algs) {
      const s = r.settings.find((x) => x.algorithm === a && x.k === k)?.summary.silhouette;
      row[a] = s?.mean ?? null;
      row[`${a}__band`] = s && s.ci_low !== null && s.ci_high !== null ? [s.ci_low, s.ci_high] : null;
    }
    return row;
  });
  if (!algs.length) return null;
  return (
    <div>
      <h3 className="text-sm font-medium">Silhouette against the number of clusters</h3>
      <p className="text-xs text-ink-3">Higher is better (more compact, better separated groups). Bands: 95% CI over {r.runs} subsamples.</p>
      <div className="mt-2 h-64">
        <ResponsiveContainer>
          <ComposedChart data={data} margin={{ top: 8, right: 16, bottom: 22, left: 4 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" vertical={false} />
            <XAxis dataKey="k" {...axis} label={{ value: "Number of clusters k", position: "insideBottom", offset: -12, fill: "var(--ink-3)", fontSize: 11 }} />
            <YAxis {...axis} width={48} domain={["auto", "auto"]} tickFormatter={(v: number) => fmt(v)} />
            <Tooltip contentStyle={tooltipStyle} labelFormatter={(k) => `k = ${k}`}
              formatter={(v, k) => String(k).endsWith("__band") ? [null, null] as unknown as [string, string] : [fmt(Number(v)), r.names[String(k)] ?? String(k)]} />
            <Legend wrapperStyle={{ fontSize: 12, paddingTop: 16 }} formatter={(k: string) => <span className="text-ink-2">{r.names[k] ?? k}</span>} />
            {algs.map((a, i) => <Area key={`${a}b`} dataKey={`${a}__band`} stroke="none" fill={SERIES[i]} fillOpacity={0.12} isAnimationActive={false} legendType="none" activeDot={false} />)}
            {algs.map((a, i) => <Line key={a} dataKey={a} stroke={SERIES[i]} strokeWidth={a === r.overall ? 2.5 : 1.75} dot={{ r: 3 }} isAnimationActive={false} connectNulls />)}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function ClusteringView({ result: r }: { result: ClusteringResult }) {
  const [alg, setAlg] = useState(r.overall);
  const labelled = !!r.params.compare_with;
  const final = r.final[alg];
  const points: Point[] = r.points.xy.map(([x, y], i) => ({ x, y, row: r.points.rows[i], group: final.labels[i] < 0 ? "noise" : `cluster ${final.labels[i]}` }));
  const order = [...new Set(points.map((p) => p.group))].sort((a, b) => (a === "noise" ? 1 : b === "noise" ? -1 : a.localeCompare(b, undefined, { numeric: true })));
  const numCols = final.profiles.length ? Object.keys(final.profiles[0].means) : [];
  const catCols = final.profiles.length ? Object.keys(final.profiles[0].top) : [];
  return (
    <div className="space-y-10">
      <section>
        <h2 className="text-lg font-semibold">Clustering comparison</h2>
        <DataLine r={r} />
        <p className="mt-2 max-w-3xl text-sm text-ink-2">
          Each setting ran on the same {r.runs} seeded subsamples of {Math.round(100 * r.subsample)}% of {r.rows_clustered.toLocaleString()} rows. Stability is how
          similar the clusters are between subsamples (adjusted Rand index, 1 = identical). Best by mean silhouette:{" "}
          {Object.values(r.best).map((b) => b.label).join("; ")}.
        </p>
        {r.tests?.silhouette && <p className="mt-2 max-w-3xl text-sm text-ink-2">Silhouette at each algorithm's best setting: {named(r.tests.silhouette.verdict, r.names)}</p>}
      </section>
      <Notes notes={r.notes} />

      <section>
        <h3 className="font-semibold">All settings</h3>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-ink-3">
              <tr className="border-b border-line">
                {["Setting", "Silhouette ↑", "Davies-Bouldin ↓", "Clusters", "Noise", "Stability ↑", ...(labelled ? [`vs ${r.params.compare_with} (ARI) ↑`] : [])].map((h) => <th key={h} className="py-1.5 pr-4 font-normal">{h}</th>)}
              </tr>
            </thead>
            <tbody className="divide-y divide-line tabular-nums [&_td]:whitespace-nowrap">
              {r.settings.map((s) => {
                const isBest = r.best[s.algorithm]?.label === s.label;
                return (
                  <tr key={s.label} className={cn(isBest && "bg-accent-soft/50")}>
                    <td className="py-1.5 pr-4">{s.label}{isBest && <span className="ml-1.5 text-[11px] text-ink-3">best</span>}</td>
                    <td className="py-1.5 pr-4">{ci(s.summary.silhouette, 3)}</td>
                    <td className="py-1.5 pr-4">{ci(s.summary.davies_bouldin, 2)}</td>
                    <td className="py-1.5 pr-4">{ci(s.summary.clusters, 1)}</td>
                    <td className="py-1.5 pr-4">{s.summary.noise_share.mean ? `${(100 * (s.summary.noise_share.mean ?? 0)).toFixed(1)}%` : "–"}</td>
                    <td className="py-1.5 pr-4">{ci(s.stability, 2)}</td>
                    {labelled && <td className="py-1.5 pr-4">{ci(s.summary.ari, 2)}</td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="grid gap-10 2xl:grid-cols-2">
        <SilhouetteChart r={r} />
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-medium">Clusters on the first two principal components</h3>
            <select value={alg} onChange={(e) => setAlg(e.target.value)} className="rounded-md border border-line bg-surface px-2 py-0.5 text-xs" aria-label="Algorithm">
              {Object.keys(r.final).map((a) => <option key={a} value={a}>{r.best[a].label}</option>)}
            </select>
          </div>
          <GroupScatter points={points} order={order} xLabel={`PC1 (${fmt(100 * r.points.explained[0])}%)`} yLabel={`PC2 (${fmt(100 * r.points.explained[1])}%)`} height={300} />
        </div>
      </section>

      <section>
        <h3 className="font-semibold">Cluster profiles: {r.best[alg].label}</h3>
        <p className="mt-1 max-w-3xl text-sm text-ink-2">Average of each column per cluster, on all clustered rows. This is where clusters become useful, for example as candidate management zones; whether they are agronomically meaningful needs field knowledge.</p>
        <div className="mt-3 overflow-x-auto">
          <table className="text-sm">
            <thead className="text-left text-ink-3">
              <tr className="border-b border-line">
                <th className="py-1.5 pr-4 font-normal">Cluster</th><th className="py-1.5 pr-4 font-normal">Rows</th>
                {numCols.map((c) => <th key={c} className="py-1.5 pr-4 font-normal">{c}</th>)}
                {catCols.map((c) => <th key={c} className="py-1.5 pr-4 font-normal">{c} (most often)</th>)}
              </tr>
            </thead>
            <tbody className="divide-y divide-line tabular-nums [&_td]:whitespace-nowrap">
              {final.profiles.map((p) => (
                <tr key={p.cluster}>
                  <td className="py-1.5 pr-4">{p.cluster < 0 ? "noise" : p.cluster}</td>
                  <td className="py-1.5 pr-4">{p.size}</td>
                  {numCols.map((c) => <td key={c} className="py-1.5 pr-4">{fmt(p.means[c])}</td>)}
                  {catCols.map((c) => <td key={c} className="py-1.5 pr-4">{p.top[c] ?? "–"}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

// --- anomaly detection -------------------------------------------------------------------------------------

export type AnomalyResult = Base & {
  kind: "processing.anomaly";
  params: { contamination: number | null; label_column: string | null };
  names: Record<string, string>;
  metrics: Record<string, { label: string; higher_is_better: boolean }>;
  runs: number;
  subsample: number;
  labelled: boolean;
  known_anomalies: number | null;
  table: Record<string, Record<string, Summary>>;
  tests: Record<string, Compare> | null;
  full: Record<string, { flagged: number; roc_auc?: number; f1?: number }>;
  agreement: number[][];
  consensus: Record<string, number>;
  top: { row: number; score: number; flagged_by: string[]; values: Record<string, unknown>; label: number | null }[];
  points: { xy: [number, number][]; explained: number[]; rows: number[]; votes: number[]; label: number[] | null };
};

export function AnomalyView({ result: r }: { result: AnomalyResult }) {
  const dets = Object.keys(r.names);
  const metrics = Object.keys(r.metrics);
  const main = r.labelled ? "roc_auc" : "stability";
  const points: Point[] = r.points.xy.map(([x, y], i) => ({
    x, y, row: r.points.rows[i],
    group: r.points.votes[i] === 0 ? "not flagged" : r.points.votes[i] === dets.length ? "flagged by all" : `flagged by ${r.points.votes[i]}`,
  }));
  const order = ["not flagged", ...Array.from({ length: dets.length - 1 }, (_, i) => `flagged by ${i + 1}`), "flagged by all"];
  const colors: Record<string, string> = Object.fromEntries(order.map((g, i) => [g, i === 0 ? "var(--line)" : `color-mix(in oklab, var(--danger) ${Math.round(35 + (65 * i) / dets.length)}%, var(--surface))`]));
  const cols = r.top.length ? Object.keys(r.top[0].values) : [];
  return (
    <div className="space-y-10">
      <section>
        <h2 className="text-lg font-semibold">Anomaly detection comparison</h2>
        <DataLine r={r} />
        <p className="mt-2 max-w-3xl text-sm text-ink-2">
          {dets.length} detectors, each flagging {r.params.contamination ? `${fmt(100 * r.params.contamination)}% of rows` : "rows by its own rule"}, on the same {r.runs} seeded
          subsamples of {Math.round(100 * r.subsample)}% of the rows.{" "}
          {r.labelled ? `${r.known_anomalies} rows are marked as known anomalies in “${r.params.label_column}”, so the detectors are scored against them.` : "No column marks known anomalies, so the detectors are compared by stability and agreement only."}
        </p>
        {r.tests && Object.entries(r.tests).map(([m, t]) => (
          <p key={m} className="mt-1 max-w-3xl text-sm text-ink-2">{r.metrics[m].label}: {named(t.verdict, r.names)}</p>
        ))}
      </section>
      <Notes notes={r.notes} />

      <section>
        <h3 className="font-semibold">Detectors</h3>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-ink-3">
              <tr className="border-b border-line">
                <th className="py-1.5 pr-4 font-normal">Detector</th>
                {metrics.map((m) => <th key={m} className="py-1.5 pr-4 font-normal">{r.metrics[m].label}</th>)}
              </tr>
            </thead>
            <tbody className="divide-y divide-line tabular-nums [&_td]:whitespace-nowrap">
              {dets.map((d) => (
                <tr key={d}>
                  <td className="py-1.5 pr-4">{r.names[d]}</td>
                  {metrics.map((m) => <td key={m} className="py-1.5 pr-4">{ci(r.table[d][m], m === "flagged_share" ? 3 : 2)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-xs text-ink-3">Mean ± 95% CI over the subsamples. Stability: Jaccard index of the flagged rows between subsamples (1 = same rows flagged).</p>
      </section>

      <section className="grid gap-10 2xl:grid-cols-2">
        <div>
          <h3 className="text-sm font-medium">{r.metrics[main].label} per detector</h3>
          <div className="mt-3"><DotWhisker rows={dets.map((d) => ({ name: r.names[d], s: r.table[d][main] }))} label={`${r.metrics[main].label} over ${r.runs} subsamples`} /></div>
        </div>
        <div>
          <h3 className="text-sm font-medium">Agreement between detectors (all rows)</h3>
          <p className="text-xs text-ink-3">Jaccard index of the flagged rows: 1 means they flag exactly the same rows.</p>
          <table className="mt-2 text-xs">
            <thead><tr><th />{dets.map((d) => <th key={d} className="px-2 py-1 font-normal text-ink-3">{r.names[d]}</th>)}</tr></thead>
            <tbody>
              {dets.map((a, i) => (
                <tr key={a}>
                  <td className="py-1 pr-2 text-ink-2">{r.names[a]}</td>
                  {r.agreement[i].map((v, j) => <td key={j} className="min-w-14 px-2 py-1 text-center tabular-nums" style={heat(v)}>{v.toFixed(2)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section>
        <h3 className="text-sm font-medium">Rows on the first two principal components</h3>
        <p className="text-xs text-ink-3">Coloured by how many detectors flag them.</p>
        <GroupScatter points={points} colors={colors} order={order.filter((g) => points.some((p) => p.group === g))} xLabel={`PC1 (${fmt(100 * r.points.explained[0])}%)`} yLabel={`PC2 (${fmt(100 * r.points.explained[1])}%)`} height={320} />
      </section>

      <section>
        <h3 className="font-semibold">Most anomalous rows</h3>
        <p className="mt-1 text-sm text-ink-2">Ranked by the detectors' average rank (1 = most anomalous). Row numbers count data rows from 1, as in the dataset preview.</p>
        <div className="mt-3 max-h-[28rem] overflow-auto">
          <table className="text-sm">
            <thead className="sticky top-0 bg-bg text-left text-ink-3">
              <tr className="border-b border-line">
                <th className="py-1.5 pr-4 font-normal">Row</th><th className="py-1.5 pr-4 font-normal">Score</th><th className="py-1.5 pr-4 font-normal">Flagged by</th>
                {r.labelled && <th className="py-1.5 pr-4 font-normal">Known anomaly</th>}
                {cols.map((c) => <th key={c} className="py-1.5 pr-4 font-normal">{c}</th>)}
              </tr>
            </thead>
            <tbody className="divide-y divide-line tabular-nums [&_td]:whitespace-nowrap">
              {r.top.map((t) => (
                <tr key={t.row}>
                  <td className="py-1.5 pr-4">{t.row}</td>
                  <td className="py-1.5 pr-4">{t.score.toFixed(3)}</td>
                  <td className="py-1.5 pr-4 text-xs">{t.flagged_by.length === dets.length ? "all" : t.flagged_by.map((d) => r.names[d]).join(", ") || "none"}</td>
                  {r.labelled && <td className="py-1.5 pr-4">{t.label === 1 ? "yes" : t.label === 0 ? "no" : "–"}</td>}
                  {cols.map((c) => <td key={c} className="py-1.5 pr-4">{t.values[c] === null || t.values[c] === undefined || t.values[c] === "" ? "–" : String(t.values[c])}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
