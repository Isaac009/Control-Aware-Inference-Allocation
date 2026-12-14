"""Generate the exploratory timing challenge from all optimistic shortfalls."""
import json
from pathlib import Path
from hashlib import sha256
from argparse import ArgumentParser
from b0.plan import shapes
from b0.control import TTL
from b1.calibration import dispatches


def schedule(event, fast):
    pending = event["pending"]
    if len(pending)!=4 or len(event["denied"])!=1 or list(map(len,event["batches"]))!=[3]:
        raise ValueError("unexpected exploratory queue")
    original=event["batches"][0]
    loser=event["denied"][0]
    ordered=sorted(pending,key=lambda k:(pending[k]["capture"],pending[k]["enqueued"],k))
    residual={k:v["capture"]+TTL-event["decision"] for k,v in pending.items()}
    candidates=[]
    for sizes in shapes(4):
        if len(sizes)==1:
            continue
        finish=pos=0
        groups=[]
        margins=[]
        for n in sizes:
            finish+=fast["profile_ns"][str(n)]
            batch=ordered[pos:pos+n]
            groups.append(batch)
            margins.extend(residual[k]-finish for k in batch)
            pos+=n
        candidates.append((-min(margins),len(sizes),sizes,groups))
    return dict(original=[original],exchange=[[loser]+original[1:]],joint=[ordered],
                split=min(candidates)[-1])


def build(root,folder):
    source = json.loads((folder/"scarcity.json").read_bytes())
    fleet=json.loads((folder/"fleet.json").read_bytes())
    profiles=json.loads((folder/"profiles.json").read_bytes())["profiles"]
    selected=[]
    for name,trial in sorted(source["workloads"].items()):
        blob=(root/(name+".json")).read_bytes()
        h=sha256(blob).hexdigest()
        if h!=fleet["sha256"][name+".json"]:
            raise ValueError("changed fleet")
        row=json.loads(blob)
        for info in trial["before"]:
            if info["models"]["fast"]["shortfall"]:
                d=row["ledger"][info["index"]]
                selected.append(dict(name=name,block=row["block"],index=info["index"],sha256=h,
                                schedules=schedule(d,profiles["fast"])))
    orig=Path("runs/b1_fleet_001")
    bins={str(i):[] for i in range(1,7)}
    for path in sorted(orig.glob("b*.json")):
        for r in dispatches(json.loads(path.read_bytes())):
            bins[str(r.size)].append(r.service_ns)
    median=dict(profile_ns={k:sorted(v)[(len(v)-1)//2] for k,v in bins.items()},
                planning_ns=profiles["original"]["planning_ns"],return_ns=profiles["original"]["return_ns"])
    return dict(selected=selected,profiles=dict(median=median),order=["original","exchange","joint","split"],
                repeats=12,planning=500000,protocol=sha256((folder/"CHALLENGE.md").read_bytes()).hexdigest())


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("folder",type=Path)
    p=parser.parse_args()
    print(json.dumps(build(p.root,p.folder),indent=2,sort_keys=True))
