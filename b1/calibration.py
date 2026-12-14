"""Freeze B1 timing budgets and phase-specific waits from the audited B0 cohort."""

import argparse
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path

from b0.calibration import SIZES, Sample, evaluate, fit, p95
from b0.fleet_audit import MODES, report as audit


ROOT = Path("runs/b0_fleet_001")


def dispatches(trace):
    """B0 keys are strings. Only the first scheduled batch was executed."""
    for event in trace["ledger"]:
        if event["kind"] == "superseded" or not event["batches"]:
            continue
        members = event["batches"][0]
        service = event["service"]
        last = max(trace["robots"][int(k)]["requests"][event["pending"][k]["window"]-1]["ready"]
                   for k in members)
        yield Sample(len(members), service["total_ns"], service["start_ns"] - event["decision"],
                     last - service["finish_ns"])


def choose(workloads):
    """Pool counts within each load and phase before comparing exact fractions."""
    counts, modes = {}, {}
    for w in workloads:
        key = f"{w['clients']}_{w['phase']}"
        totals = counts.setdefault(key, {}).setdefault(w["mode"], dict(issued=0, missed=0, denied=0))
        totals["issued"] += w["stats"]["requests"]
        totals["missed"] += w["stats"]["missed"]
        totals["denied"] += w["stats"]["denied"]
    for key, methods in counts.items():
        if set(methods) != set(MODES) or any(not row["issued"] for row in methods.values()):
            raise ValueError(f"Cannot compare both waits for {key}")
        fractions = {}
        for mode, row in methods.items():
            row["missed_or_denied"] = row["missed"] + row["denied"]
            fractions[mode] = Fraction(row["missed_or_denied"], row["issued"])
            row["rate"] = float(fractions[mode])
        modes[key] = "calendar" if fractions["calendar"] < fractions["fixed"] else "fixed"
    return modes, counts


def _table(samples):
    if {row.size for row in samples} != set(SIZES):
        raise ValueError("Expected B0 fleet observations for every size 1 through 6")
    return fit(samples, warm={})


def selected(counts, modes):
    rows = [counts[key][mode] for key, mode in modes.items()]
    totals = {field: sum(r[field] for r in rows)
              for field in ("issued", "missed", "denied", "missed_or_denied")}
    totals["rate"] = totals["missed_or_denied"] / totals["issued"]
    return totals


def report(root=ROOT):
    checked = audit(Path(root))

    def load(name):
        data = (Path(root) / name).read_bytes()
        if sha256(data).hexdigest() != checked["sha256"][name]:
            raise ValueError("B0 input changed during calibration")
        return json.loads(data)

    original = load("manifest.json")["profile"]
    original["profile_ns"] = {int(k): v for k, v in original["profile_ns"].items()}
    samples = {"0": [], "1": []}
    workloads = checked["workloads"]
    for name, w in workloads.items():
        samples[str(w["block"])].extend(dispatches(load(name + ".json")))
    pooled = samples["0"] + samples["1"]
    if (len(pooled) != checked["totals"]["dispatches"]
            or sum(x.size for x in pooled) != checked["totals"]["served"]):
        raise ValueError("B0 service counts disagree with the audit")
    profile = _table(pooled)
    block_tables = {b: _table(rows) for b, rows in samples.items()}
    modes, counts = choose(workloads.values())
    block_modes, waits = {}, {"pooled": counts}
    for b in samples:
        rows = [w for w in workloads.values() if str(w["block"]) == b]
        block_modes[b], waits[b] = choose(rows)

    per_size = {}
    for size in SIZES:
        rows = [x for x in pooled if x.size == size]
        per_size[size] = dict(n=len(rows), b0_service_ns=original["profile_ns"][size],
                              b1_service_ns=profile["profile_ns"][size],
                              total_p95_ns=p95(x.planning_ns+x.service_ns+x.return_ns for x in rows),
                              total_budget_ns=profile["planning_ns"]+profile["profile_ns"][size]
                              + profile["return_ns"])
    return dict(scope="B0 development traces only. Wait selection pools misses and denials per issued "
                      "request, ties to fixed. Timing fits use all executed batches across both waits. "
                      "Coverage compares fixed traces, with each block also scored on the opposite fit.",
                sha256=checked["sha256"], profile=profile, modes=modes, block_tables=block_tables,
                block_modes=block_modes, waits=waits, per_size=per_size,
                selected=dict(pooled=selected(counts, modes),
                              fit_0_test_1=selected(waits["1"], block_modes["0"]),
                              fit_1_test_0=selected(waits["0"], block_modes["1"])),
                coverage=dict(b0=evaluate(pooled, original), pooled=evaluate(pooled, profile),
                              fit_0_test_1=evaluate(samples["1"], block_tables["0"]),
                              fit_1_test_0=evaluate(samples["0"], block_tables["1"])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=ROOT)
    print(json.dumps(report(parser.parse_args().root), indent=2, sort_keys=True, allow_nan=False))
