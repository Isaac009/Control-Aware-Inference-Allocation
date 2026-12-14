"""Prospective B1 phase selection and all-request exposure census.

Subsequent service, later phases, commands actually executed beyond capture, and
task success do not enter eligibility. Reruns of snapshots do not change arrivals.
"""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path

from b0.control import PERIOD, TTL
from b0.plan import plan
from b0.verify import substitutions
from b1.fleet_audit import report as fleet_report


def prefix(row, i, w):
    client = row["robots"][i]
    r = client["requests"][w-1]
    limit = w*5
    # Do not use a frame completed after the nominal capture even if observation
    # collection or transport then lagged. Count how often samples were stale.
    steps = client["steps"][:limit]
    available = [s for s in steps if s["end"] <= r["capture"]]
    masks = [s["mask"] for s in available[-3:]]
    old = row["initial"][i] if w==1 else client["requests"][w-2]["actions"]
    usable = w==1 or client["requests"][w-2]["installed"]
    changes = []
    if usable:
        signs = [steps[-1]["command"][6]>0]+[x[6]>0 for x in old[5:]]
        changes = [dict(offset=j,kind="close" if after else "open")
                   for j,(before,after) in enumerate(zip(signs,signs[1:])) if before!=after]
    return dict(buffer=usable, masks=masks, stale_steps=limit-len(available),
                contact=len(masks)==3 and all(masks), bilateral=masks==[3,3,3],
                transitions=changes)


def annotate(prefix_data, tick):
    possible = [x["offset"] for x in prefix_data["transitions"] if x["offset"]>=tick]
    contact = prefix_data["contact"]
    kind = ("both" if possible else "contact") if contact else ("reachable" if possible else None)
    return dict(**prefix_data, tick=tick, reachable=possible, kind=kind)


def inspect(row, d, features, cfg, stats):
    q,now = d["pending"],d["decision"]
    profile = {int(k):v for k,v in cfg["profile_ns"].items()}
    planning,tail = cfg["planning_ns"],cfg["return_ns"]
    groups = plan(q,now,profile,planning,tail)
    ddl = {k:v["capture"]+TTL for k,v in q.items()}
    swaps = substitutions(groups,ddl,now,profile,tail,planning)
    stats["decisions"] += 1
    stats["multiple_pending"] += int(len(q)>1)
    if not groups or not swaps:
        return []
    ready = now+planning+profile[len(groups[0])]+tail
    records = []
    for a in groups[0]:
        for b in sorted(q,key=lambda k:(ddl[k],q[k]["enqueued"],k)):
            if (a,b) not in swaps:
                continue
            ages = [now-q[k]["capture"] for k in (a,b)]
            ticks = [(ready-q[k]["capture"])//PERIOD+1 for k in (a,b)]
            windows = [q[k]["window"] for k in (a,b)]
            flags = [annotate(features[(int(k),w)],t) for k,w,t in zip((a,b),windows,ticks)]
            valid = all(x["buffer"] for x in flags)
            count = sum(bool(x["kind"]) for x in flags)
            cue = ("A" if flags[0]["kind"] else "B") if count==1 and valid else None
            kind = flags[int(cue=="B")]["kind"] if cue else None
            stats["raw_pairs"] += 1
            stats["raw_contact_pairs"] += int(any(x["contact"] for x in flags))
            if not valid:
                stats["no_buffer_pairs"] += 1
            else:
                stats["buffered_pairs"] += 1
                stats["buffered_contact_pairs"] += int(any(x["contact"] for x in flags))
                stats["buffered_bilateral_pairs"] += int(any(x["bilateral"] for x in flags))
                stats["buffered_transition_pairs"] += int(any(x["transitions"] for x in flags))
                stats["buffered_reachable_pairs"] += int(any(x["reachable"] for x in flags))
                stats["both_cued_pairs"] += int(count==2)
                stats["neither_cued_pairs"] += int(count==0)
                if cue:
                    stats["single_cue_pairs"] += 1
                    stats["cue_"+cue+"_pairs"] += 1
                    stats["equal_tick_single_cue"] += int(ticks[0]==ticks[1])
                    stats["single_cue_"+kind] += 1
            records.append(dict(grant=a,swap_in=b,ages_ns=ages,ticks=ticks,windows=windows,
                size=len(groups[0]),flags=flags,predicted_ready=ready,cue=cue,cue_type=kind,
                valid_buffers=valid))
    stats["decisions_with_swaps"] += int(bool(records))
    stats["decisions_with_buffers"] += int(any(r["valid_buffers"] for r in records))
    stats["eligible_decisions"] += int(any(r["cue"] for r in records))
    stats["redirect_decisions"] += int(any(r["cue"]=="B" for r in records))
    return records


def exposure(row,features):
    totals=Counter()
    for (i,w),f in features.items():
        r = row["robots"][i]["requests"][w-1]
        loss = r["actions"] is None or r["ready"] >= r["capture"]+TTL
        totals["issued"] += 1
        totals["loss"] += int(loss)
        totals["no_buffer"] += int(not f["buffer"])
        totals["stale_capture"] += int(f["stale_steps"]>0)
        for key,cond in (("sustained",f["contact"]),("bilateral",f["bilateral"]),
                         ("transition",bool(f["transitions"])),
                         ("closing",any(x["kind"]=="close" for x in f["transitions"])),
                         ("opening",any(x["kind"]=="open" for x in f["transitions"]))):
            if cond:
                totals[key] += 1
                totals[key+"_loss"] += int(loss)
                totals[key+"_loss_after_loss"] += int(loss and not f["buffer"])
    return totals


def screen(root, calibration):
    fleet = fleet_report(root)
    source = (root/"manifest.json").read_bytes()
    meta=json.loads(source)
    if sha256(calibration.read_bytes()).hexdigest()!=meta["inputs"]["calibration.json"]:
        raise ValueError("calibration file mismatch")
    cfg=json.loads(calibration.read_text())
    if cfg["profile"]!=meta["profile"] or cfg["modes"]!=meta["modes"]:
        raise ValueError("wrong service or wait rule")
    tables=dict(frozen=cfg["profile"],**cfg["block_tables"])
    totals,after,exposures=Counter(),Counter(),Counter()
    sensitivity={k:Counter() for k in cfg["block_tables"]}
    decisions, selected, trials, rows = [], [], [], []
    order = sorted(fleet["workloads"], key=lambda n:(
        fleet["workloads"][n]["clients"],
        ("sync","spread","groups").index(fleet["workloads"][n]["phase"]),
        fleet["workloads"][n]["block"]))
    for name in order:
        info = fleet["workloads"][name]
        data = (root/(name+".json")).read_bytes()
        if sha256(data).hexdigest()!=fleet["sha256"][name+".json"]:
            raise ValueError("fleet changed")
        row=json.loads(data)
        features={(i,w):prefix(row,i,w) for i,c in enumerate(row["robots"])
                  for w in range(1,len(c["requests"])+1)}
        events=exposure(row,features)
        exposures.update(events)
        first=None
        counts=Counter()
        for j,d in enumerate(row["ledger"]):
            if d["kind"]!="decision":
                continue
            before=d["decision"]<info["first_exit_ns"]
            records=inspect(row,d,features,cfg["profile"],counts if before else after)
            if records:
                decisions.append(dict(name=name,index=j,pre_exit=before,records=records))
            if not before:
                continue
            alternatives={k:inspect(row,d,features,tables[k],sensitivity[k]) for k in sensitivity}
            if first is None:
                candidate=next((r for r in records if r["cue"]),None)
                if candidate is not None:
                    stable={k:any(all(x[key]==candidate[key] for key in ("grant","swap_in","size","cue"))
                                  for x in opts) for k,opts in alternatives.items()}
                    first=dict(name=name,block=row["block"],sha256=sha256(data).hexdigest(),
                               index=j,same_pair_size_cue=stable,**candidate)
                    selected.append(first)
        trials.append(dict(name=name,cue=first["cue"] if first else None))
        totals.update(counts)
        rows.append(dict(name=name,clients=info["clients"],block=info["block"],phase=info["phase"],
                         mode=info["mode"],exposure=events,counts=counts,selected=first))
    if totals["decisions"] != fleet["totals"]["decisions_before_first_exit"]:
        raise ValueError("missing decisions")
    if exposures["loss"] != fleet["totals"]["missed_or_denied"]:
        raise ValueError("outage mismatch")
    return dict(scope="Exposure includes every issued request. The primary swap census ends at first client exit. "
                 "Counts of pairs are dependent options at a decision. Alternate budgets only replan snapshots.",
                 exposure=exposures,pre_exit=totals,post_exit=after,alternative_tables=sensitivity,
                 trial_summary=rows, trials=trials, pilot=selected[:8],unscored=selected[8:],
                 pairs_by_decision=decisions)


def write_csv(result,path):
    with path.open("w",newline="") as f:
        w=csv.writer(f,lineterminator="\n")
        keys=("issued","loss","sustained","sustained_loss","transition","transition_loss")
        fields=("decisions","raw_pairs","no_buffer_pairs","buffered_pairs","single_cue_pairs",
                "eligible_decisions","redirect_decisions")
        w.writerow(["name","clients","block","phase","mode",*keys,*fields,"first_cue","pilot"])
        for row in result["trial_summary"]:
            w.writerow([*(row[k] for k in ("name","clients","block","phase","mode")),
                        *(row["exposure"].get(k,0) for k in keys),*(row["counts"].get(k,0) for k in fields),
                        row["selected"]["cue"] if row["selected"] else "",
                        int(row["selected"] in result["pilot"])])


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("--calibration",type=Path,default=Path("paper2/b1/calibration.json"))
    p.add_argument("--csv",type=Path)
    args=p.parse_args()
    data=screen(args.root,args.calibration)
    if args.csv:
        write_csv(data,args.csv)
    print(json.dumps(data,indent=2,sort_keys=True,allow_nan=False))
