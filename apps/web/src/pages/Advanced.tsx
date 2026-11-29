import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ColumnPicker, columnsOf, type Dataset, DatasetSelect, NumField, RunPicker, RunStatus, SelectField, TabBar, useAnalysis, usable,
} from "@/components/AnalysisKit";
import { Button } from "@/components/Button";
import { type FederatedResult, FederatedView } from "@/components/FederatedResults";
import { type XaiResult, XaiGlobalView } from "@/components/XaiResults";
import { useMlModels } from "@/api/hooks";
import { OriginBadge } from "@/components/StatusBadge";
import { cn } from "@/lib/cn";
import { PageHeader } from "@/components/PageHeader";

const PLUGIN = "analysis:federated";
type Tab = "federated" | "xai" | "remote";

const STRATEGIES: [string, string][] = [
  ["centralised", "Centralised (all raw data to the cloud; reference)"],
  ["local", "Each farm alone (reference)"],
  ["fedavg", "FedAvg"],
  ["fedprox", "FedProx"],
  ["hierfavg", "Hierarchical FedAvg through fog nodes"],
];

function FederatedTab() {
  const a = useAnalysis(PLUGIN);
  const [datasetId, setDatasetId] = useState("");
  const [dataset, setDataset] = useState<Dataset>();
  const [target, setTarget] = useState("");
  const [features, setFeatures] = useState<string[]>([]);
  const [partition, setPartition] = useState<"dirichlet" | "iid" | "column">("dirichlet");
  const [farmColumn, setFarmColumn] = useState("");
  const [strategies, setStrategies] = useState(STRATEGIES.map(([k]) => k));
  const [model, setModel] = useState<"logistic" | "mlp">("logistic");
  const [n, setN] = useState({ farms: 10, alpha: 0.5, rounds: 30, local_epochs: 2, runs: 10, seed: 1 });
  const [adv, setAdv] = useState({ lr: 0.1, client_fraction: 1, fog_nodes: 3, period: 5, mu: 0.01, farm_mbps: 2, backhaul_mbps: 20, edge_gflops: 1, cloud_gflops: 50 });
  const cols = columnsOf(dataset);
  const rows = dataset?.rows ?? 0;
  const classCols = cols.filter((c) => c.type === "text" || (c.type === "number" && (c.unique ?? 99) <= 10));
  const resetFeatures = (t: string, farm: string) => setFeatures(cols.filter((c) => c.name !== t && c.name !== farm && usable(c, rows)).map((c) => c.name));
  const toggle = (k: string) => setStrategies((x) => (x.includes(k) ? x.filter((y) => y !== k) : STRATEGIES.map(([s]) => s).filter((s) => s === k || x.includes(s))));
  const farm = partition === "column" ? farmColumn : "";
  const go = () => a.run({
    dataset_id: datasetId, target, features, partition, partition_column: farm || null, farms: n.farms, alpha: n.alpha, strategies, model,
    rounds: n.rounds, local_epochs: n.local_epochs, runs: n.runs, seed: n.seed, lr: adv.lr, client_fraction: adv.client_fraction, fog_nodes: adv.fog_nodes,
    farm_mbps: adv.farm_mbps, backhaul_mbps: adv.backhaul_mbps, edge_gflops: adv.edge_gflops, cloud_gflops: adv.cloud_gflops,
    strategy_params: { fedprox: { mu: adv.mu }, hierfavg: { period: adv.period } },
  });
  const set = <K extends keyof typeof n>(k: K) => (v: number) => setN((x) => ({ ...x, [k]: v }));
  const setA = <K extends keyof typeof adv>(k: K) => (v: number) => setAdv((x) => ({ ...x, [k]: v }));
  return (
    <div className="grid gap-10 lg:grid-cols-[22rem_1fr]">
      <aside>
        <form className="space-y-5 rounded-xl border border-line bg-surface p-5" onSubmit={(e) => { e.preventDefault(); go(); }}>
          <h2 className="font-semibold">Federated learning across farms</h2>
          <DatasetSelect value={datasetId} onChange={(id, d) => { setDatasetId(id); setDataset(d); setTarget(""); setFeatures([]); setFarmColumn(""); }} />
          {dataset && (
            <>
              <SelectField label="Class to predict" value={target} onChange={(t) => { setTarget(t); resetFeatures(t, farm); }}
                options={[["", "Choose…"], ...classCols.map((c): [string, string] => [c.name, c.name])]} />
              <SelectField label="How rows are split across farms" value={partition} onChange={(v) => { setPartition(v); if (v !== "column") resetFeatures(target, ""); }}
                options={[["dirichlet", "Uneven class mix (non-IID, realistic)"], ["iid", "Evenly at random (IID)"], ["column", "One farm per value of a column"]]} />
              {partition === "column" && (
                <SelectField label="Column naming the farm" value={farmColumn} onChange={(v) => { setFarmColumn(v); resetFeatures(target, v); }}
                  options={[["", "Choose…"], ...cols.filter((c) => c.name !== target && (c.unique ?? 999) <= 100).map((c): [string, string] => [c.name, c.name])]} />
              )}
              {partition !== "column" && (
                <div className="grid grid-cols-2 gap-3">
                  <NumField label="Farms" value={n.farms} min={2} max={100} onChange={set("farms")} />
                  {partition === "dirichlet" && <NumField label="Unevenness α" value={n.alpha} min={0.05} step={0.05} onChange={set("alpha")} hint="0.1 very uneven, 100 even" />}
                </div>
              )}
              {target && <ColumnPicker columns={cols} rows={rows} selected={features} onChange={setFeatures} disabled={[target, farm].filter(Boolean)} />}
              <fieldset>
                <legend className="text-xs text-ink-3">Strategies</legend>
                <div className="mt-2 space-y-1.5">
                  {STRATEGIES.map(([k, label]) => <label key={k} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={strategies.includes(k)} onChange={() => toggle(k)} />{label}</label>)}
                </div>
              </fieldset>
              <SelectField label="Model" value={model} onChange={setModel} options={[["logistic", "Softmax regression (small, fast)"], ["mlp", "Neural network (MLP, 32 hidden units)"]]} />
              <div className="grid grid-cols-2 gap-3">
                <NumField label="Rounds" value={n.rounds} min={1} max={500} onChange={set("rounds")} />
                <NumField label="Local epochs" value={n.local_epochs} min={1} max={50} onChange={set("local_epochs")} />
                <NumField label="Runs" value={n.runs} min={1} max={50} onChange={set("runs")} hint="10 or more for tests" />
                <NumField label="Seed" value={n.seed} min={0} onChange={set("seed")} />
              </div>
              <details className="text-sm">
                <summary className="cursor-pointer text-xs text-ink-3">More settings and network assumptions</summary>
                <div className="mt-3 grid grid-cols-2 gap-3">
                  <NumField label="Learning rate" value={adv.lr} step={0.01} min={0.001} onChange={setA("lr")} />
                  <NumField label="Farms per round (share)" value={adv.client_fraction} step={0.1} min={0.1} max={1} onChange={setA("client_fraction")} />
                  <NumField label="Fog nodes" value={adv.fog_nodes} min={1} max={50} onChange={setA("fog_nodes")} />
                  <NumField label="Cloud sync every (rounds)" value={adv.period} min={1} max={100} onChange={setA("period")} />
                  <NumField label="FedProx μ" value={adv.mu} step={0.01} min={0} onChange={setA("mu")} />
                  <NumField label="Farm link (Mbit/s)" value={adv.farm_mbps} step={0.5} min={0.1} onChange={setA("farm_mbps")} />
                  <NumField label="Backhaul (Mbit/s)" value={adv.backhaul_mbps} min={0.1} onChange={setA("backhaul_mbps")} />
                  <NumField label="Farm device (GFLOP/s)" value={adv.edge_gflops} step={0.1} min={0.01} onChange={setA("edge_gflops")} />
                  <NumField label="Cloud (GFLOP/s)" value={adv.cloud_gflops} min={1} onChange={setA("cloud_gflops")} />
                </div>
                <p className="mt-2 text-[11px] text-ink-3">Speeds only affect the estimated times, not accuracy or traffic.</p>
              </details>
            </>
          )}
          {a.start.error && <p className="text-sm text-danger">{a.start.error.message}</p>}
          <Button type="submit" variant="primary" className="w-full"
            disabled={!target || features.length === 0 || strategies.length === 0 || (partition === "column" && !farmColumn) || a.start.isPending || a.active}>
            {a.active ? "Running…" : `Compare ${strategies.length} strategies`}
          </Button>
        </form>
      </aside>
      <section className="min-w-0">
        <RunPicker a={a} label="Run" />
        <RunStatus a={a} empty={
          <>
            <h2 className="font-semibold">No federated run yet</h2>
            <p className="mt-1 max-w-xl text-sm text-ink-2">
              Split one of your datasets across simulated farms and compare training a shared model without moving raw data (FedAvg, FedProx, hierarchical
              through fog nodes) against pooling everything in the cloud and against each farm training alone.
            </p>
          </>
        } />
        {a.result ? <FederatedView result={a.result as FederatedResult} /> : null}
      </section>
    </div>
  );
}

function XaiTab() {
  const a = useAnalysis("analysis:explain_model");
  const { data: models } = useMlModels();
  const list = (models ?? []).filter((m) => m.input === "table");
  const [chosen, setChosen] = useState("");
  const m = list.find((x) => x.id === chosen) ?? list[0];
  const [n, setN] = useState({ rows: 60, background: 30 });
  if (list.length === 0) {
    return (
      <div className="max-w-2xl rounded-xl border border-dashed border-line p-8">
        <h2 className="font-semibold">No saved models to explain yet</h2>
        <p className="mt-1 text-sm text-ink-2">
          Save a model version in the Machine learning lab first (Compare models, then "Save version"). A single prediction is explained right on the
          lab's Model versions tab; this tab explains a model across many rows. For crop-health models, open a diagnosis on the Crop health page.
        </p>
      </div>
    );
  }
  return (
    <div className="grid gap-10 lg:grid-cols-[22rem_1fr]">
      <aside>
        <form className="space-y-5 rounded-xl border border-line bg-surface p-5" onSubmit={(e) => {
          e.preventDefault();
          if (m) a.run({ ...m.params, model: m.model_key, rows: n.rows, background: n.background });
        }}>
          <h2 className="font-semibold">Explain a saved model</h2>
          <ul className="divide-y divide-line rounded-lg border border-line">
            {list.map((x) => (
              <li key={x.id}>
                <button type="button" onClick={() => setChosen(x.id)} className={cn("block w-full p-2.5 text-left", m?.id === x.id && "bg-accent-soft/50")}>
                  <span className="block text-sm font-medium">{x.name} <span className="text-ink-3">v{x.version}</span></span>
                  <span className="flex items-center gap-1.5 text-xs text-ink-2"><OriginBadge origin={x.data_origin} />{x.model_name} · {x.target}</span>
                </button>
              </li>
            ))}
          </ul>
          <div className="grid grid-cols-2 gap-3">
            <NumField label="Rows explained" value={n.rows} min={5} max={500} onChange={(v) => setN((x) => ({ ...x, rows: v }))} />
            <NumField label="Reference rows" value={n.background} min={5} max={200} onChange={(v) => setN((x) => ({ ...x, background: v }))} />
          </div>
          <p className="text-[11px] text-ink-3">Exact for up to 10 inputs; each explained row needs (2 to the power of the inputs) × reference rows predictions, so keep these small for slow models such as SVM.</p>
          {a.start.error && <p className="text-sm text-danger">{a.start.error.message}</p>}
          <Button type="submit" variant="primary" className="w-full" disabled={!m || a.start.isPending || a.active}>{a.active ? "Explaining…" : "Explain this model"}</Button>
        </form>
      </aside>
      <section className="min-w-0">
        <RunPicker a={a} label="Explanation" />
        <RunStatus a={a} empty={<><h2 className="font-semibold">No explanation yet</h2><p className="mt-1 max-w-xl text-sm text-ink-2">Choose a saved model and click Explain. You get which inputs matter, in which direction, and how predictions change as each important input varies.</p></>} />
        {a.result ? <XaiGlobalView result={a.result as XaiResult} /> : null}
      </section>
    </div>
  );
}

function Planned({ title, text }: { title: string; text: string }) {
  return (
    <div className="max-w-2xl rounded-xl border border-dashed border-line p-8">
      <p className="text-xs text-ink-3">Planned</p>
      <h2 className="mt-1 font-semibold">{title}</h2>
      <p className="mt-1 text-sm text-ink-2">{text}</p>
    </div>
  );
}

export default function Advanced() {
  const [search, setSearch] = useSearchParams();
  const t = search.get("tab");
  const tab: Tab = t === "xai" || t === "remote" ? t : "federated";
  return (
    <div>
      <PageHeader title="Advanced modules" lead="Research modules beyond the core platform: federated learning and explainable AI work now; remote sensing is planned." />
      <TabBar tabs={[["federated", "Federated learning"], ["xai", "Explainable AI"], ["remote", "Remote sensing"]]} value={tab} onChange={(k) => setSearch(k === "federated" ? {} : { tab: k })} />
      {tab === "federated" && <FederatedTab />}
      {tab === "xai" && <XaiTab />}
      {tab === "remote" && <Planned title="Remote sensing (Phase 7c)" text="Vegetation indices such as NDVI from satellite images you download (for example Sentinel-2), summarised per field and compared with field data, plus profiling of models on edge devices." />}
    </div>
  );
}
