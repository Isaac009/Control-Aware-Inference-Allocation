"""Identical-input scheduling sensitivity. No action or task inference."""
from collections import Counter,defaultdict
from itertools import groupby
import json
from pathlib import Path
import sys

from b0.control import TTL
from b3.dispatch_audit import check
from b4.plan import MODES,admit,dispatch,schedule


def scenarios():
    median=json.loads(Path("paper2/b2/plans.json").read_bytes())["profiles"]["median"]
    table=json.loads(Path("paper2/b2/profiles.json").read_bytes())["profiles"]["updated"]
    costs={int(i):v for i,v in table["profile_ns"].items()}
    fast={int(i):v for i,v in median["profile_ns"].items()}
    check(all(fast[i]<=costs[i] for i in costs),"median cost exceeds forecast")
    middle={i:(fast[i]+costs[i])//2 for i in costs}
    return costs,table["planning_ns"],table["return_ns"],dict(median=fast,midpoint=middle,p95=costs)


def simulate(row,arm,predicted,planning,tail,charged):
    """Open-loop reader arrivals with the same deterministic service for every arm."""
    now=base=row["base"]
    offsets=row["offsets"]
    stream=sorted(row["events"],key=lambda x:x["arrival"])
    closed,lost,issued=set(),set(),set()
    queue={}
    latest=[0]*6
    denied=[0]*6
    pos=0
    while queue or pos<len(stream):
        if not queue:
            now=max(now,stream[pos]["arrival"])
        while pos<len(stream) and stream[pos]["arrival"]<=now:
            event=stream[pos]
            i,w,t=event["robot"],event["window"],event["arrival"]
            pos+=1
            check(i not in closed,"event after drain")
            if event["kind"]=="drain":
                check(w==latest[i],"drain count")
                closed.add(i)
                continue
            check(event["kind"]=="request" and w==latest[i]+1,"request order")
            if str(i) in queue:
                old=queue.pop(str(i))
                check(t>=old["capture"]+TTL,"unexpired supersession")
                lost.add((i,old["window"]))
                denied[i]+=1
            latest[i]=w
            issued.add((i,w))
            queue[str(i)]=dict(robot=i,window=w,capture=base+offsets[i]+TTL*w,enqueued=t)
        if not queue:
            continue
        args=queue,now,predicted,planning,tail,arm
        target=dispatch(*args,offsets,base,latest,closed,48)
        if target>now:
            now=min(stream[pos]["arrival"],target) if pos<len(stream) else target
            continue
        batches=admit(*args,denied)
        included={k for batch in batches for k in batch}
        for k in sorted(set(queue)-included):
            h=queue.pop(k)
            lost.add((int(k),h["window"]))
            denied[int(k)]+=1
        now+=planning
        if batches:
            now+=charged[len(batches[0])]+tail
            for k in batches[0]:
                h=queue.pop(k)
                check(now<h["capture"]+TTL,"modeled reply past deadline")
                denied[int(k)]=0
    check(len(closed)==6 and issued=={(c["robot"],r["window"]) for c in row["robots"]
                   for r in c["requests"]},"incomplete recorded stream")
    return lost


def describe(row,lost):
    maxima=[]
    for c in row["robots"]:
        flags=[(c["robot"],r["window"]) in lost for r in c["requests"]]
        maxima.append(max((sum(run) for flag,run in groupby(flags) if flag),default=0))
    return sum(n>=5 for n in maxima),max(maxima)


def report(paths):
    check(len(paths)==4,"provide four B4 process directories")
    predicted,planning,tail,profiles=scenarios()
    pools=defaultdict(lambda:defaultdict(Counter))
    peaks=defaultdict(lambda:defaultdict(Counter))
    for repeat,path in enumerate(paths,1):
        for b,phase,arms in schedule(repeat):
            for source in arms:
                row=json.loads((path/f"b{b}_n6_{phase}_{source}.json").read_bytes())
                check((repeat,b,phase,source)==(row["repeat"],row["block"],row["phase"],row["mode"]),
                      "recording identity")
                observed={(c["robot"],r["window"]) for c in row["robots"] for r in c["requests"]
                          if r["actions"] is None or r["ready"]>=r["capture"]+TTL}
                for label,curve in profiles.items():
                    flags={m:simulate(row,m,predicted,planning,tail,curve) for m in MODES}
                    counts=Counter(tapes=1,issued=sum(len(c["requests"]) for c in row["robots"]),
                        observed=len(observed),self_model=len(flags[source]),
                        self_status_changes=len(flags[source]^observed),
                        guarded_vs_proactive_changes=len(flags["guarded"]^flags["proactive"]),
                        single_vs_proactive_changes=len(flags["single"]^flags["proactive"]))
                    longest={}
                    for m,bad in flags.items():
                        n,peak=describe(row,bad)
                        counts[m+"_loss"]=len(bad)
                        counts[m+"_affected"]=n
                        longest[m+"_longest"]=peak
                    for group in ("all",phase,"source_"+source,f"block_{b}",f"repeat_{repeat}"):
                        pools[label][group].update(counts)
                        for k,v in longest.items():
                            peaks[label][group][k]=max(peaks[label][group][k],v)
    for label,groups in peaks.items():
        for group,c in groups.items():
            pools[label][group].update(c)
    return dict(scenarios=pools,curves_ns=profiles,planning_ns=planning,return_ns=tail,
        scope="Each rule sees all four sets of observed reader arrivals and drain events. "
              "Per-client maxima are over each source stream. The model omits observed transport "
              "jitter, receipt variability, evaluation delays and feedback. All modeled loss is "
              "denial or supersession. Self changes compare modeled versus observed loss flags "
              "on each stream using its own scheduler. Do not infer task outcomes.")


if __name__=="__main__":
    print(json.dumps(report([Path(p) for p in sys.argv[1:]]),indent=2,sort_keys=True))
