import { useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Notes, SERIES } from "@/components/AnalysisKit";
import { OriginBadge } from "@/components/StatusBadge";
import { cn } from "@/lib/cn";

type Sum = { n: number; mean: number | null; std: number; ci_low: number; ci_high: number; half_width: number };
type TestRow = { other: string; p_holm: number; a12: number; significant: boolean; outcome: string };
type Row = {
  rmse: Sum; mae: Sum; skill?: Sum; rmse_by_day: number[]; fit_s: Sum; predict_ms_per_1000: Sum;
  size_bytes: number; parameters: number | null; training?: { year: number; epochs_run: number; best_epoch: number }[];
};
export type ForecastResult = {
  kind: "forecasting"; title: string; data_origin: string;
  params: { target: string; horizon: number; lookback: number; test_years: number; seed: number; group_column: string | null };
  series: { groups: string[]; target: string; inputs: string[]; windows: number; first_day: string; last_day: string; years: number[] };
  folds: { year: number; train_windows: number; validation_windows: number; test_windows: number; train_until: string }[];
  models: string[]; names: Record<string, string>; units: string[];
  table: Record<string, Row>; reference: string;
  tests: { reference: string; n: number; rows: TestRow[] };
  ranks: { mean_ranks?: Record<string, number>; omnibus?: { test: string; p_value: number } };
  example: null | {
    group: string; horizon: number; dates: string[]; actual: number[]; dates_last: string[]; actual_last: number[];
    first_day: Record<string, number[]>; last_day: Record<string, number[]>;
  };
  notes: string[];
};

const tooltipStyle = { background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 };
const p = (v: number) => (v < 0.001 ? "p < 0.001" : `p = ${v.toFixed(3)}`);
const num = (v: number | null | undefined, d = 4) => (v == null || Number.isNaN(v) ? "–" : v.toFixed(d));
const ci = (s: Sum | undefined, d = 4) => (!s || s.mean == null ? "–" : `${s.mean.toFixed(d)} ± ${s.half_width.toFixed(d)}`);
const bytes = (n: number) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : n >= 1024 ? `${Math.round(n / 1024)} kB` : `${n} B`);
/** Outcomes are stated from the reference's side; rows show them from their own side. */
const OUTCOME: Record<string, [string, string]> = {
  better: ["Significantly worse", "text-ink-2"],
  worse: ["Significantly better", "text-[var(--st-implemented)]"],
  "no significant difference": ["No significant difference", "text-ink-3"],
};

function Leaderboard({ r }: { r: ForecastResult }) {
  const order = [...r.models].sort((a, b) => (r.table[a].rmse.mean ?? 0) - (r.table[b].rmse.mean ?? 0));
  const test = Object.fromEntries(r.tests.rows.map((t) => [t.other, t]));
  const hasSkill = r.models.some((m) => r.table[m].skill);
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[56rem] text-sm">
        <thead className="text-left text-xs text-ink-3">
          <tr className="border-b border-line">
            <th className="py-2 pr-3 font-normal">Model</th>
            <th className="py-2 pr-3 font-normal">RMSE</th>
            <th className="py-2 pr-3 font-normal">MAE</th>
            {hasSkill && <th className="py-2 pr-3 font-normal">Skill vs persistence</th>}
            <th className="py-2 pr-3 font-normal">Against {r.names[r.reference]}</th>
            <th className="py-2 pr-3 font-normal">Training per year</th>
            <th className="py-2 pr-3 font-normal">Prediction per 1000</th>
            <th className="py-2 pr-3 font-normal">Size</th>
          </tr>
        </thead>
        <tbody>
          {order.map((m) => {
            const row = r.table[m];
            const t = test[m];
            const [txt, cls] = t ? OUTCOME[t.outcome] : ["Reference", "text-ink-2"];
            const epochs = row.training?.map((x) => x.best_epoch);
            return (
              <tr key={m} className="border-b border-line/60 align-top">
                <td className="py-1.5 pr-3">{r.names[m]}{row.parameters ? <span className="block text-[11px] text-ink-3">{row.parameters.toLocaleString()} weights{epochs ? `, best epoch ${epochs.join("/")}` : ""}</span> : null}</td>
                <td className="py-1.5 pr-3 tabular-nums">{ci(row.rmse)}</td>
                <td className="py-1.5 pr-3 tabular-nums">{ci(row.mae)}</td>
                {hasSkill && <td className="py-1.5 pr-3 tabular-nums">{row.skill ? `${((row.skill.mean ?? 0) * 100).toFixed(1)}% ± ${(row.skill.half_width * 100).toFixed(1)}` : "–"}</td>}
                <td className={cn("py-1.5 pr-3", cls)}>{txt}{t ? <span className="block text-[11px] text-ink-3">{p(t.p_holm)}</span> : null}</td>
                <td className="py-1.5 pr-3 tabular-nums">{num(row.fit_s.mean, row.fit_s.mean != null && row.fit_s.mean < 1 ? 2 : 1)} s</td>
                <td className="py-1.5 pr-3 tabular-nums">{num(row.predict_ms_per_1000.mean, 1)} ms</td>
                <td className="py-1.5 pr-3 tabular-nums">{bytes(row.size_bytes)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-2 max-w-3xl text-xs text-ink-3">
        Mean over {r.units.length} site-years (± half-width of the 95% interval), in the units of {r.series.target}. Tests: paired Wilcoxon
        signed-rank over site-years against {r.names[r.reference]}, Holm-corrected.
        {r.ranks.omnibus ? ` Friedman test over all models: ${p(r.ranks.omnibus.p_value)}.` : ""} Skill is the share of persistence's
        error removed on the same site-year.
      </p>
    </div>
  );
}

function ByDay({ r }: { r: ForecastResult }) {
  const data = Array.from({ length: r.params.horizon }, (_, h) => ({ day: h + 1, ...Object.fromEntries(r.models.map((m) => [m, r.table[m].rmse_by_day[h]])) }));
  return (
    <div>
      <h3 className="text-sm font-medium">Error by day ahead</h3>
      <p className="text-xs text-ink-3">RMSE averaged over site-years for each day of the forecast. Lower is better.</p>
      <div className="mt-2 h-72">
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 10, right: 20, bottom: 20, left: 4 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" />
            <XAxis dataKey="day" stroke="var(--ink-3)" tick={{ fill: "var(--ink-3)", fontSize: 11 }}
              label={{ value: "Days ahead", position: "insideBottom", offset: -10, fill: "var(--ink-3)", fontSize: 11 }} />
            <YAxis stroke="var(--ink-3)" tick={{ fill: "var(--ink-3)", fontSize: 11 }} width={56} tickFormatter={(v: number) => v.toFixed(3)} domain={["auto", "auto"]} />
            <Tooltip contentStyle={tooltipStyle} formatter={(v, k) => [Number(v).toFixed(4), r.names[String(k)] ?? String(k)]} labelFormatter={(d) => `${d} day(s) ahead`} />
            <Legend verticalAlign="top" height={28} formatter={(k: string) => <span className="text-xs text-ink-2">{r.names[k] ?? k}</span>} />
            {r.models.map((m, i) => (
              <Line key={m} dataKey={m} stroke={SERIES[i % SERIES.length]} strokeWidth={2} dot={{ r: 3 }} isAnimationActive={false}
                strokeDasharray={m === "persistence" ? "4 3" : undefined} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function Example({ r }: { r: ForecastResult }) {
  const ex = r.example;
  const [last, setLast] = useState(false);
  const [shown, setShown] = useState<string[]>(() => Array.from(new Set([r.reference, r.models.includes("persistence") ? "persistence" : r.models[0]])));
  if (!ex) return null;
  const dates = last ? ex.dates_last : ex.dates;
  const actual = last ? ex.actual_last : ex.actual;
  const preds = last ? ex.last_day : ex.first_day;
  const data = dates.map((d, i) => ({ d, actual: actual[i], ...Object.fromEntries(shown.map((m) => [m, preds[m][i]])) }));
  const toggle = (m: string) => setShown((s) => (s.includes(m) ? s.filter((x) => x !== m) : r.models.filter((x) => x === m || s.includes(x))));
  return (
    <div>
      <h3 className="text-sm font-medium">Forecasts against what happened: {ex.group}, {r.folds[r.folds.length - 1].year}</h3>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-2">
        <label className="flex items-center gap-1.5"><input type="radio" checked={!last} onChange={() => setLast(false)} />1 day ahead</label>
        <label className="flex items-center gap-1.5"><input type="radio" checked={last} onChange={() => setLast(true)} />{ex.horizon} days ahead</label>
        <span className="mx-1 h-4 w-px bg-line" />
        {r.models.map((m) => (
          <label key={m} className="flex items-center gap-1.5">
            <input type="checkbox" checked={shown.includes(m)} onChange={() => toggle(m)} />{r.names[m]}
          </label>
        ))}
      </div>
      <div className="mt-2 h-72">
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 10, right: 20, bottom: 10, left: 4 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" />
            <XAxis dataKey="d" stroke="var(--ink-3)" tick={{ fill: "var(--ink-3)", fontSize: 11 }} minTickGap={40} tickFormatter={(d: string) => d.slice(5)} />
            <YAxis stroke="var(--ink-3)" tick={{ fill: "var(--ink-3)", fontSize: 11 }} width={56} domain={["auto", "auto"]} tickFormatter={(v: number) => v.toFixed(2)} />
            <Tooltip contentStyle={tooltipStyle} formatter={(v, k) => [Number(v).toFixed(3), k === "actual" ? "What happened" : r.names[String(k)] ?? String(k)]} />
            <Legend verticalAlign="top" height={28} formatter={(k: string) => <span className="text-xs text-ink-2">{k === "actual" ? "What happened" : r.names[k] ?? k}</span>} />
            <Line dataKey="actual" stroke="var(--ink)" strokeWidth={2} dot={false} isAnimationActive={false} />
            {shown.map((m) => (
              <Line key={m} dataKey={m} stroke={SERIES[r.models.indexOf(m) % SERIES.length]} strokeWidth={1.5} dot={false} isAnimationActive={false}
                strokeDasharray={m === "persistence" ? "4 3" : undefined} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function ForecastResultsView({ result: r }: { result: ForecastResult }) {
  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-center gap-3 text-sm text-ink-2">
        <OriginBadge origin={r.data_origin} />
        <span>
          {r.series.groups.length} series, {r.series.first_day} to {r.series.last_day}; {r.params.horizon} days ahead from {r.params.lookback} days of
          history; tested on {r.folds.map((f) => f.year).join(", ")}
        </span>
      </div>
      <Leaderboard r={r} />
      <ByDay r={r} />
      <Example r={r} />
      <div>
        <h3 className="text-sm font-medium">Training data per test year</h3>
        <table className="mt-2 text-sm">
          <thead className="text-left text-xs text-ink-3">
            <tr><th className="py-1 pr-4 font-normal">Test year</th><th className="py-1 pr-4 font-normal">Training windows</th><th className="py-1 pr-4 font-normal">Held back for early stopping</th><th className="py-1 pr-4 font-normal">Test windows</th></tr>
          </thead>
          <tbody>
            {r.folds.map((f) => (
              <tr key={f.year} className="tabular-nums"><td className="py-1 pr-4">{f.year}</td><td className="py-1 pr-4">{f.train_windows.toLocaleString()}</td><td className="py-1 pr-4">{f.validation_windows.toLocaleString()}</td><td className="py-1 pr-4">{f.test_windows.toLocaleString()}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <Notes notes={r.notes} />
    </div>
  );
}
