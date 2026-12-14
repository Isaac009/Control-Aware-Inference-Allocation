"""Post-screen repeated timing on the tight queues. No task labels."""
from argparse import ArgumentParser
import json
import multiprocessing as mp
from pathlib import Path
from time import monotonic_ns as clock

import vla_adapter as va
from b0.control import PERIOD
from b0.paired import require
from b1.challenge import initialize, read, worker
from b2.common import manifest
from caia.inference import FrozenPolicy, save
from caia.live import wait_until
from caia.probe import digest


def measure(policy, conns, source, record, design):
    path=source/(record["name"]+".json")
    require(digest(path)==record["sha256"],"changed trial")
    row=json.loads(path.read_bytes())
    event=row["ledger"][record["index"]]
    q=event["pending"]
    for i,c in enumerate(conns):
        c.send(("snapshot",row["robots"][i]["steps"],q.get(str(i))))
    obs={str(i):read(c,"snapshot")[0] for i,c in enumerate(conns)}
    require(all(va.fingerprint_tree(obs[k])==h["observation"] for k,h in q.items()),"input mismatch")
    start=clock()+150_000_000
    for c in conns:
        c.send(("stress",start))
    wait_until(start+5*PERIOD)
    samples,outputs=[],{}
    order=design["order"]
    for rep in range(design["repeats"]):
        shift=rep%len(order)
        for plan in order[shift:]+order[:shift]:
            calls=[]
            hashes={}
            chunks={}
            t0=clock()
            for group in record["schedules"][plan]:
                values,service=policy.sample([obs[k] for k in group],[q[k]["key"] for k in group])
                for k,y in zip(group,values):
                    conns[int(k)].send(y)
                    chunks[k]=y
                calls.append(dict(members=group,service=service))
            receipts={}
            for k,value in chunks.items():
                t,h=read(conns[int(k)],"receipt")
                require(h==va.arr_sha(value),"response mismatch")
                receipts[k]=dict(at=t,sha256=h)
                if h not in outputs:
                    outputs[h]=value.tolist()
            samples.append(dict(start=t0,plan=plan,calls=calls,rep=rep,receipts=receipts))
    for c in conns:
        c.send(None)
    clients=[read(c,"end")[0] for c in conns]
    return dict(case=record,start=start,background=clients,outputs=outputs,samples=samples)


def main():
    p=ArgumentParser()
    p.add_argument("out",type=Path)
    p.add_argument("--fleet",type=Path,required=True)
    p.add_argument("--plans",type=Path,required=True)
    a=p.parse_args()
    design=json.loads(a.plans.read_bytes())
    require(design["protocol"]==digest(Path("paper2/b2/CHALLENGE.md")),"wrong plans")
    a.out.mkdir(parents=True,exist_ok=False)
    meta=manifest()
    base=json.loads((a.fleet/"manifest.json").read_bytes())
    ref=base["settings"]["CUDA_VISIBLE_DEVICES"]
    require(dict(meta["settings"],CUDA_VISIBLE_DEVICES=ref)==base["settings"],"runtime")
    policy=FrozenPolicy()
    require(policy.gpu.split(", ")[2:]==json.loads(Path("runs/b1_fleet_001/manifest.json").read_bytes())["gpu"].split(", ")[2:],"different device model or driver")
    save(a.out/"manifest.json",dict(meta,plans=digest(a.plans),gpu=policy.gpu,
        matched_device=ref==meta["settings"]["CUDA_VISIBLE_DEVICES"],device_plan=digest(Path("paper2/b2/DEVICE.md"))))
    ctx=mp.get_context("spawn")
    for block in sorted({r["block"] for r in design["selected"]}):
        conns,procs=[],[]
        try:
            for i in range(6):
                c,peer=ctx.Pipe()
                proc=ctx.Process(target=worker,args=(i,peer),daemon=True)
                proc.start()
                peer.close()
                conns.append(c)
                procs.append(proc)
            roster,obs=initialize(conns,block)
            require(list(roster)==json.loads((a.fleet/f"clients_{block}.json").read_bytes()),"roster drift")
            for size in range(1,5):
                policy.sample(obs[:size],[va.noise_key(5151,100+block,i,0) for i in range(size)])
            for j,rec in enumerate(design["selected"]):
                if rec["block"]!=block:
                    continue
                print("measuring",j,rec["name"],rec["index"],flush=True)
                data=measure(policy,conns,a.fleet,rec,design)
                save(a.out/f"queue_{j}.json",data)
                print("finished",j,flush=True)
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
