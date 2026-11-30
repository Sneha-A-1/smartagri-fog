import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  useDeleteScene, useFarm, useFarms, useFetchScenes, useLoadSceneSample, useScenePreview, useScenes, useSearchScenes, useUploadScene,
} from "@/api/hooks";
import type { components } from "@/api/schema";
import { NumField, RunPicker, RunStatus, SelectField, useAnalysis } from "@/components/AnalysisKit";
import { Button } from "@/components/Button";
import { type RemoteSensingResult, RemoteSensingView } from "@/components/RemoteSensingResults";
import { OriginBadge } from "@/components/StatusBadge";
import { cn } from "@/lib/cn";

type Scene = components["schemas"]["SceneOut"];
const INDICES: [string, string][] = [
  ["ndvi", "NDVI (greenness)"], ["evi", "EVI (greenness, dense canopies)"], ["savi", "SAVI (sparse cover, soil-adjusted)"],
  ["gndvi", "GNDVI (chlorophyll)"], ["ndmi", "NDMI (canopy water)"], ["ndwi", "NDWI (open water)"],
];
const iso = (d: Date) => d.toISOString().slice(0, 10);
const long = (d: string | null | undefined) => (d ? new Date(`${d}T00:00:00Z`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : "date unknown");

function Preview({ scene }: { scene: Scene }) {
  const { data, isLoading, error } = useScenePreview(scene.id);
  if (isLoading) return <p className="text-xs text-ink-3">Loading preview…</p>;
  if (error) return <p className="text-xs text-danger">{error.message}</p>;
  if (!data?.image) return null;
  return (
    <div className="relative">
      <img src={data.image} alt={`True colour, ${long(scene.acquired_on)}`} className="w-full rounded-md border border-line" style={{ imageRendering: "pixelated" }} />
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="pointer-events-none absolute inset-0 h-full w-full" aria-hidden>
        {data.outlines.map((o) => {
          const pts = (o.points as [number, number][]).map(([x, y]) => `${x * 100},${y * 100}`).join(" ");
          return <polygon key={String(o.id)} points={pts} fill="none" stroke="white" vectorEffect="non-scaling-stroke" style={{ strokeWidth: 1.5 }} />;
        })}
      </svg>
    </div>
  );
}

function SceneList({ scenes, selected, onToggle }: { scenes: Scene[]; selected: string[]; onToggle: (id: string) => void }) {
  const del = useDeleteScene();
  const [open, setOpen] = useState("");
  const sorted = [...scenes].sort((a, b) => (a.acquired_on ?? "").localeCompare(b.acquired_on ?? ""));
  return (
    <ul className="divide-y divide-line rounded-lg border border-line">
      {sorted.map((s) => (
        <li key={s.id} className="p-2">
          <div className="flex items-center gap-2">
            <input type="checkbox" checked={selected.includes(s.id)} onChange={() => onToggle(s.id)} aria-label={`Use ${s.name}`} />
            <button type="button" className="min-w-0 flex-1 text-left" onClick={() => setOpen(open === s.id ? "" : s.id)}>
              <span className="block truncate text-sm tabular-nums">{long(s.acquired_on)}</span>
              <span className="flex items-center gap-1.5 text-xs text-ink-3">
                <OriginBadge origin={s.origin} />
                {s.cloud_pct != null ? `${Math.round(s.cloud_pct)}% cloud in image` : "cloud not measured"} · {s.bands.length} bands
              </span>
            </button>
            <button type="button" className="text-xs text-ink-3 hover:text-danger" onClick={() => { if (window.confirm(`Delete ${s.name}? The file is removed from the data folder.`)) del.mutate(s.id); }}>Delete</button>
          </div>
          {open === s.id && <div className="mt-2"><Preview scene={s} /><p className="mt-1 text-[11px] text-ink-3">{s.name}. {s.source_note}</p></div>}
        </li>
      ))}
    </ul>
  );
}

function FindImages({ farmId }: { farmId: string }) {
  const today = new Date();
  const [q, setQ] = useState({ start: iso(new Date(today.getTime() - 180 * 864e5)), end: iso(today), max_cloud_pct: 30 });
  const [pick, setPick] = useState<string[]>([]);
  const s = useSearchScenes();
  const f = useFetchScenes();
  const items = s.data?.items ?? [];
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <label className="text-xs text-ink-3">From<input type="date" value={q.start} onChange={(e) => setQ({ ...q, start: e.target.value })} className="mt-1 w-full rounded-lg border border-line bg-surface px-2 py-1.5 text-sm text-ink" /></label>
        <label className="text-xs text-ink-3">To<input type="date" value={q.end} onChange={(e) => setQ({ ...q, end: e.target.value })} className="mt-1 w-full rounded-lg border border-line bg-surface px-2 py-1.5 text-sm text-ink" /></label>
      </div>
      <NumField label="Most cloud on the whole tile (%)" value={q.max_cloud_pct} min={0} max={100} onChange={(v) => setQ({ ...q, max_cloud_pct: v })} />
      <Button type="button" className="w-full" disabled={s.isPending} onClick={() => { setPick([]); s.mutate({ farm_id: farmId, ...q }); }}>{s.isPending ? "Searching…" : "Find Sentinel-2 images"}</Button>
      {s.error && <p className="text-sm text-danger">{s.error.message}</p>}
      {s.data && (
        <>
          <p className="text-[11px] text-ink-3">{items.length} dates over {s.data.area_km2} km². {s.data.note}</p>
          {items.length > 0 && (
            <ul className="max-h-56 divide-y divide-line overflow-y-auto rounded-lg border border-line">
              {items.map((it) => (
                <li key={it.id} className="flex items-center gap-2 px-2 py-1.5 text-sm">
                  <input type="checkbox" disabled={it.downloaded || (!pick.includes(it.id) && pick.length >= 8)} checked={pick.includes(it.id) || it.downloaded}
                    onChange={() => setPick((x) => (x.includes(it.id) ? x.filter((y) => y !== it.id) : [...x, it.id]))} aria-label={`Download ${it.date}`} />
                  <span className="flex-1 tabular-nums">{long(it.date)}</span>
                  <span className="text-xs text-ink-3">{it.downloaded ? "downloaded" : `tile ${Math.round(it.tile_cloud_pct)}% cloud${it.covers_area ? "" : ", edge of tile"}`}</span>
                </li>
              ))}
            </ul>
          )}
          <Button type="button" variant="primary" className="w-full" disabled={pick.length === 0 || f.isPending}
            onClick={() => f.mutate({ farm_id: farmId, item_ids: pick }, { onSuccess: () => { setPick([]); s.mutate({ farm_id: farmId, ...q }); } })}>
            {f.isPending ? `Downloading ${pick.length}…` : `Download ${pick.length || ""} selected`.replace("  ", " ")}
          </Button>
          <p className="text-[11px] text-ink-3">Only the area around the farm is read (a few hundred kB per date); up to 8 dates at a time.</p>
          {f.error && <p className="text-sm text-danger">{f.error.message}</p>}
        </>
      )}
    </div>
  );
}

function UploadScene({ farmId }: { farmId: string }) {
  const up = useUploadScene();
  const [file, setFile] = useState<File | null>(null);
  const [v, setV] = useState({ name: "", origin: "real", source_note: "", acquired_on: "", band_order: "" });
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (file) up.mutate({ file, ...v, farm_id: farmId }, { onSuccess: () => { setFile(null); setV({ ...v, name: "", acquired_on: "" }); } }); }}>
      <input type="file" accept=".zip,.tif,.tiff" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="block w-full text-sm" />
      <p className="text-[11px] text-ink-3">A ZIP of band files with the band in each name (B02, B03, B04, B08, B11, SCL…), such as a Copernicus Browser export or a SAFE product, or one multi-band GeoTIFF.</p>
      <div className="grid grid-cols-2 gap-3">
        <label className="text-xs text-ink-3">Date (if not in the file)<input type="date" value={v.acquired_on} onChange={(e) => setV({ ...v, acquired_on: e.target.value })} className="mt-1 w-full rounded-lg border border-line bg-surface px-2 py-1.5 text-sm text-ink" /></label>
        <SelectField label="Data" value={v.origin} onChange={(o) => setV({ ...v, origin: o })} options={[["real", "Real"], ["synthetic", "Synthetic"], ["derived", "Derived"]]} />
      </div>
      <label className="block text-xs text-ink-3">Band order (only for one multi-band GeoTIFF)<input value={v.band_order} placeholder="B02,B03,B04,B08" onChange={(e) => setV({ ...v, band_order: e.target.value })} className="mt-1 w-full rounded-lg border border-line bg-surface px-2 py-1.5 text-sm text-ink" /></label>
      <label className="block text-xs text-ink-3">Source<input value={v.source_note} placeholder="Copernicus Browser, downloaded 30 Nov 2026" onChange={(e) => setV({ ...v, source_note: e.target.value })} className="mt-1 w-full rounded-lg border border-line bg-surface px-2 py-1.5 text-sm text-ink" /></label>
      {up.error && <p className="text-sm text-danger">{up.error.message}</p>}
      <Button type="submit" className="w-full" disabled={!file || up.isPending}>{up.isPending ? "Uploading and checking…" : "Upload scene"}</Button>
    </form>
  );
}

export function RemoteSensingTab() {
  const a = useAnalysis("analysis:remote_sensing");
  const { data: farms } = useFarms();
  const sample = useLoadSceneSample();
  const [farmId, setFarmId] = useState("");
  const list = farms ?? [];
  const fid = farmId || list.find((f) => (f.name ?? "").startsWith("Sample: Punjab"))?.id || list[0]?.id || "";
  const { data: farm } = useFarm(fid);
  const { data: scenes } = useScenes(fid || undefined);
  const [selected, setSelected] = useState<string[]>([]);
  const [indices, setIndices] = useState(["ndvi", "evi", "ndmi"]);
  const [opt, setOpt] = useState({ zones: 3, mask_clouds: true, cloud_buffer_m: 0, offset: "auto", seed: 1 });
  const [more, setMore] = useState<"" | "find" | "upload">("");
  const ids = useMemo(() => (scenes ?? []).map((s) => s.id), [scenes]);
  useEffect(() => { setSelected(ids); }, [ids]);
  const fieldsWithBoundary = (farm?.fields ?? []).filter((f) => (f.boundary?.length ?? 0) >= 3).length;
  const use = selected.filter((s) => ids.includes(s));
  const toggleIndex = (k: string) => setIndices((x) => (x.includes(k) ? x.filter((y) => y !== k) : INDICES.map(([i]) => i).filter((i) => i === k || x.includes(i))));
  const go = () => a.run({ scene_ids: use, farm_id: fieldsWithBoundary ? fid : null, indices, zones: opt.zones, mask_clouds: opt.mask_clouds, cloud_buffer_m: opt.cloud_buffer_m, offset: opt.offset, seed: opt.seed });
  return (
    <div className="grid gap-10 lg:grid-cols-[22rem_1fr]">
      <aside className="space-y-5">
        <div className="space-y-4 rounded-xl border border-line bg-surface p-5">
          <h2 className="font-semibold">Satellite images of a farm</h2>
          {list.length > 0 && (
            <SelectField label="Farm" value={fid} onChange={(v) => { setFarmId(v); setMore(""); }} options={list.map((f): [string, string] => [f.id, f.name])} />
          )}
          {fid && farm && fieldsWithBoundary === 0 && (
            <p className="text-xs text-ink-2">This farm has no field boundaries, so images cover about 1 km around its location and are analysed as a whole. <Link to="/farms" className="underline">Draw fields</Link> for per-field results.</p>
          )}
          {fid && (scenes ?? []).length > 0 && <SceneList scenes={scenes ?? []} selected={use} onToggle={(id) => setSelected((x) => (x.includes(id) ? x.filter((y) => y !== id) : [...x, id]))} />}
          {fid && (scenes ?? []).length === 0 && <p className="text-sm text-ink-2">No images for this farm yet. Find free Sentinel-2 images below, or upload one.</p>}
          {fid && (
            <div className="flex gap-2">
              <Button type="button" className={cn("flex-1", more === "find" && "bg-surface-2")} onClick={() => setMore(more === "find" ? "" : "find")}>Find images</Button>
              <Button type="button" className={cn("flex-1", more === "upload" && "bg-surface-2")} onClick={() => setMore(more === "upload" ? "" : "upload")}>Upload</Button>
            </div>
          )}
          {fid && more === "find" && <FindImages farmId={fid} />}
          {fid && more === "upload" && <UploadScene farmId={fid} />}
          <div className="border-t border-line pt-3">
            <button type="button" className="text-left text-xs text-ink-2 underline disabled:opacity-60" disabled={sample.isPending}
              onClick={() => sample.mutate(undefined, { onSuccess: (r) => setFarmId(r.farm_id) })}>
              {sample.isPending ? "Loading the sample…" : "Load the sample: 7 real Sentinel-2 dates over wheat fields near Sangrur, Punjab (2023–24)"}
            </button>
            {sample.error && <p className="mt-1 text-xs text-danger">{sample.error.message}</p>}
            {list.length === 0 && <p className="mt-1 text-xs text-ink-3">Or add your own farm with field boundaries on the <Link to="/farms" className="underline">Farms</Link> page.</p>}
          </div>
        </div>

        {fid && (scenes ?? []).length > 0 && (
          <form noValidate className="space-y-5 rounded-xl border border-line bg-surface p-5" onSubmit={(e) => { e.preventDefault(); go(); }}>
            <h2 className="font-semibold">Analyse</h2>
            <fieldset>
              <legend className="text-xs text-ink-3">Indices</legend>
              <div className="mt-2 space-y-1.5">
                {INDICES.map(([k, l]) => <label key={k} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={indices.includes(k)} onChange={() => toggleIndex(k)} />{l}</label>)}
              </div>
            </fieldset>
            <div className="grid grid-cols-2 gap-3">
              <SelectField label="Zones per field" value={String(opt.zones)} onChange={(v) => setOpt({ ...opt, zones: Number(v) })}
                options={[["0", "None"], ["2", "2"], ["3", "3"], ["4", "4"], ["5", "5"]]} />
              <NumField label="Seed" value={opt.seed} min={0} onChange={(v) => setOpt({ ...opt, seed: v })} />
            </div>
            <details className="text-sm">
              <summary className="cursor-pointer text-xs text-ink-3">Clouds and radiometry</summary>
              <div className="mt-3 space-y-3">
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={opt.mask_clouds} onChange={(e) => setOpt({ ...opt, mask_clouds: e.target.checked })} />Leave out cloud, shadow and snow (scene classification)</label>
                <NumField label="Grow the cloud mask by (m)" value={opt.cloud_buffer_m} min={0} max={500} step={10} onChange={(v) => setOpt({ ...opt, cloud_buffer_m: v })} hint="0 = as classified" />
                <SelectField label="Level-2A offset" value={opt.offset} onChange={(v) => setOpt({ ...opt, offset: v })}
                  options={[["auto", "From the metadata, else from the data"], ["none", "None (values are reflectance × 10000)"], ["minus_1000", "Subtract 1000 (baseline 04.00 or later)"]]} />
              </div>
            </details>
            {a.start.error && <p className="text-sm text-danger">{a.start.error.message}</p>}
            <Button type="submit" variant="primary" className="w-full" disabled={use.length === 0 || indices.length === 0 || a.start.isPending || a.active}>
              {a.active ? "Analysing…" : `Analyse ${use.length} image${use.length === 1 ? "" : "s"}`}
            </Button>
          </form>
        )}
      </aside>
      <section className="min-w-0">
        <RunPicker a={a} label="Analysis" />
        <RunStatus a={a} empty={
          <>
            <h2 className="font-semibold">No analysis yet</h2>
            <p className="mt-1 max-w-xl text-sm text-ink-2">
              Vegetation indices from Sentinel-2 satellite images, 10 m pixels, every few days when the sky is clear: how green each field is on each date, how it
              develops through the season compared with its crop stages, and which parts of a field are consistently weaker. Load the Punjab sample to try it,
              or choose your farm and find images for it.
            </p>
          </>
        } />
        {a.result ? <RemoteSensingView result={a.result as RemoteSensingResult} /> : null}
      </section>
    </div>
  );
}
