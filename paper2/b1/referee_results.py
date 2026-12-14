"""Independent B1 reconstruction from raw local files. No study imports.

Run with Python 3.10+ and assertions enabled. The screen is compared AFTER
selection. B1 cross-fit profiles are retrospective snapshot sensitivity only.
"""

import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
from itertools import combinations, groupby, product
import json
from pathlib import Path
from struct import pack

HERE = Path(__file__).resolve().parent
RUNS = HERE.parents[1] / "runs"
B0, B1, PAIRS = (RUNS / name for name in ("b0_fleet_001", "b1_fleet_001", "b1_pairs_001"))
STEP = 50_000_000
TTL = STEP * 5


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def timely(x):
    return x["actions"] is not None and x["ready"] - x["capture"] < TTL


def last_receipt(row, d):
    return max(row["robots"][int(k)]["requests"][d["pending"][k]["window"]-1]["ready"]
               for k in d["batches"][0])


def observations(folder):
    samples = []
    losses = defaultdict(Counter)
    for path in sorted(folder.glob("b*_n*.json")):
        row = read(path)
        cell = f'{len(row["robots"])}_{row["phase"]}'
        for robot in row["robots"]:
            for x in robot["requests"]:
                losses[cell, row["mode"]].update(issued=1, lost=int(not timely(x)))
        for d in row["ledger"]:
            if not d.get("batches"):
                continue
            start = d["service"]["start_ns"]
            finish = d["service"]["finish_ns"]
            samples.append((row["block"], cell, len(d["batches"][0]), start-d["decision"],
                            finish-start, last_receipt(row, d)-finish))
    return samples, {k: Fraction(v["lost"], v["issued"]) for k, v in losses.items()}


def budget(samples, missing=None):
    """Independently reproduce nearest-rank p95 and overhead floors."""
    profile = [0]
    plan, tail = 500_000, 2_000_000
    for n in range(1, 7):
        rows = [s for s in samples if s[2] == n]
        if not rows:
            assert missing is not None
            profile.append(max(profile[-1], missing[0][n]))
            continue
        idx = (95*len(rows)-1)//100
        p, service, ret = (sorted(row[j] for row in rows)[idx] for j in (3, 4, 5))
        profile.append(max(profile[-1], service))
        plan, tail = max(plan, p), max(tail, ret)
    return profile, plan + tail


def schedules(slack, cost, start=0, work=0, ids=(), shape=()):
    """All subsets and batch boundaries. Earlier deadlines can always be
    moved ahead of later ones when all requests have already arrived.
    """
    yield (-len(ids), work, ids, shape)
    for n in range(1, len(slack)-start+1):
        ready = work + cost[n]
        for g in combinations(range(start, len(slack)), n):
            if ready < slack[g[0]]:
                yield from schedules(slack, cost, g[-1]+1, ready, ids+g, shape+(n,))


def prefixes(row, roster, stats):
    facts = {}
    for i, robot in enumerate(row["robots"]):
        geom = roster[i]["geometry"]
        assert roster[i]["start"] == 10 + 2*row["block"] + i//4
        assert geom["body"] == ("milk_1_main", "wooden_cabinet_1_cabinet_middle",
                                "plate_1_main", "wine_bottle_1_main")[(i+row["block"]) % 4]
        targets = set(geom["target"])
        masks = []
        for step in robot["steps"]:
            touching = {z for pair in step["pairs"] if targets.intersection(pair) for z in pair}
            mask = sum(bit for bit, key in ((1, "left"), (2, "right")) if touching.intersection(geom[key]))
            assert mask == step["mask"]
            masks.append(mask)
        for ok, run in groupby(robot["requests"], timely):
            if not ok:
                segment = list(run)
                stats["streaks"] += 1
                stats["singletons"] += len(segment) == 1
                stats["censored"] += segment[-1] == robot["requests"][-1]
        stats["assignments"] += 1
        for w, x in enumerate(robot["requests"], 1):
            assert w == x["window"]
            lim = 5*w
            at = lim
            while at and robot["steps"][at-1]["end"] > x["capture"]:
                at -= 1
            assert at >= 3
            contact = all(masks[at-3:at])
            bilateral = masks[at-3:at] == [3, 3, 3]
            previous = None if w == 1 else robot["requests"][w-2]
            usable = not previous or timely(previous)
            if previous:
                assert usable == previous["installed"]
            switches = []
            if usable:
                old = previous["actions"] if previous else row["initial"][i]
                commands = [robot["steps"][lim-1]["command"]] + old[5:10]
                switches = [j for j, (a, b) in enumerate(zip(commands, commands[1:]))
                            if (a[6] > 0) != (b[6] > 0)]
            facts[str(i), w] = usable, contact, switches, bilateral, at != lim
            stats.update(issued=1, loss=not timely(x), denied=x["actions"] is None,
                         sustained=contact, bilateral=bilateral, transition=bool(switches),
                         sustained_loss=contact and not timely(x), no_buffer=not usable,
                         transition_loss=bool(switches) and not timely(x), stale_capture=at != lim)
        for ok, run in groupby(robot["requests"], timely):
            flags = [facts[str(i), v["window"]][1] for v in run]
            if not ok and len(flags)>1:
                stats.update(consecutive=1, contact_onset=int(flags[0]),
                             contact_any=int(any(flags)), contact_throughout=int(all(flags)))
    return facts


def snapshot(d, facts, table, stats, live):
    q = d["pending"]
    now = d["decision"]
    order = sorted(q, key=lambda k: (q[k]["capture"], q[k]["enqueued"], k))
    cost, overhead = table
    slack = [q[k]["capture"] + TTL - now - overhead for k in order]
    _, _, selected, shape = min(schedules(slack, cost))
    denied = [k for j, k in enumerate(order) if j not in selected]
    stats.update(decisions=1, reject_count=len(denied))
    if live:
        assert tuple(order[j] for j in selected) == tuple(k for g in d["batches"] for k in g)
        assert shape == tuple(map(len, d["batches"])) and sorted(denied) == d["denied"]
    if not shape or not denied:
        return []
    n = shape[0]
    finish = now + overhead + cost[n]
    raw = buffered = False
    candidates = []
    for j, b in product(selected[:n], denied):
        a = order[j]
        if finish >= q[b]["capture"] + TTL:
            continue
        raw = True
        stats["raw_pairs"] += 1
        ticks = tuple((finish - q[k]["capture"])//STEP + 1 for k in (a, b))
        info = [facts[k, q[k]["window"]] for k in (a, b)]
        if not all(f[0] for f in info):
            continue
        buffered = True
        reachable = [any(z >= t for z in f[2]) for f, t in zip(info, ticks)]
        flag = [f[1] or r for f, r in zip(info, reachable)]
        stats.update(buffered_pairs=1, buffered_transition_pairs=any(f[2] for f in info),
                     buffered_contact_pairs=any(f[1] for f in info),
                     buffered_bilateral_pairs=any(f[3] for f in info),
                     buffered_reachable_pairs=any(reachable), both_cued_pairs=all(flag),
                     neither_cued_pairs=not any(flag), buffered_stale_pairs=any(f[4] for f in info))
        if sum(flag) == 1:
            side = "A" if flag[0] else "B"
            stats.update(single_cue_pairs=1, equal_tick_single_cue=ticks[0] == ticks[1])
            stats["cue_"+side+"_pairs"] += 1
            candidates.append((a, b, n, side, ticks))
    stats.update(decisions_with_swaps=raw, decisions_with_buffers=buffered,
                 eligible_decisions=bool(candidates), redirect_decisions=any(c[3]=="B" for c in candidates))
    return candidates


def trial(name, tables, totals, samples):
    path = B1 / (name+".json")
    row = read(path)
    roster = read(B1 / f'clients_{row["block"]}.json')
    facts = prefixes(row, roster, totals["exposure"])
    stop = min(r["steps"][-1]["end"] if r["terminal"] else
               max(r["steps"][-1]["end"], r["steps"][-1]["tick"]+STEP) for r in row["robots"])
    first = {}
    chosen = None
    for index, d in enumerate(row["ledger"]):
        assert d["kind"] == "decision"
        if d["batches"]:
            n = len(d["batches"][0])
            cost, overhead = tables["frozen"]
            totals["exposure"].update(dispatches=1, exceeded=last_receipt(row,d)-d["decision"] > cost[n]+overhead)
        if d["decision"] >= stop:
            snapshot(d, facts, tables["frozen"], totals["after_exit"], True)
            continue
        options = {}
        for key, table in tables.items():
            opts = options[key] = snapshot(d, facts, table, totals[key], key=="frozen")
            if opts:
                first.setdefault(key, (index, opts[0]))
        if chosen or not options["frozen"]:
            continue
        a, b, n, cue, ticks = options["frozen"][0]
        q = d["pending"]
        size = len(q)
        assert size == n+1 and len(d["batches"]) == 1
        limit = min(h["capture"] for h in q.values()) + TTL - d["decision"]
        actual = row["robots"][int(a)]["requests"][q[a]["window"]-1]
        assert timely(actual)
        other = [s for s in samples if s[2]==size and s[0]!=row["block"]]
        same = [s for s in other if s[1]==f'{len(row["robots"])}_{row["phase"]}']
        def fit_count(rows):
            return [sum(sum(s[3:]) < limit for s in rows), len(rows)]
        chosen = dict(name=name, index=index, grant=a, swap_in=b, size=n, cue=cue, ticks=list(ticks),
                      block=row["block"], sha256=digest(path), measured_tick=(actual["ready"]-actual["capture"])//STEP+1,
                      tasks=[roster[int(k)]["name"] for k in (a,b)],
                      supported={key: any(c[:4]==(a,b,n,cue) for c in opts) for key,opts in options.items()},
                      larger_limit_ms=limit/1e6, crossfit_larger_ms=(tables["crossfit"][0][size]+tables["crossfit"][1])/1e6,
                      larger_fit_other_blocks=fit_count(other), matched_load_phase_fit=fit_count(same))
    for key, (idx, c) in first.items():
        totals[key].update(trials_with_choice=1, first_redirect=c[3]=="B",
                           same_first=first.get("frozen")== (idx,c))
    return chosen


def fleet():
    manifest = read(B1 / "manifest.json")
    for filename, expected in manifest["inputs"].items():
        assert digest(HERE / filename) == expected
    past, losses = observations(B0)
    fresh, _ = observations(B1)
    assert len(past) == 906
    modes = {cell: min(("fixed","calendar"), key=lambda m: losses[cell,m])
             for cell, _ in losses}
    assert modes == manifest["modes"]
    frozen = budget(past)
    logged = manifest["profile"]
    assert frozen == ([0] + [logged["profile_ns"][str(i)] for i in range(1,7)],
                      logged["planning_ns"] + logged["return_ns"])
    totals = defaultdict(Counter)
    selected = []
    for n, phase, block in product(range(4,7), ("sync", "spread", "groups"), range(3)):
        if phase=="sync" and n!=4+block:
            continue
        name = f"b{block}_n{n}_{phase}_" + modes[f"{n}_{phase}"]
        tables = dict(frozen=frozen,
                      crossfit=budget([s for s in fresh if s[0]!=block], missing=frozen),
                      b1_pooled=budget(fresh),
                      b0_block0=budget([s for s in past if s[0]==0]),
                      b0_block1=budget([s for s in past if s[0]==1]))
        case = trial(name, tables, totals, fresh)
        if case:
            selected.append(case)
    screen = read(HERE / "screen.json")
    for our, their in (("frozen","pre_exit"), ("after_exit","post_exit"), ("exposure","exposure")):
        for k, x in totals[our].items():
            if k in screen[their]:
                assert x == screen[their][k], (our, k, x)
    assert len(selected)==len(screen["pilot"])+len(screen["unscored"])
    for case, reference in zip(selected, screen["pilot"]+screen["unscored"]):
        assert all(case[k]==reference[k] for k in case if k in reference)
        for block in ("0","1"):
            assert case["supported"]["b0_block"+block] == reference["same_pair_size_cue"][block]
    profile_stats = {}
    for block in (0, 1, 2, None):
        fitting = [s for s in fresh if s[0] != block]
        cost, overhead = budget(fitting, missing=frozen)
        profile_stats["all" if block is None else "held_out_"+str(block)] = dict(
            fitting_sizes=Counter(s[2] for s in fitting), service_ns=cost[1:], overhead_ns=overhead)
    return dict(counts=totals, cases=selected, timing=profile_stats)


def audit_draw(case, row, draw, seen, audit, mismatches, diagnostic=False):
    """Identify arms from delivery times and score the native terminal flags."""
    event = row["ledger"][case["index"]]
    group = event["batches"][0]
    slot = group.index(case["grant"])
    baseline, alternate = draw["services"]
    expected = group.copy()
    expected[slot] = case["swap_in"]
    assert baseline["members"] == group and alternate["members"] == expected
    for j, k in enumerate(group):
        if j != slot:
            header = event["pending"][k]
            req = row["robots"][int(k)]["requests"][header["window"]-1]
            for service in (baseline, alternate):
                assert service["keys"][j] == req["key"]
                assert service["actions"][j] == req["actions"]
    flags = []
    for i, k in enumerate((case["grant"], case["swap_in"])):
        header = event["pending"][k]
        client = row["robots"][int(k)]
        first = header["window"]
        prev = row["initial"][int(k)] if first==1 else client["requests"][first-2]["actions"]
        limit = 280 if "milk" in case["tasks"][i] else 300
        paths = []
        keys = {}
        for deny, history in enumerate(draw["histories"][3*i:3*i+3]):
            assert history[0]["observation"] == header["observation"]
            assert history[0]["key"] == draw["services"][i]["keys"][slot]
            if not deny:
                assert history[0]["actions"] == draw["services"][i]["actions"][slot]
            path = []
            old = prev
            for offset, capture in enumerate(history):
                assert capture["w"] == first + offset
                assert keys.setdefault(offset,capture["key"]) == capture["key"]
                tick = None if offset < deny else 3 if offset else case["ticks"][i]
                new = capture["actions"]
                assert tick == capture["tick"] and (new is None) == (tick is None)
                assert 1 <= len(capture["steps"]) <= 5
                for j, step in enumerate(capture["steps"]):
                    assert not path or not path[-1]["done"]
                    assert step["t"] == 5*(first+offset)+j+1 == 5*first+len(path)+1
                    if new and j >= tick:
                        action = new[j]
                    elif old:
                        action = old[5+j]
                    else:
                        action = [0]*6 + [path[-1]["command"][-1]]
                    assert step["command"] == action
                    path.append(step)
                old = new
            assert path[-1]["t"] <= limit and (path[-1]["done"] or path[-1]["t"] == limit)
            # Compare all subsequent captures with the original wall-clock client
            # while executed commands agree, including masked observations.
            for offset, (x, y) in enumerate(zip(path, client["steps"][5*first:])):
                if offset and offset % 5 == 0:
                    followup = client["requests"][first+offset//5-1]["observation"]
                    audit["live_followups_checked"] += 1
                    if followup != history[offset//5]["observation"]:
                        audit["live_followups_mismatched"] += 1
                        if not diagnostic:
                            assert draw["index"] == 0 and i == 1 and deny and offset == 5
                if x["command"] != y["command"]:
                    break
                assert x["state"] == y["state"] and x["done"] == y["done"]
            flags.append(int(path[-1]["done"]))
            audit.update(branches=1, steps=len(path), completed=int(path[-1]["done"]))
            paths.append(path)
        assert len(set(keys.values())) == len(keys) and not seen.intersection(keys.values())
        seen.update(keys.values())
        for p, q in combinations(range(3), 2):
            shared = 0
            for index, (x, y) in enumerate(zip(paths[p], paths[q])):
                if x["command"] != y["command"]:
                    assert index >= (case["ticks"][i] if p==0 else 8)
                    audit[f"changed_{p}_{q}"] += 1
                    break
                assert x["state"] == y["state"] and x["done"] == y["done"]
                shared += 1
            left, right = (draw["histories"][3*i+arm] for arm in (p,q))
            for w, (x,y) in enumerate(zip(left,right)):
                if 5*w > shared:
                    break
                audit["predifference_observation_checks"] += 1
                if x["observation"] != y["observation"]:
                    mismatches.append(dict(case=draw["index"], draw=draw["draw"], side="AB"[i],
                                           denials=[p,q], offset=w, shared_commands=shared,
                                           ticks=[x["tick"], y["tick"]],
                                           observations=[x["observation"], y["observation"]]))
                elif x["actions"] is not None and y["actions"] is not None:
                    assert x["actions"] == y["actions"]
    assert flags == draw["outcomes"] and len(flags)==6
    return flags


def treatment(cases, observations, denial):
    results = []
    for case, labels in zip(cases, observations):
        baseline = [d[0] + d[3+denial] for d in labels]
        alt = [d[denial] + d[3] for d in labels]
        gains = [y-x for x,y in zip(baseline, alt)]
        effects = [sum(d[k] - d[k+denial] for d in labels) for k in (0,3)]
        assert sum(gains) == effects[1] - effects[0]
        results.append(dict(name=case["name"], baseline=sum(baseline), alternative=sum(alt),
                            gains=gains, effects=effects))
    totals = Counter()
    blocks = set()
    for case, raw in zip(cases, results):
        gains = raw["gains"]
        left, right = sum(gains[:2]), sum(gains[2:])
        totals.update(deadline=raw["baseline"], swap=raw["alternative"],
                      swap_wins=sum(x>0 for x in gains), swap_losses=sum(x<0 for x in gains),
                      ties=gains.count(0), half_gain=(left if right>0 else 0)+(right if left>0 else 0))
        task_values = []
        for task in case["tasks"]:
            values = [v for src, other in zip(cases, results) if src["block"] != case["block"]
                      for name, v in zip(src["tasks"],other["effects"]) if name==task]
            task_values.append(Fraction(sum(values),len(values)) if values else None)
        rules = dict(cue=case["cue"]=="B", earlier_tick=case["ticks"][1] < case["ticks"][0],
                     lower_id=int(case["swap_in"]) < int(case["grant"]),
                     task_only=None not in task_values and task_values[1] > task_values[0])
        raw["switch"] = rules
        for rule, redirect in rules.items():
            totals[rule+"_gain"] += sum(gains)*redirect
        if rules["cue"]:
            totals.update(cue_wins=sum(x>0 for x in gains), cue_losses=sum(x<0 for x in gains),
                          cue_ties=gains.count(0), equal_ticks_gain=sum(gains)*(case["ticks"][0]==case["ticks"][1]))
            if min(left, right)>0:
                blocks.add(case["block"])
    totals["cue"] = totals["deadline"] + totals["cue_gain"]
    return dict(draw_totals=totals, cases=results, repeated_blocks=sorted(blocks),
                cohort_gain=totals["cue_gain"]/4/105)


def outcomes(root, cases):
    manifest = read(root/"manifest.json")
    assert manifest["screen_sha256"] == digest(HERE/"screen.json")
    assert len(cases) == len(manifest["records"]) <= 8 and manifest["draws"]==4
    seen, audit, labels, mismatches = set(), Counter(), [], []
    for i, case in enumerate(cases):
        row = read(B1/(case["name"]+".json"))
        details = read(root/f"case_{i}.json")
        assert details["record"] == manifest["records"][i]
        assert [x["task"] for x in details["clients"]] == case["tasks"]
        b = int(case["swap_in"])
        stream = row["robots"][b]["requests"]
        w = details["clients"][1]["w"]
        assert stream[w-1]["actions"] is None
        if len(stream) > w and timely(stream[w]):
            audit["live_B_next_timely"] += 1
            audit["live_B_next_tick5"] += stream[w]["ready"]-stream[w]["capture"] >= 4*STEP
        results = []
        for j in range(4):
            with gzip.open(root/f"case_{i}_draw_{j}.json.gz") as stream:
                draw = json.load(stream)
            assert (draw["index"], draw["draw"]) == (i, j)
            results.append(audit_draw(case, row, draw, seen, audit, mismatches))
        labels.append(results)
    # Retain the original exception. Any new discrepancy or altered record fails.
    assert mismatches == [dict(case=0, draw=0, side="B", denials=[1,2], offset=1,
                               shared_commands=8, ticks=[3,None], observations=[
        "2c365335fb788962e808c023ec15ad5bd79886ecda360cc63cd18ccf9961745b",
        "a3352562b11b94fdd8e2b4bace47a2cc503b6f90842ec03a773bd43f6607e8b5"])]
    return dict(audit=audit, observation_discrepancies=mismatches,
                primary=treatment(cases, labels, 1), stress=treatment(cases, labels, 2),
                omitted_flagged_case_draw_gain=[treatment(cases[1:], labels[1:], d)["draw_totals"]["cue_gain"]
                                                for d in (1,2)])


def probe(cases, root, planning):
    """Compare each member's own available time including planning."""
    results = []
    for i, c in enumerate(cases):
        sample = read(root / f"probe_{i}.json")
        assert sample["source"] == c["name"]
        row = read(B1 / (c["name"]+".json"))
        d = row["ledger"][c["index"]]
        q = d["pending"]
        original = d["batches"][0]
        assert len(sample["background"]) == len(row["robots"])
        groups = dict(original=original, joint=original+[c["swap_in"]])
        assert set(groups["joint"]) == set(q)
        limits = {k: x["capture"]+TTL-d["decision"] for k,x in q.items()}
        out = sample["outputs"]
        for j,k in enumerate(original):
            req = row["robots"][int(k)]["requests"][q[k]["window"]-1]
            assert req["actions"] == out["original"][j]
        changes = [abs(a-b) for g,h in zip(out["original"],out["joint"])
                   for x,y in zip(g,h) for a,b in zip(x,y)]
        slack = defaultdict(list)
        assert len(sample["samples"]) == 24
        last = sample["start"] + 5*STEP
        for j,s in enumerate(sample["samples"]):
            mode = ("original","joint")[(j//2+j)%2]
            assert s["mode"] == mode and s["rep"] == j//2
            assert s["members"] == groups[mode] and set(s["receipts"]) == set(groups[mode])
            assert last <= s["start"] <= s["service"]["start_ns"] <= s["service"]["finish_ns"]
            margins = []
            for k,y in zip(groups[mode], out[mode], strict=True):
                r = s["receipts"][k]
                assert r["at"] >= s["service"]["finish_ns"]
                blob = b"float64(10, 7)" + b"".join(pack("<7d", *x) for x in y)
                assert sha256(blob).hexdigest() == r["sha256"]
                margins.append(limits[k] - planning - (r["at"] - s["start"]))
            last = max(x["at"] for x in s["receipts"].values())
            slack[mode].append(min(margins))
        results.append(dict(case=i+1, changed_components=sum(x>0 for x in changes),
                            max_abs_change=max(changes),
                            overruns=sum(r["overruns"] for r in sample["background"]),
                            ticks=sum(r["ticks"] for r in sample["background"]),
                            **{key:dict(passes=sum(x>0 for x in vals), minimum_ns=min(vals),
                                        maximum_ns=max(vals)) for key,vals in slack.items()}))
    return results


def challenge(cases):
    root = RUNS / "b1_challenge_001"
    meta = read(root/"manifest.json")
    for f, h in meta["input_hashes"].items():
        assert digest(HERE/f)==h
    assert meta["settings"]==read(B1/"manifest.json")["settings"]
    tables = dict(original=budget(observations(B0)[0]), updated=budget(observations(B1)[0]))
    for version, (cost, overhead) in tables.items():
        logged = meta["profiles"][version]
        assert logged["planning_ns"]+logged["return_ns"] == overhead
        assert [logged["profile_ns"][str(i)] for i in range(1,7)] == cost[1:]
    assert meta["probe_planning_ns"] == 500_000 and meta["windows"] == 48
    totals, cells = defaultdict(Counter), {}
    for block, phase in product((3,4,5), ("spread","groups")):
        roster = read(root/f"clients_{block}.json")
        name = f"b{block}_n6_{phase}"
        rows = {v:read(root/f"{name}_{v}.json") for v in tables}
        original_first = (block + int(phase=="groups")) % 2 == 0
        before, after = (("original","updated") if original_first else ("updated","original"))
        assert rows[before]["base"] < rows[after]["base"]
        assert rows[before]["initial"]==rows[after]["initial"]
        cells[name] = {}
        offsets = [i*TTL//6 for i in range(6)] if phase=="spread" else [0]*3+[STEP]*3
        for version, row in rows.items():
            assert row["version"] == version and row["order"] == int(version==after)
            assert row["phase"] == phase and row["block"]==block and row["mode"]=="fixed"
            assert row["offsets"] == offsets and len(row["robots"])==6
            stats = Counter(slots=6*48)
            facts = prefixes(row, roster, stats)
            stats.update(late=stats["loss"]-stats["denied"], unissued=6*48-stats["issued"])
            stats["lost_immediately_after_loss"] = stats["loss"] - stats["streaks"]
            for r in row["robots"]:
                assert len(r["requests"])<=48 and (r["terminal"] or len(r["requests"])==48)
                stats.update(terminals=int(r["terminal"]), steps=len(r["steps"]),
                             overruns=sum(x["end"] > x["tick"]+STEP for x in r["steps"]))
            for r1,r2 in zip(row["robots"], rows["updated" if version=="original" else "original"]["robots"]):
                assert [x["state"] for x in r1["steps"][:5]] == [x["state"] for x in r2["steps"][:5]]
                for a,b in zip(r1["requests"], r2["requests"]):
                    assert a["window"] == b["window"] and a["key"] == b["key"]
                    stats.update(overlap=1, overlap_loss=int(not timely(a)))
            stop = min(r["steps"][-1]["end"] if r["terminal"] else
                       max(r["steps"][-1]["end"], r["steps"][-1]["tick"]+STEP) for r in row["robots"])
            first = None
            cost, overhead = tables[version]
            for d in row["ledger"]:
                assert d["kind"]=="decision"
                if d["batches"]:
                    n = len(d["batches"][0])
                    stats.update(dispatches=1, exceeded=last_receipt(row,d)-d["decision"]>cost[n]+overhead)
                early = d["decision"]<stop
                options = snapshot(d, facts, tables[version], stats if early else Counter(), True)
                if early and options and not first:
                    first = options[0][3]
            stats.update(trials=1, first_redirect=first=="B", qualified=bool(first))
            totals[version].update(stats)
            cells[name][version] = dict(issued=stats["issued"], lost=stats["loss"], late=stats["late"],
                                        lost_after_loss=stats["lost_immediately_after_loss"],
                                        first=first, overlap_loss=stats["overlap_loss"], order=row["order"])
    return dict(cells=cells, totals=totals, probes=probe(cases, root, meta["probe_planning_ns"]))


def replay(case):
    root = RUNS/"b1_replay_001"
    m = read(root/"manifest.json")
    assert m["diagnostic"] == digest(HERE/"REPLAY.md")
    assert m["worker_rotation"] == 2 and m["draws"] == 4
    assert m["screen_sha256"] == digest(HERE/"screen.json")
    assert m["settings"] == read(PAIRS/"manifest.json")["settings"]
    assert m["records"] == [read(PAIRS/"case_0.json")["record"]]
    row = read(B1/(case["name"]+".json"))
    checks, seen, mismatches, labels = Counter(), set(), [], []
    for j in range(4):
        filename = f"case_0_draw_{j}.json.gz"
        prior, new = [json.loads(gzip.decompress((folder/filename).read_bytes()))
                      for folder in (PAIRS, root)]
        assert new["draw"] == j and new["index"] == 0
        labels.append(audit_draw(case, row, new, seen, checks, mismatches, True))
        for x,y in zip(prior["services"], new["services"], strict=True):
            assert x["members"] == y["members"] and x["keys"] == y["keys"]
            checks["identical_proposals"] += x["actions"] == y["actions"]
        for i,(a,b) in enumerate(zip(prior["histories"], new["histories"], strict=True)):
            assert all(x["key"]==y["key"] and x["w"]==y["w"] for x,y in zip(a,b))
            checks["identical_histories"] += a == b
            checks["identical_commands"] += [s["command"] for w in a for s in w["steps"]] == [
                s["command"] for w in b for s in w["steps"]]
            checks["identical_success"] += prior["outcomes"][i] == new["outcomes"][i]
            checks["identical_initial_followup"] += a[1]["observation"] == b[1]["observation"]
            # A double denial masks follow-up one. Compare the first delivered
            # follow-up in each arm, keeping the full peer mix unconditioned.
            w = 2 if i%3==2 else 1
            x,y = a[w],b[w]
            assert x["actions"] and y["actions"]
            matched = x["observation"] == y["observation"] and x["key"] == y["key"]
            checks["changed_first_delivered_followup"] += x["actions"] != y["actions"]
            checks["changed_despite_same_focal_input"] += matched and x["actions"] != y["actions"]
            checks["identical_terminal_step"] += a[-1]["steps"][-1]["t"] == b[-1]["steps"][-1]["t"]
    return dict(audit=checks, persistent_discrepancies=mismatches, terminal_flags=labels)


def followup_batches(earlier, later, counts):
    """Compare entire active sets at matching offsets. Equal active masks
    imply the same padded lanes. Outputs on masked lanes are not logged.
    """
    a, b = earlier["histories"], later["histories"]
    assert len(a)==len(b)==6 and earlier["grant_position"] == later["grant_position"]
    for w in range(1, min(max(map(len,a)), max(map(len,b)))):
        active = [[j for j,h in enumerate(run) if w < len(h)] for run in (a,b)]
        counts["shared_followup_batches"] += 1
        if active[0] != active[1]:
            continue
        slots = active[0]
        # The histories have been reordered by denial duration. The two runs
        # use the same permutation, and all padded lanes use the same A input.
        if any(a[j][w]["observation"] != b[j][w]["observation"] for j in slots):
            continue
        counts["matched_active_batch_inputs"] += 1
        changed = any(a[j][w]["actions"] != b[j][w]["actions"] for j in slots)
        counts["matched_batch_any_recorded_chunk_changed"] += changed


def compare_branch(a, b, counts):
    """Compare a single branch in two runs, without treating it as a new draw."""
    counts["branches"] += 1
    counts["identical_histories"] += a == b
    x, y = [[s for w in h for s in w["steps"]] for h in (a,b)]
    matched = 0
    for s,t in zip(x,y):
        if s["command"] != t["command"]:
            break
        assert s["state"] == t["state"] and s["done"] == t["done"]
        matched += 1
    counts["identical_commands"] += len(x) == len(y) == matched
    counts["identical_terminal_step"] += x[-1]["t"] == y[-1]["t"]
    counts["identical_success"] += x[-1]["done"] == y[-1]["done"]
    different_chunk = False
    for w,(s,t) in enumerate(zip(a,b)):
        assert (s["key"],s["w"],s["tick"]) == (t["key"],t["w"],t["tick"])
        same_input = s["observation"] == t["observation"]
        if 5*w <= matched:
            counts["same_prefix_captures"] += 1
            counts["same_prefix_observation_change"] += not same_input
        if s["actions"] != t["actions"] and not different_chunk:
            counts["first_chunk_change"] += 1
            counts["first_chunk_change_same_focal_input"] += same_input
            different_chunk = True
    return matched


def repeat(cases, root):
    """Run REPEAT.md directly on both original and fresh-process logs."""
    old, new = (read(f/"manifest.json") for f in (PAIRS, root))
    for k in old:
        if k in ("sha256", "b0_sources", "b1_sources"):
            assert all(new[k][path]==h for path,h in old[k].items())
        else:
            assert old[k]==new[k]
    assert old["records"] == read(HERE/"screen.json")["pilot"]
    assert old["draws"]==4 and len(old["records"])==len(cases)
    for folder in (PAIRS,root):
        assert len(list(folder.glob("case_*_draw_*.json.gz"))) == len(cases)*4
    cross, within, seen, discrepancies = Counter(), Counter(), set(), []
    labels, changes, per_case = [], [], []
    for i,case in enumerate(cases):
        old_case, new_case = (read(f/f"case_{i}.json") for f in (PAIRS,root))
        assert old_case == new_case and new_case["record"] == old["records"][i]
        row = read(B1 / (case["name"]+".json"))
        sub = Counter()
        fresh = []
        for j in range(4):
            filename = f"case_{i}_draw_{j}.json.gz"
            a,b = [json.loads(gzip.decompress((f/filename).read_bytes())) for f in (PAIRS,root)]
            assert (i,j,j%3) == (a["index"],a["draw"],a["grant_position"])
            assert (i,j,j%3) == (b["index"],b["draw"],b["grant_position"])
            fresh.append(audit_draw(case, row, b, seen, within, discrepancies, True))
            for x,y in zip(a["services"],b["services"],strict=True):
                assert x["members"] == y["members"] and x["keys"] == y["keys"]
                sub["proposals"] += 1
                sub["identical_proposals"] += x["actions"] == y["actions"]
            followup_batches(a,b,sub)
            for k,(x,y) in enumerate(zip(a["histories"],b["histories"],strict=True)):
                common = compare_branch(x,y,sub)
                if a["outcomes"][k] != b["outcomes"][k]:
                    changes.append(dict(case=i+1,draw=j+1,side="AB"[k//3],denials=k%3,
                                        old=a["outcomes"][k],new=b["outcomes"][k],
                                        shared_commands=common))
            for d,kind in ((1,"primary"),(2,"stress")):
                original, updated = [r["outcomes"] for r in (a,b)]
                def swap(z):
                    return z[d]+z[3]-z[0]-z[3+d]
                changed = swap(original) != swap(updated)
                sub[kind+"_swap_contrast_changes"] += changed
                sub[kind+"_cue_contrast_changes"] += changed and case["cue"]=="B"
        labels.append(fresh)
        per_case.append(sub)
        cross.update(sub)
    return dict(within=within, observation_discrepancies=discrepancies,
                across=cross, changed_success=changes, by_case=per_case,
                primary=treatment(cases, labels, 1), stress=treatment(cases, labels, 2))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    cli = argparse.ArgumentParser()
    cli.add_argument("--pairs", nargs="?", const=PAIRS, type=Path)
    cli.add_argument("--challenge", action="store_true")
    cli.add_argument("--replay", action="store_true")
    cli.add_argument("--repeat", action="store_true")
    args = cli.parse_args()
    result = fleet()
    if args.pairs:
        result["paired"] = outcomes(args.pairs, result["cases"])
    if args.challenge:
        result["challenge"] = challenge(result["cases"])
    if args.replay:
        result["replay"] = replay(result["cases"][0])
    if args.repeat:
        if "paired" not in result:
            result["paired"] = outcomes(PAIRS, result["cases"])
        assert not args.pairs or args.pairs.resolve()==PAIRS
        result["repeat"] = repeat(result["cases"], RUNS/"b1_pairs_002")
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
