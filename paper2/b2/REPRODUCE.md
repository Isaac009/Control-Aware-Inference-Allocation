# Reproduce the B2 evidence

[Decision and experiments](README.md) · [Prespecified protocol](PROTOCOL.md) · [Independent review](REVIEW.md)

## Offline verification

Start in the project root. The local and SFTP workspaces include the raw archives under `runs/`. Git ignores them. Use Python 3.10 or newer with NumPy, GNU utilities and Bash. On the project server the OpenPI virtual environment already supplies NumPy. The offline analysis needs no GPU, policy, model downloads or network access.

```bash
set -euo pipefail
# On the project server, use the existing environment.
if ! python3 -B -c 'import numpy' 2>/dev/null; then
    export PATH="$HOME/dex_hand/paper_rnr/vla/openpi/.venv/bin:$PATH"
fi
sha256sum --check --quiet paper2/b2/inputs.sha256
reports=$(mktemp -d)
bash b2/rebuild.sh "$reports"
for f in "$reports"/*; do
    cmp "$f" "paper2/b2/$(basename "$f")"
done
```

[The rebuild](../../b2/rebuild.sh) checks the Stage A, B0 and B1 hashes and tests. It regenerates the following B2 evidence and verifies launch-time hashes of the local acquisition code. Absolute paths identify external dependencies in the original manifests. The offline run checks provenance across recordings and cannot read missing server assets. The standalone reviewer uses only files and NumPy. Run `python3 -B paper2/b2/referee.py` separately to inspect that reconstruction.

| Input data | Generated evidence |
|---|---|
| [B1 dispatches](../../runs/b1_fleet_001), [frozen fit](../b1/refit.json) | [Four timing profiles](profiles.json) |
| [Twelve paced trials](../../runs/b2_fleet_001) | [Trial table](trials.csv), [fleet audit](fleet.json), [every queue](scarcity.json), [all-served schedule certificates](oracle.json) |
| [Exploratory design](CHALLENGE.md), [six timing replays](../../runs/b2_probe_001) | [Plans and median costs](plans.json), [median certificates](median.json), [timing results](probes.json) |
| [EGL cameras](../../runs/b2_observe_001), [single-thread OSMesa](../../runs/b2_software_001) | [Observed variation](observe.json), [software control](software.json) |
| [Tuned 1](../../runs/b2_tuned_001), [tuned 2](../../runs/b2_tuned_002), [strict 1](../../runs/b2_strict_001), [strict 2](../../runs/b2_strict_002) | [Device 7 fixed arrays and feedback](feedback.json) |
| [Device 5 strict 1](../../runs/b2_strict5_001), [device 5 strict 2](../../runs/b2_strict5_002) | [Second-device sensitivity](replication.json) |
| [Integrated control 1](../../runs/b2_integrated_001), [integrated control 2](../../runs/b2_integrated_002) | [Combined renderer and kernel audit](integrated.json) |
| [Independent checker](referee.py) | [Review data](review.json) |

The inference archives store raw contiguous tensors in ZIP files. Each descriptor in `service.json` or the integrated `sham.json` specifies file, dtype, shape and SHA-256. No pickled arrays are needed. Exact equality includes dtype and bytes. The original controller adds commands at a prescribed tick. Duration fields in these controls never decide handoff time.

## Fresh measurements

Follow the [project setup](../../README.md). Only the four development tasks are used. Keep previous runs intact. The launcher checks occupancy and locks one device. The primary workload and all queue probes ran on GPU 7. The optional second-device strict sensitivity ran on GPU 5. The [device note](DEVICE.md) explains why. GPU 7 was occupied at the first strict confirmation attempt and retry. The [first guard log](../../runs/b2_strict_002.log) and [retry](../../runs/b2_strict_retry.log) contain no samples. The successful run wrote [a separate log](../../runs/b2_strict_confirm.log). A [GPU 6 attempt](../../runs/b2_strict6_001.log) failed at the simulator's EGL device check before acquisition.

These commands reprise the protocol with fresh processes. GPU measurements run serially. Select a free device with the corresponding renderer. If the guard refuses a run, leave the other workload alone. Files below use new output paths. The archived B1 and B2 fleets supply the fixed inputs to the respective diagnostic scripts.

```bash
set -euo pipefail
export PATH="$HOME/dex_hand/paper_rnr/vla/openpi/.venv/bin:$PATH"
export CAIA_GPU=7 CAIA_RENDER=egl CAIA_KERNELS=tuned
dest=$(mktemp -d runs/repeat-b2.XXXXXXXX)
timeout 300 bash scripts/runtime.sh -m b2.observe "$dest/observe" --fleet runs/b1_fleet_001
CAIA_GPU=cpu LP_NUM_THREADS=1 CAIA_KERNELS=strict timeout 600 bash scripts/runtime.sh -m b2.software "$dest/software" --fleet runs/b1_fleet_001
timeout 850 bash scripts/runtime.sh -m b2.fleet "$dest/fleet" --fleet runs/b1_fleet_001
python3 -B -m b2.fleet_audit "$dest/fleet" --csv "$dest/trials.csv" > "$dest/fleet.json"
python3 -B -m b2.oracle "$dest/fleet" "$dest/fleet.json" paper2/b2/profiles.json > "$dest/oracle.json"
python3 -B -m b2.scarcity "$dest/fleet" "$dest/fleet.json" paper2/b2/profiles.json "$dest/oracle.json" > "$dest/scarcity.json"
timeout 520 bash scripts/runtime.sh -m b2.probe "$dest/probes" --fleet runs/b2_fleet_001 --plans paper2/b2/plans.json
python3 -B -m b2.probe_audit "$dest/probes" runs/b2_fleet_001 paper2/b2/plans.json > "$dest/probes.json"
for mode in tuned strict; do
    for repeat in 1 2; do
        CAIA_KERNELS="$mode" timeout 430 bash scripts/runtime.sh -m b2.feedback "$dest/${mode}_$repeat"
    done
done
python3 -B -m b2.feedback_audit "$dest/tuned_1" "$dest/tuned_2" "$dest/strict_1" "$dest/strict_2" > "$dest/feedback.json"
for repeat in 1 2; do
    CAIA_RENDER=osmesa LP_NUM_THREADS=1 CAIA_KERNELS=strict timeout 450 bash scripts/runtime.sh -m b2.integrated "$dest/software_$repeat"
done
python3 -B -m b2.integrated_audit "$dest/software_1" "$dest/software_2" > "$dest/integrated.json"
```

The optional sensitivity repeats the strict `b2.feedback` calls with `CAIA_GPU=5` and distinct paths. Pass those two paths to the same auditor. Each paired comparison requires a common device.

The offline byte check and a fresh measurement answer different questions. Timing, simulated trajectories and rendered values can vary between fresh runs. Use the new fleet's complete census when testing the selection rule. The six-queue addendum is specific to its archived shortfalls. Do not silently transplant its selected inputs to a new fleet. All branches, tapes and controls are development evidence.
