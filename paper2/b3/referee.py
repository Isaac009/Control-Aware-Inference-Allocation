"""Independently reconstruct B3 from the raw fleet traces using the standard library."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
from itertools import combinations, groupby, product
from math import isfinite
from pathlib import Path
import json


ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "runs"
NS = 1_000_000_000
TICK = NS // 20
TTL = TICK * 5
BLOCKS = range(9, 13)
PHASES = ("spread", "groups")
NAMES = ("milk", "drawer", "plate", "bottle")
ARMS = ("fixed", "calendar", "proactive")


def check(yes, reason):
    if not yes:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def quantile(seq, p):
    return sorted(seq)[(len(seq) * p - 1) // 100] if seq else None


def b1_costs():
    """Recover calibrated service from actual start and finish stamps."""
    by_width = defaultdict(list)
    for f in (RUNS / "b1_fleet_001").glob("b*_n*.json"):
        for e in read(f)["ledger"]:
            if e.get("batches"):
                s = e["service"]
                by_width[len(e["batches"][0])].append(s["finish_ns"] - s["start_ns"])
    sizes = range(1, 7)
    check([len(by_width[w]) for w in sizes] == [286, 517, 309, 51, 26, 20], "B1 corpus")
    return [0] + [quantile(by_width[w], 95) for w in sizes]


def lost(r):
    return r["actions"] is None or r["ready"] >= r["capture"] + TTL


def chunk(value):
    return (len(value) == 10 and all(len(action) == 7 and
            all(type(x) in (int, float) and isfinite(x) for x in action) for action in value))


def outages(reqs):
    """Count losses in one client stream or a trimmed prefix."""
    result = Counter(issued=len(reqs), loss=0, denied=0, late=0,
                     runs=0, repeated=0, censored=0, adjacent=0)
    for bad, group in groupby(reqs, lost):
        if bad:
            run = list(group)
            n = len(run)
            denied = sum(r["actions"] is None for r in run)
            result.update(loss=n, denied=denied, late=n-denied, runs=1,
                          repeated=n >= 2, adjacent=n-1, censored=run[-1] is reqs[-1])
    return result


def check_client(c, start, initial, i, geom):
    reqs, steps, terminal = c["requests"], c["steps"], c["terminal"]
    check(c["robot"] == i and c["start"] == start and chunk(initial), "client identity")
    check(1 <= len(steps) <= 245 and len(reqs) == (len(steps)-1)//5 and
          (terminal or len(steps) == 245), "client truncation")
    counts = outages(reqs)
    counts.update(assigned=1, unissued=48-len(reqs), steps=len(steps),
                  successes=terminal, overruns=0, fallback=0, no_latch=0, tick5=0,
                  age_ticks=0, policy_steps=0, late_poll=0, buffered_first=0)
    for w, r in enumerate(reqs, 1):
        cap = start + TTL*w
        check((i,w,cap) == (r["robot"],r["window"],r["capture"]) and
              max(cap,steps[5*w-1]["end"]) <= r["observed"] <= r["sent"] <= steps[5*w]["begin"]
              and r["sent"] <= r["ready"] and (w == 1 or r["ready"] >= reqs[w-2]["ready"]),
              "request identity, chronology or pipe order")
        check(r["actions"] is None or chunk(r["actions"]), "response shape")
        used = r["used"]
        # Final success can precede an otherwise valid receipt.
        check(r["installed"] is (not lost(r)) or
              (not r["installed"] and terminal and w == len(reqs)), "installation")
        if used is not None:
            check(r["installed"] and 1 <= used < min(5,len(steps)-5*w) and
                  r["ready"] < cap + TICK*used, "early or rejected command")
        counts["no_latch"] += not lost(r) and used is None
        counts["tick5"] += not lost(r) and r["ready"] >= cap + 4*TICK
        first = 1 + (r["ready"]-cap)//TICK
        if not lost(r) and first < min(5,len(steps)-5*w):
            counts["late_poll"] += used != first
        counts["buffered_first"] += r["installed"] and used is None and len(steps) > 5*(w+1)
    end = start
    for n,s in enumerate(steps):
        w, j = divmod(n, 5)
        due = start + TICK*n
        check((s["w"],s["j"],s["tick"]) == (w,j,due) and
              max(due,end) <= s["begin"] < s["end"] and
              s["done"] is (terminal and n == len(steps)-1), "step time or done")
        check((not n or abs(s["time"] - steps[n-1]["time"] - .05) < 1e-8)
              and len(s["state"]) == 64, "state or simulator clock")
        end = s["end"]
        counts["overruns"] += end > due + TICK
        if not w:
            source, command = "initial", initial[j]
        elif reqs[w-1]["used"] is not None and j >= reqs[w-1]["used"]:
            source, command = "new", reqs[w-1]["actions"][j]
        elif w == 1 or reqs[w-2]["installed"]:
            previous = initial if w == 1 else reqs[w-2]["actions"]
            source, command = "old", previous[5+j]
        else:
            source, command = "fallback", [0]*6 + [steps[n-1]["command"][6]]
            counts["fallback"] += 1
        check((s["source"],s["command"]) == (source,command), "command provenance")
        if source in ("old","new"):
            counts["age_ticks"] += j + (5 if source == "old" else 0)
            counts["policy_steps"] += 1
        contacts = {x for pair in s["pairs"] if set(pair).intersection(geom["target"]) for x in pair}
        mask = sum(bit for bit, side in ((1,"left"),(2,"right")) if contacts.intersection(geom[side]))
        check(mask == s["mask"], "contact geometry")
    return counts, end


def legal_batches(q, now, cost):
    """Enumerate every subset and every partition in EDF order.

    Once requests are visible, exchanging inverted deadlines preserves
    feasibility. Try all subsets explicitly, including dropped requests.
    """
    order = sorted(q, key=lambda k: (q[k]["capture"], q[k]["enqueued"], k))
    for n in range(len(q), 0, -1):
        best = None
        for indices in combinations(range(len(q)), n):
            for mask in range(1 << (n-1)):
                cuts = [0] + [i for i in range(1,n) if mask & (1 << (i-1))] + [n]
                work = 0
                groups = []
                for a,b in zip(cuts,cuts[1:]):
                    work += cost[b-a]
                    group = [order[i] for i in indices[a:b]]
                    if now + 2_500_000 + work >= q[group[0]]["capture"] + TTL:
                        break
                    groups.append(group)
                else:
                    candidate = (work, indices, tuple(map(len,groups)), groups)
                    if best is None or candidate < best:
                        best = candidate
        if best:
            return best[-1]
    return []


def baseline_wait(q, now, cost, starts, calendar):
    """Check B0 coalescing from the published releases, independent of actual arrivals."""
    m = len(q)
    if m == 6:
        return now
    oldest = min(r["capture"] for r in q.values())
    enqueued = min(r["enqueued"] for r in q.values())
    last = oldest + TTL - 2_500_001
    held = max(now, min(enqueued + 5_000_000, last - cost[m+1]))
    if calendar:
        forecast = []
        for i, t in enumerate(starts):
            if str(i) in q:
                continue
            # First scheduled enqueue strictly after this poll.
            arrival = t + TTL + 15_000_000
            while arrival <= now:
                arrival += TTL
            if arrival <= oldest + 65_000_000:
                forecast.append(arrival)
        for width, arrival in enumerate(sorted(forecast), m+1):
            if arrival + cost[width] <= last:
                held = max(held, arrival)
    return held


def proactive_wait(q, now, cost, starts, latest, closed):
    """Enumerate offset forecasts by assigning each unseen job to a batch or a drop."""
    fixed = baseline_wait(q, now, cost, starts, False)
    deadline = min(h["capture"] for h in q.values()) + TTL
    predictions = []
    for i,start in enumerate(starts):
        if str(i) in q or i in closed:
            continue
        for w in range(latest[i]+1,49):
            release = start + TTL*w + 15_000_000
            if release >= deadline:
                break
            if release > now:
                predictions.append(release)
                break
    if not predictions:
        return fixed
    best = None
    for where in product((0,1,2), repeat=len(predictions)):
        first = [r for r,g in zip(predictions,where) if g == 1]
        depart = max(first, default=now)
        work = cost[len(q) + len(first)]
        finish = depart + work + 2_500_000
        room = deadline - finish
        if room <= 0:
            continue
        second = [r for r,g in zip(predictions,where) if g == 2]
        if second:
            work += cost[len(second)]
            receipt = max(finish,max(second)) + cost[len(second)] + 2_500_000
            room = min(room, min(second) - 15_000_000 + TTL - receipt)
            if room <= 0:
                continue
        candidate = (where.count(0), work, -room, depart)
        if best is None or candidate < best:
            best = candidate
    return fixed if best is None else max(fixed,best[-1])


def polls(row, starts, cost, counts):
    """Reconstruct only from events already seen, ignoring future trajectory data."""
    pending, closed, latest, launches = {}, set(), [0]*6, {}
    decisions = {d["decision"]:d for d in row["ledger"] if d["kind"] == "decision"}
    seen, previous = 0, row["base"]
    counts.update(holds=0, hold_eval_ns=0, extended_polls=0, extended_before_exit=0)
    for p in row["passes"]:
        now = p["begin"]
        check(previous <= now <= p["end"] <= row["finished_ns"] and
              seen <= p["seen"] <= len(row["events"]), "pass timing")
        previous = p["end"]
        if p["seen"] < len(row["events"]):
            check(row["events"][p["seen"]]["seen_ns"] >= previous, "unexplained omission")
        for event in row["events"][seen:p["seen"]]:
            check(event["seen_ns"] <= now, "future arrival")
            i,w = event["robot"],event["window"]
            if event["kind"] == "drain":
                closed.add(i)
            else:
                check(i not in closed and w == latest[i]+1, "request sequence")
                latest[i] = w
                pending[str(i)] = dict(capture=starts[i]+TTL*w, enqueued=event["arrival"],
                                       window=w, robot=i)
        seen = p["seen"]
        check(sorted([h["robot"],h["window"]] for h in pending.values()) == p["pending"],
              "unexplained pending set")
        if row["version"] == "proactive":
            target = proactive_wait(pending, now, cost, starts, latest, closed)
        else:
            target = baseline_wait(pending, now, cost, starts, row["version"] == "calendar")
        check(target == p["until"], "coalescing forecast")
        if target > now:
            counts["holds"] += 1
            counts["hold_eval_ns"] += p["end"]-now
            if target > baseline_wait(pending, now, cost, starts, False):
                counts["extended_polls"] += 1
                counts["extended_before_exit"] += now < row["first_exit"]
        if target == now:
            d = decisions.pop(now)
            previous = d["sent"]
            for i in d["denied"] + (d["batches"][0] if d["batches"] else []):
                pending.pop(i)
            launches[now] = p
    check(not pending and not decisions, "unexplained dispatch")
    return launches


def ledger(row, cost, starts, counts):
    """Cross-match the client logs with every denial and executed dispatch."""
    issued = {(i,r["window"]):r for i,c in enumerate(row["robots"]) for r in c["requests"]}
    arrivals, drains = {}, {}
    for event in row["events"]:
        k = event["robot"], event["window"]
        check(event["arrival"] <= event["seen_ns"] <= row["finished_ns"], "arrival chronology")
        if event["kind"] == "request":
            check(k in issued and k not in arrivals and issued[k]["sent"] <= event["arrival"],
                  "arrival mismatch")
            arrivals[k] = event["arrival"]
        else:
            check(event["kind"] == "drain" and k[0] not in drains and
                  k[1] == len(row["robots"][k[0]]["requests"]), "drain mismatch")
            drains[k[0]] = event["arrival"]
    check(issued.keys() == arrivals.keys() and set(drains) == set(range(6)), "unfinished input")
    widths = {}
    counts.update(executed=0, plan_over=0, service_over=0, total_over=0, service_ns=0,
                  decision_to_start_ns=0, superseded=0)
    previous = row["base"]
    dispatches = polls(row, starts, cost, counts)
    counts["polls"] = len(row["passes"])
    counts["poll_ns"] = sum(p["end"]-p["begin"] for p in row["passes"])
    for d in row["ledger"]:
        now = d["decision"]
        check(previous <= now <= row["finished_ns"], "overlapping dispatches")
        previous = now
        if d["kind"] == "superseded":
            h = d["request"]
            k = h["robot"],h["window"]
            check(h["capture"] + TTL <= arrivals[k[0],k[1]+1] <= now and k not in widths and
                  issued[k]["actions"] is None, "supersession")
            widths[k] = 0
            counts["superseded"] += 1
            continue
        q = d["pending"]
        check(d["kind"] == "decision" and now in dispatches and q, "missing decision")
        poll = dispatches.pop(now)
        check(sorted([int(k),v["window"]] for k,v in q.items()) == poll["pending"],
              "pending mismatch")
        for i,h in q.items():
            k = int(i), h["window"]
            check(k not in widths and arrivals[k] == h["enqueued"] <= now and
                  all(issued[k][f] == h[f] for f in
                      ("robot","window","key","capture","observation","observed","sent")),
                  "request linkage")
        batches = d["batches"]
        check(batches == legal_batches(q,now,cost), "admission plan")
        check(d["denied"] == sorted(q.keys() - {i for g in batches for i in g}), "denials")
        for i in d["denied"]:
            k = int(i), q[i]["window"]
            check(issued[k]["actions"] is None and now <= issued[k]["ready"], "unlogged denial")
            widths[k] = 0
        previous = d["sent"]
        check(poll["end"] <= previous <= row["finished_ns"], "send timing")
        if not batches:
            check("service" not in d, "spurious sample")
            continue
        s, first = d["service"], batches[0]
        start, end, n = s["start_ns"], s["finish_ns"], len(first)
        check(poll["end"] <= start < end <= previous and
              end - start == s["total_ns"] == s["transform_ns"]+s["sample_ns"]+s["decode_ns"],
              "service accounting")
        ready = []
        for i in first:
            k = int(i), q[i]["window"]
            r = issued[k]
            check(r["actions"] is not None and end <= r["ready"] <= row["finished_ns"],
                  "receipt timing")
            widths[k] = n
            ready.append(r["ready"])
        counts.update(executed=1, plan_over=start-now > 500_000, service_over=end-start > cost[n],
                      total_over=max(ready)-now > cost[n]+2_500_000, service_ns=end-start,
                      decision_to_start_ns=start-now)
        counts[f"width_{n}"] += 1
        counts[f"exceed_{n}"] += end-start > cost[n]
    check(not dispatches and widths.keys() == issued.keys() and
          counts["denied"] == sum(v == 0 for v in widths.values()), "unreconciled requests")
    row["width"] = widths


def matched(rows):
    """Compare issued prefixes on common relative clocks, with or without full load."""
    names = list(rows)
    common = {k: Counter() for k in names}
    full = {k: Counter() for k in names}
    for i in range(6):
        reqs = {k: row["robots"][i]["requests"] for k,row in rows.items()}
        length = min(map(len, reqs.values()))
        whole = min(sum(r["capture"] + TTL <= rows[k]["first_exit"]
                        for r in stream) for k,stream in reqs.items())
        check(whole <= length, "bad paired prefix")
        for k,stream in reqs.items():
            common[k].update(outages(stream[:length]))
            full[k].update(outages(stream[:whole]))
    return {"common": common, "full": full}


def outputs(ref, other):
    """Compare decoded chunks with common indices and matched observation hashes."""
    stats = Counter()
    for i, (x,y) in enumerate(zip(ref["robots"], other["robots"], strict=True)):
        stats["assignments"] += 1
        stats["outcome_flips"] += x["terminal"] != y["terminal"]
        stats["initial_differences"] += ref["initial"][i] != other["initial"][i]
        stats["initial_view_changes"] += ref["views"][i] != other["views"][i]
        stats["first_state_changes"] += x["steps"][0]["state"] != y["steps"][0]["state"]
        for a,b in zip(x["requests"], y["requests"]):
            check(a["window"] == b["window"] and a["key"] == b["key"], "input pairing")
            stats["common"] += 1
            if a["observation"] != b["observation"]:
                continue
            stats["same_observation"] += 1
            if a["actions"] is None or b["actions"] is None:
                continue
            ident = i, a["window"]
            same = ref["width"][ident] == other["width"][ident]
            group = "same_width" if same else "different_width"
            stats[group] += 1
            stats[group + "_changed"] += a["actions"] != b["actions"]
            stats[group + "_gripper_sign"] += any((aa[6] > 0) != (bb[6] > 0)
                                                for aa,bb in zip(a["actions"], b["actions"]))
        for a,b in zip(x["steps"], y["steps"]):
            stats["common_steps"] += 1
            stats["changed_commands"] += a["command"] != b["command"]
    return stats


def ratio(c, name="loss"):
    return Fraction(c[name], c["issued"]) if c["issued"] else None


def summarize(stats):
    c = Counter()
    for row in stats:
        c.update(row)
    return c


def provenance(folder, rep, costs):
    meta = read(folder / "manifest.json")
    reference = read(RUNS / "b2_fleet_001/manifest.json")
    check((meta["repeat"], meta["windows"], tuple(meta["modes"]), meta["clock"]) ==
          (rep, 48, ARMS, "monotonic_ns"), "wrong experiment")
    for k in ("settings", "sha256", "libero", "openpi", "versions", "host"):
        check(meta[k] == reference[k], "B2 runtime changed: " + k)
    for k in ("sha256", "b0_sources", "b1_sources", "b2_sources", "b3_sources"):
        for path, value in meta[k].items():
            if not Path(path).is_absolute():
                check(digest(ROOT / path) == value, "changed source: " + path)
    check(set(meta["b3_sources"]) == {"b3/plan.py", "b3/fleet.py"}, "missing B3 source")
    check(meta["input_hashes"] == {
        "profiles.json": digest(ROOT / "paper2/b2/profiles.json"),
        "PROTOCOL.md": digest(ROOT / "paper2/b3/PROTOCOL.md")}, "changed design")
    for arm in ARMS:
        profile = meta["profiles"][arm]
        check(profile == reference["profiles"]["updated"] and
              profile["profile_ns"] == {str(i): costs[i] for i in range(1, 7)} and
              (profile["planning_ns"], profile["return_ns"]) == (500_000, 2_000_000),
              "mismatched timing profile")
    return meta["settings"]["CUDA_VISIBLE_DEVICES"]


def validate_roster(roster, b, initial, identities):
    reference = read(RUNS / "b2_fleet_001/clients_6.json")
    check(len(roster) == len(initial["keys"]) == len(initial["hashes"]) == 6, "incomplete roster")
    for i, c in enumerate(roster):
        old = reference[(i+b-6) % 4]
        check(c["start"] == 10 + 2*b + i//4 and c["freq"] == 20 and
              all(c[k] == old[k] for k in ("suite", "task_id", "name", "bddl_sha256", "geometry")),
              "task identity, clock or start")
        identity = (c["initial"], c["start"], c["name"], initial["keys"][i])
        check(identities.setdefault((b, i), identity) == identity, "repeat identity")


def check_trial(row, roster, initial, costs, keys):
    offsets = ([i*TTL//6 for i in range(6)] if row["phase"] == "spread"
               else [0]*3 + [TICK]*3)
    base = row["base"]
    starts = [base+x for x in offsets]
    cutoff = max(starts) + 49*TTL
    service = initial["service"]
    check(row["reservation_end"] == cutoff and row["offsets"] == offsets and
          row["initial_service"] == service and service["finish_ns"] <= base and
          service["finish_ns"] - service["start_ns"] == service["total_ns"] and
          len(row["robots"]) == len(row["initial"]) == 6, "reservation or initialization")
    stats = Counter(reserved_ns=cutoff-base, drain_ns=row["finished_ns"]-base,
                    spill_ns=max(0, row["finished_ns"]-cutoff), initial_ns=service["total_ns"],
                    at_cutoff=0)
    exits = []
    row["views"] = initial["hashes"]
    for i,c in enumerate(row["robots"]):
        by_client, exit_ns = check_client(c, starts[i], row["initial"][i], i, roster[i]["geometry"])
        stats.update(by_client)
        check(c["steps"][-1]["end"] <= row["finished_ns"], "step after drain")
        success = c["terminal"] and c["steps"][-1]["end"] <= cutoff
        stats["at_cutoff"] += success
        task = NAMES[(row["block"]+i) % 4]
        stats[task+"_success"] += success
        stats[task+"_assigned"] += 1
        exits.append(exit_ns)
        for r in c["requests"]:
            ident = row["block"], i, r["window"]
            check(keys.setdefault(ident, r["key"]) == r["key"] and
                  r["ready"] <= row["finished_ns"], "unmatched noise or late drain")
    row["first_exit"] = min(exits)
    ledger(row, costs, starts, stats)
    latest_service = max(d["service"]["finish_ns"] for d in row["ledger"] if d.get("service"))
    latest_receipt = max(r["ready"] for c in row["robots"] for r in c["requests"])
    stats["makespan_ns"] = max(max(exits), latest_service, latest_receipt)-base
    stats["pass_over"] = sum(p["end"]-p["begin"] > 500_000 for p in row["passes"])
    check(stats["issued"] + stats["unissued"] == 288 and
          stats["policy_steps"] + stats["fallback"] + 30 == stats["steps"], "unaccounted work")
    row["counts"] = stats


def load(folders):
    costs = b1_costs()
    rows, keys, identities, hashes = {}, {}, {}, {}
    previous = 0
    for rep, folder in enumerate(folders, 1):
        gpu = provenance(folder, rep, costs)
        paths = sorted(folder.glob("*.json"))
        check(len(paths) == 33, "unexpected count of JSON traces")
        hashes[rep] = {p.name: digest(p) for p in paths}
        cells = [(b, p) for b in BLOCKS for p in PHASES]
        if rep == 2:
            cells.reverse()
        seeds = {}
        for b, phase in cells:
            roster = read(folder / f"clients_{b}.json")
            initial = read(folder / f"initial_{b}.json")
            validate_roster(roster, b, initial, identities)
            k = (b-9 + PHASES.index(phase)) % 3
            arms = ARMS[k:] + ARMS[:k]
            if rep == 2:
                arms = arms[::-1]
            cell = rows[rep, b, phase] = {}
            for order, arm in enumerate(arms):
                path = folder / f"b{b}_n6_{phase}_{arm}.json"
                row = read(path)
                identity = [row[x] for x in ("repeat", "block", "phase", "order", "mode", "version")]
                check(identity == [rep, b, phase, order, arm, arm] and row["base"] > previous,
                      "trial chronology or assignment")
                if b not in seeds:
                    check(initial["service"]["start_ns"] > previous, "overlap with initialization")
                check_trial(row, roster, initial, costs, keys)
                states = [[s["state"] for s in c["steps"][:5]] for c in row["robots"]]
                seed = row["initial"], states
                check(seeds.setdefault(b, seed) == seed, "pre-request path changed within a block")
                cell[arm] = row
                previous = max(row["finished_ns"], row["reservation_end"])
    check(len(identities) == len(set(identities.values())) == 24, "unexpected repetitions")
    return rows, dict(gpu=gpu, service_ns=costs[1:], sha256=hashes)


def rates(stats):
    """Keep the common reservation separate from additional costs."""
    n = 3600 * NS * stats["at_cutoff"]
    fixed = stats["reserved_ns"]
    charged = fixed + stats["spill_ns"]
    return dict(**stats, loss_rate=float(ratio(stats)), repeated_rate=float(ratio(stats, "repeated")),
                native_per_hour=n / fixed, with_spill=n / charged,
                with_initial=n / (fixed + stats["initial_ns"]),
                with_spill_and_initial=n / (charged + stats["initial_ns"]),
                mean_age_ms=50 * stats["age_ticks"] / stats["policy_steps"])


def group(cells):
    """Pool numerators and denominators, keeping each client's outages intact."""
    pairs = [matched(cell) for cell in cells]
    result = {}
    for arm in ARMS:
        counts = summarize(cell[arm]["counts"] for cell in cells)
        result[arm] = rates(counts)
        result[arm]["longest"] = max((sum(1 for _ in g) for c in cells
                                       for robot in c[arm]["robots"]
                                       for bad,g in groupby(robot["requests"], lost) if bad), default=0)
        for k in ("common", "full"):
            result[arm][k] = summarize(pair[k][arm] for pair in pairs)
        durations = [p["end"]-p["begin"] for c in cells for p in c[arm]["passes"]]
        delays = [d["service"]["start_ns"]-d["decision"] for c in cells
                  for d in c[arm]["ledger"] if d.get("service")]
        result[arm].update(p95_poll_ns=quantile(durations, 95),
                           p95_plan_ns=quantile(delays, 95), max_plan_ns=max(delays))
    return result


def compare(grid, arm):
    """Use exact rational comparisons. A failure to satisfy a gate is descriptive."""
    def effect(rows):
        a, p = rows[arm], rows["proactive"]
        return ratio(a)-ratio(p), p["at_cutoff"]-a["at_cutoff"]

    delta, native = effect(grid["all"])
    baseline, proactive = grid["all"][arm], grid["all"]["proactive"]
    repeats = [effect(grid[f"repeat_{r}"]) for r in (1, 2)]
    blocks = [effect(grid[f"block_{b}"]) for b in BLOCKS]
    omit = [effect(grid[f"omit_{b}"]) for b in BLOCKS]
    gates = dict(
        reduction_at_least_half_point=delta >= Fraction(1, 200),
        both_repeats=all(d > 0 for d, _ in repeats),
        three_blocks=sum(d > 0 for d, _ in blocks) >= 3,
        every_deletion=all(d > 0 for d, _ in omit),
        repeated_no_higher=ratio(proactive, "repeated") <= ratio(baseline, "repeated"),
        late_within_one_percent=ratio(proactive, "late") <= Fraction(1, 100),
        cutoff_success_no_lower=native >= 0)
    extra = dict(native_both_repeats=all(n > 0 for _,n in repeats),
                 native_every_deletion=all(n > 0 for _,n in omit))
    differences = {k: dict(reduction_pp=float(100*effect(v)[0]), native_change=effect(v)[1])
                   for k,v in grid.items()}
    return dict(gates=gates, extra_task_gates=extra, timing=all(gates.values()),
                task=all(gates.values()) and all(extra.values()), differences=differences)


def three_wide(trials):
    """Exploratory after repeat 1. Two triples per period allow 125 ms apiece.

    Only dispatches begun before that trial's own first actual exit enter.
    Count overlapping pairs within trials. These are not independent samples.
    """
    durations, pairs = [], []
    batches = 0
    for row in trials:
        first = min(robot["steps"][-1]["end"] for robot in row["robots"])
        prior = None
        for d in row["ledger"]:
            if not d.get("service") or d["decision"] >= first:
                continue
            batches += 1
            if len(d["batches"][0]) != 3:
                prior = None
                continue
            s = d["service"]
            duration = s["finish_ns"] - s["start_ns"]
            durations.append(s)
            if prior is not None:
                pairs.append(prior + duration)
            prior = duration
    medians = {k: quantile([s[k] for s in durations], 50)
               for k in ("total_ns", "sample_ns", "transform_ns", "decode_ns")}
    return dict(batches=batches, triples=len(durations), medians=medians,
                at_least_125_ms=sum(s["total_ns"] >= TTL//2 for s in durations),
                pairs=len(pairs), at_least_250_ms=sum(t >= TTL for t in pairs))


def exploratory(rows):
    b2 = [read(RUNS / f"b2_fleet_001/b{b}_n6_groups_updated.json") for b in range(6, 9)]
    pressure = {"b2_updated": three_wide(b2)}
    for rep in (1, 2):
        for arm in ARMS:
            pressure[f"r{rep}_{arm}"] = three_wide([rows[rep,b,"groups"][arm] for b in BLOCKS])
    longest = {arm: [] for arm in ARMS}
    for (rep,b,phase), cell in rows.items():
        for arm, row in cell.items():
            for i,robot in enumerate(row["robots"]):
                for loss, run in groupby(robot["requests"], lost):
                    if not loss:
                        continue
                    path = list(run)
                    n = len(path)
                    previous = longest[arm][0]["length"] if longest[arm] else 0
                    if n < previous:
                        continue
                    if n > previous:
                        longest[arm] = []
                    longest[arm].append(dict(repeat=rep, block=b, phase=phase, robot=i,
                                             task=NAMES[(i+b) % 4], first=path[0]["window"],
                                             length=n, terminal=robot["terminal"],
                                             censored=path[-1] is robot["requests"][-1]))
    return dict(grouped_before_own_exit=pressure, longest_chains=longest)


def audit(folders):
    rows, provenance_record = load(folders)
    groups = {"all": group(list(rows.values()))}
    for b in BLOCKS:
        groups[f"block_{b}"] = group([c for (_,k,_),c in rows.items() if k == b])
        groups[f"omit_{b}"] = group([c for (_,k,_),c in rows.items() if k != b])
    for rep in (1, 2):
        groups[f"repeat_{rep}"] = group([c for (r,_,_),c in rows.items() if rep == r])
    for phase in PHASES:
        groups[phase] = group([c for (_,_,p),c in rows.items() if p == phase])
    for (rep,b,phase),cell in rows.items():
        groups[f"r{rep}_b{b}_{phase}"] = group([cell])
    comparisons = {arm: compare(groups, arm) for arm in ("fixed", "calendar")}
    within = {arm: summarize(outputs(c[arm], c["proactive"]) for c in rows.values())
              for arm in ("fixed", "calendar")}
    across = {arm: summarize(outputs(rows[1,b,p][arm], rows[2,b,p][arm])
                             for b in BLOCKS for p in PHASES) for arm in ARMS}
    # The same six-client assignment in a block is reused in both patterns.
    unique = [initial for b in BLOCKS
              for initial in zip(rows[1,b,"spread"]["fixed"]["initial"],
                                 rows[2,b,"spread"]["fixed"]["initial"], strict=True)]
    valid_latches = all(groups["all"][arm]["late_poll"] == 0 for arm in ARMS)
    return dict(provenance=provenance_record, comparisons=comparisons, exploratory=exploratory(rows),
                first_eligible_latch=valid_latches,
                promote=valid_latches and all(c["timing"] for c in comparisons.values()),
                task_rate_advantage=valid_latches and all(c["task"] for c in comparisons.values()),
                within=within, across=across, unique_initial_changes=sum(a != b for a,b in unique),
                groups=groups)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path, nargs="?", default=RUNS/"b3_fleet_001")
    parser.add_argument("second", type=Path, nargs="?", default=RUNS/"b3_fleet_002")
    args = parser.parse_args()
    print(json.dumps(audit((args.first, args.second)), indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
