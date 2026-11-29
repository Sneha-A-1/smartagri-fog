import {
  Area, Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { ci, heat, Notes, SERIES } from "@/components/AnalysisKit";
import { fmt, type Summary } from "@/components/SimulationResults";
import { OriginBadge } from "@/components/StatusBadge";

type Compare = { verdict: string; significant: boolean; mean_ranks: Record<string, number | null> };

export type FederatedResult = {
  kind: "federated.benchmark";
  title: string;
  data_origin: string;
  dataset: { name: string; sha256: string };
  params: {
    partition: "column" | "iid" | "dirichlet"; partition_column: string | null; alpha: number; rounds: number; local_epochs: number;
    client_fraction: number; runs: number; test_share: number; fog_nodes: number; farm_mbps: number; backhaul_mbps: number;
    edge_gflops: number; cloud_gflops: number; target_share: number; strategy_params: Record<string, Record<string, unknown>>;
  };
  data: { rows_used: number; columns: string[] };
  target: string;
  classes: string[];
  names: Record<string, string>;
  model: { kind: string; parameters: number; payload_bytes: number };
  metrics: Record<string, { label: string; higher_is_better: boolean }>;
  table: Record<string, Record<string, Summary>>;
  rounds_to_target: Record<string, { reached: number; summary: Summary | null }> | null;
  curves: Record<string, { accuracy: Summary[]; backhaul_mb: number[]; farm_mb: number[]; time_s: number[] }>;
  per_farm: Record<string, number[]>;
  partition: { farms: string[]; fog: number[]; train_rows: number[]; test_rows: number[]; class_counts: number[][] };
  tests: Record<string, Compare> | null;
  notes: string[];
  runtime_s: number;
};

const tooltipStyle = { background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 };
const axis = { tick: { fill: "var(--ink-3)", fontSize: 11 }, stroke: "var(--line)" };

function named(text: string, names: Record<string, string>): string {
  return Object.keys(names).sort((a, b) => b.length - a.length).reduce((t, k) => t.split(k).join(names[k]), text);
}

function AccuracyChart({ r }: { r: FederatedResult }) {
  const strategies = Object.keys(r.names);
  const data = Array.from({ length: r.params.rounds }, (_, i) => {
    const row: Record<string, number | [number, number] | null> = { round: i + 1 };
    for (const s of strategies) {
      const c = r.curves[s].accuracy[i];
      row[s] = c.mean;
      row[`${s}__band`] = c.ci_low !== null && c.ci_high !== null ? [c.ci_low, c.ci_high] : null;
    }
    return row;
  });
  return (
    <div>
      <h3 className="text-sm font-medium">Accuracy per round</h3>
      <p className="text-xs text-ink-3">On the common test set; bands are 95% CIs over {r.params.runs} runs.</p>
      <div className="mt-2 h-72">
        <ResponsiveContainer>
          <ComposedChart data={data} margin={{ top: 8, right: 16, bottom: 22, left: 4 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" vertical={false} />
            <XAxis dataKey="round" {...axis} label={{ value: "Round", position: "insideBottom", offset: -12, fill: "var(--ink-3)", fontSize: 11 }} />
            <YAxis {...axis} width={44} domain={["auto", "auto"]} tickFormatter={(v: number) => fmt(v)} />
            <Tooltip contentStyle={tooltipStyle} labelFormatter={(k) => `Round ${k}`}
              formatter={(v, k) => (String(k).endsWith("__band") ? ([null, null] as unknown as [string, string]) : [fmt(Number(v)), r.names[String(k)] ?? String(k)])} />
            <Legend itemSorter={null} wrapperStyle={{ fontSize: 12, paddingTop: 16 }} formatter={(k: string) => <span className="text-ink-2">{r.names[k] ?? k}</span>} />
            {strategies.map((s, i) => <Area key={`${s}b`} dataKey={`${s}__band`} stroke="none" fill={SERIES[i]} fillOpacity={0.1} isAnimationActive={false} legendType="none" activeDot={false} />)}
            {strategies.map((s, i) => <Line key={s} dataKey={s} stroke={SERIES[i]} strokeWidth={2} dot={false} isAnimationActive={false} strokeDasharray={s === "centralised" || s === "local" ? "5 4" : undefined} />)}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function TrafficChart({ r }: { r: FederatedResult }) {
  const strategies = Object.keys(r.names).filter((s) => r.curves[s].backhaul_mb.at(-1)! > 0);
  const data = Array.from({ length: r.params.rounds }, (_, i) => {
    const row: Record<string, number> = { round: i + 1 };
    for (const s of strategies) row[s] = r.curves[s].backhaul_mb[i];
    return row;
  });
  if (!strategies.length) return null;
  return (
    <div>
      <h3 className="text-sm font-medium">Fog-to-cloud traffic</h3>
      <p className="text-xs text-ink-3">Cumulative megabytes over the shared backhaul (mean over runs). Centralised training uploads the raw rows once.</p>
      <div className="mt-2 h-72">
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 8, right: 16, bottom: 22, left: 4 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" vertical={false} />
            <XAxis dataKey="round" {...axis} label={{ value: "Round", position: "insideBottom", offset: -12, fill: "var(--ink-3)", fontSize: 11 }} />
            <YAxis {...axis} width={52} tickFormatter={(v: number) => fmt(v)} />
            <Tooltip contentStyle={tooltipStyle} labelFormatter={(k) => `Round ${k}`} formatter={(v, k) => [`${fmt(Number(v))} MB`, r.names[String(k)] ?? String(k)]} />
            <Legend itemSorter={null} wrapperStyle={{ fontSize: 12, paddingTop: 16 }} formatter={(k: string) => <span className="text-ink-2">{r.names[k] ?? k}</span>} />
            {strategies.map((s) => {
              const i = Object.keys(r.names).indexOf(s);
              return <Line key={s} dataKey={s} stroke={SERIES[i]} strokeWidth={2} dot={false} isAnimationActive={false} type="stepAfter" />;
            })}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function PartitionChart({ r }: { r: FederatedResult }) {
  const p = r.partition;
  const classes = r.classes;
  const data = p.farms.map((f, j) => {
    const row: Record<string, number | string> = { farm: f };
    classes.forEach((c, k) => { row[c] = p.class_counts[j][k]; });
    return row;
  });
  return (
    <div>
      <h3 className="text-sm font-medium">Rows per farm and class (first run)</h3>
      <p className="text-xs text-ink-3">Uneven colours mean non-IID farms: each farm sees mostly a few classes.</p>
      <div className="mt-2 h-72">
        <ResponsiveContainer>
          <BarChart data={data} margin={{ top: 8, right: 16, bottom: 22, left: 4 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" vertical={false} />
            <XAxis dataKey="farm" {...axis} interval={0} tick={{ fill: "var(--ink-3)", fontSize: 10 }} />
            <YAxis {...axis} width={40} />
            <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "var(--surface-2)" }} />
            <Legend itemSorter={null} wrapperStyle={{ fontSize: 12, paddingTop: 12 }} />
            {classes.slice(0, 8).map((c, k) => <Bar key={c} dataKey={c} stackId="a" fill={SERIES[k % SERIES.length]} stroke="var(--surface)" strokeWidth={1} isAnimationActive={false} />)}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function FederatedView({ result: r }: { result: FederatedResult }) {
  const strategies = Object.keys(r.names);
  const farmValues = strategies.flatMap((s) => r.per_farm[s]).filter((v) => Number.isFinite(v));
  const lo = Math.min(...farmValues), hi = Math.max(...farmValues);
  const shade = (v: number) => heat(hi > lo ? (v - lo) / (hi - lo) : 0.5);
  const p = r.params;
  const how = p.partition === "column" ? `one farm per value of “${p.partition_column}”` : p.partition === "iid" ? "rows dealt out at random (IID)" : `non-IID: class shares drawn from Dirichlet(α = ${p.alpha})`;
  const cols: [string, string, number][] = [
    ["accuracy", "Accuracy", 3], ["f1", "Macro F1", 3], ["worst_farm", "Worst farm", 3], ["farm_mb", "Farm-fog MB", 3], ["backhaul_mb", "Fog-cloud MB", 3], ["time_s", "Time (s), estimated", 2],
  ];
  return (
    <div className="space-y-10">
      <section>
        <h2 className="text-lg font-semibold">Federated learning: predicting {r.target}</h2>
        <p className="mt-2 flex max-w-3xl flex-wrap items-center gap-2 text-sm text-ink-2">
          <OriginBadge origin={r.data_origin} /> {r.dataset.name}: {r.data.rows_used.toLocaleString()} rows split across {r.partition.farms.length} farms, {how}.
        </p>
        <p className="mt-2 max-w-3xl text-sm text-ink-2">
          {r.model.kind === "logistic" ? "Softmax regression" : "A small MLP"} with {r.model.parameters.toLocaleString()} parameters ({r.model.payload_bytes.toLocaleString()} bytes per transfer);
          {" "}{p.rounds} rounds of {p.local_epochs} local epochs with {Math.round(100 * p.client_fraction)}% of farms per round; {p.runs} seeded runs, each with the same split,
          starting weights, schedule and shuffles for every strategy.
        </p>
        {r.tests && Object.entries(r.tests).map(([m, t]) => (
          <p key={m} className="mt-1 max-w-3xl text-sm text-ink-2">{r.metrics[m].label}: {named(t.verdict, r.names)}</p>
        ))}
      </section>
      <Notes notes={r.notes} />

      <section>
        <h3 className="font-semibold">Strategies</h3>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-ink-3">
              <tr className="border-b border-line">
                <th className="py-1.5 pr-4 font-normal">Strategy</th>
                {cols.map(([k, l]) => <th key={k} className="py-1.5 pr-4 font-normal">{l}</th>)}
                {r.rounds_to_target && <th className="py-1.5 pr-4 font-normal">Rounds to {Math.round(100 * p.target_share)}% of centralised</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-line tabular-nums [&_td]:whitespace-nowrap">
              {strategies.map((s) => {
                const rt = r.rounds_to_target?.[s];
                return (
                  <tr key={s}>
                    <td className="py-1.5 pr-4">{r.names[s]}</td>
                    {cols.map(([k, , d]) => <td key={k} className="py-1.5 pr-4">{ci(r.table[s][k], d)}</td>)}
                    {r.rounds_to_target && <td className="py-1.5 pr-4">{rt && rt.summary ? `${ci(rt.summary, 1)} (${rt.reached}/${p.runs} runs)` : "never"}</td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="mt-2 max-w-3xl text-xs text-ink-3">
          Mean ± 95% CI over runs. Traffic is exact. Times are estimates from the assumed speeds: farm devices {p.edge_gflops} GFLOP/s, cloud {p.cloud_gflops} GFLOP/s,
          farm links {p.farm_mbps} Mbit/s, shared backhaul {p.backhaul_mbps} Mbit/s. "Worst farm" is the lowest accuracy on one farm's own test rows (for local training,
          that farm's own model).
        </p>
      </section>

      <section className="grid gap-10 2xl:grid-cols-2">
        <AccuracyChart r={r} />
        <TrafficChart r={r} />
      </section>

      <section className="grid gap-10 2xl:grid-cols-2">
        <PartitionChart r={r} />
        <div>
          <h3 className="text-sm font-medium">Accuracy on each farm's own test rows</h3>
          <p className="text-xs text-ink-3">{p.partition === "column" ? "Mean over runs." : "First run (farms change between runs)."} Darker is more accurate (shading spans the lowest to the highest value in the table).</p>
          <div className="mt-2 max-h-80 overflow-auto">
            <table className="text-xs">
              <thead className="sticky top-0 bg-bg text-left text-ink-3">
                <tr><th className="py-1 pr-3 font-normal">Farm</th><th className="py-1 pr-3 font-normal">Rows</th><th className="py-1 pr-3 font-normal">Fog</th>
                  {strategies.map((s) => <th key={s} className="px-1.5 py-1 font-normal">{r.names[s].replace(/ \(.*\)/, "")}</th>)}</tr>
              </thead>
              <tbody>
                {r.partition.farms.map((f, j) => (
                  <tr key={f}>
                    <td className="py-1 pr-3">{f}</td>
                    <td className="py-1 pr-3 tabular-nums">{r.partition.train_rows[j] + r.partition.test_rows[j]}</td>
                    <td className="py-1 pr-3 tabular-nums">{r.partition.fog[j] + 1}</td>
                    {strategies.map((s) => <td key={s} className="min-w-14 px-1.5 py-1 text-center tabular-nums" style={shade(r.per_farm[s][j])}>{r.per_farm[s][j]?.toFixed(2)}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>
      <p className="text-xs text-ink-3">The whole comparison took {fmt(r.runtime_s)} s.</p>
    </div>
  );
}
