# Control-Aware Inference Allocation

**Paper 2 · Robots sharing one inference GPU**  
[B2 scarcity and replay study](paper2/b2/README.md) · [B2 review](paper2/b2/REVIEW.md) · [Rebuild B2](paper2/b2/REPRODUCE.md)  
[B1 phase and starvation study](paper2/b1/README.md) · [Independent review](paper2/b1/REVIEW_RESULTS.md) · [B0 overload study](paper2/b0/README.md) · [Stage A findings](paper2/STAGE_A.md) · [Research plan](paper2/RESEARCH_PLAN.md) · [Protocol](paper2/PROTOCOL.md) · [Literature](paper2/LITERATURE.md)

**[B4 decision](paper2/b4/README.md).** Keep fixed batching as the research reference. Two-batch scheduling reduced lost updates to 4.01% but exceeded the four-loss ceiling twice. The guard stayed within that ceiling and failed the slower-group comparison. [Independent review](paper2/b4/REVIEW.md) · [Rebuild B4](paper2/b4/REPRODUCE.md)

**[B3 decision](paper2/b3/README.md).** Advance proactive batching for timing tests. It lost 4.51% of updates versus 7.31% for fixed and 11.85% for calendar batching. The native task-rate claim failed. Check long outages and service variability before training. [Independent review](paper2/b3/REVIEW.md) · [Rebuild B3](paper2/b3/REPRODUCE.md)

**B2 decision.** Prefer the updated timing estimates for this six-client workload. They reduced denied or late requests from 8.63% to 2.40%. Some grouped queues offered a choice of recipients, but none met the criteria for training. Strict inference with software rendering passed the offline feedback control and exceeded the real-time deadline.

**B1 decision.** Hold scheduler training. The contact rule changed the recipient in three of 21 trials. All 12 single-denial draws at those choices tied. In repeated timing tests a wider batch reached all clients on 35 of 36 attempts at those same three queues. [Results and limitations](paper2/b1/README.md) · [Rebuild B1](paper2/b1/REPRODUCE.md)

**B0 decision.** The [overload experiment](paper2/b0/README.md) found 30 ties and two wins for the deadline rule in 32 paired draws. There was no repeatable advantage from changing the recipient. Hold scheduler training. B0 has a [separate protocol](paper2/b0/PROTOCOL.md) and [reproduction guide](paper2/b0/REPRODUCE.md). All commands below apply to the earlier Stage A experiment.

Stage A tests whether the server can exchange two useful delivery times while keeping all deadlines. The [workload table](paper2/evidence/by_load.csv) shows zero such choices for this controller and dispatch rule. The outcome study is conditional on finding those choices.

## Verify the saved experiments

Run from the project root on either machine with Python 3.10 or later and GNU command-line tools. These commands need no model, GPU or internet. Use a fresh directory for regenerated summaries.

```bash
sha256sum --check --quiet paper2/evidence/inputs.sha256
results=$(mktemp -d)
bash scripts/audit.sh "$results"
diff -qr paper2/evidence "$results"
```

The input checksums cover code, tests, scripts and raw study files. The audit checks simulator controls, service estimates, full dispatch plans, request continuity, clock ordering and the exact buffered or replacement command on each simulated step. A synthetic positive case in [the audit tests](tests/test_fleet_report.py) verifies that a feasible exchange can be detected.

| Location | Contents |
|---|---|
| [paper2/evidence](paper2/evidence) | Compact audited results, input hashes, sensitivity analysis and CSV |
| [runs](runs) | Local and server copies of raw traces, action arrays, initial-state hashes, environment manifests and response logs |
| [caia](caia) | Control checks, frozen inference, EDF batching, handoff logic, client processes and offline auditors |
| [scripts/runtime.sh](scripts/runtime.sh) | Isolated cache paths, CPU or EGL rendering, GPU occupancy check and launcher |
| [scripts/audit.sh](scripts/audit.sh) | Portable report reconstruction using the Python standard library |

The raw runs and runtime cache are ignored by Git. Keep the raw data with the project to rebuild the reports. The code and inputs have content hashes. Nothing requires changing the separate Task 6 study.

## Reproduce the measurements on the project server

The launcher depends on the existing Linux setup under `$HOME/dex_hand/paper_rnr/vla`, configurable with `CAIA_VLA_ROOT`. It reads the existing adapter, GPU guard, local OpenPI environment and LIBERO checkout, simulator assets, checkpoint, tokenizer and tuned XLA file. Project caches live under `runtime/`. See [the profile manifest](runs/profile_002/manifest.json) for package versions, revisions, hashes and flags. A clean clone alone lacks these assets. The driver and GPU model are in [hardware.json](runs/profile_002/hardware.json).

Choose an idle GPU with a matching EGL device index. The experiments used device 7. The launcher checks for other compute processes, acquires a project lock and starts the inference guard when loading the model. Each process below creates a new output directory and refuses to reuse it. Set a different parent for every reproduction. Run each command serially and check its exit status before continuing.

```bash
set -e
study=$(mktemp -d runs/repeat.XXXXXXXX)
CAIA_GPU=cpu bash scripts/runtime.sh -m caia.probe "$study/controls_001"
export CAIA_GPU=7 CAIA_RENDER=egl CAIA_KERNELS=strict
bash scripts/runtime.sh -m caia.probe "$study/egl_controls_001"
timeout 480 bash scripts/runtime.sh -m caia.inference "$study/profile_001" --sizes 1 2 4 8 16 --repeats 32
export CAIA_KERNELS=tuned
timeout 480 bash scripts/runtime.sh -m caia.inference "$study/profile_002" --sizes 1 2 3 4 5 6 7 8 --repeats 24
timeout 360 bash scripts/runtime.sh -m caia.live "$study/live_001" --windows 12
timeout 480 bash scripts/runtime.sh -m caia.fleet "$study/fleet_001" --profile "$study/profile_002" --clients 1 2 4 6 --windows 12
timeout 480 bash scripts/runtime.sh -m caia.fleet "$study/fleet_002" --profile "$study/profile_002" --clients 3 4 5 6 7 8 --windows 12
python3 -B -m caia.stage_a "$study/profile_002" "$study/fleet_001" "$study/fleet_002" --csv "$study/by_load.csv" > "$study/stage_a.json"
```

The repeat uses fresh wall times. Compare distributions and legal opportunities. Only rebuilding from the **same saved traces** should give byte-identical reports. The earlier controls and strict profile predate the tuned launcher and its extra manifest fields. Their original source hashes are preserved in their manifests. The tuned profile and both paced fleet runs match the current recorded execution code.

## Study boundaries

The only clients are simulated LIBERO workcells. No qualified fallback is available after expiry, so the affected simulated client stops. No physical deployment is authorized by this code. Scripts neither train a policy nor modify the checkpoint. The study does not sample Task 6 or its reserved starts.
