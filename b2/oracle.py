"""Exact offline all-request feasibility on fixed, audited fleet arrivals."""

import argparse
from dataclasses import dataclass
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path

from b0.control import TTL


LIMIT = 6
SCOPES = ("before_first_exit", "all_issued")


@dataclass(frozen=True)
class Job:
    robot: int
    window: int
    capture: int
    release: int | None

    @property
    def key(self):
        return self.robot, self.window

    @property
    def deadline(self):
        return self.capture + TTL


def arrivals(row):
    """Start from every issued window, including denials and supersessions."""
    requests, releases, losses = {}, {}, set()
    for client in row["robots"]:
        for r in client["requests"]:
            key = (r["robot"], r["window"])
            if key in requests or client["robot"] != key[0]:
                raise ValueError("duplicate or misattributed request")
            requests[key] = r["capture"]
            if r["actions"] is None or r["ready"] >= r["capture"] + TTL:
                losses.add(key)
    for event in row["ledger"]:
        if event["kind"] == "decision":
            headers = event["pending"].values()
        elif event["kind"] == "superseded":
            headers = [event["request"]]
        else:
            raise ValueError("unknown ledger event")
        for h in headers:
            key = (h["robot"], h["window"])
            if key not in requests or h["capture"] != requests[key]:
                raise ValueError("ledger and issued captures disagree")
            t = h.get("enqueued")
            if t is not None and (type(t) is not int or t < h["capture"]
                                  or releases.setdefault(key, t) != t):
                raise ValueError("invalid or inconsistent enqueue time")
    return [Job(*k, cap, releases.get(k)) for k, cap in requests.items()], losses


def verify(jobs, profile, schedule):
    """Replay the serialized certificate independently. Return the least slack."""
    pending = {j.key: j for j in jobs}
    if len(pending) != len(jobs):
        raise ValueError("duplicate request")
    free = 0
    slack = []
    for start, batch in schedule:
        if type(start) is not int or start < free or not 1 <= len(batch) <= LIMIT:
            raise ValueError("overlapping or invalid batch")
        free = start + profile["planning_ns"] + profile["profile_ns"][str(len(batch))]
        ready = free + profile["return_ns"]
        for key in batch:
            j = pending.pop(tuple(key), None)
            if j is None or j.release is None or j.release > start or ready >= j.deadline:
                raise ValueError("unknown, duplicate, unreleased or late request")
            slack.append(j.deadline - ready)
    if pending:
        raise ValueError("incomplete certificate")
    return min(slack, default=None)


def solve(jobs, profile):
    """Keep the earliest GPU finish for each subset, in increasing cardinality.

    Earlier completion dominates since the GPU may idle. Fix a feasible next
    batch's membership and slide it left to the later of GPU availability and
    its last release. At that start, replace any member with an available job
    of earlier deadline scheduled later. The displaced job fits that later
    slot by release and deadline, and neither batch's duration changes. Thus
    trying every release boundary and size with earliest deadlines first is
    exhaustive, even with release inversions. For agreeable releases, only
    prefixes of the ordered requests are visited.
    """
    head, tail, costs = profile["planning_ns"], profile["return_ns"], profile["profile_ns"]
    sizes = range(1, LIMIT+1)
    if (set(costs) != set(map(str, sizes)) or any(type(t) is not int or t <= 0
            for t in costs.values()) or any(type(t) is not int or t < 0 for t in (head, tail))):
        raise ValueError("invalid timing profile")
    if len({j.key for j in jobs}) != len(jobs) or any(
            type(j.capture) is not int or j.capture < 0 or
            j.release is not None and (type(j.release) is not int or j.release < j.capture)
            for j in jobs):
        raise ValueError("invalid request or release")
    missing = [list(j.key) for j in jobs if j.release is None]
    result = dict(issued=len(jobs), missing_releases=missing, feasible=None)
    if missing:
        return result

    jobs = sorted(jobs, key=lambda j: (j.deadline, j.release, j.key))
    work = {s: head + costs[str(s)] for s in sizes}
    fastest = min(work.values()) + tail
    impossible = [list(j.key) for j in jobs if j.release + fastest >= j.deadline]
    result.update(feasible=False, individually_impossible=impossible, states=0, transitions=0)
    if impossible:
        return result

    n = len(jobs)
    order = sorted(range(n), key=lambda i: jobs[i].release)
    layers = [{} for _ in range(n+1)]
    layers[0][0] = 0
    parent = {}
    for count, layer in enumerate(layers[:-1]):
        for mask, free in layer.items():
            remaining = [i for i in order if not mask & (1 << i)]
            # Starting at or after this cutoff dooms the earliest deadline,
            # even if its request has yet to reach the queue.
            cutoff = jobs[min(remaining)].deadline - fastest
            available = []
            for start, arriving in groupby(remaining, lambda i: max(free, jobs[i].release)):
                if start >= cutoff:
                    break
                available.extend(arriving)
                available.sort()
                del available[LIMIT:]
                next_mask = mask
                for size, i in enumerate(available, 1):
                    next_mask |= 1 << i
                    result["transitions"] += 1
                    finish = start + work[size]
                    if finish + tail >= jobs[available[0]].deadline:
                        continue
                    target = layers[count+size]
                    if next_mask not in target or finish < target[next_mask]:
                        target[next_mask] = finish
                        parent[next_mask] = (mask, start, available[:size])
    result["states"] = sum(map(len, layers))
    mask = (1 << n) - 1
    if mask in layers[n]:
        schedule = []
        while mask:
            mask, start, batch = parent[mask]
            schedule.append([start, [list(jobs[i].key) for i in batch]])
        schedule.reverse()
        result.update(feasible=True, schedule=schedule,
                      min_slack_ns=verify(jobs, profile, schedule))
    return result


def _summary(records, profiles):
    def summarize(scope, profile):
        tests = [r[scope][profile] for r in records]
        losses = [r["observed_missed_or_denied"][scope] for r in records]
        return dict(trials=len(tests), issued=sum(t["issued"] for t in tests),
                    feasible=sum(t["feasible"] is True for t in tests),
                    infeasible=sum(t["feasible"] is False for t in tests),
                    unknown=sum(t["feasible"] is None for t in tests),
                    missing_releases=sum(len(t["missing_releases"]) for t in tests),
                    individually_impossible_trials=sum(bool(t.get("individually_impossible"))
                                                       for t in tests),
                    observed_missed_or_denied=sum(losses),
                    feasible_with_misses_or_denials=sum(t["feasible"] is True and loss > 0
                                                       for t, loss in zip(tests, losses)))
    return {s: {p: summarize(s, p) for p in profiles} for s in SCOPES}


def report(root, fleet_path, profile_path):
    fleet_data = Path(fleet_path).read_bytes()
    profile_data = Path(profile_path).read_bytes()
    fleet = json.loads(fleet_data)
    profiles = json.loads(profile_data)["profiles"]
    workloads = {}
    for name, info in fleet["workloads"].items():
        filename = name + ".json"
        data = (Path(root) / filename).read_bytes()
        if sha256(data).hexdigest() != fleet["sha256"][filename]:
            raise ValueError(f"trace changed since fleet audit: {name}")
        row = json.loads(data)
        jobs, losses = arrivals(row)
        if (len(jobs), len(losses)) != (info["stats"]["issued"], info["stats"]["missed_or_denied"]):
            raise ValueError("request census differs from fleet audit")
        exit_ns = info["first_exit_ns"]
        w = workloads[name] = dict(version=row["version"], block=row["block"],
                                   cell=f'{len(row["robots"])}_{row["phase"]}',
                                   first_exit_ns=exit_ns, observed_missed_or_denied={})
        for scope in SCOPES:
            selected = jobs if scope == "all_issued" else [j for j in jobs if j.capture < exit_ns]
            w["observed_missed_or_denied"][scope] = sum(j.key in losses for j in selected)
            w[scope] = {p: solve(selected, cfg) for p, cfg in profiles.items()}

    def by_version(records):
        return {v: _summary([r for r in records if r["version"] == v], profiles)
                for v in sorted({r["version"] for r in records})}

    records = list(workloads.values())
    cells = {k: [r for r in records if r["cell"] == k] for k in sorted({r["cell"] for r in records})}
    return dict(fleet_sha256=sha256(fleet_data).hexdigest(),
                profiles_sha256=sha256(profile_data).hexdigest(), workloads=workloads,
                totals=_summary(records, profiles), by_version=by_version(records),
                by_cell={k: _summary(rs, profiles) for k, rs in cells.items()},
                by_cell_version={k: by_version(rs) for k, rs in cells.items()},
                scope="Version denotes the recorded arm. Each profile is applied to every fixed "
                      "trace. Primary captures precede the first client exit strictly, even if "
                      "enqueued or completed later. Secondary includes all issued requests. "
                      "Null feasibility means missing releases. Each certificate lists planning "
                      "start in ns and [robot, window] members. Serial planning plus service, "
                      "overlapping delivery, strict capture + 250 ms deadlines. Individually "
                      "impossible jobs fail even with the fastest batch and no queue. States "
                      "count distinct subsets reached and transitions count candidate batches "
                      "after deadline pruning. This model holds arrivals and costs fixed. "
                      "It does not predict hardware limits, new trajectories or policy value.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("fleet", type=Path)
    parser.add_argument("profiles", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.root, args.fleet, args.profiles), sort_keys=True, allow_nan=False))
