# Can a shared GPU avoid future contention by waiting now?

**Paper 2 · B3 development study · 14 December 2026**  
[Protocol](PROTOCOL.md) · [All 48 trials](trials.csv) · [Decision data](decision.json) · [Independent review](REVIEW.md) · [Reproduce](REPRODUCE.md)

**Advance proactive dispatch to a follow-up timing study.** It lost **4.51%** of issued updates, compared with **7.31%** for fixed batching and **11.85%** for calendar batching. The reduction held in both processes and after omitting any one block. The largest gain came when robots requested service in two groups.

**The evidence does not establish a task-rate advantage.** Proactive completed 92 of 96 assignments versus 89 for each baseline. It tied calendar in the first process, and removing block 10 erased the entire completion gain over fixed. It also had a run of eight consecutive lost updates. Fixed's longest run was four. Keep training and deployment on hold.

## 1. Motivation

[B2](../b2/README.md) found tight queues that an offline planner could have avoided under median timing assumptions. An online server sees only requests and notifications received so far. Launching now can leave too little time for the next group. Waiting can fill a batch or consume the slack needed by the oldest request. We tested whether the server can anticipate that tradeoff using known client periods.

## 2. Scheduling rule

All arms use the [same B1-derived p95 service estimates](../b2/profiles.json), 0.5 ms for planning and 2 ms for delivery. They maximize visible admissions, minimize service work and use earlier deadlines to break ties. The server runs only the first chosen batch, then replans. New arrivals and client exits interrupt a wait.

* **Fixed** collects requests for up to 5 ms when the deadline permits.
* **Calendar** is B0's existing rule. It can wait for releases within 50 ms of the oldest pending capture, allowing 15 ms for enqueue.
* **Proactive** forecasts the next unseen request from each eligible client before the oldest pending expiry. It compares launching immediately with waiting for a larger batch. It scores each option together with a possible second batch, preferring more timely grants, less service work, more slack and earlier launch. It preserves the fixed wait as a floor. Only visible inputs can be admitted.

The [scheduler](../../b3/plan.py) uses timing headers, announced periods and observed exits. It has no future observations, measured future jitter, task labels or policy scores. Calendar and proactive differ in multiple details, including their treatment of clients that have finished. The comparison tests the whole rule.

## 3. Evidence and decision criteria

The [protocol](PROTOCOL.md) and launcher were hashed before trials. We required at least a 0.5 percentage-point pooled reduction in lost updates against each baseline, a positive reduction in each process, in at least three of four blocks and after each block omission. Consecutive outage onsets per issued request could not increase. Proactive late replies had to remain at or below 1% of issued requests and pooled native completions could not fall. These are development thresholds.

The [independent checker](referee.py) derives the timing curve from prior dispatches and rebuilds the queues, controllers and metrics from raw traces without importing the project implementation. The [main analysis](../../b3/decision.py) checks agreement on every comparison and decision criterion, including those that failed. All **5,218** logged evaluations, including waits, were reconciled. Both analyses found all eligible latches occurred at the first usable tick. No trials were excluded.

## 4. Environment

Six independently paced LIBERO simulations shared one NVIDIA RTX PRO 6000 Blackwell Server Edition, GPU 7, with EGL rendering and tuned frozen π0.5 inference. Each client executed at 20 Hz and requested an update every five commands. A late reply is one received at or after the 250 ms expiry. The previous chunk provides up to five buffered commands. If it runs out, the robot holds its gripper signal and commands zero relative motion.

We used the milk, drawer, plate and bottle development tasks with 24 distinct task and start pairs across blocks 9–12. Each block ran both even spacing and two groups of three separated by one 50 ms tick. Each process shared initial actions across methods within a block. The second process reversed the full order. The four blocks are the relevant units of variation. The 96 assignments per rule reuse starts 28–35 across the four tasks. Task 6, reserved data and the policy weights were untouched.

## 5. Experiments

### Lost updates and consecutive starvation

| Observed quantity | Fixed | Calendar | Proactive |
|---|---:|---:|---:|
| Issued / possible | 2,735 / 4,608 | 2,860 / 4,608 | 2,615 / 4,608 |
| Unissued after stopping | 1,873 | 1,748 | 1,993 |
| Denials / late replies | 195 / 5 | 302 / 37 | 109 / 9 |
| **Lost / issued** | **200 / 2,735** | **339 / 2,860** | **118 / 2,615** |
| Loss runs / right-censored | 141 / 2 | 216 / 3 | 86 / 2 |
| Runs of at least two losses | 45 | 69 | 14 |
| Consecutive runs per 100 requests | 1.65 | 2.41 | 0.54 |
| Longest observed run | 4 | 8 | 8 |
| Fallback commands | 899 | 1,449 | 508 |
| Overruns / command steps | 2 / 13,974 | 6 / 14,604 | 3 / 13,355 |

The tradeoff against fixed matters. Proactive had fewer denials and fewer runs of repeated loss, but more late replies (0.34% versus 0.18%). Its eight losses in a row occurred for robot 4 on the milk task in block 12, spread arrivals, first process, starting at window 16. That robot eventually succeeded. The design limited the frequency of repeated outages and placed no limit on their length. [Controller and streak audit](fleet.json) · [Independent reconstruction](referee.json)

![Timing gain and change in native successes against each baseline, by process, arrival pattern and block](comparison.svg)

| Loss rate | Fixed | Calendar | Proactive |
|---|---:|---:|---:|
| First process | 9.10% | 12.30% | 5.77% |
| Reverse order | 5.42% | 11.39% | 3.17% |
| Even spacing | 7.07% | 9.18% | 6.08% |
| Two groups | 7.54% | 14.31% | 2.93% |
| Same 2,384 issued indices across arms | 195 losses | 335 losses | 115 losses |
| Same 1,995 whole windows before first exit | 157 losses | 298 losses | 100 losses |

Proactive improved on fixed in three blocks. In block 12 it lost 8.15% versus 7.66% for fixed. The smallest pooled gain after removing any one block was 0.86 points against fixed and 6.28 against calendar. Matching windows helps account for earlier success and the resulting drop in demand. The matched trajectories can still reach different states. [Trial counts](trials.csv) · [Block sensitivity](decision.json)

### What the controller actually used

| Feedback | Fixed | Calendar | Proactive |
|---|---:|---:|---:|
| Timely replies | 2,535 | 2,521 | 2,497 |
| First used in the request window | 1,673 | 1,472 | 1,588 |
| First used from the next buffer | 802 | 985 | 835 |
| Timely but never used | 60 | 64 | 74 |
| Mean age of executed policy commands after startup | 298.4 ms | 312.3 ms | 297.5 ms |

Age counts nominal ticks from the source observation and excludes fallback. Timely replies can arrive after the last eligible tick or just as an episode ends. For fixed versus proactive, among common observation hashes and noise keys with two returned chunks, all 44 different-width pairs changed actions. None of 148 same-width pairs did. The calendar comparisons were 80/80 and 0/79. These are selected observations, with batch peers and timing free to change. They cannot isolate a causal width effect. [Feedback analysis](feedback.json)

### Work, waiting and pressure

| Timing measure | Fixed | Calendar | Proactive |
|---|---:|---:|---:|
| Evaluations, including wait decisions | 1,486 | 2,080 | 1,652 |
| p95 cumulative evaluation time per decision | 152 µs | 385 µs | 279 µs |
| p95 final decision to model start | 164 µs | 396 µs | 217 µs |
| p95 first evaluation to model start including waits | 5.06 ms | 60.38 ms | 41.75 ms |
| Calls over service forecast / all calls | 94 / 1,106 | 164 / 927 | 85 / 972 |
| Width 1 through 6, actual calls | 256, 266, 584, 0, 0, 0 | 210, 231, 264, 16, 206, 0 | 172, 173, 570, 7, 50, 0 |

Evaluation time sums timed computations across rechecks. It excludes intentional sleep. The launch interval includes the last evaluation, bookkeeping and sends before inference. Eighteen proactive decisions exceeded 0.5 ms in cumulative evaluation time. One proactive launch exceeded 0.5 ms from its final decision. No live dispatch used six lanes after initialization. [Every pass and width](dispatch.json)

**Exploratory queue analysis.** Proactive spent extra time beyond the local fixed target before 109 of 997 decisions. Calendar did so before 477 of 1,061. Of 109 proactive denials, 25 jobs could no longer meet the forecast even alone and 84 reflected insufficient capacity to serve all individually feasible jobs together. The corresponding counts were 2 and 193 for fixed, 143 and 159 for calendar. These counts describe the queues each rule reached. They do not show what a different choice at an earlier instant would have caused. [Mechanism checks](mechanism.json)

## 6. Evaluation and research decision

### Native completions per reserved GPU-hour

| Measurement | Fixed | Calendar | Proactive |
|---|---:|---:|---:|
| Native successes, process 1 | 43 / 48 | 44 / 48 | 44 / 48 |
| Native successes, process 2 | 46 / 48 | 45 / 48 | 48 / 48 |
| Successes by task, milk / drawer / plate / bottle, each out of 24 | 23 / 24 / 19 / 23 | 20 / 24 / 21 / 24 | 22 / 24 / 24 / 22 |
| Reserved seconds | 198.067 | 198.067 | 198.067 |
| Sum of time to last command / last receipt / drain (s) | 154.345 / 153.177 / 154.863 | 171.177 / 170.354 / 171.514 | 150.938 / 150.202 / 151.399 |
| **Native successes per reserved GPU-hour** | **1,617.64** | **1,617.64** | **1,672.16** |
| Including spill and one warmed initial call per trial | 1,593.25 | 1,593.25 | 1,646.96 |

Every trial reserved the entire cohort horizon, including failures and idle tails. No trial spilled over and no success fell outside the cutoff. Initialization, compilation, reset and preparation of the shared first chunk were outside the primary clock. The rate rescales the native count over equal reservations. It cannot estimate sustained throughput with replenishment or constraint-compliant success. [Accounting and all denominators](decision.json)

The net difference against fixed came from five additional plate successes and one fewer success each on milk and bottle. The prespecified task criterion required an advantage in both processes and under every single-block deletion. Neither comparison satisfied all conditions. **Advance only the timing result.**

### Responses to the independent review

**Could service variation reverse the result?** Yes, in a simplified replay. After process 1, we added a [sensitivity analysis](sensitivity.json) that held each recorded stream of reader arrivals and exits fixed. All three schedulers saw all 8,210 requests and used p95 admission. The two deterministic service curves were derived from B1 and archived in B2.

| Model for executed calls | Fixed losses | Calendar losses | Proactive losses | Changed loss flags replaying the original rule |
|---|---:|---:|---:|---:|
| Median | 310 | 795 | 345 | 659 |
| p95 | 1,957 | 1,703 | 1,396 | 1,499 |

This replay charges 0.5 ms per dispatch and 2 ms for delivery. Only denials and supersessions can cause modeled loss under these curves. Instant visibility at the reader timestamp, fixed exits and deterministic service remove important sources of live variation. The reversal limits the claim to the observed trials. We keep the live decision rule unchanged.

**Did the two processes reproduce the same inputs and service?** Initial observation hashes and keys agreed across processes, yet the initial action chunks changed for all 24 task and start pairs. Final native outcomes flipped for 5/48 fixed, 3/48 calendar and 4/48 proactive assignments. Before the first exit in grouped fixed trials, median three-client service moved from 131.94 ms to 122.22 ms between processes. The input transformation interval moved from 44.41 to 34.62 ms, while sampling changed from 86.37 to 86.60 ms. These host intervals do not identify a hardware cause. All B3 arms used interruptible waits. B2 used short polling sleeps. We compare arms within B3 and treat comparisons with B2 as descriptive. [Reviewer analysis and limitations](REVIEW.md)

**Did the second projected batch drive the gain?** The evidence cannot separate its contribution from the longer forecast horizon and awareness of client exits. Likewise, the paired live outcomes combine scheduling, changing batch inputs and closed-loop feedback. These limitations are why we retain both controls and defer learning a priority rule.

### Recommended B4 · Does the gain survive service variation and a limit on long outages?

On fresh development starts, compare fixed, frozen B3 and a simpler rule with the same arrival horizon and drain awareness but no second-batch score. Measure service with a common warmed probe before each randomized group. Balance order across more independent processes and report results by measured speed. Freeze a maximum acceptable interruption and a per-client tail metric before acquisition. Inspect task-specific losses alongside native completions and, if operational throughput is the target, run replenishing clients on a common wall clock. Require repeatable improvement without worsening long outages before considering deployment or training. B4 is a recommendation only.
