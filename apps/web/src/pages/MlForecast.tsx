import { useState } from "react";
import { usePlugins } from "@/api/hooks";
import {
  ColumnPicker, columnsOf, type Dataset, DatasetSelect, NumField, RunPicker, RunStatus, SelectField, useAnalysis,
} from "@/components/AnalysisKit";
import { Button } from "@/components/Button";
import { type ForecastResult, ForecastResultsView } from "@/components/ForecastResults";

const PLUGIN = "analysis:forecasting";

/** [key, label, plugin id, on by default] */
const MODELS: [string, string, string, boolean][] = [
  ["persistence", "Persistence (baseline)", "forecaster:persistence", true],
  ["ridge", "Ridge regression on the window", "forecaster:ridge", true],
  ["lightgbm", "LightGBM on the window", "forecaster:lightgbm", true],
  ["xgboost", "XGBoost on the window", "forecaster:xgboost", false],
  ["mlp", "Neural network (MLP) on the window", "forecaster:mlp", true],
  ["lstm", "LSTM", "deep_model:lstm", true],
  ["gru", "GRU", "deep_model:gru", true],
  ["transformer", "Transformer", "deep_model:transformer", true],
];

export function ForecastPanel() {
  const a = useAnalysis(PLUGIN);
  const { data: plugins } = usePlugins();
  const runnable = (id: string) => plugins?.find((p) => p.id === id)?.status === "implemented";
  const deepMissing = plugins !== undefined && !runnable("deep_model:lstm");
  const [datasetId, setDatasetId] = useState("");
  const [dataset, setDataset] = useState<Dataset>();
  const [dateCol, setDateCol] = useState("");
  const [target, setTarget] = useState("");
  const [group, setGroup] = useState("");
  const [inputs, setInputs] = useState<string[]>([]);
  const [models, setModels] = useState(MODELS.filter((m) => m[3]).map((m) => m[0]));
  const [nums, setNums] = useState({ lookback: 30, horizon: 7, test_years: 3, seed: 1 });
  const cols = columnsOf(dataset);
  const chosen = models.filter((k) => runnable(MODELS.find((m) => m[0] === k)![2]));
  const deepChosen = chosen.filter((k) => ["lstm", "gru", "transformer"].includes(k)).length;

  const pickDataset = (id: string, d: Dataset | undefined) => {
    setDatasetId(id);
    setDataset(d);
    const c = columnsOf(d);
    setDateCol(c.find((x) => x.type === "datetime")?.name ?? "");
    setTarget("");
    setGroup("");
    setInputs([]);
  };
  const pickTarget = (t: string) => {
    setTarget(t);
    setInputs(cols.filter((c) => c.type === "number" && c.name !== t && c.name !== group).map((c) => c.name));
  };
  const toggle = (k: string) => setModels((m) => (m.includes(k) ? m.filter((x) => x !== k) : MODELS.map((x) => x[0]).filter((x) => x === k || m.includes(x))));
  const set = (k: keyof typeof nums) => (v: number) => setNums((n) => ({ ...n, [k]: v }));
  const go = () => a.run({ dataset_id: datasetId, date_column: dateCol, target, group_column: group || null, inputs, models: chosen, ...nums });

  return (
    <div className="grid gap-10 lg:grid-cols-[21rem_1fr]">
      <aside className="space-y-6">
        <form noValidate className="space-y-5 rounded-xl border border-line bg-surface p-5" onSubmit={(e) => { e.preventDefault(); go(); }}>
          <h2 className="font-semibold">New forecast comparison</h2>
          <DatasetSelect value={datasetId} onChange={pickDataset} />
          {dataset && (
            <>
              <SelectField label="Date column" value={dateCol} onChange={setDateCol}
                options={[["", "Choose…"], ...cols.filter((c) => c.type === "datetime").map((c): [string, string] => [c.name, c.name])]}
                hint="One row per day (per series). Missing days are gaps, never filled in." />
              <SelectField label="Column to forecast" value={target} onChange={pickTarget}
                options={[["", "Choose…"], ...cols.filter((c) => c.type === "number").map((c): [string, string] => [c.name, c.name])]} />
              <SelectField label="Separate series by (optional)" value={group} onChange={(g) => { setGroup(g); setInputs((x) => x.filter((c) => c !== g)); }}
                options={[["", "One series"], ...cols.filter((c) => c.type === "text" && c.name !== target).map((c): [string, string] => [c.name, c.name])]}
                hint="For example a site or field column." />
              {target && (
                <ColumnPicker columns={cols} rows={dataset.rows} selected={inputs} onChange={setInputs} numericOnly disabled={[target, group, dateCol]}
                  legend="Other columns the models may read (past values only)" />
              )}
            </>
          )}
          {target && (
            <>
              <fieldset>
                <legend className="text-xs text-ink-3">Models</legend>
                <div className="mt-2 space-y-1.5">
                  {MODELS.map(([k, label, id]) => (
                    <label key={k} className="flex items-center gap-2 text-sm">
                      <input type="checkbox" disabled={plugins !== undefined && !runnable(id)} checked={chosen.includes(k)} onChange={() => toggle(k)} />
                      <span className={plugins !== undefined && !runnable(id) ? "text-ink-3" : ""}>{label}</span>
                    </label>
                  ))}
                </div>
                {deepMissing && (
                  <p className="mt-2 rounded-lg bg-surface-2 p-2 text-[11px] text-ink-2">
                    The LSTM, GRU and Transformer need PyTorch. Stop the app, run <code>uv sync --group deep</code> once (about 200 MB), and start it again.
                  </p>
                )}
              </fieldset>
              <div className="grid grid-cols-2 gap-3">
                <NumField label="Days of history" value={nums.lookback} min={2} max={365} onChange={set("lookback")} />
                <NumField label="Days ahead" value={nums.horizon} min={1} max={60} onChange={set("horizon")} />
                <NumField label="Test years" value={nums.test_years} min={1} max={10} onChange={set("test_years")} hint="The last years, one at a time" />
                <NumField label="Seed" value={nums.seed} min={0} onChange={set("seed")} />
              </div>
            </>
          )}
          {a.start.error && <p className="text-sm text-danger">{a.start.error.message}</p>}
          <Button type="submit" variant="primary" className="w-full" disabled={!dateCol || !target || chosen.length === 0 || a.start.isPending || a.active}>
            {a.active ? "Comparison running…" : target ? `Compare ${chosen.length} models over ${nums.test_years} test years` : "Compare forecasters"}
          </Button>
          <p className="text-[11px] text-ink-3">
            Each test year is forecast by models trained only on earlier years.
            {deepChosen > 0 ? " The deep models train on the CPU: on the six-site sample, expect a few minutes per deep model and test year on a laptop." : ""}
          </p>
        </form>
      </aside>
      <section className="min-w-0">
        <RunPicker a={a} label="Comparison" />
        <RunStatus a={a} empty={
          <>
            <h2 className="font-semibold">No forecast comparison yet</h2>
            <p className="mt-1 max-w-xl text-sm text-ink-2">
              Choose a dataset with a date column and the series to forecast, such as soil moisture. A real sample from NASA POWER for six
              Indian districts is in <code className="text-xs">docs/data/samples/nasa-power-india/daily.csv</code>; register it on the Data
              acquisition page first.
            </p>
          </>
        } />
        {a.result ? <ForecastResultsView result={a.result as ForecastResult} /> : null}
      </section>
    </div>
  );
}
