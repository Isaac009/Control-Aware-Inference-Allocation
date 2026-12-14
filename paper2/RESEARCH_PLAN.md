# Control-Aware Inference Allocation for Robots Sharing a GPU

**Paper 2 · Research plan · 13 December 2026**  
[Two-page summary](output/pdf/research-direction.pdf) · [Detailed protocol](PROTOCOL.md) · [Mathematical formulation](README.md) · [Literature review](LITERATURE.md)

## Research Direction

### 1. Motivation

Two robots share a GPU. One is closing its gripper around a carton. The other is carrying a bottle toward a rack. Both have enough commands buffered to keep moving until the next policy update. A scheduler can meet both deadlines and still deliver the update too late to correct the grasp.

Even if one robot is more likely to fail, an earlier update might do little to help it. The useful question is how many failures the scheduler can prevent by giving one robot the earlier slot. The answer may change as the queue grows.

**Central question.** When both robots can receive their updates on time, can we predict which robot benefits more from going first and use that prediction to complete more tasks per hour on the same GPU?

### 2. Idea

Estimate the probability of successful, compliant completion for each time when the next policy update could take control. A **handoff** is the first control boundary at which the robot can use the new command. A response can arrive earlier and still have to wait behind already committed commands.

For request $i$, let $q_i(h)$ be the expected terminal outcome if the new plan takes over at control tick $h$. The **cost of delay** between two feasible ticks $u<v$ is

$$
C_i(u,v)=q_i(u)-q_i(v).
$$

For two interchangeable requests with the same clock, assign the earlier slot to the larger signed cost. If A loses 2 percentage points of completion probability and B loses 12, B first buys 0.10 expected completions for the pair. This is illustrative arithmetic. An earlier handoff can also interrupt a useful motion, so the estimate can be negative.

**Hypothesis.** For the same two requests, a short delay may matter more to the grasping robot, whereas a later delay may matter more to the placing robot. If this reversal is repeatable, knowing which slots are available could improve the order. A direct priority model with access to the queue could learn the same decision. It is a primary competitor.

The first study changes only the timing of one update per robot. It uses a single policy sample per request. If successful, a later study can ask whether telling the robot about a reserved slot before it selects its current action adds value.

### 3. Planned Contributions

1. **A controlled test of service order.** Exchange two feasible update times between matched requests while preserving observations, inference work and deadline status. Measure the effect through the end of the task.
2. **A scheduler that predicts the cost of waiting.** Learn from paired simulator outcomes and combine the prediction with measured service times. Test whether the explicit timing model adds value over learned deadlines and a direct prediction of which robot should go first.
3. **A closed-loop fleet evaluation.** Measure completed work, task failures and service to the least-served robots under a fixed GPU budget. Release the workload definitions, timing records and evaluation procedure with any eventual results.

### 4. Environment

Use independent LIBERO manipulation environments served by one frozen π0.5 vision-language-action policy on one inference GPU. Start from the earlier project's 20 Hz controller with ten predicted commands and a request after five. Requalify this configuration with physics advancing while the GPU runs. Keep one outstanding request per robot.

Start with one client for calibration, then two clients, then increase load until there is natural competition for a batch position. Let efficient joint batching compete throughout. Keep simulation compute separate from inference where possible and report all devices. A live GPU serving simulated robots is a distinct evidence level from simultaneous physical arms.

### 5. Experiments

1. **Validate execution.** Reproduce the same initial state and action stream, verify command timing and run a sham swap in which both responses reach the same control tick.
2. **Establish that order can matter.** Measure how often the scheduler can exchange two distinct handoff times while both robots retain valid commands. Identify whether the same pair can trade places under two feasible queue conditions.
3. **Measure the effect.** In a proposed 384-branch screen, compare two orders on matched continuations. Separate the value of choosing a good fixed order from the additional value of adapting to available times.
4. **Train and compare.** Use fresh starts to train the predictor. Compare it against the best tuned serving rule, failure risk, a learned deadline plus weight, and an equally informed direct priority model.
5. **Confirm and generalize.** Run paired fleet workloads with continuous physics on the shared GPU. Separately test unseen layouts, new tasks, a second compatible policy and physical arms if available.

### 6. Evaluation

- **Primary outcome.** Unique tasks completed within their physical constraints per wall-clock hour on one reserved inference GPU. Count the time spent scoring, waiting, resetting and recovering from failed requests.
- **Mechanism.** Estimate the gain over random order and the additional gain over the best fixed order chosen on separate draws. Report repeatable reversals, ties, rescues and newly caused failures.
- **Reliability and service.** Report ordinary task success, constraint violations, starvation, longest service gap, tail latency and worst-group progress. Give 95% confidence intervals based on independent paired fleet runs. Account for every assigned job.
- **Decision.** A useful result must improve completed work by a prespecified practical margin while keeping losses in task success and service to slower robots within agreed limits. Distinguish an invalid test, an inconclusive interval and evidence against a useful gain.

---

## Execution plan

**Current status.** [Work package A](STAGE_A.md) found no qualifying on-time exchange in the tested configuration. The conditional studies below remain unrun. The earlier 160 single-robot branches used one feedback schedule and cannot identify what an earlier update would have changed. The prior repeatability protocol and reserved task-6 starts are unchanged.

### Work package A · Find the possible exchanges

**Deliverable** — a timing report giving the number of real scheduling choices per hour, by load, plus a list of supported handoff pairs.

1. Freeze a versioned environment manifest, action representation, valid executor, command latch rule, network, timeouts and task constraints. Check that simulator and inference clocks advance independently. A paused world cannot establish fleet performance.
2. Measure batch runtime, transfer, decoding, committed prefix, first usable command, buffer expiry and clock uncertainty. Validate traces with an identical replay, same-tick swap and deliberately different handoff. Use the changed command as a diagnostic. Retain all assigned cases in analysis.
3. Tune joint batch waiting and a slack-based scheduler. Increase the number of clients in a geometric sweep, then resolve the transition around the first load with contention. Include staggered and burst arrivals. Freeze low, contested and overloaded workloads from timing records before examining task outcomes.
4. Record both orders with identical batch sizes, other members and measured work within a prespecified tolerance. Under a second measured background workload, hold the two requests and their ages fixed and check support again. Include the cost of the priority calculation. Select eligibility before dispatch.
5. **Screen for economic relevance.** For a static one-swap-per-pair cohort with $f$ of pairs eligible, no more than $f$ extra completions per assigned episode can come from the swap. If this bound is below the required improvement, stop that cohort study. The bound does not apply to repeated scheduling with changing arrival times.

| Timing result | Next decision |
|---|---|
| Joint batching or a fixed prefix eliminates useful exchanges | End this on-time allocation study for that workload. Report how much capacity removes the conflict. |
| Only one exchangeable pair of times per request pair | Test a scalar cost of delay. With the same eight pairs and eight draws, two times require 256 branches. |
| The same requests can exchange times in two contexts | Run the reversal screen. Two overlapping time pairs need three unique ticks. Disjoint pairs need four and therefore 512 branches under the same assumptions. |
| Only missed deadlines can change behavior | Treat overload management as a different question requiring separate evidence. |

### Work package B · Measure whether the choice changes outcomes

**Deliverable** — a paired outcome table with one row per matched pair and queue condition, plus branch-level provenance.

Choose four development tasks from the [official LIBERO task map](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/master/libero/libero/benchmark/libero_suite_task_map.py). Confirm checkpoint compatibility and productive baseline movement without inspecting any order effect. Pin the local task definition and starting-state hash. If a task fails qualification, document the reason and choose a prespecified replacement from the same family before branching.

| Development task | Why include it | Candidate observable trigger for the second pair |
|---|---|---|
| Pick up milk and place it in the basket | Grasp and transport | First buffered gripper-closing command |
| Open the middle drawer | Sustained contact with an articulated object | First sustained pulling motion after gripper closure |
| Push the plate toward the stove | Contact without a required grasp | First sustained forward push in the buffered motion |
| Put the wine bottle on the rack | Precise placement | First buffered release after transport |

For each task use two disjoint pairs of starts. Draw the first pair at an early request with valid buffers. Draw the second at the task-specific trigger. Freeze the command thresholds, coordinate frame and eligibility window on calibration traces. Match within phase. Use only observed state and buffered actions for triggering. Assign start IDs in advance, log every trigger miss and report conditional coverage. Eligibility for the pilot does not define the fleet population.

**Proposed screen** — 4 tasks × 2 pairs × 2 robots × 3 handoff times × 8 fresh draws = **384 single-robot branches**, plus qualification and continuity controls. These are 16 source states in eight pairs. Reusing labels to score both service orders is valid only for separate workcells under fixed subsequent service. If the other client or later queue changes, use a joint intervention and revise the budget.

For each draw, sample a fresh response and subsequent random sequence per robot. Hold them fixed across that robot's timing arms, then let each branch observe its own resulting state. Choose orders on draws 1-4 and score them on draws 5-8, then exchange halves. Retain the same tie rule. Repeat the key test with a controller that preserves motion continuity. Record any discontinuity at the handoff.

**Proposed spending rule.** For escalation to a larger timing-model study, require replicated reversals in at least two disjoint pairs across two task families, positive average held-out timing gain and no evidence that an invalid splice explains the result. Both halves must favor the same robot under each workload and switch their preference between workloads. Ties do not qualify. This modest replication requirement prevents one selected episode from motivating model training. It guides spending only. If a fixed ordering helps but timing adds little, develop the scalar model. If only one pair reverses, repeat on fresh pairs in that family before making a broader claim. If neither comparison is promising, pause model investment and report the uncertainty. Never treat eight pairs as confirmation.

### Work package C · Learn the decision from deployable inputs

**Deliverable** — a frozen predictor, service model, fallback rule and winning baseline, with an offline comparison on unseen starts.

- **Data.** Split by task, layout and source trajectory before collecting branches. Separate fitting, calibration, baseline selection and confirmation. Keep every descendant and matched partner together. Exclude the screening starts from confirmation. Increase development data in fixed batches using held-out learning curves and paired uncertainty to decide whether more labels are justified.
- **Inputs.** Current robot state, recent motion, gripper state, old buffered actions, task context and timing metadata. Exclude the not-yet-generated response, unseen policy features, future service times and simulator-only state. Include any visual encoder time in the deployment cost.
- **Prediction.** Fit a regularized logistic model with delay interactions first. Compare a small shared network with one terminal outcome per feasible tick and a direct regression on paired gain. Fit and calibrate on separate groups. Report calibration by tick and the actual held-out value of the chosen order.
- **Dispatch.** Begin from the best feasible baseline plan. Compare one exchange between its first two batches. Map absolute completion times to each robot's own usable ticks. Integrate predicted outcomes over measured service uncertainty, including misses. Keep the original order on a tie, unsupported input or scoring timeout. Log how often the rule abstains.
- **Attribution.** Hold the trigger, executor, feasible exchanges and batch shape fixed for the scheduler-only comparison. Then let full systems optimize their own triggers and batching. Match training labels, inputs, search budget and tuning opportunities for the direct queue-aware ranker. Report any adapted baseline as an adaptation.

| Competing explanation | Required comparison |
|---|---|
| Avoiding starvation is sufficient | Earliest deadline first, tuned slack batching and [Armory-style weighted lookahead](https://arxiv.org/pdf/2608.00337) |
| A better observation trigger explains the improvement | Same trigger across schedulers, then [MotionServe-style motion timing and batching](https://arxiv.org/html/2611.30083v1) |
| Contact phase or task identity suffices | [XInfer-style changing budgets](https://arxiv.org/html/2611.14969v1), gripper events, and a [task-specific staleness model](https://arxiv.org/html/2611.03103v2) |
| A smaller learned rule captures the effect | Scalar delay cost, predicted failure risk, learned deadline plus weight and a direct pairwise order predictor |
| The estimate costs more than it saves | Measure end-to-end scoring latency and compare against the strongest full system without artificial serialization |

Advance only if the chosen rule beats a useful simpler alternative on fresh data and can finish before the dispatch cutoff. A deadline or direct ranker that performs equally well at lower cost becomes the preferred method. A claim of equivalence needs its own prespecified margin and adequate precision.

### Work package D · Confirm the fleet result

**Deliverable** — a preregistered comparison, a complete run ledger and a throughput-versus-service figure with uncertainty.

1. From separate development fleet runs estimate variability, choose one primary comparator and freeze the mix of loads and task groups. Freeze window length, hardware, policy, model weights, batch rules, minimum worthwhile gain, maximum acceptable harm and stopping rule. Record absolute units and rationale for each margin.
2. Use independent paired fleet windows. Randomize execution order within a block, restore the starting workload and give both methods the same external task streams and reset policy. Allow later requests to change with the robot's behavior. Count work still pending at the deadline separately and give it no completion credit.
3. Size the study to clear the positive practical margin, using the [precision calculation in the protocol](PROTOCOL.md). Power native-success and worst-group checks separately. Use the largest required design. A fixed number of training seeds cannot substitute for independent fleet replication.
4. Estimate paired differences and 95% intervals by resampling independent workload blocks. Freeze the primary comparison. Use simultaneous bounds for the prespecified harm checks and Holm adjustment for secondary confirmatory comparisons. Report task-specific results even when the average is positive.
5. Evaluate held-out layouts first, then entire new task families and a second compatible policy in distinct tests. Label hardware inference, emulated background clients and physical robots separately. A physical fleet claim requires simultaneous physical clients.

**Setting the practical margin.** Express the smallest useful gain in extra compliant jobs per GPU-hour. If development costs the equivalent of $B$ completed jobs and the expected deployment lasts $H$ GPU-hours, the amortization threshold is $B/H$ jobs per GPU-hour. Use the larger of that threshold and the minimum operational improvement. Include online overhead in the measured rate only once. If deployment volume is unknown, report break-even hours at several plausible gains and choose a primary workload before confirmation. Record separate limits on native-success loss in percentage points and per-group throughput loss in jobs per hour. These inputs remain open until deployment requirements and pilot variability are available.

| Final result | Interpretation |
|---|---|
| Lower confidence limit exceeds the practical gain and all harm bounds pass | Support the deployment claim for the measured workload. |
| Improvement comes entirely from better batching, or a simpler model matches within margin | Narrow the contribution and adopt the simpler system. |
| Upper confidence limit excludes a worthwhile gain, or a harm limit is clearly exceeded | Reject deployment for that regime. Record the limiting condition. |
| Intervals include both negligible and useful effects | Inconclusive. State how much precision is missing. |
| Broken clocks, failed restoration, leakage or incomplete accounting | Invalid test. Repair and repeat before scientific interpretation. |

### Records required before a results claim

Every reported measurement should be generated by a versioned analysis script from an immutable run manifest. Produce the following artifacts for experiments that pass the preceding decision rule.

| Record | Minimum contents |
|---|---|
| Study manifest | Code and checkpoint hashes, task definitions, split IDs, seed scheme, workload weights, control period, hardware, budgets, margins and exclusions |
| Timing trace | Robot, job and request IDs, capture, queue, batch, GPU, receipt, decode, command latch, buffer expiry, choice, alternatives and fallback |
| Branch outcomes | Source state, pair, workload, draw, assigned and actual handoff, first differing command, terminal result, compliance and missing-data reason |
| Fleet ledger | Every assigned job, outcome, tier, terminal time, cost, missed service, rejection, reset and unfinished work |
| Results tables | Script and input hashes, independent sample counts, paired effects, uncertainty and all exclusions by reason |

**First action completed.** [The map of legal exchanges](evidence/by_load.csv) and [analysis](STAGE_A.md) document the decision on further scheduler development.
