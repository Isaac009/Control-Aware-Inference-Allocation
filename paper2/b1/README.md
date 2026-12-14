# Does contact tell us which robot needs the next inference grant?

**Paper 2 · B1 development study · 13 December 2026**  
[Protocol](PROTOCOL.md) · [Independent review of the premise](REVIEW.md) · [Independent results audit](REVIEW_RESULTS.md) · [Reproduction guide](REPRODUCE.md) · [Previous study](../b0/README.md)

**Decision — hold scheduler training.** Giving priority to sustained target contact would change the first eligible grant in three of 21 trials. All 12 single-denial draws at those three choices tied the deadline rule. In the original matched experiment, the deadline rule already achieved all 56 possible completions. The study leaves phase effects in harder settings unresolved.

The independent reviewer asked whether a denial was necessary. At the three queues where the rule changed the recipient, a wider batch reached every pending client before its own deadline on **35 of 36** reconstructed timing attempts. Under two forced denials, the only gain from contact priority came from a queue that passed all 12 wider-batch attempts. These results weaken the case for learning who should be denied.

A fresh process reproduced the primary scores. All 168 command trajectories changed during feedback. The [reproducibility check](#6-reproducibility-and-the-research-decision) limits what we can infer about individual transitions.

## 1. What the robots experienced

One frozen π0.5 LIBERO policy served four to six independently paced simulated workcells on one NVIDIA RTX PRO 6000 Blackwell Server Edition GPU. Each client executed at 20 Hz, requesting a new ten-command chunk every five ticks with a strict 250 ms expiry. Tasks involved milk, a drawer, a plate and a wine bottle. We used three development blocks with different starts and task rotations. Within a block, workloads reused starts and policy noise. Each block included even spacing and two arrival groups, plus one synchronous control at a rotating fleet size.

The server maximized admissions under the [B0 timing fit](calibration.json), minimized service cost, then favored earlier deadlines and arrivals. The wait rule was fixed by load and pattern using B0. No artificial batch cap or backlog created decisions. The auditor reconstructed schedule feasibility, client clocks, action sources, terminal flags and the recorded finger geometry pairs.

| Original fleet exposure | Observed count |
|---|---:|
| Trials / assigned robot episodes | 21 / 105 |
| Issued requests / planned request slots | 2,830 / 5,040 |
| Unissued slots after stops / native successes by 245 commands | 2,210 / 101 |
| Denials / served replies at or after expiry | 129 / 0 |
| Consecutive loss runs / all observed loss runs | 13 / 115 |
| Runs censored before recovery / longest observed run | 3 / 3 requests |
| Overruns / control steps | 9 / 14,499 |
| Batches above total budget / dispatched batches | 2 / 1,209 |

A timely reply can arrive too late to change a command before a client succeeds. Of 2,701 served requests, 2,650 installed a buffer. The 558 fallback steps applied a zero pose increment and retained the last gripper command. Four clients reached the fleet observation limit without a native success. They remained censored before the longer task horizon. [Fleet audit](fleet.json) · [All 21 workloads](trials.csv)

## 2. Which phases were exposed?

The contact cue requires active, non-separated finger or pad contact with the intended target at the last simulator substep of each of the three most recent completed commands before capture. Both fingers need not touch. This is a privileged measurement. It cannot confirm a load-bearing grasp, continuous force, or release. We counted buffered opening and closing commands separately. A sign change can guide the grant only if it occurs at or after the predicted first usable command.

| Predecision condition | Requests | Lost |
|---|---:|---:|
| Sustained target contact | 1,278 | 54 (4.23%) |
| Other requests | 1,552 | 75 (4.83%) |
| Both fingers on the target for all three samples | 977 | 40 |
| Any planned gripper sign change | 102 | 3 |
| Closing / opening | 70 / 35 | 3 / 0 |

The rows overlap. The two contact rates are descriptive and confounded by workload and task. Three captures had a delayed contact sample. None entered the 69 buffered swap comparisons. Of 102 observed single losses, 46 overlapped contact. Four of 13 observed consecutive-loss runs had contact at onset and every subsequent loss capture. Two single runs and one consecutive run were right-censored. The [run-level breakdown](streaks.json) was added after the main screen. It describes exposure and cannot establish the effect of protecting a client.

[Selection ledger](screen.json) · [Contact extraction](../../b1/contact.py) · [Control results](controls.json). An [initial single-context check](../../runs/b1_controls_001.log) failed an observation comparison. After matching the original policy initialization and four interleaved rendering contexts, both passes reproduced all 652 reference command steps and 131 capture hashes, with identical contact records across passes. The cause of the earlier mismatch was not isolated.

## 3. How many choices could change policy?

Of 1,214 queue decisions, 953 preceded the first client exit in their trial. In 46 of these, the timing model allowed exchanging an admitted client A for a denied client B while keeping the other grants, slot and batch size fixed. These are conflicts under a forecast. Physical scarcity is a separate empirical question.

| Selection step | Count |
|---|---:|
| Candidate substitutions | 93 |
| Excluded because at least one previous buffer was unavailable | 24 |
| Buffered pairs with neither / both / exactly one client cued | 32 / 15 / 22 |
| Buffered pairs with a sign transition / a reachable transition | 6 / 0 |
| Decisions with exactly one cued side in some pair | 18 |
| Decisions where a cued B was available | 11 |
| First eligible decisions per trial / unscored eligible trials | 7 / 0 |
| First choices keeping A / switching to B | 4 / 3 |

All one-sided cues were contact. The study found no reachable gripper transition in a buffered choice. A grasp or release priority rule therefore remains untested. The 261 later decisions offered eight substitutions, five with both buffers, all five with both sides cued. No later decision qualified.

The 14 focal clients represented [11 distinct task and start combinations](repeat.json). All three switches were at six clients and spanned just two blocks. Of seven selected cases, three retained the same pair, size and cue under both separate B0 block fits. Every selected A received a timely live reply. In cases 3–5 this occurred one tick earlier than forecast.

## 4. Does moving the grant change native success?

We reconstructed both action prefixes, contact records and initial observations. The swapped batch retained its width, peer inputs, peer noise and peer outputs. A grant took effect after the forecast number of ticks. The other robot exhausted its old buffer. Subsequent fresh responses arrived at prescribed tick 3 from each branch's own observations. The secondary test forced the same robot to lose one more update. In the original fleet all seven denied B clients received their next reply on time. The second loss is hypothetical.

Each of seven selected cases contributed four fresh noise draws shared across assignments. All 56 grant versus single-denial comparisons changed a command. The 168 single-robot histories include 13,516 steps, 160 early successes and eight horizon endings. These overlapping comparisons describe fixed follow-up service. They cannot estimate live throughput.

| Recipient rule | One denial, primary | Two denials, stress |
|---|---:|---:|
| Deadline order, A | 56 / 56 | 53 / 56 |
| Always give B the slot | 54 / 56 | 53 / 56 |
| Contact priority | 56 / 56 | 56 / 56 |
| Earlier usable tick | 54 / 56 | 50 / 56 |
| Lower client ID | 56 / 56 | 56 / 56 |
| Task rule fitted on the other blocks | 56 / 56 | 53 / 56 |

Changing to B lost two primary completions in case 3, both on milk. Contact priority retained A there. Across the seven cases, choosing a recipient on half the draws and scoring on the other half earned zero primary gain. The task rule defaulted to A in cases 1 and 7 for lack of out-of-block plate support. [Draw-level outcomes](outcomes.csv) · [Full scores, masks and sensitivity](outcomes.json) · [Independent counts](review_b1.json)

In the two-denial test, contact priority protected the bottle in case 6 on three draws. Its gain was positive in both halves of that one case, in block 0 alone. Across all 105 assigned robots, the mean gain was (3 ÷ 4) ÷ 105, or **0.71 extra completions per 100 assignments**. The lower-ID rule tied it. The primary gain was **zero**. Both fell below the provisional research threshold of one per 100. The design also required strict improvements in at least two blocks, a margin over the simple rules and credible timing. No unscored choices remain. The resulting zero-width missing-case bounds provide no estimate of sampling uncertainty. Draws share states and trials share blocks.

## 5. Could the GPU have served everyone?

The reviewer questioned the conservatism of the B0 estimate. We froze a [timing addendum](CHALLENGE.md) after inspecting the queues and before either challenge. We used the same fitting method on observed B1 service times, changing the three-member service allowance from 151.44 ms to 137.71 ms and the six-member allowance from 220.00 ms to 194.50 ms. Both fits add 0.5 ms planning and 2 ms return allowances. [Frozen tables and block sensitivities](refit.json)

**Exact inputs.** We replayed all seven queues, alternating original and full batches 12 times each under simulated physics and rendering load. Each client's measured receipt plus planning had to precede its own expiry. The original batch passed 84/84 and the full batch passed 77/84. The table shows the full batch's median minimum slack, then its worst minimum slack over the 12 attempts.

| Case | Block | A / B | Grant ticks A / B | Cue | Full batch passes | Median / worst slack, ms |
|---:|---:|---|---|:---:|---:|---:|
| 1 | 1 | Plate / bottle | 4 / 3 | A | 11 / 12 | 13.15 / −3.23 |
| 2 | 0 | Milk / bottle | 5 / 4 | A | 8 / 12 | 2.39 / −14.32 |
| 3 | 0 | Milk / drawer | 5 / 4 | A | 12 / 12 | 22.67 / 13.73 |
| 4 | 1 | Bottle / milk | 5 / 4 | B | 11 / 12 | 16.28 / −17.77 |
| 5 | 2 | Milk / drawer | 5 / 4 | A | 11 / 12 | 15.43 / −3.86 |
| 6 | 0 | Drawer / bottle | 5 / 5 | B | 12 / 12 | 28.63 / 22.87 |
| 7 | 1 | Drawer / plate | 5 / 5 | B | 12 / 12 | 21.02 / 10.85 |

All 15 retained original-width action chunks exactly matched their live counterparts. Widening changed all 15, with maximum absolute element difference 0.00504 or less. The probe cannot tell us the actual latency or task outcome of a wider batch in the historic trial. The background workload had five overruns in 2,624 ticks. [Per-client timing and action checks](probes.json)

**Fresh six-client workloads.** Three new development blocks paired the original and updated tables on matched starts and noise with alternating order. Both allowed up to 5 ms of waiting for a larger batch. Entries show denied plus late requests over issued requests. Each arm had 36 assigned robot episodes and 1,728 possible request slots.

| Block and arrivals | Original | Updated |
|---|---:|---:|
| 3 · spread | 25 / 175 | 5 / 163 |
| 3 · groups | 11 / 186 | 0 / 158 |
| 4 · spread | 21 / 174 | 22 / 163 |
| 4 · groups | 5 / 151 | 13 / 161 |
| 5 · spread | 21 / 160 | 4 / 146 |
| 5 · groups | 1 / 143 | 0 / 142 |
| **Combined** | **84 / 989 (8.49%)** | **44 / 933 (4.72%)** |

Earlier stops left 739 and 795 unissued slots respectively, with 34 and 36 native successes within the observation window. The original incurred 84 denials and no late responses. The updated table incurred 41 denials and three late responses. It exceeded its total allowance on 16/352 batches versus 1/404, with 10/4,787 versus 1/5,074 control-step overruns. Combined losses improved in four cells and worsened in both block 4 cells. Contact-based first switches fell from three to one, with 17 versus nine eligible decisions.

**Consecutive loss matters.** Runs of at least two losses rose from five to seven, including two versus five overlapping contact. Just four of the latter five began in contact. This rules out using later contact as a dispatch cue for the first loss. The timing study did not deploy the cue. The different stopping times and repeated block structure limit claims about either profile. [All cells](challenge.csv) · [Timing and coverage audit](challenge.json)

## 6. Reproducibility and the research decision

[The strict branch check](../../b1/paired_audit.py) found a follow-up observation disagreement for B in case 1 on the first draw (file index 0). All 168 initial capture hashes matched live. During shared command histories, one of 288 cross-branch comparisons differed, and eight of 120 follow-up views differed from the live view. All eight involved B's first recapture after denial in case 1. Only the single-denial branch consumed that view. State hashes matched. The [exception audit](../../b1/replay_audit.py) retains these discrepancies and binds the analysis to the archived files. Removing case 1 leaves both incremental contact scores unchanged because it retained A.

[Repeating case 1 from the episode start](REPLAY.md) with rotated workers preserved all 24 successes and all eight intervention proposals. Every command trajectory changed during continuation. Seven of eight relevant recaptures still differed from live. In 17 branches the first changed action chunk had the same focal observation hash and noise key. Peer observations could differ. Individual input matches cannot identify the cause of variation.

**Full repeat in a fresh process.** We then [repeated the original executable](REPEAT.md) on all seven cases in the original order, with the same workers' roles and noise keys. All 56 intervention proposals matched. During follow-up, every one of the 168 command trajectories differed across processes. Of 330 comparable follow-up calls with all six branches active in both runs, 24 matched on all six logged observation hashes and noise keys. At least one unmasked action chunk changed in every one of those 24 calls. The repeat had three within-draw observation disagreements out of 288 comparisons, all in case 1. The logs do not establish the source of this variation.

The [second run](repeat.json) reproduced 167 of 168 terminal outcomes. The only change was milk in case 3 on the third draw, when A succeeded after two imposed denials. The always-swap stress score rose from 53 to 54. The deadline and contact scores were unchanged in both tests. We kept the original and repeat separate. **The decision was stable across these two executions. Individual action paths were not reproducible.**

### Next decision

Keep the timing study separate from a controller claim. If Paper 2 continues, the next milestone should establish whether repeated losses survive well-calibrated batching at a realistic load. Freeze a deployment-relevant load and tolerance for late responses, compare timing profiles on new development blocks, and require clean matched feedback controls before collecting new policy labels. Track consecutive losses at their onset, including buffer status and each client's remaining slack. Proceed to scheduler learning only if naturally recurring conflicts also show repeatable room to improve task outcomes. If they remain too rare or the deadline rule remains saturated, close this configuration.

The selected threshold is a research assumption. No deployment load target was supplied. This work used simulation only, left Task 6 and all holdouts untouched, and preserved the Stage A and B0 records. No policy was trained or published.
