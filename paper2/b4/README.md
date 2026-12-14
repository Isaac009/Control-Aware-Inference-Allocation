# Can a shared GPU reduce both missed updates and long outages?

**Paper 2 · B4 development study · 14 December 2026**  
[Frozen protocol](PROTOCOL.md) · [Independent review](REVIEW.md) · [Decision](decision.json) · [Trials](trials.csv) · [Client assignments](assignments.csv) · [Rebuild](REPRODUCE.md)

**No scheduler passed every criterion. Keep fixed batching as the research reference.** The B3 two-batch rule lost the fewest updates, **4.01%** versus **5.85%** for fixed. It beat the simpler one-batch forecast on average, but two clients each lost five consecutive updates. The study ceiling was four.

Adding denial priority reduced the longest observed run to three. That rule lost more updates than fixed in groups whose initial probe took at least 125 ms. Only two unguarded B3 assignments exceeded four losses, below the three required to judge whether the guard helped. **Guard benefit remains inconclusive.** No method established higher native throughput. Hold training and deployment.

![Loss rates by measured speed and longest outages across four scheduling rules](comparison.svg)

## 1. Motivation

[B3](../b3/README.md) reduced aggregate losses while one client lost eight updates in a row. Service times also changed between processes. B4 asks whether looking one batch further ahead helps at different measured speeds and whether repeated denial can be avoided without giving up that gain.

## 2. What the scheduler can change

Every rule uses the same frozen p95 service curve, maximum-cardinality admission and strict deadline. It executes the first chosen batch and then replans. Messages from the clients can interrupt a wait.

| Rule | Choice at the server |
|---|---|
| Fixed | Wait up to 5 ms when slack permits. |
| Single batch | Use B3's periodic forecasts, observed exits, enqueue allowance and horizon. Choose the largest feasible prefix of future arrivals for one joint batch. |
| Two batches (B3, `proactive`) | Also score the best projected second batch before deciding whether to wait. |
| Guarded | Keep the two-batch wait and admission slots. Among equally sized feasible subsets, favor clients with the greatest sum of preceding consecutive server denials. |

The guard increments a client's counter after denial or supersession and clears it when the server sends a chunk. The server cannot know at send time that the client will receive it late. A run of lost updates includes both denials and late replies. The guard has no hard outage guarantee. [Scheduling code](../../b4/plan.py)

## 3. Design and evidence

We froze the [rules and thresholds](PROTOCOL.md) and [randomized order](ORDER.json) before recording any B4 trials. Each of six fresh blocks appeared in two of four processes. Within each block and arrival pattern, the arm order reversed on the second appearance. Positions and immediate predecessors balanced across the experiment. The four rules shared initial actions and noise keys within each block and process.

Before each four-arm group, five warmed calls with the same three initial client inputs measured speed. Their median classified the group. The 125 ms reference is half a request period, the service time available per call if the server runs two triples per cycle before other costs. We also split the 24 groups into equal halves by rank. Speed itself was observational.

The [main analysis](../../b4/decision.py) agreed with a [standalone checker](referee.py) on the criteria, 49 aggregate and trial comparisons, and three modeled service conditions. It reconciled **96 live trials, 15,666 issued updates and 8,959 scheduling evaluations**. All 576 client assignments were retained. The first launcher exited with status 143 after all 24 files and completion lines were written. The independent check verified every trial including the last one. Processes 2–4 ran separately in the frozen order. The shutdown cause is unknown. [Acquisition record](REPRODUCE.md#recording-inventory-and-exception)

## 4. Environment

Six independently paced simulated clients shared one NVIDIA RTX PRO 6000 Blackwell Server Edition, GPU 7, for frozen π0.5 LIBERO inference with tuned kernels and EGL rendering. Each client executed at 20 Hz and requested an update every five commands. A chunk had to arrive strictly before 250 ms. An empty action buffer resulted in zero relative motion and the previous gripper signal.

We used development starts 36–47 on milk, drawer, plate and bottle tasks, giving 36 distinct task and start pairs. Evenly spaced requests and two groups of three separated by 50 ms each ran in both appearances. The 144 assignments per rule are repeated observations across **six blocks**. No request-level significance tests were used. The separate Task 6 study, confirmation data and weights were untouched.

## 5. Results

### Timing and repeated losses

| Measure | Fixed | Single batch | Two batches | Guarded |
|---|---:|---:|---:|---:|
| Lost / issued | 235 / 4,019 | 347 / 3,974 | 153 / 3,814 | 189 / 3,859 |
| **Loss rate** | **5.85%** | **8.73%** | **4.01%** | **4.90%** |
| Denials / late replies | 222 / 13 | 336 / 11 | 138 / 15 | 172 / 17 |
| Runs of at least two losses | 39 | 79 | 19 | 10 |
| Runs ending without a recovery observed | 2 | 0 | 0 | 1 |
| Assignments with more than four successive losses | 2 | 4 | 2 | 0 |
| p95 / maximum of client longest runs | 2 / 6 | 3 / 11 | 2 / 5 | 2 / 3 |
| Longest denial-only run | 6 | 11 | 5 | 2 |
| Fallback commands / longest chain | 1,012 / 29 | 1,512 / 54 | 643 / 24 | 751 / 15 |
| Control overruns / steps | 4 / 20,548 | 1 / 20,340 | 1 / 19,521 | 12 / 19,718 |

Two-batch scheduling reduced losses by **1.84 percentage points versus fixed** and **4.72 points versus single**. The advantage over fixed held in five of six blocks, three of four processes, every single-block omission and both pre-group speed classes. Process 4 reversed the comparison, with 9.20% lost versus 8.34% for fixed. The timing criterion allowed one such reversal.

The ranking depended on arrival pattern. With evenly spaced requests, single won at 3.02% versus 4.77% for two batches. With grouped arrivals, single lost 13.73% versus 3.24% for two batches. Any conclusion about lookahead depends on the mix of these patterns. [All strata](groups.json)

| Exposure and probe checks | Fixed | Single batch | Two batches | Guarded |
|---|---:|---:|---:|---:|
| Losses at 3,549 jointly issued indices | 232 | 343 | 152 | 182 |
| Losses over 3,075 shared whole windows before the first exit | 205 | 313 | 138 | 161 |
| Pre-group median below 125 ms, 14 groups | 5.78% | 9.71% | 3.66% | 3.55% |
| Pre-group median at least 125 ms, 10 groups | 5.94% | 7.31% | 4.50% | 6.63% |

Shared indices account for differing episode lengths but can involve different physical states. Each first exit is the actual end of a client's final step. [Probe and clock audit](measure.json)

### What the guard did

The two five-loss B3 runs occurred on the bottle and drawer tasks, both with evenly spaced arrivals in process 4. On all ten of those decisions the denied job could have replaced another job in the original slots. Both clients eventually succeeded. This identifies opportunities without predicting what would have happened after a swap.

The guard changed the first batch at **20 of 1,393 decisions**, in only four trials across three blocks. It reduced repeated outages, but pooled loss was 0.89 percentage points above B3, exceeding the 0.5-point allowance. It also completed two fewer tasks. The protocol requires at least three affected B3 assignments to assess benefit. The count of two means that even the observed zero breaches under the guard cannot settle that question. [Dispatches](dispatch.json) · [Independent outage reconstruction](referee.json)

### Native outcomes and scheduler costs

| Measure | Fixed | Single batch | Two batches | Guarded |
|---|---:|---:|---:|---:|
| Successes by cutoff / 144 | 137 | 141 | 143 | 141 |
| Milk / drawer / plate / bottle successes | 31 / 35 / 37 / 34 | 32 / 36 / 37 / 36 | 32 / 36 / 39 / 36 | 32 / 35 / 38 / 36 |
| Native successes per reserved GPU-hour | 1,660.05 | 1,708.52 | 1,732.75 | 1,708.52 |
| Including spill and one warmed initial call per trial | 1,634.35 | 1,682.07 | 1,705.93 | 1,682.07 |
| p95 cumulative decision computation including rechecks | 173 µs | 441 µs | 305 µs | 299 µs |
| p95 first evaluation to model start including waits | 5.06 ms | 52.38 ms | 36.82 ms | 49.36 ms |
| Mean command age after startup, excluding fallback | 301.9 ms | 311.1 ms | 301.5 ms | 303.9 ms |

The task denominators per arm are 32, 36, 40 and 36. Each rule was charged 297.1 seconds of GPU reservations, including early stops, failures and idle tails. No trial spilled over. Compilation, setup, initial actions and diagnostic probes are outside the primary clock. These rates describe a finite cohort. All four arms completed every assignment in process 3, preventing the required strict advantage in every process. [Client feedback](clients.json) · [Exact comparisons](decision.json)

## 6. Evaluation and response to the review

**Does the result hold at different speeds?** It holds for the two pre-group labels in this experiment. It does not establish how the controller responds to a sustained change in service speed. The [reviewer](REVIEW.md) found that only 10 of 24 labels agreed with the median of the next 15 probes. Pooled live triples before the first client exit agreed in 13 of 24 groups. Seven of ten slower groups used spread arrivals versus five of 14 faster groups. We retained the original labels and added an [exploratory breakdown](diagnostics.json). Single had fewer losses than two batches for evenly spaced arrivals within each label. The ordering reversed for grouped arrivals within each label.

**Did one service delay cause the guard to fail?** The reviewer found a 662 ms singleton call, including 600 ms in the transform interval. That guarded trial had nine command overruns and one supersession, with no priority change. Omitting all four arms of the matched group leaves guarded at 6.76% loss versus 5.89% for fixed in the slower class. Changing classification to all 20 probes does reverse that comparison. We keep the original result, report the sensitivity and avoid assigning the delay to a particular hardware component.

**Can priority redistribute outages?** In the [matched service model](replay.json), both two-batch rules lost exactly the same total number of requests under each of the three service curves. Who lost them changed. At midpoint service, adding priority changed 1,118 loss flags and reduced the number of client assignments above the ceiling from 56 to zero. Replaying each stream's own rule at that speed also changed 1,893 flags relative to its live recording. The model freezes arrivals and exits, so it cannot establish what would happen after clients changed their behavior.

| Modeled losses on the same 15,666 recorded requests | Fixed | Single batch | Two batches | Guarded |
|---|---:|---:|---:|---:|
| Median service | 626 | 1,504 | 665 | 665 |
| Midpoint | 2,283 | 2,407 | 1,865 | 1,865 |
| p95 service | 3,867 | 3,338 | 2,729 | 2,729 |

**Could action changes explain the native outcomes?** Within each process the initial actions and states matched. Across processes all 36 initial chunks changed despite matching input hashes and noise keys. Among matched fixed and two-batch inputs with both actions returned, 79/79 pairs had different output chunks when batch width changed and 0/152 did when width matched. Selection, timing, batch membership and later observations can all change together. We draw no causal conclusion about width or task success.

### Recommended B5 · Test when to use a second forecast batch

Freeze a simple rule that selects one or two forecast batches from scheduled arrival spacing alone. Test it against both static rules and fixed batching on fresh development workloads with intermediate spacings and jitter. Cross the arrival patterns with randomized, controlled service delays and keep a native-speed control. Verify that the achieved service ranges separate throughout each trial. Measure the worst interruption per client and predeclare enough long-outage exposure to assess any guard separately. The observed reversal motivates this comparison. It cannot validate a switch chosen after seeing these results.

B5 is a proposed study. No policy was trained, no confirmation trials were used and no results were published externally.
