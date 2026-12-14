"""Independent offline B2 review. No study modules or study reports required."""
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
from itertools import combinations, groupby, product
from pathlib import Path
import argparse
import json
import gzip
from statistics import median
from zipfile import ZipFile

import numpy as np

HERE = Path(__file__).resolve().parent
RUNS = HERE.parents[1] / "runs"
FLEET = RUNS / "b2_fleet_001"
TICK = 50_000_000
TTL = 5*TICK


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def timely(r):
    return r["actions"] is not None and r["ready"] < r["capture"] + TTL


def tables():
    """Check stated timing assumptions against original recorded dispatches."""
    meta = read(FLEET/"manifest.json")
    for name, value in meta["input_hashes"].items():
        folder = HERE if name != "refit.json" else HERE.parent/"b1"
        assert digest(folder/name) == value
    data = read(HERE/"profiles.json")["profiles"]
    result = {}
    for name, table in data.items():
        if name in ("original","updated"):
            assert meta["profiles"][name] == table
        values = [0] + [table["profile_ns"][str(n)] for n in range(1,7)]
        assert sorted(values) == values
        result[name] = values, table["planning_ns"], table["return_ns"]
    for era, name in (("b0","original"), ("b1","updated")):
        samples = defaultdict(list)
        for f in sorted((RUNS/(era+"_fleet_001")).glob("b*_n*.json")):
            for d in read(f)["ledger"]:
                if d.get("batches"):
                    s = d["service"]
                    samples[len(d["batches"][0])].append(s["finish_ns"] - s["start_ns"])
        for width in range(1,7):
            durations = sorted(samples[width])
            assert durations[(95*len(durations)-1)//100] == result[name][0][width]
            if era=="b1":
                assert durations[(5*len(durations)-1)//100] == result["fast"][0][width]
                assert durations[0] == result["minimum"][0][width]
    assert result["minimum"][1:]==result["fast"][1:]==(0,0)
    # Exploratory check in CHALLENGE.md. B1 nearest-rank median service.
    med = [0]+[sorted(rows)[(len(rows)-1)//2] for _,rows in sorted(samples.items())]
    result["median"] = med, *result["original"][1:]
    return result


def best_sets(d, table):
    """For each visible subset, compute its least service work by trying every
    last batch. An earlier feasible finish always dominates when all jobs are
    already visible. Ignore service tie-breaks when testing recipient choice.
    """
    cost, plan, tail = table
    keys = tuple(d["pending"])
    room = {k: d["pending"][k]["capture"] + TTL - d["decision"] - plan - tail for k in keys}
    feasible = {frozenset():0}
    for n in range(1,len(keys)+1):
        for members in combinations(keys,n):
            s = frozenset(members)
            for size in range(1,n+1):
                for last in combinations(members,size):
                    prior = feasible.get(s.difference(last))
                    if prior is None:
                        continue
                    span = prior + cost[size]
                    if span < min(room[k] for k in last):
                        feasible[s] = min(span, feasible.get(s,span))
    k = max(map(len,feasible))
    return {s:w for s,w in feasible.items() if len(s)==k}, {j for j,v in room.items() if v>cost[1]}


def check_decision(d, profiles, version, facts, stats, details, index):
    q, actual, denied = d["pending"], d["batches"], d["denied"]
    cost, planning, tail = profiles[version]
    admitted = frozenset(k for g in actual for k in g)
    assert set(denied) == set(q)-admitted
    assert len(admitted)==sum(map(len,actual))
    best, reachable = best_sets(d,profiles[version])
    assert admitted in best and best[admitted] == min(best.values()) == sum(cost[len(g)] for g in actual)
    t = d["decision"] + planning + tail
    for g in actual:
        t += cost[len(g)]
        assert all(t < q[k]["capture"]+TTL for k in g)
    order = sorted(denied, key=lambda k:(q[k]["capture"],q[k]["enqueued"],k))
    edges = [(a,b) for a in (actual[0] if actual else []) for b in order
             if d["decision"]+planning+tail+cost[len(actual[0])] < q[b]["capture"]+TTL]
    stats.update(decisions=1, denials=len(denied), denied_decisions=bool(denied),
                 serving_slot_pairs=len(edges), serving_slot_decisions=bool(edges),
                 serving_impossible=len(set(q)-reachable), serving_choice=len(best)>1)
    row = dict(index=index, denied=denied, serving_pairs=edges, baseline=actual)
    for name in ("fast","minimum"):
        sets, possible = best_sets(d,profiles[name])
        n = len(next(iter(sets)))
        excluded = set(q)-possible
        shortage = len(possible)-n
        swaps = [(a,b) for a,b in product(actual[0] if actual else [], order) if any(
            a in s and b not in s and s.difference([a]).union([b]) in sets for s in sets)]
        supported = [pair for pair in swaps if pair in edges]
        costs,p,t = profiles[name]
        fits = [(a,b) for a,b in swaps if d["decision"]+p+t+costs[len(actual[0])]<q[b]["capture"]+TTL]
        stats.update({name+"_"+key: value for key, value in dict(
            individual_impossible=len(excluded), capacity_shortfall=shortage>0,
            choice=len(sets)>1, all_fit=n==len(q), supported_choices=bool(supported),
            exchanged_sets=len(swaps), exchanged_first_batch=len(fits),
            supported_pairs=len(supported), denials_fit_all=len(denied)*(n==len(q)),
            denied_impossible=len(set(denied)&excluded),
            shortfall_without_supported=bool(shortage and not supported),
            denied_decisions_fit_all=bool(denied and n==len(q))).items()})
        if shortage or excluded:
            row[name] = dict(impossible=sorted(excluded), supported=supported,
                             exchanges=swaps, first_batch_fit=fits,
                             optimal_sets=sorted(sorted(s) for s in sets))
    if "fast" in row or "minimum" in row:
        row["pending"] = {k: dict(window=x["window"], remaining_ns=x["capture"]+TTL-d["decision"],
                                  **facts[k,x["window"]]) for k,x in q.items()}
        details.append(row)


def global_check(jobs, table):
    """Find a latest-start witness backwards from each suffix. Releases and
    deadlines agree in order on these traces. Swapping an inverted pair
    preserves both availability and deadline feasibility, so a solution can
    always use contiguous batches in release order. Integer strict deadlines.
    """
    items = sorted(jobs)
    assert all(x[1] <= y[1] for x,y in zip(items,items[1:]))
    cost, plan, tail = table
    latest = {len(items):10**30}
    nxt = {}
    for start in reversed(range(len(items))):
        for end in range(start+1,min(start+6,len(items))+1):
            if end not in latest:
                continue
            limit = min(items[start][1]-1-tail, latest[end])-plan-cost[end-start]
            if items[end-1][0] <= limit and limit > latest.get(start,-1):
                latest[start] = limit
                nxt[start] = end
    if 0 not in latest:
        return dict(feasible=False, requests=len(items))
    start, previous = 0, 0
    margins, sizes = [], []
    while start < len(items):
        end = nxt[start]
        begin = max(previous,items[end-1][0])
        finish = begin+plan+cost[end-start]
        assert all(r<=begin and finish+tail<d for r,d in items[start:end])
        margins.append(items[start][1]-finish-tail)
        sizes.append(end-start)
        previous, start = finish, end
    return dict(feasible=True, requests=len(items), min_slack_ns=min(margins), widths=sizes)


def contacts(robot, geom):
    masks = []
    for step in robot["steps"]:
        ids = {x for pair in step["pairs"] if set(pair).intersection(geom["target"]) for x in pair}
        value = int(bool(ids.intersection(geom["left"])))+2*int(bool(ids.intersection(geom["right"])))
        assert value==step["mask"]
        masks.append(value)
    return masks


def assess(row, roster, profiles):
    robots = row["robots"]
    assert len(robots)==6 and row["mode"]=="fixed"
    first_exit = min(r["steps"][-1]["end"] if r["terminal"] else
                     max(r["steps"][-1]["end"],r["steps"][-1]["tick"]+TICK) for r in robots)
    totals = Counter(trials=1, assigned=6, slots=288)
    runs, facts, jobs = [], {}, {}
    for i,r in enumerate(robots):
        masks = contacts(r,roster[i]["geometry"])
        req = r["requests"]
        assert r["robot"]==i and len(req)<=48 and (r["terminal"] or len(req)==48)
        totals.update(terminals=int(r["terminal"]), steps=len(masks),
                      overruns=sum(s["end"]>s["tick"]+TICK for s in r["steps"]))
        for w,x in enumerate(req,1):
            assert x["window"]==w and x["capture"] == row["base"]+row["offsets"][i]+w*TTL
            prev = req[w-2] if w>1 else None
            if prev:
                assert prev["installed"]==timely(prev)
            m = sum(s["end"]<=x["capture"] for s in r["steps"][:w*5])
            assert m>=3
            facts[str(i),w] = dict(contact=all(masks[m-3:m]), buffer=not prev or timely(prev),
                                   prior_loss=bool(prev and not timely(prev)))
            totals.update(issued=1, denied=x["actions"] is None,
                          late=x["actions"] is not None and not timely(x),
                          loss=not timely(x), unavailable_samples=m<5*w,
                          pre_capture=x["capture"]<first_exit,
                          pre_capture_loss=x["capture"]<first_exit and not timely(x))
        for ok, part in groupby(req, timely):
            if ok:
                continue
            seq = list(part)
            flags = [facts[str(i),x["window"]]["contact"] for x in seq]
            censor = seq[-1]["window"]==len(req)
            totals.update(loss_runs=1, censored=censor, onset_contact=flags[0])
            if len(seq)>1:
                runs.append(dict(robot=i, start=seq[0]["window"], contacts=flags, censored=censor))
                totals.update(repeated=1, repeated_contact_onset=flags[0], repeated_any_contact=any(flags),
                              repeated_later_contact_only=any(flags) and not flags[0], repeated_censored=censor)
    totals["unissued"] = totals["slots"]-totals["issued"]
    buckets, outliers = [Counter(),Counter()], [[],[]]
    for j,d in enumerate(row["ledger"]):
        assert d["kind"]=="decision"
        post = int(d["decision"]>=first_exit)
        for k,x in d["pending"].items():
            req = robots[int(k)]["requests"][x["window"]-1]
            assert all(req[key]==x[key] for key in ("key","capture","observation"))
            release = x["enqueued"]
            assert release <= d["decision"]
            job = release,x["capture"]+TTL
            assert jobs.setdefault((k,x["window"]),job)==job
        check_decision(d,profiles,row["version"],facts,buckets[post],outliers[post],j)
        if d["batches"]:
            g = d["batches"][0]
            cost,p,t = profiles[row["version"]]
            finish = max(robots[int(k)]["requests"][d["pending"][k]["window"]-1]["ready"] for k in g)
            totals.update(dispatches=1, over_budget=finish > d["decision"]+cost[len(g)]+p+t)
    assert len(jobs)==totals["issued"] and sum(x["denials"] for x in buckets)==totals["denied"]
    witness = {}
    for tag,stream in (("pre", [x for x in jobs.values() if x[1]-TTL<first_exit]), ("full",list(jobs.values()))):
        witness[tag] = {k:global_check(stream,p) for k,p in profiles.items()}
    return dict(timing=totals, consecutive=runs, pre=buckets[0], after=buckets[1],
                pre_exceptions=outliers[0], after_exceptions=outliers[1], global_schedules=witness,
                first_exit_relative_ns=first_exit-row["base"])


def fleet():
    profiles = tables()
    trials = {}
    pooled = {v:dict(timing=Counter(),pre=Counter(),after=Counter(),matched=Counter())
              for v in ("original","updated")}
    for b,phase in product(range(6,9), ("spread","groups")):
        roster = read(FLEET/f"clients_{b}.json")
        for i,c in enumerate(roster):
            assert c["start"]==10+2*b+i//4 and (c["suite"],c["task_id"]) == (
                ("libero_object",7), ("libero_goal",0), ("libero_goal",5), ("libero_goal",9))[(i+b)%4]
        name = f"b{b}_n6_{phase}"
        rows = {v:read(FLEET/(name+"_"+v+".json")) for v in pooled}
        first = "original" if (b+int(phase=="groups"))%2==0 else "updated"
        assert min(rows,key=lambda v:rows[v]["base"])==first
        assert rows["original"]["initial"]==rows["updated"]["initial"]
        pair = trials[name] = {}
        for v,row in rows.items():
            assert (row["block"],row["phase"],row["version"],row["order"]) == (b,phase,v,int(v!=first))
            expected = [i*TTL//6 for i in range(6)] if phase=="spread" else [0]*3+[TICK]*3
            assert row["offsets"]==expected
            stats = pair[v] = assess(row,roster,profiles)
            for k in ("timing","pre","after"):
                pooled[v][k].update(stats[k])
        limit = min(s["first_exit_relative_ns"] for s in pair.values())
        for v,row in rows.items():
            comp = pair[v]["matched"] = Counter()
            other = rows["updated" if v=="original" else "original"]
            for left,right in zip(row["robots"],other["robots"],strict=True):
                assert [x["state"] for x in left["steps"][:5]]==[x["state"] for x in right["steps"][:5]]
                for a,c in zip(left["requests"],right["requests"]):
                    assert a["window"]==c["window"] and a["key"]==c["key"]
                    comp.update(both=1, both_loss=not timely(a))
                    if a["capture"]+TTL-row["base"] <= limit:
                        comp.update(whole=1, whole_loss=not timely(a))
            pooled[v]["matched"].update(comp)
    def rate(v,metric):
        stats = pooled[v]["timing"]
        return Fraction(stats[metric],stats["issued"])
    criteria = dict(loss_improves=rate("updated","loss")<rate("original","loss"),
                    late_within_limit=rate("updated","late")<=Fraction(1,100),
                    repeated_no_increase=rate("updated","repeated")<=rate("original","repeated"))
    upper = sorted({name[:2] for name,rows in trials.items()
                    if rows["updated"]["pre"]["fast_supported_choices"] and
                    not rows["updated"]["global_schedules"]["pre"]["fast"]["feasible"]})
    return dict(pooled=pooled, trials=trials, criteria=criteria, prefer_updated=all(criteria.values()),
                updated_blocks_before_minimum_and_probe_checks=upper)


def observe(folder):
    meta = read(folder/"manifest.json")
    source = RUNS/"b1_fleet_001"
    for name,expected in meta["inputs"].items():
        assert digest(source/name)==expected
    original = read(source/"b1_n5_spread_calendar.json")["robots"][2]
    assert [r["observation"] for r in original["requests"][:11]] == meta["live"]
    raw = read(folder/"observations.json")
    modes = defaultdict(Counter)
    components = defaultdict(lambda:defaultdict(set))
    assert len(raw["workers"])==meta["workers"]
    for worker in raw["workers"]:
        for run in worker["runs"]:
            assert len(run["trials"])==meta["repeats"]
            stats = modes[run["mode"]]
            for trial in run["trials"]:
                for key,capture in trial["captures"].items():
                    assert capture["state"] == original["steps"][5*int(key)-1]["state"]
                    stats.update(trials=int(key=="10"))
                    stats["matches_"+key] += capture["observation"] == meta["live"][int(key)-1]
                    for name,h in capture["components"].items():
                        components[key][name].add(h)
    return dict(by_mode=modes, distinct={k:{name:len(h) for name,h in data.items()}
                                        for k,data in components.items()})


def load_arrays(folder):
    manifest = read(folder/"manifest.json")
    for name,value in manifest["inputs"].items():
        assert digest(RUNS.parent/name)==value
    s = read(folder/"service.json")
    inputs, replies = unpack_zip(folder/"arrays.zip",s["archive"],s["services"])
    h = read(folder/"sham.json")
    return manifest,s,inputs,replies,h


def unpack_zip(path, archive_hash, services):
    assert digest(path)==archive_hash
    with ZipFile(path) as z:
        files = set()
        def unpack(m):
            path = m["file"]
            assert path not in files
            files.add(path)
            b = z.read(path)
            assert sha256(b).hexdigest()==m["sha256"]
            v = np.frombuffer(b,dtype=m["dtype"]).reshape(m["shape"])
            assert np.isfinite(v).all()
            return v
        inputs = {}
        replies = {}
        for width, service in services.items():
            d = service["inputs"]
            tensors = {k:unpack(v) for k,v in d["leaves"].items()}
            tensors.update({k:unpack(d[k]) for k in ("noise","rng","state")})
            assert len(service["calls"])==3
            output = [(unpack(c["normalized"]),unpack(c["actions"])) for c in service["calls"]]
            inputs[width] = tensors
            replies[width] = (output, unpack(service["adapter"]))
        assert len(files)==len(z.namelist()) and files==set(z.namelist())
    return inputs,replies


def identical(a,b):
    return a.shape==b.shape and a.dtype==b.dtype and a.tobytes()==b.tobytes()


def durations(values):
    return dict(n=len(values), min_ns=min(values), median_ns=median(values),
                max_ns=max(values), at_or_above_expiry=sum(x>=TTL for x in values))


def integrated(folders):
    histories = json.loads(gzip.decompress((RUNS/"b1_pairs_001/case_1_draw_0.json.gz").read_bytes()))["histories"]
    records, meta = [], []
    within = Counter()
    samples, adapters = [], []
    for directory in folders:
        manifest = read(directory/"manifest.json")
        for name,h in manifest["inputs"].items():
            assert digest(RUNS.parent/name)==h
        assert manifest["settings"]["MUJOCO_GL"]=="osmesa"
        assert manifest["settings"]["LP_NUM_THREADS"]=="1"
        assert manifest["settings"]["XLA_FLAGS"]==read(RUNS/"b2_strict_001/manifest.json")["settings"]["XLA_FLAGS"]
        meta.append(manifest)
        trial = read(directory/"sham.json")
        data = []
        for w,rec in enumerate(trial):
            if w:
                s = rec["service"]
                samples.extend(x["sample_ns"] for x in s["calls"][1 if w==1 else 0:])
                adapters.append(s["adapter_timing"]["total_ns"])
                assert s["inputs"]["source"]==rec["observations"]
                assert s["inputs"]["keys"]==rec["keys"]
                assert rec["tick"]==3 and s["inputs"]["lanes"]==list(range(6))
                src, reply = unpack_zip(directory/f"step_{w}.zip",rec["archive"],{"6":s})
                calls,adapter = reply["6"]
                within.update(calls=len(calls), adapter_mismatch=not identical(adapter,np.array(rec["actions"])),
                              changed_calls=sum(not identical(a,calls[0][0]) or not identical(b,adapter)
                                                for a,b in calls))
                data.append((src["6"],calls,adapter))
            for lane in range(6):
                first = 3*(lane//3)
                steps = rec["steps"][lane]
                if w==0:
                    assert steps==histories[first][0]["steps"]
                    within["initial_EGL_matches"] += rec["loaded"][lane]==histories[first][0]["observation"]
                else:
                    assert rec["keys"][lane]==histories[first][w]["key"]
                    old = histories[first][0]["actions"] if w==1 else trial[w-1]["actions"][lane]
                    assert [x["command"] for x in steps]==(old[5:8]+rec["actions"][lane][3:5])[:len(steps)]
                if first!=lane:
                    within.update(step_checks=1, step_changes=steps!=rec["steps"][first])
                    if w:
                        within.update(feedback_checks=1, input_changes=rec["observations"][lane]!=rec["observations"][first],
                                      output_changes=rec["actions"][lane]!=rec["actions"][first])
        records.append((trial,data))
    assert meta[0]["settings"]==meta[1]["settings"] and meta[0]["gpu"]==meta[1]["gpu"]
    (a,x),(b,y) = records
    across = Counter()
    for w,(left,right) in enumerate(zip(x,y),1):
        li,lc,la = left
        ri,rc,ra = right
        assert li.keys()==ri.keys()
        assert a[w]["service"]["inputs"]["kwargs"]==b[w]["service"]["inputs"]["kwargs"]
        across.update(arrays=len(li), array_differences=sum(not identical(li[k],ri[k]) for k in li),
                      changed_calls=sum(not identical(l[0],r[0]) or not identical(l[1],r[1])
                                        for l,r in zip(lc,rc)), adapter_differences=not identical(la,ra))
    for w,(l,r) in enumerate(zip(a,b)):
        if w:
            assert l["keys"]==r["keys"]
            across.update(feedback_checks=6, action_differences=sum(u!=v for u,v in zip(l["actions"],r["actions"])),
                          view_differences=sum(u!=v for u,v in zip(l["observations"],r["observations"])))
        else:
            across.update(initial_differences=sum(u!=v for u,v in zip(l["loaded"],r["loaded"])))
        for u,v in zip(l["steps"],r["steps"],strict=True):
            across.update(step_checks=len(u), step_differences=sum(x!=y for x,y in zip(u,v,strict=True)))
    return dict(gpu=meta[0]["gpu"], windows=[len(x),len(y)], within=within, across=across,
                post_first_sample_only=durations(samples), adapter=durations(adapters))


def controls(folders, *, same_device=True):
    left, right = [load_arrays(f) for f in folders]
    assert left[0]["kernels"]==right[0]["kernels"]
    assert (left[0]["gpu"]==right[0]["gpu"]) == same_device
    for k,v in left[0]["settings"].items():
        if same_device or k!="CUDA_VISIBLE_DEVICES":
            assert right[0]["settings"][k] == v
    src = json.loads(gzip.decompress((RUNS/"b1_pairs_001/case_1_draw_0.json.gz").read_bytes()))
    histories = src["histories"]
    results = {}
    for w,lanes in (("3",[0,3,4]), ("6",list(range(6)))):
        for run in (left,right):
            assert run[1]["steps"]==[h[0]["steps"] for h in histories]
            x = run[1]["services"][w]["inputs"]
            assert x["lanes"]==lanes
            assert x["source"]==[histories[j][1]["observation"] for j in lanes]
            assert x["keys"]==[histories[j][1]["key"] for j in lanes]
            for key,tensor in run[2][w].items():
                reference = run[2]["6"][key]
                assert identical(tensor, reference if key=="rng" else reference[lanes])
        x,y = (r[1]["services"][w]["inputs"] for r in (left,right))
        assert x["structure"]==y["structure"] and x["kwargs"]==y["kwargs"]
        matching = {k:identical(a,right[2][w][k]) for k,a in left[2][w].items()}
        details = dict(exact_input_arrays=sum(matching.values()), arrays=len(matching),
                       within_calls=[all(identical(a,calls[0][0]) and identical(b,calls[0][1])
                                         for a,b in calls) and identical(adapter,calls[0][1])
                                     for calls,adapter in (left[3][w], right[3][w])])
        records = [run[1]["services"][w] for run in (left,right)]
        details["post_first_sample_only"] = durations([call["sample_ns"] for rec in records
                                                       for call in rec["calls"][1:]])
        details["adapter"] = durations([rec["adapter_timing"]["total_ns"] for rec in records])
        for j,kind in enumerate(("normalized","decoded")):
            a,b = (run[3][w][0][0][j] for run in (left,right))
            details[kind] = dict(exact=identical(a,b), elements=int(a.size),
                                 different=int(np.count_nonzero(a!=b)),
                                 max_abs=float(np.max(np.abs(a-b))))
            if kind=="decoded":
                details["gripper_sign_differences"] = int(np.count_nonzero((a[:,:,6]>0)!=(b[:,:,6]>0)))
        results[w]=details
    replica = []
    for run in (left,right):
        checks = Counter()
        for t,row in enumerate(run[4]):
            if t:
                assert row["tick"]==3
            for lane in range(6):
                copy = (lane//3)*3
                path = row["steps"][lane]
                ref = row["steps"][copy]
                if not t:
                    assert path==histories[copy][0]["steps"]
                else:
                    assert row["keys"][lane]==histories[copy][t]["key"]
                    previous = histories[copy][0]["actions"] if t==1 else run[4][t-1]["actions"][lane]
                    assert [s["command"] for s in path]==(previous[5:8]+row["actions"][lane][3:5])[:len(path)]
                if lane!=copy:
                    checks.update(step_compares=1, step_differences=int(path!=ref))
                    if t:
                        checks.update(feedback_compares=1,
                                      input_differences=row["observations"][lane]!=row["observations"][copy],
                                      action_differences=row["actions"][lane]!=row["actions"][copy])
        replica.append(checks)
    across = Counter()
    first_step = None
    for t,(a,b) in enumerate(zip(left[4],right[4])):
        if t:
            assert a["keys"]==b["keys"]
        for lane in range(6):
            if t:
                across.update(feedback_compares=1,
                              input_differences=a["observations"][lane]!=b["observations"][lane],
                              action_differences=a["actions"][lane]!=b["actions"][lane])
            for x,y in zip(a["steps"][lane], b["steps"][lane]):
                across.update(step_compares=1, state_differences=x["state"]!=y["state"],
                              command_differences=x["command"]!=y["command"])
                if x["command"]!=y["command"] and first_step is None:
                    first_step = x["t"]
    return dict(gpus=[r[0]["gpu"] for r in (left,right)], same_device=same_device,
                sham_service=durations([row["timing"]["total_ns"] for r in (left,right) for row in r[4][1:]]),
                fixed=results, within_replicas=replica, across=across,
                feedback_windows=[len(r[4])-1 for r in (left,right)], first_changed_command=first_step)


def check_exploratory_plans(report):
    """Recreate the split candidates from the raw orders, including ties."""
    plans = read(HERE/"plans.json")
    assert plans["protocol"]==digest(HERE/"CHALLENGE.md")
    assert plans["planning"]==500_000 and plans["repeats"]==12
    profiles = tables()
    assert profiles["median"][0][1:] == [plans["profiles"]["median"]["profile_ns"][str(i)]
                                         for i in range(1,7)]
    cost = profiles["fast"][0]
    observed = {(trial+"_"+arm, x["index"]) for trial,rows in report["trials"].items()
                for arm,row in rows.items() for x in row["pre_exceptions"] if "fast" in x}
    assert len(observed)==len(plans["selected"])==6
    verified = []
    for case in plans["selected"]:
        name, j = case["name"], case["index"]
        observed.remove((name,j))
        path = FLEET/(name+".json")
        assert case["sha256"]==digest(path)
        d = read(path)["ledger"][j]
        assert len(d["denied"])==len(d["batches"])==1 and len(d["batches"][0])==3
        q = d["pending"]
        order = sorted(q,key=lambda k:(q[k]["capture"],q[k]["enqueued"],k))
        expected = dict(original=d["batches"], exchange=[d["denied"]+d["batches"][0][1:]],
                        joint=[order])
        possibilities = []
        for mask in range(1,8):
            cuts = [0]+[i+1 for i in range(3) if mask & (1<<i)]+[4]
            split = [order[a:b] for a,b in zip(cuts,cuts[1:])]
            elapsed, margins = 0, []
            for batch in split:
                elapsed += cost[len(batch)]
                margins.extend(q[k]["capture"]+TTL-d["decision"]-elapsed for k in batch)
            possibilities.append((-min(margins),len(split),tuple(map(len,split)),split))
        neg, _, widths, expected["split"] = min(possibilities)
        assert expected==case["schedules"]
        verified.append(dict(name=name,index=j,widths=widths,fast_split_margin_ns=-neg))
    return verified


def probes(root):
    plans = read(HERE/"plans.json")
    meta = read(root/"manifest.json")
    assert meta["plans"]==digest(HERE/"plans.json")
    report = []
    for n,case in enumerate(plans["selected"]):
        path = root/f"queue_{n}.json"
        if not path.exists():
            report.append(dict(case=n+1, measured=False))
            continue
        record = read(path)
        assert record["case"]==case
        row = read(FLEET/(case["name"]+".json"))
        d = row["ledger"][case["index"]]
        q = d["pending"]
        limits = {k:v["capture"]+TTL-d["decision"] for k,v in q.items()}
        for h,y in record["outputs"].items():
            a = np.array(y,dtype="<f8")
            assert a.shape==(10,7) and np.isfinite(a).all()
            assert sha256(b"float64(10, 7)"+a.tobytes()).hexdigest()==h
        expected = {k:row["robots"][int(k)]["requests"][q[k]["window"]-1]["actions"]
                    for k in d["batches"][0]}
        order = plans["order"]
        stats = defaultdict(Counter)
        margins = defaultdict(list)
        assert len(record["samples"])==12*4 and len(record["background"])==6
        previous = record["start"]+5*TICK
        for index,s in enumerate(record["samples"]):
            rep, slot = divmod(index,4)
            key = order[(rep+slot)%4]
            assert s["rep"]==rep and s["plan"]==key and previous <= s["start"]
            batches = case["schedules"][key]
            assert [r["members"] for r in s["calls"]]==batches
            dispatched = {k:r["service"]["finish_ns"] for r in s["calls"] for k in r["members"]}
            assert set(dispatched)==set(s["receipts"])
            available = []
            for k,receipt in s["receipts"].items():
                assert s["start"]<dispatched[k]<=receipt["at"]
                available.append(limits[k]-plans["planning"]-(receipt["at"]-s["start"]))
                chunk = record["outputs"][receipt["sha256"]]
                if k in expected:
                    stats[key].update(retained=1, changed=chunk!=expected[k])
            previous = max(x["at"] for x in s["receipts"].values())
            margins[key].append(min(available))
        for key,slacks in margins.items():
            stats[key].update(passes=sum(v>0 for v in slacks), min_ns=min(slacks),
                              median_ns=median(slacks), max_ns=max(slacks))
        report.append(dict(case=n+1, measured=True, results=stats,
                           overruns=sum(x["overruns"] for x in record["background"])))
    return dict(device=meta["settings"]["CUDA_VISIBLE_DEVICES"], results=report)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    parser = argparse.ArgumentParser()
    args = parser.parse_args()
    data = dict(fleet=fleet(), observe=observe(RUNS/"b2_observe_001"))
    data["software"]=observe(RUNS/"b2_software_001")
    data["plan_check"]=check_exploratory_plans(data["fleet"])
    for first in sorted(RUNS.glob("b2_*_001")):
        version = first.name[3:-4]
        if not first.is_dir():
            continue
        if version.startswith("probe"):
            data[version] = probes(first)
        if version.startswith("integrated") and (RUNS/f"b2_{version}_002"/"sham.json").exists():
            data[version] = integrated([first,RUNS/f"b2_{version}_002"])
        if version!="tuned" and not version.startswith("strict"):
            continue
        folders = [first, RUNS/f"b2_{version}_002"]
        if all((f/"sham.json").exists() for f in folders):
            data[version] = controls(folders)
            if version.startswith("strict") and version!="strict":
                data[version+"_device_sensitivity"]=controls([RUNS/"b2_strict_001",first],
                                                              same_device=False)
    assert {"tuned","strict","strict5","integrated","probe"} <= data.keys()
    print(json.dumps(data,sort_keys=True, indent=2, allow_nan=False))
