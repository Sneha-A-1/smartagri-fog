/** Shared pieces of the ML lab and the data processing lab: dataset and column pickers, run history, charts. */
import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CartesianGrid, Legend, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import { useDatasets, useJob, useJobResult, useJobs, useStartJob } from "@/api/hooks";
import type { components } from "@/api/schema";
import { ProgressBar } from "@/components/ProgressBar";
import { fmt, type Summary } from "@/components/SimulationResults";
import { OriginBadge } from "@/components/StatusBadge";
import { cn } from "@/lib/cn";
import { formatTime } from "@/lib/format";

export type Dataset = components["schemas"]["DatasetOut"];
export type ColumnInfo = { name: string; type: string; unique?: number; count?: number; missing?: number };
export const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--series-5)", "var(--series-6)", "#7c8b81", "#a2b1a7"];
export const OTHER = "#a2b1a7";

export function columnsOf(d: Dataset | undefined): ColumnInfo[] {
  return ((d?.columns ?? []) as unknown as ColumnInfo[]).filter((c) => c && typeof c.name === "string");
}

/** Text columns with very many distinct values are left out by the server (identifiers, free text). */
export function usable(c: ColumnInfo, rows: number): boolean {
  if (c.type === "empty" || c.type === "datetime") return false;
  if (c.type === "text") return (c.unique ?? 0) <= 50 && !(rows >= 20 && (c.unique ?? 0) >= 0.9 * rows);
  return true;
}

export function ci(s: Summary | undefined | null, digits?: number): string {
  if (!s || s.mean === null || s.mean === undefined || Number.isNaN(s.mean)) return "–";
  const m = digits !== undefined ? s.mean.toFixed(digits) : fmt(s.mean);
  if (s.half_width === null || s.half_width === undefined || Number.isNaN(s.half_width) || s.half_width === 0) return m;
  return `${m} ± ${digits !== undefined ? s.half_width.toFixed(digits) : fmt(s.half_width)}`;
}

/** Job list, current job and result for one analysis plugin; the chosen run lives in the URL (?job=...). */
export function useAnalysis(plugin: string, param = "job") {
  const [search, setSearch] = useSearchParams();
  const { data: jobs } = useJobs();
  const start = useStartJob();
  const mine = (jobs ?? []).filter((j) => j.plugin_id === plugin);
  const jobId = search.get(param) ?? mine[0]?.id ?? "";
  const { data: job } = useJob(jobId);
  const { data: result } = useJobResult(jobId, job?.status === "succeeded" && !!job.has_result);
  const active = job?.status === "running" || job?.status === "queued";
  const select = (id: string) => setSearch((s) => { const n = new URLSearchParams(s); n.set(param, id); return n; });
  const run = (params: Record<string, unknown>) =>
    start.mutate({ plugin_id: plugin, params }, { onSuccess: (j) => select(j.id) });
  return { mine, jobId, job, result: job?.plugin_id === plugin ? result : undefined, active, start, run, select };
}

function describe(summary: unknown): string {
  if (!summary || typeof summary !== "object") return "";
  const s = summary as Record<string, unknown>;
  const best = s.reference ?? s.best;
  return best ? `, best: ${String(best)}` : "";
}

export function RunPicker({ a, label }: { a: ReturnType<typeof useAnalysis>; label: string }) {
  if (a.mine.length < 2) return null;
  return (
    <label className="mb-6 flex items-center gap-2 text-sm text-ink-2">
      {label}
      <select value={a.jobId} onChange={(e) => a.select(e.target.value)} className="rounded-lg border border-line bg-surface px-2 py-1 text-sm">
        {a.mine.map((j) => (
          <option key={j.id} value={j.id}>{formatTime(j.created_at)}, {j.status}{describe(j.result_summary)}</option>
        ))}
      </select>
    </label>
  );
}

export function RunStatus({ a, empty }: { a: ReturnType<typeof useAnalysis>; empty: ReactNode }) {
  return (
    <>
      {!a.jobId && <div className="rounded-xl border border-dashed border-line p-8">{empty}</div>}
      {a.job && a.active && (
        <div className="max-w-xl">
          <ProgressBar value={a.job.progress} status={a.job.status} />
          <p className="mt-2 text-sm text-ink-2">{a.job.message}</p>
        </div>
      )}
      {a.job?.error ? <p className="rounded-lg bg-danger-bg p-3 text-sm text-danger">{String(a.job.error)}</p> : null}
    </>
  );
}

export function DatasetSelect({ value, onChange }: { value: string; onChange: (id: string, d: Dataset | undefined) => void }) {
  const { data: datasets, isLoading } = useDatasets();
  const list = datasets ?? [];
  const current = list.find((d) => d.id === value);
  if (!isLoading && list.length === 0) {
    return (
      <div className="rounded-lg bg-surface-2 p-3 text-sm text-ink-2">
        No datasets yet. Upload a CSV or Excel file on the{" "}
        <Link to="/data/acquisition" className="text-accent hover:underline">Data acquisition</Link> page. A synthetic sample
        is in <code className="text-xs">docs/data/samples/synthetic-crop-suitability.csv</code>.
      </div>
    );
  }
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-xs text-ink-3">Dataset</span>
      <select value={value} onChange={(e) => onChange(e.target.value, list.find((d) => d.id === e.target.value))}
        className="w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm">
        <option value="">Choose a dataset…</option>
        {list.map((d) => <option key={d.id} value={d.id}>{d.name} ({d.rows.toLocaleString()} rows)</option>)}
      </select>
      {current && <span className="mt-1.5 flex items-center gap-2 text-[11px] text-ink-3"><OriginBadge origin={current.origin} /> {current.filename}</span>}
    </label>
  );
}

const TYPE_LABEL: Record<string, string> = { number: "number", text: "category", datetime: "date", empty: "empty" };

export function ColumnPicker({ columns, rows, selected, onChange, disabled = [], numericOnly = false, legend = "Input columns" }: {
  columns: ColumnInfo[]; rows: number; selected: string[]; onChange: (v: string[]) => void;
  disabled?: string[]; numericOnly?: boolean; legend?: string;
}) {
  const ok = (c: ColumnInfo) => usable(c, rows) && !disabled.includes(c.name) && (!numericOnly || c.type === "number");
  const choosable = columns.filter(ok).map((c) => c.name);
  const toggle = (name: string) =>
    onChange(selected.includes(name) ? selected.filter((x) => x !== name) : columns.map((c) => c.name).filter((x) => x === name || selected.includes(x)));
  return (
    <fieldset>
      <legend className="flex w-full items-center justify-between text-xs text-ink-3">
        <span>{legend} ({selected.length})</span>
        <span className="space-x-2">
          <button type="button" className="text-accent hover:underline" onClick={() => onChange(choosable)}>All</button>
          <button type="button" className="text-accent hover:underline" onClick={() => onChange([])}>None</button>
        </span>
      </legend>
      <div className="mt-2 max-h-56 space-y-1 overflow-y-auto pr-1">
        {columns.map((c) => {
          const can = ok(c);
          return (
            <label key={c.name} className={cn("flex items-center gap-2 text-sm", !can && "text-ink-3")}
              title={!can ? (disabled.includes(c.name) ? "Used as the target or label" : numericOnly && c.type !== "number" ? "This analysis uses number columns" : "Not usable as an input (date, empty, identifier or free text)") : undefined}>
              <input type="checkbox" disabled={!can} checked={can && selected.includes(c.name)} onChange={() => toggle(c.name)} />
              <span className="min-w-0 flex-1 truncate">{c.name}</span>
              <span className="text-[11px] text-ink-3">{TYPE_LABEL[c.type] ?? c.type}</span>
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

export function NumField({ label, value, onChange, hint, step, min, max }: {
  label: string; value: number; onChange: (v: number) => void; hint?: string; step?: number | "any"; min?: number; max?: number;
}) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-xs text-ink-3">{label}</span>
      <input type="number" value={value} step={step} min={min} max={max} onChange={(e) => onChange(Number(e.target.value))}
        className="w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm" />
      {hint && <span className="mt-0.5 block text-[11px] text-ink-3">{hint}</span>}
    </label>
  );
}

export function SelectField<T extends string>({ label, value, onChange, options, hint }: {
  label: string; value: T; onChange: (v: T) => void; options: [T, string][]; hint?: string;
}) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-xs text-ink-3">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value as T)} className="w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm">
        {options.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
      </select>
      {hint && <span className="mt-0.5 block text-[11px] text-ink-3">{hint}</span>}
    </label>
  );
}

export function Notes({ notes }: { notes: string[] | undefined }) {
  if (!notes?.length) return null;
  return (
    <ul className="max-w-3xl space-y-1 rounded-lg bg-surface-2 p-3 text-sm text-ink-2">
      {notes.map((n) => <li key={n}>{n}</li>)}
    </ul>
  );
}

export function DataLine({ r }: { r: { data_origin: string; dataset: { name: string; sha256: string }; data: { rows_used: number; rows_total: number; columns: string[]; excluded: Record<string, string> } } }) {
  const excluded = Object.entries(r.data.excluded).filter(([, why]) => why !== "it is the target or label column");
  return (
    <div className="mt-2 max-w-3xl space-y-1 text-sm text-ink-2">
      <p className="flex flex-wrap items-center gap-2">
        <OriginBadge origin={r.data_origin} />
        <span>{r.dataset.name}: {r.data.rows_used.toLocaleString()} of {r.data.rows_total.toLocaleString()} rows, {r.data.columns.length} input columns.</span>
        <span className="text-xs text-ink-3" title={r.dataset.sha256}>SHA-256 {r.dataset.sha256.slice(0, 10)}…</span>
      </p>
      {excluded.length > 0 && (
        <p className="text-xs text-ink-3">Left out: {excluded.map(([c, why]) => `${c} (${why})`).join("; ")}.</p>
      )}
    </div>
  );
}

/** Background for a 0..1 value: one hue, light to dark (sequential), readable text on top. */
export function heat(v: number | null | undefined): { background: string; color: string } {
  if (v === null || v === undefined || Number.isNaN(v)) return { background: "transparent", color: "var(--ink-3)" };
  const t = Math.max(0, Math.min(1, v));
  return { background: `color-mix(in oklab, var(--series-1) ${Math.round(t * 85)}%, var(--surface))`, color: t > 0.55 ? "white" : "var(--ink)" };
}

/** Diverging background for -1..1 (correlations): orange for negative, gray at zero, blue for positive. */
export function diverging(v: number | null | undefined): { background: string; color: string } {
  if (v === null || v === undefined || Number.isNaN(v)) return { background: "transparent", color: "var(--ink-3)" };
  const t = Math.max(-1, Math.min(1, v));
  const hue = t >= 0 ? "var(--series-1)" : "var(--series-2)";
  return { background: `color-mix(in oklab, ${hue} ${Math.round(Math.abs(t) * 80)}%, var(--surface))`, color: Math.abs(t) > 0.6 ? "white" : "var(--ink)" };
}

export type Point = { x: number; y: number; row: number; group: string };

/** 2-D map of rows, one colour per group (at most 7 groups; the rest pooled as "other"). */
export function GroupScatter({ points, xLabel, yLabel, height = 340, order, colors }: {
  points: Point[]; xLabel: string; yLabel: string; height?: number; order?: string[]; colors?: Record<string, string>;
}) {
  const counts = new Map<string, number>();
  for (const p of points) counts.set(p.group, (counts.get(p.group) ?? 0) + 1);
  const groups = order ?? [...counts.keys()].sort((a, b) => (counts.get(b)! - counts.get(a)!) || a.localeCompare(b, undefined, { numeric: true }));
  const top = groups.slice(0, 7);
  const series = [...top, ...(groups.length > 7 ? ["other"] : [])].map((g) => ({
    g, data: points.filter((p) => (top.includes(p.group) ? p.group === g : g === "other")),
  }));
  return (
    <div style={{ height }}>
      <ResponsiveContainer>
        <ScatterChart margin={{ top: 8, right: 16, bottom: 24, left: 4 }}>
          <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" />
          <XAxis type="number" dataKey="x" name={xLabel} tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)" tickFormatter={(v: number) => fmt(v)}
            label={{ value: xLabel, position: "insideBottom", offset: -12, fill: "var(--ink-3)", fontSize: 11 }} domain={["auto", "auto"]} />
          <YAxis type="number" dataKey="y" name={yLabel} tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)" width={48} tickFormatter={(v: number) => fmt(v)}
            label={{ value: yLabel, angle: -90, position: "insideLeft", fill: "var(--ink-3)", fontSize: 11 }} domain={["auto", "auto"]} />
          <ZAxis range={[18, 18]} />
          <Tooltip cursor={{ strokeDasharray: "3 3" }} contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 }}
            content={({ payload }) => {
              const p = payload?.[0]?.payload as Point | undefined;
              return p ? <div className="rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs">Row {p.row}: {p.group}<br />({fmt(p.x)}, {fmt(p.y)})</div> : null;
            }} />
          <Legend itemSorter={null} wrapperStyle={{ fontSize: 12, paddingTop: 16 }} formatter={(k: string) => <span className="text-ink-2">{k}</span>} />
          {series.map((s, i) => (
            <Scatter key={s.g} name={s.g} data={s.data} fill={colors?.[s.g] ?? (s.g === "other" ? OTHER : SERIES[i % SERIES.length])} fillOpacity={0.75}
              stroke="var(--surface)" strokeWidth={0.5} isAnimationActive={false} />
          ))}
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  );
}

export function TabBar<T extends string>({ tabs, value, onChange }: { tabs: [T, string][]; value: T; onChange: (t: T) => void }) {
  return (
    <div className="mb-8 flex gap-1 border-b border-line" role="tablist">
      {tabs.map(([k, label]) => (
        <button key={k} type="button" role="tab" aria-selected={value === k} onClick={() => onChange(k)}
          className={cn("-mb-px border-b-2 px-3 py-2 text-sm", value === k ? "border-accent text-ink" : "border-transparent text-ink-2 hover:text-ink")}>
          {label}
        </button>
      ))}
    </div>
  );
}

/** Mean and 95% CI per item on a shared axis that spans only the data (not from zero), for scores close together. */
export function DotWhisker({ rows, label }: { rows: { name: string; s: Summary }[]; label: string }) {
  const lows = rows.map((r) => r.s.ci_low ?? r.s.mean ?? NaN).filter((v) => !Number.isNaN(v));
  const highs = rows.map((r) => r.s.ci_high ?? r.s.mean ?? NaN).filter((v) => !Number.isNaN(v));
  if (!lows.length) return null;
  let lo = Math.min(...lows), hi = Math.max(...highs);
  const pad = Math.max((hi - lo) * 0.15, 1e-3);
  lo -= pad;
  hi += pad;
  const x = (v: number) => `${(100 * (v - lo)) / (hi - lo)}%`;
  const ticks = [lo + pad, (lo + hi) / 2, hi - pad];
  return (
    <div>
      <div className="space-y-2">
        {rows.map((r) => (
          <div key={r.name} className="grid grid-cols-[10rem_1fr_5.5rem] items-center gap-3 text-sm">
            <span className="truncate text-ink-2" title={r.name}>{r.name}</span>
            <span className="relative h-5 rounded bg-surface-2">
              {r.s.ci_low !== null && r.s.ci_high !== null && (
                <span className="absolute top-1/2 h-0.5 -translate-y-1/2 bg-ink-2" style={{ left: x(r.s.ci_low), width: `calc(${x(r.s.ci_high)} - ${x(r.s.ci_low)})` }} />
              )}
              {r.s.mean !== null && <span className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-[var(--series-1)] ring-2 ring-surface" style={{ left: x(r.s.mean) }} />}
            </span>
            <span className="text-right tabular-nums text-ink-2">{ci(r.s, 3).split(" ± ")[0]}</span>
          </div>
        ))}
      </div>
      <div className="mt-1 grid grid-cols-[10rem_1fr_5.5rem] gap-3 text-[11px] text-ink-3">
        <span />
        <span className="relative h-4">{ticks.map((t) => <span key={t} className="absolute -translate-x-1/2" style={{ left: x(t) }}>{fmt(t)}</span>)}</span>
        <span />
      </div>
      <p className="mt-1 text-[11px] text-ink-3">{label}. Dots: mean; lines: 95% CI. The axis spans only the data.</p>
    </div>
  );
}
