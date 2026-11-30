import { useState } from "react";
import { NumField, RunPicker, RunStatus, SelectField, useAnalysis } from "@/components/AnalysisKit";
import { Button } from "@/components/Button";
import { PageHeader } from "@/components/PageHeader";
import { optionLabel } from "@/components/SchemaForm";
import { type TraceResult, TraceView } from "@/components/TraceResults";

export const TRACE_PLUGIN = "simulation:decision_trace";
const ALGS = ["aura", "mct", "edge_ward", "least_loaded", "min_min", "cloud_only", "nsga2", "dqn", "random"];
const STRESS = ["cloud_disconnection", "monsoon_burst", "heat_wave", "fog_failure", "normal", "none"] as const;
type Stress = (typeof STRESS)[number];

export function TraceForm({ a }: { a: ReturnType<typeof useAnalysis> }) {
  const [stress, setStress] = useState<Stress>("cloud_disconnection");
  const [algs, setAlgs] = useState(["aura", "mct", "edge_ward"]);
  const [n, setN] = useState({ farms: 4, fog_nodes: 2, intensity: 60, duration_s: 1200, traced_tasks: 200, seed: 1 });
  const set = <K extends keyof typeof n>(k: K) => (v: number) => setN((x) => ({ ...x, [k]: v }));
  const toggle = (k: string) => setAlgs((x) => (x.includes(k) ? x.filter((y) => y !== k) : x.length >= 4 ? x : ALGS.filter((s) => s === k || x.includes(s))));
  return (
    <form noValidate className="space-y-5 rounded-xl border border-line bg-surface p-5" onSubmit={(e) => { e.preventDefault(); a.run({ stress, algorithms: algs, ...n }); }}>
      <h2 className="font-semibold">Trace a simulation</h2>
      <SelectField label="Scenario" value={stress} onChange={setStress} options={STRESS.map((s): [Stress, string] => [s, optionLabel(s)])} />
      <fieldset>
        <legend className="text-xs text-ink-3">Algorithms (up to 4; the first two are compared task by task)</legend>
        <div className="mt-2 space-y-1.5">
          {ALGS.map((k) => (
            <label key={k} className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={algs.includes(k)} onChange={() => toggle(k)} disabled={!algs.includes(k) && algs.length >= 4} />
              {optionLabel(k)}
            </label>
          ))}
        </div>
      </fieldset>
      <div className="grid grid-cols-2 gap-3">
        <NumField label="Farms" value={n.farms} min={1} max={200} onChange={set("farms")} />
        <NumField label="Fog servers" value={n.fog_nodes} min={1} max={50} onChange={set("fog_nodes")} />
        <NumField label="Load intensity" value={n.intensity} min={1} max={200} onChange={set("intensity")} />
        <NumField label="Duration (s)" value={n.duration_s} min={60} max={86400} onChange={set("duration_s")} />
        <NumField label="Traced tasks" value={n.traced_tasks} min={20} max={3000} onChange={set("traced_tasks")} />
        <NumField label="Seed" value={n.seed} min={0} onChange={set("seed")} />
      </div>
      {a.start.error && <p className="text-sm text-danger">{a.start.error.message}</p>}
      <Button type="submit" variant="primary" className="w-full" disabled={algs.length === 0 || a.start.isPending || a.active}>{a.active ? "Simulating…" : "Run and trace"}</Button>
      <p className="text-[11px] text-ink-3">One run per algorithm on the same workload. Tracing records decisions and loads without changing the results. For statistics, use Performance evaluation.</p>
    </form>
  );
}

export default function Scheduling() {
  const a = useAnalysis(TRACE_PLUGIN);
  return (
    <div>
      <PageHeader title="Scheduling" lead="See why each scheduler placed tasks where it did: the candidate nodes it weighed at the moment of decision, what happened to the task, and how two schedulers differ on the same tasks." />
      <div className="grid gap-10 lg:grid-cols-[21rem_1fr]">
        <aside><TraceForm a={a} /></aside>
        <section className="min-w-0">
          <RunPicker a={a} label="Run" />
          <RunStatus a={a} empty={<><h2 className="font-semibold">No traced run yet</h2><p className="mt-1 max-w-xl text-sm text-ink-2">Choose a scenario and up to four schedulers. The cloud-disconnection scenario shows AURA's decisions most clearly.</p></>} />
          {a.result ? <TraceView result={a.result as TraceResult} /> : null}
        </section>
      </div>
    </div>
  );
}
