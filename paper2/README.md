# Which robot should get the earlier policy update?

**Paper 2 • Control-Aware Inference Allocation for Shared Robotic Foundation Models**  
14 December 2026 | Single shared inference GPU | [B1 phase and starvation study](b1/README.md) · [B0 overload allocation](b0/README.md) · [Stage A timing results and decision](STAGE_A.md)

**Start with the [research plan](RESEARCH_PLAN.md) and [six-section summary](output/pdf/research-direction.pdf).**  
[Worked example](output/pdf/paper-2-brief.pdf) · [Review of 20 primary papers](LITERATURE.md) · [Study protocol](PROTOCOL.md)

## Decision

**[B4 decision](b4/README.md).** Keep fixed batching as the research reference. Two-batch scheduling reduced lost updates to 4.01% but exceeded the four-loss ceiling twice. The guard stayed within that ceiling and failed the slower-group comparison. [Independent review](b4/REVIEW.md) · [Rebuild B4](b4/REPRODUCE.md)

**[B3 decision](b3/README.md).** Advance proactive batching for timing tests. It lost 4.51% of updates versus 7.31% for fixed and 11.85% for calendar batching. The native task-rate claim failed. Check long outages and service variability before training. [Independent review](b3/REVIEW.md) · [Rebuild B3](b3/REPRODUCE.md)

**[B2 update](b2/README.md).** Close this six-client workload for learned priority. The updated timing profile reduced the loss rate in every paired cell. B3 tested whether earlier dispatch planning could prevent tight queues. [Independent review](b2/REVIEW.md) · [Rebuild the evidence](b2/REPRODUCE.md)

**B1 update.** The deadline rule and contact priority each scored 56 of 56 possible completions in the single-denial screen. The timing challenge found that a larger batch often met every deadline. Hold training and test for persistent contention before investing further. [B1 results](b1/README.md) · [Independent challenge and checks](b1/REVIEW_RESULTS.md)

**Stage A update.** The measured 20 Hz setup offered no qualifying on-time exchanges after batching. Stop the timing-only priority study in this configuration. The proposal below defines the hypothesis that remains open. [Evidence by load](evidence/by_load.csv) · [Reproduction guide](../README.md)

Start with **two robots that both receive an update on time**. If the robot closing its gripper gets the new command 100 ms earlier, does the pair complete more tasks than if the robot reaching across the table gets it first? When the queue grows, could the answer reverse for the very same two requests?

I recommend studying this before training a scheduler. It gives Paper 2 its own scientific question. Each robot can use a single frozen policy sample. The main experiment requires neither a bank of alternative approaches nor a positive result on Paper 1's candidate-ranking hypothesis. In a separate extension, a robot can change its initial action in response to a reservation. That stronger claim still requires evidence about action choice.

**Proposed paper title**  
*Who Should Replan First? Learning the Cost of Delayed Feedback for Robots Sharing a GPU*

### Working abstract for a proposal

Several robots can receive fresh action chunks before their buffers empty and still differ in how much a delay matters. We propose to estimate the change in task completion caused by moving a policy response between feasible control ticks. A scheduler combines these estimates with measured batch latencies to decide which requests to serve together. We will first exchange the delivery times of two matched requests while holding the proposed actions, total inference work and deadline outcomes fixed. We will then compare decisions on unseen starts against calibrated deadlines, task-sensitive lookahead and a direct learned priority rule. The primary deployment test will count successful, compliant completions per wall-clock hour on one shared inference GPU. The study will establish whether control outcomes contain scheduling information beyond the time left in an action buffer, and where that information is too small or too costly to use.

## Why this claim is narrower than the project title

| Existing result | What it rules out as a stand-alone contribution |
|---|---|
| [Armory, Eqs. 10-13 and Fig. 4](https://arxiv.org/pdf/2608.00337) weights executed robot time and measures physical fleet output. | A weighted queue, buffer tracking or a throughput comparison against earliest deadline first (EDF) alone. |
| [MotionServe, §§3.2-3.3 and Table 4](https://arxiv.org/html/2611.30083v1) chooses observation timing from motion and uses remaining slack in batching. | Combining motion awareness, action overlap and batching. |
| [XInfer, §§2.3 and 6.3](https://arxiv.org/html/2611.14969v1) accepts a budget per request and tests budgets derived from gripper events. | Changing priority during contact or predicting a deadline from task phase. |
| [VLALagBench, §5](https://arxiv.org/html/2611.03103v2) calibrates task and policy sensitivities to staleness and idle time. | Predicting success from average latency or choosing one horizon per task. |
| [DeepCAS](https://arxiv.org/pdf/1803.02998), [time-utility scheduling](https://doi.org/10.4230/LIPIcs.ECRTS.2025.17) and [SneakPeek, Eq. 2](https://joelwolfrath.com/files/papers/2025/sneakpeek.pdf) cover control-aware learning, utility as a function of response time and content-dependent inference utility. | Claiming that learning priorities or maximizing time-dependent utility is new. |

**Falsifiable claim.** In independent manipulation workcells with a shared inference queue, a request's current observation and buffered motion predict the *incremental* benefit of delivering its next action update at one feasible tick instead of another. Using these estimates to assign batch positions increases completed work relative to the strongest tuned alternative on the same GPU, while respecting the same service constraints. A practical test must count the cost of computing the estimates.

## The distinction that makes the study informative

Consider an observation captured after command five of a ten-command chunk. At 20 Hz, the five remaining commands last 250 ms. A response arriving after two, three or four additional commands could still change the robot's motion before the buffer runs out. These illustrative ticks require timing qualification. The server cannot read the future action chunk to prioritize the request for generating it.

Let $x_i$ include only robot information available before dispatch. Let $h$ count how many old commands have executed since capture when the new chunk can first be installed. Let $Z_i=1$ if the task finishes by the fixed horizon and respects the prespecified physical constraints. For a fixed executor and continuation rule $\pi$, define

$$
q_i(h)=\mathbb E[Z_i\mid x_i,\operatorname{do}(\text{handoff at }h),\pi].
$$

The intervention holds observation time fixed. It measures the consequence of when the returned plan takes over, including the old actions executed in the meantime and the resulting state. It does not isolate perception quality or the effect of sampling a newer observation. No assumption of monotonically better outcomes with earlier replacement is needed.

### Two robots, two positions

For two available handoffs $u<v$ and two exchangeable requests, the expected advantage of giving A the earlier one is

$$
D_{uv}=[q_A(u)-q_A(v)]-[q_B(u)-q_B(v)].
$$

This follows by subtracting $q_A(v)+q_B(u)$ from $q_A(u)+q_B(v)$. The result requires each robot's expected outcome to depend on the assignment through its own handoff given the fixed continuation. Additivity of expected counts does not require statistically independent noise. If the swap also changes other robots' service or the future queue, evaluate the full schedule.

**Two ticks only identify a single score.** For one fixed pair of ticks, the largest signed difference gets the earlier slot. Failure risk alone cannot tell us which robot benefits. Two ticks also cannot show why a more detailed time model is needed.

### When three positions can expose a change in order

The same pair of requests must be able to trade places under at least two distinct timing conditions. Three timestamps collected from unrelated pairs cannot establish a reversal. Hold the states and ages at the decision fixed and vary the residual work already on the GPU. Use only timing conditions supported by measured service. An isolated injected-delay result establishes sensitivity to timing. A live scheduling claim additionally requires those interventions to be feasible on the server.

These probabilities are **invented to demonstrate the test**. All six deliveries are within the buffer. Both requests have the same action period, ready time and expiry. Each workload offers two slots to exchange.

| Request | Handoff after 2 ticks | After 3 | After 4 | Loss from 2 to 3 | Loss from 3 to 4 |
|---|---:|---:|---:|---:|---:|
| A | 0.80 | 0.79 | 0.54 | 0.01 | 0.25 |
| B | 0.91 | 0.76 | 0.74 | 0.15 | 0.02 |

- With ticks 2 and 3 available, serve **B first**. The expected count is 1.70 versus 1.56.
- With ticks 3 and 4 available, serve **A first**. The expected count is 1.53 versus 1.30.
- With both workloads equally likely, choosing by the available times yields 1.615 expected completions per pair. The best order that ignores those times yields 1.545. The difference is 0.070 completions per pair.

For a *fixed pair of requests*, let $w$ index feasible two-slot workloads with weights from a declared workload distribution. Write $D_w$ for the order advantage. The value of seeing the available positions compared with always using the better fixed order for this pair is

$$
G=\tfrac12\left(\mathbb E_w|D_w|-|\mathbb E_w D_w|\right).
$$

To see this, express each workload's better result as the mean of its two orders plus half their absolute difference. Apply the same identity after averaging to get the best fixed order. The mean terms cancel. Positive $G$ requires opposite strict preferences with positive probability. If all curves have a common monotone shape with one positive scale per robot, the ordering cannot flip. A learned deadline with a weight, or a scalar ranker that sees the current queue, **can** flip. The experiment must compare them directly.

Compute choices and scores on independent draws. Maximizing noisy means and evaluating them on the same data inflates both the estimated gain and apparent reversal rate. A cross-fitted decision comparison can be negative. It estimates the value achieved by a limited-data selection rule, not the exact population quantity above.

## Proposed method

~~~mermaid
flowchart TD
  subgraph Offline
    X[Qualified simulator checkpoints] -->|identical capture, buffer, draw, varied handoff tick| Z[Terminal success and compliance]
    Z -->|observed outcomes at tested ticks| Q[Fit and calibrate a small outcome model]
    T[GPU and transfer profiles] -->|batch size, backlog, returns in ms| P[Fit handoff-time distributions]
  end
  subgraph Online
    R[Robot request] -->|current state and remaining old commands| V[Predict success by handoff tick]
    Q -->|frozen weights| V
    R -->|timestamp, expiry, model and payload| S[Enumerate feasible batch plans]
    P -->|tick probabilities per plan| S
    V -->|per-request outcome table| S
    S -->|first selected batch| M[Frozen VLA on one GPU]
    M -->|versioned action chunk| E[Execute aligned suffix at a valid boundary]
    E -->|new state, buffer and clock| R
  end
~~~

**Robot inputs.** Start with current proprioception, gripper state and change, progress, the old buffered commands, their speed and direction changes, recent state differences, and task information available to the controller. Compare a task/phase-only predictor. Add image features only if they can be obtained before dispatch with their full cost charged. The new policy's latent features, its returned commands, simulator object positions, future frames and future queue arrivals are unavailable to the online score.

**Outcome model.** Use a small shared network with one output per qualified handoff tick. Fit binary cross-entropy on the observed joint labels with equal weight per source start, averaging across matched draws. Retain a separate native-success output for diagnosis. Compare a regularized logistic regression with state-by-delay interactions and a direct regressor on paired outcome differences. Calibrate on separate starts. Match feature, label and tuning access. Do not force a delay penalty or monotonicity. If only relative differences are reliable, anchor all scores to a common reference tick per request.

**Service model.** Build empirical distributions of time to usable handoff for each permitted batch plan from timestamped traces. Include work in flight, queue delay, capture age, dispatch overhead, inference, return, decoding, command boundaries and committed prefixes. Estimate the joint timing distribution for co-batched requests when checking joint constraints. Do not score using the realized future latency. Verify calibration for both dispatched and alternative plans through controlled profiling. Unsupported combinations revert to a tuned slack policy.

**Dispatch.** For a small fleet, compare short plans $S$ that cover the same pending set, initially one combined batch and both legal serial orders. Let $p_i(h\mid S)$ denote the predicted probability of each handoff. Under a common horizon select a feasible plan maximizing

$$
\widehat J(S)=\sum_{i\in\mathrm{pending}}\sum_h p_i(h\mid S)\widehat q_i(h).
$$

A feasible plan respects model compatibility, memory, outstanding work, maximum service gap and a predeclared tail-risk limit. Include an explicit late/fallback outcome for residual misses, with supported labels or conservative bounds. Never silently renormalize after dropping missed responses. Dispatch only the first batch and reconsider when service changes. If every plan fails the limits, use the qualified overload rule and record the failure. The [protocol](PROTOCOL.md) defines the separate test for unequal plan durations.

This score is exact for the stipulated one-decision model with calibrated conditional means and no other schedule effects. Repeated arrivals, changes in batch efficiency and outcome-dependent future demand make it a heuristic in a live fleet. The sum can count the same episode's prospective success again at later decisions. Count each terminal completion only once in the evaluation. No global optimality or safety guarantee follows.

## Where the original action-selection idea fits

If the fleet result survives, test whether a response reservation should change the initial approach. The server must announce the commitment **before** the robot selects a prefix. Let $p_i(h\mid g)$ describe achieved handoff times, including misses, for a grant $g$. For a candidate $k$ with conditional value $q_i(k,h)$, choose

$$
k_i^*(g)=\arg\max_k\sum_h p_i(h\mid g) q_i(k,h).
$$

This expression assumes candidate-independent service timing within a grant. Condition on $k$ as well if it changes future request timing. Maximizing separately after observing the realized delay would give the robot hindsight. A useful test compares grant-aware and grant-blind choices on the same randomized reservations and bank, charging every proposal and miss. Replacing two certain service times with a distribution is only worthwhile if imperfect reservations alter decisions and outcomes. The primary scheduling study has no advance grant and no such claim.

## What a result would mean

| Evidence | Defensible interpretation |
|---|---|
| Equal service times at the actuator, or no feasible swaps after efficient batching | This workload gives service order little opportunity. Improve timing characterization or end this route. |
| Earlier service matters, but priorities rarely reverse | Use a simpler estimate of delay cost or a learned deadline. A scheduler can still help. |
| Order reverses, but an equally informed direct scorer matches the curve | Keep the empirical finding. Drop claims that the explicit table is necessary. |
| Pilot differences vanish after the cost of scoring, or harm the slowest tier | No fleet efficiency claim under this resource budget. |
| Held-out, within-phase effects translate into more compliant work on a live GPU without unacceptable harm | A candidate robotics systems paper. Reserve claims about physical fleets for simultaneous physical trials. |

The immediate decision is whether **realistic batching leaves any meaningful timing choice**. [Stage 0](PROTOCOL.md) addresses that question before any training investment.
