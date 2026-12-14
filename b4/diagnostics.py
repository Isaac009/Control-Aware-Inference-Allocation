"""Exploratory after process 3. Check composition of service-speed groups."""
from pathlib import Path
from statistics import median
import json
import sys

from b0.control import TTL
from b4.measure import THRESHOLD
from b4.plan import MODES,PHASES


def outliers(groups,measure,paths):
    """Reviewer challenge after collection. Omit complete matched groups for sensitivity only."""
    calls=[]
    excluded=set()
    for name,c in measure["cells"].items():
        root=paths[c["repeat"]-1]
        for m in MODES:
            row=json.loads((root/f'b{c["block"]}_n6_{c["phase"]}_{m}.json').read_bytes())
            for d in row["ledger"]:
                if d.get("service",{}).get("total_ns",0)<TTL:
                    continue
                excluded.add(name)
                clients=[[int(k),d["pending"][k]["window"]] for k in d["batches"][0]]
                calls.append(dict(cell=name,arm=m,service=d["service"],requests=clients,
                    supersessions=[[x["request"]["robot"],x["request"]["window"]]
                        for x in row["ledger"] if x["kind"]=="superseded"],
                    overruns=groups[name][m]["overruns"],
                    actual_guard_changes=groups[name][m]["actual_changed_first_batch"]))
    remaining={}
    for label in ("fast","slow","all"):
        keys=[k for k,c in measure["cells"].items() if k not in excluded and
              (label=="all" or label==c["speed"])]
        if keys:
            remaining[label]={m:100*sum(groups[k][m]["loss"] for k in keys)/
                              sum(groups[k][m]["issued"] for k in keys) for m in MODES}
    return dict(calls_at_least_one_period=calls,omitted=sorted(excluded),loss_pct=remaining,
                scope="Post-acquisition review only. Remove every arm in cells with a live call "
                      "lasting at least 250 ms. The primary analysis retains every trial.")


def report(groups,measure,paths):
    by_phase={}
    for pattern in PHASES:
        for speed in ("fast","slow"):
            subset={k:c for k,c in measure["cells"].items() if
                    c["phase"]==pattern and c["speed"]==speed}
            summary=by_phase[pattern+"_"+speed]=dict(
                cells=len(subset),blocks=sorted({c["block"] for c in subset.values()}),
                processes=sorted({c["repeat"] for c in subset.values()}),arms={})
            if not subset:
                continue
            for arm in MODES:
                rows=[groups[name][arm] for name in subset]
                n=sum(row["issued"] for row in rows)
                lost=sum(row["loss"] for row in rows)
                summary["arms"][arm]=dict(issued=n,loss=lost,loss_pct=100*lost/n)
    stability={}
    for title in ("fast","slow","all"):
        records=[]
        for k,c in measure["cells"].items():
            if c["speed"]!=title and title!="all":
                continue
            later=[v for m in c["arms"][1:] for v in measure["trials"][k+"_"+m]["probe_ns"]]
            records.append((c["pre_ns"],median(later),c["triple_ns"]))
        entry=stability[title]=dict(cells=len(records))
        for i,name in enumerate(("pre","later15","live_triples")):
            values=[r[i] for r in records if r[i] is not None]
            entry[name]=dict(n=len(values),median_ns=median(values) if values else None,
                fast=sum(v<THRESHOLD for v in values),
                same_side=sum((r[0]<THRESHOLD)==(r[i]<THRESHOLD)
                              for r in records if r[i] is not None))
    return dict(phase_by_speed=by_phase,stability=stability,outliers=outliers(groups,measure,paths),
        scope="Exploratory after process 3. Cells carry their original pre-group label. "
              "Later calls and live width-three service can depend on scheduling. "
              "Live triples include the entire trial, including after the first exit. "
              "Within-cell median first, then median across available cells. "
              "Sparse or missing combinations cannot establish a service-speed effect.")


if __name__=="__main__":
    folder=Path(sys.argv[1])
    inputs=[json.loads((folder/(name+".json")).read_bytes()) for name in ("groups","measure")]
    if len(sys.argv)!=6:
        raise ValueError("supply report folder and all four recorded processes")
    print(json.dumps(report(*inputs,[Path(x) for x in sys.argv[2:]]),indent=2,sort_keys=True,allow_nan=False))
