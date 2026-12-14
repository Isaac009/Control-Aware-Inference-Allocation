# Independent review of B4

**Keep fixed as the research reference. No candidate cleared the [operational screen](PROTOCOL.md).** Proactive lost the fewest updates and passed both timing comparisons. Two clients each lost five updates in succession. Guarded kept the longest observed run to three but lost more updates than fixed in the slower probe group. The experiment had too few long proactive outages to assess guard benefit. No arm established higher native throughput.

## What survived independent reconstruction?

I ran the [standalone checker](referee.py) on the original four process directories and logs. It uses the Python standard library, reads raw traces and imports no project scheduler or analysis. The [reviewer output](referee.json) and [main decision](decision.json) agree. I retained all 96 trials.

| Measure | Fixed | Single | Proactive | Guarded |
|---|---:|---:|---:|---:|
| Lost / issued | 235 / 4,019 | 347 / 3,974 | 153 / 3,814 | 189 / 3,859 |
| Loss rate | 5.85% | 8.73% | 4.01% | 4.90% |
| Denied / late | 222 / 13 | 336 / 11 | 138 / 15 | 172 / 17 |
| Losses on 3,549 jointly issued indices | 232 | 343 | 152 | 182 |
| Losses on 3,075 shared whole windows before first exit | 205 | 313 | 138 | 161 |
| Runs of two or more losses | 39 | 79 | 19 | 10 |
| Client maximum, p95 / worst | 2 / 6 | 3 / 11 | 2 / 5 | 2 / 3 |
| Assignments above four losses in succession | 2 | 4 | 2 | 0 |
| Fallback commands | 1,012 | 1,512 | 643 | 751 |
| Native successes by cutoff, out of 144 | 137 | 141 | 143 | 141 |

The shorter shared prefixes keep the pooled ordering. Success can end demand early, so those prefixes still depend on the scheduler. Even a timely reply can arrive too late for use in its own window. For proactive, 1,483 timely chunks had no same-window latch. Some supplied commands in the following window.

I reconstructed the service forecasts from B1 dispatches, checked the acquisition and design hashes, and verified positions, predecessors and reversed orders within each arrival pattern. For every scheduler evaluation I assigned predicted arrivals to a first batch, second batch or omission. For visible admissions I enumerated subsets and partitions in deadline order, including alternatives at the ordinary plan's batch sizes. I recomputed denial history and checked each executed choice. The audit covered 8,959 evaluations, 5,534 live calls, 15,666 issued requests and 80,127 commands. Every eligible latch occurred at its first usable tick.

The reported launcher status of 143 after process 1 leaves shutdown uncertain. All 24 recorded trial names and ledger counts match its log. The [last trial](../../runs/b4_fleet_001/b15_n6_groups_guarded.json) reconciles 49 dispatches, 149 timely updates and six client drains. It finished draining 5.585 seconds before cutoff. The executor waits through cutoff and writes each trace before printing its count. The [continuation log](../../runs/b4_progress.log) records processes 2–4 separately. The evidence supports retaining process 1. It does not identify the cause of the interruption.

## Does scoring the second batch help?

On the same 8,959 observed queues the two forecast rules gave different departure targets 2,353 times. Proactive always chose the earlier of the two when they differed. New messages can interrupt either wait, so a changed target need not change the realized launch time.

The live advantage over single depended strongly on the arrival pattern. Proactive reduced loss by **10.49 percentage points** for grouped requests but increased it by **1.75 points** for spread requests. Against fixed it gained 1.84 points overall, with losses increasing by 0.86 points in process 4 and by 0.49 points in block 18. The smallest gain after any single block deletion was 1.18 points.

I added an exploratory order check after process 1. Each column below includes every block and pattern once, split by whether the candidate ran before or after its comparator. Positive values mean fewer lost updates per issued request, in percentage points.

| Candidate versus comparator | Earlier | Later |
|---|---:|---:|
| Proactive versus fixed | +2.17 | +1.51 |
| Proactive versus single | +5.12 | +4.32 |
| Single versus fixed | −2.10 | −3.64 |
| Guarded versus fixed | +1.09 | +0.82 |
| Guarded versus proactive | −0.18 | −1.60 |

The pooled directions survive this split. The mirrored rows ran in different processes, limiting conclusions about order alone.

## How stable were the speed labels?

The first five warm calls put 14 cells from six blocks below 125 ms and 10 from five blocks at or above it. Both bins meet the coverage requirement. Nine fast cells used grouped arrivals. Seven slow cells used spread arrivals. Process 1 contributed only fast cells.

| Proactive loss reduction in percentage points | Fast | Slow |
|---|---:|---:|
| Versus fixed | +2.11 | +1.45 |
| Versus single | +6.05 | +2.82 |

In an exploratory check, just **10 of 24** labels agreed with the median of the remaining 15 probes. **13 of 24** agreed with the pooled median of live triples starting before each trial's own first exit. The median of all 20 probes retained 17 labels. That calculation reuses the first five probes. The later calls can reflect earlier scheduling. Live triples also depend on batch selection. These findings support a timing difference across pretrial probe groups. They cannot establish the effect of changing sustained service speed.

Guarded lost 112/1,690 updates in the slow bin versus 102/1,716 for fixed. The sign reverses when classifying by all 20 probes. The [only live call exceeding 250 ms](../../runs/b4_fleet_004/b15_n6_groups_guarded.json) took 662.046 ms for one client, including 600.436 ms in transformation. This trial had nine of the 12 guarded command overruns, one supersession and no changed first batch. The timestamps do not identify a hardware cause. Even omitting this entire four-arm cell as a diagnostic leaves guarded behind in the slow bin, 6.76% versus 5.89%.

## What did the guard change?

Both five-loss proactive runs occurred under spread arrivals in process 4. [Bottle client 0](../../runs/b4_fleet_004/b15_n6_spread_proactive.json) lost windows 9–13 and [drawer client 4](../../runs/b4_fleet_004/b17_n6_spread_proactive.json) lost windows 3–7. Each issued 24 consecutive fallback commands and eventually succeeded. At each of the ten denials an alternative feasible subset at the original batch sizes included the affected client. A different choice could displace someone else and change the subsequent queue.

Guarded changed the executed first batch on 20 decisions in just four trials across three blocks. Eleven occurred in one trial. The protocol also required at least three proactive assignments over the ceiling. There were two. Guard benefit remains **inconclusive**. Guarded had 0.89 points more pooled loss and two fewer successes than proactive, missing both tolerances. Its longest runs included late replies, which reset denial priority when sent.

The independent deterministic replay shows why the mechanism remains plausible. At midpoint service, proactive and guarded each lost 1,865 of 15,666 recorded requests. The identities of 1,118 lost or retained requests changed, and assignments above the ceiling fell from 56 to zero. Yet replaying each source's own rule at that speed changed 1,893 measured loss flags. At median service fixed even beat proactive by 39 losses. Frozen arrivals and exits omit live feedback and variable service. Replay cannot establish a live tail benefit.

## Why withhold the throughput claim?

All arms completed 36/36 assignments in process 3, ruling out strict improvement in every process. Each arm had 297.1 reserved seconds, so ranking by native successes per hour reproduces ranking by counts. These cohorts had no replenishment or compliance criterion. Startup, resets and speed probes were outside the primary clock.

Within each process the first five commands and state hashes matched. Across the two appearances of each block all 36 distinct initial chunks changed despite matching observation hashes and keys. On shared proactive and fixed inputs where both returned a chunk, exact outputs differed in 79/79 comparisons at different widths and 0/152 at the same width. The comparison measures whole policies. It cannot separate latency from changes in generated actions. The traces establish internal consistency of recorded states and terminal flags. I did not independently rerun the simulator or policy.

*Independent AI reviewer*
