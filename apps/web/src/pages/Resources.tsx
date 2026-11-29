import { useState } from "react";
import { Link } from "react-router-dom";
import { RunPicker, RunStatus, useAnalysis } from "@/components/AnalysisKit";
import { PageHeader } from "@/components/PageHeader";
import { ResourceTimeline, TraceHeader, type TraceResult } from "@/components/TraceResults";
import { TRACE_PLUGIN } from "@/pages/Scheduling";

function View({ r }: { r: TraceResult }) {
  const [alg, setAlg] = useState(r.algorithms[0]);
  return (
    <div className="space-y-8">
      <TraceHeader r={r} />
      <label className="flex items-center gap-2 text-sm text-ink-2">
        Scheduler
        <select value={alg} onChange={(e) => setAlg(e.target.value)} className="rounded-md border border-line bg-surface px-2 py-1 text-sm">
          {r.algorithms.map((a) => <option key={a} value={a}>{r.names[a]}</option>)}
        </select>
      </label>
      <ResourceTimeline r={r} alg={alg} />
    </div>
  );
}

export default function Resources() {
  const a = useAnalysis(TRACE_PLUGIN);
  return (
    <div>
      <PageHeader title="Resources" lead="CPU use, queues, power draw, down time and link traffic of every node over time, from simulations traced on the Scheduling page." />
      <p className="mb-6 max-w-3xl rounded-lg bg-surface-2 p-3 text-sm text-ink-2">
        These are simulated nodes. Live monitoring of real gateways and servers needs an agent on each device and is not implemented; real sensor readings are on the
        Devices and Digital twin pages.
      </p>
      <RunPicker a={a} label="Traced run" />
      <RunStatus a={a} empty={<><h2 className="font-semibold">No traced simulation yet</h2><p className="mt-1 max-w-xl text-sm text-ink-2">Run one on the <Link to="/scheduling" className="text-accent hover:underline">Scheduling</Link> page; its resource timeline appears here.</p></>} />
      {a.result ? <View r={a.result as TraceResult} /> : null}
    </div>
  );
}
