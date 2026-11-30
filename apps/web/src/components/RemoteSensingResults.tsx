import { useMemo, useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Notes, SERIES } from "@/components/AnalysisKit";
import { OriginBadge } from "@/components/StatusBadge";
import { cn } from "@/lib/cn";

type Stats = { pixels: number; valid_pixels: number; area_ha: number | null; valid_share: number | null; mean: number | null; median: number | null; std: number | null; p10: number | null; p90: number | null };
type Outline = { id: string; name: string; points: [number, number][] };
type Stage = { day: number; stage: string } | null;
type SeriesPoint = { date: string | null; scene: number; stage: Stage; valid_share: number | null; clear: boolean } & Record<string, unknown>;
type Zone = { zone: number; pixels: number; share: number | null; area_ha: number | null; mean: number | null; min: number | null; max: number | null };
type Stability = { median_zone_agreement: number; median_pearson_r: number; pairs: { scene: number; zone_agreement: number; pearson_r: number; pixels: number }[] };
type FieldResult = {
  id: string; name: string; crop: string; sowing_date: string | null; recorded_area_ha: number | null; raster_area_ha: number | null;
  stages: { stage: string; start: string; end: string }[];
  series: SeriesPoint[];
  per_scene: { scene: number; date: string | null; indices: Record<string, Stats>; ndvi_classes?: Record<string, number> | null; valid_share: number | null }[];
  clear_scenes: number; zone_scene: number | null;
  season_check: { peak_date: string; peak_ndvi: number; peak_stage: string; peak_day: number; clear_dates: number; peak_in_expected_stage: boolean } | null;
  stability: Stability | null;
  stability_other_seasons?: Stability | null;
  zones?: { zones: Zone[]; variance_explained: number | null; coherence: number | null } | null;
  zones_note?: string;
};
type SceneResult = {
  scene_id: string | null; name: string; date: string | null; origin: string; sensor: string; bands: string[]; missing_indices: string[]; crs: string;
  resolution_m: number; grid: [number, number]; decimated: number; offset_dn: number; offset_note: string; cloud_mask: string; cloud_share: number | null;
  valid_share: number | null; indices: Record<string, { mean: number | null; p10: number | null; median: number | null; p90: number | null }>;
  maps?: Record<string, string | null>; outlines?: Outline[]; warning?: string;
};
export type RemoteSensingResult = {
  kind: "analysis.remote_sensing"; data_origin: string; params: Record<string, unknown>;
  indices: { key: string; name: string; formula: string; reference: string; low: number; high: number }[];
  map_index: string; ramp: string[]; zone_colours: string[]; masked_colour: string;
  scenes: SceneResult[]; fields: FieldResult[];
  zone_maps: { scene: number; date: string | null; fields: string[]; map: string; outlines: Outline[] }[];
  offset_notes: string[]; licences: string[]; notes: string[];
  summary: { scenes: number; fields: number; first: string | null; last: string | null };
};

const GAP_DAYS = 60;
const tooltipStyle = { background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 12 };
const axis = { stroke: "var(--ink-3)", tick: { fill: "var(--ink-3)", fontSize: 11 }, tickLine: false };
const f2 = (v: number | null | undefined) => (v == null ? "–" : v.toFixed(2));
const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)}%`);
const day = (d: string) => new Date(`${d}T00:00:00Z`).getTime();
const short = (t: number) => new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
const long = (d: string | null) => (d ? new Date(`${d}T00:00:00Z`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : "date unknown");

function MapImage({ src, outlines, alt, labels = true }: { src: string; outlines?: Outline[]; alt: string; labels?: boolean }) {
  return (
    <div className="relative w-full max-w-[40rem]">
      <img src={src} alt={alt} className="block w-full rounded-lg border border-line" style={{ imageRendering: "pixelated" }} />
      {outlines && (
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="pointer-events-none absolute inset-0 h-full w-full" aria-hidden>
          {outlines.map((o) => {
            const pts = o.points.map(([x, y]) => `${x * 100},${y * 100}`).join(" ");
            return (
              <g key={o.id}>
                <polygon points={pts} fill="none" stroke="white" vectorEffect="non-scaling-stroke" style={{ strokeWidth: 3 }} />
                <polygon points={pts} fill="none" stroke="#141816" vectorEffect="non-scaling-stroke" style={{ strokeWidth: 1.25 }} />
              </g>
            );
          })}
        </svg>
      )}
      {outlines && labels && outlines.map((o) => {
        const xs = o.points.map((p) => p[0]), ys = o.points.map((p) => p[1]);
        return (
          <span key={o.id} className="pointer-events-none absolute -translate-x-1/2 rounded bg-surface/85 px-1 text-[10px] leading-4 text-ink"
            style={{ left: `${(Math.min(...xs) + Math.max(...xs)) * 50}%`, top: `calc(${Math.min(...ys) * 100}% - 18px)` }}>
            {o.name.split(" (")[0]}
          </span>
        );
      })}
    </div>
  );
}

function RampLegend({ r, index }: { r: RemoteSensingResult; index: string }) {
  const meta = r.indices.find((i) => i.key === index);
  if (!meta) return null;
  return (
    <div className="mt-2 flex flex-wrap items-center gap-4 text-xs text-ink-2">
      <span className="flex items-center gap-2">
        {meta.name} {meta.low}
        <span className="h-2.5 w-40 rounded-sm" style={{ background: `linear-gradient(to right, ${r.ramp.join(",")})` }} />
        {meta.high}
      </span>
      <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: r.masked_colour }} />cloud, shadow or no data (left out)</span>
    </div>
  );
}

function MapViewer({ r }: { r: RemoteSensingResult }) {
  const withMaps = r.scenes.map((s, i) => ({ s, i })).filter((x) => x.s.maps);
  const [sel, setSel] = useState(withMaps.length ? withMaps[withMaps.length - 1].i : 0);
  const [layer, setLayer] = useState<string>(r.map_index);
  const s = r.scenes[sel];
  const src = s?.maps?.[layer] ?? s?.maps?.true_colour;
  const indexName = r.indices.find((i) => i.key === r.map_index)?.name ?? r.map_index;
  return (
    <div>
      <div className="flex flex-wrap items-center gap-1.5" role="tablist" aria-label="Date">
        {withMaps.map(({ s: sc, i }) => (
          <button key={i} type="button" role="tab" aria-selected={sel === i} onClick={() => setSel(i)}
            className={cn("rounded-full border px-2.5 py-0.5 text-xs tabular-nums", sel === i ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-2 hover:bg-surface-2")}>
            {sc.date ? short(day(sc.date)) : sc.name}
            {sc.cloud_share != null && sc.cloud_share >= 0.05 && <span className="ml-1 text-ink-3">☁ {pct(sc.cloud_share)}</span>}
          </button>
        ))}
        <span className="mx-2 h-4 w-px bg-line" />
        {[["true_colour", "True colour"], [r.map_index, indexName]].map(([k, l]) => (
          <button key={k} type="button" onClick={() => setLayer(k)}
            className={cn("rounded-md px-2 py-0.5 text-xs", layer === k ? "bg-ink text-surface" : "text-ink-2 hover:bg-surface-2")}>{l}</button>
        ))}
      </div>
      {s && src ? (
        <div className="mt-3">
          <MapImage src={src} outlines={s.outlines} alt={`${layer === "true_colour" ? "True colour" : indexName} on ${long(s.date)}`} />
          {layer !== "true_colour" ? <RampLegend r={r} index={r.map_index} /> : <p className="mt-2 text-xs text-ink-3">Red, green and blue bands, contrast stretched. Clouds look white.</p>}
          <p className="mt-1 text-xs text-ink-3">
            {long(s.date)} · {s.resolution_m} m pixels{s.decimated > 1 ? ` (read every ${s.decimated}th pixel: large area)` : ""} · usable over the fields {pct(s.valid_share)}
            {s.warning ? ` · ${s.warning}` : ""}
          </p>
        </div>
      ) : <p className="mt-3 text-sm text-ink-3">No map for this date.</p>}
    </div>
  );
}

function SeriesChart({ r }: { r: RemoteSensingResult }) {
  const [index, setIndex] = useState(r.indices[0]?.key ?? "ndvi");
  const fields = r.fields.slice(0, 8);
  // one line segment per season: lines join across cloudy dates but break across gaps of more than GAP_DAYS,
  // where a straight line would suggest data that is not there
  const { data, segments } = useMemo(() => {
    const dates = [...new Set(fields.flatMap((f) => f.series.map((p) => p.date).filter((d): d is string => !!d)))].map(day).sort((a, b) => a - b);
    const seg = new Map<number, number>();
    dates.forEach((t, k) => seg.set(t, k > 0 && t - dates[k - 1] > GAP_DAYS * 864e5 ? (seg.get(dates[k - 1]) ?? 0) + 1 : (seg.get(dates[k - 1]) ?? 0)));
    const byDate = new Map<number, Record<string, number | null>>();
    for (const f of fields) {
      for (const p of f.series) {
        if (!p.date) continue;
        const t = day(p.date);
        const row = byDate.get(t) ?? { t };
        const sg = seg.get(t) ?? 0;
        row[sg ? `${f.id}~${sg}` : f.id] = p[index] as number | null;
        row[`${f.id}__clear`] = p.clear ? 1 : 0;
        byDate.set(t, row);
      }
    }
    return { data: [...byDate.values()].sort((a, b) => (a.t as number) - (b.t as number)), segments: Math.max(0, ...seg.values()) + 1 };
  }, [fields, index]);
  const meta = r.indices.find((i) => i.key === index);
  const shared = fields.length > 0 && fields.every((f) => f.sowing_date === fields[0].sowing_date && f.crop === fields[0].crop) ? fields[0].stages : [];
  if (data.length < 2) return <p className="text-sm text-ink-3">A time series needs two or more dated scenes.</p>;
  const ts = data.map((d) => d.t as number);
  const lo = Math.min(...ts, ...shared.map((s) => day(s.start)));
  const hi = Math.max(...ts, ...shared.map((s) => day(s.end)));
  return (
    <div>
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h3 className="text-sm font-medium">Median {meta?.name} per field over time</h3>
        <div className="flex gap-1">
          {r.indices.map((i) => (
            <button key={i.key} type="button" onClick={() => setIndex(i.key)}
              className={cn("rounded-md px-2 py-0.5 text-xs", index === i.key ? "bg-ink text-surface" : "text-ink-2 hover:bg-surface-2")}>{i.name}</button>
          ))}
        </div>
      </div>
      <p className="text-xs text-ink-3">
        Hollow points: less than 80% of the field was clear that day, so the value is less reliable. Lines break across gaps of more than {GAP_DAYS} days.
        {shared.length ? ` Shaded: FAO-56 stages from the sowing date (${long(fields[0].sowing_date)}) and the crop's stage lengths.` : ""}
      </p>
      <div className="mt-2 h-72">
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 16, right: 16, bottom: 4, left: 0 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="2 4" vertical={false} />
            {shared.map((s, k) => (
              <ReferenceArea key={s.stage} x1={day(s.start)} x2={day(s.end)} fill={k % 2 ? "var(--surface-2)" : "var(--surface)"} fillOpacity={1} ifOverflow="hidden"
                label={(day(s.end) - day(s.start)) / (hi - lo) > 0.09 ? { value: s.stage, position: "insideTop", fill: "var(--ink-3)", fontSize: 10 } : undefined} />
            ))}
            <XAxis dataKey="t" type="number" scale="time" domain={[lo, hi]} tickFormatter={short} {...axis} />
            <YAxis {...axis} width={40} domain={[meta?.low ?? 0, meta?.high ?? 1]} tickFormatter={(v: number) => v.toFixed(1)} />
            <Tooltip contentStyle={tooltipStyle} labelFormatter={(t) => short(Number(t))}
              formatter={(v, k) => [f2(v as number), fields.find((f) => f.id === String(k).split("~")[0])?.name ?? String(k)]} />
            <Legend itemSorter={null} wrapperStyle={{ fontSize: 12 }} formatter={(k: string) => <span className="text-ink-2">{fields.find((f) => f.id === k)?.name ?? k}</span>} />
            {fields.flatMap((f, i) => Array.from({ length: segments }, (_, sg) => {
              const key = sg ? `${f.id}~${sg}` : f.id;
              return (
                <Line key={key} dataKey={key} stroke={SERIES[i]} strokeWidth={2} isAnimationActive={false} connectNulls legendType={sg ? "none" : "line"}
                  dot={(props: { cx?: number; cy?: number; payload?: Record<string, number>; index?: number }) => {
                    const { cx, cy, payload, index: k } = props;
                    if (cx == null || cy == null || payload?.[key] == null) return <g key={`${key}-${k}`} />;
                    const clear = payload[`${f.id}__clear`] === 1;
                    return <circle key={`${key}-${k}`} cx={cx} cy={cy} r={4} stroke={SERIES[i]} strokeWidth={2} fill={clear ? SERIES[i] : "var(--surface)"} />;
                  }} />
              );
            }))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      {r.fields.length > 8 && <p className="text-xs text-ink-3">The first 8 fields are drawn; all are in the table below.</p>}
    </div>
  );
}

const CLASSES = ["bare or water", "sparse", "moderate", "dense"];

function ClassBar({ c, ramp }: { c: Record<string, number> | null | undefined; ramp: string[] }) {
  if (!c) return <span className="text-ink-3">–</span>;
  const colours = [ramp[0], ramp[2], ramp[4], ramp[6]];
  return (
    <span className="flex h-2.5 w-28 gap-px overflow-hidden rounded-sm ring-1 ring-line" title={CLASSES.map((k) => `${k}: ${pct(c[k])}`).join(", ")}>
      {CLASSES.map((k, i) => (c[k] ? <span key={k} style={{ width: `${c[k] * 100}%`, background: colours[i] }} /> : null))}
    </span>
  );
}

function stabilityText(a: number | null | undefined): string {
  if (a == null) return "–";
  return a >= 0.6 ? "stable" : a >= 0.3 ? "partly stable" : "unstable";
}

function FieldTable({ r }: { r: RemoteSensingResult }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-ink-3">
          <tr className="border-b border-line">
            <th className="py-1.5 pr-3 font-normal">Field</th>
            <th className="py-1.5 pr-3 font-normal">Area (ha)</th>
            <th className="py-1.5 pr-3 font-normal">Clear dates</th>
            <th className="py-1.5 pr-3 font-normal">NDVI peak</th>
            <th className="py-1.5 pr-3 font-normal">Latest clear NDVI</th>
            <th className="py-1.5 pr-3 font-normal">Cover on that date</th>
            <th className="py-1.5 pr-3 font-normal">Zone pattern</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line tabular-nums">
          {r.fields.map((f) => {
            const latest = [...f.per_scene].reverse().find((p) => (p.valid_share ?? 0) >= 0.8 && p.indices.ndvi?.median != null);
            const sc = f.season_check;
            return (
              <tr key={f.id}>
                <td className="py-1.5 pr-3">{f.name}<span className="block text-xs text-ink-3">{f.crop}{f.sowing_date ? `, sown ${long(f.sowing_date)}` : ""}</span></td>
                <td className="py-1.5 pr-3" title="From the pixels inside the boundary; recorded area in brackets">{f2(f.raster_area_ha)}{f.recorded_area_ha ? <span className="text-ink-3"> ({f2(f.recorded_area_ha)})</span> : null}</td>
                <td className="py-1.5 pr-3">{f.clear_scenes} of {f.series.length}</td>
                <td className="py-1.5 pr-3">
                  {sc ? <>{f2(sc.peak_ndvi)} on {long(sc.peak_date)}<span className="block text-xs text-ink-3">day {sc.peak_day}, {sc.peak_stage}{sc.peak_in_expected_stage ? "" : " (expected in development or mid-season)"}</span></> : "–"}
                </td>
                <td className="py-1.5 pr-3">{latest ? <>{f2(latest.indices.ndvi.median)}<span className="block text-xs text-ink-3">{long(latest.date)}, p10–p90 {f2(latest.indices.ndvi.p10)}–{f2(latest.indices.ndvi.p90)}</span></> : "–"}</td>
                <td className="py-1.5 pr-3"><ClassBar c={latest?.ndvi_classes} ramp={r.ramp} /></td>
                <td className="py-1.5 pr-3">
                  {f.stability ? <>{stabilityText(f.stability.median_zone_agreement)}<span className="block text-xs text-ink-3">zone agreement {f2(f.stability.median_zone_agreement)}, r {f2(f.stability.median_pearson_r)}</span></> : <span className="text-ink-3">one clear canopy date</span>}
                  {f.stability_other_seasons ? <span className="block text-xs text-ink-3">other seasons: {f2(f.stability_other_seasons.median_zone_agreement)}</span> : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-2 max-w-3xl text-xs text-ink-3">
        Cover bar: share of the field that is bare or water (NDVI under 0.2), sparse (0.2–0.4), moderate (0.4–0.6) and dense (over 0.6); broad bands for reading, not
        thresholds for a crop. Zone pattern: how well zones drawn on other clear dates of the same season, with the crop up, agree with the zones shown (adjusted Rand index; 1 = the same
        zones, 0 = chance). As a rough guide, 0.6 or more is stable, under 0.3 unstable; act on zones only where they are stable. "Other seasons" compares with canopy dates of other seasons in the analysis: whether the pattern persists from year to year.
      </p>
    </div>
  );
}

function Zones({ r }: { r: RemoteSensingResult }) {
  if (!r.zone_maps.length) return null;
  const k = r.zone_colours.length;
  return (
    <div className="space-y-6">
      {r.zone_maps.map((zm) => (
        <div key={zm.scene} className="grid gap-6 xl:grid-cols-[minmax(0,22rem)_1fr]">
          <div>
            <MapImage src={zm.map} outlines={zm.outlines} alt={`Management zones from ${long(zm.date)}`} />
            <div className="mt-2 flex flex-wrap gap-3 text-xs text-ink-2">
              {r.zone_colours.map((c, i) => <span key={c} className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: c }} />Zone {i + 1}{i === 0 ? " (lowest)" : i === k - 1 ? " (highest)" : ""}</span>)}
            </div>
            <p className="mt-1 text-xs text-ink-3">Drawn from {r.indices.find((i) => i.key === (r.params.zone_index as string))?.name ?? "NDVI"} on {long(zm.date)}, the clear date with each field's highest median (peak canopy).</p>
          </div>
          <div className="grid content-start gap-x-8 gap-y-5 2xl:grid-cols-2">
            {zm.fields.map((fid) => {
              const f = r.fields.find((x) => x.id === fid);
              if (!f) return null;
              return (
                <div key={fid}>
                  <h4 className="text-sm font-medium">{f.name}</h4>
                  {f.zones ? (
                    <>
                      <table className="mt-1 text-sm tabular-nums">
                        <thead className="text-left text-xs text-ink-3"><tr><th className="pr-4 font-normal">Zone</th><th className="pr-4 font-normal">Mean</th><th className="pr-4 font-normal">Range</th><th className="pr-4 font-normal">Area (ha)</th><th className="pr-4 font-normal">Share</th></tr></thead>
                        <tbody>
                          {f.zones.zones.map((z) => (
                            <tr key={z.zone}>
                              <td className="pr-4"><span className="mr-1.5 inline-block h-2.5 w-2.5 rounded-sm align-middle" style={{ background: r.zone_colours[z.zone - 1] }} />{z.zone}</td>
                              <td className="pr-4">{f2(z.mean)}</td><td className="whitespace-nowrap pr-4">{f2(z.min)}–{f2(z.max)}</td><td className="pr-4">{f2(z.area_ha)}</td><td className="pr-4">{pct(z.share)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      <p className="mt-1 text-xs text-ink-3">
                        Zones explain {pct(f.zones.variance_explained)} of the variation; {pct(f.zones.coherence)} of neighbouring pixels share a zone.
                        {f.stability ? ` Pattern ${stabilityText(f.stability.median_zone_agreement)} across ${f.stability.pairs.length + 1} canopy dates of this season.` : " Only one clear canopy date this season, so stability is not checked."}
                      </p>
                    </>
                  ) : <p className="text-xs text-ink-3">{f.zones_note ?? "No zones."}</p>}
                </div>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}

function SceneTable({ r }: { r: RemoteSensingResult }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-ink-3">
          <tr className="border-b border-line">
            <th className="py-1.5 pr-3 font-normal">Date</th>
            <th className="py-1.5 pr-3 font-normal">Data</th>
            <th className="py-1.5 pr-3 font-normal">Cloud over fields</th>
            <th className="py-1.5 pr-3 font-normal">Usable</th>
            {r.indices.map((i) => <th key={i.key} className="py-1.5 pr-3 font-normal">{i.name} (median, area)</th>)}
            <th className="py-1.5 pr-3 font-normal">Offset</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line tabular-nums">
          {r.scenes.map((s) => (
            <tr key={`${s.name}-${s.date}`}>
              <td className="py-1.5 pr-3 whitespace-nowrap" title={s.name}>{long(s.date)}</td>
              <td className="py-1.5 pr-3"><OriginBadge origin={s.origin} /></td>
              <td className="py-1.5 pr-3">{s.cloud_mask === "none" ? "not masked" : pct(s.cloud_share)}</td>
              <td className="py-1.5 pr-3">{pct(s.valid_share)}</td>
              {r.indices.map((i) => <td key={i.key} className="py-1.5 pr-3">{s.missing_indices.includes(i.key) ? "no band" : f2(s.indices[i.key]?.median)}</td>)}
              <td className="py-1.5 pr-3" title={s.offset_note}>{s.offset_dn === 0 ? "none" : s.offset_dn}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function RemoteSensingView({ result: r }: { result: RemoteSensingResult }) {
  return (
    <div className="space-y-10">
      <div>
        <div className="flex flex-wrap items-center gap-2 text-sm text-ink-2">
          <OriginBadge origin={r.data_origin} />
          <span>{r.summary.scenes} scene{r.summary.scenes === 1 ? "" : "s"}, {long(r.summary.first)} to {long(r.summary.last)}; {r.summary.fields} field{r.summary.fields === 1 ? "" : "s"}</span>
        </div>
        {r.licences.map((l) => <p key={l} className="mt-1 text-xs text-ink-3">{l}</p>)}
      </div>
      <section><MapViewer r={r} /></section>
      {r.fields.length > 0 && <section><SeriesChart r={r} /></section>}
      {r.fields.length > 0 && <section><h3 className="mb-2 text-sm font-medium">Fields</h3><FieldTable r={r} /></section>}
      {r.zone_maps.length > 0 && <section><h3 className="mb-2 text-sm font-medium">Management zones</h3><Zones r={r} /></section>}
      <section>
        <h3 className="mb-2 text-sm font-medium">Scenes</h3>
        <SceneTable r={r} />
        <ul className="mt-2 space-y-1 text-xs text-ink-3">{r.offset_notes.map((n) => <li key={n}>{n}</li>)}</ul>
      </section>
      <section>
        <h3 className="mb-2 text-sm font-medium">Indices</h3>
        <ul className="space-y-1 text-sm text-ink-2">{r.indices.map((i) => <li key={i.key}><span className="font-medium">{i.name}</span> = {i.formula} <span className="text-ink-3">({i.reference})</span></li>)}</ul>
      </section>
      <Notes notes={r.notes} />
    </div>
  );
}
