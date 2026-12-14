"""Check software rendering plus strict inference as a separate offline condition."""
from argparse import ArgumentParser
from itertools import combinations
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from b2.feedback_audit import (_width, _digest, _json, _reference, _sham, _path_comparison,
                               _diff, _between, BASE, check)


def load(root,ref):
    meta=_json(root/"manifest.json")
    settings=meta["settings"]
    check(settings["MUJOCO_GL"]=="osmesa" and settings["LP_NUM_THREADS"]=="1"
          and settings["XLA_FLAGS"]=="--xla_gpu_deterministic_ops=true --xla_gpu_autotune_level=0",
          "wrong control runtime")
    for name,digest in meta["inputs"].items():
        check(_digest(Path(name))==digest, "input hash changed")
    rows=_json(root/"sham.json")
    initial=rows[0]
    check(all(x==ref[3*(i//3)][0]["steps"] for i,x in enumerate(initial["steps"])),
          "archived first grant changed")
    analysis=[]
    for j,row in enumerate(rows[1:],1):
        path=root/f"step_{j}.zip"
        check(_digest(path)==row["archive"] and row["keys"]==[ref[3*(i//3)][j]["key"] for i in range(6)],
              "archive or continuation noise changed")
        observed={i:{1:dict(observation=v,key=row["keys"][i])} for i,v in enumerate(row["observations"])}
        used=set()
        with ZipFile(path) as z:
            tensors=_width(z,"6",row["service"],used,observed)
            check(len(used)==len(z.namelist()) and set(z.namelist())==used,"unclaimed tensor")
        stable=all(_diff(y[0],y[k])["exact"] for y in (tensors["normalized"],tensors["decoded"]) for k in (1,2))
        adapter=tensors["adapter"]
        stable &= _diff(adapter,tensors["decoded"][0])["exact"] and _diff(adapter,np.asarray(row["actions"]))["exact"]
        replicas=all(_diff(a[i],a[i+j])["exact"] for a in
                     [v for k,v in tensors["inputs"].items() if k!="rng"]+[tensors["normalized"][0],adapter]
                     for i in (0,3) for j in (1,2))
        # Only the recorded adapter sample has a wall time. Sham control ticks are prescribed.
        row["timing"]=row["service"]["adapter_timing"]
        analysis.append((tensors,stable,replicas))
    check(len(analysis)==len(list(root.glob("step_*.zip"))),"wrong archive count")
    paths=_sham(rows,ref)
    within=_path_comparison((f"{i}-{j}",paths[i],paths[j]) for start in (0,3)
                            for i,j in combinations(range(start,start+3),2))
    prefix=all(len(initial[k])==6 and len(set(initial[k][i:i+3]))==1
               for k in ("loaded","snapshots") for i in (0,3))
    details=dict(followups=len(analysis),replicas=within,initial=prefix,
                 exact_calls=[x[1] for x in analysis],equal_lane_tensors=[x[2] for x in analysis],
                 reference_egl_observation_matches=sum(p[j]["observation"]==ref[(i//3)*3][j]["observation"]
                     for i,p in enumerate(paths) for j in (1,) if len(p)>j),
                 initial_observations=initial["loaded"],steps=sum(len(x["steps"]) for p in paths for x in p))
    details["passed"]=prefix and within["exact"] and len(analysis)==5 and details["steps"]==180 and all(
        x[1] and x[2] for x in analysis) and not any(p[-1]["steps"][-1]["done"] for p in paths)
    return meta,initial,paths,analysis,details


def report(a,b):
    check(a.resolve()!=b.resolve(),"distinct runs required")
    ref=_reference()[BASE.name]
    left,right=[load(f,ref) for f in (a,b)]
    for k in ("versions","settings","gpu","inputs","b0_sources","b1_sources","sha256"):
        check(left[0][k]==right[0][k],"runtime mismatch")
    prefix=left[1]==right[1]
    replicated=_path_comparison((str(i),x,y) for i,(x,y) in enumerate(zip(left[2],right[2],strict=True)))
    pairs=[_between(x[0],y[0]) for x,y in zip(left[3],right[3])]
    passed=prefix and replicated["exact"] and all(x[-1]["passed"] for x in (left,right)) and all(
            p["exact"] for p in pairs)
    return dict(passed=passed, gpu=left[0]["gpu"],prefix_exact=prefix,across=replicated,
                tensors=pairs,runs={a.name:left[4],b.name:right[4]},
                scope="Single-thread OSMesa and strict kernels. The initial grants are archived. "
                      "The five follow-ups use the new software views with fresh policy sampling. "
                      "Feedback control only. No live service calibration or task labels.")


if __name__=="__main__":
    p=ArgumentParser()
    p.add_argument("first",type=Path)
    p.add_argument("second",type=Path)
    a=p.parse_args()
    print(json.dumps(report(a.first,a.second),sort_keys=True,indent=2,allow_nan=False))
