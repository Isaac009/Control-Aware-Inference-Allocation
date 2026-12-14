# B4 reproduction guide

[Study and decision](README.md) · [Frozen protocol](PROTOCOL.md) · [Trial order](ORDER.json) · [Independent review](REVIEW.md)

## Verify the original results

Start in the project root. Both working copies contain the raw archives under `runs/`, which Git ignores. Use Python 3.10 or later with NumPy, Bash and GNU utilities. Verification is offline and does not load a simulator or model.

```bash
set -euo pipefail
if ! python3 -B -c 'import numpy' 2>/dev/null; then
    export PATH="$HOME/dex_hand/paper_rnr/vla/openpi/.venv/bin:$PATH"
fi
dest=$(mktemp -d)
bash b4/rebuild.sh "$dest"
for f in "$dest"/*; do
    cmp "$f" "paper2/b4/$(basename "$f")"
done
```

The [rebuild script](../../b4/rebuild.sh) validates the [input hashes](inputs.sha256) and the prior studies' manifests. It runs the earlier test suites and B4 tests before reading the four recordings in order. It rejects a nonempty destination. The manifests record hashes for external dependencies, weights and adapters. Checks on a host lacking those assets verify recorded provenance and the local study files only.

| Output | Source and meaning |
|---|---|
| [Probe and clock audit](measure.json) | [Measurement code](../../b4/measure.py) checks source and order pins, initial chunk, pretrial probe boundaries, reservation, reply, drain and speed group assignment. |
| [Clients](clients.json) and [assignment table](assignments.csv) | [Client audit](../../b4/clients.py) checks commands, task and start pairing, noise, terminal outcomes, feedback, latch times, outage censoring and longest runs. |
| [Server audit](dispatch.json) | [Causal replay](../../b4/dispatch_audit.py) reconstructs every event frontier, wait, denial history, batch feasibility, priority tie, send and receipt. |
| [Common service sensitivity](replay.json) | [Scheduling model](../../b4/replay.py) uses every source sequence with every rule at the same three deterministic service curves. |
| [Trial table](trials.csv) and [pooled results](groups.json) | [Summary code](../../b4/analysis.py) reconciles client and server exposure and aggregates over blocks, omissions, processes, patterns and speed strata. |
| [Probe diagnostics](diagnostics.json) | [Exploratory checks](../../b4/diagnostics.py) measure phase imbalance and changes of speed class after the third process. A reviewer challenge after acquisition removes all arms in groups with model service of at least 250 ms. Neither check affects the decision. |
| [Independent output](referee.json) | [Separate checker](referee.py) reads the raw recordings and logs with the Python standard library and rebuilds the original p95 table, schedules and decision. |
| [Decision](decision.json) and [chart](comparison.svg) | [Decision code](../../b4/decision.py) applies exact count comparisons and checks agreement with the independent reconstruction. The [figure](../../b4/figure.py) uses audited aggregates. |

All durations ending in `_ns` are nanoseconds. Probe classes in the main results use the first five calls per matched group. Pooled medians of all 20 calls and measured three-client service are descriptive checks. The label `full` limits the four-arm intersection of issued robot-window indices to entire windows before each trial's first actual exit. It does not require identical physical trajectories. The per-client `status` string records each issued update in order. T means a timely chunk, D means denial or supersession, and L means a returned chunk reached expiry. A loss run includes both D and L. Maxima include zero for assignments with no loss.

## Recording inventory and exception

Each recorded process has one manifest, three rosters, three initial action records and 24 complete trials. The corresponding logs record the trial order and number of ledger entries. A trial contains a five-call warm probe, one treatment, the request and command records, the service ledger, event timestamps and the number of events consumed at each scheduler evaluation.

| Process | Recording | Log |
|---|---|---|
| 1 | [Data](../../runs/b4_fleet_001) | [Trial log](../../runs/b4_fleet_001.log) |
| 2 | [Data](../../runs/b4_fleet_002) | [Trial log](../../runs/b4_fleet_002.log) |
| 3 | [Data](../../runs/b4_fleet_003) | [Trial log](../../runs/b4_fleet_003.log) |
| 4 | [Data](../../runs/b4_fleet_004) | [Trial log](../../runs/b4_fleet_004.log) |

The original SSH launcher returned **143** after process 1 had written all trial files and completion lines. No second process had started. The server log showed shutdown messages without a recorded cause. The GPU was idle at inspection. The last trial had all six drains and all 149 requests accounted for. The independent check verified each log line against the recorded ledger. All trials were retained. Processes 2–4 were launched separately as one sequence using the same device, sources and frozen order. The [continuation log](../../runs/b4_progress.log) records that sequence. The first launcher's shutdown cause remains unknown.

## Collect a fresh replication on the project server

Run only on the existing installation with free GPU 7. The launcher uses the same runtime, checks occupancy and takes the project device lock. Compilation, resets and warm probes remain outside the trial's reservation. Each invocation is a separate model process. Use a new directory to preserve the originals.

```bash
set -euo pipefail
root=$(mktemp -d runs/replicate_b4.XXXXXXXX)
inputs=()
for rep in 1 2 3 4; do
    out="$root/process_$rep"
    CAIA_GPU=7 CAIA_RENDER=egl CAIA_KERNELS=tuned timeout 1100 \
        bash scripts/runtime.sh -m b4.fleet "$out" --repeat "$rep" >"$out.log" 2>&1
    inputs+=("$out")
done
export PATH="$HOME/dex_hand/paper_rnr/vla/openpi/.venv/bin:$PATH"
dest="$root/reports"
mkdir "$dest"
for stage in measure clients dispatch_audit replay; do
    python3 -B -m "b4.$stage" "${inputs[@]}" > "$dest/${stage%_audit}.json"
done
python3 -B -m b4.analysis "$dest" > "$dest/groups.json"
python3 -B -m b4.diagnostics "$dest" "${inputs[@]}" > "$dest/diagnostics.json"
python3 -B paper2/b4/referee.py "${inputs[@]}" > "$dest/referee.json"
python3 -B -m b4.decision "$dest" > "$dest/decision.json"
python3 -B -m b4.figure "$dest" > "$dest/comparison.svg"
```

This repeats the experiment on the same development starts. Rebuilt summaries of identical recordings should match byte for byte. Live calls, per-tick observations, service timings, controller actions and task outcomes can vary across processes. A fresh run is a new measurement.
