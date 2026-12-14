# B0 · Who should receive the last timely policy update?

**Paper 2 · 13 December 2026 · Development experiment**  
[Protocol](PROTOCOL.md) · [All 36 trials](trials.csv) · [Paired outcomes](outcomes.csv) · [Study reproduction](REPRODUCE.md)

**Decision · Do not train a scheduler on this evidence.** The fleet had real choices over which robot should receive an update. Changing that choice altered both robots' commands, but it rarely altered task completion. In 32 paired draws the deadline rule won twice, tied 30 times and never lost. No case favored the same recipient strictly in both halves of the experiment. Choosing a recipient on one half and evaluating it on the other added **zero completions** over the deadline rule.

The spending decision is a no-go for learning. **The broader state-dependent allocation hypothesis remains inconclusive.** Only two of 64 within-robot comparisons changed binary success. This small, dependent sample cannot establish equivalence, universal deadline-rule superiority or a fleet throughput gain.

## What happened when the recipient changed?

The [paired audit](outcomes.json) verified 128 single-robot branches and 18,334 simulated steps. Four draws per case allow at most eight completions per assignment. A is the recipient chosen by the tuned deadline rule. The alternative grants the same position to B.

| Case | Block, clients, arrivals | A / B | Predicted ticks A / B | Deadline | Alternative |
|---:|---|---|---|---:|---:|
| 1 | 0, 4, groups | Plate / bottle | 5 / 5 | 8 | 8 |
| 2 | 0, 5, spread | Plate / milk | 5 / 3 | 5 | 4 |
| 3 | 0, 5, groups | Milk / bottle | 5 / 5 | 4 | 4 |
| 4 | 0, 6, spread | Plate / milk | 5 / 4 | 4 | 4 |
| 5 | 1, 4, spread | Drawer / plate | 5 / 4 | 8 | 7 |
| 6 | 1, 4, groups | Bottle / plate | 5 / 5 | 8 | 8 |
| 7 | 1, 5, groups | Plate / milk | 5 / 5 | 4 | 4 |
| 8 | 1, 6, spread | Milk / milk | 5 / 4 | 8 | 8 |
| **Total** | **8 cases** | | | **49 / 64** | **47 / 64** |

The grant changed at least one action in all 64 within-robot comparisons. In case 2, one plate trajectory succeeded only with the grant. In case 5, one plate trajectory succeeded only without it. Both differences favored A in the paired allocation comparison. Neither repeated in the other half of that case. Across the 16 half-samples, 14 tied and two favored A. There was no replicated change in preferred recipient across contexts. The two isolated plate outcomes are insufficient to infer a state-dependent effect.

**Recommended next investment.** Keep the deadline baseline and first verify load-specific batching on independent workloads. If the project continues to target manipulation state, measure how often naturally contested grants overlap consequential motion, such as a grasp transition, before collecting more labels. Include later conflicts and sustained denial as separate treatments. Do not select examples by eventual failure or suppress efficient batching to manufacture contention.

## What changed from Stage A

[Stage A](../STAGE_A.md) asked whether **two on-time** responses could exchange useful delivery times. B0 asks what happens when **one robot must go without a timely update** under the serving model. A response first usable at tick 5 can supply commands after the next capture. That distinction matters here because a denied robot has no new buffer. All eight selected baseline grants were predicted to act at tick 5.

## Which decisions were available?

For each visible queue, the server maximized how many responses could arrive strictly before the 250 ms deadline. It minimized profiled service among tied plans, then gave priority to earlier deadlines, arrival and client ID. Every batch size up to the fleet size was available. An [independent subset search](../../b0/verify.py) verified optimal counts and service for each logged decision. This is a guarantee for a scheduling snapshot under estimated durations, with no claim of optimal future throughput.

A candidate replaces a first-batch member with a denied client, preserving all other positions, predicted admissions and total profiled work. Both focal robots must still have the prior buffer. The primary count ends at the first client exit. Other alternatives from the same queue are dependent. [The screen](screen.json) preserves the first eligible decision per trial, sorted by development block and client count with the protocol's phase order. It selected eight of nine qualifying trials without looking at task outcomes. The ninth trial, in the second block with six clients and grouped arrivals, remained in the timing analysis.

| Initial robots | Issued per rule | Fixed wait, denied + late | Calendar wait, denied + late | Eligible decisions, fixed / calendar |
|---:|---:|---:|---:|---:|
| 4 | 384 | 18 + 6 | 1 + 2 | 5 / 1 |
| 5 | 480 | 43 + 8 | 42 + 9 | 7 / 0 |
| 6 | 576 | 55 + 16 | 91 + 13 | 6 / 8 |
| **Total** | **1,440** | **116 + 30** | **134 + 24** | **18 / 9** |

The fixed rule waits up to 5 ms to coalesce compatible calls. The calendar rule can wait longer for a scheduled group when the forecast allows. Each rule faced identical per-client starts and noise keys across matched workloads. The fixed rule had fewer denied or late requests overall, **146 versus 158**, so the protocol selected it. Its 18 eligible decisions came from 501 queue decisions, 499 before first exit. It won six of 18 individual workload comparisons, lost seven and tied five. The pooled difference is sensitive to load.

A [secondary timing check](diagnostics.json) selected the wait rule for each fleet size and arrival pattern using the other block, with fixed waiting on ties. That combination produced **127 denied or late requests out of 1,440** and 13 eligible decisions out of 472. It retained four primary pilot trials. This analysis suggests testing load-specific batching before learning a state-based rule. It leaves the original pilot unchanged.

## Controller and execution checks

- **Platform.** One NVIDIA RTX PRO 6000 Blackwell Server Edition ran frozen OpenPI π0.5 LIBERO inference and EGL rendering. Four to six independently paced simulation processes communicated over local pipes. Each robot requested an update every five 50 ms ticks and had a ten-command policy output. The workload grid included two start blocks, simultaneous releases, evenly staggered releases and two groups separated by 50 ms. The 36 trials each offered 16 new requests per robot after an initial buffered segment.
- **Fallback.** A denied client finishes its previous commands. On exhaustion it applies zero pose increments and the previous gripper input until fresh actions become usable. This can move the gripper and is qualified only for this simulator. The [four-task check](controls.json) verified identical replay through command 28, first divergence at 29, fallback on steps 31–38 and recovery at 39. Two replies were masked. The drawer, plate and bottle tasks completed in both arms. Milk timed out in both. One initial state per task is insufficient to estimate reliability.
- **Live accounting.** The [audited ledgers](fleet.json) contain 2,880 issued requests, 250 denials including four supersessions, 54 served responses arriving after or at expiry, and 2,576 timely responses. Among timely replies, 961 first acted at tick 5. There were 1,315 fallback steps in 183 runs of consecutive fallback commands. In 166 runs the client resumed policy commands within the observed window. There were 39 overruns in 15,300 robot steps, 34 concentrated in one four-client fixed-wait trial. All scheduled requests were issued. A short timing trial does not establish task completion.
- **Scope.** The model, robot tasks, simulator starts, clock rules, service profiles and source hashes are in the run manifests. Only the four development tasks entered this experiment. The earlier Task 6 study and its reserved starts are unchanged.

## Timing uncertainty

The [initial calibration](calibration.json) fit nearest-rank service p95 by batch size, with a monotone envelope, a 0.5 ms planning budget and a worst-member return allowance. On the second archived sweep the number of dispatches exceeding the total budget fell from 27 to 8 of 588. Both sweeps then supplied the frozen inputs for the new trials. Only ten archived dispatches had six members.

The new workload exceeded the total forecast on **182 of 906 dispatched batches**, including 24 of 60 six-member batches. A budget exceedance can occur while there is still time before the deadline. In an exploratory check, fitting on each new block and evaluating the other reduced total forecast exceedances to **64 of 906**. Four of eight pilot choices retained their pair and batch size under this check. Two retained the same pair and size under both alternative Stage A service tables.

Seven selected baseline grants arrived at tick 5. The first case arrived at 255.94 ms and expired in the live run. Selection preceded this observation. We kept the case and evaluated both assignments at the forecast ticks. The outcome comparison therefore measures an intervention at prescribed times, with uncertain availability on a live server.

**What states did the screen reach?** Only one of the 16 focal requests showed a change of gripper-command sign between the last executed action and the five buffered actions. This retrospective [coverage check](diagnostics.json) uses information available at capture. It cannot establish physical contact. Early allocation conflicts may miss much of the grasp and release behavior that motivated the question. Several trials reuse a task and starting state across arrival patterns, so the eight pairs are not eight independent task populations.

## How to read the paired results

A is the recipient under the tuned deadline rule and B is the substitute. Each intervention preserves the admitted batch's shape, the focal position, peer observations and peer noise. The audit requires identical peer outputs. Prefix replay checks every simulated state and the captured observation against the live ledger. After the intervention, every branch receives fresh feedback at tick 3 from its own state with matched future noise by robot and capture index. These prescribed continuation times remove later queue effects. Computation time for generating labels is separate from injected control time.

One draw yields four binary native outcomes. The deadline rule scores A granted plus B denied. The alternative scores A denied plus B granted. A rescue means that the same robot succeeds with its grant and fails without it. A spoil is the reverse. Two rescues can cancel in the allocation comparison if both robots benefit equally. We use the first two draws to select the better recipient, score that choice on the other two, then exchange halves. Ties keep A. This is a privileged test of repeatable choice value. It does not evaluate an online predictor or estimate fleet throughput.
