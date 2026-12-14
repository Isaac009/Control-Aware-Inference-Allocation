"""B1 controlled single-grant exchange and repeated-denial stress test.

Each simulated potential outcome has an independent worker and renderer.
The GPU returns a common-width batch on follow-up captures. Times are injected.
"""
import argparse
import gzip
import json
import multiprocessing as mp
from pathlib import Path
import traceback

import numpy as np
import vla_adapter as va
from b0.paired import require
from b0.qualify import block as advance
from b1.common import manifest
from b1.contact import geometry, measure
from caia.inference import FrozenPolicy, save
from caia.probe import create, digest


def worker(conn):
    task = None
    try:
        while True:
            message = conn.recv()
            if message is None:
                break
            if message[0] == "load":
                _, index, meta, prefix, observation = message
                if task is not None:
                    task.close()
                task, actual = create(index, start=meta["start"])
                geom = geometry(task,index)
                require(dict(actual,geometry=geom)==meta,"roster mismatch")
                initial=task.snapshot()
                for j in range(5):
                    task.step(va.WAIT,render=j==4)
                task.restore(initial)
                for j,x in enumerate(prefix):
                    terminal=task.step(x["command"],render=j%5==4)
                    require(not terminal and va.arr_sha(task.state_vector())==x["state"],
                            f"divergent state {j}")
                    require(all(x[k]==v for k,v in measure(task,geom).items()),f"contact drift {j}")
                view=task.observe()
                require(va.fingerprint_tree(view)==observation,"different captured observation")
                snap=task.snapshot()
                conn.send(("loaded",view,snap.fingerprint,task.horizon))
            elif message[0] == "reset":
                _, old, last=message
                task.restore(snap)
                require(va.fingerprint_tree(task.observe())==observation,"snapshot input drift")
                conn.send(("ready",))
            else:
                _, chunk, tick=message
                last,steps=advance(task,old,chunk,last,tick)
                old=chunk
                finished=steps[-1]["done"] or task.t>=task.horizon
                conn.send(("steps",steps,None if finished else task.observe()))
    except Exception:
        conn.send(("error",traceback.format_exc()))
        raise
    finally:
        if task is not None:
            task.close()


def read(c, tag):
    if not c.poll(140):
        raise TimeoutError(tag)
    v=c.recv()
    if v[0]!=tag:
        raise RuntimeError(v[1])
    return v


def setup(conns,row,roster,record):
    d=row["ledger"][record["index"]]
    q,group=d["pending"],d["batches"][0]
    a,b=record["grant"],record["swap_in"]
    require(a in group and b in d["denied"] and len(group)==record["size"],"bad assignment")
    views,info,old,last={},[],[],[]
    def load(k):
        i,w=int(k),q[k]["window"]
        return ("load",(i+row["block"])%4,roster[i],row["robots"][i]["steps"][:5*w],
                q[k]["observation"])
    peers=[k for k in group if k!=a]
    for c,k in zip(conns,peers):
        c.send(load(k))
    for c,k in zip(conns,peers):
        views[k]=read(c,"loaded")[1]
    for n,c in enumerate(conns):
        c.send(load((a,b)[n//3]))
    for n,c in enumerate(conns):
        _,view,source,horizon=read(c,"loaded")
        k=(a,b)[n//3]
        if n%3:
            require(info[-1]["source"]==source,"focal snapshot mismatch")
            continue
        i,w=int(k),q[k]["window"]
        views[k]=view
        prev=row["robots"][i]["requests"][w-2] if w>1 else None
        require(prev is None or prev["installed"],"missing old buffer")
        old.append(row["initial"][i] if w==1 else prev["actions"])
        last.append(row["robots"][i]["steps"][5*w-1]["command"])
        info.append(dict(client=k,task=roster[i]["name"],start=roster[i]["start"],w=w,
                         observation=q[k]["observation"],source=source,horizon=horizon))
    return q,group,views,info,old,last


def simulate(policy,conns,row,roster,rec,index,out):
    q,group,obs,info,old,last=setup(conns,row,roster,rec)
    a,b=rec["grant"],rec["swap_in"]
    pos=group.index(a)
    save(out/f"case_{index}.json",dict(record=rec,clients=info,group=group,position=pos))
    for draw in range(4):
        for n,c in enumerate(conns):
            c.send(("reset",old[n//3],last[n//3]))
        for c in conns:
            read(c,"ready")
        def tape(i,offset):
            return va.noise_key(8123,index,draw,int(info[i]["client"]),info[i]["w"]+offset)
        proposals,services=[],[]
        for i,members in enumerate((group,[b if k==a else k for k in group])):
            keys=[tape(i,0) if j==pos else q[k]["key"] for j,k in enumerate(members)]
            actions,timing=policy.sample([obs[k] for k in members],keys)
            proposals.append(actions)
            services.append(dict(members=members,keys=keys,timing=timing,actions=actions.tolist()))
        require(all(np.array_equal(proposals[0][j],proposals[1][j]) for j in range(len(group)) if j!=pos),
                "peer changed action")
        histories=[[] for _ in conns]
        fresh=draw%3
        views=[obs[a]]*3+[obs[b]]*3
        offset=0
        while any(v is not None for v in views):
            active=[n for n,v in enumerate(views) if v is not None]
            keys=[tape(n//3,offset) for n in range(6)]
            if offset:
                chunks,_=policy.sample([v if v is not None else obs[a] for v in views],keys)
            for n in active:
                who=n//3
                denied_for=(n-fresh)%3
                if offset<denied_for:
                    chunk,tick=None,None
                elif offset:
                    chunk,tick=chunks[n],3
                else:
                    chunk,tick=proposals[who][pos],rec["ticks"][who]
                conns[n].send(("step",chunk,tick))
                histories[n].append(dict(w=info[who]["w"]+offset,key=keys[n],
                    observation=va.fingerprint_tree(views[n]),tick=tick,
                    actions=chunk.tolist() if chunk is not None else None))
            for n in active:
                _,steps,views[n]=read(conns[n],"steps")
                histories[n][-1]["steps"]=steps
            offset+=1
        ordered=[histories[i+(fresh+arm)%3] for i in (0,3) for arm in range(3)]
        result=dict(index=index,draw=draw,services=services,grant_position=fresh,histories=ordered,
                    outcomes=[int(h[-1]["steps"][-1]["done"]) for h in ordered])
        with gzip.open(out/f"case_{index}_draw_{draw}.json.gz","xt",encoding="utf-8") as stream:
            json.dump(result,stream,allow_nan=False,separators=(",",":"))
        print("case",index,"draw",draw,"complete",flush=True)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("out",type=Path)
    p.add_argument("--fleet",type=Path,required=True)
    p.add_argument("--screen",type=Path,required=True)
    args=p.parse_args()
    root,out=args.fleet,args.out
    chosen=json.loads(args.screen.read_text())["pilot"]
    require(chosen,"no supported pairs")
    out.mkdir(parents=True,exist_ok=False)
    meta=manifest()
    require(meta["settings"]==json.loads((root/"manifest.json").read_text())["settings"],
            "changed runtime")
    save(out/"manifest.json",dict(meta,screen_sha256=digest(args.screen),records=chosen,
                                   draws=4,continuation=3,timing="injected",denial_windows=[1,2]))
    policy=FrozenPolicy()
    ctx=mp.get_context("spawn")
    conns,procs=[],[]
    try:
        for i in range(6):
            c,peer=ctx.Pipe()
            proc=ctx.Process(target=worker,args=(peer,),daemon=True)
            proc.start()
            peer.close()
            conns.append(c)
            procs.append(proc)
        for i,rec in enumerate(chosen):
            path=root/(rec["name"]+".json")
            require(digest(path)==rec["sha256"],"changed trial")
            row=json.loads(path.read_bytes())
            roster=json.loads((root/f'clients_{rec["block"]}.json').read_bytes())
            print("replaying",i,rec["name"],flush=True)
            simulate(policy,conns,row,roster,rec,i,out)
    finally:
        for c in conns:
            try:
                c.send(None)
            except OSError:
                pass
        for proc in procs:
            proc.join(4)
            if proc.is_alive():
                proc.terminate()
                proc.join(3)


if __name__=="__main__":
    main()
