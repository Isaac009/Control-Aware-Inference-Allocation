"""Reconstruct the Stage A decision from warm profiles and paced fleet logs.

Only the frozen service profile was used online. Other profiles re-plan each
observed pending set independently and cannot predict changed future arrivals.
All times in the calculations are integer ns on the host monotonic clock.
"""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
from statistics import median

from caia import batching, fleet_report, handoff, opportunities


def bound(profile, period_ns, allowance_ns):
    """Necessary timing conditions for the first two batches, with zero age.

    An exchangeable singleton pair can be merged without violating any
    deadline if the merged service is shorter. This strictly improves
    makespan, contradicting fastest feasible EDF. All remaining shapes must
    accommodate the first two services strictly before latch 4.
    """
    if not {1, 2} <= profile.keys() or min(profile.values()) <= 0 or allowance_ns < 0 or period_ns <= 0:
        raise ValueError("expected positive durations and a joint size-2 option")
    singleton_pair = 2 * profile[1]
    joint = profile[2]
    merged = joint < singleton_pair
    other = min(t for size, t in profile.items() if size >= 2)
    mixed = min(other + profile[1], 2 * other)
    remaining = mixed if merged else min(mixed, singleton_pair)
    equal = 2 * other if merged else min(2 * other, singleton_pair)
    return dict(strict_cutoff_ns=4 * period_ns, allowance_ns=allowance_ns,
                two_singletons_ns=singleton_pair, joint_ns=joint,
                merge_dominates_exchangeable_singletons=merged,
                cheapest_except_two_singletons_ns=mixed,
                earliest_unexcluded_ns=remaining + allowance_ns,
                timing_rules_out_all=remaining + allowance_ns >= 4 * period_ns,
                timing_rules_out_same_size=equal + allowance_ns >= 4 * period_ns)


def snapshot(row, dispatch, profile, period, planning, tail, records=None):
    q = dispatch["pending"]
    now = dispatch["decision"]
    pending = [batching.Request(k, req["enqueued"], req["capture"] + 5*period - 1 - tail)
               for k, req in q.items()]
    plan = batching.plan_batches(pending, now_ns=now, duration_ns=profile,
                                 gpu_free_ns=now + planning, max_wait_ns=row["wait_ns"])
    out = Counter(decisions=1, legal_pairs=0, supported=0, same_size=0, buffer_end=0,
                  multi_pending=int(len(q) > 1),
                  split=int(len(plan) > 1), overload=int(not all(b.on_time for b in plan)))
    for a, b in batching.exchanges(plan):
        out["legal_pairs"] += 1
        def focal(r):
            return handoff.Request(r.request_id, q[r.request_id]["capture"], period)
        early, late = (p.finish_ns + tail for p in plan[:2])
        work = plan[-1].finish_ns - plan[0].start_ns
        shape = str([len(p.requests) for p in plan])
        result = handoff.assess_swap(focal(a), focal(b), "snapshot",
                                    handoff.Plan(early, late, work, shape),
                                    handoff.Plan(late, early, work, shape), decision_ns=now)
        out[result.reason] += 1
        if records is not None:
            records.append(dict(clients=[a.request_id, b.request_id], shape=shape,
                                ticks=[lo for lo, hi in result.bounds], reason=result.reason))
        if result.slots and len(plan[0].requests) == len(plan[1].requests):
            out["same_size"] += 1
    out["decisions_with_choice"] = int(out["supported"] > 0)
    out["decisions_with_same_size_choice"] = int(out["same_size"] > 0)
    return out


def describe(samples):
    values = sorted(samples)
    def rank(p):
        return values[(len(values)*p + 99)//100 - 1]
    return dict(n=len(values), min_ns=values[0], median_ns=median(values),
                p95_ns=rank(95), p99_ns=rank(99), max_ns=values[-1])


def analyze(source, roots):
    raw = (source / "timing.jsonl").read_bytes()
    manifest = json.loads((source / "manifest.json").read_bytes())
    warm = opportunities._warm(manifest, raw)
    frozen = {r["size"]: r["frozen_p95_ns"] for r in opportunities.report(source)["service"]}
    first = json.loads((roots[0] / "manifest.json").read_bytes())
    period, planning, tail = (first[k] for k in ("period_ns", "planning_ns", "return_ns"))
    variants = dict(frozen=frozen,
                    warm_median={k: int(median(v)) for k, v in warm.items()},
                    warm_minimum={k: min(v) for k, v in warm.items()})
    totals, ends, installs = Counter(), Counter(), Counter()
    groups = defaultdict(Counter)
    traces = []
    service = defaultdict(list)
    times = defaultdict(list)
    fingerprints = {}
    clients = {}
    for root in roots:
        meta = json.loads((root / "manifest.json").read_bytes())
        fleet_report.require(
            meta["timing_sha256"] == hashlib.sha256(raw).hexdigest()
            and meta["settings"] == manifest["settings"]
            and {int(k): v for k, v in meta["profile_ns"].items()} == frozen
            and all(first[k] == meta[k] for k in ("period_ns", "planning_ns", "return_ns")),
            "incompatible experiments")
        if root.name in fingerprints:
            raise ValueError("duplicate run")
        fingerprints[root.name] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                   for p in sorted(root.glob("*.json"))}
        for i, c in enumerate(json.loads((root / "clients.json").read_bytes())):
            fleet_report.require(c["freq"]*period == 1_000_000_000 and c["task_id"] != 6
                                 and c == clients.setdefault(i, c), "client mismatch")
        audit = fleet_report.report(root)
        totals.update(audit["totals"])
        for name, report in audit["workloads"].items():
            row = json.loads((root / (name + ".json")).read_bytes())
            ends.update(report["client_end"])
            installs.update(report["install_tick"])
            phase = "sync" if row["spacing_ns"] == 0 else "staggered"
            g = groups[f'{row["clients"]}_{phase}_{row["wait_ns"]//1_000_000}ms']
            g.update(report["stats"])
            # Include the initial five buffered steps and expiry drain. No setup/JIT.
            end = max(max(r["steps"][-1]["latch"] + period, r["steps"][-1]["end"],
                          max((q["ready"] for q in r["requests"]), default=0)) for r in row["robots"])
            elapsed = end - row["base"]
            g.update(workloads=1, clean=int(report["error_free_pacing"]), elapsed_ns=elapsed)
            totals.update(workloads=1, clean=int(report["error_free_pacing"]),
                          elapsed_ns=elapsed,
                          assigned_clients=row["clients"], planned_windows=row["windows"]*row["clients"])
            for d in row["ledger"]:
                s = d["service"]
                service[len(d["batches"][0])].append(s["total_ns"])
                times["planning"].append(s["start_ns"] - d["decision"])
                for key in d["batches"][0]:
                    p = d["pending"][str(key)]
                    r = row["robots"][key]["requests"][p["window"]-1]
                    times["capture_to_ready"].append(r["ready"] - r["capture"])
                    times["capture_to_enqueue"].append(p["enqueued"] - p["capture"])
                    times["queue"].append(d["decision"] - p["enqueued"])
                    times["return"].append(r["ready"] - s["finish_ns"])
            traces.append((root.name, name, row))
    # Scenarios using fleet measurements are retrospective diagnostics only.
    # Larger batches may be absent in practice. Keep a measured fallback for each size.
    for scenario, metric in (("fleet_minimum", "min_ns"), ("fleet_median", "median_ns"),
                             ("fleet_p95", "p95_ns")):
        variants[scenario] = {k: int(describe(service.get(k) or v)[metric]) for k, v in warm.items()}
    checks = {name: Counter() for name in variants}
    witnesses = {name: [] for name in variants}
    for run, name, row in traces:
        for j,d in enumerate(row["ledger"]):
            for variant, profile in variants.items():
                records = []
                checks[variant].update(snapshot(row, d, profile, period, planning, tail, records))
                witnesses[variant].extend(dict(run=run, workload=name, dispatch=j, **record)
                                          for record in records)
    fleet_report.require(totals["requests"] + totals["unissued_windows"] == totals["planned_windows"]
                         and totals["assigned_clients"] == sum(ends.values())
                         and totals["requests"] == sum(installs.values())
                         and checks["frozen"]["decisions_with_choice"] == totals["decisions_with_timing_choice"],
                         "inconsistent totals")
    parity = json.loads((source / "equivalence.json").read_bytes())
    by_clients = defaultdict(Counter)
    for key, group in groups.items():
        by_clients[int(key.split("_")[0])].update(group)
    for group in [totals, *groups.values(), *by_clients.values()]:
        group["choices_per_measured_hour"] = (group["decisions_with_timing_choice"] *
                                              3_600_000_000_000 / group["elapsed_ns"])
    return dict(scope="Stage A engineering. Different profiles replan observed snapshots only. "
                      "A necessary timing condition cannot certify a real opportunity.",
                hashes=fingerprints, profile=source.name, totals=totals, clients=ends, installs=installs,
                warm_fallback_sizes=sorted(set(warm) - set(service)),
                by_clients=dict(sorted(by_clients.items())),
                per_workload=dict(sorted(groups.items())), timing={k: describe(v) for k,v in times.items()},
                service={n: dict(**describe(v), above_budget=sum(t>frozen[n] for t in v))
                         for n,v in sorted(service.items())},
                parity_max={k:max(v[k] for v in parity.values()) for k in next(iter(parity.values()))
                            if k.endswith("_max_abs")},
                sensitivity={name: dict(service_ns=p, bound=bound(p, period, planning + tail),
                                        snapshots=checks[name], legal_pairs=witnesses[name])
                             for name, p in variants.items()})


def write_table(result, path):
    fields = ("workloads", "clean", "elapsed_ns", "requests", "unissued_windows",
              "late", "on_time_tick_5", "robot_steps", "overruns", "dispatches",
              "dispatches_before_first_exit", "one_batch", "split_overload", "split_on_time",
              "multiple_pending", "predicted_overload", "decisions_with_timing_choice",
              "choices_per_measured_hour")
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["clients", "phase", "wait", *fields])
        for key, group in result["per_workload"].items():
            writer.writerow([*key.split("_"), *(group[k] for k in fields)])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("runs", type=Path, nargs="+")
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    result = analyze(args.profile, args.runs)
    if args.csv:
        write_table(result, args.csv)
    print(json.dumps(result, indent=2, allow_nan=False))
