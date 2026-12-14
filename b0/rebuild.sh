#!/usr/bin/env bash
# Reconstruct the full B0 evidence from existing experimental logs. No GPU.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C
dest="$1"
mkdir -p "$dest"
sha256sum --check --quiet paper2/evidence/inputs.sha256
python3 -m unittest discover -s tests
python3 -m unittest discover -s b0/tests
python3 -m b0.calibration > "$dest/calibration.json"
python3 -m b0.control_audit runs/b0_controls_001 > "$dest/controls.json"
python3 -m b0.fleet_audit runs/b0_fleet_001 > "$dest/fleet.json"
python3 -m b0.screen runs/b0_fleet_001 > "$dest/screen.json"
python3 -m b0.diagnostics runs/b0_fleet_001 --csv "$dest/trials.csv" > "$dest/diagnostics.json"
python3 - "$dest" <<'PY'
from hashlib import sha256
import json
from pathlib import Path
import sys

out = Path(sys.argv[1])
def check(path, expected):
    if sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError("changed input: "+str(path))

for name in ("controls","fleet","pairs"):
    meta = json.loads((Path("runs")/("b0_"+name+"_001")/"manifest.json").read_text())
    for k,h in {**meta["sha256"],**meta["b0_sources"]}.items():
        if not Path(k).is_absolute():
            check(Path(k),h)
    if name == "fleet":
        for k,h in meta["inputs"].items():
            check((Path("paper2/b0") if k=="PROTOCOL.md" else out)/k,h)
    if name == "pairs":
        check(out/"screen.json",meta["screen_sha256"])
PY
python3 -m b0.paired_audit runs/b0_pairs_001 runs/b0_fleet_001 "$dest/screen.json" \
    --csv "$dest/outcomes.csv" > "$dest/outcomes.json"
sha256sum paper2/evidence/{inputs.sha256,stage_a.json} paper2/b0/PROTOCOL.md \
    b0/*.py b0/*.sh b0/tests/*.py runs/b0_{controls,fleet,pairs}_001/* > "$dest/inputs.sha256"
