"""Replay B4 event visibility, waits, admissions, sends and client receipts."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

from b0.control import TTL
from b0.plan import plan
from b0.verify import substitutions
from b3.dispatch_audit import check, distribution
from b4.plan import MODES, admit, dispatch, schedule


CLIENTS = 6
WINDOWS = 48
HEADER = ("robot", "window", "capture", "observed", "sent", "observation", "key")


def integers(*values):
    return all(type(v) is int and v >= 0 for v in values)


def priority_oracle(q, now, costs, planning, tail, original, streak):
    """Enumerate masks in queue order and explicitly score the EDF tie break."""
    keys = list(q)
    count = sum(map(len, original))
    feasible = []
    for mask in range(1 << len(keys)):
        if mask.bit_count() != count:
            continue
        ranked = sorted((q[k]["capture"], q[k]["enqueued"], k)
                        for i, k in enumerate(keys) if mask & (1 << i))
        ready, pos, groups = now + planning + tail, 0, []
        for group in original:
            ready += costs[len(group)]
            # The first member has the earliest deadline within the batch.
            if ranked[pos][0] + TTL <= ready:
                break
            groups.append([k for _, _, k in ranked[pos:pos+len(group)]])
            pos += len(group)
        else:
            priority = sum(streak[int(k)] for _, _, k in ranked)
            feasible.append((-priority, ranked, groups))
    check(feasible, "original widths infeasible")
    return min(feasible)[2]


def check_plan(d, args, mode, streak, counts):
    q, now, costs, planning, tail = args
    groups = d["batches"]
    check(d.get("prior_denials") == streak and integers(*d["prior_denials"]),
          "denial history mismatch")
    deadlines = {k: h["capture"] + TTL for k, h in q.items()}
    swaps = substitutions(groups, deadlines, now, costs, tail, planning)
    original = plan(*args)
    guarded = priority_oracle(*args, original, streak)
    expected = guarded if mode == "guarded" else original
    check(groups == expected == admit(*args, mode, streak.copy()), "admission mismatch")

    def denied(batches):
        return sorted(set(q) - {k for batch in batches for k in batch})

    check(d["denied"] == denied(groups), "incorrect denials")
    informative = [(a, b) for a, b in swaps if streak[int(a)] != streak[int(b)]]
    counts["alternative_decisions"] += bool(swaps)
    counts["alternative_pairs"] += len(swaps)
    counts["informative_decisions"] += bool(informative)
    counts["informative_pairs"] += len(informative)
    counts["informative_first_batch_decisions"] += any(a in groups[0] for a, _ in informative)
    for name, batches in (("guarded", guarded), ("actual", groups)):
        counts[name + "_changed_first_batch"] += bool(batches and batches[0] != original[0])
        counts[name + "_changed_denials"] += denied(batches) != denied(original)


def verify(row, cfg, samples, counts):
    """Rebuild pending requests and denial streaks in server observation order."""
    events = row["events"]
    ledger = iter(row["ledger"])
    clients = row["robots"]
    mode = row["version"]
    base, finished = row["base"], row["finished_ns"]
    check(mode == row["mode"] and mode in MODES and integers(base, finished)
          and [c["robot"] for c in clients] == list(range(CLIENTS)), "wrong trial")
    costs = {int(k): v for k, v in cfg["profile_ns"].items()}
    planning, tail = cfg["planning_ns"], cfg["return_ns"]
    latest, streak = [0] * CLIENTS, [0] * CLIENTS
    last_arrival = [base] * CLIENTS
    headers, closed = {}, set()
    index, last = 0, base
    counts["trials"] += 1

    def deliver(k, after, served):
        h = headers.pop(k)
        i, w = h["robot"], h["window"]
        requests = clients[i]["requests"]
        r = requests[w-1]
        check((r["actions"] is not None) == served and integers(r["ready"])
              and after <= r["ready"] <= finished
              and (w == 1 or requests[w-2]["ready"] <= r["ready"]), "invalid receipt")
        # No eventual client outcomes (including lateness) enter the priority.
        streak[i] = 0 if served else streak[i] + 1
        counts["served" if served else "denied"] += 1
        if served:
            counts["late"] += r["ready"] >= h["capture"] + TTL
        return r["ready"]

    def advance(stop, before):
        nonlocal index, last
        check(index <= stop <= len(events), "nonmonotone event cursor")
        for e in events[index:stop]:
            i, w = e["robot"], e["window"]
            arrival, seen = e["arrival"], e["seen_ns"]
            check(integers(i, w, arrival, seen) and i < CLIENTS and w <= WINDOWS
                  and last_arrival[i] <= arrival <= seen <= before and last <= seen and i not in closed,
                  "future or closed event")
            last_arrival[i] = arrival
            last = seen
            requests = clients[i]["requests"]
            if e["kind"] == "drain":
                check(w == latest[i] == len(requests)
                      and clients[i]["steps"][-1]["end"] <= arrival, "invalid drain")
                closed.add(i)
                continue
            check(e["kind"] == "request" and w == latest[i]+1 <= len(requests), "request order")
            r = requests[w-1]
            check((r["robot"], r["window"]) == (i, w)
                  and integers(r["capture"], r["observed"], r["sent"])
                  and base + row["offsets"][i] + w*TTL == r["capture"]
                  <= r["observed"] <= r["sent"] <= arrival, "request identity or clock")
            k = str(i)
            if k in headers:
                replacement = next(ledger, None)
                # Supersession is logged just after sending the refusal.
                check(replacement and replacement["kind"] == "superseded"
                      and replacement["request"] == headers[k] and "service" not in replacement
                      and integers(replacement["decision"]) and seen <= replacement["decision"] <= before
                      and headers[k]["capture"] + TTL <= arrival, "invalid supersession")
                deliver(k, seen, False)
                counts["superseded"] += 1
                last = replacement["decision"]
            latest[i] = w
            headers[k] = dict({f: r[f] for f in HEADER}, enqueued=arrival)
            counts["requests"] += 1
        index = stop

    started, evaluation, target = None, 0, None
    extended = False
    for p in row["passes"]:
        begin, end, stop = p["begin"], p["end"], p["seen"]
        check(integers(begin, end, stop, p["until"]), "invalid pass clock")
        if target is not None:
            check(begin >= target or stop > index, "early wake without a new event")
            counts["interrupted_waits"] += begin < target
            samples["between_passes"].append(begin - last)
        advance(stop, begin)
        check(last <= begin <= end and headers, "bad pass clock")
        check(sorted([v["robot"], v["window"]] for v in headers.values()) == p["pending"],
              "visibility mismatch")
        args = headers, begin, costs, planning, tail
        waits = {arm: dispatch(*args, arm, row["offsets"], base, latest, closed, WINDOWS)
                 for arm in MODES}
        until = waits[mode]
        check(until == p["until"] and begin <= waits["fixed"] <= waits["proactive"]
              == waits["guarded"] <= waits["single"], "wait replay failed")
        counts["single_vs_proactive_different"] += waits["single"] != waits["proactive"]
        counts["single_longer"] += waits["single"] > waits["proactive"]
        counts["proactive_longer"] += waits["proactive"] > waits["single"]
        counts["single_only_waits"] += waits["single"] > begin == waits["proactive"]
        if waits["single"] != waits["proactive"]:
            samples["different_target_gap"].append(waits["single"] - waits["proactive"])
        if started is None:
            started = begin
        samples["evaluation"].append(end - begin)
        counts["passes"] += 1
        evaluation += end - begin
        last = end
        if until > begin:
            target = until
            counts["wait_passes"] += 1
            samples["wait_evaluation"].append(end - begin)
            counts["wait_over_planning"] += end - begin > planning
            if until > waits["fixed"]:
                extended = True
                counts["extended_passes"] += 1
            continue

        d = next(ledger, None)
        check(d and d["kind"] == "decision" and d["decision"] == begin
              and integers(d["decision"], d["sent"]) and d["pending"] == headers
              and end <= d["sent"] <= finished, "decision mismatch")
        check_plan(d, args, mode, streak, counts)
        counts["decisions"] += 1
        counts["decisions_after_wait"] += target is not None
        counts["decisions_after_extension"] += extended
        samples["final_evaluation"].append(end - begin)
        samples["cumulative_evaluation_per_decision"].append(evaluation)
        samples["non_evaluation_time_to_final_pass"].append(end - started - evaluation)
        counts["final_evaluation_over_planning"] += end - begin > planning
        counts["cumulative_over_planning"] += evaluation > planning
        for k in d["denied"]:
            deliver(k, end, False)
        if d["batches"]:
            s = d["service"]
            group = d["batches"][0]
            size = len(group)
            start, finish, total = s["start_ns"], s["finish_ns"], s["total_ns"]
            parts = [s[k] for k in ("transform_ns", "sample_ns", "decode_ns")]
            check(integers(start, finish, total, *parts) and end <= start < finish <= d["sent"]
                  and finish - start == total == sum(parts), "invalid service interval")
            samples["final_decision_to_model"].append(start - begin)
            samples["including_wait_to_model"].append(start - started)
            samples["service"].append(total)
            samples[f"service_{size}"].append(total)
            for k in group:
                samples["enqueue_to_model"].append(start - headers[k]["enqueued"])
            latest_reply = max(deliver(k, finish, True) for k in group)
            samples["return"].append(latest_reply - finish)
            counts["dispatches"] += 1
            counts[f"over_service_{size}"] += total > costs[size]
            counts["over_service"] += total > costs[size]
            counts["final_over_planning"] += start - begin > planning
            counts["over_return"] += latest_reply - finish > tail
            counts["over_total"] += latest_reply - begin > planning + costs[size] + tail
        else:
            check("service" not in d, "service without a batch")
        last = d["sent"]
        started, evaluation, target = None, 0, None
        extended = False
    advance(len(events), finished)
    check(not headers and started is None and len(closed) == CLIENTS and next(ledger, None) is None
          and last <= finished, "incomplete replay")


def summarize(samples, counts):
    defaults = dict.fromkeys(("wait_passes", "extended_passes", "interrupted_waits",
                              "superseded", "late", "denied", "wait_over_planning"), 0)
    return dict(counts=defaults | dict(counts),
                durations={k: distribution(v) for k, v in samples.items()},
                widths={str(i): len(samples.get(f"service_{i}", [])) for i in range(1, CLIENTS+1)})


def report(paths):
    check(len(paths) == 4, "supply all four B4 run directories in repeat order")
    cfg = json.loads(Path("paper2/b2/profiles.json").read_bytes())["profiles"]["updated"]
    trials = {}
    totals = {mode: Counter() for mode in MODES}
    pooled = {mode: defaultdict(list) for mode in MODES}
    for repeat, path in enumerate(paths, 1):
        for b, phase, arms in schedule(repeat):
            for order, mode in enumerate(arms):
                name = f"r{repeat}_b{b}_{phase}_{mode}"
                row = json.loads((path / f"b{b}_n6_{phase}_{mode}.json").read_bytes())
                check((row["repeat"], row["block"], row["phase"], row["mode"], row["order"])
                      == (repeat, b, phase, mode, order) and name not in trials, "trial mismatch")
                durations, counts = defaultdict(list), Counter()
                verify(row, cfg, durations, counts)
                trials[name] = summarize(durations, counts)
                totals[mode].update(counts)
                for k, values in durations.items():
                    pooled[mode][k].extend(values)
    return dict(trials=trials, by_mode={m: summarize(pooled[m], totals[m]) for m in MODES},
                scope="Each comparison holds the visible queue and history fixed. Target gaps "
                      "include only passes where single and proactive chose different times. "
                      "Guarded changes compare guarded with B0. Actual changes compare the logged "
                      "plan with B0. Informative substitutions have unequal prior denial streaks. "
                      "These comparisons do not replay future trajectories. Widths count executed "
                      "batches only. Durations use nearest-rank quantiles in ns. Missing counts "
                      "are zero. Final planning to model includes post-evaluation overhead.")


if __name__ == "__main__":
    print(json.dumps(report([Path(s) for s in sys.argv[1:]]), indent=2, sort_keys=True, allow_nan=False))
