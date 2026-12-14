# Independent B2 review

**13 December 2026 · Decision.** Prefer the updated timing table for this development workload. Close the six-client configuration for priority learning under the [frozen criteria](PROTOCOL.md). No updated block qualifies for labels. The evidence leaves the effect of protecting a robot during a consequential outage unresolved.

Run `python3 -B paper2/b2/referee.py` from the project root with NumPy and the archived runs. The [checker](referee.py) uses no study modules. I recomputed the profiles from the earlier raw dispatches, checked the trial order, task and start assignments, matched noise and initial actions, and derived target contact from geometry IDs and completed commands. I did not execute the policy or simulator.

## Timing decision

Both versions had 36 assigned robots and 1,728 possible request slots. [The twelve fleet logs](../../runs/b2_fleet_001) cover six paired cells in three blocks. Those six cells share starts and do not constitute six independent replications.

| Outcome | Original | Updated |
|---|---:|---:|
| Denied or late / issued | 91/1,055 (8.63%) | 23/958 (2.40%) |
| Served at or after expiry | 0 | 0 |
| Unissued slots | 673 | 770 |
| Losses per assigned robot | 2.53 | 0.64 |
| Loss runs, including censored | 80 | 21 |
| Runs ending before recovery was observed | 3 | 0 |
| Runs of two or more losses / issued | 7/1,055 (0.66%) | 2/958 (0.21%) |
| Control step overruns | 3/5,388 | 0/4,909 |
| Batch budget exceedances | 0/452 | 3/389 |

The loss rate improved in every cell. On the 923 common robot and request indices the loss counts were 86 and 23. Restricting to 782 whole windows before both arms' first exits gave 79 and 21. Stopping and states can depend on service. Changing the timing table also affects when coalescing is permitted. The three timing criteria pass here. The tighter table increased repeated losses in the previous B1 challenge. These blocks cannot establish a reliable deployment rate.

None of the nine repeated-loss runs showed sustained target contact at onset or at any later loss. This limits support for a contact rule, especially because the criterion samples just the last substep of each 50 ms command.

## Which clients could have exchanged a grant?

I computed the earliest feasible finish of every visible recipient subset by trying every possible last batch. This keeps all maximum-cardinality sets, including those with different total work. Separately I checked whether the denied client could replace an actual first-batch member without moving any peer under the profile used live.

| Before first exit | Original | Updated |
|---|---:|---:|
| Decisions / explicit denials | 304 / 88 | 280 / 23 |
| Same-slot replacements under the active table | 102 | 30 |
| Queues short of capacity under fast service | 1 | 5 |
| Recipient substitutions in fast maximum sets | 3 | 13 |
| Substitutions satisfying both tests | 0 | 0 |

All six fast shortfalls had four requests, each individually feasible, with room for three. **Each denied client could displace a peer in some fast maximum plan.** Six of the 16 such substitutions fit three-wide slots under fast timing, all from the two grouped queues. The others require changing the plan. No denied client in these six could use the original slot under the active table. Conversely, the faster model could serve everyone in all queues that had an active-table swap.

Only [block 6, updated spread](../../runs/b2_fleet_001/b6_n6_spread_updated.json), ledger index 47, remained short at empirical minima. Robot 4 had 100.065126 ms left. The updated singleton budget was 100.082655 ms. Under the fast assumptions it could replace robot 5 by going first alone, followed by robots 0 and 1 together. The active slot was three wide. This example illustrates why the answer depends on which operations the scheduler can change.

## Could earlier decisions have avoided the conflict?

I verified that observed enqueue order never inverted deadlines. Thus an inverted pair in any all-served schedule can exchange places while preserving releases and deadlines. A backward search over contiguous batches of one to six jobs then suffices. I took the latest feasible start for every suffix, reconstructed each successful plan forward and checked every strict deadline.

All 12 pre-exit streams and all 12 complete streams admitted every request under the fast, minimum and exploratory median profiles. Neither p95 profile served every request on any stream. One of my median schedules had only 0.26 ms to spare on its tightest batch. An offline witness assumes advance knowledge and preserves arrivals that might change under a different schedule. Neither the feasible plans nor the p95 failures establish what an online policy could achieve.

The pre-exit stream comprises 1,684 requests **captured** before exit, including 113 losses. The pre-exit queue census above counts 111 denials **decided** before exit. These are different time cutoffs.

## Recreated queues

I independently recovered all six [exploratory probe plans](CHALLENGE.md), checking every split into two or more consecutive batches. For the [GPU 7 measurements](../../runs/b2_probe_001), I recomputed slack against each member's own expiry from the recorded receipts and the 0.5 ms planning charge. A pass requires every planned member to be timely.

| Cases in probe order | Original three | First-slot exchange | All four together | Selected split |
|---|---:|---:|---:|---:|
| 1 · grouped, original | 12/12 | 11/12 | 0/12 | 0/12 |
| 2–5 · spread, updated | 48/48 | 0/48 | 0/48 | 0/48 |
| 6 · grouped, updated | 12/12 | 11/12 | 0/12 | 0/12 |

The grouped cases provide evidence that **a local choice sometimes existed despite the forecast**. Neither denied robot showed sustained contact or a previous loss. Every retained output matched after the same-width exchange. Widening changed all 216 retained chunks across repetitions. The four spread cases also shared one trial and tested only the first-slot exchange.

No tested all-four plan met the deadlines from these decision times. Only one split per queue was tested empirically. Earlier schedules can avoid reaching the same queue under fixed arrivals. These findings can coexist. The probes show neither an unavoidable fleet-wide loss nor a measured improvement in task outcomes.

## Reproducibility

For [the original rendering check](../../runs/b2_observe_001), all 36 capture-10 observations matched the live B1 reference. Only six capture-11 observations matched. Native state hashes agreed with live. The only components varying across replays at capture 11 were the raw wrist image and its policy input, each with five hashes. The [software renderer](../../runs/b2_software_001) produced one hash per component per capture but matched neither live observation in any trial. A different renderer changes the input distribution.

I compared archive bytes, decoded dtypes and shapes, the six lanes and the three-lane subset, and verified the input source hashes and explicit noise keys against the original B1 continuation. In both tuned processes, all three calls per width agreed with one another and the adapter. Across processes all 12 input arrays per width matched. Width three reproduced its outputs exactly. At width six, 1,400 of 1,920 normalized values and 309 of 420 decoded coordinates differed. The maximum decoded difference was 0.00293. No gripper sign changed. The logs do not establish a cause or a physical tolerance.

Both [strict process pairs](DEVICE.md) reproduced the fixed-array outputs at widths three and six. Each pair showed discrepancies during feedback. Differences below compare the two processes on the same GPU, including all six lanes over five feedback windows. The 180 steps include the initial five commands per lane.

| EGL feedback | Observations changed / 30 | Action chunks changed / 30 | Commands changed / 180 | Native states changed / 180 | First changed command |
|---|---:|---:|---:|---:|---:|
| GPU 7 tuned | 24 | 30 | 132 | 132 | 89 |
| GPU 7 strict | 1 | 1 | 2 | 2 | 109 |
| GPU 5 strict | 2 | 2 | 4 | 4 | 109 |

The second process on each strict GPU also showed a discrepancy between identical-treatment copies. The first strict process on GPU 7 and the first on GPU 5 agreed on this test. That cross-device comparison cannot establish within-device repeatability. These observations share control inputs and cannot establish a task performance effect.

## What the combined control establishes

The two GPU 7 runs combining strict inference and single-threaded software rendering agreed over five feedback windows. All 60 model input arrays, the normalized and decoded calls, the 30 actual feedback chunks and the 180 compared steps matched across processes. Replicas within each process also matched. None of the twelve initial software-rendered observations matched the corresponding original EGL observation. The control reused recorded first grants and tested a single case.

**The 250 ms expiry matters.** Excluding the first sampling call in each process, width-six sampling alone took 311.29–313.06 ms in the two strict EGL pairs and 310.76–320.32 ms in the combined control. All 36 samples exceeded the expiry before queueing and return. The combined control's ten adapter calls took 340.30–368.56 ms. Tick 3 was a prescribed simulation time. Agreement over this short run does not qualify the strict runtime for the original fleet.

The timing and replay checks support separate decisions. Use the updated estimate as a development reference. Retain the combined control as a limited reproducibility check. Neither justifies allocating training labels or claiming that the timing policy improved robot success.

*AI independent reviewer*
