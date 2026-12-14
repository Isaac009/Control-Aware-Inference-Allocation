# Proposed protocol | Does the order of two on-time updates matter?

[Research plan and decision rules](RESEARCH_PLAN.md) · [Derivation](README.md) · [Literature and comparators](LITERATURE.md)  
Draft dated 13 December 2026. [Stage 0 timing report](STAGE_A.md) records the subsequent experiments and decision. The numbers below are proposed screening allocations, subject to timing support.

## Evidence available before the new timing study

The prior project note dated 13 December 2026 describes run **task6_study_r9_001**, a single LIBERO-Spatial bowl-to-plate problem under frozen π0.5. It used ten predicted commands, five executed before replanning, a 20 Hz control rate and paused simulated time during inference. Its reported median client round trip of 50.79 ms excludes some processing. It gives neither a tail latency nor a batch profile. There is no timing trace for the new shared server in the supplied study.

I recalculated the following from the linked **task6-crossing-times.csv**. Its 160 distinct triples comprise ten starts (14-23), four decision boundaries and four candidates. All peak displacements agree with the recorded full-episode flag for a strict 5 mm cutoff. The CSV is a derived file. I did not reconstruct the original physics substeps.

| Commands before choice | Branches | Crossed by +5 | By +10 | By +15 | By +20 | Ever | Native successes |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 35 | 40 | 0 | 0 | 0 | 19 | 22 | 40 |
| 40 | 40 | 0 | 1 | 22 | 23 | 23 | 40 |
| 45 | 40 | 2 | 22 | 24 | 24 | 24 | 40 |
| 50 | 40 | 20 | 24 | 24 | 24 | 25 | 39 |

Of the 45 eventual crossings at boundaries 35 and 40, 44 were still within tolerance at +10. The nominal choice produced four compliant successes in ten starts. Looking back across all choices adds two starts to that count, through candidates 1 and 3 on start 23 at boundary 35 and candidate 2 on start 14 at boundary 40. All candidates used the ordinary feedback schedule. These correlations do not measure a causal delay response. The two selected cases cannot supply two independent fleet trials. The planned 64 branches for the separate grant-versus-withhold comparison answer a different question.

Provenance for the two linked inputs, using SHA-256

~~~text
220da857cd2b9b599999bd933863b97e4ff189bef918638bf60a80ccd6e3408f  task6-crossing-times.csv
c333cd23011bca8017e43da5e1c81e62b5cc738b17d742cce93c5693a89f40f2  RESEARCH_DIRECTION.md
~~~

Keep REPEAT6, its criteria and reserved task-6 starts 24-49 untouched. Use fresh tasks and starts outside that study for Paper 2. The prior study's implementation hold remains in place for that work.

## Stage 0 | Verify that the server has a consequential choice

**Question.** Can the same two requests trade distinct usable delivery times without changing their observation, deadline outcome or total work? Check this before collecting paired outcome labels.

1. **Specify the controller.** Use independent workcells, the same policy and action period, one outstanding request per robot and one inference GPU. Record the checkpoint, precision, batch compatibility, hardware, serving stack, transport, simulator clock, action representation, trigger and executor. Use a controlled link first. If the simulator occupies the inference GPU, report that contention and give every method the same arrangement.
2. **Measure the service envelope.** Profile warm and cold service, candidate batch sizes, work already in flight, capture, serialization, upload, queue entry, start/end on GPU, decoding, receipt and first usable command. Synchronize clocks or bound clock error. Separate simulated delay injection from real wall time. Report distributions and calibration by load. Use development traces to select low, contested and saturated workloads. Choose levels before looking at task outcomes.
3. **Check actual eligibility.** When a fresh observation is captured, log the old commands remaining, the earliest replaceable tick and the expiry time. A response received between ticks waits until a legal boundary. A committed prefix can force additional waiting. Define a deterministic tie convention, such as receipt and decoding complete before command latch. Count old commands actually executed rather than rounding the network delay to the nearest period. If different service orders cannot change any command before the next identical trigger, there is no direct handoff effect under that executor.
4. **Keep batching honest.** With two requests, compare joint dispatch, both serial orders and waiting for a compatible batch. If batching removes the conflict, look for natural contention at the last free position in a near-full batch with a second batch pending. Hold the other members fixed for a swap. Allow efficient batching in every end-to-end comparison. Never impose a batch cap of one solely to create the effect.
5. **Quantify opportunity.** Count eligible episodes, same-tick returns, genuine swaps with distinct ticks, expired or rejected requests and episodes with no decision. Separate swaps that preserve both deadlines from unavoidable starvation. Repeat on the workloads the paper intends to cover. Match input sizes and policy settings, then verify that changing batch neighbors or order does not change outputs beyond declared numerical tolerances.

**Eligibility and measurement.** Determine eligibility from the pre-dispatch request, clock, valid buffer and frozen service estimates. Use a common latency allowance that includes scoring. Where clock uncertainty spans a latch boundary, flag the ambiguity and provide bounds for both ticks. Record predicted and actual handoffs separately. Never select cases because a response actually changed a command, the robot survived long enough to use it, or both observed responses happened to arrive on time. Keep misses, identical commands and early terminals in the assigned groups. A separate deterministic timing intervention can isolate a swap within the buffer.

**Decision.** No usable swaps means no case for prioritizing on-time responses in this regime. One feasible slot pair supports a scalar delay-cost rule. A reversal test needs the same two requests to be swappable in both directions under at least two distinct slot pairs. Confirm this by varying the measured residual work at a common decision time, holding the focal inputs fixed. Keep batch sizes, costs and other members fixed within each swap. Three different ticks pooled over unrelated requests are insufficient. An overload-only effect calls for a separate study of admission and fallback.

A scale check is available for the single-swap design. If at most a fraction $f$ of all pairs is eligible, and each affected pair can gain at most two binary completions, the all-pair gain is at most $2f$ per pair, or $f$ per episode, at fixed duration. This loose ceiling assumes no external effects. It is inapplicable when changing one batch changes later opportunities or episode duration.

## Stage 1 | Exchange delivery times in controlled simulation

### Definition of one intervention

At a causal trigger capture observation $o$, the remaining old commands $b[0:L]$, the command clock and all state needed for exact replay. On each independent tape, draw a fresh policy sample $a[0:H]$ and fresh continuation randomness per robot. Share that robot's sample and subsequent tape across its timing arms. This averages over the unseen policy response without letting the scheduler inspect it. Keep robot-specific random streams distinct. For this initial diagnostic use a frozen overlap-and-skip executor as in [MotionServe §3.2](https://arxiv.org/html/2611.30083v1). Handoff time $h$ means execute old indices $0,\ldots,h-1$ and then install new indices $h,\ldots,H-1$. This uses zero-based indices. The first new action at $h$ is $a[h]$, never $a[0]$ replayed late.

For example, after an observation with five old actions remaining at 20 Hz, handoffs at 2, 3 and 4 ticks correspond to 100, 150 and 200 ms at the command boundary. Expiry is 250 ms. This timing diagram is an illustration, not a benchmark. Select the three ticks and supported two-position combinations using Stage 0. If arrival at 2 ticks and 3 ticks leads to the same enforced switch at 4, collapse those conditions.

| Time from capture | [0,50) ms | [50,100) | [100,150) | [150,200) | [200,250) |
|---|---|---|---|---|---|
| Handoff at tick 2 | old 0 | old 1 | new 2 | new 3 | new 4 |
| Handoff at tick 3 | old 0 | old 1 | old 2 | new 3 | new 4 |
| Handoff at tick 4 | old 0 | old 1 | old 2 | old 3 | new 4 |

From the common next capture boundary at tick 5, each branch follows the same specified feedback rule from its own resulting state. For the isolation test, fix the subsequent service delays across matched branches and guarantee buffer coverage by design. Count earlier terminal events immediately. A post-handoff divergence in observation is an intended effect. Use the same subsequent noise by absolute capture slot, independent of which queue position a robot took. Do not replay future actions from another branch.

**Executor sensitivity.** Skipping actions can cause motion discontinuities. Log the handoff jump, velocity changes and policy-validity checks. Repeat the key comparison with a qualified continuity-preserving controller such as [RTC, Algorithm 1](https://papers.nips.cc/paper_files/paper/2025/file/300ccb2187dedd4edcc07f7e76d8e553-Paper-Conference.pdf). When delay changes the generated chunk through a conditioning prefix, regenerate it with matched noise and report a separate policy-plus-timing estimand. A result confined to an unstable splice is inadequate for the main claim.

### Screening design

- **Population.** Proposed starting screen of four task families with two disjoint request pairs per family. Include approach, grasp, transport and placement situations, with clear-space controls. Match each pair within a task and observable phase on period, buffer, expiry and model. Use fresh starts, predeclare the first eligible trigger and log misses. Select neither failures nor observed reversals. This conditional sample checks feasibility. Estimate prevalence from all starts separately.
- **Size.** Eight pairs × two source states × three handoff times × eight independent continuation tapes = **384 single-robot branches**, plus controls. These are 16 states in eight matched pairs. Under the fixed continuation and no cross-robot effects, reuse each robot's three potential outcomes to form the two orders in either workload. Do not count recombinations or folds as independent trials. If separability fails, direct joint paired executions are required.
- **Qualification controls.** Replay a reference twice with identical seeds and a sham order swap that latches on the same tick. Verify snapshot restoration, hidden state, image and action equivalence, terminal semantics, control time, and the first actual command difference. Include an uncongested reference. Failed qualification is an engineering finding. Do not interpret an invalid comparison as a scientific null.
- **Outcomes.** Record native completion $Y$, constraint compliance $U$ and $Z=YU$ through the same episode deadline. Freeze each task's protected objects, legal contacts and tolerances before data collection. Report $Y$ separately and veto deterioration beyond a predeclared acceptable margin. If tasks have no defensible compliance measure, define $Z=Y$ for them in advance and report them separately. No task inherits the old bowl threshold automatically.

### Analysis before training

Use tape indices 1-4 for choosing an order and 5-8 for scoring, then exchange halves. In the fit half select the better order separately for each available pair of ticks and the best single order averaged under frozen workload weights. Use the same fixed tie rule, chosen before looking at outcomes. Evaluate both rules on the other half. Average the two held-out contrasts once per source pair. Display all pair results, signed differences, ties, reversals consistent across halves, gains and harms in native success, and the observed prevalence of each workload. Equal weights can be reported as a balanced diagnostic alongside frequencies from Stage 0.

For one evaluation half, let $J_w(A)$ and $J_w(B)$ be the held-out mean counts for A first and B first under workload $w$. Let $c_w$ be the order chosen for that workload and $c_0$ the single order chosen across workloads using only the fitting half. With fixed weights $\rho_w$ summing to one, report both contrasts.

$$
V_{\rm order}=\sum_w\rho_w\left[J_w(c_0)-\tfrac12(J_w(A)+J_w(B))\right]
$$

$$
V_{\rm timing}=\sum_w\rho_w\left[J_w(c_w)-J_w(c_0)\right].
$$

The first asks if a fixed choice for this pair beats random ordering. The second asks what knowing the available times adds. Their sum compares the timing-dependent choice with random ordering. A replicated reversal requires the same strict preference for A first in one workload in both halves and for B first in the other workload in both halves, or the reverse. If the two halves disagree about which workload favors A, or either choice is tied, the pair does not qualify. Report all ties and disagreements.

These comparisons use privileged branch labels to estimate whether there is any repeatable decision value. They cannot show online predictability. Use all eight pairs for screening only. The [research plan](RESEARCH_PLAN.md) sets out spending decisions for positive, ambiguous and adverse screens. If gains require exploiting a harmful splice, stop that mechanism.

## Stage 2 | Test whether an online method can recover the value

Partition by task, object layout and source episode **before** generating branches. Keep repeated prefixes, neighbors, continuations and their paired partners together. Separate model fitting, calibration, baseline selection and confirmation. A supervised pilot with 16 source states cannot justify a general estimator.

| Comparison | Same resources or inputs to hold fixed | Question answered |
|---|---|---|
| FIFO, round robin, EDF and tuned batch waiting | Workload, trigger, buffer, batch options, service profiles | Is any extra signal needed? |
| Weighted Armory-style lookahead, Kairos-style wait ratio and MotionServe-style slack | Tune weights, horizons and waiting. Try the original trigger in a separate full-system track. | Does a strong serving rule solve the problem? |
| Task/phase staleness model, event priority, predicted failure risk | Current information, time budget and feature cost | Does within-phase delay cost matter? |
| Learned deadline plus weight | Same labels, current features, feasible plans and search. Fit the best single drop in value at a predicted tick. | Does a compact response budget suffice? |
| Direct pairwise order predictor | Same labels, parameter budget, tuning opportunity, timing profiles and queue context including both slots | Does the explicit curve add value over a competent learned scheduler? |
| One global delay difference, a per-tick outcome model, and fitted paired differences | Same paired outcomes, model capacity and candidate plans | Does the shape or the loss function matter? |
| Best tuned joint batch or rate cap | Same hardware, all overhead, no forced serialization | Does efficient serving remove the opportunity? |

For the direct predictor, fit the signed paired count difference using the two request representations and both available times. Enforce antisymmetry by swapping the request order. Evaluate it on the same pair exchanges inside the same batch search. A listwise alternative may score whole plans if comparable training labels exist. Do not compare a queue-informed curve model to a queue-blind neural baseline alone.

**Plan search for a larger live queue.** Seed with the best tuned feasible slack plan, covering the current pending set. Compare same-shape exchanges between its first two batches, leaving other assignments fixed. Score the changed handoff distributions for every affected request. Initially keep batch sizes, start times and total profiled work fixed. This keeps the specific mechanism identifiable. In the full-system track let the base batcher choose the shape each time, then apply exchanges before dispatch. Evaluate changes to batch shape separately with a common planning horizon, explicit service for leftovers and measured downstream cost. Absolute sums over plans of unequal duration alone can favor inefficient plans.

For asynchronous clients define $h_i(s)$ as the first legal tick for robot $i$ given completion in absolute slot $s$, using its capture time, transport delay, command phase and committed prefix. For two absolute slots $s<t$, compare $q_A(h_A(s))+q_B(h_B(t))$ with $q_A(h_A(t))+q_B(h_B(s))$. Average over pre-dispatch service uncertainty and include all affected requests. Do not assume that the two robots share the same tick index. A delayed request whose remaining buffer expires needs a separately scored miss outcome.

Freeze a maximum service gap and a service reliability target from the intended controller and development measurements. Compute the baseline plan first. Apply at most one feasible exchange before its dispatch cutoff, retaining the baseline on ties, missing features, unsupported timing or late scoring. Log any baseline delay from scoring. On an expired response reject obsolete sequence numbers and execute only a previously qualified fallback. Count delay, rejected work, stops and failures. If no fallback is qualified, restrict work to simulation.

## Stage 3 | Confirm the system on one shared inference GPU

**Primary comparison.** Freeze the strongest executable baseline on development data. Compare it with the proposed scheduler in paired, equal-duration fleet runs. Use the same GPU, model, action and safety constraints, exogenous arrival tape, replenishment rule, task mix, reset costs and network conditions. Randomize method order within blocks. Start from identical queues and clock conditions, with any warm-up declared. Let later observations and requests change causally. Replay is a diagnostic, never the primary fleet test.

**Primary endpoint.** Sum unique compliant completions before the end of the window and divide by wall-clock hours with the GPU reserved. Keep all assigned work in the ledger, including jobs that failed before any choice, stalled, timed out, were denied or remained in flight. Prevent easy-job selection by fixing per-robot task streams and reporting completion by task tier. Also report a fixed-cohort analysis through the final deadline.

**Cost and harm.** Report native completion, rescues and spoils where pairing is valid, per-tier and worst-robot progress, longest gap, starvation, missed grants, handoff discontinuity, useful update age and p50/p95/p99 latency. Record batch sizes, GPU busy time, policy calls, discarded results, scoring overhead, CPU time and any second device. Report offline label generation and fitting separately. Additional proposals count against the method using them.

**Uncertainty.** Use independent paired fleet windows with new starting conditions and workloads. Requests sharing a queue are dependent. Estimate paired differences in compliant completions per hour, stratified by load and task mix with weights frozen before confirmation. Resample whole paired windows within strata. Where a workload seed or system session creates dependence across windows, resample the higher-level block and size the study in those blocks. Report task-specific estimates when the task sample cannot support a transfer claim.

**Precision planning.** Obtain the standard deviation $s$ of paired differences from separate fleet feasibility blocks. Let $m$ be the minimum worthwhile gain and $\Delta_{\rm plan}>m$ a plausible alternative, both in compliant completions per hour. For a lower two-sided 95% confidence limit to clear $m$ with about 80% power under a simple paired normal approximation, require $(\Delta_{\rm plan}-m)\sqrt{n}/s\approx1.96+0.84$. This gives $n\approx\lceil[2.80s/(\Delta_{\rm plan}-m)]^2\rceil$ independent pairs. Using the entire planned gain as the denominator would test against zero. Simulate the prespecified stratified analysis on resampled development blocks, include the harm checks and use the larger required design. If the plausible effect does not exceed the margin, reassess feasibility. Do not use the eight screening pairs as fleet estimates.

**Decision rule to finalize before confirmation.** Set the minimum throughput improvement and maximum acceptable native and slow-tier losses from the deployment requirements. Claim practical superiority only when the paired interval clears that improvement and simultaneous guardrail intervals rule out excessive harm. Use a separate equivalence design for claims that alternatives match. If the upper bound excludes worthwhile benefit, simplify or stop. Overlap with both useful and negligible effects remains inconclusive.

**Transfer.** Keep held-out layouts, held-out task families, a second compatible policy, actual inference hardware with simulated arms and simultaneous physical arms as separate claims. A two-arm trial can confirm the handoff mechanism if contention is real. If other clients are emulated, label them and their load. Never describe a trace extrapolation as a physical fleet trial.
