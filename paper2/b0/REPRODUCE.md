# Reproduce the B0 screen

Run commands from the [project root](../../README.md). The original logs are mirrored locally and on the project server. They are outside Git. The offline audit needs Python 3.10 or later, Bash, GNU checksum tools and the saved data. It needs no GPU, simulator, model or network connection.

## Verify the recorded evidence

```bash
set -e
sha256sum --check --quiet paper2/b0/inputs.sha256
out=$(mktemp -d)
bash b0/rebuild.sh "$out"
for f in "$out"/*; do
    cmp "$f" "paper2/b0/$(basename "$f")"
done
```

The [rebuild script](../../b0/rebuild.sh) checks Stage A's immutable inputs, runs both test suites, regenerates the fitted budgets and both audits, and checks the pre-experiment protocol, calibration, selection and source hashes. It then verifies the paired labels against the action traces and scores all assignments. The [input checksum file](inputs.sha256) includes all B0 raw files and the original Stage A input index. No external credentials or checkpoint contents are in the evidence folder.

| Evidence | Origin |
|---|---|
| [Calibration and held-out coverage](calibration.json) | Both archived Stage A fleet sweeps and the tuned warm profile |
| [Control checks](controls.json) | [Qualification traces](../../runs/b0_controls_001) from start 5 |
| [Fleet audit](fleet.json) and [trial table](trials.csv) | [Both traffic blocks](../../runs/b0_fleet_001) on starts 6–9 |
| [Screen](screen.json) and [timing diagnostics](diagnostics.json) | Exact plan reconstruction, all candidates counted by decision, first eligible record per trial and post hoc sensitivity |
| [Paired audit](outcomes.json) and [binary outcomes](outcomes.csv) | [Matched branch logs](../../runs/b0_pairs_001) for the eight selected decisions |

One `case_i.json` stores the sources, tasks, start IDs and intervention position. Each `case_i_draw_j.json.gz` contains the two proposed initial batches, all action chunks, observation and state hashes, 50 ms simulated steps, command sources and terminal flags. Four histories are ordered as A granted, A denied, B granted and B denied. A and B are independent workcells. A combination of their outcomes is valid here only because future feedback timing is fixed and has no cross-client queue effects. Timestamps in the fleet use host monotonic nanoseconds.

## Repeat with new wall times

Use the original server's existing OpenPI, LIBERO and EGL installation described in the [runtime guide](../../README.md). A fresh experiment will have different observed traffic. Keep the archived protocol, calibration and controller qualification checks unchanged. The fleet program reads those three frozen inputs from `paper2/b0/` and refuses to start if the stored qualification did not pass. Verify any fresh qualification before proceeding.

```bash
set -e
export CAIA_GPU=7 CAIA_KERNELS=tuned CAIA_RENDER=egl
study=$(mktemp -d runs/b0_repeat.XXXXXXXX)
timeout 300 bash scripts/runtime.sh -m b0.qualify "$study/controls"
python3 -B -m b0.control_audit "$study/controls" > "$study/controls.json"
python3 -B -c 'import json,sys; assert json.load(open(sys.argv[1]))["passed"]' "$study/controls.json"

timeout 600 bash scripts/runtime.sh -m b0.fleet "$study/fleet" --windows 16
python3 -B -m b0.fleet_audit "$study/fleet" > "$study/fleet.json"
python3 -B -m b0.screen "$study/fleet" > "$study/screen.json"
python3 -B -m b0.diagnostics "$study/fleet" --csv "$study/trials.csv" > "$study/diagnostics.json"
if python3 -B -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["pilot"] else 1)' "$study/screen.json"; then
    timeout 1500 bash scripts/runtime.sh -m b0.paired "$study/pairs" --fleet "$study/fleet" --screen "$study/screen.json"
    python3 -B -m b0.paired_audit "$study/pairs" "$study/fleet" "$study/screen.json" --csv "$study/outcomes.csv" > "$study/outcomes.json"
fi
```

Use an idle GPU with the matching EGL index. Recorded trials use GPU 7 and the existing XLA tuning table. Hardware, package and code identities are in each manifest. Experimental programs require new output directories. The 1,500-second repeat limit allows variation in branch horizon and server load. No physical arm, remote publication, Task 6 intervention or scheduler fitting is part of this workflow.
