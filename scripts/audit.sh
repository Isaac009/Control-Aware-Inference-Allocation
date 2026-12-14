#!/usr/bin/env bash
# Rebuild the engineering summaries from new or mirrored raw logs without GPU access.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C
target="$1"
mkdir -p "$target"
python3 -m unittest discover -s tests
for name in controls_001 egl_controls_001; do
    python3 -m caia.controls_report "runs/$name" > "$target/$name.json"
done
for name in profile_001 profile_002; do
    python3 -m caia.opportunities "runs/$name" > "$target/$name.json"
done
python3 -m caia.live_report runs/live_001 > "$target/live_001.json"
for name in fleet_001 fleet_002; do
    python3 -m caia.fleet_report "runs/$name" > "$target/$name.json"
done
python3 -m caia.stage_a runs/profile_002 runs/fleet_001 runs/fleet_002 \
    --csv "$target/by_load.csv" > "$target/stage_a.json"
sha256sum .gitignore scripts/*.sh caia/*.py tests/*.py \
    runs/{controls_001,egl_controls_001,profile_001,profile_002,live_001,fleet_001,fleet_002}/* \
    > "$target/inputs.sha256"
