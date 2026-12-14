"""Paced B1. Reuse the frozen B0 controller, server and read-only policy."""
import argparse
import json
import multiprocessing as mp
from pathlib import Path
import traceback

import vla_adapter as va
from b0.fleet import simulate, trial
from b0.control import TTL, PERIOD
from b1.common import manifest
from b1.contact import geometry, measure
from caia.inference import FrozenPolicy, save
from caia.probe import create, digest


class ObservedTask:
    def __init__(self, task, geom):
        self.task = task
        self.geom = geom
        self.samples = []

    def __getattr__(self, key):
        return getattr(self.task, key)

    def step(self, action, render):
        terminal = self.task.step(action, render=render)
        self.samples.append(measure(self.task, self.geom))
        return terminal


def worker(i, conn):
    task = None
    try:
        while True:
            msg = conn.recv()
            if msg is None:
                break
            if msg[0] == "init":
                if task is not None:
                    task.close()
                block = msg[1]
                index = (i+block)%4
                task, meta = create(index, start=10+2*block+i//4)
                geom = geometry(task,index)
                snap = task.snapshot()
                for j in range(5):
                    task.step(va.WAIT,render=j==4)
                task.restore(snap)
                conn.send(("init",dict(meta,geometry=geom),task.observe()))
            else:
                task.restore(snap)
                view = ObservedTask(task,geom)
                result = simulate(view,i,100+block,conn,*msg[1:])
                for x,signals in zip(result["steps"],view.samples,strict=True):
                    x.update(signals)
                conn.send(("end",result))
    except Exception:
        conn.send(("error",traceback.format_exc()))
        raise
    finally:
        if task is not None:
            task.close()


def main():
    p=argparse.ArgumentParser()
    p.add_argument("out",type=Path)
    out=p.parse_args().out
    folder=Path("paper2/b1")
    cfg=json.loads((folder/"calibration.json").read_text())
    control=json.loads((folder/"controls.json").read_text())
    if not control["passed"]:
        raise ValueError("contact validation missing")
    windows=48
    out.mkdir(parents=True,exist_ok=False)
    policy=FrozenPolicy()
    m=manifest()
    if m["settings"]!=json.loads(Path("runs/b0_fleet_001/manifest.json").read_text())["settings"]:
        raise ValueError("runtime changed")
    save(out/"manifest.json",dict(m,gpu=policy.gpu,windows=windows,profile=cfg["profile"],modes=cfg["modes"],
          inputs={k:digest(folder/k) for k in ("PROTOCOL.md","calibration.json","controls.json","REVIEW.md")}))
    ctx=mp.get_context("spawn")
    conns,procs=[],[]
    try:
        for i in range(6):
            c,peer=ctx.Pipe()
            proc=ctx.Process(target=worker,args=(i,peer),daemon=True)
            proc.start()
            peer.close()
            procs.append(proc)
            conns.append(c)
        for block in range(3):
            for c in conns:
                c.send(("init",block))
            clients,obs=[],[]
            for c in conns:
                if not c.poll(120):
                    raise TimeoutError("worker setup")
                msg=c.recv()
                if msg[0]!="init":
                    raise RuntimeError(msg[1])
                clients.append(msg[1])
                obs.append(msg[2])
            save(out/f"clients_{block}.json",clients)
            initial={}
            for n in range(1,7):
                initial[n],_=policy.sample(obs[:n],[va.noise_key(5151,100+block,i,0) for i in range(n)])
                print("warmed",block,n,flush=True)
            for j in range(3):
                n=4+(block+j)%3
                phases = ["spread","groups"]
                if (block+j)%2:
                    phases.reverse()
                if not j:
                    phases.insert(0,"sync")
                offsets=dict(sync=[0]*n,spread=[i*TTL//n for i in range(n)],
                             groups=[0 if i<n//2 else PERIOD for i in range(n)])
                for phase in phases:
                    mode=cfg["modes"][f"{n}_{phase}"]
                    name=f"b{block}_n{n}_{phase}_{mode}"
                    row=trial(conns[:n],policy,initial[n],cfg["profile"],offsets[phase],mode,windows)
                    save(out/(name+".json"),dict(block=block,phase=phase,**row))
                    print(name,len(row["ledger"]),sum(len(d.get("denied",[])) for d in row["ledger"]),flush=True)
    finally:
        for c in conns:
            try:
                c.send(None)
            except OSError:
                pass
        for p in procs:
            p.join(4)
            if p.is_alive():
                p.terminate()
                p.join(3)


if __name__=="__main__":
    main()
