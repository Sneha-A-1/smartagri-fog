/** Explanations: contribution bars for one prediction, and the global summary of a model. */
import { useState } from "react";
import {
  CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis,
} from "recharts";
import { Notes, SERIES } from "@/components/AnalysisKit";
import { fmt } from "@/components/SimulationResults";
import { OriginBadge } from "@/components/StatusBadge";

export type Contribution = { label: string; value?: unknown; contribution: number };

const POS = "var(--series-1)";
const NEG = "var(--series-2)";

/** Base value, then one bar per input (pushes up in blue, down in orange), then the prediction. */
export function ContributionBars({ base, value, items, max = 8, format = fmt, unit = "" }: {
  base: number; value: number; items: Contribution[]; max?: number; format?: (v: number) => string; unit?: string;
}) {
  const shown = items.slice(0, max);
  const rest = items.slice(max);
  const restSum = rest.reduce((a, c) => a + c.contribution, 0);
  const rows = [...shown, ...(rest.length ? [{ label: `${rest.length} other inputs`, contribution: restSum }] : [])];
  const scale = Math.max(...rows.map((r) => Math.abs(r.contribution)), 1e-9);
  return (
    <div className="space-y-1.5 text-sm">
      <div className="grid grid-cols-[minmax(8rem,14rem)_1fr_5rem] items-center gap-3 text-xs text-ink-3">
        <span>Average prediction</span><span /><span className="text-right tabular-nums">{format(base)}{unit}</span>
      </div>
      {rows.map((r) => (
        <div key={r.label} className="grid grid-cols-[minmax(8rem,14rem)_1fr_5rem] items-center gap-3">
          <span className="truncate" title={r.label}>
            {r.label}
            {"value" in r && (r.value === undefined || r.value === null
              ? <span className="text-ink-3"> (missing)</span>
              : <span className="text-ink-3"> = {typeof r.value === "number" ? fmt(r.value) : String(r.value)}</span>)}
          </span>
          <span className="relative h-4">
            <span className="absolute inset-y-0 left-1/2 w-px bg-line" />
            <span className="absolute inset-y-0.5 rounded-sm" style={{
              background: r.contribution >= 0 ? POS : NEG,
              left: r.contribution >= 0 ? "50%" : `${50 - (50 * Math.abs(r.contribution)) / scale}%`,
              width: `${(50 * Math.abs(r.contribution)) / scale}%`,
            }} />
          </span>
          <span className="text-right tabular-nums" style={{ color: r.contribution >= 0 ? POS : NEG }}>{r.contribution >= 0 ? "+" : "−"}{format(Math.abs(r.contribution))}{unit}</span>
        </div>
      ))}
      <div className="grid grid-cols-[minmax(8rem,14rem)_1fr_5rem] items-center gap-3 border-t border-line pt-1.5 font-medium">
        <span>This prediction</span><span /><span className="text-right tabular-nums">{format(value)}{unit}</span>
      </div>
    </div>
  );
}

type Feature = { name: string; type: string; importance: number; mean_contribution: number; points: { value: unknown; scaled: number | null; contribution: number }[] };
type Pdp = { feature: string; type: string; grid: (number | string)[]; mean: number[][]; ice: number[][] };

export type XaiResult = {
  kind: "xai.global";
  title: string;
  data_origin: string;
  dataset: { name: string };
  task: "classification" | "regression";
  target: string;
  model: { key: string; estimator: string };
  classes: string[];
  explained: string;
  method: string;
  rows: number;
  background: number;
  residual: number;
  features: Feature[];
  pdp: Pdp[];
  notes: string[];
  runtime_s: number;
};

function Beeswarm({ r }: { r: XaiResult }) {
  const feats = r.features.slice(0, 10);
  const data = feats.flatMap((f, i) => f.points.map((p) => ({ x: p.contribution, y: feats.length - 1 - i + (((p.scaled ?? 0.5) - 0.5) * 0.5), s: p.scaled, v: p.value, name: f.name })));
  const colour = (s: number | null) => (s === null ? "var(--ink-3)" : `color-mix(in oklab, ${NEG} ${Math.round((1 - s) * 100)}%, ${POS})`);
  return (
    <div>
      <h3 className="text-sm font-medium">Contributions for each explained row</h3>
      <p className="text-xs text-ink-3">One dot per row and input. Colour shows the input's value: orange low, blue high (grey for categories). Right of zero pushes the prediction up.</p>
      <div style={{ height: 40 + 34 * feats.length }} className="mt-2">
        <ResponsiveContainer>
          <ScatterChart margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" horizontal={false} />
            <XAxis type="number" dataKey="x" tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)" tickFormatter={(v: number) => fmt(v)} />
            <YAxis type="number" dataKey="y" domain={[-0.6, feats.length - 0.4]} ticks={feats.map((_, i) => i)} width={150}
              tickFormatter={(v: number) => feats[feats.length - 1 - v]?.name ?? ""} tick={{ fill: "var(--ink-2)", fontSize: 12 }} stroke="var(--line)" />
            <ZAxis range={[20, 20]} />
            <Tooltip content={({ payload }) => {
              const p = payload?.[0]?.payload as { name: string; v: unknown; x: number } | undefined;
              return p ? <div className="rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs">{p.name} = {typeof p.v === "number" ? fmt(p.v) : String(p.v ?? "missing")}<br />contribution {fmt(p.x)}</div> : null;
            }} />
            <Scatter data={data} isAnimationActive={false} shape={(props: unknown) => {
              const q = props as { cx: number; cy: number; payload: { s: number | null } };
              return <circle cx={q.cx} cy={q.cy} r={3.2} fill={colour(q.payload.s)} fillOpacity={0.8} />;
            }} />
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function PdpChart({ r, pd }: { r: XaiResult; pd: Pdp }) {
  const labels = r.task === "classification" ? r.classes : [`predicted ${r.target}`];
  const [cls, setCls] = useState(0);
  const data = pd.grid.map((g, i) => {
    const row: Record<string, number | string> = { g };
    labels.forEach((_, k) => { row[`m${k}`] = pd.mean[i][k]; });
    if (cls === 0) pd.ice.slice(0, 15).forEach((curve, k) => { row[`i${k}`] = curve[i]; });
    return row;
  });
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-medium">Partial dependence on {pd.feature}</h3>
        {labels.length > 1 && (
          <select value={cls} onChange={(e) => setCls(Number(e.target.value))} className="rounded-md border border-line bg-surface px-2 py-0.5 text-xs" aria-label="Class">
            {labels.map((l, k) => <option key={l} value={k}>{l}</option>)}
          </select>
        )}
      </div>
      <p className="text-xs text-ink-3">Average {r.task === "classification" ? `probability of ${labels[cls]}` : `predicted ${r.target}`} as {pd.feature} changes{cls === 0 ? "; thin lines are single rows" : ""}.</p>
      <div className="mt-2 h-56">
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" vertical={false} />
            <XAxis dataKey="g" tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)" tickFormatter={(v) => (typeof v === "number" ? fmt(v) : String(v))} />
            <YAxis tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)" width={44} tickFormatter={(v: number) => fmt(v)} domain={["auto", "auto"]} />
            <Tooltip contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 }} formatter={(v) => fmt(Number(v))}
              itemSorter={() => 0} filterNull />
            {cls === 0 && pd.ice.slice(0, 15).map((_, k) => <Line key={`i${k}`} dataKey={`i${k}`} stroke="var(--ink-3)" strokeOpacity={0.25} strokeWidth={1} dot={false} isAnimationActive={false} legendType="none" />)}
            <Line dataKey={`m${cls}`} name="average" stroke={SERIES[0]} strokeWidth={2.5} dot={pd.type !== "number"} isAnimationActive={false} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function XaiGlobalView({ result: r }: { result: XaiResult }) {
  const top = r.features.slice(0, 12);
  const scale = Math.max(...top.map((f) => f.importance), 1e-9);
  return (
    <div className="space-y-10">
      <section>
        <h2 className="text-lg font-semibold">Why {r.model.key.replace(/_/g, " ")} predicts {r.target} the way it does</h2>
        <p className="mt-2 flex max-w-3xl flex-wrap items-center gap-2 text-sm text-ink-2">
          <OriginBadge origin={r.data_origin} /> {r.dataset.name}. Explained: {r.explained}, for {r.rows} rows against an average over {r.background} training rows.
          Shapley values, {r.method}; contributions add up to each prediction (largest gap {r.residual.toExponential(1)}).
        </p>
      </section>
      <Notes notes={r.notes} />
      <section className="grid gap-10 2xl:grid-cols-2">
        <div>
          <h3 className="text-sm font-medium">Which inputs matter</h3>
          <p className="text-xs text-ink-3">Mean absolute contribution: how far an input moves predictions, in either direction.</p>
          <div className="mt-3 space-y-1.5">
            {top.map((f) => (
              <div key={f.name} className="grid grid-cols-[10rem_1fr_4.5rem] items-center gap-3 text-sm">
                <span className="truncate" title={f.name}>{f.name}</span>
                <span className="h-3 rounded-sm bg-surface-2"><span className="block h-3 rounded-sm bg-[var(--series-1)]" style={{ width: `${(100 * f.importance) / scale}%` }} /></span>
                <span className="text-right tabular-nums text-ink-2">{fmt(f.importance)}</span>
              </div>
            ))}
          </div>
        </div>
        <Beeswarm r={r} />
      </section>
      {r.pdp.length > 0 && (
        <section className="grid gap-10 xl:grid-cols-2 2xl:grid-cols-3">
          {r.pdp.map((pd) => <PdpChart key={pd.feature} r={r} pd={pd} />)}
        </section>
      )}
      <p className="text-xs text-ink-3">The explanation took {fmt(r.runtime_s)} s.</p>
    </div>
  );
}
