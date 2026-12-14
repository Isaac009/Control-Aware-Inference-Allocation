# Can two robots trade useful update times?

**Paper 2 · Stage A decision · 13 December 2026**  
[Decision rules](RESEARCH_PLAN.md) · [By-load CSV](evidence/by_load.csv) · [Audit and sensitivity results](evidence/stage_a.json) · [Reproduction guide](../README.md)

**Stop the on-time priority experiment for the tested configuration.** In 37 short workloads with one to eight simulated robots, the scheduler saw multiple requests at 375 of 847 dispatches. It never had a pair it could exchange while preserving all deadlines and giving both robots two useful handoff times. The timing limit below explains why. Training a model to choose between those orders would have no opportunity to affect this scheduler.

The question of whether an earlier update improves task success remains open. The runs measured service and control timing. They did not estimate task outcomes, priority reversals or a throughput advantage. No outcome branches, scheduler fitting or comparative fleet trials were started.

## What prevented a choice?

At 20 Hz, the controller asks for a new ten-command chunk every five commands. It keeps executing the previous chunk while inference runs. The response must be ready **strictly before** a latch. For example, a response at 149 ms can replace command 3, while one at 150 ms must wait until command 4. At 200–250 ms the first usable command is at the next capture. The response can still supply the next buffer, but it cannot change motion before that capture. At or after 250 ms the buffer has expired. Each robot has its own capture time.

The primary screen requires two distinct handoff ticks **before the next capture for each robot**, both orders feasible for the whole queue and unchanged batch sizes and work. We examine a one-for-one exchange across the first two batches of the fastest feasible earliest-deadline-first plan. The scheduler can batch all visible clients and can wait up to 0 or 5 ms for a larger feasible batch. A common 0.5 ms planning allowance and 2 ms return allowance enter the timing estimate.

1. Even with zero capture age and zero backlog, the second response must arrive in **less than 200 ms**. Two singleton services take 189.852 ms by the frozen estimates. If either singleton can take the later place, serving them together in 121.889 ms meets both deadlines and finishes sooner. That contradicts selection of two singleton batches by the fastest feasible planner. A client forced to go first by its deadline cannot be swapped.
2. Every other pair of batch sizes takes at least 94.926 + 121.889 = **216.815 ms** before overhead. The optimistic lower bound with the scheduler's allowances is **219.315 ms**. Capture age and residual work can only reduce the time available. Changing the background load therefore cannot create a second usable slot under these estimates.
3. In the logs, **813** plans covered the queue in one batch. Of **34** split plans, **26** predicted at least one missed deadline. In the remaining **8**, no eligible first-batch member could take the later slot while preserving the deadlines. Even relaxing the pre-capture requirement would yield zero deadline-preserving swaps under this frozen plan.

This argument is conditional on compatible requests, the measured service table, fixed controller, fastest feasible planner and the stated exchange. The bound concerns planned service. Actual durations fluctuate.

## What ran

One NVIDIA RTX PRO 6000 Blackwell Server Edition GPU hosted frozen OpenPI π0.5 LIBERO inference and EGL rendering. Separate client processes advanced the LIBERO simulations. A shared host monotonic clock timed local pipe transport, preprocessing, synchronized JAX sampling, decoding and command use. The existing JAX loader restores bfloat16 parameters. The adapter generates float32 noise from per-request integer keys and uses the default ten integration steps. The traces measure host intervals, with transfer and synchronization included in service. They do not isolate GPU kernel time or a physical network.

- **Controls.** On milk, drawer, plate and bottle tasks, replay and a 75 versus 85 ms sham produced identical state paths within each renderer. A 75 versus 125 ms synthetic pulse first changed the command and state at tick 2. All 16 [CPU-rendered steps](evidence/controls_001.json) exceeded 50 ms. The [EGL-rendered steps](evidence/egl_controls_001.json) took 11.88–25.08 ms. We used EGL for the GPU runs. The [initial threaded check](evidence/live_001.json) overlapped physics and inference in all 24 batches, with one overrun in each client-count run.
- **Policy and batching.** [Strict kernels](../runs/profile_001/latency.json) used 32 warm calls at each of five sizes. The [tuned profile](../runs/profile_002/latency.json) used 24 at each size from one to eight. Median tuned service for sizes 1, 2, 4, 6 and 8 was 84.4, 114.1, 147.2, 185.7 and 227.7 ms. The online estimates were frozen from the first 12 warm calls per size. Nearest-rank p95 with 12 samples is the maximum. [The remaining observations](evidence/profile_002.json) were kept separate.
- **Action parity.** Repeat and reversed order matched exactly in the [tuned checks](../runs/profile_002/equivalence.json). Changed neighbors matched for the focal input at intermediate sizes. At the largest size only order changed. Actions from different batch sizes differed from the corresponding singleton by up to 0.006467 in mixed action coordinates. No physical tolerance was established. A future timing-only test should preserve size per robot or prove equivalence for changed sizes.
- **Workloads.** [Sweep 1](evidence/fleet_001.json) used 1, 2, 4 and 6 clients. [Sweep 2](evidence/fleet_002.json) used 3, 4, 5, 6, 7 and 8. Multi-client trials crossed simultaneous or evenly staggered captures with 0 or 5 ms maximum waiting. Each client had 12 planned requests after an initial buffered segment. A missed deadline stopped that client, and other clients continued. Trials used development starts 3 and 4. The earlier controls, profiles and threaded check used starts 0–2 on the same four development tasks. No Task 6 data or reserved starts entered the new runs.

## Measured load and timing

The table groups trials by **starting** fleet size. A clean trial has no late response or step overrun. A tick-5 response was on time for the buffer but could first act at the next capture. Unissued windows are the remaining requests after a client stopped.

| Clients | Clean / trials | Requests | Tick 5 | Late | Unissued | Dispatches | Multiple pending | Useful swaps |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 / 1 | 12 | 0 | 0 | 0 | 12 | 0 | 0 |
| 2 | 2 / 4 | 96 | 0 | 0 | 0 | 83 | 13 | 0 |
| 3 | 4 / 4 | 144 | 8 | 0 | 0 | 109 | 24 | 0 |
| 4 | 6 / 8 | 345 | 52 | 5 | 39 | 185 | 103 | 0 |
| 5 | 0 / 4 | 196 | 43 | 7 | 44 | 100 | 53 | 0 |
| 6 | 0 / 8 | 394 | 124 | 21 | 182 | 176 | 103 | 0 |
| 7 | 0 / 4 | 191 | 42 | 15 | 145 | 95 | 48 | 0 |
| 8 | 0 / 4 | 168 | 31 | 21 | 216 | 87 | 31 | 0 |
| **Total** | **13 / 37** | **1,546** | **300** | **69** | **626** | **847** | **375** | **0** |

[The full table](evidence/by_load.csv) separates waiting and arrival phase. At four clients, waiting up to 5 ms yielded four clean trials with 192 issued requests. Immediate dispatch yielded two clean trials out of four, with 153 issued and five late. Every trial starting with five or more clients lost at least one client. This is a useful transition to revisit in a service reliability study. The short, fixed-order runs cannot establish an optimal wait time or a sustainable capacity.

Of 181 client trials, 112 finished their timing windows and 69 stopped at expiry. These counts describe the test harness. A finished window does not imply task success. There were 2,172 planned requests. Of 1,546 issued, 1,177 changed to a fresh command source before the next capture, 300 reached tick 5 and 69 expired. Physics overlapped service for 1,532 requests. Four of 8,635 robot steps crossed their next scheduled boundary. Only 488 dispatches preceded the first client exit in their trial.

Capture to ready took 168.84 ms at the median, 243.91 ms at p95 and 340.47 ms at p99. The [audit](evidence/stage_a.json) gives each component. The observed opportunity rate was zero in every cell over a combined 123.20 seconds of measured trial time, including the initial buffered steps and final response drain. Supported handoff pairs form an empty set. No population rate or confidence bound follows from these dependent snapshots.

## Did pessimistic estimates hide the opportunity?

**Calibration was imperfect.** Live service exceeded 108 of 847 dispatch budgets. Planning exceeded 0.5 ms twice and return exceeded 2 ms for 12 responses. The estimates should not be interpreted as a calibrated reliability guarantee.

The [sensitivity analysis](evidence/stage_a.json) re-planned each recorded pending queue using the same decision time, deadlines and wait policy. Alternative estimates use all warm measurements or pooled live measurements by size. No live size-7 or size-8 batch was dispatched, so those sizes use the corresponding warm statistic. These are retrospective diagnostics. A changed plan could alter the next queue.

| Service estimate | Lower bound for second response, excluding mergeable singletons | Deadline-feasible candidate pairs | Pairs passing the pre-capture rule |
|---|---:|---:|---:|
| Frozen online table | 219.32 ms | 0 | 0 |
| Warm median | 201.02 ms | 0 | 0 |
| Warm minimum | 186.81 ms | 2 | 0 |
| Live p95 | 236.36 ms | 0 | 0 |
| Live median | 194.58 ms | 2 | 0 |
| Live minimum | 167.40 ms | 4 | 0 |

Every retrospective candidate used a three-client batch followed by one singleton. At least one robot would wait until tick 5 in one ordering. These candidates also change the focal batch size. Counts across rows can refer to the same snapshot.

## Decision and reopening criteria

Keep the efficient batcher as the reference. **Do not spend the 256 or 384 branches on this setting.** An empty feasible set leaves no ordering comparison to label. A larger number of samples from the same frozen timing model cannot fix that constraint.

Reopen the timing experiment if a deployment-relevant change to service or control cadence produces a real pair that can trade two distinct pre-capture times in both orders. First verify the new service calibration, command continuity, work and action parity. A single supported time pair justifies the scalar delay screen. Testing reversals needs the same two requests at matched ages under a second supported pair of times. A study of expiry, admission or fallback would have a separate endpoint and protocol. No fallback or physical deployment was tested here.
