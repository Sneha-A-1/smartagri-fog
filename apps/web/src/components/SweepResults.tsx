import { Area, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmt, type Summary } from "@/components/SimulationResults";
import { OriginBadge } from "@/components/StatusBadge";
import { cn } from "@/lib/cn";

type TestRow = { other: string; p_holm: number; a12: number | null; outcome: string };

export type SweepResult = {
  kind: "simulation.sweep";
  data_origin: string;
  params: { replications: number; duration_s: number; intensity: number; stress: string };
  parameter: string;
  target: "scenario" | "placement";
  values: string[];
  numeric_values: boolean;
  algorithms: string[];
  names?: Record<string, string>;
  applies: Record<string, boolean>;
  metrics: string[];
  metric_info: Record<string, [string, string, boolean]>;
  table: Record<string, Record<string, Record<string, Summary>>>;
  tests: Record<string, Record<string, { rows: TestRow[] }>> | null;
  runtime_s: Record<string, Record<string, Summary>>;
  tasks_per_run: Record<string, number>;
  summary: { values: number; algorithms: number; replications: number; runs: number; reference: string | null };
};

/** Smallest number of paired workloads for which a Wilcoxon test, Holm-corrected over k - 1 comparisons, can reach p < 0.05. */
export function minWorkloads(algorithms: number): number {
  return Math.max(6, Math.ceil(Math.log2(40 * Math.max(algorithms - 1, 1))));
}

const COLORS = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--series-5)", "var(--series-6)"];

function SweepChart({ r, label, unit, value }: {
  r: SweepResult; label: string; unit: string;
  value: (v: string, a: string) => Summary | undefined;
}) {
  const ordered = r.summary.reference ? [r.summary.reference, ...r.algorithms.filter((a) => a !== r.summary.reference)] : r.algorithms;
  const name = (a: string) => r.names?.[a] ?? a;
  const data = r.values.map((v) => {
    const row: Record<string, number | string | [number, number] | null> = { x: v };
    for (const a of ordered) {
      const s = value(v, a);
      row[a] = s?.mean ?? null;
      row[`${a}__band`] = s && s.ci_low != null && s.ci_high != null ? [s.ci_low, s.ci_high] : null;
    }
    return row;
  });
  return (
    <div>
      <h4 className="text-sm font-medium">{label}{unit ? ` (${unit})` : ""}</h4>
      <div className="mt-2 h-60">
        <ResponsiveContainer>
          <ComposedChart data={data} margin={{ top: 8, right: 16, bottom: 22, left: 4 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" vertical={false} />
            <XAxis dataKey="x" tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)"
              label={{ value: r.parameter, position: "insideBottom", offset: -12, fill: "var(--ink-3)", fontSize: 11 }} />
            <YAxis tick={{ fill: "var(--ink-3)", fontSize: 11 }} stroke="var(--line)" width={56} domain={["auto", "auto"]}
              tickFormatter={(v: number) => fmt(v)} />
            <Tooltip contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 }}
              labelFormatter={(x) => `${r.parameter} = ${x}`}
              formatter={(v, k) => String(k).endsWith("__band") ? [null, null] as unknown as [string, string]
                : [`${fmt(Number(v))}${unit ? ` ${unit}` : ""}`, name(String(k))]} />
            <Legend wrapperStyle={{ fontSize: 12, paddingTop: 16 }} formatter={(k: string) => <span className="text-ink-2">{name(String(k))}</span>} />
            {ordered.map((a, i) => (
              <Area key={`${a}-band`} dataKey={`${a}__band`} stroke="none" fill={COLORS[i % COLORS.length]} fillOpacity={0.12}
                isAnimationActive={false} legendType="none" activeDot={false} />
            ))}
            {ordered.map((a, i) => (
              <Line key={a} dataKey={a} stroke={COLORS[i % COLORS.length]} strokeWidth={a === r.summary.reference ? 2.5 : 1.75}
                dot={{ r: 3 }} isAnimationActive={false} connectNulls />
            ))}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function SweepView({ result: r }: { result: SweepResult }) {
  const ref = r.summary.reference;
  const name = (a: string) => r.names?.[a] ?? a;
  const used = r.algorithms.filter((a) => r.applies[a]);
  return (
    <div className="space-y-10">
      <section>
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-lg font-semibold">Parameter sweep: {r.parameter}</h2>
          <OriginBadge origin={r.data_origin} />
        </div>
        <p className="mt-2 max-w-3xl text-sm text-ink-2">
          {r.parameter} took the values {r.values.join(", ")}. {r.summary.algorithms} algorithms, {r.summary.replications} seeded
          workloads per value ({r.summary.runs} runs), scenario {r.params.stress}. At each value every algorithm saw the same workloads.
          {r.target === "placement" && ` The value was passed to ${used.map(name).join(", ") || "no algorithm"}; the others ran unchanged.`}
          {ref && ` Shaded bands are 95% confidence intervals; tests compare each algorithm with ${name(ref)} at each value.`}
        </p>
      </section>

      <section className="grid gap-8 xl:grid-cols-2">
        {r.metrics.map((m) => (
          <SweepChart key={m} r={r} label={r.metric_info[m][0]} unit={r.metric_info[m][1]}
            value={(v, a) => r.table[v]?.[a]?.[m]} />
        ))}
        <SweepChart r={r} label="Simulator run time per simulation" unit="s" value={(v, a) => r.runtime_s[v]?.[a]} />
      </section>

      {r.tests && ref && (
        <section>
          <h3 className="font-semibold">Tests against {name(ref)}</h3>
          <p className="mt-1 text-xs text-ink-3">Paired Wilcoxon, Holm-corrected over the comparisons at each value; A12 is the probability that a {name(ref)} run is better.</p>
          {r.summary.replications < minWorkloads(r.algorithms.length) && (
            <p className="mt-1 text-xs text-ink-2">
              With {r.summary.replications} workloads per value and {r.algorithms.length - 1} comparisons, these tests cannot reach
              significance (at least {minWorkloads(r.algorithms.length)} are needed), so every cell says "No difference". Use 10 or more.
            </p>
          )}
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-ink-3">
                <tr className="border-b border-line">
                  <th className="py-1.5 pr-3 font-normal">Metric</th>
                  <th className="py-1.5 pr-3 font-normal">Algorithm</th>
                  {r.values.map((v) => <th key={v} className="py-1.5 pr-3 font-normal">{r.parameter} = {v}</th>)}
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {r.metrics.flatMap((m) => r.algorithms.filter((a) => a !== ref).map((a) => (
                  <tr key={m + a}>
                    <td className="py-1.5 pr-3">{r.metric_info[m][0]}</td>
                    <td className="py-1.5 pr-3">{name(a)}</td>
                    {r.values.map((v) => {
                      const t = r.tests?.[v]?.[m]?.rows.find((x) => x.other === a);
                      return (
                        <td key={v} className={cn("py-1.5 pr-3 text-xs", t?.outcome === "better" ? "text-[var(--st-implemented)]" : t?.outcome === "worse" ? "text-danger" : "text-ink-3")}
                          title={t ? `Holm p = ${fmt(t.p_holm)}` : undefined}>
                          {t ? `${t.outcome === "better" ? "Reference better" : t.outcome === "worse" ? "Reference worse" : "No difference"} · A12 ${fmt(t.a12)}` : "–"}
                        </td>
                      );
                    })}
                  </tr>
                )))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section>
        <h3 className="font-semibold">Workload size</h3>
        <p className="mt-1 text-sm text-ink-2">
          Tasks per run: {r.values.map((v) => `${r.parameter} = ${v}: ${r.tasks_per_run[v]?.toLocaleString() ?? "–"}`).join("; ")}.
        </p>
      </section>
    </div>
  );
}
