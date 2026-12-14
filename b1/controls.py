"""Check repeated contact observations and archived B0 command/state provenance."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from b1.contact import classify, TARGETS


def report(root):
    ref=Path("runs/b0_controls_001/reference.json").read_bytes()
    meta=json.loads((root/"manifest.json").read_bytes())
    if meta["source"]!=sha256(ref).hexdigest():
        raise ValueError("changed control source")
    tasks=[]
    for i,r in enumerate(json.loads(ref)):
        data=json.loads((root/f"task_{i}.json").read_text())
        a,b=data["traces"]
        geo=data["geometry"]
        obs=[w["observation"] for w in r["windows"]]
        steps=[s for w in r["windows"] for s in w["steps"]]
        if geo["body"]!=TARGETS[i] or a!=b or data["observations"]!=[obs,obs] or len(steps)!=len(a):
            raise ValueError("nonrepeatable reference")
        separation={"positive":[],"nonpositive":[]}
        for rec,s in zip(a,steps):
            if (rec["state"]!=s["state"] or rec["t"]!=s["t"] or rec["grip"]!=s["command"][6] or
                    classify(geo,rec["pairs"])!=rec["mask"]):
                raise ValueError("state or contact mismatch")
            separation["positive" if rec["grip"]>0 else "nonpositive"].append(abs(rec["fingers"][0]-rec["fingers"][1]))
        masks=[x["mask"] for x in a]
        tasks.append(dict(name=geo["body"],steps=len(a),observations=len(obs),
            target=sum(bool(m) for m in masks),both=masks.count(3),clear=masks.count(0),
            sustained=sum(all(masks[k-2:k+1]) for k in range(2,len(a))),
            median_finger_joint_separation={k:median(v) if v else None for k,v in separation.items()}))
    return dict(passed=len(tasks)==4 and all(t["sustained"] and t["clear"] for t in tasks),
                tasks=tasks,passes=2,scope="Each path replays the four interleaved B0 reference tasks. "
                "Finger contact is sampled once per control step.")


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("root",type=Path)
    print(json.dumps(report(parser.parse_args().root),indent=2))
