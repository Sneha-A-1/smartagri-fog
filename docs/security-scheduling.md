# Security-aware scheduling (Phase 7e, part 2)

Status: **implemented as a simulation study**. The scheduling policies, the encryption cost model and the
statistics run for real; the farm network, the workload, the trust levels and the task sensitivities are
**modelling assumptions** (results are labelled *Synthetic data*). Only the fog and cloud AES-256-GCM speed is
measured on the computer that runs the study; the edge speed comes from a published benchmark (below).

Open it from **Platform → Security & privacy → Security-aware scheduling**, or run the plugin
`simulation:security_study` from the command line.

## The question

Moving sensitive farm data to the cloud is fast but hands it to a party the farm trusts least. Keeping it on
the farm is private but slower. The study measures that trade-off for each scheduler: how many deadlines are
lost, and how much sensitive data ends up on less-trusted machines, under four ways of handling security.

## Model

**Trust is relative to the farm that owns the task.**

| Node | Trust for the owning farm |
|---|---|
| The farm's own edge device | farm (3) |
| A neighbouring farm's edge device | cooperative (2) |
| Fog node | cooperative (2) |
| Cloud | public (1) |

**Each task class has a sensitivity**, which is the trust it requires. These are editable defaults:

| Task class | Sensitivity |
|---|---|
| sensor aggregation | open (1) |
| irrigation decision, soil moisture analysis | internal (2) |
| leaf disease detection (photos of the farm), yield prediction (farm economics) | private (3) |

**Two kinds of exposure are counted** (as a share of tasks whose class is internal or private):

- *In processing*: the task ran on a node less trusted than it requires. Encryption in transit cannot prevent
  this, because that node must decrypt the data to process it.
- *In transit*: the data crossed a link less trusted than it requires without encryption. A link is as trusted as
  the less trusted of its two ends.

**Encryption cost.** AES-256-GCM (NIST SP 800-38D). The time added to a transfer is bytes ÷ the sender's AES speed
plus bytes ÷ the receiver's AES speed, for the input and again for the result.

- Edge: 30 MB/s, the AES-256 figure for a Raspberry Pi 4 in OpenSSL's own benchmark
  ([openssl/openssl#11377](https://github.com/openssl/openssl/issues/11377)).
- Fog and cloud: measured on the computer running the study with the `cryptography` library (about
  5,700–8,100 MB/s on the development machine; the value used is stored with every result).
- Key exchange and TLS handshakes are not modelled.

**Four modes**, applied on top of any scheduler:

| Mode | What it does |
|---|---|
| Unaware | The scheduler as it is; data travels in clear. The reference for the statistics. |
| Encrypt in transit | Same placement; sensitive data is encrypted on every less-trusted link. |
| Trusted nodes only (+ encryption) | The scheduler may only choose nodes trusted enough for the task. A task with no such node fails. |
| Trusted first, deadline fallback (+ encryption) | Ask the scheduler once. Keep its choice if it is trusted; otherwise take the fastest trusted node; only if no trusted node can meet the deadline, take the fastest untrusted node that can. |

Batch windows (Min-Min, Max-Min, metaheuristics and AURA's strategic tier) see only trusted nodes in the last two
modes; the deadline fallback applies to online decisions. The adaptive mode records each decision (trusted, other
trusted, untrusted for the deadline, trusted but late) so the fallback rate is visible.

This model follows the trust-level approach of the security-aware fog scheduling literature, for example
Ben Daoud et al. (TACRM, *Human-centric Computing and Information Sciences*, 2019,
doi:10.1186/s13673-019-0188-3) and Patwary et al. (*Electronics* 10, 1171, 2021), simplified to three levels.

## Results

Ten frozen workloads (seeds 1–10), 15 minutes each, intensity 20, 4 farms; every mode of every scheduler runs on
the same ten workloads. Statistics: mean ± half-width of the 95% interval; paired Wilcoxon signed-rank test against
the unaware mode of the same scheduler, Holm-corrected. "Private on time" is the deadline rate of private tasks;
"exposure" is exposure in processing; "energy" is dynamic energy in joules (mean per workload).

### Normal season (4,208–4,554 tasks per workload)

| Scheduler | Mode | Deadlines met | Private on time | Exposure | Sent in clear | Encryption / task | Energy |
|---|---|---|---|---|---|---|---|
| AURA | unaware | 100.00 ± 0.00% | 100.00% | 5.53% | 32.29% | – | 9,113 J |
| AURA | encrypt | 100.00 ± 0.00% (ns) | 100.00% | 5.56% (ns) | 0% | 3.98 ms | 9,113 J |
| AURA | trusted only | 95.20 ± 1.40% (worse, p = 0.006) | 65.48% | 0% (better) | 0% | 0.08 ms | 14,463 J |
| AURA | trusted first | 99.95 ± 0.03% (worse, p = 0.016) | 99.52% | 3.00% (better, p = 0.006) | 0% | 2.40 ms | 12,873 J |
| MCT | unaware | 100.00 ± 0.00% | 100.00% | 7.45% | 14.55% | – | 7,755 J |
| MCT | encrypt | 100.00 ± 0.00% (ns) | 100.00% | 7.45% (ns) | 0% | 7.59 ms | 7,754 J |
| MCT | trusted only | 97.87 ± 0.71% (worse, p = 0.006) | 67.04% | 0% (better) | 0% | – | 14,641 J |
| MCT | trusted first | 99.96 ± 0.04% (ns, p = 0.125) | 99.40% | 2.49% (better, p = 0.006) | 0% | 17.16 ms | 13,292 J |
| Edge-ward | unaware | 100.00 ± 0.00% | 100.00% | 48.14% | 48.14% | – | 10,025 J |
| Edge-ward | encrypt | 100.00 ± 0.00% (ns) | 100.00% | 48.13% (ns) | 0% | 1.78 ms | 10,023 J |
| Edge-ward | trusted only | 97.87 ± 0.71% (worse, p = 0.006) | 67.04% | 0% (better) | 0% | – | 15,487 J |
| Edge-ward | trusted first | 99.96 ± 0.04% (ns, p = 0.125) | 99.40% | 2.49% (better, p = 0.006) | 0% | 0.89 ms | 13,997 J |

AURA's adaptive decisions: 67.6% its own choice was trusted, 28.6% another trusted node, 3.0% untrusted to meet the
deadline, 0.7% trusted but late.

### Monsoon burst (6,636–7,054 tasks per workload)

| Scheduler | Mode | Deadlines met | Private on time | Exposure | Energy |
|---|---|---|---|---|---|
| AURA | unaware | 99.99 ± 0.01% | 99.83% | 12.48% | 13,632 J |
| AURA | trusted only | 93.16 ± 0.91% (worse) | 30.49% | 0% (better) | 19,204 J |
| AURA | trusted first | 99.93 ± 0.03% (worse, p = 0.008) | 99.08% | 3.91% (better) | 15,665 J |
| MCT | unaware | 100.00 ± 0.00% | 100.00% | 7.05% | 10,694 J |
| MCT | trusted only | 95.62 ± 0.49% (worse) | 31.40% | 0% (better) | 19,319 J |
| MCT | trusted first | 99.92 ± 0.04% (worse) | 98.72% | 3.45% (better) | 16,278 J |
| Edge-ward | unaware | 100.00 ± 0.00% | 100.00% | 58.08% | 11,658 J |
| Edge-ward | trusted only | 95.62 ± 0.49% (worse) | 31.40% | 0% (better) | 20,169 J |
| Edge-ward | trusted first | 99.92 ± 0.04% (worse) | 98.72% | 3.44% (better) | 16,864 J |

"Worse"/"better" without a p-value means p = 0.006, the smallest a paired test on ten workloads can give after
correction. Encryption in transit again left deadlines unchanged for every scheduler. AURA's adaptive decisions
under the burst: 51.0% own choice trusted, 44.3% another trusted node, 3.9% untrusted for the deadline.

### Slow edge encryption (sensitivity check)

The same normal-season workloads with the edge AES speed cut tenfold to 3 MB/s (modes unaware, encrypt and trusted
first). Deadlines were still unaffected by encryption in transit (100.00% for all three schedulers, not
significant). Encryption time per encrypted task rose to 18–76 ms in the encrypt mode and up to 171 ms (MCT) in the
adaptive mode, still well inside the tightest deadline among sensitive tasks (2 s for irrigation decisions). Exposure and deadline results of the adaptive mode matched
the 30 MB/s run.

### What the results say

1. **Encryption in transit is close to free here**: no scheduler lost a deadline, even with edge encryption ten times
   slower than a Raspberry Pi 4. But it leaves exposure in processing unchanged (5.5% for AURA, 48% for edge-ward),
   because the untrusted node still decrypts the data to process it.
2. **Trusted nodes only removes exposure but costs a third of private tasks** (two thirds during the monsoon burst):
   farm edges are too slow for yield prediction and many leaf-disease photos within their deadlines.
3. **Trusted first with a deadline fallback keeps almost all of the deadlines** (99.92–99.96% overall, 98.7–99.5% of
   private tasks) and cuts exposure to 2.5–3.9%, significantly lower for every scheduler in both scenarios. The
   deadline loss is statistically significant in the burst and for AURA in the normal season, but under 0.1 points.
4. **Energy rises by 41–89%** in the trusted-only and trusted-first modes. Cause, checked in the per-node results:
   the heavy private tasks move from the cloud (0.167 mJ per million instructions in the device presets) to farm edge
   devices (0.925 mJ per million instructions). Privacy is paid for in energy, not in deadlines.
5. **AURA's online tier is not the most privacy-friendly on its own** in the burst (12.5% exposure against MCT's
   7.1%), because it offloads more to the cloud to protect deadlines; with the adaptive mode its exposure falls to
   3.9%. AURA has no security objective of its own; this study adds one as a wrapper around any scheduler.

One small effect to note: in the monsoon burst, encrypting edge-ward's transfers raised its exposure from 58.08% to
58.17% (significant), because the extra milliseconds changed a few later placements.

## Reproduce

In PowerShell, from `D:\dev\smartagri-fog`:

```powershell
'{"stress":"normal","duration_s":900,"replications":10,"algorithms":["aura","mct","edge_ward"]}' | Set-Content study.json
uv run smartagri plugins run simulation:security_study --params study.json --out out_security
```

Use `"stress":"monsoon_burst"` for the burst, and add `"security":{"aes_mbps":{"edge":3.0}}` for the slow-edge check.
Each run takes two to five minutes. The fog and cloud AES speed is re-measured on your computer, so encryption times
will differ slightly; the deadline, exposure and energy results do not depend on it at these sizes.

The results above are saved in `docs/data/security-scheduling-normal.json`,
`docs/data/security-scheduling-monsoon.json` and `docs/data/security-scheduling-slow-edge-aes.json`.

## Tests

`packages/core/tests/test_security_scheduling.py` checks that:

- the unaware mode gives exactly the same result as the plain simulator;
- trust is relative to the task's farm (a neighbour's edge is cooperative, not farm);
- each mode keeps its promise (nothing sent in clear when encrypting; no task on a less-trusted node in the strict
  mode; in the adaptive mode every task on a less-trusted node is one recorded as a deadline fallback);
- the encryption time follows the formula above;
- the adaptive mode asks the base scheduler exactly once per task (so AURA's internal state is not disturbed);
- the same seed gives identical results, and invalid parameters are refused.

## Limits

- Trust levels and sensitivities are assumptions, not measurements of real farms. Change them in the form or in
  the `security` parameter to test other assumptions.
- The edge AES speed is a published figure for one device, not a measurement on the farm's hardware.
- Only confidentiality is modelled. Integrity of readings (HMAC signatures) and access control are implemented in the
  platform itself (see [security.md](security.md)) but are not part of this simulation; attacks, key management and
  TLS handshakes are not modelled.
- Results come from the simulator's synthetic workloads; they show how the policies compare under identical
  conditions, not how a particular farm network would perform.
