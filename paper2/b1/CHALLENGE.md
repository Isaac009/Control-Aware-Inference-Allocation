# Reviewer challenge · Are any denials avoidable?

**Addendum · 13 December 2026 · fixed after inspecting the B1 queues and before running either check**  
The independent reviewer found that the larger batch could often fit the deadline in other recorded trials. These follow-up checks assess the assumed constraint. Preserve every primary case and result regardless of what happens here.

## Prospective timing check

Use three fresh six-robot blocks numbered 3, 4 and 5. Use development starts 16–21 only on the four B1 tasks. Rotate tasks and match the two service tables within each block and arrival pattern. Use the original fixed 5 ms waiting rule for both spread and grouped six-client traffic. Each trial has at most 48 requests per client. Run both tables in alternating order, original first when the block number plus the zero-based phase index (spread, groups) is even. There are six paired comparisons. Keep all terminations, requests, unissued slots and overruns.

The original service table came from B0. The updated table uses the same fitting method on the full B1 fleet. The [frozen file](refit.json) contains both. Compare combined denials and late responses per issued request, showing each component and the assignment denominators. Report all paired cells, pre-exit cue disagreement and service coverage. Treat the small number of blocks as descriptive. No task outcome is used for tuning. This tests the timing assumption only and is separate from the primary outcome screen.

## Exact input timing check

Rebuild the visible observations at each of the seven original choices using checked prefixes. Preserve keys. Run both the original grant batch and a single batch containing every pending request. Alternate their order across 12 repetitions per case. Use warm inference on the same GPU with the original number of independent clients replaying physics and rendering at 20 Hz. Time through the final selected client receipt. Charge an additional 0.5 ms for planning. Compare each response against its own remaining time at the saved decision, with strict expiry, and report the joint pass count and slack. Log original-output agreement, repeated-output hashes and the change caused by changing batch size.

These checks measure service at reconstructed inputs and load, not the unobserved latency that would have occurred in the original trial. A wider batch changes policy work and can change actions. It is a capacity control only. If a full batch repeatedly fits, avoid claiming intrinsic scarcity for those cases. Do not treat the repetitions as independent fleet trials.
