#!/usr/bin/env bash
# Reconstruct the B2 study using NumPy and the standard library only.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C OPENBLAS_NUM_THREADS=1
unset PYTHONOPTIMIZE
dest="${1:?supply a new empty report directory}"
mkdir -p "$dest"
test -z "$(ls -A "$dest")" || { echo "Use an empty output directory" >&2; exit 1; }
sha256sum --check --quiet paper2/evidence/inputs.sha256
sha256sum --check --quiet paper2/b0/inputs.sha256
sha256sum --check --quiet paper2/b1/inputs.sha256
python3 -m unittest discover -s tests
python3 -m unittest discover -s b0/tests
python3 -m unittest discover -s b1/tests
python3 -m unittest discover -s b2/tests

fleet=runs/b2_fleet_001
python3 -m b2.profiles > "$dest/profiles.json"
python3 -m b2.fleet_audit "$fleet" --csv "$dest/trials.csv" > "$dest/fleet.json"
python3 -m b2.oracle "$fleet" "$dest/fleet.json" "$dest/profiles.json" > "$dest/oracle.json"
python3 -m b2.scarcity "$fleet" "$dest/fleet.json" "$dest/profiles.json" "$dest/oracle.json" > "$dest/scarcity.json"
cp paper2/b2/CHALLENGE.md "$dest/"
python3 -m b2.plans "$fleet" "$dest" > "$dest/plans.json"
python3 -m b2.oracle "$fleet" "$dest/fleet.json" "$dest/plans.json" > "$dest/median.json"
python3 -m b2.probe_audit runs/b2_probe_001 "$fleet" "$dest/plans.json" > "$dest/probes.json"
python3 -m b2.observe_audit runs/b2_observe_001 > "$dest/observe.json"
python3 -m b2.software_audit runs/b2_software_001 > "$dest/software.json"
python3 -m b2.feedback_audit runs/b2_tuned_001 runs/b2_tuned_002 runs/b2_strict_001 runs/b2_strict_002 > "$dest/feedback.json"
python3 -m b2.feedback_audit runs/b2_strict5_001 runs/b2_strict5_002 --extra runs/b2_strict_001 > "$dest/replication.json"
python3 -m b2.integrated_audit runs/b2_integrated_001 runs/b2_integrated_002 > "$dest/integrated.json"
python3 -m b2.decision "$dest" > "$dest/decision.json"
python3 paper2/b2/referee.py > "$dest/review.json"

runs=(runs/b2_{observe_001,software_001,fleet_001,tuned_001,tuned_002,strict_001,strict_002,strict5_001,strict5_002,probe_001,integrated_001,integrated_002})
python3 - "$dest" "${runs[@]}" <<'PY'
from hashlib import sha256
from pathlib import Path
import sys,json
out=Path(sys.argv[1])
def check(path,digest):
    if sha256(Path(path).read_bytes()).hexdigest()!=digest:
        raise ValueError("input mismatch "+str(path))
for root in map(Path,sys.argv[2:]):
    d=json.loads((root/"manifest.json").read_bytes())
    for field in ("sha256","b0_sources","b1_sources","b2_sources"):
        for path,h in d.get(field,{}).items():
            if not Path(path).is_absolute():
                check(path,h)
    if "acquisition" in d:
        check("b2/observe.py",d["acquisition"])
    for k,h in d.get("inputs",{}).items():
        check(Path("runs/b1_fleet_001")/k if "/" not in k else k,h)
    if "plans" in d:
        check(out/"plans.json",d["plans"])
        check("paper2/b2/DEVICE.md",d["device_plan"])
    for k,h in d.get("input_hashes",{}).items():
        check((out if k=="profiles.json" else Path("paper2/b1" if k=="refit.json" else "paper2/b2"))/k,h)
PY
files=()
for r in "${runs[@]}"; do files+=("$r"/* "$r.log"); done
sha256sum paper2/b1/{inputs.sha256,refit.json,screen.json} b2/*.py b2/*.sh b2/tests/*.py \
    paper2/b2/{PROTOCOL,FEEDBACK,DEVICE,CHALLENGE}.md paper2/b2/referee.py \
    "${files[@]}" runs/b2_{strict_retry,strict_confirm,strict6_001}.log > "$dest/inputs.sha256"
