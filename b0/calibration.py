"""Calibrate B0 timing from audited Stage A dispatches, including late returns.

The second sweep is excluded from the first fit, but both are development runs.
Changing the planner could change the dispatches. These checks score fixed traces.
"""
import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from caia.fleet_report import report as audit_fleet
from caia.opportunities import _warm


SIZES = range(1, 7)
PLAN_FLOOR = 500_000
RETURN_FLOOR = 2_000_000


class Sample(NamedTuple):
    size: int
    service_ns: int
    planning_ns: int
    return_ns: int


def dispatches(trace):
    for d in trace["ledger"]:
        members = d["batches"][0]  # Only the first planned batch executes.
        if len(members) not in SIZES:
            raise ValueError("Unexpected dispatch size")
        service = d["service"]
        last = max(trace["robots"][i]["requests"][d["pending"][str(i)]["window"] - 1]["ready"]
                   for i in members)
        yield Sample(len(members), service["total_ns"], service["start_ns"] - d["decision"],
                     last - service["finish_ns"])


def p95(values):
    times = sorted(values)
    if not times or any(type(ns) is not int or ns < 0 for ns in times):
        raise ValueError("Expected nonempty nonnegative integer times")
    return times[(95 * len(times) - 1) // 100]


def fit(samples, warm):
    """Prefix maximum for service, scalar maxima over sizes for overheads."""
    profile, details = {}, {}
    service, planning, tail = 0, PLAN_FLOOR, RETURN_FLOOR
    for size in SIZES:
        rows = [x for x in samples if x.size == size]
        raw = p95([x.service_ns for x in rows] if rows else warm[size])
        plan = p95(x.planning_ns for x in rows) if rows else None
        ret = p95(x.return_ns for x in rows) if rows else None
        service = profile[size] = max(service, raw)
        planning = max(planning, plan or 0)
        tail = max(tail, ret or 0)
        details[size] = dict(n=len(rows), weak_sample=len(rows) < 20,
                             source="fleet" if rows else "warm_fallback",
                             service_p95_ns=raw, planning_p95_ns=plan, return_p95_ns=ret)
    return dict(profile_ns=profile, planning_ns=planning, return_ns=tail, per_size=details)


def evaluate(samples, table):
    """Strict budget exceedances. The total runs from decision to last receipt."""
    def counts(rows):
        n = len(rows)
        plan, tail = table["planning_ns"], table["return_ns"]
        profile = table["profile_ns"]
        over = dict(service=sum(x.service_ns > profile[x.size] for x in rows),
                    planning=sum(x.planning_ns > plan for x in rows),
                    return_path=sum(x.return_ns > tail for x in rows),
                    total=sum(x.service_ns + x.planning_ns + x.return_ns >
                              profile[x.size] + plan + tail for x in rows))
        return dict(n=n, over=over, rate={k: v / n if n else None for k, v in over.items()})

    return dict(all=counts(samples), per_size={
        size: counts([x for x in samples if x.size == size]) for size in SIZES})


def waits(workloads):
    """Include unissued slots after exits so attrition remains visible."""
    result = {}
    for label, size in (("all", None), ("4", 4), ("5", 5), ("6", 6)):
        runs = [w for w in workloads if 4 <= w["clients"] <= 6 and size in (None, w["clients"])]
        if not runs:
            continue
        result[label] = {}
        for wait in (0, 5_000_000):
            rows = [w for w in runs if w["wait_ns"] == wait]
            issued = sum(r["stats"]["requests"] for r in rows)
            assigned = issued + sum(r["stats"]["unissued_windows"] for r in rows)
            misses = sum(r["stats"]["late"] for r in rows)
            ends = {k: sum(r["client_end"].get(k, 0) for r in rows)
                    for k in ("expired", "terminal", "complete")}
            result[label][wait] = dict(trials=len(rows), clients=sum(ends.values()), client_end=ends,
                                       assigned=assigned, issued=issued, misses=misses,
                                       unissued=assigned - issued, misses_per_issued=misses / issued if issued else None,
                                       on_time_per_assigned=(issued - misses) / assigned if assigned else None)
    return result


def report(root=Path("runs")):
    root = Path(root)
    inputs = {}

    def read(path):
        data = (root / path).read_bytes()
        inputs[path] = sha256(data).hexdigest()
        return data

    warm = _warm(json.loads(read("profile_002/manifest.json")), read("profile_002/timing.jsonl"))
    sweeps, workloads = {}, {}
    stage_a = None
    for name in ("fleet_001", "fleet_002"):
        meta = json.loads(read(name + "/manifest.json"))
        table = dict(profile_ns={s: meta["profile_ns"][str(s)] for s in SIZES},
                     planning_ns=meta["planning_ns"], return_ns=meta["return_ns"])
        if (meta["timing_sha256"] != inputs["profile_002/timing.jsonl"]
                or (stage_a is not None and table != stage_a)):
            raise ValueError("Inconsistent Stage A calibration")
        stage_a = table
        audited = audit_fleet(root / name)["workloads"]
        workloads[name] = list(audited.values())
        sweeps[name] = []
        for key, run in audited.items():
            path = f"{name}/{key}.json"
            data = read(path)
            if inputs[path] != run["sha256"]:
                raise ValueError("Trace changed during audit")
            sweeps[name].extend(dispatches(json.loads(data)))

    first, second = sweeps["fleet_001"], sweeps["fleet_002"]
    initial = fit(first, warm)
    holdout = dict(stage_a=evaluate(second, stage_a), fit_001=evaluate(second, initial))
    comparison = {name: waits(rows) for name, rows in workloads.items()}
    comparison["pooled"] = waits(workloads["fleet_001"] + workloads["fleet_002"])
    return dict(scope="Development timing only. Fleet 002 is held out only from fit_001. "
                      "Wait comparisons are descriptive, subject to attrition and workload changes.",
                method="Per-dispatch nearest-rank p95 by executed size. Weak below 20 dispatches "
                       "where p95 equals the maximum. Cumulative maximum for service, scalar "
                       "maxima for planning and last receipt with 500000 and 2000000 ns floors. "
                       "Component p95s do not guarantee joint coverage. Wait keys are ns.",
                inputs=inputs, stage_a=stage_a, fit_001=initial, holdout_002=holdout,
                refit=fit(first + second, warm), waits=comparison)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path("runs"))
    print(json.dumps(report(parser.parse_args().root), indent=2, sort_keys=True, allow_nan=False))
