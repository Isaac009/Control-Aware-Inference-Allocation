"""Paced engineering workloads. Clients own their simulation clock and EGL context.

There is no task outcome selection here. Failure to get a response by buffer
expiry ends that simulated client's trial, and is retained in the ledger.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import multiprocessing as mp
from pathlib import Path
from queue import Empty, Queue
from time import monotonic_ns as clock, sleep
import traceback

import vla_adapter as va
from caia import batching
from caia.inference import FrozenPolicy, save
from caia.live import DT, WINDOW, wait_until
from caia.opportunities import report
from caia.probe import create, manifest, digest

RETURN_NS = 2_000_000
PLANNING_NS = 500_000


def receive(conn):
    msg = conn.recv()
    return clock(), msg


def trial(task, number, conn, receiver, old, t0, windows):
    steps, requests = [], []
    reason = "complete"
    for w in range(windows+1):
        start = t0+w*WINDOW*DT
        wait_until(start)
        if w:
            observed=clock()
            obs=task.observe()
            key=va.noise_key(1217,number,w)
            sent=clock()
            conn.send(("request", dict(robot=number,window=w,capture=start,key=key,
                                      observed=observed,sent=sent),obs))
            response=receiver.submit(receive,conn)
        used=None
        done=False
        for j in range(WINDOW):
            boundary=start+j*DT
            wait_until(boundary)
            if w and used is None and response.done():
                ready,new=response.result()
                if ready<boundary:
                    used=j
            if used is not None:
                command=new[j]
            else:
                command=old[j+(WINDOW if w else 0)]
            before=clock()
            done=task.step(command, render=j==WINDOW-1)
            after=clock()
            steps.append(dict(w=w,j=j,latch=boundary,begin=before,end=after,
                              time_s=float(task.data.time),fresh=used is not None,
                              command=command.tolist(),state=va.arr_sha(task.state_vector())))
            if done:
                break
        if w:
            expiry=start+WINDOW*DT
            if not done and not response.done():
                wait_until(expiry)
            available=response.done()
            # Collect even expired results for accounting. Never execute past expiry.
            ready,new=response.result(timeout=40)
            late=(not done and not available) or ready>=expiry
            requests.append(dict(window=w,capture=start,observed=observed,sent=sent,ready=ready,
                                 expiry=expiry,late=late,used=used,actions=new.tolist(),key=key))
            if late and not done:
                reason="expired"
                break
            old=new
        if done:
            reason="terminal"
            break
    return dict(robot=number,t0=t0,reason=reason,steps=steps,requests=requests)


def client(num,conn,windows):
    task=None
    try:
        task,meta=create(num%4, start=3+num//4)
        snap=task.snapshot()
        # Warm both step paths before re-establishing the initial state.
        for k in range(5):
            task.step(va.WAIT,render=k==4)
        task.restore(snap)
        conn.send(("init",meta,task.observe()))
        with ThreadPoolExecutor(max_workers=1) as receiver:
            while True:
                cmd=conn.recv()
                if cmd is None:
                    break
                task.restore(snap)
                start,initial=cmd
                result=trial(task,num,conn,receiver,initial,start,windows)
                conn.send(("end",result))
    except Exception:
        conn.send(("error",traceback.format_exc()))
        raise
    finally:
        if task is not None:
            task.close()


def read_requests(number,conn,inbox):
    # Drain the pipe while the GPU is busy. A slow send must not stall physics.
    try:
        while True:
            msg=conn.recv()
            inbox.put((clock(),number,msg))
            if msg[0]!="request":
                return
    except Exception:
        inbox.put((clock(),number,("error",traceback.format_exc())))


def run_trial(conns,policy,initial,profile,spacing,wait_ns,windows):
    n=len(conns)
    inbox=Queue()
    pending={}
    ledger=[]
    ended=[]
    base=clock()+300_000_000
    with ThreadPoolExecutor(max_workers=n) as readers:
        for i,c in enumerate(conns):
            c.send((base+i*spacing,initial[i]))
            readers.submit(read_requests,i,c,inbox)
        while len(ended)<n:
            while True:
                try:
                    arrival,i,msg=inbox.get(timeout=40 if not pending else 0)
                except Empty:
                    if not pending:
                        raise TimeoutError("missing client request")
                    break
                if msg[0]=="end":
                    ended.append(msg[1])
                    if len(ended)==n:
                        break
                elif msg[0]=="request":
                    if i in pending:
                        raise RuntimeError("overlapping request")
                    pending[i]=(arrival,msg[1],msg[2])
                else:
                    raise RuntimeError(msg[1])
            if not pending:
                continue
            now=clock()
            requests=[batching.Request(str(i),arrival,info["capture"]+WINDOW*DT-1-RETURN_NS)
                      for i,(arrival,info,_) in pending.items()]
            plan=batching.plan_batches(requests,now_ns=now,duration_ns=profile,
                                       gpu_free_ns=now+PLANNING_NS,max_wait_ns=wait_ns)
            if plan[0].start_ns>now+PLANNING_NS:
                sleep(min(.0005,(plan[0].start_ns-now)/1e9))
                continue
            batches=[[int(r.request_id) for r in b.requests] for b in plan]
            selected=batches[0]
            row=dict(decision=now,pending={i:dict(info,enqueued=arrival) for i,(arrival,info,_) in pending.items()},
                     batches=batches,finishes=[b.finish_ns for b in plan],on_time=all(b.on_time for b in plan))
            values,timing=policy.sample([pending[i][2] for i in selected],
                                        [pending[i][1]["key"] for i in selected])
            row["service"]=timing
            for i,a in zip(selected,values):
                conns[i].send(a)
                del pending[i]
            row["sent"]=clock()
            ledger.append(row)
    return dict(clients=n,windows=windows,spacing_ns=spacing,wait_ns=wait_ns,base=base,
                ledger=ledger,robots=sorted(ended,key=lambda x:x["robot"]),initial=initial.tolist())


def main():
    p=argparse.ArgumentParser()
    p.add_argument("output",type=Path)
    p.add_argument("--profile",type=Path,required=True)
    p.add_argument("--windows",type=int,default=12)
    p.add_argument("--clients",type=int,nargs="+",default=[1,2,4,6])
    args=p.parse_args()
    out=args.output
    out.mkdir(parents=True,exist_ok=False)
    timing=report(args.profile)
    profile={r["size"]:r["frozen_p95_ns"] for r in timing["service"]}
    if sorted(profile)!=list(range(1,max(profile)+1)) or max(args.clients)>max(profile):
        raise ValueError("profile every compatible size up to fleet size")
    source=json.loads((args.profile/"manifest.json").read_text())
    current=manifest()
    for key in ("XLA_FLAGS","MUJOCO_GL","CAIA_CKPT"):
        if source["settings"][key]!=current["settings"][key]:
            raise ValueError("profile mismatch: "+key)
    save(out/"manifest.json",dict(current,period_ns=DT,windows=args.windows,clients=args.clients,
         profile_ns=profile,timing_sha256=digest(args.profile/"timing.jsonl"),planning_ns=PLANNING_NS,
         return_ns=RETURN_NS))
    ctx=mp.get_context("spawn")
    processes=[]
    conns=[]
    obs=[]
    metadata=[]
    try:
        policy=FrozenPolicy()
        for i in range(max(args.clients)):
            server,robot=ctx.Pipe()
            proc=ctx.Process(target=client,args=(i,robot,args.windows),daemon=True)
            proc.start()
            robot.close()
            processes.append(proc)
            conns.append(server)
        for c in conns:
            if not c.poll(100):
                raise TimeoutError("robot setup")
            msg=c.recv()
            if msg[0]!="init":
                raise RuntimeError(msg[1])
            metadata.append(msg[1])
            obs.append(msg[2])
        save(out/"clients.json",metadata)
        print("workers ready",len(conns),flush=True)
        starts={}
        for n in range(1,max(args.clients)+1):
            starts[n],_=policy.sample(obs[:n],[va.noise_key(1217,i,0) for i in range(n)])
            print("warmed",n,flush=True)
        for n in args.clients:
            for spacing in ([0] if n==1 else [0,WINDOW*DT//n]):
                for wait in ([0] if n==1 else [0,5_000_000]):
                    name=f"n{n}_spacing{spacing}_wait{wait}"
                    result=run_trial(conns[:n],policy,starts[n],profile,spacing,wait,args.windows)
                    save(out/(name+".json"),result)
                    print(name,len(result["ledger"]),[r["reason"] for r in result["robots"]],flush=True)
    finally:
        for c in conns:
            try:
                c.send(None)
            except OSError:
                pass
        for proc in processes:
            proc.join(5)
            if proc.is_alive():
                proc.terminate()
                proc.join(5)


if __name__=="__main__":
    main()
