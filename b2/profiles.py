"""Freeze B1-derived service curves for B2. No B2 outcomes enter this file."""
import json
from hashlib import sha256
from pathlib import Path
from b1.calibration import dispatches


def profiles():
    root = Path("runs/b1_fleet_001")
    tables = json.loads(Path("paper2/b1/refit.json").read_bytes())
    samples = {str(i):[] for i in range(1,7)}
    for name, expected in tables["source"].items():
        data = (root/name).read_bytes()
        if sha256(data).hexdigest() != expected:
            raise ValueError(name)
        if not name.startswith("b"):
            continue
        for s in dispatches(json.loads(data)):
            samples[str(s.size)].append(s.service_ns)
    result = tables["profiles"]
    for label, pct in (("fast",5),("minimum",0)):
        # Width-specific observed service only. Use raw values, no smoothing.
        costs = {k:sorted(v)[max(0,(pct*len(v)-1)//100)] for k,v in samples.items()}
        result[label] = dict(profile_ns=costs, planning_ns=0, return_ns=0)
    for p in result.values():
        v = [p["profile_ns"][str(i)] for i in range(1,7)]
        if v != sorted(v) or min(v) <= 0:
            raise ValueError("nonmonotone timing assumption")
    return dict(profiles=result, sizes={k:len(v) for k,v in samples.items()},
                scope="Original and updated are frozen B0 and B1 p95 fits including allowances. "
                      "Fast uses B1 nearest-rank p05 and minimum uses observed B1 minima. Both "
                      "omit planning and delivery. These are empirical sensitivities.")


if __name__ == "__main__":
    print(json.dumps(profiles(),sort_keys=True,indent=2))
