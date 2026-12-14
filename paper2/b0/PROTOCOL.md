# B0 · Control-aware overload allocation

**Development protocol · 13 December 2026 · before new contested trials**  
[Parent decision](../STAGE_A.md) · [Calibration](calibration.json)

## Estimand

For two pending requests that can replace each other in a given batch, what is the change in the sum of their two binary native LIBERO completions if the other robot receives the grant? Unserved requests finish the buffered commands and then send zero pose increments with the last gripper input until an accepted response takes over. Obsolete replies are discarded. No physical deployment or safety claim is in scope.

## Entry checks

Use the frozen Stage A policy and simulator with four development tasks. Keep Task 6 and its holdouts untouched. Start 5 is for controller qualification. Fit batch duration, planning and maximum client return time using the first fleet sweep, evaluate coverage on the second, then freeze the two-sweep refit on sizes 1–6. Use monotone nearest-rank service p95 and separate overhead allowances. This is an empirical budget. Check its coverage on fresh data.

Require identical deterministic prefix, controlled rejection of stale replies, correct command provenance, finite 50 ms steps and resumption of fresh policy actions after a two-request outage in each task. A failed nominal episode remains in the results. Qualification checks execution semantics and cannot demonstrate task reliability.

## Fresh timing cohort

- One GPU, local pipes, EGL rendering, 20 Hz control, 250 ms requests. Two development blocks use starts 6–7 and 8–9. Within a block keep initial states and noise matched across batching methods. No task-outcome selection.
- Cross 4, 5 and 6 clients with synchronous, evenly spaced and two-group captures one control tick apart. Run both methods for 16 requests per client, ending early on native success. Alternate method order. Keep all missed, rejected, expired, unissued and unproductive cases.
- The reference waits up to 5 ms for compatible work when the next size fits. The calendar method can extend waiting for scheduled arrivals up to one tick ahead if their joint batch and a 15 ms ingress allowance fit. Select the lower missed-or-denied fraction across all issued requests, breaking ties in favor of the shorter wait. Report both, exposure, command use and early exits. This is development tuning.
- For every visible set maximize timely admissions over all subsets and ordered batch partitions. Break ties by minimum service, then earliest deadlines, enqueue times and IDs. Charge planning once and return at each batch. Replan after the first batch. A substitute must preserve the first batch's size, all other positions, predicted total work and all other admission results. Require strict arrival before expiry in both assignments. Independently enumerate the optimum. Exclude events after a client exit from the primary selection and report them separately. Never choose using realized service, divergent motion or success.
- Count opportunities in both methods. Distinguish support under the tuned method, a more conservative or faster timing table, and a different batch wait. A conflict solely created by inefficient batching cannot justify a learned scheduler.

## Paired outcome screen

Use the first eligible decision per trial in the selected method, earliest admitted position then earliest rejected deadline, up to eight trials in block and load order. Keep the entire denominator. Rebuild each prefix from its logged actions, verifying state and observation hashes. Require a valid old buffer for both at capture. Hold peers fixed, swap only the target slot and use the predicted grant tick for each robot, including tick 5. Denial can change the buffer at tick 5. This is a distinct treatment from the earlier pre-capture exchange study.

For each pair use four fresh draws (two halves) with common within-robot random numbers. Simulate continued closed-loop feedback from the resulting observations at fixed tick 3 after the intervention until native success or the task horizon. This tests a single decision with fixed future service and separate workcells. Matched simulation calls need equal shape, peer observations and noise, with padding held fixed after a terminal. Report the two joint outcomes, grant and denial per robot, ties, rescues and spoils. Compare the choice fitted in one half against the tuned deadline baseline in the other and exchange halves. A minority of cases or a single task cannot establish generalization. Do not infer a fleet throughput change from the screen.

## Decision

No supported opportunities under the tuned rule means stop this allocation route in this workload. If cases exist, require a repeatable change in preferred recipient across independent contexts, positive held-out gain over the deadline rule and evidence beyond task identity before considering learning. Report inconsistent signs, sparse support, or unresolved execution or service validity as inconclusive. No training or deployment follows from this pilot alone.
