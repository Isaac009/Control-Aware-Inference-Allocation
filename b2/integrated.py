"""Integrated software-rendering and strict single-GPU control, separate from fleet labels."""
from argparse import ArgumentParser
import gzip
import json
import multiprocessing as mp
import os
from pathlib import Path
import traceback
from zipfile import ZipFile, ZIP_DEFLATED

import vla_adapter as va
from b0.paired import require
from b0.qualify import block
from b1.paired import read
from b1.contact import geometry, measure
from b2.feedback import service
from b2.common import manifest
from caia.inference import FrozenPolicy, save
from caia.probe import create, digest


def worker(conn, who, roster, prefix, old, first):
    task = None
    try:
        task,meta = create(who, start=roster["start"])
        geom = geometry(task,who)
        require(dict(meta,geometry=geom,observation=roster["observation"]) == roster,
                "changed nonvisual roster")
        initial = task.snapshot()
        for j in range(5):
            task.step(va.WAIT,render=j==4)
        task.restore(initial)
        for j,x in enumerate(prefix):
            done=task.step(x["command"],render=j%5==4)
            require(not done and va.arr_sha(task.state_vector())==x["state"] and
                    all(x[k]==v for k,v in measure(task,geom).items()),"native prefix mismatch")
        start=va.fingerprint_tree(task.observe())
        snap=task.snapshot()
        task.restore(snap)
        require(va.fingerprint_tree(task.observe())==start,"restore changed observation")
        last,steps=block(task,old,first["actions"],prefix[-1]["command"],first["tick"])
        require(steps==first["steps"],"initial grant drift")
        old=first["actions"]
        conn.send(("loaded",start,snap.fingerprint,steps,task.observe()))
        while True:
            chunk=conn.recv()
            if chunk is None:
                break
            last,steps=block(task,old,chunk,last,3)
            old=chunk
            conn.send(("steps",steps, None if steps[-1]["done"] else task.observe()))
    except Exception:
        conn.send(("error",traceback.format_exc()))
        raise
    finally:
        if task is not None:
            task.close()


def main():
    p=ArgumentParser()
    p.add_argument("out",type=Path)
    out=p.parse_args().out
    require(os.environ["CAIA_KERNELS"]=="strict" and os.environ["MUJOCO_GL"]=="osmesa" and
            os.environ["LP_NUM_THREADS"]=="1","wrong integrated runtime")
    out.mkdir(parents=True,exist_ok=False)
    src=Path("runs/b1_pairs_001")
    base=Path("runs/b1_fleet_001")
    client=src/"case_1.json"
    case=json.loads(client.read_bytes())
    record=case["record"]
    path=base/(record["name"]+".json")
    require(digest(path)==record["sha256"],"B1 changed")
    row=json.loads(path.read_bytes())
    draw=src/"case_1_draw_0.json.gz"
    ref=json.loads(gzip.decompress(draw.read_bytes()))["histories"]
    roster=json.loads((base/"clients_0.json").read_bytes())
    inputs=[client,path,draw,base/"clients_0.json",Path("paper2/b2/DEVICE.md"),Path("paper2/b2/FEEDBACK.md")]
    policy=FrozenPolicy()
    save(out/"manifest.json",dict(manifest(),gpu=policy.gpu,inputs={str(x):digest(x) for x in inputs}))
    ctx=mp.get_context("spawn")
    conns,procs=[],[]
    try:
        for lane in range(6):
            item=case["clients"][lane//3]
            i,w=int(item["client"]),item["w"]
            x=row["robots"][i]
            require(x["requests"][w-2]["installed"],"missing previous buffer")
            c,peer=ctx.Pipe()
            proc=ctx.Process(target=worker,args=(peer,i%4,roster[i],x["steps"][:5*w],
                        x["requests"][w-2]["actions"],ref[3*(lane//3)][0]),daemon=True)
            proc.start()
            peer.close()
            conns.append(c)
            procs.append(proc)
        states=[read(c,"loaded") for c in conns]
        views=[v[4] for v in states]
        records=[dict(loaded=[v[1] for v in states],snapshots=[v[2] for v in states],
                      steps=[v[3] for v in states])]
        for j in range(1,6):
            if not all(v is not None for v in views):
                break
            keys=[ref[3*(lane//3)][j]["key"] for lane in range(6)]
            f=out/f"step_{j}.zip"
            with ZipFile(f,"x",compression=ZIP_DEFLATED,compresslevel=2) as archive:
                result=service(policy,views,keys,list(range(6)),archive)
            actions,_=policy.sample(views,keys)
            for c,a in zip(conns,actions):
                c.send(a)
            states=[read(c,"steps") for c in conns]
            records.append(dict(service=result,archive=digest(f),keys=keys,
                observations=[va.fingerprint_tree(v) for v in views],tick=3,actions=actions.tolist(),
                steps=[v[1] for v in states]))
            print("integrated step",j,flush=True)
            views=[v[2] for v in states]
        save(out/"sham.json",records)
    finally:
        for c in conns:
            try:
                c.send(None)
            except OSError:
                pass
        for proc in procs:
            proc.join(5)
            if proc.is_alive():
                proc.terminate()
                proc.join(5)


if __name__=="__main__":
    main()
