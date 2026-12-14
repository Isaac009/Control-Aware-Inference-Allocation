# B4 · Service speed, dispatch lookahead and long interruptions

**14 December 2026 · fixed before B4 acquisition**  
[B3 decision](../b3/README.md) · [Randomized order](ORDER.json) · [Scheduler](../../b4/plan.py) · [Live executor](../../b4/fleet.py)

## Questions

1. Does frozen B3 reduce lost updates versus fixed batching across different service speeds? Does scoring a second batch help versus scoring only the first?
2. Can a causal denial-history rule reduce the number of clients suffering long interruptions without erasing timing gains or task completions?

This is a development experiment on the existing controller. No training, labels, deployment claims, Task 6, confirmation data, external upload or tuning using these results. Keep every started trial and all failures. Record infrastructure exceptions separately. Missing or unverified pairs preclude promotion.

## Design

Keep frozen π0.5 LIBERO, tuned inference, EGL, one shared GPU 7 and six independently paced simulations. Use the B1 worker on blocks 13–18, development task (client + block) mod 4 and start 10 + 2 × block + floor(client / 4). Starts 36–47 apply to the milk, drawer, plate and bottle tasks only. Noise keys are derived from (5151, 100 + block, client, window). Share warmed initial width-six actions across all arms and patterns of each block within process. Check initial fingerprints and actions across processes. Exact cross-process reproduction is not assumed.

Each of four fresh processes shares one block with each other process. Each block occurs twice, with spread offsets floor(client × 250,000,000 / 6) ns and groups of three separated by 50 ms. A cell is one process, block and pattern with four arms. The 24 cells yield 96 trials and 144 client assignments per arm. The six blocks are the sensitivity units. Client trials, cells, repeated processes and requests are dependent. Avoid request-level inference.

Use the frozen Williams design in ORDER.json with seed 2026121404. Shuffle block and arm identities, assign pairs of reversed rows across occurrences of each block and pattern, require all arms to appear first in each process, then randomize block and pattern order. Within each pattern every arm occupies each position three times, and each distinct ordered within-cell predecessor pair occurs three times. Never reorder based on measured speeds.

## Common clock and service measurements

Keep 20 Hz, five initial ticks, 48 request windows and a strict 250 ms receipt deadline. Stop on native terminal success. An update can first be latched at the tick strictly after receipt. A buffered action can be used in the following window. Empty buffers hold the gripper and zero relative motion. Reconstruct every command and record any late polling. Keep B3's event-driven wait loop, full admission search, B1-derived p95 table archived in B2, 0.5 ms planning and 2 ms return allowances. Measure actual time, including all wait evaluations, rechecks and deliveries.

Before each arm, run five consecutive warm calls on the same initial observations and keys of clients 0–2. Retain the model's measured transform, sampling, decode and full durations. Speed for **all four arms in a cell** is the median full duration of the first five calls, before the first trial. No controller uses these measurements. Fast is below 125 ms. Slow is at least 125 ms. This is the service-only budget for two triples per period. It is neither a deadline nor a guarantee. Absolute speed conclusions require at least four cells from at least three blocks in each class. Also compare the 12 lower and upper medians ranked by (median, process, block, phase). Report the same split at 125 ms using all 20 probes as a sensitivity, plus observed width-three service. The later probes and actual service may depend on earlier scheduling. Observed speed is not randomized.

## Rules

* **fixed** uses B3's fixed wait and standard admission.
* **single** uses the identical B3 future release set, 15 ms enqueue allowance, drain and horizon information, fixed floor and first-batch feasibility. Score with the second batch empty, so wait for the largest feasible prefix of upcoming jobs. Replan on each arrival or drain. No grants rely on unseen jobs.
* **proactive** is the original B3 two-batch score and admission, unchanged.
* **guarded** uses the B3 two-batch wait and the same visible optimal batch sizes. Among feasible subsets in these slots, maximize summed prior consecutive server denials for admitted clients. Break ties lexicographically by the earliest deadline, enqueue and ID ranks, and use that order within the slots. On actual denials including supersession increment the client's count. Reset when a chunk is sent, even if it later arrives late. Provisional admissions never reset the count. This history requires no receipt oracle. The guard cannot guarantee a bound.

Log actual first-batch changes, differences in the denial set and visible comparisons to the unmodified planner. Quantify where the two forecast rules differ on the same frontiers. Counterfactual decisions at one observed queue cannot predict future task outcomes.

## Outcomes and decision

Use pooled losses per issued request, separating denials (including supersessions) and served replies at or beyond expiry. Define a run as a maximal chain of consecutive lost requests for one client in one trial. Include and mark right-censored runs. Track runs of at least two per issued request, per-assignment maxima including zero, their nearest-rank p95, denial-only maxima and the number of assignments exceeding four consecutive losses. The **observed ceiling is four** lost requests, equivalent to four update periods. This exploratory tolerance uses B3 fixed's maximum. It is not a safety standard. Also report fallback commands, actual task-specific success, command age, same-input comparisons, control overruns, unissued slots and common robot-window indices across all arms, both overall and with whole windows before every arm's first client exit.

Count native successes by the common cell cutoff at base + last offset + 49 × 250 ms. Charge the full reservation including early finishes and failures. Report spill and rates with spill and one warmed initial call per trial separately. Probes, setup, load, resets and compilation are outside the primary clock. No replenishment or compliance claim.

**Timing evidence.** For each of proactive versus fixed, proactive versus single, single versus fixed and guarded versus fixed, require at least 0.5 percentage points lower pooled loss, strictly lower loss in at least four of six blocks, three of four processes, every single-block omission and each relative speed half. A claim across the 125 ms boundary additionally requires adequate absolute coverage and strictly lower loss in both absolute bins. Otherwise mark inadequate coverage inconclusive. Report differences by phase. A failure of the second-batch contrast precludes crediting that score with an advantage over single.

**Operational screen.** To advance any new candidate require the timing and absolute speed checks versus fixed, no more than 1% late per issued request, no higher consecutive-run rate than fixed, p95 client maximum no higher than fixed, observed maximum at most four, and pooled native successes at least fixed. Require verified timing, pairing and controller audits. No deployment decision is authorized.

**Guard benefit.** Additionally require at least ten actual first-batch recipient changes in at least three blocks and at least three proactive assignments above the four-loss ceiling in at least two blocks to assess guard benefit. With adequate exposure require fewer affected assignments than proactive overall, no increase after each block deletion, no higher p95 client maximum or consecutive-run rate, at most 0.5 percentage points more pooled loss than proactive, and no fewer native successes. Missing exposure means inconclusive benefit, even if the operational screen passes. Report observed ceiling violations regardless. An unguarded single rule satisfying the operational screen takes precedence over proactive unless the second-batch timing and absolute speed checks pass. Where no rule qualifies, retain fixed as a research reference only.

**Task claims.** Require more successes than the comparator in every process, after every block deletion and no task-level decline before claiming higher native throughput. Timing and tail checks alone cannot establish this.

## Model sensitivity

Separately replay every recorded reader-arrival and drain sequence through all four rules using the same service curve per scenario. Retain the B3 admission table. Test B1-derived median and p95 service plus their midpoint, integer nanoseconds rounded down, charging 0.5 ms per dispatch and 2 ms serial return per call. Compare each source rule's modeled and measured loss flags. Service at or below its forecast removes late replies in this model. Exogenous tapes omit feedback, termination changes, IPC cost variation and wake jitter. Use this as a mechanism check only. The live comparison determines the decision.
