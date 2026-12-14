"""Verify geometry identification and determinism on the isolated B0 qualification."""
import argparse
import json
from pathlib import Path
import vla_adapter as va
from caia.inference import FrozenPolicy, save
from caia.probe import create,digest
from b1.common import manifest
from b1.contact import geometry,measure


def run(out):
    out.mkdir(parents=True,exist_ok=False)
    src=Path("runs/b0_controls_001/reference.json")
    save(out/"manifest.json",dict(manifest(),source=digest(src)))
    # Match B0's policy initialization and four interleaved rendering contexts.
    policy=FrozenPolicy()
    refs=json.loads(src.read_bytes())
    contexts=[create(i,start=5) for i in range(4)]
    try:
        geoms=[geometry(t,i) for i,(t,m) in enumerate(contexts)]
        snaps=[t.snapshot() for t,m in contexts]
        results=[dict(geometry=geoms[i],client=m,traces=[[],[]],observations=[[],[]])
                 for i,(t,m) in enumerate(contexts)]
        for k in range(2):
            for (task,_),snap in zip(contexts,snaps):
                task.restore(snap)
            for h in range(max(len(r["windows"]) for r in refs)):
                for i,(task,_) in enumerate(contexts):
                    if h>=len(refs[i]["windows"]):
                        continue
                    w=refs[i]["windows"][h]
                    obs=va.fingerprint_tree(task.observe())
                    if obs!=w["observation"]:
                        raise ValueError(f"changed input at task {i} window {h} pass {k}")
                    results[i]["observations"][k].append(obs)
                    for j,x in enumerate(w["steps"]):
                        done=task.step(x["command"],render=j==4)
                        state=va.arr_sha(task.state_vector())
                        if state!=x["state"] or bool(done)!=x["done"]:
                            raise ValueError("state or terminal mismatch")
                        results[i]["traces"][k].append(dict(**measure(task,geoms[i]),t=task.t,state=state,grip=x["command"][6]))
        for i,result in enumerate(results):
            path,repeat=result["traces"]
            if path!=repeat:
                raise ValueError("nonrepeatable contact measurement")
            save(out/f"task_{i}.json",result)
            print(i,geoms[i]["body"],len(path),sum(bool(x["mask"]) for x in path),flush=True)
    finally:
        for task,_ in contexts:
            task.close()


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("out",type=Path)
    run(p.parse_args().out)
