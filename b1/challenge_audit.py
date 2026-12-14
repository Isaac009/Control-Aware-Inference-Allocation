"""Audit the prospective B1 six-client timing challenge from recorded traces."""

import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path

from b0.control import PERIOD, TTL
from b1.calibration import dispatches
from b1.fleet_audit import SIZES, _check, _coverage, _roster, _streaks, _workload
from b1.screen import inspect, prefix


VERSIONS = ("original", "updated")
PHASES = ("spread", "groups")
BLOCKS = (3, 4, 5)
COUNTS = ("assigned", "issued", "unissued", "served", "missed", "denied",
          "missed_or_denied", "on_time", "terminals", "early_terminals",
          "robot_steps", "overruns", "fallback_steps", "dispatches", "over_total")
OPPORTUNITIES = ("decisions", "decisions_with_swaps", "raw_pairs", "buffered_pairs",
                 "single_cue_pairs", "cue_A_pairs", "cue_B_pairs", "eligible_decisions",
                 "redirect_decisions", "eligible_other_budget_fits_all",
                 "redirect_other_budget_fits_all", "first_A", "first_B", "no_choice")


def _budgets(profile):
    costs = profile["profile_ns"]
    head, tail = profile["planning_ns"], profile["return_ns"]
    _check(set(costs) == set(map(str, SIZES)) and all(type(v) is int and v > 0
           for v in costs.values()) and all(type(v) is int and v >= 0 for v in (head, tail)),
           "invalid timing profile")
    return {s: head + costs[str(s)] + tail for s in SIZES}


def _thresholds(budgets):
    return {s: dict(budget_ns=t, max_feasible_age_ns=TTL-t-1 if t < TTL else None,
                    earliest_tick=t//PERIOD+1 if t < TTL else None,
                    slack_after_one_tick_ns=TTL-PERIOD-t)
            for s, t in budgets.items()}


def _census(row, info, cfg, alternative):
    """Include the first one-sided cue even if it retains the existing grant."""
    profile = _budgets(cfg)
    features = {(i, w): prefix(row, i, w) for i, c in enumerate(row["robots"])
                for w in range(1, len(c["requests"])+1)}
    counts = Counter(dict.fromkeys(OPPORTUNITIES, 0))
    crossings = Counter(requests=0, batches=0, outside_other_budget=0,
                        batches_outside_other_budget=0, changed_tick_if_timely=0)
    first = None
    for j, d in enumerate(row["ledger"]):
        if d["kind"] != "decision":
            continue
        q, now = d["pending"], d["decision"]
        if d["batches"]:
            batch = d["batches"][0]
            size = len(batch)
            changed = 0
            for k in batch:
                age = now-q[k]["capture"]
                here, other = age+profile[size], age+alternative[size]
                _check(here < TTL, "infeasible dispatch")
                changed += other >= TTL
                crossings["changed_tick_if_timely"] += other < TTL and here//PERIOD != other//PERIOD
            crossings.update(requests=size, batches=1, outside_other_budget=changed,
                             batches_outside_other_budget=int(changed > 0))
        if now >= info["first_exit_ns"]:
            continue
        options = inspect(row, d, features, cfg, counts)
        cue = next((opt for opt in options if opt["cue"]), None)
        if cue is None:
            continue
        available = min(v["capture"] for v in q.values()) + TTL - now
        fits = alternative[len(q)] < available
        counts["eligible_other_budget_fits_all"] += fits
        counts["redirect_other_budget_fits_all"] += fits and any(x["cue"] == "B" for x in options)
        if first is None:
            first = dict(index=j, pending=len(q), available_ns=available,
                         other_budget_fits_all=fits, **cue)
    counts["first_"+first["cue"] if first else "no_choice"] += 1
    stats = info["stats"]
    _check(counts["decisions"] == stats["decisions_before_first_exit"]
           and crossings["requests"] == stats["served"]
           and crossings["batches"] == stats["dispatches"], "incomplete timing census")
    return counts, first, crossings


def _rates(stats):
    result = {}
    for key in ("missed", "denied", "missed_or_denied", "on_time"):
        for base in ("issued", "assigned"):
            result[key+"_per_"+base] = stats[key]/stats[base] if stats[base] else None
    result["unissued_per_assigned"] = stats["unissued"]/stats["assigned"]
    result["overruns_per_step"] = stats["overruns"]/stats["robot_steps"]
    return result


def _pool(records, profile):
    stats, opportunities, crossings = Counter(), Counter(), Counter()
    closed, censored, samples = Counter(), Counter(), []
    for w, batches in records:
        stats.update(w["stats"])
        opportunities.update(w["opportunities"])
        crossings.update(w["same_batches"])
        closed.update(w["streaks"]["closed_by_length"])
        censored.update(w["streaks"]["right_censored_by_length"])
        samples.extend(batches)
    return dict(stats=stats, rates=_rates(stats), opportunities=opportunities,
                same_batches=crossings, coverage=_coverage(samples, profile, stats),
                streaks=_streaks(closed, censored))


def _delta(original, updated):
    def difference(a, b):
        return b-a if a is not None and b is not None else None
    return {field: {k: difference(original[field][k], updated[field][k]) for k in keys}
            for field, keys in (("stats", COUNTS), ("rates", original["rates"]),
                                ("opportunities", OPPORTUNITIES))}


def report(root: Path):
    hashes, workloads, paired = {}, {}, {}
    identities, initial, prefixes, keys = {}, {}, {}, {}
    records = {v: [] for v in VERSIONS}

    def load(name):
        data = (Path(root) / name).read_bytes()
        hashes[name] = sha256(data).hexdigest()
        return json.loads(data)

    meta = load("manifest.json")
    profiles = meta["profiles"]
    _check(meta["clock"] == "monotonic_ns" and meta["windows"] == 48
           and set(profiles) == set(VERSIONS)
           and all(meta["modes"][f"6_{p}"] == "fixed" for p in PHASES),
           "unexpected timing challenge design")
    frozen = (Path(__file__).resolve().parents[1] / "paper2/b1/refit.json").read_bytes()
    refit = json.loads(frozen)
    _check(meta["input_hashes"]["refit.json"] == sha256(frozen).hexdigest()
           and profiles == refit["profiles"] and meta["modes"] == refit["modes"],
           "timing challenge differs from the frozen refit")
    budgets = {v: _budgets(profiles[v]) for v in VERSIONS}
    for b in BLOCKS:
        roster = load(f"clients_{b}.json")
        _roster(roster, b, identities)
        for j, phase in enumerate(PHASES):
            cell = f"b{b}_n6_{phase}"
            sequence = VERSIONS if (b+j)%2 == 0 else VERSIONS[::-1]
            end = None
            for order, version in enumerate(sequence):
                name = f"{cell}_{version}"
                row = load(name + ".json")
                _check((row["block"], row["phase"], row["version"], row["mode"],
                        len(row["robots"])) == (b, phase, version, "fixed", 6)
                       and type(row["order"]) is int and row["order"] == order,
                       "unexpected timing workload or arm order")
                _check(end is None or row["base"] > end, "arm chronology mismatch")
                profile = profiles[version]
                info = _workload(row, dict(meta, profile=profile), roster, initial, prefixes, keys)
                end = max(max(c["steps"][-1]["end"], c["requests"][-1]["ready"]
                              if c["requests"] else 0) for c in row["robots"])
                stats = info["stats"]
                stats.update(issued=stats["requests"], on_time=stats["served"]-stats["missed"],
                             early_terminals=sum(c["terminal"] and len(c["steps"]) < 5*(1+meta["windows"])
                                                 for c in row["robots"]))
                _check(stats["issued"]+stats["unissued"] == stats["assigned"] and
                       stats["on_time"]+stats["missed_or_denied"] == stats["issued"],
                       "unaccounted assignment")
                samples = list(dispatches(row))
                other = sequence[1-order]
                opportunities, first, changes = _census(row, info, profile, budgets[other])
                info.update(version=version, order=order, rates=_rates(stats),
                            coverage=_coverage(samples, profile, stats), same_batches=changes,
                            opportunities=opportunities, first=first)
                workloads[name] = info
                records[version].append((info, samples))
            paired[cell] = dict(first_version=sequence[0], **_delta(
                workloads[cell+"_original"], workloads[cell+"_updated"]))
    arms = {v: _pool(records[v], profiles[v]) for v in VERSIONS}
    phase_arms = {p: {v: _pool([(w, xs) for w, xs in records[v] if w["phase"] == p], profiles[v])
                      for v in VERSIONS} for p in PHASES}
    return dict(sha256=hashes, refit_sha256=meta["input_hashes"]["refit.json"],
                workloads=workloads, by_version=arms, by_phase=phase_arms,
                paired=paired, updated_minus_original=_delta(arms["original"], arms["updated"]),
                thresholds={v: _thresholds(budgets[v]) for v in VERSIONS},
                scope="Six paired timing trials per version in three blocks. Starts repeat across "
                      "phases. Noise keys are compared across shared windows. Assigned counts "
                      "request slots, including those unissued after exits. "
                      "Early terminals end before the final command. Misses are served replies "
                      "at or past expiry. Denials include supersessions. Streaks include observed "
                      "right-censored lengths. Coverage rates count strict budget exceedances. "
                      "Opportunities stop at the first client exit. First B counts trials whose "
                      "first one-sided cue would redirect the grant. Same-batch comparisons and "
                      "single-batch fits of all pending clients hold queues and decision times "
                      "fixed. A strict deadline requires positive slack. Paired differences use "
                      "updated minus original. No cue was deployed or scored for task benefit.")


def write_csv(result, path):
    with Path(path).open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        metadata = ("block", "phase", "mode", "version", "order", "clients")
        rate_keys = tuple(result["by_version"]["original"]["rates"])
        writer.writerow(["name", *metadata, *COUNTS, *rate_keys, "longest_streak",
                         "right_censored", "total_budget_exceedance_rate", *OPPORTUNITIES,
                         "first_cue", "first_kind", "first_other_budget_fits_all"])
        for name, w in result["workloads"].items():
            first = w["first"] or {}
            writer.writerow([name, *(w[k] for k in metadata), *(w["stats"][k] for k in COUNTS),
                             *(w["rates"][k] for k in rate_keys), w["streaks"]["longest_observed"],
                             w["streaks"]["right_censored"], w["coverage"]["all"]["rate"]["total"],
                             *(w["opportunities"][k] for k in OPPORTUNITIES), first.get("cue"),
                             first.get("cue_type"), first.get("other_budget_fits_all")])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    data = report(args.root)
    if args.csv:
        write_csv(data, args.csv)
    print(json.dumps(data, indent=2, sort_keys=True, allow_nan=False))
