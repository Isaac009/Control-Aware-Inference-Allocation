# B2 · Can calibrated batching remove the decision?

**13 December 2026 · fixed before new B2 measurements**  
[Prior evidence](../b1/README.md) · [Frozen service assumptions](profiles.json)

## Questions

1. Can the same observation and noise yield different actions across processes? Can a controlled feedback path be replayed exactly?
2. When a client loses service, was it individually serviceable? Could the GPU have served all the requests in view? Could a different earlier dispatch have prevented that queue?
3. Are repeated losses common enough, and the controls reliable enough, to justify new matched outcome tests?

## Workload and comparison

Keep the B1 six-client development load, the highest supported by this executor. This is an experimental reference workload without a deployment specification. Use one tuned inference GPU, EGL, frozen π0.5 LIBERO and the existing controller at 20 Hz, five commands between observations, 250 ms strict expiry, no batch cap below fleet size. Run blocks 6–8 on the same milk, drawer, plate and bottle tasks with starts 22–27. Rotate task by block. Preserve the separate Task 6 study and all confirmation data. Each block has even spacing and two equal groups one tick apart. Pair B0 and B1 p95 profiles, called original and updated, on the same starts, initial actions and per-window noise. Original goes first when block plus phase index (spread 0, groups 1) is even. Both allow up to 5 ms for coalescing. The service table also affects the wait cutoff. Include every assignment up to 48 request windows or native success.

Use combined denied plus late over issued requests as the timing endpoint. Report denials and late replies separately, unissued slots, per-assigned counts, overruns, runs of at least two losses, their contact status at onset, and right-censoring. Compare both-issued indices and indices with whole windows before either first exit. Neither is free of selection effects. Report all paired cells. Treat repeated starts as dependent. Prefer an updated profile for future work only if its pooled loss rate improves, late replies stay at or below 1% of issued requests, and the rate of consecutive-loss onsets per issued request does not increase. The 1% tolerance is a provisional research assumption. This is a resource decision, with no inference of fleet superiority from three blocks.

## Tests of the scarcity premise

Use all actual queue decisions before the first client exits for the primary screen. Keep later decisions separate. At each snapshot enumerate feasible recipient sets across batch orders, sizes and drops. An individually impossible request cannot create a choice. A capacity shortfall means that maximum feasible admissions are fewer than individually serviceable requests. A choice requires multiple recipient sets at that maximum. Separate the actual denial from the shortfall when another maximum plan moves the entire conflict elsewhere. Count a supported swap only when a member A of the actual first batch and an actual denied B replace each other at the same slot under the serving profile and can exchange membership in maximum feasible sets under the fast profile. Preserve the remaining recipients. Check the same comparison at empirical minima. Log remaining slack, prior loss, buffers and onset contact. Flag repeated losses and distinguish contacts observed only after onset.

The fast and minimum profiles use width-specific B1 service p05 and minimum with zero overhead. Neither gives a physical bound. Challenge local need with a clairvoyant serial schedule over the entire pre-exit arrival stream, plus the full stream as sensitivity. Preserve observed enqueue times and strict deadlines. An all-served schedule is a constructive witness under that timing model. Infeasibility remains conditional on that model. Earlier dispatch would change states and arrivals.

For each trial with a supported swap, retain the first pre-exit choice, breaking ties by first baseline position then rejected deadline, enqueue and ID. Challenge it with 12 paired original versus full-queue service probes under reconstructed load, using the B1 planning charge. Report mixed cases. Count strong evidence only if the full queue fails at least 11 times and the original fits at least 11 times, the choice persists at observed minima, and no all-served schedule exists at the fast profile. These are conservative screening criteria, not confidence statements. Do not pool profile arms as independent replications.

## Reproducibility and spending rule

Investigate the B1 case 1 recapture discrepancy by separating rendered components from native state and comparing episode and snapshot paths. For service, reconstruct a B1 first continuation from the comparable cases 2–7. Save complete transformed observations and explicit noise. Compare width six with a smaller control, repeated calls and fresh processes. Inspect normalized and decoded outputs. Test controlled compilation settings if needed. Use identical-treatment copies and fixed keys to check closed-loop feedback, including state, inputs, actions and terminal flags. Keep the original variant as a diagnostic when a different runtime passes. A timing result from one runtime cannot calibrate another.

Require an exact replay control at the applicable settings, including matched follow-up observations and actions, before scoring any new matched outcomes. Require strong supported choices across at least two different updated-profile blocks before spending on labels. Then use one per qualifying trial and the B1 matched assignment test, retaining the full cohort denominator. No training here. Without these conditions, report consequential effects as unresolved and close this configuration for priority learning. Do not infer equivalence from a screen with few or no choices.
