import { useState } from "react";
import { useImageDatasets } from "@/api/hooks";
import {
  ColumnPicker, columnsOf, type Dataset, DatasetSelect, NumField, RunPicker, RunStatus, SelectField, TabBar, useAnalysis, usable,
} from "@/components/AnalysisKit";
import { Button } from "@/components/Button";
import { type EdgeResult, EdgeView } from "@/components/EdgeResults";
import { guessTask, MODELS, type Task } from "@/pages/MlLab";

const COMPRESSIBLE = new Set(["logistic_regression", "ridge", "random_forest", "knn", "mlp"]);
const EDGE_DEFAULT: Record<Task, string[]> = {
  classification: ["logistic_regression", "decision_tree", "random_forest", "hist_gradient_boosting", "knn", "mlp"],
  regression: ["ridge", "decision_tree", "random_forest", "hist_gradient_boosting", "knn", "mlp"],
};
const IMAGE_DEFAULT = ["logistic_regression", "random_forest", "hist_gradient_boosting", "mlp"];

type DeviceForm = { on: boolean; name: string; ram_mb: string; storage_mb: string; latency_ms: string; slowdown: number; slowdown_source: "none" | "measured" | "assumed" };

function DeviceFields({ d, set }: { d: DeviceForm; set: (d: DeviceForm) => void }) {
  const text = (label: string, k: "name" | "ram_mb" | "storage_mb" | "latency_ms", placeholder: string) => (
    <label className="block text-xs text-ink-3">{label}
      <input value={d[k]} placeholder={placeholder} inputMode={k === "name" ? "text" : "decimal"} onChange={(e) => set({ ...d, [k]: e.target.value })}
        className="mt-1 w-full rounded-lg border border-line bg-surface px-2 py-1.5 text-sm text-ink" />
    </label>
  );
  return (
    <fieldset className="space-y-3">
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={d.on} onChange={(e) => set({ ...d, on: e.target.checked })} />Check against a device's limits</label>
      {d.on && (
        <div className="space-y-3">
          {text("Device", "name", "Raspberry Pi 4, 2 GB")}
          <div className="grid grid-cols-3 gap-2">
            {text("Memory (MB)", "ram_mb", "512")}
            {text("Storage (MB)", "storage_mb", "50")}
            {text("Max time (ms)", "latency_ms", "100")}
          </div>
          <div className="grid grid-cols-2 gap-3">
            <NumField label="Slower than this computer (×)" value={d.slowdown} min={0.01} step="any" onChange={(v) => set({ ...d, slowdown: v, slowdown_source: v === 1 ? "none" : d.slowdown_source === "none" ? "assumed" : d.slowdown_source })} />
            <SelectField label="That factor is" value={d.slowdown_source} onChange={(v) => set({ ...d, slowdown_source: v })}
              options={d.slowdown === 1 ? [["none", "not used"]] : [["measured", "measured on the device"], ["assumed", "my assumption"]]} />
          </div>
          <p className="text-[11px] text-ink-3">To measure it: run <code>uv run smartagri edge calibrate</code> on the device and here, and divide the two <code>sklearn_predict_ms</code> values.</p>
        </div>
      )}
    </fieldset>
  );
}

function deviceParam(d: DeviceForm) {
  if (!d.on) return null;
  const n = (s: string) => (s.trim() ? Number(s) : null);
  return { name: d.name, ram_mb: n(d.ram_mb), storage_mb: n(d.storage_mb), latency_ms: n(d.latency_ms), slowdown: d.slowdown, slowdown_source: d.slowdown === 1 ? "none" : d.slowdown_source };
}

export function EdgeTab() {
  const tab = useAnalysis("analysis:edge_profile");
  const img = useAnalysis("analysis:edge_profile_images", "ijob");
  const [source, setSource] = useState<"table" | "photos">("table");
  const a = source === "table" ? tab : img;
  const [datasetId, setDatasetId] = useState("");
  const [dataset, setDataset] = useState<Dataset>();
  const [target, setTarget] = useState("");
  const [features, setFeatures] = useState<string[]>([]);
  const [imageId, setImageId] = useState("");
  const { data: collections } = useImageDatasets();
  const [models, setModels] = useState<Record<Task | "photos", string[]>>({ ...EDGE_DEFAULT, photos: IMAGE_DEFAULT });
  const [nums, setNums] = useState({ folds: 5, repeats: 2, rounds: 5, calls: 100, seed: 1, photos: 40 });
  const [compress, setCompress] = useState(true);
  const [device, setDevice] = useState<DeviceForm>({ on: false, name: "", ram_mb: "", storage_mb: "", latency_ms: "", slowdown: 1, slowdown_source: "none" });
  const cols = columnsOf(dataset);
  const task: Task = guessTask(cols.find((c) => c.name === target));
  const group = source === "photos" ? "photos" : task;
  const options = MODELS[source === "photos" ? "classification" : task].filter(([k]) => k !== "majority" && k !== "mean");
  const chosen = models[group];
  const toggle = (k: string) => setModels((m) => ({ ...m, [group]: m[group].includes(k) ? m[group].filter((x) => x !== k) : options.map(([x]) => x).filter((x) => x === k || m[group].includes(x)) }));
  const ready = chosen.length > 0 && (source === "table" ? !!datasetId && !!target && features.length > 0 : !!imageId);
  const go = () => {
    const common = { models: chosen, folds: nums.folds, repeats: nums.repeats, rounds: nums.rounds, calls: nums.calls, seed: nums.seed, compress, device: deviceParam(device) };
    if (source === "table") tab.run({ ...common, dataset_id: datasetId, target, task, features });
    else img.run({ ...common, image_dataset_id: imageId, photos: nums.photos });
  };
  return (
    <div className="grid gap-10 lg:grid-cols-[22rem_1fr]">
      <aside>
        <form noValidate className="space-y-5 rounded-xl border border-line bg-surface p-5" onSubmit={(e) => { e.preventDefault(); go(); }}>
          <h2 className="font-semibold">Profile models for the edge</h2>
          <div className="-mb-3"><TabBar tabs={[["table", "Table dataset"], ["photos", "Leaf photos"]]} value={source} onChange={setSource} /></div>
          {source === "table" ? (
            <>
              <DatasetSelect value={datasetId} onChange={(id, d) => { setDatasetId(id); setDataset(d); setTarget(""); setFeatures([]); }} />
              {dataset && (
                <SelectField label="Column to predict" value={target}
                  onChange={(t) => { setTarget(t); setFeatures(cols.filter((c) => c.name !== t && usable(c, dataset.rows)).map((c) => c.name)); }}
                  options={[["", "Choose…"], ...cols.filter((c) => c.type !== "empty" && c.type !== "datetime").map((c): [string, string] => [c.name, c.name])]} />
              )}
              {dataset && target && <ColumnPicker columns={cols} rows={dataset.rows} selected={features} onChange={setFeatures} disabled={[target]} />}
            </>
          ) : (
            <>
              <SelectField label="Photo collection" value={imageId} onChange={setImageId}
                options={[["", (collections ?? []).length ? "Choose…" : "None yet: add one on the Crop health page"], ...(collections ?? []).map((c): [string, string] => [c.id, c.name])]} />
              <NumField label="Photos timed through the measurement steps" value={nums.photos} min={5} max={500} onChange={(v) => setNums({ ...nums, photos: v })} />
            </>
          )}
          <fieldset>
            <legend className="text-xs text-ink-3">Models {source === "table" && target ? `(${task})` : ""}</legend>
            <div className="mt-2 space-y-1.5">
              {options.map(([k, label]) => (
                <label key={k} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={chosen.includes(k)} onChange={() => toggle(k)} />
                  <span>{label}{COMPRESSIBLE.has(k) && <span className="ml-1 text-[11px] text-ink-3">· has smaller versions</span>}</span>
                </label>
              ))}
            </div>
          </fieldset>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={compress} onChange={(e) => setCompress(e.target.checked)} />Also profile smaller versions</label>
          <details className="text-sm">
            <summary className="cursor-pointer text-xs text-ink-3">Accuracy and timing settings</summary>
            <div className="mt-3 grid grid-cols-2 gap-3">
              <NumField label="Folds" value={nums.folds} min={2} max={20} onChange={(v) => setNums({ ...nums, folds: v })} />
              <NumField label="Repetitions" value={nums.repeats} min={1} max={20} onChange={(v) => setNums({ ...nums, repeats: v })} />
              <NumField label="Timing rounds" value={nums.rounds} min={2} max={20} onChange={(v) => setNums({ ...nums, rounds: v })} />
              <NumField label="Calls per round" value={nums.calls} min={10} max={2000} onChange={(v) => setNums({ ...nums, calls: v })} />
              <NumField label="Seed" value={nums.seed} min={0} onChange={(v) => setNums({ ...nums, seed: v })} />
            </div>
          </details>
          <DeviceFields d={device} set={setDevice} />
          {a.start.error && <p className="text-sm text-danger">{a.start.error.message}</p>}
          <Button type="submit" variant="primary" className="w-full" disabled={!ready || a.start.isPending || a.active}>{a.active ? "Profiling…" : "Profile"}</Button>
          <p className="text-[11px] text-ink-3">Timings are measured on this computer; close other heavy programs for steadier numbers. A run takes about a minute.</p>
        </form>
      </aside>
      <section className="min-w-0">
        <RunPicker a={a} label="Profile" />
        <RunStatus a={a} empty={
          <>
            <h2 className="font-semibold">No profile yet</h2>
            <p className="mt-1 max-w-xl text-sm text-ink-2">
              Will a model run on a farm's edge device? This measures each model's accuracy, file size, time per prediction and memory on this computer, and
              tries smaller versions: lower-precision weights for linear models and neural networks, fewer trees for random forests, fewer stored points for
              k-nearest neighbours, with their accuracy checked on the same folds as the full model. For leaf photos it also times every step from photo to
              measurements.
            </p>
          </>
        } />
        {a.result ? <EdgeView result={a.result as EdgeResult} /> : null}
      </section>
    </div>
  );
}
