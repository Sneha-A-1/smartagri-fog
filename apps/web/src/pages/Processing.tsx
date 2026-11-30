import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ColumnPicker, columnsOf, type Dataset, DatasetSelect, NumField, RunPicker, RunStatus, SelectField, TabBar, useAnalysis, usable,
} from "@/components/AnalysisKit";
import { Button } from "@/components/Button";
import { PageHeader } from "@/components/PageHeader";
import {
  type AnomalyResult, AnomalyView, type ClusteringResult, ClusteringView, type ReductionResult, ReductionView,
} from "@/components/ProcessingResults";

type Tab = "quality" | "clustering" | "anomaly";

const PLUGINS: Record<Tab, string> = {
  quality: "analysis:dimensionality_reduction",
  clustering: "analysis:clustering",
  anomaly: "analysis:anomaly_detection",
};

const CLUSTERING: [string, string][] = [
  ["kmeans", "K-means"],
  ["hierarchical", "Hierarchical (Ward)"],
  ["fuzzy_cmeans", "Fuzzy c-means"],
  ["dbscan", "DBSCAN (finds k itself)"],
];
const DETECTORS: [string, string][] = [
  ["robust_zscore", "Robust z-score (baseline)"],
  ["isolation_forest", "Isolation forest"],
  ["lof", "Local outlier factor"],
  ["one_class_svm", "One-class SVM"],
  ["autoencoder", "Autoencoder (neural network)"],
];

/** Dataset, input columns and one optional "role" column (colour, known groups or known anomalies). */
function useDatasetForm(roleNumericOnly = false) {
  const [datasetId, setDatasetId] = useState("");
  const [dataset, setDataset] = useState<Dataset>();
  const [features, setFeatures] = useState<string[]>([]);
  const [role, setRole] = useState("");
  const cols = columnsOf(dataset);
  const pick = (id: string, d: Dataset | undefined) => {
    setDatasetId(id);
    setDataset(d);
    setRole("");
    setFeatures(columnsOf(d).filter((c) => usable(c, d?.rows ?? 0) && (!roleNumericOnly || c.type === "number")).map((c) => c.name));
  };
  const pickRole = (v: string) => {
    setRole(v);
    if (v) setFeatures((f) => f.filter((x) => x !== v));
  };
  return { datasetId, dataset, cols, features, setFeatures, role, pickRole, pick };
}

function Shell({ tab, form, view, empty }: { tab: Tab; form: (a: ReturnType<typeof useAnalysis>) => React.ReactNode; view: (r: unknown) => React.ReactNode; empty: React.ReactNode }) {
  const a = useAnalysis(PLUGINS[tab], `${tab}_job`);
  return (
    <div className="grid gap-10 lg:grid-cols-[21rem_1fr]">
      <aside><section className="space-y-5 rounded-xl border border-line bg-surface p-5">{form(a)}</section></aside>
      <section className="min-w-0">
        <RunPicker a={a} label="Run" />
        <RunStatus a={a} empty={empty} />
        {a.result ? view(a.result) : null}
      </section>
    </div>
  );
}

function RunButton({ a, disabled, label }: { a: ReturnType<typeof useAnalysis>; disabled: boolean; label: string }) {
  return (
    <>
      {a.start.error && <p className="text-sm text-danger">{a.start.error.message}</p>}
      <Button variant="primary" className="w-full" disabled={disabled || a.start.isPending || a.active} type="submit">
        {a.active ? "Running…" : label}
      </Button>
    </>
  );
}

function QualityTab() {
  const f = useDatasetForm();
  const [scaling, setScaling] = useState<"standard" | "minmax" | "none">("standard");
  return (
    <Shell tab="quality" view={(r) => <ReductionView result={r as ReductionResult} />}
      empty={<><h2 className="font-semibold">No analysis yet</h2><p className="mt-1 max-w-xl text-sm text-ink-2">Choose a dataset to see missing values, ranges and correlations per column, and a principal component analysis with a 2-D map of the rows.</p></>}
      form={(a) => (
        <form noValidate className="space-y-5" onSubmit={(e) => { e.preventDefault(); a.run({ dataset_id: f.datasetId, features: f.features, color_by: f.role || null, scaling }); }}>
          <h2 className="font-semibold">Data quality and PCA</h2>
          <DatasetSelect value={f.datasetId} onChange={f.pick} />
          {f.dataset && (
            <>
              <ColumnPicker columns={f.cols} rows={f.dataset.rows} selected={f.features} onChange={f.setFeatures} disabled={f.role ? [f.role] : []} />
              <SelectField label="Colour the map by (optional)" value={f.role} onChange={f.pickRole}
                options={[["", "Nothing"], ...f.cols.filter((c) => c.type !== "empty").map((c): [string, string] => [c.name, c.name])]} />
              <SelectField label="Scaling" value={scaling} onChange={setScaling}
                options={[["standard", "Standardise (recommended for PCA)"], ["minmax", "Min-max (0 to 1)"], ["none", "None"]]} />
            </>
          )}
          <RunButton a={a} disabled={!f.datasetId || f.features.length === 0} label="Analyse" />
        </form>
      )} />
  );
}

function ClusteringTab() {
  const f = useDatasetForm();
  const [algs, setAlgs] = useState(CLUSTERING.map(([k]) => k));
  const [ks, setKs] = useState("2, 3, 4, 5, 6");
  const [nums, setNums] = useState({ runs: 10, seed: 1 });
  const kValues = ks.split(/[\s,;]+/).map(Number).filter((v) => Number.isInteger(v) && v >= 2 && v <= 30);
  return (
    <Shell tab="clustering" view={(r) => <ClusteringView result={r as ClusteringResult} />}
      empty={<><h2 className="font-semibold">No clustering yet</h2><p className="mt-1 max-w-xl text-sm text-ink-2">Group rows (fields, samples, sensors) by similarity. Every algorithm and number of clusters runs on the same seeded subsamples, so you see how good and how stable each grouping is.</p></>}
      form={(a) => (
        <form noValidate className="space-y-5" onSubmit={(e) => { e.preventDefault(); a.run({ dataset_id: f.datasetId, features: f.features, compare_with: f.role || null, algorithms: algs, k_values: kValues, ...nums }); }}>
          <h2 className="font-semibold">Clustering</h2>
          <DatasetSelect value={f.datasetId} onChange={f.pick} />
          {f.dataset && (
            <>
              <ColumnPicker columns={f.cols} rows={f.dataset.rows} selected={f.features} onChange={f.setFeatures} disabled={f.role ? [f.role] : []} />
              <SelectField label="Compare with known groups (optional)" value={f.role} onChange={f.pickRole}
                hint="For example soil type or crop: measures how well the clusters match it. The column is not used for clustering."
                options={[["", "Nothing"], ...f.cols.filter((c) => c.type === "text" || (c.unique ?? 99) <= 20).map((c): [string, string] => [c.name, c.name])]} />
              <fieldset>
                <legend className="text-xs text-ink-3">Algorithms</legend>
                <div className="mt-2 space-y-1.5">
                  {CLUSTERING.map(([k, label]) => (
                    <label key={k} className="flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={algs.includes(k)} onChange={() => setAlgs((x) => (x.includes(k) ? x.filter((y) => y !== k) : CLUSTERING.map(([c]) => c).filter((c) => c === k || x.includes(c))))} />
                      {label}
                    </label>
                  ))}
                </div>
              </fieldset>
              <label className="block text-sm">
                <span className="mb-1 block text-xs text-ink-3">Numbers of clusters to try</span>
                <input value={ks} onChange={(e) => setKs(e.target.value)} className="w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm" />
              </label>
              <div className="grid grid-cols-2 gap-3">
                <NumField label="Subsamples" value={nums.runs} min={2} max={50} onChange={(v) => setNums((n) => ({ ...n, runs: v }))} hint="10 or more for tests" />
                <NumField label="Seed" value={nums.seed} min={0} onChange={(v) => setNums((n) => ({ ...n, seed: v }))} />
              </div>
            </>
          )}
          <RunButton a={a} disabled={!f.datasetId || f.features.length === 0 || algs.length === 0 || kValues.length === 0} label="Compare clusterings" />
        </form>
      )} />
  );
}

function AnomalyTab() {
  const f = useDatasetForm(true);
  const [dets, setDets] = useState(DETECTORS.map(([k]) => k));
  const [share, setShare] = useState(5);
  const [nums, setNums] = useState({ runs: 10, seed: 1 });
  return (
    <Shell tab="anomaly" view={(r) => <AnomalyView result={r as AnomalyResult} />}
      empty={<><h2 className="font-semibold">No anomaly detection yet</h2><p className="mt-1 max-w-xl text-sm text-ink-2">Find unusual readings, such as stuck or spiking sensors. If a column marks known faults, the detectors are scored against it; otherwise they are compared by how stable and consistent they are.</p></>}
      form={(a) => (
        <form noValidate className="space-y-5" onSubmit={(e) => { e.preventDefault(); a.run({ dataset_id: f.datasetId, features: f.features, label_column: f.role || null, detectors: dets, contamination: share > 0 ? share / 100 : null, ...nums }); }}>
          <h2 className="font-semibold">Anomaly detection</h2>
          <DatasetSelect value={f.datasetId} onChange={f.pick} />
          {f.dataset && (
            <>
              <ColumnPicker columns={f.cols} rows={f.dataset.rows} selected={f.features} onChange={f.setFeatures} disabled={f.role ? [f.role] : []} numericOnly />
              <SelectField label="Column marking known anomalies (optional)" value={f.role} onChange={f.pickRole}
                hint="Values like 1/0, yes/no, fault/normal."
                options={[["", "None"], ...f.cols.filter((c) => (c.unique ?? 99) <= 6).map((c): [string, string] => [c.name, c.name])]} />
              <fieldset>
                <legend className="text-xs text-ink-3">Detectors</legend>
                <div className="mt-2 space-y-1.5">
                  {DETECTORS.map(([k, label]) => (
                    <label key={k} className="flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={dets.includes(k)} onChange={() => setDets((x) => (x.includes(k) ? x.filter((y) => y !== k) : DETECTORS.map(([c]) => c).filter((c) => c === k || x.includes(c))))} />
                      {label}
                    </label>
                  ))}
                </div>
              </fieldset>
              <div className="grid grid-cols-3 gap-3">
                <NumField label="Flag (%)" value={share} min={0} max={50} step={0.5} onChange={setShare} hint="0: own rule" />
                <NumField label="Subsamples" value={nums.runs} min={2} max={50} onChange={(v) => setNums((n) => ({ ...n, runs: v }))} />
                <NumField label="Seed" value={nums.seed} min={0} onChange={(v) => setNums((n) => ({ ...n, seed: v }))} />
              </div>
            </>
          )}
          <RunButton a={a} disabled={!f.datasetId || f.features.length === 0 || dets.length === 0} label="Compare detectors" />
        </form>
      )} />
  );
}

export default function Processing() {
  const [search, setSearch] = useSearchParams();
  const t = search.get("tab");
  const tab: Tab = t === "clustering" || t === "anomaly" ? t : "quality";
  return (
    <div>
      <PageHeader
        title="Data processing lab"
        lead="Check data quality, reduce dimensions, group similar rows and find unusual readings in your registered datasets, comparing algorithms on identical seeded subsamples."
      />
      <TabBar tabs={[["quality", "Data quality and PCA"], ["clustering", "Clustering"], ["anomaly", "Anomaly detection"]]} value={tab}
        onChange={(k) => setSearch(k === "quality" ? {} : { tab: k })} />
      {tab === "quality" && <QualityTab />}
      {tab === "clustering" && <ClusteringTab />}
      {tab === "anomaly" && <AnomalyTab />}
    </div>
  );
}
