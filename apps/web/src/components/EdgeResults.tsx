import { Fragment } from "react";
import { CartesianGrid, Legend, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import { Notes, SERIES } from "@/components/AnalysisKit";
import { OriginBadge } from "@/components/StatusBadge";

type Summary = { n: number; mean: number; std: number; ci_low: number; ci_high: number; half_width: number };
type Latency = { median_us: number; p95_us: number; round_min_us: number; round_max_us: number; calls: number; rounds: number };
type Fit = { latency_ms: number; p95_ms: number; size_mb: number; memory_mb: number; latency: boolean | null; storage: boolean | null; ram: boolean | null; fits: boolean | null };
type Version = {
  key: string; label: string; method: string; metric: Summary; size_bytes: number; size_ratio: number | null; parameters: number | null;
  latency: Latency; throughput: { rows_per_s: number; batch: number }; peak_kb: number;
  vs_full?: { mean_difference: number; ci_low: number; ci_high: number; p_holm: number | null; outcome: string };
  device: Fit | null;
};
type Stage = { median_ms: number; p95_ms: number };
export type EdgeResult = {
  kind: "analysis.edge_profile"; title: string; data_origin: string;
  host: { system: string; machine: string; cpu: string; logical_cpus: number; ram_mb: number | null; python: string; numpy: string; scikit_learn: string };
  calibration: { numpy_matmul_ms: number; python_loop_ms: number; sklearn_predict_ms: number; note: string };
  task: string; metric: string; metric_label: string; higher_is_better: boolean; folds: number; repeats: number; n_rows: number; n_inputs: number;
  models: { model: string; name: string; fit_s: number; preprocessing_latency: Latency; versions: Version[] }[];
  pipeline: null | {
    photos: number; image_size: number; features: number; decode_resize: Stage; segmentation: Stage; measurements: Stage; per_photo: Stage;
    peak_kb: number | null; photo_bytes_median: number; end_to_end_ms: Record<string, number>; note: string;
  };
  device: { name: string; ram_mb: number | null; storage_mb: number | null; latency_ms: number | null; slowdown: number; slowdown_source: string } | null;
  dataset_notes: string[]; notes: string[];
};

const kb = (b: number) => (b >= 1024 * 1024 ? `${(b / 2 ** 20).toFixed(1)} MB` : `${(b / 1024).toFixed(1)} kB`);
const us = (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(2)} ms` : `${Math.round(v)} µs`);
const num = (v: number, d = 3) => v.toFixed(d);
const range = (a: number, b: number) => (b < 1000 ? `${Math.round(a)}–${Math.round(b)} µs` : `${(a / 1000).toFixed(2)}–${(b / 1000).toFixed(2)} ms`);
const tooltipStyle = { background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 };

function Check({ v }: { v: boolean | null }) {
  if (v == null) return <span className="text-ink-3">–</span>;
  return v ? <span className="text-accent">✓ yes</span> : <span className="text-danger">✗ no</span>;
}

function Host({ r }: { r: EdgeResult }) {
  const h = r.host;
  return (
    <div className="grid gap-4 rounded-xl border border-line bg-surface p-4 text-sm sm:grid-cols-2">
      <div>
        <h3 className="text-xs text-ink-3">Measured on</h3>
        <p className="mt-1">{h.cpu}</p>
        <p className="text-xs text-ink-3">{h.logical_cpus} logical CPUs · {h.ram_mb ? `${Math.round(h.ram_mb / 1024)} GB RAM` : "RAM unknown"} · {h.system} · Python {h.python}, scikit-learn {h.scikit_learn}</p>
      </div>
      <div>
        <h3 className="text-xs text-ink-3">Calibration (same workload on every device)</h3>
        <p className="mt-1 tabular-nums">{r.calibration.sklearn_predict_ms} ms <span className="text-ink-3">for 200 single-row tree predictions</span></p>
        <p className="text-xs text-ink-3 tabular-nums">matrix products {r.calibration.numpy_matmul_ms} ms · Python loop {r.calibration.python_loop_ms} ms. Run <code>uv run smartagri edge calibrate</code> on a device and divide to get its slowdown factor.</p>
      </div>
    </div>
  );
}

function Pipeline({ r }: { r: EdgeResult }) {
  const p = r.pipeline;
  if (!p) return null;
  const other = Math.max(p.measurements.median_ms - p.segmentation.median_ms, 0);
  const parts: [string, number, string][] = [
    ["Decode and resize", p.decode_resize.median_ms, SERIES[2]],
    ["Leaf segmentation", p.segmentation.median_ms, SERIES[1]],
    ["Other measurements", other, SERIES[0]],
  ];
  const models = r.models.map((m) => ({ name: m.name, ms: m.versions[0].latency.median_us / 1000 }));
  const max = Math.max(...models.map((m) => p.per_photo.median_ms + m.ms));
  return (
    <div>
      <h3 className="text-sm font-medium">Time per photo, end to end (medians)</h3>
      <p className="text-xs text-ink-3">{p.photos} photos at {p.image_size} px, {p.features} measurements each; peak memory of the measurement step {p.peak_kb} kB; median photo {kb(p.photo_bytes_median)}.</p>
      <div className="mt-3 space-y-2">
        {models.map((m) => (
          <div key={m.name} className="grid grid-cols-[11rem_1fr_5rem] items-center gap-3 text-xs">
            <span className="truncate text-ink-2">{m.name}</span>
            <span className="flex h-3 gap-px overflow-hidden rounded-sm">
              {parts.map(([label, v, c]) => <span key={label} title={`${label}: ${v.toFixed(2)} ms`} style={{ width: `${(v / max) * 100}%`, background: c }} />)}
              <span title={`Model: ${m.ms.toFixed(2)} ms`} style={{ width: `${(m.ms / max) * 100}%`, background: SERIES[3] }} />
            </span>
            <span className="tabular-nums text-ink-2">{(p.per_photo.median_ms + m.ms).toFixed(1)} ms</span>
          </div>
        ))}
      </div>
      <div className="mt-2 flex flex-wrap gap-4 text-xs text-ink-2">
        {[...parts.map(([l, , c]) => [l, c]), ["Model prediction", SERIES[3]]].map(([l, c]) => <span key={l} className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: c }} />{l}</span>)}
      </div>
      <p className="mt-1 text-xs text-ink-3">A sum of separately measured medians, not one timed run.</p>
    </div>
  );
}

function Versions({ r }: { r: EdgeResult }) {
  const dev = r.device;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-ink-3">
          <tr className="border-b border-line">
            <th className="py-1.5 pr-3 font-normal">Version</th>
            <th className="py-1.5 pr-3 font-normal">{r.metric_label}</th>
            <th className="py-1.5 pr-3 font-normal">Versus full</th>
            <th className="py-1.5 pr-3 font-normal">Size</th>
            <th className="py-1.5 pr-3 font-normal">One prediction</th>
            <th className="py-1.5 pr-3 font-normal">Rows per second</th>
            <th className="py-1.5 pr-3 font-normal">Peak memory</th>
            {dev && <th className="py-1.5 pr-3 font-normal">Fits {dev.name || "device"}</th>}
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {r.models.map((m) => (
            <Fragment key={m.model}>
              <tr className="border-t border-line">
                <td colSpan={dev ? 8 : 7} className="pt-3 pb-1 font-medium">
                  {m.name}
                  <span className="ml-2 text-xs font-normal text-ink-3">trained in {m.fit_s.toFixed(2)} s; preprocessing alone {us(m.preprocessing_latency.median_us)} per row</span>
                </td>
              </tr>
              {m.versions.map((v) => (
                <tr key={v.key} className="align-top">
                  <td className="min-w-[9.5rem] py-1 pr-3 pl-3">{v.label}<span className="block text-[11px] text-ink-3">{v.method}{v.parameters ? `, ${v.parameters.toLocaleString()} weights` : ""}</span></td>
                  <td className="whitespace-nowrap py-1 pr-3">{num(v.metric.mean)}<span className="text-ink-3"> ± {num(v.metric.half_width)}</span></td>
                  <td className="py-1 pr-3">
                    {v.vs_full ? <>{v.vs_full.mean_difference >= 0 ? "+" : ""}{num(v.vs_full.mean_difference, 4)}<span className="block text-[11px] text-ink-3">{v.vs_full.outcome === "no significant difference" ? "not significant" : `significantly ${v.vs_full.outcome}`}</span></> : <span className="text-ink-3">reference</span>}
                  </td>
                  <td className="whitespace-nowrap py-1 pr-3">{kb(v.size_bytes)}{v.size_ratio != null && v.size_ratio < 1 ? <span className="block text-[11px] text-ink-3">{Math.round(v.size_ratio * 100)}% of full</span> : null}</td>
                  <td className="whitespace-nowrap py-1 pr-3" title={`p95 ${us(v.latency.p95_us)}; round medians ${us(v.latency.round_min_us)} to ${us(v.latency.round_max_us)}; ${v.latency.calls} calls`}>
                    {us(v.latency.median_us)}<span className="block whitespace-nowrap text-[11px] text-ink-3">rounds {range(v.latency.round_min_us, v.latency.round_max_us)}</span>
                  </td>
                  <td className="py-1 pr-3">{Math.round(v.throughput.rows_per_s).toLocaleString()}</td>
                  <td className="py-1 pr-3">{v.peak_kb.toFixed(0)} kB</td>
                  {dev && (
                    <td className="py-1 pr-3" title={v.device ? `latency ${v.device.latency_ms.toFixed(3)} ms, memory ${v.device.memory_mb.toFixed(2)} MB, file ${v.device.size_mb.toFixed(3)} MB` : ""}>
                      <Check v={v.device?.fits ?? null} />
                      {v.device && v.device.fits === false && (
                        <span className="block text-[11px] text-ink-3">{[v.device.latency === false && "too slow", v.device.storage === false && "file too big", v.device.ram === false && "too much memory"].filter(Boolean).join(", ")}</span>
                      )}
                    </td>
                  )}
                </tr>
              ))}
            </Fragment>
          ))}
        </tbody>
      </table>
      <p className="mt-2 max-w-3xl text-xs text-ink-3">
        {r.metric_label} as mean ± half-width of the corrected 95% interval over {r.repeats}×{r.folds} folds. "Versus full": paired difference on the same folds; "not
        significant" after Holm correction within the model. One prediction: median time for one row through the whole pipeline; rounds show how much
        the measurement moved between timing rounds, so differences inside that range are noise.
      </p>
    </div>
  );
}

function Tradeoff({ r }: { r: EdgeResult }) {
  return (
    <div>
      <h3 className="text-sm font-medium">{r.metric_label} against size</h3>
      <p className="text-xs text-ink-3">Every version of every model; size on a logarithmic scale. Up and to the left is better.</p>
      <div className="mt-2 h-80">
        <ResponsiveContainer>
          <ScatterChart margin={{ top: 10, right: 20, bottom: 24, left: 4 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" />
            <XAxis type="number" dataKey="x" scale="log" domain={[(d: number) => d / 1.6, (d: number) => d * 1.6]} allowDataOverflow={false} name="Size" tickFormatter={(v: number) => kb(v)} stroke="var(--ink-3)" tick={{ fill: "var(--ink-3)", fontSize: 11 }}
              label={{ value: "Size", position: "insideBottom", offset: -14, fill: "var(--ink-3)", fontSize: 11 }} />
            <YAxis type="number" dataKey="y" domain={["auto", "auto"]} name={r.metric_label} tickFormatter={(v: number) => v.toFixed(2)} stroke="var(--ink-3)" tick={{ fill: "var(--ink-3)", fontSize: 11 }} width={44} />
            <ZAxis range={[70, 70]} />
            <Tooltip contentStyle={tooltipStyle} cursor={{ strokeDasharray: "3 3" }}
              formatter={(v, n) => (n === "Size" ? kb(Number(v)) : Number(v).toFixed(3))}
              labelFormatter={() => ""} />
            <Legend itemSorter={null} wrapperStyle={{ fontSize: 12 }} verticalAlign="top" />
            {r.models.map((m, i) => (
              <Scatter key={m.model} name={m.name} fill={SERIES[i % SERIES.length]} stroke="var(--surface)" strokeWidth={2}
                data={m.versions.map((v) => ({ x: v.size_bytes, y: v.metric.mean, label: v.label }))} />
            ))}
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function EdgeView({ result: r }: { result: EdgeResult }) {
  return (
    <div className="space-y-10">
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2 text-sm text-ink-2">
          <OriginBadge origin={r.data_origin} />
          <span>{r.title}: {r.models.length} models, {r.n_rows} rows, {r.n_inputs} inputs{r.device ? `; checked against ${r.device.name || "a device"}` : ""}</span>
        </div>
        <Host r={r} />
        {r.device && (
          <p className="text-xs text-ink-2">
            Device limits: {[r.device.latency_ms && `${r.device.latency_ms} ms per prediction`, r.device.storage_mb && `${r.device.storage_mb} MB file`, r.device.ram_mb && `${r.device.ram_mb} MB memory`].filter(Boolean).join(", ") || "none given"}.{" "}
            {r.device.slowdown === 1 ? "Latency as measured here (no slowdown factor)." : `Latency × ${r.device.slowdown} (factor ${r.device.slowdown_source === "measured" ? "measured with the calibration on the device" : "assumed, not measured"}).`}
          </p>
        )}
      </div>
      {r.pipeline && <section><Pipeline r={r} /></section>}
      <section><Versions r={r} /></section>
      <section><Tradeoff r={r} /></section>
      <Notes notes={[...r.dataset_notes, ...r.notes]} />
    </div>
  );
}
