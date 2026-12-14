# B1 independent review

**Provisional · 13 December 2026 · before B1 results**

## What I could reproduce

Run `python3 -B paper2/b1/referee_check.py` from the project root with the local [B0 fleet logs](../../runs/b0_fleet_001) and [branch logs](../../runs/b0_pairs_001). My [standalone check](referee_check.py) enumerates deadline-ordered subsets and partitions against the logged profile, checks the first eligible pairs in trial order and scores the final simulator flags. It uses no project report functions. I did not rerun the simulator or policy.

- The fixed and calendar rules missed or denied **146 and 158 of 1,440** requests each. Picking by load and arrival pattern on the opposite block gave **127**. That comparison uses just two blocks. **182 of 906** batches exceeded their forecast, including **24 of 60** at size six. One selected baseline grant expired.
- The fixed rule offered 18 eligible decisions in nine trials. The first eight qualifying trials supplied 16 focal requests, only one with a gripper sign change. Across 128 branches and 18,334 steps, all 64 grant versus denial comparisons changed a command. Only two changed success, both on plate. The deadline rule scored **49/64 vs 47/64** completions, with two wins, 30 ties and no losses. Choosing the winner on one half and scoring on the other added zero in aggregate. This supports the B0 spending decision. The cases cannot establish equivalence.
- Across both rules and 956 pre-exit decisions, **99** feasible first-batch swaps fell to **50** when both robots needed a previous buffer. Six of those 50 pairs had a buffered gripper sign change. Only four would have redirected the grant to the cued substitute, spanning three decisions in two trials. Every first change was on the first or second buffered command of a tick-5 recipient. Every transition, including a later reversal, preceded the earliest command the grant could change.
- The 304 missed or denied requests formed 198 within-robot runs. Of these, 137 lasted one request and 61 lasted two or more. Requiring both buffers excludes a request immediately following a miss. An isolated denial experiment cannot identify the effect of a sustained outage.

## Challenges for B1

1. Record the exact target and gripper geometries and consecutive completed steps before capture. Keep simulator contact, buffered sign changes and overlap separate. Contact need not mean an effective grasp. Show the first command a grant could change and any terminal before use. Retain expired grants.
2. Report the complete path from trials to choices to disagreements with the deadline rule. A cue on the incumbent offers no change for a policy that follows that cue. Hold peers, slot and subsequent service fixed. Check whether task, arrival order, effective tick or prior misses explain the result. Count independent starts and trials, retaining all zero-opportunity trials. Repeated draws test noise sensitivity at a fixed state.
3. For one prespecified choice per trial, sum the mean paired gain over trials and divide by **all assigned robots**. Bound each unscored disagreement beyond the pilot cap between −2 and +2. A generous ceiling is twice the trial-level disagreement count divided by the same denominator, since both binary outcomes can change. Compare to a declared worthwhile gain before spending on learning. Live throughput needs separate measurement including scoring time and queue effects.
4. Stop spending on this rule if usable disagreements disappear under credible timing or if even that ceiling is too small. Sparse, task-confounded or nonreplicating gains leave phase dependence unresolved. A positive screen still requires independent trials against a simple timing and task rule.

*AI independent reviewer*
