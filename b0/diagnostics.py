"""Post hoc diagnostics. Do not replace the prospectively frozen pilot."""
import argparse
from collections import Counter
import csv
import json
from math import fsum, sqrt
from pathlib import Path
from statistics import median

from b0.calibration import Sample, evaluate, fit
from b0.control import PERIOD, TTL
from b0.fleet_audit import report
from b0.screen import inspect_queue, screen


def analyze(root, csv_path=None):
    audit = report(root)
    plan = screen(root)
    profile = json.loads((root/"manifest.json").read_text())["profile"]
    profile["profile_ns"] = {int(k):v for k,v in profile["profile_ns"].items()}
    trials = {}
    measurements = {0:[],1:[]}
    combined = {}
    for name, data in plan["trials"].items():
        row = json.loads((root/(name+".json")).read_text())
        trials[name] = row
        s = audit["workloads"][name]["stats"]
        check = data["stats"]
        assert all(s[k]==check[v] for k,v in (
            ("denied","denied"), ("missed","late"), ("requests","issued"),
            ("decisions","decisions"), ("unissued","unissued"),
            ("decisions_before_first_exit","pre_exit")))
        for d in row["ledger"]:
            if not d.get("batches"):
                continue
            m = d["service"]
            group = d["batches"][0]
            last = max(row["robots"][int(k)]["requests"][d["pending"][k]["window"]-1]["ready"]
                       for k in group)
            measurements[row["block"]].append(Sample(len(group),m["total_ns"],
                               m["start_ns"]-d["decision"],last-m["finish_ns"]))
        combined[name] = dict(block=row["block"],clients=len(row["robots"]),phase=row["phase"],
            mode=row["mode"],**{k:s[k] for k in ("requests","denied","missed","missed_or_denied",
            "fallback_steps","recoveries","overruns","dispatches","over_total","decisions")},
            eligible=check["eligible"],pilot=int(any(r["name"]==name for r in plan["pilot"])))
    if csv_path:
        with csv_path.open("w",newline="") as f:
            w = csv.DictWriter(f,fieldnames=["name",*next(iter(combined.values()))],lineterminator="\n")
            w.writeheader()
            for name, r in combined.items():
                w.writerow(dict(name=name,**r))
    samples = measurements[0]+measurements[1]
    tables = {i:fit(s,{k:[v] for k,v in profile["profile_ns"].items()})
              for i,s in measurements.items()}
    frozen = evaluate(samples,profile)
    assert frozen["all"]["over"]["total"]==audit["totals"]["over_total"]
    sensitivity = {}
    selected = {r["name"]:r for r in plan["pilot"]}
    for block in (0,1):
        cfg = tables[1-block]
        counters = {mode:Counter(eligible=0, decisions=0, pre_exit=0, same_pair=0) for mode in ("fixed","calendar")}
        for name, row in trials.items():
            if row["block"]!=block:
                continue
            c = counters[row["mode"]]
            for j,d in enumerate(row["ledger"]):
                if d["kind"]!="decision":
                    continue
                c["decisions"] += 1
                if d["decision"]>=audit["workloads"][name]["first_exit_ns"]:
                    continue
                c["pre_exit"] += 1
                _,opts,_ = inspect_queue(row,d,cfg["profile_ns"],cfg["planning_ns"],cfg["return_ns"])
                c["eligible"] += int(bool(opts))
                if name in selected and j==selected[name]["index"]:
                    c["same_pair"] += int(any(all(x[k]==selected[name][k] for k in ("grant","swap_in","size"))
                                                for x in opts))
        sensitivity[block] = dict(budget_fit_on=1-block, budget=cfg,
            frozen=evaluate(measurements[block],profile), refitted=evaluate(measurements[block],cfg),
            queues=counters)
    load = {}
    for mode in ("fixed","calendar"):
        for n in (4,5,6):
            sub = [r for r in combined.values() if r["mode"]==mode and r["clients"]==n]
            load[f"{mode}_{n}"] = {k:sum(t[k] for t in sub) for k in ("requests","denied","missed",
                "missed_or_denied","decisions","eligible","pilot","overruns")}
    by_size = {}
    for size in range(1,7):
        elapsed = [t.service_ns+t.planning_ns+t.return_ns for t in samples if t.size==size]
        by_size[size] = dict(n=len(elapsed),median_ns=median(elapsed) if elapsed else None,
                             frozen_ns=profile["profile_ns"][size]+profile["planning_ns"]+profile["return_ns"],
                             exceeded=frozen["per_size"][size]["over"]["total"])
    # Paired scenario-level counts, holding start and arrival pattern fixed.
    deltas = {}
    for name, row in combined.items():
        if row["mode"] != "fixed":
            continue
        other = combined[name.replace("_fixed","_calendar")]
        deltas[name.removesuffix("_fixed")] = other["missed_or_denied"]-row["missed_or_denied"]
    support = Counter()
    # A stronger timing-only comparison. Tune separately by known arrival
    # pattern and client count on the other block, then take that trial here.
    chosen_rules, conditional = {}, Counter()
    for name, r in combined.items():
        if r["mode"] != "fixed":
            continue
        condition = name.removesuffix("fixed")
        opposite = "b"+str(1-r["block"])+condition[2:]
        def failure_rate(mode):
            t = combined[opposite+mode]
            return t["missed_or_denied"]/t["requests"]
        mode = min(("fixed","calendar"), key=failure_rate)
        chosen_rules[condition.rstrip("_")] = mode
        trial = combined[condition+mode]
        conditional[mode] += 1
        for k in ("requests","missed_or_denied","decisions","eligible","pilot","overruns"):
            conditional[k] += trial[k]
    buffers = []
    for name,r in selected.items():
        row = trials[name]
        hdr = row["ledger"][r["index"]]["pending"][r["grant"]]
        answer = row["robots"][int(r["grant"])]["requests"][hdr["window"]-1]
        at = answer["ready"]-hdr["capture"]
        support["observed_grant_within_ttl"] += int(at<TTL)
        support["same_realized_tick"] += int(at//PERIOD+1==r["ticks"][0])
        support["same_both_stage_a_checks"] += int(all(r["same_pair_support"].values()))
        support["earliest_update_tick5"] += int(r["ticks"][0]==5)
        support["both_updates_tick5"] += int(r["ticks"]==[5,5])
        # Descriptive coverage only. This uses commands known at capture,
        # without observing the proposal or any later command.
        for side,idx in enumerate((r["grant"],r["swap_in"])):
            i = int(idx)
            w = r["windows"][side]
            client = row["robots"][i]
            commands = (row["initial"][i] if w==1 else client["requests"][w-2]["actions"])[5:]
            gripper = [client["steps"][5*w-1]["command"][6]]+[a[6] for a in commands]
            changes = sum((x>0)!=(y>0) for x,y in zip(gripper,gripper[1:]))
            support["focal_requests"] += 1
            support["with_gripper_change"] += int(changes>0)
            buffers.append(dict(name=name, robot=i, role="AB"[side], capture_step=5*w,
                initial_grip=gripper[0], final_grip=gripper[-1], sign_changes=changes,
                mean_position_command_norm=fsum(sqrt(fsum(v*v for v in a[:3])) for a in commands)/5))
    return dict(scope="Sensitivity only. The original selection is fixed. Each block uses the other "
                      "block's budget and the recorded visible queues. No alternate arrivals are simulated.",
                by_load=load, by_size=by_size, calendar_minus_fixed=deltas,
                fewer_failures=dict(fixed=sum(x>0 for x in deltas.values()),
                                    calendar=sum(x<0 for x in deltas.values()),
                                    tie=sum(x==0 for x in deltas.values())),
                pilot=support, pilot_buffer_descriptors=buffers, frozen=frozen, cross_block=sensitivity,
                other_block_wait=dict(scope="Exploratory choice per client count and phase. "
                    "Ties keep the fixed rule. This does not change the primary screen.",
                    rules=chosen_rules, totals=conditional))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("--csv",type=Path)
    args=p.parse_args()
    print(json.dumps(analyze(args.root,args.csv), indent=2, allow_nan=False))
