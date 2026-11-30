import { Fragment } from "react";
import { CartesianGrid, Cell, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import { Notes, SERIES } from "@/components/AnalysisKit";
import { OriginBadge } from "@/components/StatusBadge";

type Sum = { n: number; mean: number | null; std: number; ci_low: number; ci_high: number; half_width: number };
type TestRow = { other: string; p_holm: number; a12: number; significant: boolean; outcome: string };
export type SecurityStudyResult = {
  kind: "simulation.security"; title: string; data_origin: string;
  params: { stress: string; farms: number; duration_s: number; intensity: number; replications: number; base_seed: number };
  algorithms: string[]; names: Record<string, string>; modes: string[]; mode_names: Record<string, string>;
  metrics: Record<string, { label: string; unit: string; higher_is_better: boolean }>;
  table: Record<string, Record<string, Record<string, Sum>>>;
  tests: Record<string, Record<string, { reference: string; rows: TestRow[] }>>;
  price: Record<string, Record<string, { deadline_points: number | null; private_deadline_points: number | null; exposure_points: number | null }>>;
  decisions: Record<string, Record<string, Record<string, number>>>;
  crypto_ms_per_encrypted_task: Record<string, Record<string, Sum | null>>;
  model: {
    trust: Record<string, string>; sensitivity: Record<string, string>; aes_mbps: Record<string, number | null>;
    aes_measured_here_mbps: number | null; aes_sources: { edge: string; fog_cloud: string };
  };
  tasks_per_run: { min: number; max: number }; notes: string[];
};

const f = (v: number | null | undefined, d = 2) => (v == null ? "–" : v.toFixed(d));
const signed = (v: number | null | undefined, d = 2) => (v == null ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(d)}`);
const label = (s: string) => s.replace(/_/g, " ");
const tooltipStyle = { background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 };

function verdict(r: SecurityStudyResult, algo: string, metric: string, mode: string): string {
  const row = r.tests[algo]?.[metric]?.rows.find((x) => x.other === mode);
  if (!row) return "";
  if (!row.significant) return "not significant";
  return row.outcome === "better" ? "significantly worse" : "significantly better"; // the test's outcome is the unaware mode's
}

function Model({ r }: { r: SecurityStudyResult }) {
  const m = r.model;
  return (
    <div className="grid gap-4 rounded-xl border border-line bg-surface p-4 text-sm md:grid-cols-3">
      <div>
        <h3 className="text-xs text-ink-3">Trust, as seen by a task's farm</h3>
        <ul className="mt-1 space-y-0.5">{Object.entries(m.trust).map(([k, v]) => <li key={k}>{k === "edge" ? "own farm's edge" : label(k)}: <span className="text-ink-2">{v}</span></li>)}</ul>
      </div>
      <div>
        <h3 className="text-xs text-ink-3">Sensitivity per task class</h3>
        <ul className="mt-1 space-y-0.5">{Object.entries(m.sensitivity).map(([k, v]) => <li key={k}>{label(k)}: <span className="text-ink-2">{v}</span></li>)}</ul>
      </div>
      <div>
        <h3 className="text-xs text-ink-3">AES-256-GCM speed</h3>
        <p className="mt-1">Edge {f(m.aes_mbps.edge, 0)} MB/s <span className="block text-xs text-ink-3">{m.aes_sources.edge}</span></p>
        <p className="mt-1">Fog and cloud {m.aes_measured_here_mbps ? `${Math.round(m.aes_measured_here_mbps).toLocaleString()} MB/s` : "–"} <span className="block text-xs text-ink-3">{m.aes_sources.fog_cloud}</span></p>
      </div>
    </div>
  );
}

function ModesTable({ r }: { r: SecurityStudyResult }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-ink-3">
          <tr className="border-b border-line">
            <th className="py-1.5 pr-3 font-normal">Mode</th>
            <th className="py-1.5 pr-3 font-normal">Deadlines met</th>
            <th className="py-1.5 pr-3 font-normal">Private tasks on time</th>
            <th className="py-1.5 pr-3 font-normal">Processed on less-trusted nodes</th>
            <th className="py-1.5 pr-3 font-normal">Sent in clear</th>
            <th className="py-1.5 pr-3 font-normal">Encryption per encrypted task</th>
            <th className="py-1.5 pr-3 font-normal">Dynamic energy</th>
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {r.algorithms.map((a) => (
            <Fragment key={a}>
              <tr className="border-t border-line"><td colSpan={7} className="pt-3 pb-1 font-medium">{r.names[a]}</td></tr>
              {r.modes.map((m) => {
                const t = r.table[a][m];
                const c = r.crypto_ms_per_encrypted_task[a][m];
                return (
                  <tr key={m} className="align-top">
                    <td className="py-1 pr-3 pl-3">{r.mode_names[m].split(" (")[0]}</td>
                    <td className="whitespace-nowrap py-1 pr-3">{f(t.deadline_success_rate.mean)}%<span className="text-ink-3"> ± {f(t.deadline_success_rate.half_width)}</span>
                      {m !== "none" && <span className="block text-[11px] text-ink-3">{verdict(r, a, "deadline_success_rate", m)}</span>}</td>
                    <td className="py-1 pr-3">{f(t.private_deadline_met.mean)}%{m !== "none" && <span className="block text-[11px] text-ink-3">{signed(r.price[a][m]?.private_deadline_points)} points</span>}</td>
                    <td className="py-1 pr-3">{f(t.processing_exposure.mean)}%{m !== "none" && <span className="block text-[11px] text-ink-3">{verdict(r, a, "processing_exposure", m)}</span>}</td>
                    <td className="py-1 pr-3">{f(t.transit_plain.mean)}%</td>
                    <td className="py-1 pr-3">{c?.mean != null ? `${f(c.mean)} ms` : "–"}</td>
                    <td className="py-1 pr-3">{t.energy_dynamic_j.mean != null ? `${Math.round(t.energy_dynamic_j.mean).toLocaleString()} J` : "–"}</td>
                  </tr>
                );
              })}
            </Fragment>
          ))}
        </tbody>
      </table>
      <p className="mt-2 max-w-3xl text-xs text-ink-3">
        Means over {r.params.replications} workloads (± half-width of the 95% interval). "Significantly better or worse": paired Wilcoxon test against the unaware
        mode of the same algorithm on the same workloads, Holm-corrected. Shares are of tasks whose class is internal or private. "Trusted nodes only" and
        "Trusted first" also encrypt data wherever it crosses a less-trusted link.
      </p>
    </div>
  );
}

const SHAPES = ["circle", "square", "triangle", "diamond"] as const;

function ShapeIcon({ shape, color = "var(--ink-2)", hollow = false }: { shape: (typeof SHAPES)[number]; color?: string; hollow?: boolean }) {
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden fill={hollow ? "none" : color} stroke={hollow ? color : "none"} strokeWidth={hollow ? 1.6 : 0}>
      {shape === "circle" && <circle cx="6" cy="6" r="5" />}
      {shape === "square" && <rect x="1" y="1" width="10" height="10" />}
      {shape === "triangle" && <path d="M6 1 L11 11 L1 11 Z" />}
      {shape === "diamond" && <path d="M6 0.5 L11.5 6 L6 11.5 L0.5 6 Z" />}
    </svg>
  );
}

function Tradeoff({ r }: { r: SecurityStudyResult }) {
  const ys = r.algorithms.flatMap((a) => r.modes.map((m) => r.table[a][m].deadline_success_rate.mean ?? 100));
  const lo = Math.max(0, Math.floor(Math.min(...ys) - 1));
  const ticks = Array.from({ length: 100 - lo + 1 }, (_, i) => lo + i).filter((v) => (100 - v) % Math.max(1, Math.ceil((100 - lo) / 5)) === 0);
  return (
    <div>
      <h3 className="text-sm font-medium">Deadlines against exposure</h3>
      <p className="text-xs text-ink-3">Every scheduler in every mode; colour shows the scheduler, shape the mode (points that coincide are drawn on top of each other; hover for values). Up and to the left is better.</p>
      <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs text-ink-2">
        {r.algorithms.map((a, i) => <span key={a} className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full" style={{ background: SERIES[i % SERIES.length] }} />{r.names[a]}</span>)}
        <span className="mx-1 h-4 w-px bg-line" />
        {r.modes.map((m, k) => <span key={m} className="flex items-center gap-1.5"><ShapeIcon shape={SHAPES[k % 4]} hollow={k === 1} />{r.mode_names[m].split(" (")[0]}</span>)}
      </div>
      <div className="mt-2 h-72">
        <ResponsiveContainer>
          <ScatterChart margin={{ top: 10, right: 20, bottom: 24, left: 4 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" />
            <XAxis type="number" dataKey="x" name="Exposure" domain={[0, "auto"]} stroke="var(--ink-3)" tick={{ fill: "var(--ink-3)", fontSize: 11 }} tickFormatter={(v: number) => `${v}%`}
              label={{ value: "Sensitive tasks processed on less-trusted nodes", position: "insideBottom", offset: -14, fill: "var(--ink-3)", fontSize: 11 }} />
            <YAxis type="number" dataKey="y" name="Deadlines met" domain={[lo, 100 + (100 - lo) * 0.04]} ticks={ticks} stroke="var(--ink-3)" tick={{ fill: "var(--ink-3)", fontSize: 11 }} tickFormatter={(v: number) => `${v}%`} width={48} />
            <ZAxis range={[90, 90]} />
            <Tooltip contentStyle={tooltipStyle} cursor={{ strokeDasharray: "3 3" }}
              content={({ payload }) => {
                const d = payload?.[0]?.payload as { x: number; y: number; algo: string; mode: string } | undefined;
                return d ? <div style={tooltipStyle} className="px-2 py-1"><div className="font-medium">{d.algo}, {d.mode}</div><div>Deadlines met {d.y.toFixed(2)}%</div><div>Processed on less-trusted nodes {d.x.toFixed(2)}%</div></div> : null;
              }} />
            {r.modes.map((m, k) => (
              <Scatter key={m} shape={SHAPES[k % 4]} isAnimationActive={false}
                data={r.algorithms.map((a) => ({ x: r.table[a][m].processing_exposure.mean, y: r.table[a][m].deadline_success_rate.mean, algo: r.names[a], mode: r.mode_names[m].split(" (")[0] }))}>
                {r.algorithms.map((a, i) => k === 1
                  ? <Cell key={a} fill="none" stroke={SERIES[i % SERIES.length]} strokeWidth={2} />
                  : <Cell key={a} fill={SERIES[i % SERIES.length]} stroke="var(--surface)" strokeWidth={1.5} />)}
              </Scatter>
            ))}
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function Levels({ r }: { r: SecurityStudyResult }) {
  return (
    <div className="overflow-x-auto">
      <h3 className="mb-2 text-sm font-medium">Deadlines met by sensitivity</h3>
      <table className="text-sm tabular-nums">
        <thead className="text-left text-ink-3">
          <tr className="border-b border-line"><th className="py-1.5 pr-4 font-normal">Algorithm</th><th className="py-1.5 pr-4 font-normal">Mode</th>
            {["open", "internal", "private"].map((l) => <th key={l} className="py-1.5 pr-4 font-normal">{l}</th>)}
            <th className="py-1.5 pr-4 font-normal">Adaptive decisions</th></tr>
        </thead>
        <tbody className="divide-y divide-line">
          {r.algorithms.flatMap((a) => r.modes.map((m, k) => {
            const d = r.decisions[a][m];
            const total = Object.values(d).reduce((x, y) => x + y, 0);
            return (
              <tr key={`${a}-${m}`}>
                <td className="py-1 pr-4">{k === 0 ? r.names[a] : ""}</td><td className="py-1 pr-4">{r.mode_names[m].split(" (")[0]}</td>
                {["open", "internal", "private"].map((l) => <td key={l} className="py-1 pr-4">{f(r.table[a][m][`${l}_deadline_met`]?.mean)}%</td>)}
                <td className="py-1 pr-4 text-xs text-ink-3">{m === "adaptive" && total ? Object.entries(d).map(([k, v]) => `${label(k)} ${Math.round((100 * v) / total)}%`).join(", ") : ""}</td>
              </tr>
            );
          }))}
        </tbody>
      </table>
    </div>
  );
}

export function SecurityStudyView({ result: r }: { result: SecurityStudyResult }) {
  return (
    <div className="space-y-10">
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2 text-sm text-ink-2">
          <OriginBadge origin={r.data_origin} />
          <span>Scenario {label(r.params.stress)}, {r.params.farms} farms, {Math.round(r.params.duration_s / 60)} min at intensity {r.params.intensity}; {r.params.replications} workloads of {r.tasks_per_run.min.toLocaleString()}–{r.tasks_per_run.max.toLocaleString()} tasks</span>
        </div>
        <Model r={r} />
      </div>
      <section><ModesTable r={r} /></section>
      <section><Tradeoff r={r} /></section>
      <section><Levels r={r} /></section>
      <Notes notes={r.notes} />
    </div>
  );
}
