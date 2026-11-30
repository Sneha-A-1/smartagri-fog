import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useDeleteMlModel, useExplain, useMlModels, usePredict, usePredictFile } from "@/api/hooks";
import type { components } from "@/api/schema";
import {
  type ColumnInfo, ColumnPicker, columnsOf, ci, type Dataset, DatasetSelect, NumField, RunPicker, RunStatus, SelectField, TabBar, useAnalysis, usable,
} from "@/components/AnalysisKit";
import { Button } from "@/components/Button";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { type MlResult, MlResultsView } from "@/components/MlResults";
import { PageHeader } from "@/components/PageHeader";
import { fmt } from "@/components/SimulationResults";
import { OriginBadge } from "@/components/StatusBadge";
import { ContributionBars } from "@/components/XaiResults";
import { ForecastPanel } from "@/pages/MlForecast";
import { cn } from "@/lib/cn";
import { formatTime } from "@/lib/format";

const PLUGIN = "analysis:ml_lab";
export type Task = "classification" | "regression";

export const MODELS: Record<Task, [string, string, boolean][]> = {
  classification: [
    ["majority", "Majority class (baseline)", true],
    ["logistic_regression", "Logistic regression", true],
    ["decision_tree", "Decision tree", true],
    ["random_forest", "Random forest", true],
    ["hist_gradient_boosting", "Gradient boosting (histogram)", true],
    ["xgboost", "XGBoost", false],
    ["lightgbm", "LightGBM", false],
    ["knn", "K-nearest neighbours", true],
    ["naive_bayes", "Naive Bayes (Gaussian)", true],
    ["svm", "Support vector machine (slow above ~10 000 rows)", true],
    ["mlp", "Neural network (MLP)", false],
  ],
  regression: [
    ["mean", "Mean value (baseline)", true],
    ["ridge", "Ridge regression", true],
    ["decision_tree", "Decision tree", true],
    ["random_forest", "Random forest", true],
    ["hist_gradient_boosting", "Gradient boosting (histogram)", true],
    ["xgboost", "XGBoost", false],
    ["lightgbm", "LightGBM", false],
    ["knn", "K-nearest neighbours", true],
    ["svr", "Support vector regression (slow above ~10 000 rows)", true],
    ["mlp", "Neural network (MLP)", false],
  ],
};

/** Mirrors the server's rule: text targets, or whole numbers with at most 10 distinct values, are classes. */
export function guessTask(c: ColumnInfo | undefined): Task {
  if (!c) return "classification";
  if (c.type !== "number") return "classification";
  const ints = (c as ColumnInfo & { examples?: string[] }).examples?.every((e) => /^-?\d+(\.0+)?$/.test(e)) ?? false;
  return ints && (c.unique ?? 99) <= 10 ? "classification" : "regression";
}

function ComparePanel() {
  const a = useAnalysis(PLUGIN);
  const [datasetId, setDatasetId] = useState("");
  const [dataset, setDataset] = useState<Dataset>();
  const [target, setTarget] = useState("");
  const [task, setTask] = useState<"auto" | Task>("auto");
  const [features, setFeatures] = useState<string[]>([]);
  const [models, setModels] = useState<Record<Task, string[]>>({
    classification: MODELS.classification.filter((m) => m[2]).map((m) => m[0]),
    regression: MODELS.regression.filter((m) => m[2]).map((m) => m[0]),
  });
  const [nums, setNums] = useState({ folds: 5, repeats: 5, seed: 1 });
  const [scaling, setScaling] = useState<"standard" | "minmax" | "none">("standard");
  const [importance, setImportance] = useState(true);
  const cols = columnsOf(dataset);
  const targetCol = cols.find((c) => c.name === target);
  const effective: Task = task === "auto" ? guessTask(targetCol) : task;
  const chosen = models[effective];
  const fits = chosen.length * nums.folds * nums.repeats;

  const pickDataset = (id: string, d: Dataset | undefined) => {
    setDatasetId(id);
    setDataset(d);
    setTarget("");
    setFeatures([]);
  };
  const pickTarget = (t: string) => {
    setTarget(t);
    setFeatures(cols.filter((c) => c.name !== t && usable(c, dataset?.rows ?? 0)).map((c) => c.name));
  };
  const toggleModel = (k: string) =>
    setModels((m) => ({ ...m, [effective]: m[effective].includes(k) ? m[effective].filter((x) => x !== k) : MODELS[effective].map((x) => x[0]).filter((x) => x === k || m[effective].includes(x)) }));
  const go = () =>
    a.run({ dataset_id: datasetId, target, task: effective, features, models: chosen, ...nums, scaling, importance });

  return (
    <div className="grid gap-10 lg:grid-cols-[21rem_1fr]">
      <aside className="space-y-6">
        <section className="space-y-5 rounded-xl border border-line bg-surface p-5">
          <h2 className="font-semibold">New comparison</h2>
          <DatasetSelect value={datasetId} onChange={pickDataset} />
          {dataset && (
            <>
              <SelectField label="Column to predict (target)" value={target} onChange={pickTarget}
                options={[["", "Choose…"], ...cols.filter((c) => c.type !== "empty" && c.type !== "datetime").map((c): [string, string] => [c.name, c.name])]} />
              {target && (
                <SelectField label="Task" value={task} onChange={setTask}
                  options={[["auto", `Automatic: ${effective}`], ["classification", "Classification (predict a class)"], ["regression", "Regression (predict a number)"]]} />
              )}
              {target && (
                <ColumnPicker columns={cols} rows={dataset.rows} selected={features} onChange={setFeatures} disabled={[target]} />
              )}
              {target && features.length > 0 && (
                <p className="text-[11px] text-ink-3">
                  Leave out columns that are only known after the outcome (for example yield when predicting the crop), or the
                  comparison will look better than it can be in practice.
                </p>
              )}
            </>
          )}
          {target && (
            <fieldset>
              <legend className="text-xs text-ink-3">Models ({effective})</legend>
              <div className="mt-2 space-y-1.5">
                {MODELS[effective].map(([k, label]) => (
                  <label key={k} className="flex items-center gap-2 text-sm">
                    <input type="checkbox" checked={chosen.includes(k)} onChange={() => toggleModel(k)} />
                    {label}
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          {target && (
            <>
              <div className="grid grid-cols-3 gap-3">
                <NumField label="Folds" value={nums.folds} min={2} max={20} onChange={(v) => setNums((n) => ({ ...n, folds: v }))} />
                <NumField label="Repeats" value={nums.repeats} min={1} max={20} onChange={(v) => setNums((n) => ({ ...n, repeats: v }))} />
                <NumField label="Seed" value={nums.seed} min={0} onChange={(v) => setNums((n) => ({ ...n, seed: v }))} />
              </div>
              <SelectField label="Scaling of number columns" value={scaling} onChange={setScaling}
                options={[["standard", "Standardise (mean 0, SD 1)"], ["minmax", "Min-max (0 to 1)"], ["none", "None"]]} />
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={importance} onChange={(e) => setImportance(e.target.checked)} />
                Measure which inputs matter (slower)
              </label>
            </>
          )}
          {a.start.error && <p className="text-sm text-danger">{a.start.error.message}</p>}
          <Button variant="primary" className="w-full" disabled={!target || features.length === 0 || chosen.length === 0 || a.start.isPending || a.active} onClick={go}>
            {a.active ? "Comparison running…" : target ? `Compare ${chosen.length} models (${fits} fits)` : "Compare models"}
          </Button>
          <p className="text-[11px] text-ink-3">5 folds × 5 repeats gives 25 paired scores per model, enough for the corrected t-test. A few thousand rows take a minute or two on a laptop.</p>
        </section>
      </aside>
      <section className="min-w-0">
        <RunPicker a={a} label="Comparison" />
        <RunStatus a={a} empty={
          <>
            <h2 className="font-semibold">No comparison yet</h2>
            <p className="mt-1 max-w-xl text-sm text-ink-2">
              Choose a dataset, the column to predict and the inputs. Every model is trained and tested on the same seeded folds, and the
              results come with confidence intervals and significance tests, so you can tell real differences from luck.
            </p>
          </>
        } />
        {a.result ? <MlResultsView result={a.result as MlResult} jobId={a.jobId} /> : null}
      </section>
    </div>
  );
}

type MlModel = components["schemas"]["MlModelOut"];
type Prediction = { prediction: string | number; confidence?: number; top?: { class: string; probability: number }[] };

function toCsv(features: string[], rows: Record<string, unknown>[] | null, preds: Prediction[], target: string): string {
  const esc = (v: unknown) => { const s = v === null || v === undefined ? "" : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  const head = [...(rows ? features : []), `predicted_${target}`, "confidence"];
  const body = preds.map((p, i) => [...(rows ? features.map((f) => rows[i]?.[f]) : []), p.prediction, p.confidence ?? ""].map(esc).join(","));
  return [head.join(","), ...body].join("\n");
}

function PredictPanel({ m }: { m: MlModel }) {
  const predict = usePredict();
  const predictFile = usePredictFile();
  const explain = useExplain();
  const [values, setValues] = useState<Record<string, string>>({});
  const out = predict.data ?? predictFile.data;
  const err = predict.error ?? predictFile.error;
  const busy = predict.isPending || predictFile.isPending;
  const primary = m.task === "classification" ? "f1_macro" : "rmse";
  const metricLabel = m.task === "classification" ? "macro F1" : "RMSE";
  const download = () => {
    if (!out) return;
    const blob = new Blob([toCsv(m.features, null, out.predictions as Prediction[], m.target)], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${m.name}-v${m.version}-predictions.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };
  return (
    <div className="space-y-6">
      <div>
        <h3 className="font-semibold">{m.name} · version {m.version}</h3>
        <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-ink-2">
          <OriginBadge origin={m.data_origin} /> {m.model_name} predicting {m.target}; cross-validated {metricLabel}{" "}
          {ci(m.metrics[primary] as never, 3)}. Trained on {m.dataset_name ?? "a deleted dataset"}.
        </p>
        {!m.dataset_available && (
          <p className="mt-2 text-sm text-danger">The dataset this version was trained on is gone or has changed, so it cannot be re-trained for predictions.</p>
        )}
      </div>
      <form className="space-y-4" onSubmit={(e) => {
        e.preventDefault();
        const row: Record<string, unknown> = {};
        for (const f of m.features) if (values[f]?.trim()) row[f] = values[f].trim();
        predict.mutate({ id: m.id, rows: [row] });
        predictFile.reset();
        explain.mutate({ id: m.id, row });
      }}>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {m.features.map((f) => (
            <label key={f} className="block text-sm">
              <span className="mb-1 block text-xs text-ink-3">{f}</span>
              <input value={values[f] ?? ""} onChange={(e) => setValues((v) => ({ ...v, [f]: e.target.value }))}
                className="w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm" placeholder="empty: treated as missing" />
            </label>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" variant="primary" disabled={busy || !m.dataset_available}>{busy ? "Predicting…" : "Predict"}</Button>
          <label className={cn("cursor-pointer text-sm text-accent hover:underline", (!m.dataset_available || busy) && "pointer-events-none opacity-50")}>
            Predict a CSV or Excel file
            <input type="file" accept=".csv,.xlsx,.json" className="sr-only"
              onChange={(e) => { const file = e.target.files?.[0]; if (file) { predict.reset(); explain.reset(); predictFile.mutate({ id: m.id, file }); } e.target.value = ""; }} />
          </label>
          <span className="text-[11px] text-ink-3">The first prediction after a restart re-trains the model (a few seconds).</span>
        </div>
      </form>
      {err && <p className="rounded-lg bg-danger-bg p-3 text-sm text-danger">{err.message}</p>}
      {out && (
        <div className="space-y-3">
          {out.warnings.length > 0 && (
            <ul className="space-y-1 rounded-lg bg-[var(--st-simulated-bg)] p-3 text-sm text-[var(--st-simulated)]">
              {out.warnings.map((w) => <li key={w}>{w}</li>)}
            </ul>
          )}
          {out.predictions.length === 1 ? (
            <>
              <SinglePrediction p={out.predictions[0] as Prediction} target={m.target} />
              {explain.data && (
                <div className="rounded-xl border border-line bg-surface p-5">
                  <h4 className="font-medium">Why this prediction?</h4>
                  <p className="mt-1 max-w-2xl text-xs text-ink-3">How much each input moved the {explain.data.explained} away from the average over {explain.data.background_rows} training rows ({explain.data.method} Shapley values). It describes the model, not the field.</p>
                  <div className="mt-4 max-w-3xl">
                    <ContributionBars base={explain.data.base} value={explain.data.value}
                      items={explain.data.contributions.map((c) => ({ label: String(c.feature), value: c.value, contribution: Number(c.contribution) }))} />
                  </div>
                </div>
              )}
              {explain.error && <p className="text-xs text-danger">Explanation failed: {explain.error.message}</p>}
            </>
          ) : (
            <div>
              <div className="flex items-center gap-3">
                <h4 className="text-sm font-medium">{out.predictions.length} predictions</h4>
                <button className="text-sm text-accent hover:underline" onClick={download}>Download CSV</button>
              </div>
              <div className="mt-2 max-h-80 overflow-auto">
                <table className="text-sm">
                  <thead className="text-left text-ink-3"><tr className="border-b border-line"><th className="py-1 pr-6 font-normal">Row</th><th className="py-1 pr-6 font-normal">Predicted {m.target}</th>{m.task === "classification" && <th className="py-1 font-normal">Confidence</th>}</tr></thead>
                  <tbody className="divide-y divide-line tabular-nums">
                    {(out.predictions as Prediction[]).slice(0, 200).map((p, i) => (
                      <tr key={i}><td className="py-1 pr-6">{i + 1}</td><td className="py-1 pr-6">{typeof p.prediction === "number" ? fmt(p.prediction) : p.prediction}</td>{p.confidence !== undefined && <td className="py-1">{fmt(p.confidence)}</td>}</tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
          <p className="max-w-3xl text-xs text-ink-3">{out.note}</p>
        </div>
      )}
    </div>
  );
}

function SinglePrediction({ p, target }: { p: Prediction; target: string }) {
  return (
    <div className="rounded-xl border border-line bg-surface p-5">
      <p className="text-xs text-ink-3">Predicted {target}</p>
      <p className="mt-1 text-2xl font-semibold">{typeof p.prediction === "number" ? fmt(p.prediction) : p.prediction}</p>
      {p.top && (
        <div className="mt-4 max-w-md space-y-1.5">
          {p.top.map((t) => (
            <div key={t.class} className="grid grid-cols-[8rem_1fr_3rem] items-center gap-2 text-sm">
              <span className="truncate">{t.class}</span>
              <span className="h-2 rounded-full bg-surface-2"><span className="block h-2 rounded-full bg-[var(--series-1)]" style={{ width: `${Math.round(t.probability * 100)}%` }} /></span>
              <span className="text-right tabular-nums text-ink-2">{Math.round(t.probability * 100)}%</span>
            </div>
          ))}
          <p className="pt-1 text-[11px] text-ink-3">Model probabilities, not guarantees: they are only as reliable as the training data is representative.</p>
        </div>
      )}
    </div>
  );
}

function VersionsPanel() {
  const { data: models, isLoading } = useMlModels();
  const del = useDeleteMlModel();
  const [search, setSearch] = useSearchParams();
  const [confirm, setConfirm] = useState<MlModel | null>(null);
  const list = useMemo(() => (models ?? []).filter((m) => m.input === "table"), [models]);
  const selected = list.find((m) => m.id === search.get("model")) ?? list[0];
  if (!isLoading && list.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-line p-8">
        <h2 className="font-semibold">No saved models yet</h2>
        <p className="mt-1 max-w-xl text-sm text-ink-2">Run a comparison, then choose "Save version" next to a model in the leaderboard. Saved versions can predict new rows here.</p>
      </div>
    );
  }
  return (
    <div className="grid gap-10 lg:grid-cols-[24rem_1fr]">
      <aside>
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {list.map((m) => (
            <li key={m.id} className={cn("flex items-start justify-between gap-3 p-3", selected?.id === m.id && "bg-accent-soft/50")}>
              <button className="min-w-0 text-left" onClick={() => setSearch({ tab: "versions", model: m.id })}>
                <span className="block text-sm font-medium">{m.name} <span className="text-ink-3">v{m.version}</span></span>
                <span className="block text-xs text-ink-2">{m.model_name} · {m.target}</span>
                <span className="block text-[11px] text-ink-3">{formatTime(m.created_at)}{m.dataset_available ? "" : " · dataset missing"}</span>
              </button>
              <button className="text-xs text-ink-3 hover:text-danger" onClick={() => setConfirm(m)}>Delete</button>
            </li>
          ))}
        </ul>
      </aside>
      <section className="min-w-0">{selected && <PredictPanel key={selected.id} m={selected} />}</section>
      <ConfirmDialog open={!!confirm} title="Delete this model version?" confirmLabel="Delete version"
        body={confirm ? `${confirm.name} version ${confirm.version} will be removed. The ML lab run it came from is kept, so you can save it again.` : ""}
        onCancel={() => setConfirm(null)} onConfirm={() => { if (confirm) del.mutate(confirm.id); setConfirm(null); }} />
    </div>
  );
}

export default function MlLab() {
  const [search, setSearch] = useSearchParams();
  const t = search.get("tab");
  const tab = t === "versions" || t === "forecast" ? t : "compare";
  return (
    <div>
      <PageHeader
        title="Machine learning lab"
        lead="Compare classifiers and regressors on your registered datasets with seeded cross-validation and significance tests, save the best as a model version, and predict new rows with it. Compare forecasters, from persistence to LSTM and Transformer, on daily series."
      />
      <TabBar tabs={[["compare", "Compare models"], ["versions", "Model versions"], ["forecast", "Forecasting"]]} value={tab}
        onChange={(v) => setSearch(v === "compare" ? {} : { tab: v })} />
      {tab === "versions" ? <VersionsPanel /> : tab === "forecast" ? <ForecastPanel /> : <ComparePanel />}
    </div>
  );
}
