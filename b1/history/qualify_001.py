"""Verify geometry identification and determinism on the isolated B0 qualification."""
import argparse
import json
from pathlib import Path
import vla_adapter as va
from caia.inference import save
from caia.probe import create,digest
from b1.common import manifest
from b1.contact import geometry,measure


def run(out):
    out.mkdir(parents=True,exist_ok=False)
    src=Path("runs/b0_controls_001/reference.json")
    save(out/"manifest.json",dict(manifest(),source=digest(src)))
    for i,r in enumerate(json.loads(src.read_bytes())):
        task,meta=create(i,start=5)
        try:
            geom=geometry(task,i)
            snap=task.snapshot()
            rows=[]
            for k in range(2):
                task.restore(snap)
                path=[]
                for w in r["windows"]:
                    if va.fingerprint_tree(task.observe())!=w["observation"]:
                        raise ValueError("changed input")
                    for j,x in enumerate(w["steps"]):
                        done=task.step(x["command"],render=j==4)
                        state=va.arr_sha(task.state_vector())
                        if state!=x["state"] or bool(done)!=x["done"]:
                            raise ValueError("state or terminal mismatch")
                        path.append(dict(**measure(task,geom),t=task.t,state=state,grip=x["command"][6]))
                rows.append(path)
            if rows[0]!=rows[1]:
                raise ValueError("nonrepeatable contact measurement")
            save(out/f"task_{i}.json",dict(geometry=geom,client=meta,traces=rows))
            print(i,geom["body"],len(path),sum(bool(x["mask"]) for x in path),flush=True)
        finally:
            task.close()


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("out",type=Path)
    run(p.parse_args().out)
