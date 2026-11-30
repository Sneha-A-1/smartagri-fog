import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useJob, useJobResult, useJobs, useStartJob } from "@/api/hooks";
import { type AuraEvaluationResult, AuraEvaluationView } from "@/components/AuraResults";
import { Button } from "@/components/Button";
import { PageHeader } from "@/components/PageHeader";
import { ProgressBar } from "@/components/ProgressBar";
import { minWorkloads, type SweepResult, SweepView } from "@/components/SweepResults";
import { cn } from "@/lib/cn";
import { formatTime } from "@/lib/format";

const PLUGIN = "simulation:aura_evaluation";

const SCENARIOS: [string, string][] = [
  ["normal", "Normal load with data freshness"],
  ["monsoon_burst", "Monsoon burst"],
  ["heat_wave", "Heat wave"],
  ["cloud_disconnection", "Cloud disconnection"],
  ["fog_failure", "Fog server failure"],
];

const ALGORITHMS: { group: string; items: [string, string][] }[] = [
  {
    group: "AURA and its ablations",
    items: [
      ["aura", "AURA (proposed)"],
      ["aura_noaoi", "without AoI"],
      ["aura_noreserve", "without reservation"],
      ["aura_staticreserve", "with static reservation"],
      ["aura_noreliability", "without reliability"],
      ["aura_singletier", "single tier"],
    ],
  },
  {
    group: "Baselines",
    items: [
      ["mct", "MCT"],
      ["mct@aura", "MCT with AURA's queue"],
      ["edge_ward", "Edge-ward"],
      ["cloud_only", "Cloud-only"],
      ["least_loaded", "Least loaded"],
      ["round_robin", "Round Robin"],
      ["min_min", "Min-Min (batch)"],
      ["nsga2", "NSGA-II (batch)"],
      ["dqn", "DQN (learned, slow: trains per scenario)"],
      ["ppo", "PPO (learned, slow: trains per scenario)"],
    ],
  },
];

const DEFAULT_ALGS = ["aura", "aura_noaoi", "aura_noreserve", "aura_staticreserve", "aura_noreliability", "aura_singletier",
  "mct", "mct@aura", "edge_ward", "cloud_only", "least_loaded", "min_min", "nsga2"];

function AuraPanel() {
  const [search, setSearch] = useSearchParams();
  const { data: jobs } = useJobs();
  const start = useStartJob();
  const [scenarios, setScenarios] = useState(SCENARIOS.map(([k]) => k));
  const [algs, setAlgs] = useState(DEFAULT_ALGS);
  const [nums, setNums] = useState({ replications: 5, duration_s: 1800, intensity: 100, base_seed: 1 });
  const mine = (jobs ?? []).filter((j) => j.plugin_id === PLUGIN);
  const jobId = search.get("job") ?? mine[0]?.id ?? "";
  const { data: job } = useJob(jobId);
  const { data: result } = useJobResult(jobId, job?.status === "succeeded" && !!job.has_result);
  const active = job?.status === "running" || job?.status === "queued";
  const runs = scenarios.length * algs.length * nums.replications;
  const toggle = (list: string[], set: (v: string[]) => void, key: string, order: string[]) =>
    set(list.includes(key) ? list.filter((x) => x !== key) : order.filter((x) => x === key || list.includes(x)));
  const allAlgKeys = ALGORITHMS.flatMap((g) => g.items.map(([k]) => k));
  const go = () =>
    start.mutate({ plugin_id: PLUGIN, params: { scenarios, algorithms: algs, ...nums } }, { onSuccess: (j) => setSearch({ job: j.id }) });

  return (
    <div>
      <div className="grid gap-10 lg:grid-cols-[20rem_1fr]">
        <aside className="space-y-6">
          <section className="rounded-xl border border-line bg-surface p-5">
            <h2 className="font-semibold">New evaluation</h2>
            <fieldset className="mt-4">
              <legend className="text-xs text-ink-3">Scenarios</legend>
              <div className="mt-2 space-y-1.5">
                {SCENARIOS.map(([k, n]) => (
                  <label key={k} className="flex items-center gap-2 text-sm">
                    <input type="checkbox" checked={scenarios.includes(k)} onChange={() => toggle(scenarios, setScenarios, k, SCENARIOS.map(([x]) => x))} />
                    {n}
                  </label>
                ))}
              </div>
            </fieldset>
            {ALGORITHMS.map((g) => (
              <fieldset key={g.group} className="mt-5">
                <legend className="text-xs text-ink-3">{g.group}</legend>
                <div className="mt-2 space-y-1.5">
                  {g.items.map(([k, n]) => (
                    <label key={k} className="flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={algs.includes(k)} disabled={k === "aura"}
                        onChange={() => toggle(algs, setAlgs, k, allAlgKeys)} />
                      {n}
                    </label>
                  ))}
                </div>
              </fieldset>
            ))}
            <div className="mt-5 grid grid-cols-2 gap-3">
              {([["replications", "Workloads per scenario", "30 for a paper"], ["duration_s", "Simulated time (s)", ""],
                ["intensity", "Workload intensity", "100 = busy season"], ["base_seed", "Seed", ""]] as const).map(([k, l, hint]) => (
                <label key={k} className="block text-sm">
                  <span className="mb-1 block text-xs text-ink-3">{l}</span>
                  <input type="number" value={nums[k]} onChange={(e) => setNums((n) => ({ ...n, [k]: Number(e.target.value) }))}
                    className="w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm" />
                  {hint && <span className="mt-0.5 block text-[11px] text-ink-3">{hint}</span>}
                </label>
              ))}
            </div>
            {start.error && <p className="mt-3 text-sm text-danger">{start.error.message}</p>}
            <Button variant="primary" className="mt-5 w-full" disabled={start.isPending || active || scenarios.length === 0 || algs.length < 2} onClick={go}>
              {active ? "Evaluation running…" : `Run evaluation (${runs.toLocaleString()} simulations)`}
            </Button>
            <p className="mt-2 text-[11px] text-ink-3">
              The defaults take roughly 30–60 minutes on a laptop. For 30 workloads, run it overnight from the command line (see
              docs/aura.md).
            </p>
          </section>
          <p className="text-xs text-ink-3">
            The algorithm is described on its <Link to="/algorithms/scheduler:aura" className="text-accent hover:underline">catalogue page</Link>;
            the scenarios in docs/scenarios.md.
          </p>
        </aside>
        <section className="min-w-0">
          {mine.length > 1 && (
            <label className="mb-6 flex items-center gap-2 text-sm text-ink-2">
              Evaluation
              <select value={jobId} onChange={(e) => setSearch({ job: e.target.value })} className="rounded-lg border border-line bg-surface px-2 py-1 text-sm">
                {mine.map((j) => (
                  <option key={j.id} value={j.id}>{formatTime(j.created_at)}, {j.status}</option>
                ))}
              </select>
            </label>
          )}
          {!jobId && (
            <div className="rounded-xl border border-dashed border-line p-8">
              <h2 className="font-semibold">No evaluation yet</h2>
              <p className="mt-1 max-w-xl text-sm text-ink-2">
                Choose scenarios and algorithms, then run. Results appear here with hypothesis verdicts, per-scenario tables and
                charts, AURA's reservation timeline and sample decisions.
              </p>
            </div>
          )}
          {job && active && (
            <div className="max-w-xl">
              <ProgressBar value={job.progress} status={job.status} />
              <p className="mt-2 text-sm text-ink-2">{job.message}</p>
            </div>
          )}
          {job?.error ? <p className="text-sm text-danger">{String(job.error)}</p> : null}
          {result ? <AuraEvaluationView result={result as AuraEvaluationResult} /> : null}
        </section>
      </div>
    </div>
  );
}

const SWEEP_PLUGIN = "simulation:sweep";
const SCENARIO_PARAMS: [string, string, string][] = [
  ["farms", "Farms (scalability)", "1, 2, 4, 8, 16"],
  ["intensity", "Workload intensity (load)", "20, 60, 100, 140"],
  ["fog_nodes", "Fog servers", "1, 2, 4"],
  ["window_s", "Batch window (s)", "1, 2, 5, 10"],
  ["wan_bandwidth_mbps", "Cloud link bandwidth (Mbit/s)", "5, 10, 50"],
  ["mtbf_edge_s", "Edge mean time between failures (s)", "600, 1800, 3600"],
];
const PLACEMENT_PARAMS: [string, string, string][] = [
  ["static_share", "AURA static reservation share", "0.3, 0.45, 0.6"],
  ["kappa", "AURA warning weight κ", "0, 1, 3, 6"],
  ["r_max", "AURA largest reservation", "0.3, 0.6, 0.9"],
  ["budget", "Optimiser evaluation budget", "100, 300, 1000"],
];
const SWEEP_METRICS: [string, string][] = [
  ["urgent_deadline_success_rate", "Urgent deadlines met"],
  ["deadline_success_rate", "All deadlines met"],
  ["aoi_violation_rate", "Stale decisions"],
  ["decision_value_pct", "Decision value"],
  ["p95_response_s", "95th percentile response"],
  ["energy_dynamic_j", "Dynamic energy"],
  ["cost", "Cloud cost"],
  ["autonomy_ratio", "Autonomy ratio"],
];

function SweepPanel() {
  const [search, setSearch] = useSearchParams();
  const { data: jobs } = useJobs();
  const start = useStartJob();
  const [target, setTarget] = useState<"scenario" | "placement">("scenario");
  const [parameter, setParameter] = useState("farms");
  const [values, setValues] = useState("1, 2, 4, 8");
  const [stress, setStress] = useState("normal");
  const [algs, setAlgs] = useState(["aura", "mct", "edge_ward", "least_loaded"]);
  const [reference, setReference] = useState("aura");
  const [metrics, setMetrics] = useState(["urgent_deadline_success_rate", "aoi_violation_rate", "energy_dynamic_j", "cost"]);
  const [nums, setNums] = useState({ replications: 10, duration_s: 900, intensity: 60, base_seed: 1 });
  const mine = (jobs ?? []).filter((j) => j.plugin_id === SWEEP_PLUGIN);
  const jobId = search.get("job") ?? mine[0]?.id ?? "";
  const { data: job } = useJob(jobId);
  const { data: result } = useJobResult(jobId, job?.status === "succeeded" && !!job.has_result);
  const active = job?.status === "running" || job?.status === "queued";
  const options = target === "scenario" ? SCENARIO_PARAMS : PLACEMENT_PARAMS;
  const parsed = values.split(",").map((v) => v.trim()).filter(Boolean).map((v) => (Number.isNaN(Number(v)) ? v : Number(v)));
  const allAlgKeys = ALGORITHMS.flatMap((g) => g.items.map(([k]) => k));
  const toggle = (list: string[], set: (v: string[]) => void, key: string, order: string[]) =>
    set(list.includes(key) ? list.filter((x) => x !== key) : order.filter((x) => x === key || list.includes(x)));
  const go = () =>
    start.mutate(
      { plugin_id: SWEEP_PLUGIN, params: { target, parameter, values: parsed, stress, algorithms: algs, reference: algs.includes(reference) ? reference : null, metrics, ...nums } },
      { onSuccess: (j) => setSearch({ tab: "sweep", job: j.id }) },
    );
  const pick = (k: string) => {
    setParameter(k);
    setValues(options.find((o) => o[0] === k)?.[2] ?? "");
  };
  const selectCls = "w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm";

  return (
    <div className="grid gap-10 lg:grid-cols-[20rem_1fr]">
      <aside>
        <section className="rounded-xl border border-line bg-surface p-5">
          <h2 className="font-semibold">New sweep</h2>
          <p className="mt-1 text-xs text-ink-3">Vary one setting and see how every algorithm responds: scalability, load, or a policy parameter.</p>
          <div className="mt-4 space-y-3">
            <label className="block text-sm">
              <span className="mb-1 block text-xs text-ink-3">What to vary</span>
              <select className={selectCls} value={target} onChange={(e) => {
                const t = e.target.value as "scenario" | "placement";
                setTarget(t);
                const first = (t === "scenario" ? SCENARIO_PARAMS : PLACEMENT_PARAMS)[0];
                setParameter(first[0]);
                setValues(first[2]);
              }}>
                <option value="scenario">A scenario setting</option>
                <option value="placement">A parameter of the algorithms</option>
              </select>
            </label>
            <label className="block text-sm">
              <span className="mb-1 block text-xs text-ink-3">Setting</span>
              <select className={selectCls} value={parameter} onChange={(e) => pick(e.target.value)}>
                {options.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
            </label>
            <label className="block text-sm">
              <span className="mb-1 block text-xs text-ink-3">Values, separated by commas</span>
              <input className={selectCls} value={values} onChange={(e) => setValues(e.target.value)} />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block text-xs text-ink-3">Scenario</span>
              <select className={selectCls} value={stress} onChange={(e) => setStress(e.target.value)}>
                {SCENARIOS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                <option value="none">Original workload (no data freshness)</option>
              </select>
            </label>
          </div>
          {ALGORITHMS.map((g) => (
            <fieldset key={g.group} className="mt-5">
              <legend className="text-xs text-ink-3">{g.group}</legend>
              <div className="mt-2 space-y-1.5">
                {g.items.map(([k, n]) => (
                  <label key={k} className="flex items-center gap-2 text-sm">
                    <input type="checkbox" checked={algs.includes(k)} onChange={() => toggle(algs, setAlgs, k, allAlgKeys)} />
                    {n}
                  </label>
                ))}
              </div>
            </fieldset>
          ))}
          <label className="mt-4 block text-sm">
            <span className="mb-1 block text-xs text-ink-3">Test the others against</span>
            <select className={selectCls} value={reference} onChange={(e) => setReference(e.target.value)}>
              <option value="">No tests</option>
              {algs.map((a) => <option key={a} value={a}>{ALGORITHMS.flatMap((g) => g.items).find(([k]) => k === a)?.[1] ?? a}</option>)}
            </select>
          </label>
          <fieldset className="mt-5">
            <legend className="text-xs text-ink-3">Measures</legend>
            <div className="mt-2 space-y-1.5">
              {SWEEP_METRICS.map(([k, n]) => (
                <label key={k} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={metrics.includes(k)} onChange={() => toggle(metrics, setMetrics, k, SWEEP_METRICS.map(([x]) => x))} />
                  {n}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="mt-5 grid grid-cols-2 gap-3">
            {([["replications", "Workloads per value"], ["duration_s", "Simulated time (s)"], ["intensity", "Intensity"], ["base_seed", "Seed"]] as const)
              .filter(([k]) => !(target === "scenario" && k === parameter))
              .map(([k, l]) => (
                <label key={k} className="block text-sm">
                  <span className="mb-1 block text-xs text-ink-3">{l}</span>
                  <input type="number" value={nums[k]} onChange={(e) => setNums((n) => ({ ...n, [k]: Number(e.target.value) }))} className={selectCls} />
                </label>
              ))}
          </div>
          {reference && nums.replications < minWorkloads(algs.length) && (
            <p className="mt-3 text-xs text-ink-2">
              With {algs.length - 1} comparisons, the tests need at least {minWorkloads(algs.length)} workloads per value to reach
              significance; use 10 or more.
            </p>
          )}
          {start.error && <p className="mt-3 text-sm text-danger">{start.error.message}</p>}
          <Button variant="primary" className="mt-5 w-full" disabled={start.isPending || active || algs.length === 0 || parsed.length < 2 || metrics.length === 0} onClick={go}>
            {active ? "Sweep running…" : `Run sweep (${(parsed.length * algs.length * nums.replications).toLocaleString()} simulations)`}
          </Button>
        </section>
      </aside>
      <section className="min-w-0">
        {mine.length > 1 && (
          <label className="mb-6 flex items-center gap-2 text-sm text-ink-2">
            Sweep
            <select value={jobId} onChange={(e) => setSearch({ tab: "sweep", job: e.target.value })} className="rounded-lg border border-line bg-surface px-2 py-1 text-sm">
              {mine.map((j) => <option key={j.id} value={j.id}>{formatTime(j.created_at)}, {j.status}</option>)}
            </select>
          </label>
        )}
        {!jobId && (
          <div className="rounded-xl border border-dashed border-line p-8">
            <h2 className="font-semibold">No sweep yet</h2>
            <p className="mt-1 max-w-xl text-sm text-ink-2">
              For example, vary Farms over 1, 2, 4, 8 to see how the algorithms and the simulator scale, or AURA's static reservation
              share to compare it with anticipatory reservation.
            </p>
          </div>
        )}
        {job && active && (
          <div className="max-w-xl">
            <ProgressBar value={job.progress} status={job.status} />
            <p className="mt-2 text-sm text-ink-2">{job.message}</p>
          </div>
        )}
        {job?.error ? <p className="text-sm text-danger">{String(job.error)}</p> : null}
        {result ? <SweepView result={result as SweepResult} /> : null}
      </section>
    </div>
  );
}

export default function Evaluation() {
  const [search, setSearch] = useSearchParams();
  const tab = search.get("tab") === "sweep" ? "sweep" : "aura";
  return (
    <div>
      <PageHeader
        title="Performance evaluation"
        lead="Evaluate AURA against its ablations and the baselines on every stress scenario, and sweep one setting at a time for scalability and sensitivity studies."
      />
      <div className="mb-8 flex gap-1 border-b border-line" role="tablist">
        {([["aura", "AURA evaluation"], ["sweep", "Parameter sweep"]] as const).map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setSearch(k === "sweep" ? { tab: k } : {})}
            className={cn("-mb-px border-b-2 px-3 py-2 text-sm", tab === k ? "border-accent text-ink" : "border-transparent text-ink-2 hover:text-ink")}>
            {label}
          </button>
        ))}
      </div>
      {tab === "sweep" ? <SweepPanel /> : <AuraPanel />}
    </div>
  );
}
