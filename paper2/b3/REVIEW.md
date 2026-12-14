# Independent review of B3

**14 December 2026 · Advance proactive waiting as a timing candidate. The task-rate claim fails.** I checked the [frozen criteria](PROTOCOL.md) against all 48 trials from [process 1](../../runs/b3_fleet_001) and the [reverse-order process](../../runs/b3_fleet_002). No missing pairs or discrepancies in the recorded scheduling and controller decisions blocked evaluation.

Proactive reduced pooled losses by **2.80 percentage points against fixed** and **7.34 points against calendar**. Its net gain of three native successes over each baseline is less convincing. Calendar tied proactive at 44/48 in process 1. Removing block 10 erased the entire gain over fixed. Each finding independently prevents a task-rate claim under the protocol.

## Did the timing advantage survive the checks?

| Measure | Fixed | Calendar | Proactive |
|---|---:|---:|---:|
| Lost / issued | 200 / 2,735 | 339 / 2,860 | 118 / 2,615 |
| Loss rate | 7.31% | 11.85% | 4.51% |
| Denied / returned late | 195 / 5 | 302 / 37 | 109 / 9 |
| Runs of two or more losses / issued | 1.65% | 2.41% | 0.54% |
| Longest observed run | 4 | 8 | 8 |
| Fallback commands | 899 | 1,449 | 508 |
| Losses on 2,384 jointly issued indices | 195 | 335 | 115 |
| Losses on 1,995 shared whole windows before first exit | 157 | 298 | 100 |
| Unissued slots out of 4,608 | 1,873 | 1,748 | 1,993 |
| Native successes by cutoff | 89 / 96 | 89 / 96 | 92 / 96 |
| Native successes per reserved GPU-hour | 1,617.64 | 1,617.64 | 1,672.16 |

The proactive late rate was 9/2,615 or 0.34%. It had 14 repeated-loss runs against 45 and 69. The timing lead held in each process and after every single-block deletion. Removing block 10 reduced the lead over fixed to **0.86 points**. The two common-exposure checks retain the same ordering. Their prefixes can depend on earlier service and success.

| Comparator minus proactive, percentage points | Fixed | Calendar |
|---|---:|---:|
| Process 1 | +3.33 | +6.53 |
| Process 2 | +2.25 | +8.23 |
| Block 9 | +0.40 | +10.46 |
| Block 10 | +7.62 | +5.77 |
| Block 11 | +2.42 | +6.84 |
| Block 12 | −0.49 | +6.02 |
| Spread | +0.99 | +3.10 |
| Grouped | +4.61 | +11.39 |

**Two issues deserve attention before scaling.** In block 12 spread, proactive increased losses against fixed by 3.77 and 6.90 points in successive processes. In [the first of those trials](../../runs/b3_fleet_001/b12_n6_spread_proactive.json), robot 4 on milk lost eight successive updates beginning at window 16. It eventually succeeded. A lower rate of repeated outages can coexist with a longer worst outage.

The second issue is uneven task performance. Against fixed, proactive gained five successes on plate, lost one each on milk and bottle, and tied on drawer. Each task has 24 assignments drawn from only six distinct task-start combinations. Both processes use the same four development blocks. Individual requests, the two patterns and process repeats cannot establish independent replication across new workloads.

## What I checked

Run `python3 -B paper2/b3/referee.py` from the project root to regenerate the [reviewer result](referee.json). The [checker](referee.py) uses the standard library and reads the archived traces directly. I did not run the model, simulator or any server jobs.

* I recomputed the updated 95th-percentile service curve from B1 dispatch start and finish times and verified the B3 input and acquisition hashes. Each logged arrival had a matching client request and each issued request had one resolution. I checked actual command sources, strict receipt deadlines, timing, task rotation, matched keys, resets within each process and the mirrored order across processes.
* For each of 5,218 scheduler evaluations I reconstructed the queue from messages the server had already consumed. For proactive waiting I assigned each eligible predicted arrival to the first batch, the second batch or neither. This checks the choice of departure time independently of the implementation's prefix and suffix search. At dispatch I tried subsets and partitions in deadline order, working down from full admission to the largest feasible count. Exchanging inverted deadlines preserves feasibility because those requests were already present.
* The logs establish consistency among recorded inputs, service, client actions and terminal flags. They cannot independently certify the simulator's success detector or recreate GPU computations. A shared robot index and noise key can refer to different observations after the first divergence.

## What the denominator measures

Each arm has eight spread reservations of 12.458333333 s and eight grouped reservations of 12.300 s. The common **198.066666664 seconds** include failed assignments, scheduled waiting and idle time after completion. One additional native success changes the reported rate by **18.18 completions per GPU-hour**. Ranking by this rate is identical to ranking by success count.

This is a finite cohort with no replenishment. Model startup, compilation, resets, the shared initial action and the 300 ms setup interval before each base time are excluded. Dividing by model busy time would reward a scheduler for declining work. Ending the clock when robots stop would change exposure with the outcomes. A deployment estimate requires a sustained arrival and replenishment policy with setup costs and a definition of compliant success.

No trial spilled beyond its reservation. Charging one additional warmed initial batch per trial adds 3.031 seconds to each arm. The rates then become 1,593.25 for fixed and calendar and 1,646.96 for proactive. The same task-rate criteria still fail.

## How much did service vary?

I added this **exploratory** check after seeing process 1. With six clients issuing every 250 ms, serving two triples every cycle leaves 125 ms per triple before other costs. I examined grouped dispatches beginning before each trial's first exit. The last column counts adjacent three-client calls with at least 250 ms of combined service. Pairs overlap.

| Rule | Triples / all calls | Median transform | Median sampling | Median total | Pairs ≥250 ms |
|---|---:|---:|---:|---:|---:|
| B2 updated | 126 / 133 | 35.70 ms | 86.97 ms | 123.43 ms | 35 / 116 |
| B3 fixed, process 1 | 140 / 181 | 44.41 ms | 86.37 ms | 131.94 ms | 62 / 95 |
| B3 fixed, process 2 | 159 / 182 | 34.62 ms | 86.60 ms | 122.22 ms | 31 / 133 |
| B3 proactive, process 1 | 127 / 150 | 37.21 ms | 87.04 ms | 124.53 ms | 47 / 102 |
| B3 proactive, process 2 | 153 / 166 | 34.11 ms | 87.23 ms | 121.35 ms | 20 / 138 |

The large movement in fixed service tracks the transformation interval more closely than model sampling. These are host intervals. They cannot identify a hardware cause. The 125 ms reference describes a sustained two-triple schedule. It proves neither a deadline violation nor the impossibility of a different batch plan. Calendar rarely used triples in this subset. Across all trials it exceeded the five-client service forecast in 75/206 calls, versus 15/50 for proactive. Neither arm's original p95 estimate guaranteed 95% coverage here.

## Did paired starts hold policy feedback fixed?

Within a process, the first five commands and state hashes matched across arms. On shared observations with the same keys and both actions returned, proactive and fixed produced different chunks in 44/44 different-width comparisons and 0/148 same-width comparisons. The corresponding calendar counts were 80/80 and 0/79. These comparisons select a small subset of the shared indices. They cannot isolate the contribution of width, input order or neighbors to task outcomes.

Across processes, all 24 distinct initial action chunks differed even though initial observation hashes and keys agreed. First post-command state hashes changed for every assignment. Terminal success flipped on 5/48 assignments for fixed, 3/48 for calendar and 4/48 for proactive. Reversing the schedule checks sensitivity to order and runtime variation together. Exact trajectories were not reproduced.

## What can be attributed to the policy?

The [B0 calendar](../b0/README.md) already waits for predicted releases. Proactive changes the release horizon, awareness of drains and end-of-horizon windows, and the scoring rule together. The comparison cannot isolate the value of the second projected batch. The project's [literature map](../LITERATURE.md) already identifies related lookahead in Armory and slack-based waiting in MotionServe. These results address this particular combination on six simulated clients.

Within B3, all arms use an event-driven wait. B2 slept in increments of up to 0.4 ms. Different starts, changing service times and different wake behavior limit comparisons with B2. Even at the same batch width, the selected jobs and their timing depend on prior service.

The study team's [exploratory replay](sensitivity.json) gives a reason to challenge the mechanism. On the same 8,210 recorded requests, deterministic median service favored fixed by 35 losses while deterministic p95 service favored proactive by 561. Even replaying the original scheduler changed 659 and 1,499 loss flags respectively. I reviewed the [replay assumptions](../../b3/sensitivity.py) separately from my live-trace checker.

The replay freezes reader arrivals and drain notifications. Under a different live schedule those events can change. Reader stamps can precede visibility to the scheduler, and robot completion can alter subsequent demand. Deterministic service omits the observed variation at a given width. Replay cannot recover counterfactual completion counts.

*Independent AI reviewer*
