#!/usr/bin/env bash
# From archived inputs to a fresh B4 report directory. No GPU or simulator.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C OPENBLAS_NUM_THREADS=1
unset PYTHONOPTIMIZE
dest="${1:?supply an empty output directory}"
mkdir -p "$dest"
test -z "$(ls -A "$dest")" || { echo "Use an empty report directory" >&2; exit 1; }
sha256sum --check --quiet paper2/{evidence,b0,b1,b2,b3,b4}/inputs.sha256
for suite in tests b{0,1,2,3,4}/tests; do
    python3 -m unittest discover -s "$suite"
done
inputs=(runs/b4_fleet_00{1,2,3,4})
python3 -m b4.measure "${inputs[@]}" > "$dest/measure.json"
python3 -m b4.clients "${inputs[@]}" > "$dest/clients.json"
python3 -m b4.dispatch_audit "${inputs[@]}" > "$dest/dispatch.json"
python3 -m b4.replay "${inputs[@]}" > "$dest/replay.json"
python3 -m b4.analysis "$dest" > "$dest/groups.json"
python3 -m b4.diagnostics "$dest" "${inputs[@]}" > "$dest/diagnostics.json"
python3 paper2/b4/referee.py "${inputs[@]}" > "$dest/referee.json"
python3 -m b4.decision "$dest" > "$dest/decision.json"
python3 -m b4.figure "$dest" > "$dest/comparison.svg"
