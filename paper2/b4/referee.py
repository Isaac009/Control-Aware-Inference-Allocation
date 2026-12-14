"""Independently reconstruct B4 from the raw fleet traces using the standard library."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
from itertools import combinations, groupby, product
from math import isfinite
from statistics import median
from pathlib import Path
import json


ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "runs"
NS = 1_000_000_000
TICK = NS // 20
TTL = TICK * 5
BLOCKS = range(13, 19)
PHASES = ("spread", "groups")
NAMES = ("milk", "drawer", "plate", "bottle")
ARMS = ("fixed", "single", "proactive", "guarded")
REPEATS = range(1, 5)
DESIGN = ROOT / "paper2/b4"


def check(yes, reason):
    if not yes:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def quantile(seq, p):
    return sorted(seq)[(len(seq) * p - 1) // 100] if seq else None


def b1_costs(percentile=95):
    """Recover calibrated service from actual start and finish stamps."""
    by_width = defaultdict(list)
    for f in (RUNS / "b1_fleet_001").glob("b*_n*.json"):
        for e in read(f)["ledger"]:
            if e.get("batches"):
                s = e["service"]
                by_width[len(e["batches"][0])].append(s["finish_ns"] - s["start_ns"])
    sizes = range(1, 7)
    check([len(by_width[w]) for w in sizes] == [286, 517, 309, 51, 26, 20], "B1 corpus")
    return [0] + [quantile(by_width[w], percentile) for w in sizes]


def lost(r):
    return r["actions"] is None or r["ready"] >= r["capture"] + TTL


def chunk(value):
    return (len(value) == 10 and all(len(action) == 7 and
            all(type(x) in (int, float) and isfinite(x) for x in action) for action in value))


def outages(reqs):
    """Count losses in one client stream or a trimmed prefix."""
    result = Counter(issued=len(reqs), loss=0, denied=0, late=0,
                     runs=0, repeated=0, censored=0, adjacent=0, long_runs=0,
                     clients_over_four=0, censored_long_runs=0)
    for bad, group in groupby(reqs, lost):
        if bad:
            run = list(group)
            n = len(run)
            denied = sum(r["actions"] is None for r in run)
            result.update(loss=n, denied=denied, late=n-denied, runs=1,
                          repeated=n >= 2, adjacent=n-1, censored=run[-1] is reqs[-1],
                          long_runs=n > 4, censored_long_runs=n > 4 and run[-1] is reqs[-1])
    result["clients_over_four"] = int(result["long_runs"] > 0)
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


def legal_batches(q, now, cost, prior):
    """Enumerate every subset and every partition in EDF order.

    Once requests are visible, exchanging inverted deadlines preserves
    feasibility. Try all subsets explicitly, including dropped requests.
    """
    order = sorted(q, key=lambda k: (q[k]["capture"], q[k]["enqueued"], k))
    for n in range(len(q), 0, -1):
        feasible = []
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
                    feasible.append((work, indices, tuple(map(len,groups)), groups))
        if feasible:
            base = min(feasible)
            same = [x for x in feasible if x[2] == base[2]]
            def priority(candidate):
                digits = candidate[1]
                return -sum(prior[int(order[i])] for i in digits), digits
            pick = min(same, key=priority)
            possible = {order[j] for _,idx,_,_ in same for j in idx}
            return base[-1], pick[-1], possible
    return [], [], set()


def baseline_wait(q, now, cost):
    """B0 floor bounded by planning, return, and one more admission."""
    m = len(q)
    if m == 6:
        return now
    oldest = min(r["capture"] for r in q.values())
    enqueued = min(r["enqueued"] for r in q.values())
    last = oldest + TTL - 2_500_001
    return max(now, min(enqueued + 5_000_000, last - cost[m+1]))


def waits(q, now, cost, starts, latest, closed):
    """Assign each unseen job to the first batch, a second batch or a drop."""
    fixed = baseline_wait(q, now, cost)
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
    best = single = None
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
        if not second and (single is None or candidate < single):
            single = candidate
    first = fixed if single is None else max(fixed, single[-1])
    second = fixed if best is None else max(fixed, best[-1])
    return dict(fixed=fixed, single=first, proactive=second, guarded=second)


def polls(row, starts, cost, counts):
    """Reconstruct only from events already seen, ignoring future trajectory data."""
    pending, closed, latest, launches = {}, set(), [0]*6, {}
    decisions = {d["decision"]:d for d in row["ledger"] if d["kind"] == "decision"}
    overwritten = {(d["request"]["robot"], d["request"]["window"]):d
                   for d in row["ledger"] if d["kind"] == "superseded"}
    prior = [0]*6
    row["denial_reason"] = {k:"superseded" for k in overwritten}
    ever_changed = False
    seen, previous = 0, row["base"]
    counts.update(holds=0, hold_eval_ns=0, extended_polls=0, extended_before_exit=0,
                  wait_disagreements=0, proactive_sooner=0, proactive_later=0,
                  priority_changes=0, first_batch_changes=0, trials_with_change=0,
                  switchable_denials=0, alone_infeasible=0, unexchangeable_denials=0)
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
                if str(i) in pending:
                    d = overwritten.pop((i, latest[i]))
                    check(event["seen_ns"] <= d["decision"] <= now, "supersession time")
                    prior[i] += 1
                latest[i] = w
                pending[str(i)] = dict(capture=starts[i]+TTL*w, enqueued=event["arrival"],
                                       window=w, robot=i)
        seen = p["seen"]
        check(sorted([h["robot"],h["window"]] for h in pending.values()) == p["pending"],
              "unexplained pending set")
        alternatives = waits(pending, now, cost, starts, latest, closed)
        target = alternatives[row["version"]]
        counts["wait_disagreements"] += alternatives["single"] != alternatives["proactive"]
        counts["proactive_sooner"] += alternatives["single"] > alternatives["proactive"]
        counts["proactive_later"] += alternatives["single"] < alternatives["proactive"]
        check(target == p["until"], "coalescing forecast")
        if target > now:
            counts["holds"] += 1
            counts["hold_eval_ns"] += p["end"]-now
            if target > alternatives["fixed"]:
                counts["extended_polls"] += 1
                counts["extended_before_exit"] += now < row["first_exit"]
        if target == now:
            d = decisions.pop(now)
            previous = d["sent"]
            check(d["prior_denials"] == prior, "denial history")
            base, guarded, possible = legal_batches(pending, now, cost, prior)
            if base != guarded:
                ever_changed = True
                counts["priority_changes"] += 1
                counts["first_batch_changes"] += base[0] != guarded[0]
            expected = guarded if row["version"] == "guarded" else base
            check(d["batches"] == expected, "admission plan")
            for i in d["denied"]:
                prior[int(i)] += 1
                counts["switchable_denials"] += i in possible
                counts["unexchangeable_denials"] += i not in possible
                alone = now + 2_500_000 + cost[1] >= pending[i]["capture"] + TTL
                counts["alone_infeasible"] += alone
                reason = "expired_alone" if alone else "switchable" if i in possible else "shape_limited"
                row["denial_reason"][int(i), pending[i]["window"]] = reason
            if expected:
                for i in expected[0]:
                    prior[int(i)] = 0
            for i in d["denied"] + (d["batches"][0] if d["batches"] else []):
                pending.pop(i)
            launches[now] = p
    counts["trials_with_change"] = int(ever_changed)
    check(not pending and not decisions and not overwritten, "unexplained dispatch")
    check(all(e["kind"]=="drain" for e in row["events"][seen:]), "unconsumed request")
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
                  k[1] == len(row["robots"][k[0]]["requests"]) and
                  row["robots"][k[0]]["steps"][-1]["end"] <= event["arrival"], "drain mismatch")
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
          counts["denied"] == sum(v == 0 for v in widths.values()) == len(row["denial_reason"]),
          "unreconciled requests")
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
    for k in ("sha256", "b0_sources", "b1_sources", "b2_sources", "b3_sources", "b4_sources"):
        for path, value in meta[k].items():
            if not Path(path).is_absolute():
                check(digest(ROOT / path) == value, "changed source: " + path)
    check(set(meta["b3_sources"]) == {str(f.relative_to(ROOT)) for f in (ROOT/"b3").glob("*.py")},
          "missing B3 source")
    check(set(meta["b4_sources"]) == {"b4/__init__.py", "b4/plan.py", "b4/fleet.py"},
          "missing B4 source")
    check(meta["input_hashes"] == {
        "profiles.json": digest(ROOT / "paper2/b2/profiles.json"),
        "PROTOCOL.md": digest(DESIGN / "PROTOCOL.md"),
        "ORDER.json": digest(DESIGN / "ORDER.json")}, "changed design")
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
              c["observation"] == initial["hashes"][i] and
              all(c[k] == old[k] for k in ("suite", "task_id", "name", "prompt", "bddl_sha256", "geometry")),
              "task identity, clock or start")
        identity = (c["initial"], c["start"], c["name"], initial["keys"][i], c["observation"])
        check(identities.setdefault((b, i), identity) == identity, "repeat identity")


def check_call(s, earliest):
    parts = [s[k] for k in ("transform_ns","sample_ns","decode_ns")]
    check(earliest <= s["start_ns"] < s["finish_ns"] and min(parts) >= 0 and
          s["finish_ns"]-s["start_ns"] == sum(parts) == s["total_ns"], "warm call")
    return s["finish_ns"]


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
                    probe_ns=sum(s["total_ns"] for s in row["probe"]),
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
        for key in ("loss", "issued", "fallback", "clients_over_four"):
            stats[task + "_" + key] += by_client[key]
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


def design():
    assignments = read(DESIGN / "ORDER.json")
    check(set(assignments) == set(map(str, REPEATS)), "process count")
    positions, transitions, paired = Counter(), Counter(), Counter()
    mirrors = defaultdict(list)
    for proc, cells in assignments.items():
        check(len(cells)==6 and len({b for b,p,_ in cells}) == 3, "wrong block count")
        check({(b,p) for b,p,_ in cells} == {(b,p) for b,_,_ in cells for p in PHASES},
              "unpaired phase")
        check({arms[0] for b,p,arms in cells} == set(ARMS), "missing first position")
        for b,p,arms in cells:
            check(len(arms)==4 and set(arms)==set(ARMS), "treatment set")
            positions.update(enumerate(arms))
            transitions.update(zip(arms, arms[1:]))
            paired[b,p] += 1
            mirrors[b,p].append((proc,arms))
    check(paired == Counter({(b,p):2 for b in BLOCKS for p in PHASES}), "replication")
    check(len(positions)==16 and set(positions.values()) == {6}, "assignment imbalance")
    check(len(transitions)==12 and set(transitions.values()) == {6}, "predecessor imbalance")
    for phase in PHASES:
        orders = [arms for cells in assignments.values() for b,p,arms in cells if p==phase]
        for i in range(4):
            check(Counter(o[i] for o in orders) == Counter({a:3 for a in ARMS}), "phase imbalance")
        edges = Counter(edge for o in orders for edge in zip(o,o[1:]))
        check(len(edges)==12 and set(edges.values())=={3}, "phase predecessor imbalance")
    check(all(a[::-1] == b for (_,a),(_,b) in mirrors.values()), "non-mirrored order")
    by_pair = Counter(tuple(r for r,_ in pair) for pair in mirrors.values())
    check(len(by_pair) == 6 and set(by_pair.values()) == {2}, "process overlap")
    counts = dict(position_by_arm={a:[positions[i,a] for i in range(4)] for a in ARMS},
                  previous_by_arm={a:{b:transitions[b,a] for b in ARMS if a!=b} for a in ARMS})
    return assignments, counts


def load(folders):
    costs = b1_costs()
    order, balance = design()
    rows, keys, identities, hashes, logs = {}, {}, {}, {}, {}
    previous = 0
    for rep, folder in zip(REPEATS, folders, strict=True):
        gpu = provenance(folder, rep, costs)
        paths = sorted(folder.glob("*.json"))
        check(len(paths) == 31, "unexpected count of JSON traces")
        hashes[rep] = {p.name: digest(p) for p in paths}
        seeds, expected_log = {}, []
        for b, phase, arms in order[str(rep)]:
            roster = read(folder / f"clients_{b}.json")
            initial = read(folder / f"initial_{b}.json")
            validate_roster(roster, b, initial, identities)
            cell = rows[rep, b, phase] = {}
            for position, arm in enumerate(arms):
                path = folder / f"b{b}_n6_{phase}_{arm}.json"
                row = read(path)
                identity = [row[x] for x in ("repeat", "block", "phase", "order", "mode", "version")]
                check(identity == [rep, b, phase, position, arm, arm] and row["base"] > previous,
                      "trial chronology or assignment")
                if b not in seeds:
                    previous = check_call(initial["service"], previous)
                check(len(row["probe"]) == 5, "probe count")
                for s in row["probe"]:
                    previous = check_call(s, previous)
                check(previous <= row["base"], "probe ran during trial")
                check_trial(row, roster, initial, costs, keys)
                states = [[s["state"] for s in c["steps"][:5]] for c in row["robots"]]
                seed = row["initial"], states
                check(seeds.setdefault(b, seed) == seed, "pre-request path changed within a block")
                cell[arm] = row
                previous = max(row["finished_ns"], row["reservation_end"])
                expected_log.append(f"{path.stem} {len(row['ledger'])}")
        log = folder.with_suffix(".log")
        lines = [s.strip() for s in log.read_text().splitlines() if "_n6_" in s]
        check(lines == expected_log, f"{log.name} trial order or ledger counts")
        logs[rep] = dict(sha256=digest(log), trials=len(lines), last=lines[-1],
                         last_drains=sum(e["kind"] == "drain" for e in row["events"]),
                         last_finish_minus_cutoff_ns=row["finished_ns"]-row["reservation_end"])
    check(len(identities) == len({(x[1],x[2]) for x in identities.values()}) == 36, "unexpected repetitions")
    return rows, dict(gpu=gpu, service_ns=costs[1:], sha256=hashes, logs=logs, **balance)


def rates(stats):
    """Keep the common reservation separate from additional costs."""
    n = 3600 * NS * stats["at_cutoff"]
    fixed = stats["reserved_ns"]
    charged = fixed + stats["spill_ns"]
    return dict(**stats, loss_rate=float(ratio(stats)), repeated_rate=float(ratio(stats, "repeated")),
                native_per_hour=n / fixed, with_spill=n / charged,
                with_initial=n / (fixed + stats["initial_ns"]),
                with_spill_and_initial=n / (charged + stats["initial_ns"]),
                with_spill_initial_probes=n / (charged + stats["initial_ns"] + stats["probe_ns"]),
                mean_age_ms=50 * stats["age_ticks"] / stats["policy_steps"],
                client_risk=stats["clients_over_four"]/stats["assigned"])


def group(cells):
    """Pool numerators and denominators, keeping each client's outages intact."""
    pairs = [matched(cell) for cell in cells]
    result = {}
    for arm in ARMS:
        counts = summarize(cell[arm]["counts"] for cell in cells)
        result[arm] = rates(counts)
        streams = [robot["requests"] for c in cells for robot in c[arm]["robots"]]
        maxima = [max((len(list(g)) for bad,g in groupby(s,lost) if bad),default=0) for s in streams]
        denied = [max((len(list(g)) for bad,g in groupby(s,lambda r:r["actions"] is None) if bad),
                      default=0) for s in streams]
        check(sum(n>4 for n in maxima) == counts["clients_over_four"], "client incidence")
        result[arm].update(longest=max(maxima), longest_denied=max(denied),
                           p95_max=quantile(maxima,95), p95_denied=quantile(denied,95),
                           max_histogram=Counter(maxima), denied_histogram=Counter(denied))
        for k in ("common", "full"):
            result[arm][k] = summarize(pair[k][arm] for pair in pairs)
        durations = [p["end"]-p["begin"] for c in cells for p in c[arm]["passes"]]
        delays = [d["service"]["start_ns"]-d["decision"] for c in cells
                  for d in c[arm]["ledger"] if d.get("service")]
        result[arm].update(p95_poll_ns=quantile(durations, 95),
                           p95_plan_ns=quantile(delays, 95), max_plan_ns=max(delays))
    return result


def cell_name(key):
    rep, b, phase = key
    return f"r{rep}_b{b}_{phase}"


def speed(cell):
    """Use only pre-cell measurements for the labels. Check later calls separately."""
    ordered = sorted(cell.values(), key=lambda r:r["order"])
    warm = [[s["finish_ns"]-s["start_ns"] for s in row["probe"]] for row in ordered]
    first = median(warm[0])
    later = [t for calls in warm[1:] for t in calls]
    triples = {r["mode"]:[d["service"]["finish_ns"]-d["service"]["start_ns"]
                          for d in r["ledger"] if d.get("service")
                          and d["service"]["start_ns"] < r["first_exit"]
                          and len(d["batches"][0]) == 3] for r in ordered}
    observed = [x for values in triples.values() for x in values]
    return dict(order=[r["mode"] for r in ordered], first_ns=first,
                speed="fast" if first < TTL//2 else "slow",
                by_trial_ns=list(map(median,warm)), later_ns=median(later),
                all_twenty_ns=median(warm[0]+later),
                live_n={k:len(v) for k,v in triples.items()},
                live_median_ns={k:median(v) if v else None for k,v in triples.items()},
                live_ns=median(observed) if observed else None)


def speed_summary(probes, keys):
    """Descriptive calibration check, pooled over cells with equal cell weight."""
    reference = [probes[k]["first_ns"] for k in keys]
    info = dict(cells=len(keys), blocks=sorted({k[1] for k in keys}),
                processes=sorted({k[0] for k in keys}), phases=Counter(k[2] for k in keys),
                median_ns=median(reference), min_ns=min(reference), max_ns=max(reference))
    for name in ("later_ns", "all_twenty_ns", "live_ns"):
        paired = [(probes[k]["first_ns"],probes[k][name]) for k in keys
                  if probes[k][name] is not None]
        info[name] = dict(n=len(paired), same_side=sum((x<TTL//2)==(y<TTL//2) for x,y in paired),
                          median=median(y for x,y in paired) if paired else None,
                          median_delta=median(y-x for x,y in paired) if paired else None)
    return info


def split(rows):
    probes = {k:speed(c) for k,c in rows.items()}
    ranked = sorted(rows, key=lambda k:(probes[k]["first_ns"], *k))
    by_speed = {"fast":[k for k in rows if probes[k]["speed"]=="fast"],
                "slow":[k for k in rows if probes[k]["speed"]=="slow"],
                "fast20":[k for k in rows if probes[k]["all_twenty_ns"] < TTL//2],
                "slow20":[k for k in rows if probes[k]["all_twenty_ns"] >= TTL//2],
                "lower12":ranked[:12], "upper12":ranked[12:]}
    by_speed = {k:v for k,v in by_speed.items() if v}
    summary = {k:speed_summary(probes,v) for k,v in {"all":list(rows), **by_speed}.items()}
    support = all(k in summary and summary[k]["cells"]>=4 and len(summary[k]["blocks"])>=3
                  for k in ("fast","slow"))
    keys = {"all":list(rows), **by_speed}
    for b in BLOCKS:
        keys[f"block_{b}"] = [k for k in rows if k[1] == b]
        keys[f"omit_{b}"] = [k for k in rows if k[1] != b]
    for rep in REPEATS:
        keys[f"repeat_{rep}"] = [k for k in rows if k[0] == rep]
    for phase in PHASES:
        keys[phase] = [k for k in rows if k[2] == phase]
    keys.update({cell_name(k):[k] for k in rows})
    groups = {name:group([rows[k] for k in subset]) for name,subset in keys.items()}
    return groups, dict(support=support, summary=summary,
                        cells={cell_name(k):probes[k] for k in ranked})


def outage_detail(rows):
    """Resolve the longest losses into model-limited denials, choices and late receipts."""
    result = {}
    for arm in ARMS:
        runs = []
        for key,cell in rows.items():
            _,b,_ = key
            row = cell[arm]
            for i,c in enumerate(row["robots"]):
                for bad,g in groupby(c["requests"], lost):
                    if not bad:
                        continue
                    path = list(g)
                    why = [row["denial_reason"].get((i,v["window"]), "late") for v in path]
                    runs.append(dict(cell=cell_name(key), robot=i, task=NAMES[(i+b)%4],
                                     start=10+2*b+i//4, first=path[0]["window"], length=len(path),
                                     reasons=why, terminal=c["terminal"],
                                     censored=path[-1] is c["requests"][-1]))
        longest = max((r["length"] for r in runs), default=0)
        result[arm] = dict(length_counts=Counter(r["length"] for r in runs),
                           longest_or_over_limit=[r for r in runs if r["length"] >= min(5,longest)])
    return result


def controls(rows):
    """Compare matched requests within cells and across the two appearances of each block."""
    within = {a+"_vs_"+b:summarize(outputs(cell[a],cell[b]) for cell in rows.values())
              for a,b in combinations(ARMS,2)}
    pairs = [[rows[k] for k in sorted(rows) if k[1:] == (b,p)] for b in BLOCKS for p in PHASES]
    across = {a:summarize(outputs(left[a],right[a]) for left,right in pairs) for a in ARMS}
    unique = sum(u != v for left,right in pairs[::2] for u,v in
                 zip(left["fixed"]["initial"],right["fixed"]["initial"],strict=True))
    return dict(within=within, across=across, unique_initial_changes=unique)


def order_sensitivity(rows, a, b):
    """Exploratory after process one. Separate the mirrored rows by relative order."""
    result = {}
    for label, earlier in (("earlier", True), ("later", False)):
        selected = {k:v for k,v in rows.items() if (v[a]["order"] < v[b]["order"]) == earlier}
        check(len(selected)==len({(k[1],k[2]) for k in selected})==12, "unbalanced relative order")
        aa = summarize(v[a]["counts"] for v in selected.values())
        bb = summarize(v[b]["counts"] for v in selected.values())
        d = [ratio(v[b]["counts"])-ratio(v[a]["counts"]) for v in selected.values()]
        result[label] = dict(cells=len(d), improved=sum(x>0 for x in d),
                             ties=sum(x==0 for x in d), reduction_pp=float(100*(ratio(bb)-ratio(aa))),
                             equal_cell_pp=float(100*sum(d)/len(d)),
                             native_change=aa["at_cutoff"]-bb["at_cutoff"])
    return result


def compare(groups, support, candidate, comparator):
    """Separate descriptive speed support, operational screening and native outcomes."""
    def delta(key):
        rows = groups[key]
        return ratio(rows[comparator]) - ratio(rows[candidate])

    def change(key, field="at_cutoff"):
        rows = groups[key]
        return rows[candidate][field] - rows[comparator][field]

    timing = dict(half_point=delta("all") >= Fraction(1,200),
                  four_blocks=sum(delta(f"block_{b}")>0 for b in BLOCKS)>=4,
                  three_processes=sum(delta(f"repeat_{r}")>0 for r in REPEATS)>=3,
                  every_deletion=all(delta(f"omit_{b}")>0 for b in BLOCKS),
                  both_halves=min(delta("lower12"),delta("upper12"))>0)
    absolute = min(delta("fast"),delta("slow"))>0 if support else None
    task = dict(all_processes=all(change(f"repeat_{r}")>0 for r in REPEATS),
                every_deletion=all(change(f"omit_{b}")>0 for b in BLOCKS),
                each_task=all(change("all",t+"_success")>=0 for t in NAMES))
    differences = {k:dict(reduction_pp=float(100*delta(k)), native_change=change(k)) for k in groups}
    return dict(timing=all(timing.values()), timing_checks=timing, absolute=absolute,
                task=all(task.values()), task_checks=task, differences=differences)


def guard(groups):
    g,p = groups["all"]["guarded"],groups["all"]["proactive"]
    blocks = [b for b in BLOCKS if groups[f"block_{b}"]["guarded"]["first_batch_changes"]]
    affected = [b for b in BLOCKS if groups[f"block_{b}"]["proactive"]["clients_over_four"]]
    enough = (g["first_batch_changes"]>=10 and len(blocks)>=3 and
              p["clients_over_four"]>=3 and len(affected)>=2)
    tests = dict(fewer_affected=g["clients_over_four"]<p["clients_over_four"],
                 deletions=all(groups[f"omit_{b}"]["guarded"]["clients_over_four"] <=
                               groups[f"omit_{b}"]["proactive"]["clients_over_four"]
                               for b in BLOCKS),
                 p95=g["p95_max"]<=p["p95_max"],
                 runs=ratio(g,"repeated")<=ratio(p,"repeated"),
                 loss=ratio(g)-ratio(p) <= Fraction(1,200), native=g["at_cutoff"]>=p["at_cutoff"])
    return dict(exposure=enough, benefit=all(tests.values()) if enough else None,
                changes=g["first_batch_changes"], blocks_changed=blocks,
                violations=p["clients_over_four"], blocks_affected=affected,
                benefit_checks=tests)


def model(row, arm, costs, actual):
    """Replay an exogenous event tape. Only the live analysis uses measured receipts."""
    starts = [row["base"]+t for t in row["offsets"]]
    messages = iter(sorted(row["events"], key=lambda e:e["arrival"]))
    event = next(messages, None)
    open_queue, drained, kept = {}, set(), set()
    prior, latest = [0]*6, [0]*6
    free = row["base"]
    while event or open_queue:
        if event and (not open_queue or event["arrival"]<=free):
            free = max(free,event["arrival"])
            i,w = event["robot"],event["window"]
            if event["kind"]=="drain":
                check(w==latest[i], "out-of-order exit")
                drained.add(i)
            else:
                check(i not in drained and latest[i]+1==w, "out-of-order input")
                if str(i) in open_queue:
                    check(event["arrival"]>=starts[i]+w*TTL, "early overwrite")
                    prior[i] += 1
                open_queue[str(i)] = dict(capture=starts[i]+w*TTL, enqueued=event["arrival"])
                latest[i] = w
            event = next(messages, None)
            continue
        target = waits(open_queue,free,costs,starts,latest,drained)[arm]
        if target > free:
            free = min(target,event["arrival"]) if event else target
            continue
        base, guarded, _ = legal_batches(open_queue,free,costs,prior)
        selection = guarded if arm=="guarded" else base
        granted = {i for batch in selection for i in batch}
        for k in set(open_queue)-granted:
            del open_queue[k]
            prior[int(k)] += 1
        free += 500_000
        if selection:
            free += actual[len(selection[0])] + 2_000_000
            for k in selection[0]:
                i = int(k)
                check(free < open_queue.pop(k)["capture"]+TTL, "late modeled reply")
                kept.add((i,latest[i]))
                prior[i] = 0
    check(len(drained)==6, "missing modeled exit")
    return {(i,w) for i,n in enumerate(latest) for w in range(1,n+1)} - kept


def sensitivity(rows):
    """Count modeled loss flags without policy outputs or new trajectories."""
    costs, fast = b1_costs(), b1_costs(50)
    middle = [(x+y)//2 for x,y in zip(costs,fast)]
    result = {}
    for scenario,actual in (("median",fast), ("midpoint",middle), ("p95",costs)):
        counts = Counter()
        for cell in rows.values():
            for source,row in cell.items():
                observed = {(i,r["window"]) for i,c in enumerate(row["robots"])
                            for r in c["requests"] if lost(r)}
                flags = {a:model(row,a,costs,actual) for a in ARMS}
                counts.update(tapes=1, issued=row["counts"]["issued"], observed=len(observed),
                              self_model=len(flags[source]), self_status_changes=len(flags[source]^observed),
                              guarded_vs_proactive_changes=len(flags["guarded"]^flags["proactive"]),
                              single_vs_proactive_changes=len(flags["single"]^flags["proactive"]))
                for arm,losses in flags.items():
                    counts[arm+"_loss"] += len(losses)
                    # Consecutive windows have equal window-minus-index.
                    for i in range(6):
                        windows = sorted(w for robot,w in losses if robot==i)
                        runs = Counter(w-j for j,w in enumerate(windows))
                        length = max(runs.values(),default=0)
                        counts[arm+"_affected"] += length>4
                        counts[arm+"_longest"] = max(length,counts[arm+"_longest"])
        result[scenario] = counts
    return result


def audit(folders):
    rows, provenance_record = load(folders)
    groups, probes = split(rows)
    pairs = (("proactive","fixed"), ("proactive","single"), ("single","fixed"), ("guarded","fixed"))
    comparisons = {a+"_vs_"+b:compare(groups, probes["support"], a, b) for a,b in pairs}
    valid = all(groups["all"][arm]["late_poll"]==0 for arm in ARMS)
    screen = {}
    f = groups["all"]["fixed"]
    for a in ARMS[1:]:
        c = groups["all"][a]
        d = comparisons[a+"_vs_fixed"]
        screen[a] = dict(audit=valid, timing=d["timing"], absolute=d["absolute"] is True,
                         late=ratio(c,"late")<=Fraction(1,100),
                         runs=ratio(c,"repeated")<=ratio(f,"repeated"),
                         p95=c["p95_max"]<=f["p95_max"], ceiling=c["longest"]<=4,
                         native=c["at_cutoff"]>=f["at_cutoff"])
    return dict(provenance=provenance_record, comparisons=comparisons, groups=groups,
                speed=probes, guard=guard(groups), first_eligible_latch=valid,
                exploratory_order={a+"_vs_"+b:order_sensitivity(rows,a,b)
                                   for a,b in (*pairs, ("guarded","proactive"))},
                operational={a:all(t.values()) for a,t in screen.items()},
                operational_checks=screen, outages=outage_detail(rows), replay=sensitivity(rows),
                **controls(rows))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="*",
                        help="four B4 process directories in order with sibling .log files")
    args = parser.parse_args()
    paths = args.folders or [RUNS/f"b4_fleet_{i:03d}" for i in REPEATS]
    print(json.dumps(audit(paths), indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
