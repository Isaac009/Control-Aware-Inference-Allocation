# B3 · Can waiting now prevent contention later?

**14 December 2026 · development protocol fixed before acquisition**  
[B2 motivation](../b2/README.md) · [Service estimates](../b2/profiles.json) · [Wait policy](../../b3/plan.py) · [Executor](../../b3/fleet.py)

## Question and scope

Can an online scheduler reduce lost updates on a shared GPU by anticipating the next batch while preserving task completions? B2's median offline feasibility used future information. Here we test a causal rule on live closed-loop trajectories. No training, tuning on these outcomes, labels or access to held-out trials or the separate Task 6 experiment. We make no claim of priority over prior scheduling methods.

## Acquisition

* Freeze π0.5 LIBERO, tuned JAX kernels, EGL and GPU 7 as in B2. Keep independent 20 Hz simulations. A client requests every five ticks, expires strictly at 250 ms, latches at the first tick strictly after receipt, then can use a buffer through the next five commands. Empty buffers use zero relative motion with the previous gripper signal. Stop on native task success or after 48 request windows plus the initial five ticks.
* Use six clients and four new blocks 9–12. For client i from 0 to 5 use development task (i + block) mod 4 and start 10 + 2 × block + floor(i / 4), giving starts 28–35. Share the block's warmed width-six initial chunk, reset states and noise keys within a repeat. Keys use (5151, 100 + block, i, window), including window zero. Run each block with even offsets i × 250/6 ms rounded down to ns, then two equal groups offset by 50 ms.
* Repeat 1 visits increasing blocks. Rotate [fixed, calendar, proactive] left by (block − 9 + phase index) mod 3 with spread first, index 0. Repeat 2 reverses the entire sequence in a fresh process on the same device. Each repeat has 24 trials. Preserve failures, early stops, overruns and all traces. Flag invalid, incomplete or mismatched trials and block promotion on missing pairs. Record any infrastructure retries separately. The four blocks are the units for sensitivity. Repeated starts, clients, windows and phase variants are dependent.
* B2 found camera and tuned inference variability across processes. Check paired starts, first states, keys, rendered inputs, batches, commands and native outcomes. Report within-repeat and across-repeat comparisons separately. Matching an input does not randomize width or batch neighbors. Controller changes alter future observations and termination.

## Intervention

All arms use the B2 updated p95 service curve and common 0.5 ms planning and 2 ms return allowances. Keep B0's visible maximum-cardinality, minimum-service, earliest-deadline planner with batch sizes 1–6. Execute only the first selected batch and replan after it. The inbox interrupts any wait on arrival or drain. Charge the elapsed time and log every evaluation, including those that choose to wait. Use the actual receipt to determine loss.

1. **Fixed** uses B0's wait of at most 5 ms subject to slack.
2. **Calendar** uses the existing B0 calendar under the same updated profile. It may extend to scheduled releases within 50 ms of the oldest pending capture plus 15 ms enqueue allowance. It can consider clients that already finished.
3. **Proactive** keeps the fixed floor. For each nonpending client with no observed drain, predict at most one unseen, in-horizon release with expected enqueue strictly after now and before the oldest pending expiry. Use the same 15 ms allowance. For each prefix of predicted arrivals consider serving that prefix and all currently pending requests together as soon as possible. Require a strict fit by the earliest deadline. In a projected second batch, consider all feasible suffixes up to each possible last release among those remaining. This covers the easiest subset at each size and last release because deadlines follow release order. Charge both allowances per projected batch. Prefer the most on-time requests, least summed service, most minimum slack, then earliest first launch. With no feasible joint first batch use the fixed rule. Forecasts can extend a wait only. Never grant unseen requests. Update the decision on every wake. Differences from calendar include horizon, drain and end awareness, and objective. This tests the combined rule.

## Decision rule

Use **losses per issued request**, counting a missing chunk (denial including supersession) or a served reply received at or after expiry once. Pool numerators and denominators. Report percentage-point reductions as comparator minus proactive. The following thresholds are development choices without a deployment SLA.

Advance proactive scheduling as a timing candidate only if all conditions hold against **each** baseline.

* Pooled reduction at least **0.5 percentage points**, strictly positive in each independent process and at least three of four blocks, and positive on deleting any one block. Pool both patterns within each block. Report both phase strata, including losses that increase.
* Pooled rate of runs of two or more consecutive losses per issued request no higher. Count each maximal run once within client and trial, including right-censored runs. Late replies at most **1%** of proactive issued requests.
* At least as many pooled native successes by the common reservation cutoff. A task-rate advantage also requires strictly more than each baseline in each repeat and a positive pooled difference after deleting any one block.
* Complete paired evidence and intact queue, causal visibility, controller, timing and provenance audits.

Otherwise retain fixed as the B2 reference and close this candidate for promotion. Failure to meet these criteria does not rule out other scheduling policies. No request-level significance tests. Report all cells and paired changes on jointly issued robot-window indices and complete windows before the earliest first client exit across the three arms. Use actual final step end for each exit. These subsets can depend on scheduling.

## Accounting

Charge each cell from its common start through the largest offset plus 49 × 250 ms, including idle tails and failures. Count native successes whose final step ends by that cutoff. Sum successes divided by sum of reserved GPU-hours. Report terminal outcomes outside the cutoff, command, service and reply makespan, actual drain, spillover and rates charging spill and one warmed initial batch per trial separately. Loading, compilation, reset and shared initial action preparation are outside the primary clock. This finite-cohort rate does not estimate steady-state capacity.

Report unissued slots, consecutive starvation, right-censoring, fallback and control overruns, service overruns by batch width, evaluation cost including waits and rechecks, and end-to-end planning delay. Inspect actual same-window versus buffered use, changes at matched observations with common keys and outcome flips across processes. Interpret timing, usable feedback and task performance together.
