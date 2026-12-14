"""Reconcile all timing trials against the premeasurement list of tight queues."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

from b0.control import PERIOD, TTL
from b1.paired_audit import check
from b1.probe_audit import chunk_hash, values


def measure(data,row,rec,plan):
    check(data["case"]==rec and len(data["samples"])==48,"case or plan drift")
    d=row["ledger"][rec["index"]]
    pending=d["pending"]
    remaining={k:r["capture"]+TTL-d["decision"] for k,r in pending.items()}
    original=rec["schedules"]["original"][0]
    check(d["batches"]==[original] and set(pending)-set(original)==set(d["denied"]),
          "source schedule changed")
    outputs=data["outputs"]
    for h,x in outputs.items():
        check(chunk_hash(x)==h, "action digest mismatch")
    background=data["background"]
    check(len(background)==6 and all(0<=c["overruns"]<=c["ticks"] and c["ticks"]>0
                                   for c in background), "missing load")
    order=plan["order"]
    start=data["start"]+5*PERIOD
    results={k:dict(margins_ns=[],per_client={},changes=0,comparisons=0,
                    max_abs_change=0.,identical_live=0,live_checks=0) for k in order}
    used=set()
    for rep in range(12):
        trials=data["samples"][4*rep:4*rep+4]
        base=next(t["receipts"] for t in trials if t["plan"]=="original")
        for trial,label in zip(trials,order[rep%4:]+order[:rep%4],strict=True):
            check(trial["plan"]==label and trial["rep"]==rep and start<=trial["start"],
                  "unexpected sequence")
            raw=trial["receipts"]
            groups=rec["schedules"][label]
            check([c["members"] for c in trial["calls"]]==groups and
                  set(raw)=={x for group in groups for x in group}, "changed plan membership")
            start=trial["start"]
            for call in trial["calls"]:
                service=call["service"]
                check(start<=service["start_ns"]<service["finish_ns"] and
                      service["finish_ns"]-service["start_ns"]==service["total_ns"]==
                      sum(service[k+"_ns"] for k in ("transform","sample","decode")) and
                      all(raw[x]["at"]>=service["finish_ns"] for x in call["members"]),
                      "invalid service chronology")
                start=service["finish_ns"]
            start=max(v["at"] for v in raw.values())
            gaps={k:remaining[k]-(v["at"]-trial["start"]+plan["planning"]) for k,v in raw.items()}
            result=results[label]
            result["margins_ns"].append(min(gaps.values()))
            for k,v in raw.items():
                result["per_client"].setdefault(k,[]).append(gaps[k])
                h=v["sha256"]
                used.add(h)
                check(h in outputs, "missing chunk")
                if k in base:
                    if label=="original":
                        y=row["robots"][int(k)]["requests"][pending[k]["window"]-1]
                        check(y["key"]==pending[k]["key"] and
                              y["observation"]==pending[k]["observation"], "changed request")
                        result["live_checks"]+=1
                        result["identical_live"]+=chunk_hash(y["actions"])==h
                    else:
                        b=base[k]["sha256"]
                        result["comparisons"]+=1
                        result["changes"]+=b!=h
                        gap=max(abs(x-y) for x,y in zip(values(outputs[h]),values(outputs[b])))
                        result["max_abs_change"]=max(result["max_abs_change"],gap)
    check(used==set(outputs), "unaccounted action values")
    for label,result in results.items():
        m=result["margins_ns"]
        result.update(passes=sum(x>0 for x in m),minimum=min(m),median=median(m),maximum=max(m),
                      denied_client_passes=sum(x>0 for x in result["per_client"].get(d["denied"][0],[])))
    return dict(name=rec["name"],index=rec["index"],block=rec["block"],denied=d["denied"][0],
                schedules=rec["schedules"],plans=results,remaining_ns=remaining,
                ticks=sum(x["ticks"] for x in background),overruns=sum(x["overruns"] for x in background))


def report(root,fleet,plans):
    raw=plans.read_bytes()
    design=json.loads(raw)
    meta=json.loads((root/"manifest.json").read_bytes())
    base=json.loads((fleet/"manifest.json").read_bytes())
    matched=meta["settings"]["CUDA_VISIBLE_DEVICES"]==base["settings"]["CUDA_VISIBLE_DEVICES"]
    check(meta["plans"]==sha256(raw).hexdigest() and design["repeats"]==12 and
          design["planning"]==500000 and meta["matched_device"]==matched and
          design["order"]==["original","exchange","joint","split"],"bad experiment")
    check(len(list(root.glob("queue_*.json")))==len(design["selected"]),"missing queue")
    rows=[]
    for i,x in enumerate(design["selected"]):
        blob=(fleet/(x["name"]+".json")).read_bytes()
        check(sha256(blob).hexdigest()==x["sha256"],"source changed")
        data=json.loads((root/f"queue_{i}.json").read_bytes())
        rows.append(measure(data,json.loads(blob),x,design))
    totals={}
    for label in design["order"]:
        cells=[r["plans"][label] for r in rows]
        metrics=("passes","changes","comparisons","identical_live","live_checks","denied_client_passes")
        totals[label]={k:sum(c[k] for c in cells) for k in metrics}
        totals[label].update(attempts=12*len(cells),max_abs_change=max(c["max_abs_change"] for c in cells))
    return dict(matched_device=matched, gpu=meta["gpu"],totals=totals,cases=rows,
                background={k:sum(r[k] for r in rows) for k in ("ticks","overruns")},
                scope="Recreated service on the six fast shortfalls. A pass requires positive minimum slack "
                      "for the proposed members. The original and exchange serve three, joint and split four. "
                      "Action comparisons use the original plan in the same repetition. These descriptive "
                      "timings do not change the preregistered selection or identify task effects.")


if __name__=="__main__":
    p=ArgumentParser()
    for arg in ("root","fleet","plans"):
        p.add_argument(arg,type=Path)
    a=p.parse_args()
    print(json.dumps(report(a.root,a.fleet,a.plans),sort_keys=True,indent=2,allow_nan=False))
