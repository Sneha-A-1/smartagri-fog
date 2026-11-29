import { useState } from "react";
import {
  Bar, BarChart, CartesianGrid, ErrorBar, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis,
} from "recharts";
import { useSaveMlModel } from "@/api/hooks";
import { ci, DataLine, heat, Notes } from "@/components/AnalysisKit";
import { Button } from "@/components/Button";
import { fmt, type Summary } from "@/components/SimulationResults";
import { OriginBadge } from "@/components/StatusBadge";
import { cn } from "@/lib/cn";

type Test = { other: string; mean_difference: number; p_holm: number; outcome: string };

export type MlResult = {
  kind: "ml.benchmark";
  title: string;
  data_origin: string;
  dataset: { id: string | null; name: string; sha256: string; origin: string };
  params: { seed: number; scaling: string; impute: string };
  task: "classification" | "regression";
  target: string;
  data: { rows_used: number; rows_total: number; columns: string[]; excluded: Record<string, string>; numeric: string[]; categorical: string[] };
  cv: { folds: number; repeats: number; splits: number; seed: number; stratified: boolean; grouped?: boolean };
  metrics: { key: string; label: string; higher_is_better: boolean }[];
  primary: string;
  models: { key: string; name: string; params: Record<string, unknown> }[];
  table: Record<string, Record<string, Summary>>;
  timing: Record<string, { fit_s: Summary; predict_ms_per_1000: Summary; size_bytes: number }>;
  reference: string;
  baseline: string | null;
  tests: Record<string, { rows: Test[]; test: string }> | null;
  classes?: string[];
  class_counts?: Record<string, number>;
  confusion?: Record<string, number[][]>;
  per_class?: Record<string, Record<string, { precision: number; recall: number; f1: number; support: number }>>;
  points?: { actual: number[]; predicted: Record<string, (number | null)[]> };
  importance?: { model: string; metric: string; folds: number; repeats: number; features: { name: string; mean: number; std: number }[]; note: string; grouped?: boolean };
  notes: string[];
  runtime_s: number;
  input?: "images";
  images?: {
    count: number; size: number; features: number; families: Record<string, number>; no_leaf: number;
    examples: Record<string, string[]>; misclassified: { file: string; true: string; predicted: string; thumbnail: string }[];
    misclassified_total: number;
  };
};

/** Test outcomes are stated for the reference; the table shows them from each row model's side. */
const OUTCOME: Record<string, [string, string]> = {
  better: ["Significantly worse", "text-ink-2"],
  worse: ["Significantly better", "text-[var(--st-implemented)]"],
  "no significant difference": ["No significant difference", "text-ink-3"],
};

function pText(p: number): string {
  return p < 0.001 ? "p < 0.001" : `p = ${p.toFixed(3)}`;
}

function SaveVersion({ jobId, modelKey, modelName, target }: { jobId: string; modelKey: string; modelName: string; target: string }) {
  const save = useSaveMlModel();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(`${target} model`);
  if (save.isSuccess) return <span className="text-xs text-[var(--st-implemented)]">Saved as version {save.data.version}</span>;
  if (!open) return <button className="text-xs text-accent hover:underline" onClick={() => setOpen(true)}>Save version</button>;
  return (
    <form className="flex items-center gap-1.5" onSubmit={(e) => { e.preventDefault(); save.mutate({ job_id: jobId, model_key: modelKey, name }); }}>
      <input value={name} onChange={(e) => setName(e.target.value)} aria-label={`Name for the saved ${modelName}`}
        className="w-36 rounded-md border border-line bg-surface px-2 py-1 text-xs" />
      <Button type="submit" variant="primary" className="px-2 py-1 text-xs" disabled={!name.trim() || save.isPending}>Save</Button>
      <button type="button" className="text-xs text-ink-3" onClick={() => setOpen(false)}>Cancel</button>
      {save.error && <span className="text-xs text-danger">{save.error.message}</span>}
    </form>
  );
}

function PrimaryChart({ r }: { r: MlResult }) {
  const label = r.metrics.find((m) => m.key === r.primary)?.label ?? r.primary;
  const hib = r.metrics.find((m) => m.key === r.primary)?.higher_is_better ?? true;
  const ordered = [...r.models].sort((a, b) => {
    const va = r.table[a.key][r.primary].mean ?? -Infinity, vb = r.table[b.key][r.primary].mean ?? -Infinity;
    return hib ? vb - va : va - vb;
  });
  const data = ordered.map((m) => {
    const s = r.table[m.key][r.primary];
    return { name: m.name, key: m.key, mean: s.mean, err: s.half_width ?? 0 };
  });
  return (
    <div>
      <h3 className="text-sm font-medium">{label} per model</h3>
      <p className="text-xs text-ink-3">Mean over {r.cv.splits} folds; whiskers are corrected 95% confidence intervals.</p>
      <div className="mt-2" style={{ height: 36 + 30 * data.length }}>
        <ResponsiveContainer>
          <BarChart data={data} layout="vertical" margin={{ top: 4, right: 24, bottom: 4, left: 8 }} barCategoryGap={6}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" horizontal={false} />
            <XAxis type="number" tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)" domain={[0, "auto"]} tickFormatter={(v: number) => fmt(v)} />
            <YAxis type="category" dataKey="name" width={170} tick={{ fill: "var(--ink-2)", fontSize: 12 }} stroke="var(--line)" />
            <Tooltip cursor={{ fill: "var(--surface-2)" }} contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 }}
              formatter={(v, _k, item) => [`${fmt(Number(v))} ± ${fmt((item.payload as { err: number }).err)}`, label]} />
            <Bar dataKey="mean" isAnimationActive={false} radius={[0, 4, 4, 0]}
              shape={(props: unknown) => {
                const p = props as { x: number; y: number; width: number; height: number; payload: { key: string } };
                const isRef = p.payload.key === r.reference;
                return <rect x={p.x} y={p.y} width={Math.max(p.width, 0)} height={p.height} rx={3} fill={isRef ? "var(--series-1)" : "color-mix(in oklab, var(--series-1) 40%, var(--surface))"} />;
              }}>
              <ErrorBar dataKey="err" width={5} stroke="var(--ink-2)" strokeWidth={1.2} direction="x" />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function Confusion({ r, model }: { r: MlResult; model: string }) {
  const cm = r.confusion?.[model];
  const classes = r.classes ?? [];
  if (!cm) return null;
  return (
    <div className="overflow-x-auto">
      <table className="text-xs">
        <thead>
          <tr>
            <th className="px-2 py-1 text-left font-normal text-ink-3">True ↓ / predicted →</th>
            {classes.map((c) => <th key={c} className="px-2 py-1 font-normal text-ink-3">{c}</th>)}
            <th className="px-2 py-1 font-normal text-ink-3">Recall</th>
          </tr>
        </thead>
        <tbody>
          {cm.map((row, i) => {
            const total = row.reduce((a, b) => a + b, 0) || 1;
            return (
              <tr key={classes[i]}>
                <td className="px-2 py-1 font-medium">{classes[i]}</td>
                {row.map((v, j) => (
                  <td key={classes[j]} className="min-w-12 px-2 py-1 text-center tabular-nums" style={heat(v / total)} title={`${v} of ${total} (${fmt((100 * v) / total)}%)`}>{v}</td>
                ))}
                <td className="px-2 py-1 text-center tabular-nums">{fmt(row[i] / total)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-1 text-[11px] text-ink-3">Shading is the share of each true class (row). Out-of-fold predictions of the first repetition: every row is predicted once by a model that did not see it.</p>
    </div>
  );
}

function PredictedVsActual({ r, model }: { r: MlResult; model: string }) {
  const pts = r.points;
  if (!pts) return null;
  const data = pts.actual.map((a, i) => ({ x: a, y: pts.predicted[model]?.[i] ?? null })).filter((p) => p.y !== null) as { x: number; y: number }[];
  const lo = Math.min(...data.map((p) => Math.min(p.x, p.y)));
  const hi = Math.max(...data.map((p) => Math.max(p.x, p.y)));
  return (
    <div className="h-80">
      <ResponsiveContainer>
        <ScatterChart margin={{ top: 8, right: 16, bottom: 24, left: 4 }}>
          <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" />
          <XAxis type="number" dataKey="x" domain={[lo, hi]} tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)" tickFormatter={(v: number) => fmt(v)}
            label={{ value: `Actual ${r.target}`, position: "insideBottom", offset: -12, fill: "var(--ink-3)", fontSize: 11 }} />
          <YAxis type="number" dataKey="y" domain={[lo, hi]} tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)" width={48} tickFormatter={(v: number) => fmt(v)}
            label={{ value: "Predicted", angle: -90, position: "insideLeft", fill: "var(--ink-3)", fontSize: 11 }} />
          <ZAxis range={[14, 14]} />
          <ReferenceLine segment={[{ x: lo, y: lo }, { x: hi, y: hi }]} stroke="var(--ink-3)" strokeDasharray="4 4" />
          <Tooltip contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 }} formatter={(v) => fmt(Number(v))} />
          <Scatter data={data} fill="var(--series-1)" fillOpacity={0.6} isAnimationActive={false} />
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  );
}

function Importance({ r }: { r: MlResult }) {
  const imp = r.importance;
  if (!imp) return null;
  const name = r.models.find((m) => m.key === imp.model)?.name ?? imp.model;
  const metric = r.metrics.find((m) => m.key === imp.metric)?.label ?? imp.metric;
  const data = imp.features.slice(0, 12).map((f) => ({ ...f, err: f.std }));
  return (
    <section>
      <h3 className="font-semibold">Which inputs matter for {name}</h3>
      <p className="mt-1 max-w-3xl text-sm text-ink-2">
        Permutation importance: how much {metric} drops when {imp.grouped ? "one family of measurements" : "one input column"} is shuffled in the held-out folds (mean ± SD over {imp.folds} folds × {imp.repeats} shuffles).
        Near zero means the model does not rely on that input; it does not prove the input has no effect in the field.
      </p>
      <div className="mt-3" style={{ height: 36 + 26 * data.length }}>
        <ResponsiveContainer>
          <BarChart data={data} layout="vertical" margin={{ top: 4, right: 24, bottom: 4, left: 8 }} barCategoryGap={5}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" horizontal={false} />
            <XAxis type="number" tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)" tickFormatter={(v: number) => fmt(v)} />
            <YAxis type="category" dataKey="name" width={170} tick={{ fill: "var(--ink-2)", fontSize: 12 }} stroke="var(--line)" />
            <ReferenceLine x={0} stroke="var(--ink-3)" />
            <Tooltip cursor={{ fill: "var(--surface-2)" }} contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 }}
              formatter={(v, _k, item) => [`${fmt(Number(v))} ± ${fmt((item.payload as { std: number }).std)}`, `Drop in ${metric}`]} />
            <Bar dataKey="mean" fill="var(--series-3)" radius={[0, 4, 4, 0]} isAnimationActive={false}>
              <ErrorBar dataKey="err" width={4} stroke="var(--ink-2)" direction="x" />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

export function MlResultsView({ result: r, jobId }: { result: MlResult; jobId: string }) {
  const [model, setModel] = useState(r.reference);
  const name = (k: string) => r.models.find((m) => m.key === k)?.name ?? k;
  const primaryTests = r.tests?.[r.primary]?.rows ?? [];
  const sorted = [...r.models].sort((a, b) => {
    const hib = r.metrics.find((m) => m.key === r.primary)?.higher_is_better ?? true;
    const va = r.table[a.key][r.primary].mean ?? -Infinity, vb = r.table[b.key][r.primary].mean ?? -Infinity;
    return hib ? vb - va : va - vb;
  });
  const baseTest = r.baseline && r.baseline !== r.reference ? primaryTests.find((t) => t.other === r.baseline) : undefined;
  return (
    <div className="space-y-10">
      <section>
        <h2 className="text-lg font-semibold">{r.input === "images" ? "Leaf-image classification" : `Predicting ${r.target} (${r.task})`}</h2>
        {r.input === "images" && r.images ? (
          <p className="mt-2 flex max-w-3xl flex-wrap items-center gap-2 text-sm text-ink-2">
            <OriginBadge origin={r.data_origin} />
            {r.dataset.name}: {r.images.count.toLocaleString()} photos, resized to {r.images.size} px, each described by {r.images.features} measurements
            ({Object.entries(r.images.families).map(([k, v]) => `${k.toLowerCase()} ${v}`).join(", ")}).
          </p>
        ) : (
          <DataLine r={r} />
        )}
        <p className="mt-2 max-w-3xl text-sm text-ink-2">
          {r.models.length} models on the same {r.cv.folds}-fold{r.cv.stratified ? " stratified" : ""} splits, repeated {r.cv.repeats} times
          ({r.cv.splits} folds, seed {r.cv.seed}){r.cv.grouped ? ", keeping each group of photos on one side" : ""}. Missing values, categories and scaling were learned from each training fold only.
          Each model is tested against <strong className="font-medium text-ink">{name(r.reference)}</strong> with the corrected resampled t-test (Holm-corrected),
          which allows for the overlap between folds. No hyperparameters were tuned.
        </p>
        {baseTest && (
          <p className={cn("mt-2 text-sm", baseTest.outcome === "better" ? "text-ink-2" : "text-danger")}>
            {baseTest.outcome === "better"
              ? `${name(r.reference)} is significantly better than the ${name(r.baseline!)} (Holm ${pText(baseTest.p_holm)}).`
              : `${name(r.reference)} is not significantly better than the ${name(r.baseline!)}: the inputs may not predict ${r.target}.`}
          </p>
        )}
      </section>
      <Notes notes={r.notes} />

      <section>
        <h3 className="font-semibold">Leaderboard</h3>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-ink-3">
              <tr className="border-b border-line">
                <th className="py-1.5 pr-3 font-normal">Model</th>
                {r.metrics.map((m) => <th key={m.key} className="py-1.5 pr-3 font-normal">{m.label}{m.key === r.primary ? " (main)" : ""}</th>)}
                <th className="py-1.5 pr-3 font-normal" title={`Corrected t-test against ${name(r.reference)}`}>Test vs reference</th>
                <th className="py-1.5 font-normal"><span className="sr-only">Save</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {sorted.map((m) => {
                const t = primaryTests.find((x) => x.other === m.key);
                const [label, cls] = t ? OUTCOME[t.outcome] ?? [t.outcome, ""] : ["Reference", "text-ink"];
                return (
                  <tr key={m.key} className={cn(m.key === r.reference && "bg-accent-soft/50")}>
                    <td className="py-1.5 pr-3">
                      <button className="text-left hover:underline" onClick={() => setModel(m.key)}>{m.name}</button>
                      {m.key === r.baseline && <span className="ml-1.5 text-[11px] text-ink-3">baseline</span>}
                    </td>
                    {r.metrics.map((x) => <td key={x.key} className="whitespace-nowrap py-1.5 pr-3 tabular-nums">{ci(r.table[m.key][x.key], 3)}</td>)}
                    <td className={cn("py-1.5 pr-3 text-xs", cls)} title={t ? `Holm ${pText(t.p_holm)}` : undefined}>{label}</td>
                    <td className="whitespace-nowrap py-1.5"><SaveVersion jobId={jobId} modelKey={m.key} modelName={m.name} target={r.target} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-xs text-ink-3">Mean ± corrected 95% CI over all folds. Tests use the main metric. "Save version" keeps a model for predictions.</p>
      </section>

      <section className="grid gap-10 2xl:grid-cols-2">
        <PrimaryChart r={r} />
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-medium">{r.task === "classification" ? "Confusion matrix" : "Predicted against actual"}</h3>
            <select value={model} onChange={(e) => setModel(e.target.value)} className="rounded-md border border-line bg-surface px-2 py-0.5 text-xs" aria-label="Model">
              {r.models.map((m) => <option key={m.key} value={m.key}>{m.name}</option>)}
            </select>
          </div>
          <div className="mt-2">{r.task === "classification" ? <Confusion r={r} model={model} /> : <PredictedVsActual r={r} model={model} />}</div>
        </div>
      </section>

      {r.task === "classification" && r.per_class?.[model] && (
        <section>
          <h3 className="font-semibold">Per class: {name(model)}</h3>
          <div className="mt-3 overflow-x-auto">
            <table className="text-sm">
              <thead className="text-left text-ink-3">
                <tr className="border-b border-line">
                  {["Class", "Rows", "Precision", "Recall", "F1"].map((h) => <th key={h} className="py-1.5 pr-6 font-normal">{h}</th>)}
                </tr>
              </thead>
              <tbody className="divide-y divide-line tabular-nums">
                {Object.entries(r.per_class[model]).map(([c, v]) => (
                  <tr key={c}>
                    <td className="py-1.5 pr-6">{c}</td>
                    <td className="py-1.5 pr-6">{v.support}</td>
                    <td className="py-1.5 pr-6">{v.precision.toFixed(3)}</td>
                    <td className="py-1.5 pr-6">{v.recall.toFixed(3)}</td>
                    <td className="py-1.5 pr-6">{v.f1.toFixed(3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <Importance r={r} />

      <section>
        <h3 className="font-semibold">Cost of each model</h3>
        <p className="mt-1 max-w-3xl text-sm text-ink-2">Measured on the computer that ran the job, so compare models with each other rather than with other machines. Size is the fitted model in memory, a rough guide to whether it fits on a fog or edge device.{r.input === "images" ? " Prediction time here excludes measuring the photo itself." : ""}</p>
        <div className="mt-3 overflow-x-auto">
          <table className="text-sm">
            <thead className="text-left text-ink-3">
              <tr className="border-b border-line">
                {["Model", "Training per fold (s)", "Prediction per 1000 rows (ms)", "Fitted size"].map((h) => <th key={h} className="py-1.5 pr-6 font-normal">{h}</th>)}
              </tr>
            </thead>
            <tbody className="divide-y divide-line tabular-nums">
              {r.models.map((m) => (
                <tr key={m.key}>
                  <td className="py-1.5 pr-6">{m.name}</td>
                  <td className="py-1.5 pr-6">{ci(r.timing[m.key].fit_s)}</td>
                  <td className="py-1.5 pr-6">{ci(r.timing[m.key].predict_ms_per_1000)}</td>
                  <td className="py-1.5 pr-6">{r.timing[m.key].size_bytes >= 1048576 ? `${fmt(r.timing[m.key].size_bytes / 1048576)} MB` : `${fmt(r.timing[m.key].size_bytes / 1024)} kB`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-xs text-ink-3">The whole comparison took {fmt(r.runtime_s)} s.</p>
      </section>
    </div>
  );
}
