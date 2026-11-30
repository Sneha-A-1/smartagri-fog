import { useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  useDeleteImageDataset, useDiagnose, useImageDatasets, useImageExamples, useMlModels, usePlugins, useUpdateImageDataset, useUploadImageDataset,
} from "@/api/hooks";
import type { components } from "@/api/schema";
import { ci, NumField, RunPicker, RunStatus, TabBar, useAnalysis } from "@/components/AnalysisKit";
import { Button } from "@/components/Button";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { type MlResult, MlResultsView } from "@/components/MlResults";
import { type LeafDeepResult, LeafDeepView } from "@/components/LeafDeepResults";
import { PageHeader } from "@/components/PageHeader";
import { OriginBadge } from "@/components/StatusBadge";
import { ContributionBars } from "@/components/XaiResults";
import { cn } from "@/lib/cn";
import { formatTime } from "@/lib/format";

const PLUGIN = "analysis:crop_health";
type Collection = components["schemas"]["ImageDatasetOut"];
type Tab = "collections" | "train" | "deep" | "diagnose";

const MODELS: [string, string, boolean][] = [
  ["majority", "Majority class (baseline)", true],
  ["logistic_regression", "Logistic regression", true],
  ["random_forest", "Random forest", true],
  ["hist_gradient_boosting", "Gradient boosting (histogram)", true],
  ["xgboost", "XGBoost", false],
  ["lightgbm", "LightGBM", false],
  ["knn", "K-nearest neighbours", true],
  ["svm", "Support vector machine", true],
  ["naive_bayes", "Naive Bayes (Gaussian)", false],
  ["decision_tree", "Decision tree", false],
  ["mlp", "Neural network (MLP)", false],
];

const mb = (n: number) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} kB`);

// --- photo collections ---------------------------------------------------------------------------------------

function UploadForm({ onUploaded }: { onUploaded: (id: string) => void }) {
  const ref = useRef<HTMLInputElement>(null);
  const upload = useUploadImageDataset();
  const [file, setFile] = useState<File | null>(null);
  const [form, setForm] = useState({ name: "", origin: "real", source_note: "" });
  const input = "w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm";
  return (
    <form className="space-y-3 rounded-xl border border-line bg-surface p-4" onSubmit={(e) => {
      e.preventDefault();
      if (file) upload.mutate({ file, ...form }, { onSuccess: (d) => { setFile(null); setForm({ name: "", origin: "real", source_note: "" }); onUploaded(d.id); } });
    }}>
      <h2 className="font-semibold">Upload leaf photos</h2>
      <p className="text-xs text-ink-2">One ZIP file with a folder per class (for example <code>healthy/</code>, <code>early_blight/</code>), or a <code>labels.csv</code> with columns file, label and, optionally, group.</p>
      <input ref={ref} type="file" accept=".zip" className="hidden" aria-label="ZIP of leaf photos"
        onChange={(e) => { const f = e.target.files?.[0] ?? null; setFile(f); if (f && !form.name) setForm({ ...form, name: f.name.replace(/\.zip$/i, "") }); e.target.value = ""; }} />
      <Button onClick={() => ref.current?.click()} className="w-full">{file ? `${file.name} (${mb(file.size)})` : "Choose a ZIP file"}</Button>
      {file && (
        <>
          <label className="block text-sm"><span className="mb-1 block text-xs text-ink-3">Name</span>
            <input className={input} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </label>
          <fieldset className="text-sm">
            <legend className="mb-1 text-xs text-ink-3">Where the photos come from</legend>
            {[["real", "Real photos of leaves"], ["synthetic", "Drawn or generated"], ["derived", "Edited or augmented real photos"]].map(([k, l]) => (
              <label key={k} className="flex items-center gap-2 py-0.5"><input type="radio" checked={form.origin === k} onChange={() => setForm({ ...form, origin: k })} />{l}</label>
            ))}
          </fieldset>
          <label className="block text-sm"><span className="mb-1 block text-xs text-ink-3">Source and licence (for citing it)</span>
            <textarea rows={2} className={input} placeholder="e.g. PlantVillage (Hughes & Salathé 2015), tomato classes, CC0" value={form.source_note} onChange={(e) => setForm({ ...form, source_note: e.target.value })} />
          </label>
          {upload.error && <p className="text-sm text-danger">{upload.error.message}</p>}
          <Button type="submit" variant="primary" className="w-full" disabled={upload.isPending}>{upload.isPending ? "Uploading and checking…" : "Upload"}</Button>
        </>
      )}
      <p className="text-[11px] text-ink-3">Up to 1 GB and 20,000 photos. Photos stay inside the ZIP in the platform's data folder.</p>
    </form>
  );
}

function AdviceEditor({ c }: { c: Collection }) {
  const update = useUpdateImageDataset();
  const [draft, setDraft] = useState<Record<string, string>>(c.advice);
  const changed = Object.keys(c.classes).some((k) => (draft[k] ?? "") !== (c.advice[k] ?? ""));
  return (
    <section>
      <h3 className="font-semibold">Advice per class</h3>
      <p className="mt-1 max-w-3xl text-sm text-ink-2">
        Shown with a diagnosis of that class. Write it yourself or ask an agronomist; the platform does not invent treatments. Without advice, a
        diagnosis shows only general guidance (confirm with an extension officer before treating).
      </p>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        {Object.keys(c.classes).map((k) => (
          <label key={k} className="block text-sm">
            <span className="mb-1 block text-xs text-ink-3">{k}</span>
            <textarea rows={3} value={draft[k] ?? ""} onChange={(e) => setDraft((d) => ({ ...d, [k]: e.target.value }))}
              className="w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm" placeholder="No advice yet" />
          </label>
        ))}
      </div>
      <div className="mt-3 flex items-center gap-3">
        <Button variant="primary" disabled={!changed || update.isPending}
          onClick={() => update.mutate({ id: c.id, patch: { advice: Object.fromEntries(Object.keys(c.classes).map((k) => [k, draft[k] ?? ""])) } })}>
          Save advice
        </Button>
        {update.isSuccess && !changed && <span className="text-sm text-ink-3">Saved</span>}
        {update.error && <span className="text-sm text-danger">{update.error.message}</span>}
      </div>
    </section>
  );
}

function CollectionDetail({ c }: { c: Collection }) {
  const { data: examples } = useImageExamples(c.id);
  const del = useDeleteImageDataset();
  const [, setSearch] = useSearchParams();
  const [confirm, setConfirm] = useState(false);
  const max = Math.max(...Object.values(c.classes));
  const skipped = Object.entries(c.skipped);
  return (
    <div className="space-y-8">
      <section>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold">{c.name}</h2>
            <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-ink-2">
              <OriginBadge origin={c.origin} /> {c.images.toLocaleString()} photos in {Object.keys(c.classes).length} classes, {mb(c.size_bytes)}
              {c.grouped ? `, ${c.groups} groups from labels.csv` : ", no groups"}
            </p>
            {c.source_note && <p className="mt-1 text-xs text-ink-3">{c.source_note}</p>}
          </div>
          <div className="flex gap-2">
            <Button variant="primary" onClick={() => setSearch({ tab: "train", collection: c.id })}>Train models on it</Button>
            <Button onClick={() => setConfirm(true)}>Delete</Button>
          </div>
        </div>
        {!c.grouped && (
          <p className="mt-3 max-w-3xl rounded-lg bg-surface-2 p-3 text-sm text-ink-2">
            If several photos show the same leaf or plant, add a <code>labels.csv</code> with a group column. Otherwise the same leaf can land in
            both training and testing and the scores will look better than they are.
          </p>
        )}
        {skipped.length > 0 && <p className="mt-2 text-xs text-ink-3">Skipped: {skipped.map(([why, n]) => `${n} ${why}`).join("; ")}.</p>}
      </section>
      <section>
        <h3 className="font-semibold">Classes</h3>
        <div className="mt-3 space-y-4">
          {Object.entries(c.classes).map(([k, n]) => (
            <div key={k} className="grid gap-3 md:grid-cols-[14rem_1fr]">
              <div>
                <p className="text-sm font-medium">{k}</p>
                <div className="mt-1 h-2 rounded-full bg-surface-2"><div className="h-2 rounded-full bg-[var(--series-1)]" style={{ width: `${(100 * n) / max}%` }} /></div>
                <p className="mt-0.5 text-xs text-ink-3">{n} photos</p>
              </div>
              <div className="flex flex-wrap gap-2">
                {(examples ?? []).filter((e) => e.label === k).map((e) => (
                  <img key={e.file} src={e.thumbnail} alt={`${k}: ${e.file}`} title={e.file} className="size-20 rounded-md border border-line object-cover" />
                ))}
              </div>
            </div>
          ))}
        </div>
      </section>
      <AdviceEditor key={c.id + JSON.stringify(c.advice)} c={c} />
      <ConfirmDialog open={confirm} title="Delete this photo collection?" confirmLabel="Delete collection"
        body={`${c.name} and its ZIP file will be removed. Saved model versions trained on it will no longer be able to diagnose.`}
        onCancel={() => setConfirm(false)} onConfirm={() => { del.mutate(c.id); setConfirm(false); setSearch({}); }} />
    </div>
  );
}

function CollectionsTab() {
  const { data, isLoading } = useImageDatasets();
  const [search, setSearch] = useSearchParams();
  const list = data ?? [];
  const selected = list.find((c) => c.id === search.get("collection")) ?? list[0];
  return (
    <div className="grid gap-10 lg:grid-cols-[21rem_1fr]">
      <aside className="space-y-6">
        <UploadForm onUploaded={(id) => setSearch({ collection: id })} />
        {list.length > 0 && (
          <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
            {list.map((c) => (
              <li key={c.id}>
                <button className={cn("block w-full p-3 text-left", selected?.id === c.id && "bg-accent-soft/50")} onClick={() => setSearch({ collection: c.id })}>
                  <span className="block text-sm font-medium">{c.name}</span>
                  <span className="block text-xs text-ink-3">{c.images.toLocaleString()} photos, {Object.keys(c.classes).length} classes, {c.origin}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>
      <section className="min-w-0">
        {selected ? <CollectionDetail key={selected.id} c={selected} /> : !isLoading && (
          <div className="rounded-xl border border-dashed border-line p-8">
            <h2 className="font-semibold">No photo collections yet</h2>
            <p className="mt-1 max-w-xl text-sm text-ink-2">
              Upload a ZIP of labelled leaf photos. To try the page first, upload the synthetic sample{" "}
              <code className="text-xs">docs/data/samples/synthetic-leaves.zip</code> (drawn leaves, not real disease photos). For real photos, see the
              crop-health guide in <code className="text-xs">docs/crop-health.md</code>.
            </p>
          </div>
        )}
      </section>
    </div>
  );
}

// --- training -------------------------------------------------------------------------------------------------

function TrainTab() {
  const a = useAnalysis(PLUGIN);
  const { data } = useImageDatasets();
  const [search] = useSearchParams();
  const list = data ?? [];
  const [chosen, setCollection] = useState(search.get("collection") ?? "");
  const fromRun = (a.job?.params as { image_dataset_id?: string } | undefined)?.image_dataset_id ?? "";
  const collection = chosen || (list.some((c) => c.id === fromRun) ? fromRun : "");
  const current = list.find((c) => c.id === collection);
  const [models, setModels] = useState(MODELS.filter((m) => m[2]).map((m) => m[0]));
  const [nums, setNums] = useState({ folds: 5, repeats: 5, seed: 1, cap: 0 });
  const toggle = (k: string) => setModels((x) => (x.includes(k) ? x.filter((y) => y !== k) : MODELS.map((m) => m[0]).filter((m) => m === k || x.includes(m))));
  return (
    <div className="grid gap-10 lg:grid-cols-[21rem_1fr]">
      <aside>
        <form noValidate className="space-y-5 rounded-xl border border-line bg-surface p-5" onSubmit={(e) => {
          e.preventDefault();
          a.run({ image_dataset_id: collection, models, folds: nums.folds, repeats: nums.repeats, seed: nums.seed, max_per_class: nums.cap > 0 ? nums.cap : null });
        }}>
          <h2 className="font-semibold">Train and compare</h2>
          <label className="block text-sm">
            <span className="mb-1 block text-xs text-ink-3">Photo collection</span>
            <select value={collection} onChange={(e) => setCollection(e.target.value)} className="w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm">
              <option value="">Choose…</option>
              {list.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.images} photos)</option>)}
            </select>
            {current && <span className="mt-1.5 flex items-center gap-2 text-[11px] text-ink-3"><OriginBadge origin={current.origin} />{current.grouped ? "Grouped folds (labels.csv)" : "No groups: one photo per leaf is assumed"}</span>}
          </label>
          <fieldset>
            <legend className="text-xs text-ink-3">Models</legend>
            <div className="mt-2 space-y-1.5">
              {MODELS.map(([k, label]) => (
                <label key={k} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={models.includes(k)} onChange={() => toggle(k)} />{label}</label>
              ))}
            </div>
          </fieldset>
          <div className="grid grid-cols-3 gap-3">
            <NumField label="Folds" value={nums.folds} min={2} max={20} onChange={(v) => setNums((n) => ({ ...n, folds: v }))} />
            <NumField label="Repeats" value={nums.repeats} min={1} max={20} onChange={(v) => setNums((n) => ({ ...n, repeats: v }))} />
            <NumField label="Seed" value={nums.seed} min={0} onChange={(v) => setNums((n) => ({ ...n, seed: v }))} />
          </div>
          <NumField label="Photos per class (0: all)" value={nums.cap} min={0} max={5000} onChange={(v) => setNums((n) => ({ ...n, cap: v }))}
            hint="A seeded sample per class makes large collections faster." />
          {a.start.error && <p className="text-sm text-danger">{a.start.error.message}</p>}
          <Button type="submit" variant="primary" className="w-full" disabled={!collection || models.length === 0 || a.start.isPending || a.active}>
            {a.active ? "Training…" : `Compare ${models.length} models`}
          </Button>
          <p className="text-[11px] text-ink-3">The first run measures every photo (about 1,000 photos a minute on a laptop); later runs reuse the measurements.</p>
        </form>
      </aside>
      <section className="min-w-0">
        <RunPicker a={a} label="Run" />
        <RunStatus a={a} empty={
          <>
            <h2 className="font-semibold">No training run yet</h2>
            <p className="mt-1 max-w-xl text-sm text-ink-2">Each photo is described by colour, lesion, texture and shape measurements, and classifiers are compared on the same seeded folds with confidence intervals and significance tests.</p>
          </>
        } />
        {a.result ? (
          <div className="space-y-10">
            <MlResultsView result={a.result as MlResult} jobId={a.jobId} />
            <PhotoExtras r={a.result as MlResult} />
          </div>
        ) : null}
      </section>
    </div>
  );
}

const DEEP_PLUGIN = "analysis:leaf_deep";
/** [key, label, on by default, plugin needed] */
const APPROACHES: [string, string, boolean, string | null][] = [
  ["measurements:hist_gradient_boosting", "Measurements + gradient boosting", true, null],
  ["measurements:svm", "Measurements + support vector machine", true, null],
  ["cnn", "CNN trained from scratch", true, "deep_model:cnn"],
  ["resnet", "ResNet-18 (ImageNet), frozen + logistic regression", true, "deep_model:resnet"],
  ["efficientnet", "EfficientNet-B0 (ImageNet), frozen + logistic regression", true, "deep_model:efficientnet"],
  ["resnet_finetune", "ResNet-18, last stage fine-tuned (slow)", false, "deep_model:resnet"],
  ["efficientnet_finetune", "EfficientNet-B0, last blocks fine-tuned (slow)", false, "deep_model:efficientnet"],
];

function DeepTab() {
  const a = useAnalysis(DEEP_PLUGIN);
  const { data } = useImageDatasets();
  const { data: plugins } = usePlugins();
  const ok = (id: string | null) => !id || plugins?.find((x) => x.id === id)?.status === "implemented";
  const missing = plugins !== undefined && !ok("deep_model:cnn");
  const list = data ?? [];
  const fromRun = (a.job?.params as { image_dataset_id?: string } | undefined)?.image_dataset_id ?? "";
  const [chosen, setCollection] = useState("");
  const collection = chosen || (list.some((c) => c.id === fromRun) ? fromRun : "");
  const current = list.find((c) => c.id === collection);
  const [picked, setPicked] = useState(APPROACHES.filter((x) => x[2]).map((x) => x[0]));
  const [nums, setNums] = useState({ folds: 5, repeats: 2, seed: 1, cap: 0 });
  const approaches = picked.filter((k) => ok(APPROACHES.find((x) => x[0] === k)![3]));
  const toggle = (k: string) => setPicked((x) => (x.includes(k) ? x.filter((y) => y !== k) : APPROACHES.map((m) => m[0]).filter((m) => m === k || x.includes(m))));
  return (
    <div className="grid gap-10 lg:grid-cols-[21rem_1fr]">
      <aside>
        <form noValidate className="space-y-5 rounded-xl border border-line bg-surface p-5" onSubmit={(e) => {
          e.preventDefault();
          a.run({ image_dataset_id: collection, approaches, folds: nums.folds, repeats: nums.repeats, seed: nums.seed, max_per_class: nums.cap > 0 ? nums.cap : null });
        }}>
          <h2 className="font-semibold">Deep models against measurements</h2>
          <label className="block text-sm">
            <span className="mb-1 block text-xs text-ink-3">Photo collection</span>
            <select value={collection} onChange={(e) => setCollection(e.target.value)} className="w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm">
              <option value="">Choose…</option>
              {list.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.images} photos)</option>)}
            </select>
            {current && <span className="mt-1.5 flex items-center gap-2 text-[11px] text-ink-3"><OriginBadge origin={current.origin} />{current.grouped ? "Grouped folds (labels.csv)" : "No groups: one photo per leaf is assumed"}</span>}
          </label>
          <fieldset>
            <legend className="text-xs text-ink-3">Approaches</legend>
            <div className="mt-2 space-y-1.5">
              {APPROACHES.map(([k, text, , id]) => (
                <label key={k} className="flex items-start gap-2 text-sm">
                  <input type="checkbox" className="mt-1" disabled={!ok(id)} checked={approaches.includes(k)} onChange={() => toggle(k)} />
                  <span className={ok(id) ? "" : "text-ink-3"}>{text}</span>
                </label>
              ))}
            </div>
            {missing && (
              <p className="mt-2 rounded-lg bg-surface-2 p-2 text-[11px] text-ink-2">
                The deep models need PyTorch. Stop the app, run <code>uv sync --group deep</code> once (about 200 MB), and start it again.
              </p>
            )}
          </fieldset>
          <div className="grid grid-cols-3 gap-3">
            <NumField label="Folds" value={nums.folds} min={2} max={20} onChange={(v) => setNums((n) => ({ ...n, folds: v }))} />
            <NumField label="Repeats" value={nums.repeats} min={1} max={10} onChange={(v) => setNums((n) => ({ ...n, repeats: v }))} />
            <NumField label="Seed" value={nums.seed} min={0} onChange={(v) => setNums((n) => ({ ...n, seed: v }))} />
          </div>
          <NumField label="Photos per class (0: all)" value={nums.cap} min={0} max={5000} onChange={(v) => setNums((n) => ({ ...n, cap: v }))}
            hint="Try 30 first: deep models train on the CPU." />
          {a.start.error && <p className="text-sm text-danger">{a.start.error.message}</p>}
          <Button type="submit" variant="primary" className="w-full" disabled={!collection || approaches.length === 0 || a.start.isPending || a.active}>
            {a.active ? "Training…" : `Compare ${approaches.length} approaches`}
          </Button>
          <p className="text-[11px] text-ink-3">
            The first run downloads the ImageNet weights once (about 45 MB for ResNet-18 and 21 MB for EfficientNet-B0). On about 700 photos, the
            default comparison takes 30–45 minutes on a laptop; the fine-tuned networks add about 15 minutes each.
          </p>
        </form>
      </aside>
      <section className="min-w-0">
        <RunPicker a={a} label="Run" />
        <RunStatus a={a} empty={
          <>
            <h2 className="font-semibold">No deep-model comparison yet</h2>
            <p className="mt-1 max-w-xl text-sm text-ink-2">
              A small CNN trained from scratch, and ResNet-18 and EfficientNet-B0 pretrained on ImageNet, are compared with the hand-crafted
              measurements on the same folds, with the same tests, and with their cost per photo.
            </p>
          </>
        } />
        {a.result ? <LeafDeepView result={a.result as LeafDeepResult} /> : null}
      </section>
    </div>
  );
}

function PhotoExtras({ r }: { r: MlResult }) {
  const im = r.images;
  if (!im) return null;
  const ref = r.models.find((m) => m.key === r.reference)?.name ?? r.reference;
  return (
    <section>
      <h3 className="font-semibold">Photos {ref} got wrong</h3>
      <p className="mt-1 max-w-3xl text-sm text-ink-2">
        {im.misclassified_total === 0
          ? "None: every photo was classified correctly by a model that had not seen it (first repetition)."
          : `${im.misclassified_total} of ${im.count} photos were misclassified by a model that had not seen them (first repetition)${im.misclassified.length < im.misclassified_total ? `; a seeded sample of ${im.misclassified.length} is shown` : ""}. Look for patterns: lighting, background, early symptoms or wrong labels.`}
      </p>
      <div className="mt-3 flex flex-wrap gap-3">
        {im.misclassified.map((m) => (
          <figure key={m.file} className="w-28 text-[11px]">
            <img src={m.thumbnail} alt={m.file} title={m.file} className="size-28 rounded-md border border-line object-cover" />
            <figcaption className="mt-1 leading-tight"><span className="text-ink-3">true</span> {m.true}<br /><span className="text-ink-3">predicted</span> <span className="text-danger">{m.predicted}</span></figcaption>
          </figure>
        ))}
      </div>
    </section>
  );
}

// --- diagnosis -----------------------------------------------------------------------------------------------

type Explanation = { base: number; value: number; families: { family: string; contribution: number }[]; method: string; note: string };

type Diagnosis = {
  file: string; error?: string; prediction?: string; confidence?: number; top?: { class: string; probability: number }[];
  leaf_found?: boolean; unusual?: boolean; thumbnail?: string; advice?: string; advice_source?: "collection" | "generic" | "withheld"; cautions?: string[]; reliable?: boolean;
  overlay?: string; explanation?: Explanation | null;
};

function DiagnosisCard({ d }: { d: Diagnosis }) {
  const [seen, setSeen] = useState(false);
  if (d.error) return <div className="rounded-xl border border-line bg-surface p-4 text-sm"><p className="font-medium">{d.file}</p><p className="mt-1 text-danger">{d.error}</p></div>;
  return (
    <div className="grid gap-4 rounded-xl border border-line bg-surface p-4 sm:grid-cols-[10rem_1fr]">
      <figure>
        <img src={seen && d.overlay ? d.overlay : d.thumbnail} alt={seen ? `What was measured in ${d.file}` : d.file} className="w-40 rounded-lg border border-line" />
        {d.overlay && (
          <figcaption className="mt-1.5 text-[11px] text-ink-3">
            <button className="text-accent hover:underline" onClick={() => setSeen((v) => !v)}>{seen ? "Show the photo" : "Show what was measured"}</button>
            {seen && <span className="block">Blue outline: the leaf found. Magenta: non-green leaf areas (possible lesions).</span>}
          </figcaption>
        )}
      </figure>
      <div className="min-w-0 space-y-3">
        <div>
          <p className="truncate text-xs text-ink-3">{d.file}</p>
          <p className="text-xl font-semibold">{d.prediction}</p>
        </div>
        <div className="max-w-md space-y-1.5">
          {d.top?.map((t) => (
            <div key={t.class} className="grid grid-cols-[9rem_1fr_3rem] items-center gap-2 text-sm">
              <span className="truncate">{t.class}</span>
              <span className="h-2 rounded-full bg-surface-2"><span className="block h-2 rounded-full bg-[var(--series-1)]" style={{ width: `${Math.round(t.probability * 100)}%` }} /></span>
              <span className="text-right tabular-nums text-ink-2">{Math.round(t.probability * 100)}%</span>
            </div>
          ))}
        </div>
        {d.cautions && d.cautions.length > 0 && (
          <ul className="space-y-1 rounded-lg bg-[var(--st-simulated-bg)] p-3 text-sm text-[var(--st-simulated)]">
            {d.cautions.map((c) => <li key={c}>{c}</li>)}
          </ul>
        )}
        {d.explanation && (
          <details className="text-sm">
            <summary className="cursor-pointer text-xs text-ink-3">Why {d.prediction}? Which measurements drove it</summary>
            <div className="mt-3 max-w-xl">
              <ContributionBars base={d.explanation.base} value={d.explanation.value} format={(v) => `${Math.round(v * 100)}`} unit="%"
                items={d.explanation.families.map((f) => ({ label: f.family, contribution: f.contribution }))} />
              <p className="mt-2 text-[11px] text-ink-3">{d.explanation.note}</p>
            </div>
          </details>
        )}
        <div className="rounded-lg bg-surface-2 p-3 text-sm">
          <p className="text-xs text-ink-3">{d.advice_source === "collection" ? "Advice written for this class" : d.advice_source === "withheld" ? "Advice withheld" : "General guidance (no advice has been written for this class)"}</p>
          <p className="mt-1">{d.advice}</p>
        </div>
      </div>
    </div>
  );
}

function DiagnoseTab() {
  const { data: models } = useMlModels();
  const [search, setSearch] = useSearchParams();
  const diagnose = useDiagnose();
  const ref = useRef<HTMLInputElement>(null);
  const list = useMemo(() => (models ?? []).filter((m) => m.input === "images"), [models]);
  const m = list.find((x) => x.id === search.get("model")) ?? list[0];
  if (list.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-line p-8">
        <h2 className="font-semibold">No saved crop-health models yet</h2>
        <p className="mt-1 max-w-xl text-sm text-ink-2">Train models on a photo collection, then choose "Save version" next to the best one. Saved versions appear here and can diagnose new photos.</p>
      </div>
    );
  }
  const results = (diagnose.data?.results ?? []) as Diagnosis[];
  return (
    <div className="grid gap-10 lg:grid-cols-[21rem_1fr]">
      <aside className="space-y-4">
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {list.map((x) => (
            <li key={x.id}>
              <button className={cn("block w-full p-3 text-left", m?.id === x.id && "bg-accent-soft/50")} onClick={() => { setSearch({ tab: "diagnose", model: x.id }); diagnose.reset(); }}>
                <span className="block text-sm font-medium">{x.name} <span className="text-ink-3">v{x.version}</span></span>
                <span className="block text-xs text-ink-2">{x.model_name}, macro F1 {ci(x.metrics.f1_macro as never, 2)}</span>
                <span className="block text-[11px] text-ink-3">{x.dataset_name ?? "collection deleted"} · {formatTime(x.created_at)}</span>
              </button>
            </li>
          ))}
        </ul>
      </aside>
      {m && (
        <section className="min-w-0 space-y-6">
          <div>
            <h2 className="text-lg font-semibold">Diagnose with {m.name} v{m.version}</h2>
            <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-ink-2">
              <OriginBadge origin={m.data_origin} /> {m.model_name}, trained on {m.dataset_name ?? "a deleted collection"}; classes: {m.classes.join(", ")}.
            </p>
            {!m.dataset_available && <p className="mt-2 text-sm text-danger">The photo collection is gone or has changed, so this version cannot be re-trained to diagnose.</p>}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <input ref={ref} type="file" accept="image/*" multiple className="hidden" aria-label="Leaf photos"
              onChange={(e) => { const files = Array.from(e.target.files ?? []).slice(0, 20); if (files.length) diagnose.mutate({ id: m.id, files }); e.target.value = ""; }} />
            <Button variant="primary" disabled={!m.dataset_available || diagnose.isPending} onClick={() => ref.current?.click()}>
              {diagnose.isPending ? "Diagnosing…" : "Choose leaf photos"}
            </Button>
            <span className="text-xs text-ink-3">Up to 20 photos. One leaf, filling most of the photo, on a plain background works best.</span>
          </div>
          {diagnose.error && <p className="rounded-lg bg-danger-bg p-3 text-sm text-danger">{diagnose.error.message}</p>}
          <div className="space-y-4">{results.map((d, i) => <DiagnosisCard key={`${d.file}-${i}`} d={d} />)}</div>
          {diagnose.data && <p className="max-w-3xl text-xs text-ink-3">{diagnose.data.note}</p>}
        </section>
      )}
    </div>
  );
}

export default function CropHealth() {
  const [search, setSearch] = useSearchParams();
  const t = search.get("tab");
  const tab: Tab = t === "train" || t === "diagnose" || t === "deep" ? t : "collections";
  return (
    <div>
      <PageHeader
        title="Crop health"
        lead="Upload labelled leaf photos, compare classifiers on colour, lesion and texture measurements with honest statistics, and diagnose new photos with a saved model."
      />
      <TabBar tabs={[["collections", "Photo collections"], ["train", "Train and compare"], ["deep", "Deep models"], ["diagnose", "Diagnose"]]} value={tab}
        onChange={(k) => setSearch(k === "collections" ? {} : { tab: k })} />
      {tab === "collections" && <CollectionsTab />}
      {tab === "train" && <TrainTab />}
      {tab === "deep" && <DeepTab />}
      {tab === "diagnose" && <DiagnoseTab />}
    </div>
  );
}
