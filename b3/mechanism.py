"""Exploratory. Local wait contrasts and visible capacity, conditional on each path."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

from b0.control import TTL
from b2.scarcity import feasible_sets
from b3.plan import MODES, dispatch, schedule


def inspect(row, profile):
    mode = row["mode"]
    costs = {int(k):v for k,v in profile["profile_ns"].items()}
    earliest_exit = min(c["steps"][-1]["end"] for c in row["robots"])
    clients = {c["robot"]:c for c in row["robots"]}
    latest = [0]*6
    closed = set()
    arrivals = {}
    seen = 0
    results = {k:Counter() for k in ("pre","post")}
    previous = None
    decisions = {d["decision"]:d for d in row["ledger"] if d["kind"]=="decision"}
    path_extended = False
    differs = False
    for p in row["passes"]:
        now = p["begin"]
        c = results["pre" if now<earliest_exit else "post"]
        if previous is not None and previous["until"]>previous["begin"]:
            # Extra elapsed time beyond the fixed deadline on this pass, capped
            # at the requested target to exclude incidental oversleep.
            charged = max(0,min(previous["until"],now)-base_target)
            last_counts["extra_wait_ns"] += charged
            path_extended |= bool(charged)
            last_counts["woke_early"] += now < previous["until"]
        for event in row["events"][seen:p["seen"]]:
            if event["kind"]=="drain":
                closed.add(event["robot"])
            else:
                latest[event["robot"]] = event["window"]
                arrivals[event["robot"]] = event["arrival"]
        seen = p["seen"]
        q = {str(i):dict(robot=i,capture=clients[i]["requests"][w-1]["capture"],enqueued=arrivals[i])
             for i,w in p["pending"]}
        waits = {arm:dispatch(q,now,costs,profile["planning_ns"],profile["return_ns"],arm,
                 row["offsets"],row["base"],latest,closed,48) for arm in MODES}
        if waits[mode]!=p["until"]:
            raise ValueError("observed target changed")
        base_target = waits["fixed"]
        c["passes"] += 1
        c["would_extend_fixed"] += waits["proactive"]>base_target
        c["proactive_longer_than_calendar"] += waits["proactive"]>waits["calendar"]
        c["proactive_shorter_than_calendar"] += waits["proactive"]<waits["calendar"]
        differs |= waits["calendar"]!=waits["proactive"]
        previous, last_counts = p,c
        if p["until"]!=now:
            continue
        item = decisions[now]
        c["decisions"] += 1
        c["after_extra_wait"] += path_extended
        c["calendar_proactive_target_differed"] += differs
        c["denied"] += len(item["denied"])
        if item["denied"]:
            # The ordinary audit already checks that no denied jobs implies
            # a feasible all-served plan. Enumerate just the remaining cases.
            service = feasible_sets({k:r["capture"]+TTL for k,r in q.items()},now,profile)
            c["unserviceable_solo"] += len(q)-len(service["solo"])
            c["shortfall_decisions"] += service["shortfall"]>0
            c["shortfall_requests"] += service["shortfall"]
            c["multiple_maximal_recipient_sets"] += len(service["choices"])>1
            if service["maximum"]!=len(q)-len(item["denied"]):
                raise ValueError("disputed capacity")
        path_extended = differs = False
    return results


def report(roots):
    profile = json.loads(Path("paper2/b2/profiles.json").read_bytes())["profiles"]["updated"]
    out = defaultdict(Counter)
    for repeat,root in enumerate(roots,1):
        for b,phase,arms in schedule(repeat):
            for mode in arms:
                row = json.loads((root/f"b{b}_n6_{phase}_{mode}.json").read_bytes())
                for period,counts in inspect(row,profile).items():
                    for label in (mode,f"{mode}_{period}",f"{mode}_{phase}",f"{mode}_{phase}_{period}"):
                        out[label].update(counts)
    return dict(data=out,scope="Exploratory after protocol freeze. Observed event frontiers only. "
                "Pre and post use the first actual client exit of that trial. "
                "Extra wait measures elapsed time beyond the local fixed target, capped at the requested "
                "wake time. It does not simulate an alternative trajectory. Shortfall counts individually "
                "serviceable jobs above feasible collective admissions. Missing counts are zero.")


if __name__=="__main__":
    if len(sys.argv)!=3:
        raise ValueError("supply both B3 directories")
    print(json.dumps(report([Path(x) for x in sys.argv[1:]]),indent=2,sort_keys=True))
