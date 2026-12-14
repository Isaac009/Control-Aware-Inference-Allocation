"""B3 paired rates and predeclared screening criteria. Run after both audits."""
import argparse
from collections import Counter
import csv
from fractions import Fraction
import json
from pathlib import Path

from b0.control import TTL
from b3.plan import MODES, schedule

HOUR = 3_600_000_000_000


def check(condition, msg):
    if not condition:
        raise ValueError(msg)


def paired(rows):
    """Compare the same (robot,window) indices. Prefix uses trial-relative clocks."""
    issued, full = {}, {}
    for m,row in rows.items():
        end = min(c["steps"][-1]["end"] for c in row["robots"])
        issued[m] = {(r["robot"],r["window"]):r for c in row["robots"] for r in c["requests"]}
        full[m] = {k for k,r in issued[m].items() if r["capture"]+TTL <= end}
    common = set.intersection(*(set(rs) for rs in issued.values()))
    early = set.intersection(*full.values())
    out = {}
    for m,requests in issued.items():
        result = Counter()
        for name,keys in (("common",common),("full",early)):
            result[name+"_issued"] = len(keys)
            result[name+"_loss"] = sum(requests[k]["actions"] is None or
                requests[k]["ready"] >= requests[k]["capture"]+TTL for k in keys)
        out[m] = result
    return out


def timings(row):
    base, cutoff = row["base"], row["reservation_end"]
    final = max(c["steps"][-1]["end"] for c in row["robots"])
    reply = max((r["ready"] for c in row["robots"] for r in c["requests"]),default=base)
    service = max((d["service"]["finish_ns"] for d in row["ledger"] if "service" in d),default=base)
    sent = max((d.get("sent",d["decision"]) for d in row["ledger"]),default=base)
    drained = row["finished_ns"]
    check(drained >= max(final,reply,service,sent), "unfinished trial")
    return dict(last_command_ns=final-base,last_receipt_ns=reply-base,last_model_ns=service-base,
                last_send_ns=sent-base,drain_ns=drained-base,spill_ns=max(0,drained-cutoff),
                initial_ns=row["initial_service"]["total_ns"])


def effect(group, comparator):
    c,p = group[comparator],group["proactive"]
    check(c["reserved_ns"] == p["reserved_ns"] > 0, "unmatched reservation")
    return (Fraction(c["loss"],c["issued"])-Fraction(p["loss"],p["issued"]),
            p["successes"]-c["successes"])


def decide(grid, comparator):
    effects = {name:effect(group,comparator) for name,group in grid.items()}
    p,c = grid["all"]["proactive"],grid["all"][comparator]
    reps = [effects[f"repeat_{i}"] for i in (1,2)]
    blocks = [effects[f"block_{i}"] for i in range(9,13)]
    omit = [effects[f"omit_{i}"] for i in range(9,13)]
    gates = dict(pooled_gain=effects["all"][0]>=Fraction(1,200),
                 both_runs=all(d>0 for d,_ in reps),
                 at_least_three_blocks=sum(d>0 for d,_ in blocks)>=3,
                 all_deletions=all(d>0 for d,_ in omit),
                 consecutive=p["consecutive"]*c["issued"] <= c["consecutive"]*p["issued"],
                 late=100*p["late"] <= p["issued"], completions=effects["all"][1]>=0)
    task = dict(both_runs=all(n>0 for _,n in reps),all_deletions=all(n>0 for _,n in omit))
    return dict(timing_gates=gates,extra_task_gates=task,timing=all(gates.values()),
                task=all(gates.values()) and all(task.values()),
                differences={k:dict(reduction_pp=float(d*100),success_change=n)
                             for k,(d,n) in effects.items()})


def aggregate(records):
    counts = Counter()
    for record in records:
        counts.update(record["stats"])
    seconds = counts["reserved_ns"]
    initial = counts["initial_ns"]
    spill = counts["spill_ns"]
    completed = counts["successes"]*HOUR
    return dict(counts,loss_pct=100*counts["loss"]/counts["issued"],
                consecutive_pct=100*counts["consecutive"]/counts["issued"],
                per_hour=completed/seconds,with_initial=completed/(seconds+initial),
                with_spill=completed/(seconds+spill),
                with_spill_and_initial=completed/(seconds+initial+spill))


def records(paths, fleet):
    for repeat,root in enumerate(paths,1):
        for block,phase,arms in schedule(repeat):
            tags = {m:f"b{block}_n6_{phase}_{m}" for m in arms}
            rows = {m:json.loads((root/(t+".json")).read_bytes()) for m,t in tags.items()}
            shared = paired(rows)
            for m,row in rows.items():
                w = fleet["workloads"][f"r{repeat}_{tags[m]}"]
                s = w["stats"]
                stats = {k:s[k] for k in ("clients","assigned","issued","unissued","denied",
                         "consecutive","episodes","right_censored","successes","outside_cutoff",
                         "fallback_steps","overruns","robot_steps","delayed_latch","reserved_ns",
                         "dispatches","over_service","over_total")}
                stats.update(late=s["missed"],loss=s["missed_or_denied"],**timings(row),**shared[m])
                for i in range(1,7):
                    stats[f"width_{i}"] = w["batch_histogram"].get(str(i),0)
                yield dict(repeat=repeat,block=block,phase=phase,mode=m,order=row["order"],stats=stats)


def make_grid(rows):
    selections = {"all":rows}
    for key in (1,2):
        selections[f"repeat_{key}"] = [r for r in rows if r["repeat"]==key]
    for key in range(9,13):
        selections[f"block_{key}"] = [r for r in rows if r["block"]==key]
        selections[f"omit_{key}"] = [r for r in rows if r["block"]!=key]
    for name in ("spread","groups"):
        selections[name] = [r for r in rows if r["phase"]==name]
    for r in rows:
        if r["mode"]=="fixed":
            keys = r["repeat"],r["block"],r["phase"]
            selections["r%d_b%d_%s"%keys] = [x for x in rows if
                (x["repeat"],x["block"],x["phase"])==keys]
    return {k:{m:aggregate(x for x in group if x["mode"]==m) for m in MODES}
            for k,group in selections.items()}


def report(paths, folder):
    def read(name):
        return json.loads((folder/(name+".json")).read_bytes())
    rows = list(records(paths,read("fleet")))
    check(len(rows)==48, "missing trials")
    grid = make_grid(rows)
    comp = {m:decide(grid,m) for m in MODES[:2]}
    controls_ok = all(x["delayed_latch"]==0 for x in grid["all"].values())
    promote = controls_ok and all(x["timing"] for x in comp.values())
    task = controls_ok and all(x["task"] for x in comp.values())
    # The referee independently reads raw data. Require agreement even on failed gates.
    ref,dispatch,feedback = read("referee"),read("dispatch"),read("feedback")
    check((promote,task,controls_ok)==(ref["promote"],ref["task_rate_advantage"],
          ref["first_eligible_latch"]), "reviewer disagrees with decision")
    gate_keys = dict(pooled_gain="reduction_at_least_half_point", both_runs="both_repeats",
                     at_least_three_blocks="three_blocks", all_deletions="every_deletion",
                     consecutive="repeated_no_higher", late="late_within_one_percent",
                     completions="cutoff_success_no_lower")
    for arm,comparison in comp.items():
        independent = ref["comparisons"][arm]
        check({gate_keys[k]:v for k,v in comparison["timing_gates"].items()}==independent["gates"]
              and comparison["extra_task_gates"]==dict(
                  both_runs=independent["extra_task_gates"]["native_both_repeats"],
                  all_deletions=independent["extra_task_gates"]["native_every_deletion"]),
              "reviewer disagrees on a prespecified criterion")
        for k,item in comparison["differences"].items():
            challenge = independent["differences"][k]
            check(item["reduction_pp"]==challenge["reduction_pp"] and
                  item["success_change"]==challenge["native_change"], "contrast mismatch")
    for name,group in grid.items():
        for m,a in group.items():
            b = ref["groups"][name][m]
            for k in ("issued","loss","denied","late","reserved_ns","spill_ns","initial_ns",
                      "drain_ns","overruns","unissued"):
                check(a[k]==b[k], f"{name} {m} reviewer mismatch on {k}")
            check(a["successes"]==b["at_cutoff"] and a["consecutive"]==b["repeated"]
                  and a["per_hour"]==b["native_per_hour"], "completion or streak mismatch")
            for label in ("common","full"):
                check(all(a[label+"_"+k]==b[label][k] for k in ("issued","loss")),
                      "matched window counts disagree")
    for m in MODES:
        stats = grid["all"][m]
        check(dispatch[m]["durations"]["evaluation"]["p95_ns"]==ref["groups"]["all"][m]["p95_poll_ns"]
              and dispatch[m]["durations"]["final_decision_to_model"]["p95_ns"]==
              ref["groups"]["all"][m]["p95_plan_ns"], "planning time mismatch")
        check(sum(stats[f"width_{i}"] for i in range(1,7))==stats["dispatches"]==
              dispatch[m]["durations"]["final_decision_to_model"]["n"],"dispatch count mismatch")
        for r in (1,2):
            c = feedback["runs"][str(r)]["control"][m]
            a = grid[f"repeat_{r}"][m]
            check(all(c[k]==a[k] for k in ("issued","denied","late")) and
                  c["fallback"]==a["fallback_steps"],"feedback mismatch")
    with (folder/"trials.csv").open("x",newline="") as f:
        writer = None
        for row in rows:
            flat = {k:v for k,v in row.items() if k!="stats"}
            flat.update(row["stats"])
            if writer is None:
                writer=csv.DictWriter(f,fieldnames=list(flat))
                writer.writeheader()
            writer.writerow(flat)
    return dict(promote=promote,task_rate_advantage=task,first_eligible_latch=controls_ok,
                comparisons=comp,groups=grid)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("first", type=Path)
    p.add_argument("second", type=Path)
    p.add_argument("reports", type=Path)
    a = p.parse_args()
    print(json.dumps(report([a.first,a.second],a.reports),indent=2,sort_keys=True))
