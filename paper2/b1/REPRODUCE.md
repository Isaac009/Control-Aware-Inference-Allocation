# Reproducing the B1 evidence

[Study report](README.md) · [Frozen protocol](PROTOCOL.md) · [Timing challenge](CHALLENGE.md) · [Case 1 diagnostic](REPLAY.md) · [Full repeat](REPEAT.md)

## Reconstruct the archived reports offline

The local workspace and the SFTP project include the raw runs. Git ignores these and the runtime cache. Use the project root, GNU shell utilities and Python 3.10 or newer with assertions enabled. This step reads the saved data and uses no GPU, model, network or third-party packages.

```bash
set -euo pipefail
sha256sum --check --quiet paper2/b1/inputs.sha256
dest=$(mktemp -d)
bash b1/rebuild.sh "$dest"
for f in "$dest"/*; do
  cmp "$f" "paper2/b1/$(basename "$f")"
done
```

[The rebuild](../../b1/rebuild.sh) verifies the earlier Stage A and B0 checksum files, runs their tests and B1's, reconstructs calibration, fleet, contact, treatment and timing reports, and checks the recorded project source hashes. Absolute paths in the manifest refer to external server assets. The offline audit checks the recorded values across runs. It cannot verify external asset bytes from a machine lacking those files. The final two reports come from the independent reviewer's scripts, which import no project modules.

| Evidence | Rebuild source |
|---|---|
| [Contact controls](controls.json) | [Initial failed check](../../runs/b1_controls_001.log), [its archived code](../../b1/history/qualify_001.py) and [corrected interleaved check](../../runs/b1_controls_002) |
| [Service estimates](calibration.json), [refitted estimates](refit.json) | B0 and B1 dispatch timings respectively |
| [Fleet](fleet.json), [case selection](screen.json), [trial table](trials.csv) | [B1 paced clients and queue decisions](../../runs/b1_fleet_001) |
| [Assignment scores](outcomes.json), [draws](outcomes.csv) | [Original matched histories](../../runs/b1_pairs_001) with [case 1 diagnostic](../../runs/b1_replay_001) reported separately |
| [Process repeat](repeat.json) | [Second invocation of the original executable](../../runs/b1_pairs_002) compared with the first |
| [Fresh trials](challenge.json), [paired timings](challenge.csv), [queue probes](probes.json), [contact during outages](streaks.json) | [Prospective challenge](../../runs/b1_challenge_001) and original source trials |
| [Independent B0 reconstruction](review_b0.json) and [B1 checks](review_b1.json) | [Premise check](referee_check.py) and [results check](referee_results.py) |

### Known strict-audit failure

The original strict command below is expected to stop at the first unmatched follow-up observation. Its test remains active. The archived results use [a separate audit](../../b1/replay_audit.py) bound to the specific original and diagnostic input digests. It records the inconsistent observations and tests omission of the affected case. Run the strict audit for any fresh dataset. An unexpected mismatch needs a new investigation.

```bash
python3 -B -m b1.paired_audit runs/b1_pairs_001 runs/b1_fleet_001 paper2/b1/screen.json
```

The two independent scripts can be run separately with `python3 -B paper2/b1/referee_check.py` and `python3 -B paper2/b1/referee_results.py --pairs --challenge --replay --repeat`. Case numbers in the report are one-based. Filenames, trial blocks, draw indices and command offsets start at zero. In the outcomes CSV, A is the deadline recipient, B the denied substitute. Columns for each robot proceed from grant to one denial to two denials.

## Fresh GPU measurements

Use the existing project server setup described in [the root guide](../../README.md). The [fleet manifest](../../runs/b1_fleet_001/manifest.json) fixes the adapter, tuned XLA file, EGL and GPU identity. The runner uses one free device, checks occupancy and takes an exclusive project lock. The archived experiments ran on device 7. Run serially from the project root. These commands create fresh directories and retain the archived inputs.

```bash
set -euo pipefail
export CAIA_GPU=7 CAIA_RENDER=egl CAIA_KERNELS=tuned
new=$(mktemp -d runs/b1-repeat.XXXXXXXX)
timeout 500 bash scripts/runtime.sh -m b1.qualify "$new/controls"
python3 -B -m b1.controls "$new/controls" > "$new/controls.json"
cmp "$new/controls.json" paper2/b1/controls.json
timeout 950 bash scripts/runtime.sh -m b1.fleet "$new/fleet"
python3 -B -m b1.screen "$new/fleet" --csv "$new/trials.csv" > "$new/screen.json"
if python3 -c 'import json,sys; sys.exit(int(not json.load(open(sys.argv[1]))["pilot"]))' "$new/screen.json"; then
  timeout 950 bash scripts/runtime.sh -m b1.paired "$new/pairs" --fleet "$new/fleet" --screen "$new/screen.json"
  python3 -B -m b1.paired_audit "$new/pairs" "$new/fleet" "$new/screen.json" --csv "$new/outcomes.csv" > "$new/outcomes.json"
fi
```

The frozen B0 estimates, wait choices and contact validation in `paper2/b1` are inputs to the fleet run. New arrivals will usually give different eligible decisions. Preserve the full census even with no selections. Use this separate block for the original selection, frozen timing tables and diagnostic. Set a new directory each time. No new task starts are needed for the matched repeats.

```bash
set -euo pipefail
export CAIA_GPU=7 CAIA_RENDER=egl CAIA_KERNELS=tuned
new=$(mktemp -d runs/b1-check.XXXXXXXX)
fleet=runs/b1_fleet_001
screen=paper2/b1/screen.json
timeout 950 bash scripts/runtime.sh -m b1.challenge "$new/challenge" --fleet "$fleet"
python3 -B -m b1.challenge_audit "$new/challenge" --csv "$new/challenge.csv" > "$new/challenge.json"
python3 -B -m b1.probe_audit "$new/challenge" "$fleet" "$screen" > "$new/probes.json"
timeout 500 bash scripts/runtime.sh -m b1.replay "$new/diagnostic" --fleet "$fleet" --screen "$screen"
timeout 950 bash scripts/runtime.sh -m b1.paired "$new/pairs" --fleet "$fleet" --screen "$screen"
python3 -B -m b1.repeat_audit "$fleet" runs/b1_pairs_001 "$new/pairs" "$screen" > "$new/repeat.json"
```

A fresh execution may change observations, actions and outcomes even with fixed per-client keys. Compare complete histories and terminal outcomes separately. Only the offline reconstruction is expected to match the archived bytes. No commands train a policy, issue hardware commands, or use the reserved Task 6 data.
