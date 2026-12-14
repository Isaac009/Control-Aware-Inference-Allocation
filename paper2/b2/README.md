# When does sharing one GPU force a robot to wait?

**Paper 2 · B2 development study · 13 December 2026**  
[Protocol](PROTOCOL.md) · [Decision data](decision.json) · [Independent review](REVIEW.md) · [Rebuild the results](REPRODUCE.md) · [B1](../b1/README.md)

**Close this six-client configuration for learned priority.** Prefer the updated service estimates for the next development comparison. They reduced the fraction of issued requests lost from **8.63% to 2.40%** across six paired workloads. No choice satisfied the prespecified requirements for collecting new task labels. The effect of priority on task completion remains unresolved.

**The timing of the decision matters.** At two grouped queues, a different robot could often receive the available slot. By that point serving everyone was difficult. But an offline scheduler with advance knowledge could serve every recorded arrival stream at median service costs. The practical question for a subsequent study is whether a server using only information available at dispatch can avoid reaching those queues.

**The replay problem has a limited solution.** Strict inference plus single-thread software rendering reproduced every matched command and state in the five-update control. The six-client strict model call alone took longer than the deadline. Use this configuration for offline checks only. The live, tuned configuration still fails exact replay.

## 1. Workload and timing decision

We ran a frozen π0.5 LIBERO policy for six independently paced simulated clients on one NVIDIA RTX PRO 6000 Blackwell Server Edition. We used the same four development tasks as B1, with fresh starts 22–27 and task rotation across blocks 6–8. The two arrival patterns were even spacing and two groups one 50 ms tick apart. Trials within each block shared starts and per-client noise. The experiment covers three development blocks. There is no supplied deployment load or service agreement.

Each client executes 20 commands per second and requests an update every five commands, giving 250 ms to receive it. The planner maximizes admissions across batch partitions, minimizes service work, then prioritizes earlier deadlines and arrivals. Both profiles allow up to 5 ms to collect a batch. Changing the profile can also change when that wait ends. We compared the original B0 95th-percentile (p95) budget against the B1 p95 update on paired starts with alternating order. We kept all requests, early stops, overruns and response times. [Frozen timing curves](profiles.json) · [All trials](trials.csv)

| Block and pattern | Original losses / issued | Updated losses / issued |
|---|---:|---:|
| 6 · spread | 30 / 197 | 9 / 169 |
| 6 · groups | 3 / 169 | 1 / 171 |
| 7 · spread | 28 / 213 | 3 / 151 |
| 7 · groups | 3 / 155 | 2 / 151 |
| 8 · spread | 22 / 167 | 4 / 147 |
| 8 · groups | 5 / 154 | 4 / 169 |
| **All issued** | **91 / 1,055** | **23 / 958** |
| Same robot and window issued by both | 86 / 923 | 23 / 923 |
| Shared complete windows before either first exit | 79 / 782 | 21 / 782 |

All losses were explicit denials. There were **zero served replies at or after expiry**. Loss rates fell in every paired cell and by 6.22 percentage points overall. The updated profile met the prespecified decision rule in these trials. We required fewer losses per issued request, at most 1% late per issued request and no increase in the rate of runs of two or more losses. The 1% limit is an experimental assumption. B1's separate timing challenge had shown an increase in consecutive losses with this update, so the B2 improvement should be checked again on any new workload.

| Exposure or check | Original | Updated |
|---|---:|---:|
| Robot assignments / possible request slots | 36 / 1,728 | 36 / 1,728 |
| Unissued slots after stopping | 673 | 770 |
| Native successes by the observation limit | 34 | 35 |
| Observed loss runs / right-censored | 80 / 3 | 21 / 0 |
| Runs of at least two losses | 7 | 2 |
| Consecutive runs with sustained contact at onset | 0 | 0 |
| Fallback commands | 404 | 88 |
| Control-step overruns | 3 / 5,388 | 0 / 4,909 |
| Batches exceeding their forecast | 0 / 452 | 3 / 389 |

All nine consecutive runs began with an installed buffer. None had sustained target contact at any lost capture. This cue requires three completed samples of active target contact. The small number of outages leaves phase dependence open. Different stopping times change the queue itself. Shared window indices need not represent the same physical states. The timing result cannot establish a task-completion gain. [Fleet audit, matched windows and block sensitivity](fleet.json)

## 2. Was the grant actually contested?

At each visible queue we enumerated all feasible maximal recipient sets. A shortfall requires fewer possible admissions than requests that could meet their deadlines individually. A meaningful same-slot exchange also requires an actual denied client to replace one admitted first-batch client while preserving the other grants. We challenged the serving table with B1's width-specific fifth percentile, charging zero planning or delivery overhead. We also tried the observed minimum. These are deliberately optimistic assumptions. They cannot prove a hardware limit.

| Before first exit | Original trials | Updated trials |
|---|---:|---:|
| Queue decisions | 304 | 280 |
| Denials decided by that point | 88 | 23 |
| Individually infeasible under active forecast | 0 | 1 |
| Active forecast with a capacity shortfall | 88 | 22 |
| Active forecast with an actual same-slot exchange | 51 | 15 |
| Shortfall even at fast service | 1 | 5 |
| Shortfall even at empirical minimum | 0 | 1 |
| Same-slot exchanges that also survived the fast test | **0** | **0** |

All 66 decisions offering the original kind of exchange could serve everyone under the fast model. Conversely, for the six fast shortfalls a different maximum plan could admit the denied client at the expense of a peer. The independent reviewer counted 16 such substitutions. **None fit the actual slot under its original budget.** The sole shortfall at empirical minima involved a client with 100.065 ms left and a forecast of 100.083 ms even for service alone including allowances. A different plan would have to serve it earlier or separately.

The 257 decisions after first exit showed no fast shortfalls. The queue census counts 111 denials decided before first exit. The offline arrival analysis below counts 113 losses on requests captured before first exit, including later decisions. [Every decision and remaining slack](scarcity.json) · [Independent counts](review.json)

## 3. Could serving earlier have prevented a shortage?

We kept observed enqueue times and tested whether any sequence of batches could serve all requests. An offline search tracked the earliest possible finish for each set of completed requests, allowing the server to wait for future arrivals. Each certificate lists exact start times and members. The independent reviewer reproduced feasibility with a backward search over the actual arrival order.

| Timing assumption | Feasible pre-exit streams¹ | Feasible complete streams |
|---|---:|---:|
| B0 p95 with overhead | 0 / 12 | 0 / 12 |
| B1 p95 with overhead | 0 / 12 | 0 / 12 |
| B1 median with overhead, exploratory | 12 / 12 | 12 / 12 |
| B1 fifth percentile, zero overhead | 12 / 12 | 12 / 12 |
| B1 minimum, zero overhead | 12 / 12 | 12 / 12 |

¹ The first column of results includes requests **captured** before first exit. They may finish afterwards, subject to their own deadlines. It covers 1,684 requests. The complete streams cover 2,013.

Some median schedules had little margin. The smallest across the pre-exit certificates was 0.263 ms. A clairvoyant schedule can exploit future arrival times, and changing earlier service could change the subsequent robot trajectories. These results show how the answer depends on the timing model. [Exact search and schedules](oracle.json) · [Median sensitivity](median.json)

## 4. What did the GPU actually do at the six tight queues?

After seeing the queue census we [fixed an exploratory check](CHALLENGE.md) for all six fast shortfalls. We restored the original inputs, policy keys and simulated six-client background load. We rotated four plans 12 times at each queue and measured actual client receipts, charging another 0.5 ms for planning. A pass requires every client selected by that plan to receive its reply strictly before its own expiry.

| Queue group | Original three | Swap first slot | All four together | Selected split for all four |
|---|---:|---:|---:|---:|
| Block 6 grouped, original | 12 / 12 | 11 / 12 | 0 / 12 | 0 / 12 |
| Block 6 spread, updated, four queues | 48 / 48 | 0 / 48 | 0 / 48 | 0 / 48 |
| Block 7 grouped, updated | 12 / 12 | 11 / 12 | 0 / 12 | 0 / 12 |
| **Total** | **72 / 72** | **22 / 72** | **0 / 72** | **0 / 72** |

Both grouped queues offered evidence of local choice despite the forecast. Neither denied client had a prior loss or sustained target contact. Four spread snapshots came from a single trial. The chosen split maximized predicted worst-client slack under the fast profile. Other splits were not measured. The probes cannot establish the latency of an unobserved historical dispatch or prove that every alternative would fail.

All 216 original chunks matched their live records. The same-width exchange preserved all 144 retained peers' chunks. Widening changed all 216 retained chunks. That makes a wider batch a different policy intervention as well as a different service plan. We recorded two overruns in 5,440 background commands. [Schedules](plans.json) · [All receipts and timing margins](probes.json)

## 5. Where did trajectories diverge?

**Rendering.** We replayed the original B1 case 1 bottle commands through two captures, using three worker processes, three replay paths and four repeats. All 36 paths reproduced the physical state and contact checks. Capture 10 matched the original in 36/36. Capture 11 matched in 6/36. Only the wrist image varied, with 3–14 pixels differing by one channel level between distinct variants. The variation was visible in the raw camera image. Single-thread OSMesa produced internally identical views but matched none of the 180 compared EGL observations. The renderer changes the policy input. [Camera audit](observe.json) · [Software audit](software.json)

**Model execution.** We reconstructed B1 case 2's first continuation, preserving the complete observation tensors, explicit noise, PRNG key and decoder state. Every pair of processes matched on all 12 input arrays at each width. Calls repeated inside one process agreed with the adapter. Across tuned processes the three-lane control matched exactly. At width six, 1,400 of 1,920 normalized entries and 309 of 420 decoded coordinates changed. The largest decoded difference was 0.00293. The strict kernel settings removed the fixed-input discrepancies on both tested GPUs. The experiment cannot identify which compiler operation caused the differences. [Fixed-input design](FEEDBACK.md) · [Primary results](feedback.json) · [Second-device control](replication.json)

**Feedback.** Six simulated histories received identical grants within each robot's three copies and matched future noise. We prescribed five feedback updates at tick 3. The following differences compare fresh processes, using 30 recaptures and 180 command steps per comparison.

| Configuration | Different views | Different action chunks | Different commands | Different state hashes |
|---|---:|---:|---:|---:|
| Tuned inference, EGL, GPU 7 | 24 | 30 | 132 | 132 |
| Strict inference, EGL, GPU 7 | 1 | 1 | 2 | 2 |
| Strict inference, EGL, GPU 5 | 2 | 2 | 4 | 4 |
| Strict inference, software rendering, GPU 7 | **0** | **0** | **0** | **0** |

The [integrated control](integrated.json) also matched the full model tensors and within-run replicas. This is evidence for an offline method on the tested trajectories and horizon. It cannot validate the original EGL trajectories. Strict six-lane sampling took over 310 ms even after the first call, exceeding 250 ms before queueing and delivery. The control prescribed the response time in simulation. It did not achieve that speed. The [device contingency](DEVICE.md) and [reproduction guide](REPRODUCE.md) account for the occupancy guard and failed device launch. The main fleet, probe and primary process comparisons all ran on GPU 7.

## 6. Research decision and next milestone

We required credible same-slot choices in at least two updated-profile blocks and exact matched feedback under the applicable runtime. Neither condition passed. No outcome labels were collected. No policy was trained. The two grouped probes remain exploratory. They cannot support a causal claim that choosing by phase would improve performance.

**Recommended B3 — test whether dispatch timing can prevent contention.** Before learning a recipient score, compare the updated deadline rule with one simple online plan that considers the next scheduled releases using only client periods and current queue state. Measure repeated outages, late replies, action changes due to batch composition, scheduling overhead and completed tasks per GPU-hour on fresh development blocks. Require independent validation against the tuned baseline. Stop if the online plan cannot improve the prespecified tradeoff or the result is confined to one block. This is a proposed next experiment, outside B2.

The source data, code and verification scripts are in both project workspaces. Task 6, its held-out starts, Stage A, B0 and B1 remain untouched.
