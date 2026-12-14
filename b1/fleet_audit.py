"""Offline checks of the B1 fleet roster, timing, contacts and service outages."""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path

from b0.calibration import SIZES, evaluate
from b0.fleet_audit import MODES, PHASES, TASKS, TTL, audit
from b1.calibration import dispatches
from b1.contact import TARGETS, classify


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _roster(clients, block, identities):
    _check(len(clients) == 6, "incomplete B1 roster")
    for i, c in enumerate(clients):
        task = (i + block) % 4
        _check((c["suite"], c["task_id"], c["name"]) == TASKS[task]
               and c["start"] == 10 + 2*block + i//4 and c["freq"] == 20
               and c["initial"] and c["observation"] and c["bddl_sha256"],
               "unexpected B1 task, start or clock")
        geom = c["geometry"]
        groups = [geom[k] for k in ("left", "right", "target")]
        ids = [g for group in groups for g in group]
        _check(geom["body"] == TARGETS[task] and all(groups)
               and all(type(g) is int and g >= 0 for g in ids)
               and len(ids) == len(set(ids)) and set(geom["names"]) == set(map(str, ids)),
               "missing, ambiguous or incorrect contact geometry")
        identity = (c["bddl_sha256"], geom)
        _check(identities.setdefault(task, identity) == identity,
               "task definition or geometry changed between starts")


def _contacts(client, geom, stats):
    hands = set(geom["left"] + geom["right"])
    for step in client["steps"]:
        pairs, fingers, mask = step["pairs"], step["fingers"], step["mask"]
        _check(isinstance(fingers, list) and len(fingers) == 2
               and all(type(v) in (int, float) and math.isfinite(v) for v in fingers),
               "invalid finger positions")
        _check(isinstance(pairs, list) and all(
            isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1]
            and all(type(v) is int and v >= 0 for v in pair) and hands.intersection(pair)
            for pair in pairs), "invalid finger contact pair")
        _check(type(mask) is int and mask == classify(geom, pairs), "contact mask mismatch")
        stats["finger_contact_steps"] += bool(pairs)
        stats["target_contact_steps"] += mask != 0
        stats["bilateral_target_steps"] += mask == 3


def _runs(client, closed, censored):
    """One stream per robot and trial. A timely reply closes an observed run."""
    length = 0
    for r in client["requests"]:
        if r["actions"] is None or r["ready"] >= r["capture"] + TTL:
            length += 1
        elif length:
            closed[length] += 1
            length = 0
    if length:
        censored[length] += 1


def _streaks(closed, censored):
    counts = closed + censored
    return dict(episodes=sum(counts.values()), singles=counts[1],
                consecutive=sum(v for k, v in counts.items() if k >= 2),
                affected_requests=sum(k*v for k, v in counts.items()),
                longest_observed=max(counts, default=0),
                closed=sum(closed.values()), right_censored=sum(censored.values()),
                closed_by_length=dict(sorted(closed.items())),
                right_censored_by_length=dict(sorted(censored.items())))


def _workload(row, meta, roster, initial, prefixes, keys):
    result = audit(row, meta)
    block, n = result["block"], result["clients"]
    _check(initial.setdefault((block, n), row["initial"]) == row["initial"],
           "initial chunks changed within a matched cohort")
    stats = result["stats"]
    stats.update(trials=1, clients=n, assigned=n*meta["windows"],
                 finger_contact_steps=0, target_contact_steps=0, bilateral_target_steps=0)
    closed, censored = Counter(), Counter()
    for client in row["robots"]:
        i = client["robot"]
        _contacts(client, roster[i]["geometry"], stats)
        prefix = [(s["time"], s["state"], s["pairs"], s["fingers"]) for s in client["steps"][:5]]
        _check(prefixes.setdefault((block, n, i), prefix) == prefix,
               "pre-request state or contacts changed within a matched cohort")
        for r in client["requests"]:
            key = (block, i, r["window"])
            _check(keys.setdefault(key, r["key"]) == r["key"], "unmatched noise keys")
        _runs(client, closed, censored)
    runs = result["streaks"] = _streaks(closed, censored)
    _check(runs["affected_requests"] == stats["missed_or_denied"], "outage count mismatch")
    stats.update(episodes=runs["episodes"], singles=runs["singles"],
                 consecutive=runs["consecutive"], right_censored=runs["right_censored"])
    return result


def _coverage(samples, table, totals):
    profile = {int(k): v for k, v in table["profile_ns"].items()}
    coverage = evaluate(samples, dict(table, profile_ns=profile))
    over = coverage["all"]["over"]
    _check(len(samples) == totals["dispatches"]
           and sum(x.size for x in samples) == totals["served"]
           and all(over[k] == totals["over_"+k] for k in ("service", "planning", "total"))
           and over["return_path"] == totals["over_return"], "service coverage mismatch")
    return coverage


def report(root: Path):
    hashes, workloads, identities, initial, prefixes, keys = {}, {}, {}, {}, {}, {}
    totals, closed, censored = Counter(), Counter(), Counter()
    groups = {field: defaultdict(Counter) for field in ("by_load", "by_mode", "by_phase",
                                                        "by_cell", "by_block")}
    samples = []

    def load(name):
        data = (Path(root) / name).read_bytes()
        hashes[name] = sha256(data).hexdigest()
        return json.loads(data)

    meta = load("manifest.json")
    _check(meta["clock"] == "monotonic_ns" and meta["windows"] == 48, "incorrect B1 clock")
    _check(set(meta["profile"]["profile_ns"]) == set(map(str, SIZES))
           and set(meta["modes"]) == {f"{n}_{p}" for n in (4, 5, 6) for p in PHASES}
           and all(m in MODES for m in meta["modes"].values()), "invalid B1 timing table")
    for block in range(3):
        roster = load(f"clients_{block}.json")
        _roster(roster, block, identities)
        for n in (4, 5, 6):
            for phase in PHASES:
                if phase == "sync" and n != 4 + block:
                    continue
                cell = f"{n}_{phase}"
                mode = meta["modes"][cell]
                name = f"b{block}_n{n}_{phase}_{mode}"
                row = load(name + ".json")
                _check((row["block"], len(row["robots"]), row["phase"], row["mode"])
                       == (block, n, phase, mode), "unexpected workload identity")
                w = workloads[name] = _workload(row, meta, roster, initial, prefixes, keys)
                samples.extend(dispatches(row))
                totals.update(w["stats"])
                closed.update(w["streaks"]["closed_by_length"])
                censored.update(w["streaks"]["right_censored_by_length"])
                for field, key in (("by_load", str(n)), ("by_mode", mode), ("by_phase", phase),
                                   ("by_cell", cell), ("by_block", str(block))):
                    groups[field][key].update(w["stats"])
    _check(totals["trials"] == 21 and totals["clients"] == 105
           and totals["requests"] + totals["unissued"] == totals["assigned"],
           "incomplete B1 workload")
    return dict(totals=totals, **groups, workloads=workloads, sha256=hashes,
                coverage=_coverage(samples, meta["profile"], totals),
                streaks=_streaks(closed, censored),
                scope="Clients count robot-trial assignments, with repeated starts across cells. "
                      "Streaks combine denials including supersessions and served replies received "
                      "at or after expiry. A final streak is right-censored at terminal or horizon. "
                      "Singles and consecutive runs include censored observed lengths. Unissued "
                      "slots are excluded. Recoveries count fallback runs followed by a policy "
                      "command. Coverage rates are fractions exceeding the corresponding budget "
                      "per executed batch. Total spans decision to last receipt. Contact masks "
                      "are checked against logged finger pairs and roster geometry only.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    print(json.dumps(report(parser.parse_args().run), indent=2, sort_keys=True, allow_nan=False))
