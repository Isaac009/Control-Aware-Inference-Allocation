#!/usr/bin/env bash
# Rebuild B3 from the two archived fleets. No GPU access or model imports.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C OPENBLAS_NUM_THREADS=1
unset PYTHONOPTIMIZE
dest="${1:?supply an empty output directory}"
mkdir -p "$dest"
test -z "$(ls -A "$dest")" || { echo "Use an empty report directory" >&2; exit 1; }
sha256sum --check --quiet paper2/{evidence,b0,b1,b2,b3}/inputs.sha256
for suite in tests b{0,1,2,3}/tests; do
    python3 -m unittest discover -s "$suite"
done
inputs=(runs/b3_fleet_001 runs/b3_fleet_002)
python3 -m b3.fleet_audit "${inputs[@]}" > "$dest/fleet.json"
python3 -m b3.dispatch_audit "${inputs[@]}" > "$dest/dispatch.json"
python3 -m b3.feedback "${inputs[@]}" > "$dest/feedback.json"
python3 -m b3.mechanism "${inputs[@]}" > "$dest/mechanism.json"
python3 -m b3.sensitivity "${inputs[@]}" > "$dest/sensitivity.json"
python3 paper2/b3/referee.py "${inputs[@]}" > "$dest/referee.json"
python3 -m b3.decision "${inputs[@]}" "$dest" > "$dest/decision.json"
python3 -m b3.figure "$dest/decision.json" > "$dest/comparison.svg"
