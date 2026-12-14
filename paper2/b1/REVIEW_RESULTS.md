# Independent B1 results audit

**13 December 2026 · Fleet reconstruction**

The seven selections follow the frozen rules. **The evidence does not establish that one robot had to go without service.** All 129 losses were explicit denials, and only 2 of 1,209 dispatches exceeded the end-to-end forecast. Prioritization and relaxing an overly conservative service estimate are competing explanations for any apparent opportunity.

I reconstructed both wait choices and timing profiles from the [raw B0 logs](../../runs/b0_fleet_001), enumerated visible schedules and rebuilt contact masks from the [B1 geometry IDs and contact pairs](../../runs/b1_fleet_001). I compared selections to the saved screen only after reconstruction. Run `python3 -B paper2/b1/referee_results.py` from the project root. The [check](referee_results.py) imports no study code. It cannot independently verify unlogged physics substeps.

- Of 2,830 issued requests, 1,278 had three completed samples with target contact. Losses affected 54 of these and 75 of the other 1,552. This unadjusted comparison cannot isolate a phase effect. The 129 losses formed 115 observed runs, including 13 of length at least two. Three runs ended at censoring.
- Among 953 decisions before first exit, 46 had 93 possible substitutions. Both buffers were present for 69. Of these, 32 had neither cue, 15 had both sides cued and 22 had exactly one side cued. All 22 involved sustained contact. The six pairs with gripper sign changes had no reachable transition. No buffered pair used a stale sample.
- There were 18 qualifying decisions and seven first choices across 21 trials. Four choices would retain the deadline recipient. Only three would switch, all at six clients and spanning two blocks. Neither repeated command tapes nor multiple choices per queue create independent trials. Cases 3–5 received the original grant at tick 4, one tick earlier than injected.

## Timing challenge

Each selected queue could fit in a single batch one member larger than the dispatched batch. The table compares its earliest deadline with observed decision-to-last-receipt times for that larger size in the other two B1 blocks. The last column restricts those observations to the same fleet size and arrival pattern. These are historical comparisons. The actual counterfactual durations remain unknown.

| Case | Cue | Strict budget, ms | Other blocks within budget | Matched load and arrivals |
|---:|:---:|---:|---:|---:|
| 1 | A | 145.18 | 204/209 | No samples |
| 2 | A | 157.03 | 20/22 | No samples |
| 3 | A | 146.41 | 194/194 | 30/30 |
| 4 | B | 152.51 | 207/209 | 32/32 |
| 5 | A | 144.73 | 210/215 | 40/40 |
| 6 | B | 153.69 | 194/194 | 89/89 |
| 7 | B | 146.19 | 205/209 | 94/95 |

As a retrospective check, I refit the original p95 procedure on the other two B1 blocks, retaining the frozen six-member estimate when that size was absent. Across the same 953 snapshots, predicted denials fell from 120 to 33 and qualifying decisions from 18 to 12. Five trials still offered choices and three first choices still favored B. Only case 7 retained its original B choice. Its predicted miss depended on a 5.06 ms return among just three size-five samples raising the shared overhead allowance. The pooled B1 estimate fits every selected three-request queue.

These snapshots hold arrivals and buffers fixed. A faster plan could change both.

## Prospective challenge

I verified the [follow-up logs](../../runs/b1_challenge_001) against the [frozen addendum](CHALLENGE.md), including the paired starts, noise keys, initial buffers, alternating order, timing estimates and forecast decisions. Both versions had 36 assigned robots with 1,728 possible request slots.

| Six-client check | Original | Updated |
|---|---:|---:|
| Denied + late / issued | (84 + 0) / 989 | (41 + 3) / 933 |
| Loss rate | 8.49% | 4.72% |
| Unissued slots | 739 | 795 |
| Terminals before trial end | 34 | 36 |
| Batches over budget | 1/404 | 16/352 |
| Overruns per control step | 1/5,074 | 10/4,787 |
| First choice redirects to B | 3/6 | 1/6 |
| Loss immediately after another loss | 5 | 8 |

Loss rates improved in four paired cells. Both cells in block 4 worsened. Even restricting attention to 905 request indices issued by both arms yields 84 versus 40 losses. This comparison conditions on episode duration and cannot identify individual rescues. The block dependence, increased late replies and repeated losses caution against prescribing the updated table universally.

Sustained contact occurred during 4/13 consecutive-loss episodes in the original B1 fleet. In the challenge it occurred during 2/5 with the original budget and 5/7 with the updated one. Only four of the latter seven had contact at onset. Counting contact discovered later as a signal at the first denial would use future information.

In [the seven input probes](../../runs/b1_challenge_001), I checked each member's own strict deadline after the 0.5 ms planning charge. The smaller batch passed all 84 repetitions. The wider batch passed **77/84**, with 11, 8, 12, 11, 11, 12 and 12 passes out of 12 in case order. In case 6 even the narrowest full-batch margin was positive by 22.87 ms. Original-width outputs matched the fleet logs. Widening changed action values in every case. These repetitions establish a plausible opportunity to admit more requests under recreated load. They cannot identify the historical counterfactual or its effect on success.

## Paired outcomes

Run `python3 -B paper2/b1/referee_results.py --pairs` to include the [raw branch histories](../../runs/b1_pairs_001). I verified slot membership, peer outputs, matched within-robot noise keys, command selection and terminal flags across 168 branches and 13,516 steps. Every grant versus single denial comparison changed a command. **One of 288 observation comparisons during shared command histories differed.** The original run therefore falls short of exact replay.

Case and draw numbers in this review start at 1. In case 1, draw 1 (the first draw, file `case_0_draw_0.json.gz`), robot B's one-denial and two-denial branches had different observation hashes at the first follow-up capture. The first eight commands and corresponding state hashes matched. In a separate comparison against live observations, 8 of 120 follow-up hashes differed while the command histories still agreed. All eight were B's first recaptures after denial in case 1. The two-denial arm discarded this update. The single-denial arm used it. The hashes alone do not identify the cause. I retained these discrepancies and scored the original records. Excluding this entire case leaves both incremental cue scores unchanged because the cue retains A.

Each column below counts completions over 28 draws with two robots per draw. A receives the original grant and B receives it after a swap. For each draw, the swap gain is B's success gain from receiving the grant minus A's. The cue earns that gain only when it selects B. In cases 1 and 7 the task rule defaults to A because no other block supplies a plate comparison.

| Treatment | A by deadline | Always swap to B | Follow cue | Earlier usable tick | Lower ID | Task rule |
|---|---:|---:|---:|---:|---:|---:|
| One denial | 56 | 54 | 56 | 54 | 56 | 56 |
| Two denials | 53 | 53 | 56 | 50 | 56 | 53 |

- **Primary.** The deadline arm already scored the maximum. Both losses from always swapping were milk in case 3, one in each half. The cue kept A there, earning zero incremental credit. In cases 4, 6 and 7 where the cue changed the recipient, all 12 draws tied. These data cannot show equivalence or estimate the value of a rule in harder settings.
- **Stress test.** Three losses from denying milk in case 3 offset three wins from granting bottle in case 6. The cue switched in case 6 and retained A in case 3. Both cases came from block 0. Lower ID matched the cue's total. Averaging four draws yields 0.75 extra completions across 105 assignments, or **0.71 per 100**, below the assumed spending threshold. All seven live B clients got their next reply before expiry, five at tick 5. Repeating the denial was an imposed treatment without a second observed conflict.

## Diagnostic replay

**Within draws.** The [case 1 repeat](../../runs/b1_replay_001) again showed mismatched follow-up observation hashes between the one- and two-denial branches while commands and state hashes were identical. Two of 32 shared-history comparisons differed. Seven of eight comparable B recaptures differed from live. Matched keys and nominal control times do not establish identical observations.

**Across runs.** All eight initial proposals and all 24 success flags agreed. All 24 command trajectories changed, and only 10 terminal step numbers matched. In 17 histories the first delivered follow-up chunk differed even with a matching focal observation hash and noise key. This comparison does not isolate the full batch inputs or the cause of the discrepancy. The repeat adds no independent cases.

## Full repeat with unchanged code

The [fresh-process repeat](../../runs/b1_pairs_002) used the same recorded code, settings, inputs and keys under the [repeat plan](REPEAT.md). Within the repeat, 3 of 288 shared-history observation comparisons differed, all in case 1. Eight of 120 comparisons with live follow-ups differed. Command sources and common state prefixes passed the same checks as the original.

All 56 initial batch proposals matched across runs, yet every one of the 168 command sequences changed. At the first changed chunk, 162 branches still had matching focal observation hashes and keys. Of 637 follow-up batch calls present in both runs, 24 had matching active lanes and matching observation hashes and keys for every active member. All 24 had at least one changed recorded output. The logs do not establish why.

Success agreed in 167 of 168 branches. Case 3, draw 3, robot A (milk) changed from failure to success after two denials. This raised the stress score for always switching from 53 to 54, while the deadline and cue rules remained at 53 and 56. Every primary contrast remained unchanged. The repeat adds no new independent cases.

**Recommendation.** Do not invest in learning from this screen. Both runs gave zero primary cue gain. The stress benefit depends on one case, ties a simple rule and falls below the stated threshold. Before using smaller changes in motion as training labels, resolve the variation across runs and recheck whether the serving constraint requires a denial.

Reproduce all independent checks with `python3 -B paper2/b1/referee_results.py --pairs --challenge --replay --repeat`.

*AI independent reviewer*
