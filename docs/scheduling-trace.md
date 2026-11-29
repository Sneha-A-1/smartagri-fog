# Scheduling decisions and resource timelines (Phase 7c)

Status: **implemented** (the trace and charts), on **simulated** data (the simulator and a synthetic workload).

The performance evaluation page tells you *how well* each scheduler did. The **Scheduling** and **Resources**
pages show *why*: what each scheduler saw when it placed a task, which node it chose, and what happened next.

## What it does

The plugin `simulation:decision_trace` runs up to four schedulers on the **same generated workload** (same
scenario, topology and seed) with a recorder attached to the simulator. For an evenly spread sample of tasks
(every k-th task by id, the same tasks for every scheduler, 200 by default) it records:

- **every placement attempt**: time, mode (online, or batch window for Min-Min, Max-Min and the metaheuristics),
  the node chosen, and the rule the scheduler used;
- **the candidate table**: what the scheduler weighed. AURA reports its own Tier-1 scores (decision value,
  success probability, estimated finish, energy and cost penalties). Other policies get a generic table built
  from the simulator's shared view: estimated delivery, committed backlog, free cores and path latency. At most
  8 rows are kept, plus the chosen node;
- **the outcome**: completed, missed or dropped; the node it ran on; response time; whether the deadline and
  freshness bound were met; replicas.

For **all** tasks (not only the sample) it also records when each node was busy, queued, down or drawing power,
how much data crossed each link, and the start and end of every task run, for the Gantt view.

**Tracing does not change the simulation.** The recorder only reads state. A test runs AURA, MCT, Min-Min and
edge-ward (with failures and a cloud disconnection) with and without the recorder and checks that every metric
is identical (`packages/core/tests/test_trace.py`).

## The pages

- **Scheduling** (`/scheduling`): the form, a summary per scheduler, a comparison of the first two schedulers on
  the same tasks (met by both, only one, neither), a decision explorer (filter by class, outcome or "outcome
  differs"; click a task to see each scheduler's candidate table and outcome) and a task timeline per node,
  one thin lane per busy core.
- **Resources** (`/resources`): per-node utilisation and queue heatmaps over time, power draw per layer, and a
  link heatmap with the busiest links. Scenario events (outage, disconnection, surge) are shaded.

Both pages open any finished trace job; reports (PDF, LaTeX, Excel) work as for other jobs.

## Measures in the summary

| Measure | Meaning |
|---|---|
| Chose earliest estimate | Share of traced online decisions where the chosen node had the earliest estimated delivery in the candidate table. MCT is 100% by construction (tested). |
| Estimated late when decided | Share where the chosen node's *estimated* delivery was already after the task's effective deadline (the earlier of its deadline and the moment its data goes stale). |
| Median estimate error | Estimated minus actual response time, for tasks that ran once on the node where they were placed. Positive means the estimate was pessimistic. |
| Deadline met | Share of traced tasks that met their deadline. |

**Read the estimate columns with care.** Policies without their own estimate are judged with the simulator's
shared estimate (`estimate_finish`), which spreads all committed work, including tasks already running, over
every core. When cores are idle it overstates the wait. This is the same estimate MCT uses to rank nodes, so it is
left unchanged (changing it would change the MCT baseline behind earlier results); the error column is there so
the reader can see how far off it is.

## Demo result (single run, not statistics)

Cloud disconnection scenario, 4 farms, 2 fog nodes, intensity 60, 1200 s, seed 1; AURA, MCT and edge-ward;
17,476 tasks, 199 traced per scheduler. One run per scheduler, so this shows behaviour, not a significant
difference; use the performance evaluation or a sweep for statistics.

| Scheduler | Deadlines met (all tasks) | Chose earliest estimate | Estimated late when decided | Median estimate error |
|---|---|---|---|---|
| AURA | 96.5% | 56% of 174 online | 10% | +1.4 s |
| MCT | 71.4% | 100% of 199 | 45% | +1.7 s |
| Edge-ward | 97.4% | 62% of 200 | 63% | +13.0 s |

On the same 199 traced tasks, AURA and MCT both met 142 deadlines; 50 were met only by AURA, 4 only by MCT and
3 by neither. In 46 of the 54 tasks where they differed, AURA ran the task on a fog node and met the deadline,
while MCT ran it on a farm's edge node, which looked quickest by its estimate, and missed. AURA chose a node other than the earliest estimate in 44% of its online decisions, accepting
a mean of 4.8 s later estimated delivery for a better decision value.

Edge-ward's "estimated late" share is high only because the shared estimate is badly pessimistic for its choices
(+13 s median); it actually met 97.4% of deadlines. That is a limitation of the estimate, not of edge-ward.

## Run it

Web: **Scheduling** → pick a scenario and up to four schedulers → **Run and trace**. Then open **Resources** with the
same job.

Command line:

```powershell
uv run smartagri plugins run simulation:decision_trace --params docs\data\trace-demo.json --out results\trace
```

`docs/data/trace-demo.json` holds the settings of the demo above; the run takes about 10 seconds and reproduces
the numbers exactly.

## Limits

- One run per scheduler: behaviour, not statistics.
- Candidate tables for batch methods show generic estimates at the window; those methods weigh whole
  assignments, not single tasks.
- The Gantt view draws at most 3000 task runs in its window and says so when it cuts; narrow the window to see
  the rest. Link and node charts keep the 40 busiest links.
- All values come from the simulator with a synthetic workload.
