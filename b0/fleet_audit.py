"""Offline audit of B0 dispatch and control traces. No GPU or simulator imports."""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
import math
from pathlib import Path

from b0.plan import plan, wait_until
from b0.verify import substitutions
from caia.controls_report import TASKS


PERIOD = 50_000_000
TTL = PERIOD * 5
PHASES = ("sync", "spread", "groups")
MODES = ("fixed", "calendar")
HEADER = ("robot", "window", "capture", "observed", "sent", "key", "observation")


def _check(condition, why):
    if not condition:
        raise ValueError(why)


def _vector(x):
    return (isinstance(x, list) and len(x) == 7
            and all(type(v) in (float, int) and math.isfinite(v) for v in x))


def _chunk(x):
    return isinstance(x, list) and len(x) == 10 and all(map(_vector, x))


def _client(client, initial, origin, windows, stats):
    steps, reqs = client["steps"], client["requests"]
    n = len(steps)
    terminal = client["terminal"]
    _check(client["start"] == origin and _chunk(initial), "initial clock or chunk")
    _check(0 < n <= 5*(windows+1) and len(reqs) == (n-1)//5
           and (terminal is True or (terminal is False and n == 5*(windows+1))),
           "incomplete client or incorrect terminal status")
    stats["terminals"] += terminal
    stats["requests"] += len(reqs)
    stats["unissued"] += windows - len(reqs)
    for w, r in enumerate(reqs, 1):
        cap = origin + w*TTL
        _check(all(type(r[f]) is int for f in ("capture", "observed", "sent", "ready"))
               and (w == 1 or r["ready"] >= reqs[w-2]["ready"]),
               "invalid clock units or out-of-order pipe receipts")
        _check((r["robot"], r["window"], r["capture"]) == (client["robot"], w, cap)
               and type(r["key"]) is int and r["observation"]
               and max(cap, steps[w*5-1]["end"]) <= r["observed"] <= r["sent"]
               <= steps[w*5]["begin"] and r["ready"] >= r["sent"], "request identity or clock")
        supplied = r["actions"] is not None
        _check(not supplied or _chunk(r["actions"]), "malformed response")
        valid = supplied and r["ready"] < cap + TTL
        installed = r["installed"]
        used = r["used"]
        # Terminal clients may finish before an otherwise on-time response.
        last_terminal = terminal and w == len(reqs)
        _check(type(installed) is bool and (installed == valid or (last_terminal and not installed)),
               "invalid response installation")
        if used is not None:
            _check(installed and type(used) is int and 1 <= used < min(5, n-5*w)
                   and r["ready"] < cap + used*PERIOD, "premature or rejected update")
        if valid:
            first = (r["ready"]-cap)//PERIOD + 1
            stats["tick5"] += first == 5
            # Polling may see a result after the receiver has timestamped it.
            stats["delayed_latch"] += first < min(5, n-5*w) and used != first
        stats["installed"] += installed
        stats["used"] += used is not None
        stats["missed"] += supplied and not valid

    previous_end = origin
    previous_time = None
    fallback = False
    last = None
    for index, step in enumerate(steps):
        w, j = divmod(index, 5)
        tick = origin + PERIOD*index
        _check(all(type(step[k]) is int for k in ("tick", "begin", "end"))
               and (step["w"], step["j"], step["tick"]) == (w, j, tick)
               and max(previous_end, tick) <= step["begin"] < step["end"]
               and step["state"] and step["done"] is (terminal and index == n-1),
               "step clock, terminal or state mismatch")
        _check(math.isfinite(step["time"]) and (previous_time is None
               or abs(step["time"] - previous_time - 0.05) < 1e-8), "simulation clock drift")
        previous_end, previous_time = step["end"], step["time"]
        stats["robot_steps"] += 1
        stats["overruns"] += previous_end > tick + PERIOD
        if not w:
            src, cmd = "initial", initial[j]
        else:
            update = reqs[w-1]
            if update["used"] is not None and j >= update["used"]:
                src, cmd = "new", update["actions"][j]
            elif w == 1 or reqs[w-2]["installed"]:
                old = initial if w == 1 else reqs[w-2]["actions"]
                src, cmd = "old", old[5+j]
            else:
                src, cmd = "fallback", [0.0]*6 + [last[6]]
        _check(step["source"] == src and _vector(step["command"]) and step["command"] == cmd,
               "command provenance mismatch")
        stats[src + "_steps"] += 1
        stats["fallback_runs"] += src == "fallback" and not fallback
        stats["recoveries"] += src != "fallback" and fallback
        last, fallback = cmd, src == "fallback"
    return previous_end if terminal else max(previous_end, origin + (windows+1)*TTL)


def _dispatch(row, profile, stats, first_exit):
    costs = {int(k): v for k, v in profile["profile_ns"].items()}
    planning, tail = profile["planning_ns"], profile["return_ns"]
    requests = {(r["robot"], r["window"]): r for robot in row["robots"]
                for r in robot["requests"]}
    carried, resolved, superseded = {}, set(), {}
    sizes = Counter()
    previous = row["base"]

    def check_header(k, header):
        ident = (header["robot"], header["window"])
        _check(k == str(ident[0]) and ident in requests and ident not in resolved,
               "unknown or already resolved request")
        item = requests[ident]
        _check(all(header[f] == item[f] for f in HEADER)
               and header["sent"] <= header["enqueued"] <= now, "pending header or time mismatch")
        if k in carried:
            _check(carried[k] == header, "carried request changed")
        if k in superseded:
            old, cutoff = superseded.pop(k)
            _check(header["window"] == old["window"]+1 and
                   old["capture"]+TTL <= header["enqueued"] <= cutoff, "invalid supersession")
        return ident, item

    for event in row["ledger"]:
        now = event["decision"]
        _check(now >= previous, "overlapping dispatches")
        if event["kind"] == "superseded":
            h = event["request"]
            k = str(h["robot"])
            ident, r = check_header(k, h)
            # This event is logged just after sending the rejection.
            _check(r["actions"] is None and r["ready"] >= max(previous, h["capture"]+TTL),
                   "invalid superseded response")
            carried.pop(k, None)
            superseded[k] = (h, now)
            resolved.add(ident)
            stats["superseded"] += 1
            stats["denied"] += 1
            previous = now
            continue
        q = event["pending"]
        _check(event["kind"] == "decision" and q and set(carried) <= q.keys()
               and set(superseded) <= q.keys() and now <= event["sent"], "missing pending request")
        links = {k: check_header(k, h) for k, h in q.items()}
        groups, denied = event["batches"], event["denied"]
        deadlines = {k: h["capture"]+TTL for k, h in q.items()}
        # Independent subset oracle checks the objective. Replay also verifies
        # the scheduler's deterministic tie rules and coalescing cutoff.
        substitutions(groups, deadlines, now, costs, tail, planning)
        _check(groups == plan(q, now, costs, planning, tail)
               and wait_until(q, now, costs, planning, tail, row["mode"],
                              row["offsets"], row["base"]) == now, "dispatch replay mismatch")
        grant = {k for g in groups for k in g}
        _check(denied == sorted(set(q) - grant), "incorrect denials")
        stats["decisions"] += 1
        stats["decisions_before_first_exit"] += now < first_exit
        for k in denied:
            ident, r = links[k]
            _check(r["actions"] is None and r["ready"] >= now, "invalid denial")
            stats["denied"] += 1
            resolved.add(ident)
        carried = {k: q[k] for g in groups[1:] for k in g}
        previous = event["sent"]
        if not groups:
            _check("service" not in event, "service without a batch")
            continue
        service = event["service"]
        start, finish = service["start_ns"], service["finish_ns"]
        parts = [service[k] for k in ("transform_ns", "sample_ns", "decode_ns")]
        _check(now <= start < finish <= previous and all(t >= 0 for t in parts)
               and finish-start == sum(parts) == service["total_ns"], "service accounting")
        receipts = []
        for k in groups[0]:
            ident, r = links[k]
            _check(r["actions"] is not None and r["ready"] >= finish, "invalid served response")
            resolved.add(ident)
            receipts.append(r["ready"])
        size = len(receipts)
        sizes[size] += 1
        stats["dispatches"] += 1
        stats["served"] += size
        stats["over_service"] += finish-start > costs[size]
        stats["over_planning"] += start-now > planning
        stats["over_return"] += max(receipts)-finish > tail
        stats["over_total"] += max(receipts)-now > planning+costs[size]+tail
    _check(not carried and not superseded and resolved == requests.keys(), "unresolved requests")
    return dict(sizes)


def audit(row, meta):
    robots, base = row["robots"], row["base"]
    n, windows = len(robots), meta["windows"]
    _check(1 <= n <= 6 and windows >= 1 and row["mode"] in MODES and row["phase"] in PHASES
           and len(row["initial"]) == n and [c["robot"] for c in robots] == list(range(n)),
           "invalid cohort")
    expected = dict(sync=[0]*n, spread=[i*TTL//n for i in range(n)],
                    groups=[0 if i < n//2 else PERIOD for i in range(n)])
    _check(row["offsets"] == expected[row["phase"]], "incorrect offsets")
    stats = Counter({key: 0 for key in (
        "requests unissued terminals served denied superseded missed missed_or_denied "
        "installed used delayed_latch tick5 robot_steps overruns fallback_steps fallback_runs "
        "recoveries old_steps new_steps initial_steps decisions decisions_before_first_exit "
        "dispatches over_service over_planning over_return over_total").split()})
    first_exit = min(_client(c, row["initial"][i], base+row["offsets"][i], windows, stats)
                     for i, c in enumerate(robots))
    sizes = _dispatch(row, meta["profile"], stats, first_exit)
    _check(stats["served"] + stats["denied"] == stats["requests"], "unaccounted requests")
    stats["missed_or_denied"] = stats["missed"] + stats["denied"]
    return dict(clients=n, block=row["block"], phase=row["phase"], mode=row["mode"],
                first_exit_ns=first_exit, stats=dict(stats), batch_histogram=sizes)


def report(root: Path):
    hashes, workloads, initial, paths, keys = {}, {}, {}, {}, {}
    totals, modes = Counter(), {mode: Counter() for mode in MODES}

    def load(name):
        data = (Path(root) / name).read_bytes()
        hashes[name] = sha256(data).hexdigest()
        return json.loads(data)

    meta = load("manifest.json")
    _check(meta["clock"] == "monotonic_ns", "clock mismatch")
    for block in range(2):
        clients = load(f"clients_{block}.json")
        _check(len(clients) == 6, "incorrect client roster")
        for i, c in enumerate(clients):
            _check((c["suite"], c["task_id"], c["name"]) == TASKS[i%4] and c["freq"] == 20
                   and c["start"] == 6+2*block+i//4 and c["initial"] and c["observation"],
                   "incorrect initial state or task assignment")
        for n, phase, mode in product((4, 5, 6), PHASES, MODES):
            name = f"b{block}_n{n}_{phase}_{mode}"
            row = load(name+".json")
            result = audit(row, meta)
            _check((result["block"], result["clients"], result["phase"], result["mode"])
                   == (block, n, phase, mode), "workload identity mismatch")
            _check(initial.setdefault((block, n), row["initial"]) == row["initial"],
                   "initial chunks changed within a matched cohort")
            for client in row["robots"]:
                cohort = (block, n, client["robot"])
                prefix = [step["state"] for step in client["steps"][:5]]
                _check(paths.setdefault(cohort, prefix) == prefix,
                       "initial state trajectory differs before any request")
                for r in client["requests"]:
                    key = (block, r["robot"], r["window"])
                    _check(keys.setdefault(key, r["key"]) == r["key"], "unmatched noise keys")
            workloads[name] = result
            totals.update(result["stats"])
            modes[mode].update(result["stats"])
    return dict(totals=totals, by_mode=modes, workloads=workloads, sha256=hashes,
                scope="Timing and command provenance only. Denials include supersessions. "
                      "Misses are served replies arriving at or after expiry. Recoveries count "
                      "fallback runs followed by execution of a policy command. Total budget "
                      "exceedances compare decision to last receipt per dispatched batch. "
                      "The server records membership and timings, while only clients log actions.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    print(json.dumps(report(parser.parse_args().run), indent=2, allow_nan=False))
