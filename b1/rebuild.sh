#!/usr/bin/env bash
# Rebuild the saved B1 reports using standard-library Python, with all checks enabled.
set -euo pipefail
cd "$(dirname "$0")/.."
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
unset PYTHONOPTIMIZE
dest="$1"
mkdir -p "$dest"
test -z "$(ls -A "$dest")" || { echo "Use a new output directory" >&2; exit 1; }
sha256sum --check --quiet paper2/evidence/inputs.sha256
sha256sum --check --quiet paper2/b0/inputs.sha256
python3 -m unittest discover -s tests
python3 -m unittest discover -s b0/tests
python3 -m unittest discover -s b1/tests
fleet=runs/b1_fleet_001
challenge=runs/b1_challenge_001
python3 -m b1.calibration > "$dest/calibration.json"
python3 -m b1.controls runs/b1_controls_002 > "$dest/controls.json"
python3 -m b1.fleet_audit "$fleet" > "$dest/fleet.json"
python3 -m b1.screen "$fleet" --calibration "$dest/calibration.json" \
    --csv "$dest/trials.csv" > "$dest/screen.json"
python3 -m b1.refit "$fleet" > "$dest/refit.json"
python3 -m b1.challenge_audit "$challenge" --csv "$dest/challenge.csv" > "$dest/challenge.json"
python3 -m b1.streak_contacts "$fleet" "$challenge" "$dest" > "$dest/streaks.json"
python3 -m b1.probe_audit "$challenge" "$fleet" "$dest/screen.json" > "$dest/probes.json"
python3 -m b1.replay_audit runs/b1_pairs_001 "$fleet" "$dest/screen.json" \
    --diagnostic runs/b1_replay_001 --csv "$dest/outcomes.csv" > "$dest/outcomes.json"
python3 -m b1.repeat_audit "$fleet" runs/b1_pairs_001 runs/b1_pairs_002 "$dest/screen.json" > "$dest/repeat.json"
python3 - "$dest" <<'PY'
from hashlib import sha256
import json
from pathlib import Path
import sys
out = Path(sys.argv[1])
def check(path, expected):
    if sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError("changed input "+str(path))
for run in ("controls_001","controls_002","fleet_001","pairs_001","challenge_001","replay_001","pairs_002"):
    m = json.loads((Path("runs")/("b1_"+run)/"manifest.json").read_bytes())
    for k, h in {**m["sha256"], **m["b0_sources"], **m["b1_sources"]}.items():
        if run == "controls_001" and k == "b1/qualify.py":
            k = "b1/history/qualify_001.py"
        if not Path(k).is_absolute():
            check(Path(k),h)
    for k,h in {**m.get("inputs",{}), **m.get("input_hashes",{})}.items():
        check((Path("paper2/b1") if k.endswith(".md") else out)/k,h)
    if "screen_sha256" in m:
        check(out/"screen.json",m["screen_sha256"])
    if "diagnostic" in m:
        check(Path("paper2/b1/REPLAY.md"),m["diagnostic"])
    if "source" in m:
        check(Path("runs/b0_controls_001/reference.json"),m["source"])
PY
python3 paper2/b1/referee_check.py > "$dest/review_b0.json"
python3 paper2/b1/referee_results.py --pairs --challenge --replay --repeat > "$dest/review_b1.json"
sha256sum paper2/b0/inputs.sha256 b1/*.py b1/*.sh b1/history/*.py b1/tests/*.py \
    paper2/b1/{PROTOCOL,REVIEW,CHALLENGE,REPLAY,REPEAT}.md paper2/b1/referee*.py \
    runs/b1_{controls_001,controls_002,fleet_001,pairs_001,challenge_001,replay_001,pairs_002}/* \
    runs/b1_{controls_001,controls_002,fleet_001,pairs_001,challenge_001,replay_001,pairs_002}.log > "$dest/inputs.sha256"
