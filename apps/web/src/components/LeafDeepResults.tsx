import { Notes } from "@/components/AnalysisKit";
import { OriginBadge } from "@/components/StatusBadge";
import { cn } from "@/lib/cn";

type Sum = { n: number; mean: number | null; half_width: number };
type TestRow = { other: string; p_holm: number; significant: boolean; outcome: string; mean_difference: number };
type Cost = {
  fit_s: Sum; predict_ms_per_photo: Sum; trained_bytes: number; trained_parameters: number | null;
  backbone: string | null; backbone_parameters: number | null; backbone_seconds_per_photo: number | null;
};
export type LeafDeepResult = {
  kind: "vision.deep"; title: string; data_origin: string;
  dataset: { name: string; rows: number };
  photos: number; classes: string[]; class_counts: Record<string, number>; grouped: boolean;
  cv: { folds: number; repeats: number; scores: number };
  approaches: string[]; names: Record<string, string>;
  table: Record<string, Record<string, Sum>>; reference: string;
  tests: Record<string, { rows: TestRow[] }>;
  recall: Record<string, Record<string, number | null>>;
  confusion: { approach: string; labels: string[]; matrix: number[][] };
  cost: Record<string, Cost>;
  backbones: Record<string, { name: string; weights: string; weights_file: string; parameters: number; embedding: number; imagenet_top1: number | null; seconds_per_photo: number }>;
  training: Record<string, { fold: number; epochs_run: number; best_epoch: number }[]>;
  notes: string[]; runtime_s: number;
};

const ci = (s: Sum | undefined, d = 3) => (!s || s.mean == null ? "–" : `${s.mean.toFixed(d)} ± ${s.half_width.toFixed(d)}`);
const p = (v: number) => (v < 0.001 ? "p < 0.001" : `p = ${v.toFixed(3)}`);
const bytes = (n: number) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} kB`);
const label = (c: string) => c.replace(/_/g, " ");
const OUTCOME: Record<string, [string, string]> = {
  better: ["Significantly worse", "text-ink-2"],
  worse: ["Significantly better", "text-[var(--st-implemented)]"],
  "no significant difference": ["No significant difference", "text-ink-3"],
};

export function LeafDeepView({ result: r }: { result: LeafDeepResult }) {
  const order = [...r.approaches].sort((a, b) => (r.table[b].f1_macro.mean ?? 0) - (r.table[a].f1_macro.mean ?? 0));
  const tests = Object.fromEntries(r.tests.f1_macro.rows.map((t) => [t.other, t]));
  const perPhoto = (a: string) => {
    const c = r.cost[a];
    return (c.backbone_seconds_per_photo ?? 0) * 1000 + (c.predict_ms_per_photo.mean ?? 0);
  };
  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-center gap-3 text-sm text-ink-2">
        <OriginBadge origin={r.data_origin} />
        <span>
          {r.photos} photos in {r.classes.length} classes from {r.dataset.name}; {r.cv.folds} folds × {r.cv.repeats} repeats
          {r.grouped ? ", whole leaves kept on one side" : ""}; {Math.round(r.runtime_s / 60)} min
        </span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[54rem] text-sm">
          <thead className="text-left text-xs text-ink-3">
            <tr className="border-b border-line">
              <th className="py-2 pr-3 font-normal">Approach</th>
              <th className="py-2 pr-3 font-normal">Macro F1</th>
              <th className="py-2 pr-3 font-normal">Accuracy</th>
              <th className="py-2 pr-3 font-normal">Against {r.names[r.reference]}</th>
              <th className="py-2 pr-3 font-normal">Training per fold</th>
              <th className="py-2 pr-3 font-normal">Time per photo</th>
              <th className="py-2 pr-3 font-normal">Size</th>
            </tr>
          </thead>
          <tbody>
            {order.map((a) => {
              const t = tests[a];
              const [txt, cls] = t ? OUTCOME[t.outcome] : ["Reference", "text-ink-2"];
              const c = r.cost[a];
              const bb = c.backbone ? r.backbones[c.backbone] : null;
              const ep = r.training[a]?.map((x) => x.best_epoch);
              return (
                <tr key={a} className="border-b border-line/60 align-top">
                  <td className="py-1.5 pr-3">{r.names[a]}
                    {ep ? <span className="block text-[11px] text-ink-3">best epoch {Math.min(...ep)}–{Math.max(...ep)}</span> : null}
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums">{ci(r.table[a].f1_macro)}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{ci(r.table[a].accuracy)}</td>
                  <td className={cn("py-1.5 pr-3", cls)}>{txt}{t ? <span className="block text-[11px] text-ink-3">{p(t.p_holm)}</span> : null}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{(c.fit_s.mean ?? 0) < 1 ? (c.fit_s.mean ?? 0).toFixed(2) : (c.fit_s.mean ?? 0).toFixed(0)} s</td>
                  <td className="py-1.5 pr-3 tabular-nums">{perPhoto(a).toFixed(1)} ms</td>
                  <td className="py-1.5 pr-3 tabular-nums">
                    {bytes(c.trained_bytes)}
                    {bb ? <span className="block text-[11px] text-ink-3">+ {bb.name}, {(bb.parameters / 1e6).toFixed(1)} M weights</span> : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <p className="mt-2 max-w-3xl text-xs text-ink-3">
          Mean over {r.cv.scores} folds with the corrected 95% interval; corrected resampled t-tests against {r.names[r.reference]}, Holm-corrected.
          Time per photo includes the frozen network where one is used, measured on this computer with one CPU thread. Size is what is trained per
          collection; a pretrained network adds its own weights.
        </p>
      </div>
      <div className="overflow-x-auto">
        <h3 className="text-sm font-medium">Recall per class</h3>
        <p className="text-xs text-ink-3">Share of each class's photos recognised, out of fold (first repetition).</p>
        <table className="mt-2 text-sm">
          <thead className="text-left text-xs text-ink-3">
            <tr className="border-b border-line">
              <th className="py-1.5 pr-4 font-normal">Approach</th>
              {r.classes.map((c) => <th key={c} className="py-1.5 pr-4 font-normal">{label(c)} ({r.class_counts[c]})</th>)}
            </tr>
          </thead>
          <tbody>
            {order.map((a) => (
              <tr key={a} className="border-b border-line/60 tabular-nums">
                <td className="py-1 pr-4">{r.names[a]}</td>
                {r.classes.map((c) => <td key={c} className="py-1 pr-4">{r.recall[a][c] == null ? "–" : r.recall[a][c]!.toFixed(2)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Notes notes={r.notes} />
    </div>
  );
}
