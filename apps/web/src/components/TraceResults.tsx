/** Decision trace and resource timeline of a simulation (Scheduling and Resources pages). */
import { useMemo, useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { heat, Notes, SERIES } from "@/components/AnalysisKit";
import { fmt } from "@/components/SimulationResults";
import { OriginBadge } from "@/components/StatusBadge";
import { cn } from "@/lib/cn";

type Candidate = Record<string, number | string | null> & { node: string; layer: string };
type Attempt = { time_s: number; mode: string; chosen?: string[]; rule?: string; candidates?: Candidate[]; window_tasks?: number; eligible?: number };
type Decision = {
  task: number; class: string; priority: string; urgent: boolean; source: string; arrival_s: number; deadline_s: number; fresh_deadline_s: number;
  length_mi: number; attempts: Attempt[];
  outcome: { status: string; reason: string; node: string | null; response_s: number | null; deadline_met: boolean; fresh: boolean; replicas: number };
};
type NodeSeries = { id: string; layer: string; cores: number; utilization: number; tasks_done: number; energy_j: number; failures: number; availability: number; util: number[]; queue: number[]; down: number[]; power_w: number[] };
type Run = {
  placement: string; discipline: string; rule: string; batch_rule: string | null; metrics: Record<string, number | null>;
  decisions: Decision[];
  decision_summary: { traced: number; online: number; batch: number; chose_fastest_share: number | null; mean_extra_s_when_not_fastest: number | null; late_at_decision_share: number | null; median_estimate_error_s?: number | null; estimate_checked?: number; deadline_met_share: number | null };
  timeline: { bin_s: number; horizon_s: number; nodes: NodeSeries[]; links: { link: string; kind: string; bandwidth_mbps: number | null; mbps: number[]; total_mb: number; peak_share: number | null }[] };
  gantt: { start_s: number; end_s: number; truncated?: boolean; bars: { node: string; task: number; class: string; urgent: boolean; start_s: number; end_s: number; interrupted: boolean; met: boolean | null }[] };
  sample_every: number;
};
export type TraceResult = {
  kind: "simulation.trace";
  data_origin: string;
  params: { stress: string; farms: number; fog_nodes: number; intensity: number; duration_s: number; seed: number; traced_tasks: number };
  names: Record<string, string>;
  algorithms: string[];
  scenario_events: { kind: string; label: string; start_s: number; end_s: number; detail: string }[];
  runs: Record<string, Run>;
  comparison: { a: string; b: string; tasks: number; counts: { both: number; only_a: number; only_b: number; neither: number }; differing: { task: number; class: string; priority: string; a_node: string; b_node: string; a_response_s: number | null; b_response_s: number | null; deadline_s: number; a_met: boolean }[] } | null;
  notes: string[];
};

const pct = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${(100 * v).toFixed(0)}%`);
const LAYER_ORDER: Record<string, number> = { cloud: 0, fog: 1, edge: 2, iot: 3 };

const COLS: Record<string, string> = {
  layer: "Layer", score: "Score", finish_in_s: "Est. delivery in (s)", success_probability: "Success prob.", value: "Value", energy_penalty: "Energy penalty",
  cost_penalty: "Cost penalty", backlog_s: "Backlog (s)", free_cores: "Free cores", latency_ms: "Latency (ms)",
};

export function TraceHeader({ r }: { r: TraceResult }) {
  const p = r.params;
  return (
    <section>
      <p className="flex max-w-3xl flex-wrap items-center gap-2 text-sm text-ink-2">
        <OriginBadge origin={r.data_origin} /> Scenario {p.stress.replace(/_/g, " ")}, {p.farms} farms, {p.fog_nodes} fog nodes, intensity {p.intensity}, {p.duration_s} s, seed {p.seed}.
        One run per algorithm on the same workload: it shows behaviour, not statistics.
      </p>
      {r.scenario_events.length > 0 && (
        <p className="mt-1 text-xs text-ink-3">Events: {r.scenario_events.map((e) => `${e.label} ${fmt(e.start_s)}–${fmt(e.end_s)} s`).join("; ")}.</p>
      )}
    </section>
  );
}

export function TraceSummary({ r }: { r: TraceResult }) {
  const metrics: [string, string, (v: number | null) => string][] = [
    ["deadline_success_rate", "Deadlines met", (v) => (v === null ? "–" : `${fmt(v)}%`)],
    ["urgent_deadline_success_rate", "Urgent met", (v) => (v === null ? "–" : `${fmt(v)}%`)],
    ["mean_response_s", "Mean response", (v) => (v === null ? "–" : `${fmt(v)} s`)],
    ["energy_dynamic_j", "Dynamic energy", (v) => (v === null ? "–" : `${fmt(v)} J`)],
  ];
  const c = r.comparison;
  return (
    <section className="space-y-6">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-ink-3">
            <tr className="border-b border-line">
              <th className="py-1.5 pr-3 font-normal">Algorithm</th>
              {metrics.map(([k, l]) => <th key={k} className="py-1.5 pr-3 font-normal">{l}</th>)}
              <th className="py-1.5 pr-3 font-normal">Took earliest estimate</th>
              <th className="py-1.5 pr-3 font-normal">Estimated late</th>
              <th className="py-1.5 pr-3 font-normal">Estimate error</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line tabular-nums [&_td]:whitespace-nowrap">
            {r.algorithms.map((a) => {
              const run = r.runs[a];
              const s = run.decision_summary;
              return (
                <tr key={a}>
                  <td className="py-1.5 pr-3" title={`${run.rule} Queue order: ${run.discipline}.`}>{r.names[a]}</td>
                  {metrics.map(([k, , f]) => <td key={k} className="py-1.5 pr-3">{f(run.metrics[k] ?? null)}</td>)}
                  <td className="py-1.5 pr-3">{pct(s.chose_fastest_share)} <span className="text-xs text-ink-3">of {s.online}</span></td>
                  <td className="py-1.5 pr-3">{pct(s.late_at_decision_share)}</td>
                  <td className="py-1.5 pr-3">{s.median_estimate_error_s == null ? "–" : `${s.median_estimate_error_s > 0 ? "+" : ""}${s.median_estimate_error_s.toFixed(1)} s`}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
        <p className="mt-2 max-w-3xl text-xs text-ink-3">
        "Took earliest estimate": share of traced online decisions that picked the node with the earliest estimated delivery. "Estimated late": when the decision was made, by the policy's own
        estimate (the shared estimate for policies without one), the chosen node would deliver after the task's freshness bound. "Estimate error": median of estimated
        minus actual response for tasks that ran once where they were placed; a positive value means the estimate was pessimistic. The shared estimate spreads
        all committed work over every core, so it overstates waiting when cores are idle; compare these columns with what actually happened before reading much
        into them.
      </p>
      {c && (
        <div>
          <h3 className="text-sm font-medium">Same {c.tasks} tasks, two algorithms</h3>
          <div className="mt-2 flex flex-wrap gap-3 text-sm">
            {[["Met by both", c.counts.both], [`Only ${r.names[c.a]}`, c.counts.only_a], [`Only ${r.names[c.b]}`, c.counts.only_b], ["Missed by both", c.counts.neither]].map(([l, v]) => (
              <div key={String(l)} className="rounded-lg border border-line bg-surface px-3 py-2"><p className="text-xs text-ink-3">{l}</p><p className="text-lg font-semibold tabular-nums">{v}</p></div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}

function CandidateTable({ a, outcomeNode }: { a: Attempt; outcomeNode: string | null }) {
  const rows = a.candidates ?? [];
  const keys = rows.length ? Object.keys(rows[0]).filter((k) => k !== "node" && k !== "deadline_in_s") : [];
  return (
    <div className="overflow-x-auto">
      <table className="text-xs">
        <thead className="text-left text-ink-3">
          <tr className="border-b border-line"><th className="py-1 pr-3 font-normal">Node</th>{keys.map((k) => <th key={k} className="py-1 pr-3 font-normal">{COLS[k] ?? k}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-line tabular-nums">
          {rows.map((c) => {
            const chosen = a.chosen?.includes(c.node);
            return (
              <tr key={c.node} className={cn(chosen && "bg-accent-soft/60 font-medium")}>
                <td className="py-1 pr-3">{c.node}{chosen && <span className="ml-1 text-[10px] text-accent">chosen</span>}{c.node === outcomeNode && !chosen && <span className="ml-1 text-[10px] text-ink-3">ran here</span>}</td>
                {keys.map((k) => <td key={k} className="py-1 pr-3">{typeof c[k] === "number" ? fmt(c[k] as number) : String(c[k] ?? "–")}</td>)}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function DecisionExplorer({ r }: { r: TraceResult }) {
  const [alg, setAlg] = useState(r.algorithms[0]);
  const [filter, setFilter] = useState<"all" | "urgent" | "missed" | "differs">("all");
  const run = r.runs[alg];
  const others = r.algorithms.filter((a) => a !== alg);
  const byTask = useMemo(() => Object.fromEntries(others.map((o) => [o, Object.fromEntries(r.runs[o].decisions.map((d) => [d.task, d]))])), [r, others]);
  const list = run.decisions.filter((d) => {
    if (filter === "urgent") return d.urgent;
    if (filter === "missed") return !d.outcome.deadline_met;
    if (filter === "differs") return others.some((o) => byTask[o][d.task] && byTask[o][d.task].outcome.deadline_met !== d.outcome.deadline_met);
    return true;
  });
  const [sel, setSel] = useState<number | null>(null);
  const d = list.find((x) => x.task === sel) ?? list[0];
  return (
    <section>
      <h3 className="font-semibold">Why each task went where it did</h3>
      <p className="mt-1 max-w-3xl text-sm text-ink-2">Every {run.sample_every}th task was traced (the same tasks for every algorithm). Choose a task to see the candidate nodes the policy weighed at that moment, and what happened.</p>
      <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
        <select value={alg} onChange={(e) => { setAlg(e.target.value); setSel(null); }} className="rounded-md border border-line bg-surface px-2 py-1" aria-label="Algorithm">
          {r.algorithms.map((a) => <option key={a} value={a}>{r.names[a]}</option>)}
        </select>
        {(["all", "urgent", "missed", ...(others.length ? ["differs"] : [])] as const).map((f) => (
          <button key={f} onClick={() => { setFilter(f as typeof filter); setSel(null); }}
            className={cn("rounded-full border px-2.5 py-0.5 text-xs", filter === f ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-2")}>
            {f === "all" ? `All (${run.decisions.length})` : f === "urgent" ? "Urgent" : f === "missed" ? "Missed deadline" : "Outcome differs"}
          </button>
        ))}
      </div>
      <div className="mt-4 grid gap-6 2xl:grid-cols-[minmax(0,26rem)_1fr]">
        <div className="max-h-[32rem] overflow-auto rounded-lg border border-line">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-surface text-left text-ink-3">
              <tr className="border-b border-line"><th className="px-2 py-1.5 font-normal">Task</th><th className="px-2 py-1.5 font-normal">Class</th><th className="px-2 py-1.5 font-normal">Node</th><th className="px-2 py-1.5 font-normal">Response</th><th className="px-2 py-1.5 font-normal">Met</th></tr>
            </thead>
            <tbody className="divide-y divide-line tabular-nums">
              {list.map((x) => (
                <tr key={x.task} onClick={() => setSel(x.task)} className={cn("cursor-pointer hover:bg-surface-2", d?.task === x.task && "bg-accent-soft/60")}>
                  <td className="px-2 py-1">{x.task}<span className="ml-1 text-ink-3">@{fmt(x.arrival_s)}s</span></td>
                  <td className="px-2 py-1">{x.class.replace(/_/g, " ")}{x.urgent && <span className="ml-1 text-[10px] text-danger">urgent</span>}</td>
                  <td className="px-2 py-1">{x.outcome.node ?? "–"}</td>
                  <td className="px-2 py-1">{x.outcome.response_s === null ? "–" : `${fmt(x.outcome.response_s)} s`}</td>
                  <td className={cn("px-2 py-1", x.outcome.deadline_met ? "text-[var(--st-implemented)]" : "text-danger")}>{x.outcome.deadline_met ? "yes" : "no"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {d ? (
          <div className="min-w-0 space-y-4">
            <div>
              <h4 className="font-medium">Task {d.task}: {d.class.replace(/_/g, " ")} <span className="text-ink-3">({d.priority}{d.urgent ? ", urgent" : ""})</span></h4>
              <p className="mt-1 text-sm text-ink-2">
                From {d.source} at {fmt(d.arrival_s)} s; {fmt(d.length_mi)} MI; deadline {fmt(d.deadline_s)} s{d.fresh_deadline_s < d.deadline_s - 1e-6 ? `, but its data stays fresh only ${fmt(d.fresh_deadline_s)} s` : ""}.
              </p>
              <p className={cn("mt-1 text-sm", d.outcome.deadline_met ? "text-[var(--st-implemented)]" : "text-danger")}>
                Outcome: {d.outcome.status}{d.outcome.reason ? ` (${d.outcome.reason})` : ""} on {d.outcome.node ?? "no node"}, response {d.outcome.response_s === null ? "–" : `${fmt(d.outcome.response_s)} s`}: deadline {d.outcome.deadline_met ? "met" : "missed"}{d.outcome.replicas ? `, ${d.outcome.replicas} replica` : ""}.
              </p>
              {others.map((o) => {
                const od = byTask[o][d.task];
                return od ? <p key={o} className="text-xs text-ink-3">Under {r.names[o]}: {od.outcome.node ?? "no node"}, response {od.outcome.response_s === null ? "–" : `${fmt(od.outcome.response_s)} s`}, deadline {od.outcome.deadline_met ? "met" : "missed"}.</p> : null;
              })}
            </div>
            {d.attempts.map((a, i) => (
              <div key={i} className="rounded-lg border border-line bg-surface p-3">
                <p className="text-xs text-ink-3">{d.attempts.length > 1 ? `Attempt ${i + 1}: ` : ""}{a.mode} at {fmt(a.time_s)} s{a.window_tasks ? ` (window of ${a.window_tasks} tasks)` : ""}{a.eligible ? `, ${a.eligible} eligible nodes` : ""}</p>
                {a.rule && <p className="mt-0.5 text-sm">Rule: {a.rule}.</p>}
                {a.candidates && a.candidates.length > 0 && <div className="mt-2"><CandidateTable a={a} outcomeNode={d.outcome.node} /></div>}
              </div>
            ))}
          </div>
        ) : <p className="text-sm text-ink-3">No traced tasks match this filter.</p>}
      </div>
    </section>
  );
}

export function Gantt({ r, alg }: { r: TraceResult; alg: string }) {
  const g = r.runs[alg].gantt;
  const nodes = [...r.runs[alg].timeline.nodes].sort((a, b) => (LAYER_ORDER[a.layer] - LAYER_ORDER[b.layer]) || a.id.localeCompare(b.id, undefined, { numeric: true }));
  // One lane per core: give each bar the first lane free at its start (interval partitioning).
  const placed = useMemo(() => {
    const out: { bar: TraceResult["runs"][string]["gantt"]["bars"][number]; lane: number }[] = [];
    const lanesUsed = new Map<string, number>();
    for (const n of nodes) {
      const ends: number[] = [];
      const bars = g.bars.filter((b) => b.node === n.id).sort((a, b) => a.start_s - b.start_s);
      for (const b of bars) {
        let lane = ends.findIndex((e) => e <= b.start_s + 1e-9);
        if (lane < 0) { lane = ends.length; ends.push(b.end_s); } else ends[lane] = b.end_s;
        out.push({ bar: b, lane });
      }
      lanesUsed.set(n.id, Math.max(ends.length, 1));
    }
    return { out, lanesUsed };
  }, [g, nodes]);
  const LANE = 5, PAD = 6, W = 900, left = 120, top = 18;
  const offsets = new Map<string, number>();
  let y = top;
  for (const n of nodes) { offsets.set(n.id, y); y += placed.lanesUsed.get(n.id)! * LANE + PAD; }
  const H = y + 22;
  const x = (t: number) => left + ((t - g.start_s) / (g.end_s - g.start_s)) * (W - left - 8);
  const ticks = Array.from({ length: 7 }, (_, i) => g.start_s + (i * (g.end_s - g.start_s)) / 6);
  return (
    <div>
      <h3 className="text-sm font-medium">Tasks on each node, {fmt(g.start_s)}–{fmt(g.end_s)} s ({r.names[alg]})</h3>
      <p className="text-xs text-ink-3">One thin lane per busy core; urgent tasks in orange, others in blue; red outline: deadline missed; striped: cut off by a failure or outage.{g.truncated ? " Only the first 3000 task runs in this window are drawn; narrow the window to see the rest." : ""}</p>
      <div className="mt-2 overflow-x-auto">
        <svg viewBox={`0 0 ${W} ${H}`} className="min-w-[44rem] w-full" role="img" aria-label="Task timeline per node">
          <defs><pattern id="cut" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="2" height="4" fill="var(--surface)" /></pattern></defs>
          {ticks.map((t) => <g key={t}><line x1={x(t)} x2={x(t)} y1={top - 4} y2={H - 18} stroke="var(--line)" strokeDasharray="2 3" /><text x={x(t)} y={H - 5} fontSize="10" textAnchor="middle" fill="var(--ink-3)">{fmt(t)} s</text></g>)}
          {r.scenario_events.map((e) => e.end_s > g.start_s && e.start_s < g.end_s ? (
            <rect key={e.label} x={x(Math.max(e.start_s, g.start_s))} y={top - 4} width={Math.max(x(Math.min(e.end_s, g.end_s)) - x(Math.max(e.start_s, g.start_s)), 1)} height={H - top - 14} fill="var(--danger)" fillOpacity={0.05} />
          ) : null)}
          {nodes.map((n) => {
            const y0 = offsets.get(n.id)!, h = placed.lanesUsed.get(n.id)! * LANE;
            return <g key={n.id}><rect x={left} y={y0 - 1} width={W - left - 8} height={h + 2} fill="var(--surface-2)" /><text x={left - 6} y={y0 + h / 2 + 3} fontSize="10" textAnchor="end" fill="var(--ink-2)">{n.id}</text></g>;
          })}
          {placed.out.map(({ bar: b, lane }, k) => {
            const y0 = offsets.get(b.node);
            if (y0 === undefined) return null;
            const x0 = x(Math.max(b.start_s, g.start_s)), x1 = x(Math.min(b.end_s, g.end_s));
            const yy = y0 + lane * LANE;
            return (
              <g key={k}>
                <rect x={x0} y={yy} width={Math.max(x1 - x0, 0.8)} height={LANE - 1}
                  fill={b.urgent ? SERIES[1] : SERIES[0]} fillOpacity={0.85} stroke={b.met === false ? "var(--danger)" : "none"} strokeWidth={0.8}>
                  <title>{`Task ${b.task} (${b.class}) ${fmt(b.start_s)}–${fmt(b.end_s)} s${b.met === false ? ", deadline missed" : ""}${b.interrupted ? ", interrupted" : ""}`}</title>
                </rect>
                {b.interrupted && <rect x={x0} y={yy} width={Math.max(x1 - x0, 0.8)} height={LANE - 1} fill="url(#cut)" />}
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

export function ResourceTimeline({ r, alg }: { r: TraceResult; alg: string }) {
  const tl = r.runs[alg].timeline;
  const nodes = [...tl.nodes].sort((a, b) => (LAYER_ORDER[a.layer] - LAYER_ORDER[b.layer]) || a.id.localeCompare(b.id, undefined, { numeric: true }));
  const bins = nodes[0]?.util.length ?? 0;
  const layers = [...new Set(nodes.map((n) => n.layer))];
  const powerData = Array.from({ length: bins }, (_, i) => {
    const row: Record<string, number> = { t: Math.round((i + 0.5) * tl.bin_s) };
    for (const l of layers) row[l] = nodes.filter((n) => n.layer === l).reduce((s, n) => s + n.power_w[i], 0);
    return row;
  });
  const maxQ = Math.max(1, ...nodes.flatMap((n) => n.queue));
  const Heat = ({ title, values, scale, label }: { title: string; values: (n: NodeSeries) => number[]; scale: (v: number) => number; label: string }) => (
    <div>
      <h3 className="text-sm font-medium">{title}</h3>
      <p className="text-xs text-ink-3">{label}</p>
      <div className="mt-2 overflow-x-auto">
        <table className="text-[10px]" style={{ borderCollapse: "collapse" }}>
          <tbody>
            {nodes.map((n) => (
              <tr key={n.id}>
                <td className="whitespace-nowrap pr-2 text-ink-2">{n.id}</td>
                {values(n).map((v, i) => (
                  <td key={i} title={`${n.id}, ${fmt(i * tl.bin_s)}–${fmt((i + 1) * tl.bin_s)} s: ${fmt(v)}${n.down[i] > 0.5 ? " (down)" : ""}`}
                    style={{ width: 6, height: 14, padding: 0, ...(n.down[i] > 0.5 ? { background: "repeating-linear-gradient(45deg, var(--ink-3) 0 1px, transparent 1px 3px)" } : heat(scale(v))) }} />
                ))}
              </tr>
            ))}
            <tr><td /><td colSpan={bins} className="pt-1 text-ink-3">0 s → {fmt(tl.horizon_s)} s ({fmt(tl.bin_s)} s per cell)</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  );
  return (
    <div className="space-y-10">
      <section className="overflow-x-auto">
        <table className="text-sm">
          <thead className="text-left text-ink-3"><tr className="border-b border-line">{["Node", "Layer", "Cores", "Utilisation", "Tasks run", "Energy (J)", "Failures", "Available"].map((h) => <th key={h} className="py-1.5 pr-5 font-normal">{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-line tabular-nums">
            {nodes.map((n) => (
              <tr key={n.id}><td className="py-1 pr-5">{n.id}</td><td className="py-1 pr-5">{n.layer}</td><td className="py-1 pr-5">{n.cores}</td><td className="py-1 pr-5">{fmt(n.utilization)}%</td>
                <td className="py-1 pr-5">{n.tasks_done}</td><td className="py-1 pr-5">{fmt(n.energy_j)}</td><td className="py-1 pr-5">{n.failures}</td><td className="py-1 pr-5">{fmt(n.availability)}%</td></tr>
            ))}
          </tbody>
        </table>
      </section>
      <Heat title="Utilisation over time" values={(n) => n.util} scale={(v) => v} label="Share of the node's cores busy; darker is busier; hatched: node down." />
      <Heat title="Queue length over time" values={(n) => n.queue} scale={(v) => v / maxQ} label={`Tasks waiting (darkest = ${fmt(maxQ)}).`} />
      <section>
        <h3 className="text-sm font-medium">Power draw per layer</h3>
        <p className="text-xs text-ink-3">Idle power plus load-proportional power, summed over the layer's nodes (simulated).</p>
        <div className="mt-2 h-64">
          <ResponsiveContainer>
            <LineChart data={powerData} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
              <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" vertical={false} />
              <XAxis dataKey="t" tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)" unit=" s" />
              <YAxis tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)" width={48} unit=" W" />
              <Tooltip contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 }} formatter={(v) => `${fmt(Number(v))} W`} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              {layers.map((l, i) => <Line key={l} dataKey={l} stroke={SERIES[i]} strokeWidth={2} dot={false} isAnimationActive={false} />)}
            </LineChart>
          </ResponsiveContainer>
        </div>
      </section>
      {tl.links.length > 0 && (
        <section>
          <h3 className="text-sm font-medium">Busiest links</h3>
          <p className="text-xs text-ink-3">Average throughput per time step as a share of the link's bandwidth (the simulator does not model contention; see the simulation model notes).</p>
          <div className="mt-2 overflow-x-auto">
            <table className="text-[10px]" style={{ borderCollapse: "collapse" }}>
              <tbody>
                {tl.links.slice(0, 15).map((l) => (
                  <tr key={l.link}>
                    <td className="whitespace-nowrap pr-2 text-ink-2">{l.link} <span className="text-ink-3">{l.kind} {l.bandwidth_mbps ? `${fmt(l.bandwidth_mbps)} Mbit/s` : ""}, {fmt(l.total_mb)} MB</span></td>
                    {l.mbps.map((v, i) => <td key={i} title={`${fmt(v)} Mbit/s`} style={{ width: 6, height: 14, padding: 0, ...heat(l.bandwidth_mbps ? Math.min(1, v / l.bandwidth_mbps) * 4 : 0) }} />)}
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-1 text-[10px] text-ink-3">Shading saturates at 25% of bandwidth so that light traffic is visible.</p>
          </div>
        </section>
      )}
    </div>
  );
}

export function TraceView({ result: r }: { result: TraceResult }) {
  const [alg, setAlg] = useState(r.algorithms[0]);
  return (
    <div className="space-y-10">
      <TraceHeader r={r} />
      <Notes notes={r.notes} />
      <TraceSummary r={r} />
      <DecisionExplorer r={r} />
      <section>
        <select value={alg} onChange={(e) => setAlg(e.target.value)} className="mb-3 rounded-md border border-line bg-surface px-2 py-1 text-sm" aria-label="Algorithm for the timeline">
          {r.algorithms.map((a) => <option key={a} value={a}>{r.names[a]}</option>)}
        </select>
        <Gantt r={r} alg={alg} />
      </section>
    </div>
  );
}
