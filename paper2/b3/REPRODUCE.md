# Rebuild the B3 evidence

[Study](README.md) · [Frozen protocol](PROTOCOL.md) · [Independent review](REVIEW.md)

## Verify the recorded experiment

Use Bash, GNU utilities and Python 3.10 or newer with NumPy in the project root. Both project workspaces include the raw runs. Git ignores them. The offline checks need no model, GPU, simulator or network.

```bash
set -euo pipefail
if ! python3 -B -c 'import numpy' 2>/dev/null; then
    export PATH="$HOME/dex_hand/paper_rnr/vla/openpi/.venv/bin:$PATH"
fi
reports=$(mktemp -d)
bash b3/rebuild.sh "$reports"
for f in "$reports"/*; do
    cmp "$f" "paper2/b3/$(basename "$f")"
done
```

The [rebuild script](../../b3/rebuild.sh) checks the [input manifest](inputs.sha256) and the previous four studies, runs their test suites and B3's tests, then regenerates the following files. It rejects a nonempty destination. The launch manifests record the protocol, service curve, acquisition sources, device settings and external asset hashes. An offline rebuild verifies recorded provenance and local files. It cannot rehash resources absent from the offline machine.

| Evidence | What the script checks |
|---|---|
| [Fleet](fleet.json) | Roster, task rotation, exposure, exact noise, command source, admission optimality, delivery and clock order, actual first exit, observed and censored runs |
| [Dispatch](dispatch.json) | Every wait and dispatch against the server's actual event history, including observed drains, evaluation and sleep intervals and service by width |
| [Feedback](feedback.json) | First eligible tick and actual latch, next-buffer consumption, commands and matched observation hashes within and across processes |
| [Mechanism](mechanism.json) | Exploratory one-step wait comparisons on the same observed queues and local admission shortfalls, split at the first exit |
| [Service sensitivity](sensitivity.json) | Exploratory fixed arrival and drain sequences, common service curves, differences against the live losses, and measured timing components |
| [Independent result](referee.json) | [Standalone checker](referee.py) with standard library only, rebuilding the B1 curve, B3 controllers, schedules, costs, matched windows and decision |
| [Trial table](trials.csv), [decision](decision.json) and [chart](comparison.svg) | All cells, pooled numerators and denominators, block, pattern, omission and process sensitivity, reviewer agreement |

Times ending in `_ns` are nanoseconds. In the trial table `last_*` and `drain_ns` are durations since the trial base. `initial_ns` is a separate warmed six-client model call. `full_issued` counts jointly issued indices with capture plus 250 ms at or before the first client exit in every arm on its own clock. `common_issued` only requires the same issued index in all arms. The p95 convention takes the smallest observed value whose empirical cumulative probability reaches 95%.

## Inspect the source data

Each acquisition directory contains a manifest, four rosters, four warm input and timing records and 24 trial files. Each trial stores raw step commands, state and input fingerprints, contacts, response arrays, the admission ledger and the server's observed event sequence. The event cursor in each evaluation records how many notifications the server had actually consumed. A reader may have stamped a new notification that was still in transit.

* [First process](../../runs/b3_fleet_001) · [Log](../../runs/b3_fleet_001.log) · [Manifest](../../runs/b3_fleet_001/manifest.json)
* [Reverse order](../../runs/b3_fleet_002) · [Log](../../runs/b3_fleet_002.log) · [Manifest](../../runs/b3_fleet_002/manifest.json)

## Collect a separate replication

Use the existing server project and B2 installation. The launcher checks occupancy, takes a device lock and uses the project cache and frozen policy. Wait until GPU 7 is free. Fresh observations and host timings may differ. The commands below make new directories under `runs` and leave the archived experiment intact.

```bash
set -euo pipefail
root=$(mktemp -d runs/replicate_b3.XXXXXXXX)
for rep in 1 2; do
    out="$root/process_$rep"
    CAIA_GPU=7 CAIA_RENDER=egl CAIA_KERNELS=tuned timeout 1000 \
        bash scripts/runtime.sh -m b3.fleet "$out" --repeat "$rep" >"$out.log" 2>&1
done
export PATH="$HOME/dex_hand/paper_rnr/vla/openpi/.venv/bin:$PATH"
dest="$root/reports"
mkdir "$dest"
inputs=("$root/process_1" "$root/process_2")
for stage in fleet_audit dispatch_audit feedback mechanism sensitivity; do
    python3 -B -m "b3.$stage" "${inputs[@]}" > "$dest/${stage%_audit}.json"
done
python3 -B paper2/b3/referee.py "${inputs[@]}" > "$dest/referee.json"
python3 -B -m b3.decision "${inputs[@]}" "$dest" > "$dest/decision.json"
python3 -B -m b3.figure "$dest/decision.json" > "$dest/comparison.svg"
```

The two repeats reuse the same 24 starts and development tasks. These commands check run-to-run behavior on those starts. A test on unseen blocks requires a new protocol and new block identities.
