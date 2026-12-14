"""Prospective timing comparison and repeated full-queue capacity probe."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import multiprocessing as mp
from pathlib import Path
from time import monotonic_ns as clock
import traceback

import numpy as np
import vla_adapter as va
from b0.control import PERIOD, TTL
from b0.fleet import simulate,trial
from b0.paired import require
from b1.common import manifest
from b1.contact import geometry,measure
from b1.fleet import ObservedTask
from caia.inference import FrozenPolicy, save
from caia.live import wait_until
from caia.probe import create,digest


def receive(conn):
    while True:
        value=conn.recv()
        at=clock()
        if value is None:
            return
        conn.send(("receipt",at,va.arr_sha(value)))


def worker(i,conn):
    task=None
    try:
        while True:
            msg=conn.recv()
            if msg is None:
                break
            if msg[0]=="init":
                if task is not None:
                    task.close()
                b=msg[1]
                index=(i+b)%4
                task,meta=create(index,start=10+2*b+i//4)
                geom=geometry(task,index)
                snap=task.snapshot()
                for j in range(5):
                    task.step(va.WAIT,render=j==4)
                task.restore(snap)
                conn.send(("init",dict(meta,geometry=geom),task.observe()))
            elif msg[0]=="run":
                task.restore(snap)
                view=ObservedTask(task,geom)
                result=simulate(view,i,100+b,conn,*msg[1:])
                for x,v in zip(result["steps"],view.samples,strict=True):
                    x.update(v)
                conn.send(("end",result))
            elif msg[0]=="snapshot":
                task.restore(snap)
                _,steps,header=msg
                commands=[s["command"] for s in steps]
                obs=None
                if header:
                    for j,x in enumerate(steps[:header["window"]*5]):
                        done=task.step(x["command"],render=j%5==4)
                        require(not done and va.arr_sha(task.state_vector())==x["state"],"snapshot drift")
                        require(all(x[k]==v for k,v in measure(task,geom).items()),"contact drift")
                    obs=task.observe()
                    require(va.fingerprint_tree(obs)==header["observation"],"input mismatch")
                task.restore(snap)
                conn.send(("snapshot",obs))
            else:
                start=msg[1]
                ticks,late,j=0,0,0
                with ThreadPoolExecutor(max_workers=1) as pool:
                    reader=pool.submit(receive,conn)
                    while not reader.done():
                        tick=start+ticks*PERIOD
                        wait_until(tick)
                        done=task.step(commands[j],render=j%5==4)
                        late+=int(clock()>tick+PERIOD)
                        ticks+=1
                        j+=1
                        if done or j>=len(commands):
                            task.restore(snap)
                            j=0
                    reader.result()
                conn.send(("end",dict(ticks=ticks,overruns=late)))
    except Exception:
        conn.send(("error",traceback.format_exc()))
        raise
    finally:
        if task is not None:
            task.close()


def read(conn,tag):
    if not conn.poll(120):
        raise TimeoutError(tag)
    msg=conn.recv()
    require(msg[0]==tag,str(msg[1])[:200] if msg[0]=="error" else "unexpected worker message")
    return msg[1:]


def initialize(conns,b):
    for c in conns:
        c.send(("init",b))
    return list(zip(*(read(c,"init") for c in conns)))


def probe(policy,conns,source,record):
    path=source/(record["name"]+".json")
    require(digest(path)==record["sha256"],"source changed")
    row=json.loads(path.read_bytes())
    d=row["ledger"][record["index"]]
    q=d["pending"]
    n=len(row["robots"])
    clients=conns[:n]
    for i,c in enumerate(clients):
        c.send(("snapshot",row["robots"][i]["steps"],q.get(str(i))))
    obs={str(i):read(c,"snapshot")[0] for i,c in enumerate(clients)}
    start=clock()+150_000_000
    for c in clients:
        c.send(("stress",start))
    wait_until(start+5*PERIOD)
    samples=[]
    outputs={}
    for rep in range(12):
        for mode in (("original","joint") if rep%2==0 else ("joint","original")):
            t0=clock()
            members=list(d["batches"][0])
            if mode=="joint":
                members.extend(k for k in q if k not in members)
            values,service=policy.sample([obs[k] for k in members],[q[k]["key"] for k in members])
            for k,value in zip(members,values):
                clients[int(k)].send(value)
            receipts={}
            for k,value in zip(members,values):
                at,h=read(clients[int(k)],"receipt")
                require(h==va.arr_sha(value),"receipt mismatch")
                receipts[k]=dict(at=at,sha256=h)
            if mode not in outputs:
                outputs[mode]=values.tolist()
            require(values.tolist()==outputs[mode],"unstable repeat")
            samples.append(dict(rep=rep,mode=mode,start=t0,service=service,receipts=receipts,members=members))
    for c in clients:
        c.send(None)
    background=[read(c,"end")[0] for c in clients]
    return dict(source=record["name"],samples=samples,outputs=outputs,background=background,start=start)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("out",type=Path)
    p.add_argument("--fleet",type=Path,required=True)
    p.add_argument("--evidence",type=Path,default=Path("paper2/b1"))
    a=p.parse_args()
    out=a.out
    out.mkdir(parents=True,exist_ok=False)
    tables=json.loads((a.evidence/"refit.json").read_bytes())
    original=json.loads((a.fleet/"manifest.json").read_bytes())
    cases=json.loads((a.evidence/"screen.json").read_bytes())["pilot"]
    meta=manifest()
    require(meta["settings"]==original["settings"],"different device/runtime")
    save(out/"manifest.json",dict(meta,windows=48,modes=tables["modes"],profiles=tables["profiles"],
         input_hashes={key:digest(a.evidence/key) for key in ("refit.json","screen.json","CHALLENGE.md")},
         probe_planning_ns=500000))
    policy=FrozenPolicy()
    ctx=mp.get_context("spawn")
    conns,procs=[],[]
    try:
        for i in range(6):
            c,child=ctx.Pipe()
            process=ctx.Process(target=worker,args=(i,child),daemon=True)
            process.start()
            child.close()
            conns.append(c)
            procs.append(process)
        for b in (3,4,5):
            roster,obs=initialize(conns,b)
            save(out/f"clients_{b}.json",roster)
            for n in range(1,7):
                initial,_=policy.sample(obs[:n],[va.noise_key(5151,100+b,i,0) for i in range(n)])
            for j,phase in enumerate(("spread","groups")):
                offsets=[i*TTL//6 for i in range(6)] if j==0 else [0]*3+[PERIOD]*3
                versions=["original","updated"]
                if (b+j)%2:
                    versions.reverse()
                for order,version in enumerate(versions):
                    row=trial(conns,policy,initial,tables["profiles"][version],offsets,tables["modes"]["6_"+phase],48)
                    name=f"b{b}_n6_{phase}_{version}"
                    save(out/(name+".json"),dict(block=b,phase=phase,version=version,order=order,**row))
                    print(name,len(row["ledger"]),flush=True)
        for b in (0,1,2):
            roster,_=initialize(conns,b)
            require(list(roster)==json.loads((a.fleet/f"clients_{b}.json").read_text()),"roster changed")
            for j,rec in enumerate(cases):
                if rec["block"]==b:
                    result=probe(policy,conns,a.fleet,rec)
                    save(out/f"probe_{j}.json",result)
                    print("probe",j,"complete",flush=True)
    finally:
        for c in conns:
            try:
                c.send(None)
            except OSError:
                pass
        for process in procs:
            process.join(4)
            if process.is_alive():
                process.terminate()
                process.join(4)


if __name__=="__main__":
    main()
