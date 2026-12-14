"""Stand-alone B0 referee check. Reads raw local logs, imports no study code."""

from collections import Counter
import gzip
from hashlib import sha256
from itertools import combinations, groupby, product
import json
from pathlib import Path

RUNS = Path(__file__).resolve().parents[2] / "runs"
FLEET = RUNS / "b0_fleet_001"
PAIRS = RUNS / "b0_pairs_001"
TICK = 50_000_000
TTL = 5 * TICK
PROFILE = json.loads((FLEET / "manifest.json").read_text())["profile"]
OVERHEAD = PROFILE["planning_ns"] + PROFILE["return_ns"]
COST = {int(k): v for k, v in PROFILE["profile_ns"].items()}


def plans(deadlines, start=0, work=0, indices=(), sizes=()):
    """Try every deadline-ordered subset and partition. Deadlines are relative
    to the decision plus overhead. Any inverted deadlines can be exchanged
    without losing feasibility because all requests are already visible.
    """
    yield -len(indices), work, indices, sizes
    for size in range(1, len(deadlines) - start + 1):
        finish = work + COST[size]
        for group in combinations(range(start, len(deadlines)), size):
            if finish < deadlines[group[0]]:
                yield from plans(deadlines, group[-1] + 1, finish,
                                 indices + group, sizes + (size,))


def timely(request):
    return request["actions"] is not None and request["ready"] < request["capture"] + TTL


def changes(row, header):
    """None means no prior buffer. Offsets 0–4 identify adjacent sign changes."""
    i, w = header["robot"], header["window"]
    robot = row["robots"][i]
    if w == 1:
        prior = row["initial"][i]
    else:
        previous = robot["requests"][w - 2]
        if not timely(previous):
            return None
        prior = previous["actions"]
    commands = [robot["steps"][5 * w - 1]["command"]] + prior[5:10]
    assert len(commands) == 6 and all(c[6] != 0 for c in commands)
    return [j for j, (x, y) in enumerate(zip(commands, commands[1:])) if x[6] * y[6] < 0]


def inspect(path):
    row = json.loads(path.read_text())
    robots = row["robots"]
    counts = Counter(trials=1)
    first = None
    stop = min(r["steps"][-1]["end"] if r["terminal"] else
               max(r["steps"][-1]["end"], r["steps"][-1]["tick"] + TICK) for r in robots)
    for r in robots:
        for x in r["requests"]:
            assert x["installed"] == timely(x)
            counts["issued"] += 1
            counts["missed"] += not timely(x)
            counts["denied"] += x["actions"] is None
        for success, group in groupby(r["requests"], timely):
            if not success:
                counts["runs"] += 1
                counts["singletons"] += len(list(group)) == 1
    for index, decision in enumerate(row["ledger"]):
        if decision["kind"] != "decision":
            assert decision["kind"] == "superseded"
            continue
        now = decision["decision"]
        q, batches = decision["pending"], decision["batches"]
        order = sorted(q, key=lambda k: (q[k]["capture"], q[k]["enqueued"], k))
        deadlines = [q[k]["capture"] + TTL - now - OVERHEAD for k in order]
        admitted = tuple(order.index(k) for g in batches for k in g)
        sizes = tuple(map(len, batches))
        assert min(plans(deadlines)) == (-len(admitted), sum(COST[n] for n in sizes),
                                         admitted, sizes)
        rejected = [k for i, k in enumerate(order) if i not in admitted]
        assert set(rejected) == set(decision["denied"])
        counts["decisions"] += 1
        counts["pre_exit"] += now < stop
        if not batches:
            continue
        forecast = now + OVERHEAD + COST[sizes[0]]
        latest = max(robots[int(k)]["requests"][q[k]["window"] - 1]["ready"]
                     for k in batches[0])
        counts["dispatches"] += 1
        counts["exceeded"] += latest > forecast
        counts["six"] += sizes[0] == 6
        counts["six_exceeded"] += sizes[0] == 6 and latest > forecast
        if now >= stop:
            continue
        eligible = redirect = False
        for a, b in product(batches[0], rejected):
            if forecast >= q[b]["capture"] + TTL:
                continue
            counts["feasible_pairs"] += 1
            transitions = [changes(row, q[k]) for k in (a, b)]
            if None in transitions:
                continue
            ticks = [(forecast - q[k]["capture"]) // TICK + 1 for k in (a, b)]
            counts["buffered_pairs"] += 1
            counts["cued_pairs"] += any(transitions)
            counts["reachable_pairs"] += any(j >= tick for js, tick in zip(transitions, ticks)
                                              for j in js)
            if any(transitions):
                assert all(js[0] <= 1 and t == 5 for js, t in zip(transitions, ticks) if js)
            if transitions[1] and not transitions[0]:
                counts["redirect_pairs"] += 1
                redirect = True
            eligible = True
            if first is None:
                first = (path, index, a, b, ticks)
        counts["eligible_decisions"] += eligible
        counts["redirect_decisions"] += redirect
    counts["redirect_trials"] = int(counts["redirect_decisions"] > 0)
    counts["eligible_trials"] = int(first is not None)
    return counts, first


def score(selected):
    counts = Counter()
    for i, (path, index, a, b, ticks) in enumerate(selected):
        decision = json.loads(path.read_bytes())["ledger"][index]
        q, members = decision["pending"], decision["batches"][0]
        header = json.loads((PAIRS / f"case_{i}.json").read_text())
        record = header["record"]
        assert [record[k] for k in ("name", "index", "grant", "swap_in", "ticks")] == [
            path.stem, index, a, b, ticks]
        assert sha256(path.read_bytes()).hexdigest() == record["sha256"]
        row = json.loads(path.read_bytes())
        counts["cued_requests"] += sum(bool(changes(row, q[k])) for k in (a, b))
        counts["late_grants"] += not timely(row["robots"][int(a)]["requests"][q[a]["window"] - 1])
        margins = []
        for j in range(4):
            with gzip.open(PAIRS / f"case_{i}_draw_{j}.json.gz") as f:
                draw = json.load(f)
            assert (draw["index"], draw["draw"]) == (i, j)
            x, y = draw["services"]
            assert x["members"] == members
            assert y["members"] == [b if k == a else k for k in members]
            assert all(x[field][n] == y[field][n] for field in ("keys", "actions")
                       for n, k in enumerate(members) if k != a)
            histories = draw["histories"]
            steps = [[s for w in h for s in w["steps"]] for h in histories]
            outcomes = [int(h[-1]["done"]) for h in steps]
            assert outcomes == draw["outcomes"]
            counts["branches"] += len(steps)
            counts["steps"] += sum(map(len, steps))
            for m, k in enumerate((a, b)):
                on, off = histories[2 * m:2 * m + 2]
                assert on[0]["tick"] == ticks[m] and off[0]["tick"] is None
                assert on[0]["observation"] == off[0]["observation"] == q[k]["observation"]
                assert all(w["tick"] == 3 for h in (on, off) for w in h[1:])
                assert all(u["key"] == v["key"] for u, v in zip(on, off))
                u, v = steps[2 * m:2 * m + 2]
                counts["command_changes"] += any(s["command"] != t["command"] for s, t in zip(u, v))
                if u[-1]["done"] != v[-1]["done"]:
                    counts["changed_" + header["clients"][m]["task"]] += 1
            a1, a0, b1, b0 = outcomes
            counts["deadline"] += a1 + b0
            counts["swap"] += a0 + b1
            delta = a0 + b1 - a1 - b0
            margins.append(delta)
            counts["tie" if not delta else "deadline_win" if delta < 0 else "swap_win"] += 1
        left, right = sum(margins[:2]), sum(margins[2:])
        counts["held_out_gain"] += (right if left > 0 else 0) + (left if right > 0 else 0)
        counts["replicated"] += left * right > 0
    return dict(counts)


def main():
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    grid = list(product(range(2), (4, 5, 6), ("sync", "spread", "groups")))
    modes = ("fixed", "calendar")
    records, totals, selected = {}, {}, []
    for mode in modes:
        totals[mode] = Counter()
        for block, n, phase in grid:
            path = FLEET / f"b{block}_n{n}_{phase}_{mode}.json"
            stats, first = inspect(path)
            records[block, n, phase, mode] = stats
            totals[mode].update(stats)
            if mode == "fixed" and first:
                selected.append(first)
    assert totals["fixed"]["missed"] <= totals["calendar"]["missed"]
    pooled = Counter(totals["fixed"])
    pooled.update(totals["calendar"])
    cross = Counter()
    for block, n, phase in grid:
        best = min(modes, key=lambda m: records[1 - block, n, phase, m]["missed"])
        cross.update(records[block, n, phase, best])
    print(json.dumps(dict(**totals, pooled=pooled, opposite_block=cross,
                          pilot=score(selected[:8])), indent=2))


if __name__ == "__main__":
    main()
