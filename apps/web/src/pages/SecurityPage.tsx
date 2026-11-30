import { Fragment, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  useDevices, useFarms, useResetDeviceToken, useSecurityAccess, useSecurityAudit, useSecurityOverview, useUpdateDevice,
} from "@/api/hooks";
import type { components } from "@/api/schema";
import { NumField, RunPicker, RunStatus, SelectField, TabBar, useAnalysis } from "@/components/AnalysisKit";
import { optionLabel } from "@/components/SchemaForm";
import { type SecurityStudyResult, SecurityStudyView } from "@/components/SecurityStudyResults";
import { Button } from "@/components/Button";
import { PageHeader } from "@/components/PageHeader";
import { cn } from "@/lib/cn";

type Check = components["schemas"]["Check"];
type Device = components["schemas"]["DeviceOut"];
type Tab = "overview" | "devices" | "access" | "encryption" | "scheduling";

const STATUS: Record<Check["status"], { label: string; mark: string; cls: string }> = {
  problem: { label: "Problem", mark: "!", cls: "bg-danger text-white" },
  warning: { label: "Warning", mark: "!", cls: "bg-[#c98a1b] text-white" },
  info: { label: "Note", mark: "i", cls: "bg-surface-2 text-ink-2 ring-1 ring-line" },
  ok: { label: "OK", mark: "✓", cls: "bg-accent text-accent-ink" },
};
const when = (t: string | null | undefined) => (t ? new Date(t).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "never");
const ageDays = (t: string | null | undefined) => (t ? Math.floor((Date.now() - new Date(t).getTime()) / 864e5) : null);

function Mark({ s }: { s: Check["status"] }) {
  const m = STATUS[s];
  return <span className={cn("inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold", m.cls)} aria-label={m.label} title={m.label}>{m.mark}</span>;
}

function Overview() {
  const { data, error, isLoading, refetch, isFetching } = useSecurityOverview();
  if (isLoading) return <p className="text-sm text-ink-3">Checking…</p>;
  if (error) return <p className="text-sm text-danger">{error.message}</p>;
  if (!data) return null;
  const areas = [...new Set(data.checks.map((c) => c.area))];
  const order = ["Access", "Encryption", "Devices", "Audit"];
  areas.sort((a, b) => order.indexOf(a) - order.indexOf(b));
  const s = data.served as { host: string; port: number; https: boolean; local_only: boolean; local_mode: boolean };
  return (
    <div className="max-w-4xl space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-line bg-surface p-4">
        <div>
          <p className="text-sm">
            {data.counts.problems > 0 ? <span className="font-medium text-danger">{data.counts.problems} problem{data.counts.problems > 1 ? "s" : ""} to fix</span>
              : data.counts.warnings > 0 ? <span className="font-medium">{data.counts.warnings} warning{data.counts.warnings > 1 ? "s" : ""}, no problems</span>
              : <span className="font-medium">No problems or warnings</span>}
          </p>
          <p className="mt-0.5 text-xs text-ink-3">
            Served on {s.https ? "https" : "http"}://{s.host}:{s.port}, {s.local_only ? "this computer only" : "reachable from the network"}, {s.local_mode ? "local mode" : "accounts and login"}. Checked {when(data.checked_at)}.
          </p>
        </div>
        <Button type="button" onClick={() => refetch()} disabled={isFetching}>{isFetching ? "Checking…" : "Check again"}</Button>
      </div>
      {areas.map((area) => (
        <section key={area}>
          <h2 className="mb-2 text-sm font-medium text-ink-2">{area}</h2>
          <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
            {data.checks.filter((c) => c.area === area).map((c) => (
              <li key={c.id} className="flex gap-3 p-4">
                <Mark s={c.status} />
                <div className="min-w-0">
                  <p className="text-sm font-medium">{c.title}</p>
                  <p className="mt-0.5 text-sm text-ink-2">{c.detail}</p>
                  {c.fix && <p className="mt-1 text-sm"><span className="text-ink-3">What to do: </span>{c.fix}</p>}
                </div>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function TokenShown({ token, onClose }: { token: string; onClose: () => void }) {
  return (
    <div className="rounded-lg border border-accent bg-accent-soft p-3 text-sm">
      <p className="font-medium">New token: copy it to the device now; it is not shown again.</p>
      <code className="mt-2 block break-all rounded bg-surface px-2 py-1 text-xs">{token}</code>
      <div className="mt-2 flex gap-2">
        <Button type="button" onClick={() => navigator.clipboard?.writeText(token)}>Copy</Button>
        <Button type="button" onClick={onClose}>Done</Button>
      </div>
    </div>
  );
}

function Devices() {
  const { data: devices, error } = useDevices();
  const { data: farms } = useFarms();
  const update = useUpdateDevice();
  const reset = useResetDeviceToken();
  const [shown, setShown] = useState<{ id: string; token: string } | null>(null);
  const real = (devices ?? []).filter((d) => !d.simulated);
  const farmName = (id: string) => farms?.find((f) => f.id === id)?.name ?? "";
  const toggle = (d: Device, k: "signed_only" | "disabled") => update.mutate({ id: d.id, patch: { [k]: !d[k] } });
  return (
    <div className="max-w-5xl space-y-8">
      <section>
        <h2 className="text-sm font-medium">Device identities</h2>
        <p className="mt-1 max-w-3xl text-sm text-ink-2">
          Each real device has its own random token; the server stores only its SHA-256 hash. Simulated devices send nothing and need no identity.
          Rotate a token if a device may have been compromised; tick <em>Signed only</em> once the device signs its readings; disable a device you no longer use.
        </p>
        {error && <p className="mt-2 text-sm text-danger">{error.message}</p>}
        {real.length === 0 ? (
          <p className="mt-4 rounded-xl border border-dashed border-line p-4 text-sm text-ink-3">No real devices. Add one on the IoT devices page, unticking "Simulated".</p>
        ) : (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-ink-3">
                <tr className="border-b border-line">
                  <th className="py-1.5 pr-3 font-normal">Device</th>
                  <th className="py-1.5 pr-3 font-normal">Token age</th>
                  <th className="py-1.5 pr-3 font-normal">Last used</th>
                  <th className="py-1.5 pr-3 font-normal">Signed only</th>
                  <th className="py-1.5 pr-3 font-normal">Enabled</th>
                  <th className="py-1.5 pr-3 font-normal" />
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {real.map((d) => {
                  const age = ageDays(d.token_created_at);
                  return (
                    <Fragment key={d.id}>
                      <tr className={cn("align-top", d.disabled && "text-ink-3")}>
                        <td className="py-2 pr-3">{d.name}<span className="block text-xs text-ink-3">{d.kind_label} · {farmName(d.farm_id)}</span>
                          <span className="mt-0.5 flex items-center gap-1.5 text-[11px] text-ink-3">id <code>{d.id}</code>
                            <button type="button" className="underline hover:text-ink" onClick={() => navigator.clipboard?.writeText(d.id)}>copy</button></span></td>
                        <td className="py-2 pr-3 tabular-nums">{age == null ? <span className="text-ink-3">not recorded</span> : <span className={age > 180 ? "text-danger" : ""}>{age} days</span>}</td>
                        <td className="py-2 pr-3">{when(d.token_last_used)}</td>
                        <td className="py-2 pr-3"><input type="checkbox" checked={d.signed_only} onChange={() => toggle(d, "signed_only")} aria-label={`Signed only for ${d.name}`} /></td>
                        <td className="py-2 pr-3"><input type="checkbox" checked={!d.disabled} onChange={() => toggle(d, "disabled")} aria-label={`Enabled: ${d.name}`} /></td>
                        <td className="py-2 pr-3 text-right">
                          <Button type="button" disabled={reset.isPending} onClick={() => {
                            if (window.confirm(`Rotate the token of ${d.name}? The old token stops working at once; the device needs the new one.`))
                              reset.mutate(d.id, { onSuccess: (r) => r.token && setShown({ id: d.id, token: r.token }) });
                          }}>Rotate token</Button>
                        </td>
                      </tr>
                      {shown?.id === d.id && <tr><td colSpan={6} className="pb-3"><TokenShown token={shown.token} onClose={() => setShown(null)} /></td></tr>}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
            {update.error && <p className="mt-2 text-sm text-danger">{update.error.message}</p>}
          </div>
        )}
      </section>
      <section className="max-w-3xl">
        <h2 className="text-sm font-medium">How a device signs its readings</h2>
        <p className="mt-1 text-sm text-ink-2">
          Instead of sending its token, the device sends <code>POST /api/ingest/signed</code> with four headers: its id, the Unix time, a random nonce and an
          HMAC-SHA256 signature. The key is the SHA-256 of the token; the signed message is the time, a newline, the nonce, a newline, then the exact body. The
          server refuses a wrong signature, a time more than 5 minutes off, and a nonce it has already seen, so a captured request cannot be replayed or altered.
          Readings are still readable on the way unless HTTPS is on.
        </p>
        <pre className="mt-3 overflow-x-auto rounded-lg bg-surface-2 p-3 text-xs leading-5">{`key = sha256(token)
message = f"{timestamp}\\n{nonce}\\n" + body_bytes
X-Signature = hex(hmac_sha256(key, message))`}</pre>
        <p className="mt-2 text-sm text-ink-2">
          A ready script using only Python's standard library (works on a Raspberry Pi): <code>docs/examples/device_send_signed.py</code>.
        </p>
        <pre className="mt-2 overflow-x-auto rounded-lg bg-surface-2 p-3 text-xs">python device_send_signed.py --url http://127.0.0.1:8000 --device-id DEVICE_ID --token TOKEN air_temperature_c=21.5</pre>
      </section>
    </div>
  );
}

function Access() {
  const { data, error } = useSecurityAccess();
  const [q, setQ] = useState({ action: "", days: 30 });
  const audit = useSecurityAudit(q);
  if (error) return <p className="text-sm text-danger">{error.message}</p>;
  return (
    <div className="max-w-5xl space-y-10">
      {data && (
        <section>
          <h2 className="text-sm font-medium">Who can do what</h2>
          <p className="mt-1 max-w-3xl text-sm text-ink-2">
            Permissions come from roles; a user has one or more roles (assign them on the Users page).{" "}
            {data.local_mode ? "In local mode the single local user is an administrator." : ""}
          </p>
          <div className="mt-3 overflow-x-auto">
            <table className="text-sm">
              <thead className="text-left text-ink-3">
                <tr className="border-b border-line">
                  <th className="py-1.5 pr-4 font-normal">Permission</th>
                  {data.roles.map((r) => <th key={r.name} className="px-3 py-1.5 text-center font-normal" title={r.description}>{r.name}<span className="block text-[11px]">{r.users} user{r.users === 1 ? "" : "s"}</span></th>)}
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {Object.entries(data.permissions).map(([code, desc]) => (
                  <tr key={code}>
                    <td className="py-1.5 pr-4">{desc}<span className="block text-[11px] text-ink-3"><code>{code}</code></span></td>
                    {data.roles.map((r) => <td key={r.name} className="px-3 py-1.5 text-center">{r.permissions.includes(code) ? <span aria-label="yes" className="text-accent">✓</span> : <span aria-label="no" className="text-ink-3">–</span>}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      <section>
        <h2 className="text-sm font-medium">Audit log</h2>
        <div className="mt-2 flex flex-wrap items-end gap-3">
          <label className="text-xs text-ink-3">Action
            <select value={q.action} onChange={(e) => setQ({ ...q, action: e.target.value })} className="mt-1 block rounded-lg border border-line bg-surface px-2 py-1.5 text-sm text-ink">
              <option value="">All</option>
              {Object.keys(audit.data?.actions ?? {}).map((a) => a.split(".")[0]).filter((v, i, arr) => arr.indexOf(v) === i).sort()
                .map((g) => <option key={g} value={`${g}.`}>{g}</option>)}
            </select>
          </label>
          <label className="text-xs text-ink-3">Period
            <select value={q.days} onChange={(e) => setQ({ ...q, days: Number(e.target.value) })} className="mt-1 block rounded-lg border border-line bg-surface px-2 py-1.5 text-sm text-ink">
              {[[1, "Last day"], [7, "Last week"], [30, "Last 30 days"], [365, "Last year"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
          {audit.data && <span className="pb-2 text-xs text-ink-3">{audit.data.total} entr{audit.data.total === 1 ? "y" : "ies"}{audit.data.total > audit.data.rows.length ? `, latest ${audit.data.rows.length} shown` : ""}</span>}
        </div>
        {audit.error && <p className="mt-2 text-sm text-danger">{audit.error.message}</p>}
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-ink-3">
              <tr className="border-b border-line">
                <th className="py-1.5 pr-3 font-normal">When</th>
                <th className="py-1.5 pr-3 font-normal">Who</th>
                <th className="py-1.5 pr-3 font-normal">Action</th>
                <th className="py-1.5 pr-3 font-normal">On</th>
                <th className="py-1.5 pr-3 font-normal">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {(audit.data?.rows ?? []).map((r) => (
                <tr key={r.id} className="align-top">
                  <td className="whitespace-nowrap py-1.5 pr-3 tabular-nums">{when(r.at)}</td>
                  <td className="py-1.5 pr-3">{r.actor ?? "–"}</td>
                  <td className="py-1.5 pr-3"><code className="text-xs">{r.action}</code></td>
                  <td className="py-1.5 pr-3 text-ink-2">{r.entity_type}{r.entity_id ? <code className="ml-1 text-[11px] text-ink-3">{r.entity_id.slice(0, 8)}</code> : null}</td>
                  <td className="max-w-[22rem] truncate py-1.5 pr-3 text-xs text-ink-3" title={JSON.stringify(r.details)}>
                    {Object.entries(r.details).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join(" · ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

function Encryption() {
  const { data } = useSecurityOverview();
  const tls = data?.checks.find((c) => c.id === "tls");
  const rest = data?.checks.find((c) => c.id === "at_rest");
  return (
    <div className="max-w-3xl space-y-8">
      <section>
        <h2 className="text-sm font-medium">In transit: HTTPS</h2>
        {tls && <div className="mt-2 flex gap-3 rounded-xl border border-line bg-surface p-4"><Mark s={tls.status} /><div><p className="text-sm font-medium">{tls.title}</p><p className="mt-0.5 text-sm text-ink-2">{tls.detail}</p></div></div>}
        <p className="mt-3 text-sm text-ink-2">
          On your own laptop, traffic never leaves the computer and HTTPS adds nothing. Turn it on before devices or other people connect over a network,
          so passwords, login tokens and readings cannot be read on the way. In PowerShell, in the project folder:
        </p>
        <pre className="mt-2 overflow-x-auto rounded-lg bg-surface-2 p-3 text-xs leading-5">{`uv run smartagri-api --make-cert
uv run smartagri-api --https --host 0.0.0.0`}</pre>
        <p className="mt-2 text-sm text-ink-2">
          The first command creates a self-signed certificate for this computer's names and network addresses, valid for a year, and prints its SHA-256
          fingerprint. Browsers show a warning once because no authority signed it; check the fingerprint, then continue. Devices should trust that file
          only (the example script's <code>--cafile</code>). Windows may ask whether to allow the app through the firewall when you use <code>--host 0.0.0.0</code>.
        </p>
      </section>
      <section>
        <h2 className="text-sm font-medium">At rest: stored files</h2>
        {rest && <div className="mt-2 flex gap-3 rounded-xl border border-line bg-surface p-4"><Mark s={rest.status} /><div><p className="text-sm font-medium">{rest.title}</p><p className="mt-0.5 text-sm text-ink-2">{rest.detail}</p><p className="mt-1 text-sm">{rest.fix}</p></div></div>}
        <p className="mt-3 text-sm text-ink-2">
          Passwords are never stored: only scrypt hashes (N = 2^17, r = 8, p = 1, as the OWASP Password Storage Cheat Sheet recommends for scrypt). Device tokens
          are stored as SHA-256 hashes. Everything else — readings, datasets, photos, satellite scenes, results — is stored as ordinary files.
        </p>
      </section>
    </div>
  );
}

const STUDY_ALGS = ["aura", "mct", "edge_ward", "least_loaded", "min_min", "cloud_only"];
const STUDY_STRESS = ["normal", "monsoon_burst", "heat_wave", "cloud_disconnection", "fog_failure", "none"];
const CLASSES = ["irrigation_decision", "soil_moisture_analysis", "leaf_disease_detection", "sensor_aggregation", "yield_prediction"];
const DEFAULT_SENS: Record<string, string> = {
  irrigation_decision: "internal", soil_moisture_analysis: "internal", leaf_disease_detection: "private", sensor_aggregation: "open", yield_prediction: "private",
};
const OWNERS: [string, string][] = [["edge", "The task's own farm edge"], ["neighbour_edge", "Other farms' edge devices"], ["fog", "Cooperative fog servers"], ["cloud", "Cloud provider"]];

function Scheduling() {
  const a = useAnalysis("simulation:security_study");
  const [stress, setStress] = useState("normal");
  const [algs, setAlgs] = useState(["aura", "mct", "edge_ward"]);
  const [n, setN] = useState({ farms: 4, intensity: 20, duration_s: 900, replications: 10, base_seed: 1, edge_aes: 30 });
  const [trust, setTrust] = useState<Record<string, string>>({ edge: "farm", neighbour_edge: "cooperative", fog: "cooperative", cloud: "public" });
  const [sens, setSens] = useState<Record<string, string>>(DEFAULT_SENS);
  const set = <K extends keyof typeof n>(k: K) => (v: number) => setN((x) => ({ ...x, [k]: v }));
  const toggle = (k: string) => setAlgs((x) => (x.includes(k) ? x.filter((y) => y !== k) : x.length >= 4 ? x : STUDY_ALGS.filter((s) => s === k || x.includes(s))));
  const runs = n.replications * algs.length * 4;
  return (
    <div className="grid gap-10 lg:grid-cols-[22rem_1fr]">
      <aside>
        <form noValidate className="space-y-5 rounded-xl border border-line bg-surface p-5" onSubmit={(e) => {
          e.preventDefault();
          a.run({ stress, algorithms: algs, farms: n.farms, intensity: n.intensity, duration_s: n.duration_s, replications: n.replications, base_seed: n.base_seed,
            security: { trust, sensitivity: sens, aes_mbps: { edge: n.edge_aes } } });
        }}>
          <h2 className="font-semibold">Security-aware scheduling</h2>
          <p className="text-xs text-ink-2">Simulates what keeping sensitive farm data on trusted nodes costs in deadlines. Each scheduler runs unaware, with encryption in transit, on trusted nodes only, and trusted-first with a deadline fallback, on the same workloads.</p>
          <SelectField label="Scenario" value={stress} onChange={setStress} options={STUDY_STRESS.map((s): [string, string] => [s, optionLabel(s)])} />
          <fieldset>
            <legend className="text-xs text-ink-3">Schedulers (up to 4)</legend>
            <div className="mt-2 grid grid-cols-2 gap-1.5">
              {STUDY_ALGS.map((k) => (
                <label key={k} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={algs.includes(k)} onChange={() => toggle(k)} disabled={!algs.includes(k) && algs.length >= 4} />{optionLabel(k)}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="grid grid-cols-2 gap-3">
            <NumField label="Workloads (seeds)" value={n.replications} min={2} max={50} onChange={set("replications")} hint={n.replications < 8 ? "fewer than 8: no difference can be significant" : undefined} />
            <NumField label="Duration (s)" value={n.duration_s} min={60} max={86400} onChange={set("duration_s")} />
            <NumField label="Load intensity" value={n.intensity} min={1} max={200} onChange={set("intensity")} />
            <NumField label="Farms" value={n.farms} min={1} max={200} onChange={set("farms")} />
          </div>
          <details className="text-sm">
            <summary className="cursor-pointer text-xs text-ink-3">Trust and sensitivity (assumptions)</summary>
            <div className="mt-3 space-y-3">
              {OWNERS.map(([k, l]) => <SelectField key={k} label={l} value={trust[k]} onChange={(v) => setTrust({ ...trust, [k]: v })} options={[["farm", "Farm (fully trusted)"], ["cooperative", "Cooperative"], ["public", "Public"]]} />)}
              {CLASSES.map((c) => <SelectField key={c} label={optionLabel(c)} value={sens[c]} onChange={(v) => setSens({ ...sens, [c]: v })} options={[["open", "Open: any node"], ["internal", "Internal: cooperative or better"], ["private", "Private: own farm only"]]} />)}
              <NumField label="Edge AES-256 speed (MB/s)" value={n.edge_aes} min={0.1} step="any" onChange={set("edge_aes")} hint="30 = Raspberry Pi 4 (OpenSSL benchmark)" />
            </div>
          </details>
          {a.start.error && <p className="text-sm text-danger">{a.start.error.message}</p>}
          <Button type="submit" variant="primary" className="w-full" disabled={algs.length === 0 || a.start.isPending || a.active}>{a.active ? "Simulating…" : `Run ${runs} simulations`}</Button>
          <p className="text-[11px] text-ink-3">About 1–2 seconds per simulation of 15 minutes on a laptop.</p>
        </form>
      </aside>
      <section className="min-w-0">
        <RunPicker a={a} label="Study" />
        <RunStatus a={a} empty={<><h2 className="font-semibold">No study yet</h2><p className="mt-1 max-w-xl text-sm text-ink-2">Sensitive data (field photos, yield) should stay on nodes the farm trusts, but its own edge device is slow. This study measures how many deadlines each way of handling that costs, and how much data each exposes.</p></>} />
        {a.result ? <SecurityStudyView result={a.result as SecurityStudyResult} /> : null}
      </section>
    </div>
  );
}

export default function SecurityPage() {
  const [search, setSearch] = useSearchParams();
  const t = search.get("tab");
  const tab: Tab = t === "devices" || t === "access" || t === "encryption" || t === "scheduling" ? t : "overview";
  return (
    <div>
      <PageHeader title="Security & privacy" lead="Checks of how this installation is set up and served, device identities and signed readings, who can do what, the audit log, and encryption." />
      <TabBar tabs={[["overview", "Overview"], ["devices", "Devices"], ["access", "Access and audit"], ["encryption", "Encryption"], ["scheduling", "Security-aware scheduling"]]} value={tab}
        onChange={(k) => setSearch(k === "overview" ? {} : { tab: k })} />
      {tab === "overview" && <Overview />}
      {tab === "devices" && <Devices />}
      {tab === "access" && <Access />}
      {tab === "encryption" && <Encryption />}
      {tab === "scheduling" && <Scheduling />}
    </div>
  );
}
