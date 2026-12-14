"""B4 paced clients, warm speed probes and causal denial history."""
from concurrent.futures import ThreadPoolExecutor
from queue import Queue, Empty
from time import monotonic_ns as clock
from caia.fleet import read_requests
from caia.live import wait_until
from b4.plan import MODES, admit, dispatch, schedule, design
import argparse
import json
import multiprocessing as mp
from pathlib import Path
import vla_adapter as va
from b0.control import PERIOD, TTL
from b0.paired import require
from b1.challenge import initialize, worker
from b2.common import manifest
from caia.inference import FrozenPolicy, save
from caia.probe import digest


def trial(conns, policy, initial, cfg, offsets, mode, windows):
    costs = {int(k):v for k,v in cfg["profile_ns"].items()}
    planning, tail = cfg["planning_ns"], cfg["return_ns"]
    inbox, pending, draining, ledger, results = Queue(), {}, {}, [], []
    latest = [0]*len(conns)
    streak = [0]*len(conns)
    closed, events, passes = set(), [], []
    wake = None
    base = clock()+300_000_000
    with ThreadPoolExecutor(max_workers=len(conns)) as readers:
        for i,c in enumerate(conns):
            c.send(("run",windows,base+offsets[i],initial[i]))
            readers.submit(read_requests,i,c,inbox)
        while len(results) < len(conns):
            # Drain all arrivals before choosing a batch. A drain message is
            # the reader's final event, so the main process collects its result.
            while True:
                if wake is not None:
                    arrival,i,msg = wake
                    wake = None
                else:
                    try:
                        arrival,i,msg = inbox.get(timeout=0 if pending or draining else 40)
                    except Empty:
                        break
                seen_ns = clock()
                if msg[0] in ("request", "drain"):
                    events.append(dict(kind=msg[0], robot=i, arrival=arrival, seen_ns=seen_ns,
                                       window=msg[1]["window"] if msg[0]=="request" else msg[1]))
                if msg[0] == "request":
                    latest[i] = msg[1]["window"]
                    info = dict(**msg[1], enqueued=arrival)
                    k = str(i)
                    if k in pending:
                        # A complete additional window elapsed with no dispatch.
                        prev = pending.pop(k)[0]
                        if prev["capture"]+TTL > arrival:
                            raise ValueError("premature supersession")
                        conns[i].send((prev["window"],None))
                        streak[i] += 1
                        ledger.append(dict(kind="superseded", request=prev, decision=clock()))
                    pending[k] = (info,msg[2])
                elif msg[0] == "drain":
                    closed.add(i)
                    draining[i] = msg[1]
                else:
                    raise RuntimeError(msg[1])
            for i in list(draining):
                if str(i) not in pending:
                    conns[i].send((0,None))
                    if not conns[i].poll(30):
                        raise TimeoutError("worker drain")
                    msg = conns[i].recv()
                    if msg[0] != "end":
                        raise RuntimeError(msg[1])
                    results.append(msg[1])
                    del draining[i]
            if not pending:
                continue
            now = clock()
            q = {k:v[0] for k,v in pending.items()}
            until = dispatch(q,now,costs,planning,tail,mode,offsets,base,latest,closed,windows)
            batches = admit(q,now,costs,planning,tail,mode,streak) if until == now else None
            end = clock()
            passes.append(dict(begin=now, end=end, until=until, seen=len(events),
                               pending=sorted((v["robot"],v["window"]) for v in q.values())))
            if until > now:
                # A new event interrupts the wait. Do not poll stale input.
                try:
                    wake = inbox.get(timeout=max(0,(until-clock())/1e9))
                except Empty:
                    pass
                continue
            grant = {k for group in batches for k in group}
            denied = sorted(set(q)-grant)
            prior = streak.copy()
            for k in denied:
                streak[int(k)] += 1
                meta, _ = pending.pop(k)
                conns[int(k)].send((meta["window"],None))
            row = dict(kind="decision",prior_denials=prior,pending=q,decision=now,batches=batches,denied=denied)
            if batches:
                group = batches[0]
                actions, service = policy.sample([pending[k][1] for k in group],
                                                 [q[k]["key"] for k in group])
                row["service"] = service
                for k, a in zip(group, actions):
                    conns[int(k)].send((q[k]["window"],a))
                    streak[int(k)] = 0
                    del pending[k]
            row["sent"] = clock()
            ledger.append(row)
    finished_ns = clock()
    reservation_end = base+max(offsets)+(windows+1)*TTL
    wait_until(reservation_end)
    return dict(finished_ns=finished_ns, reservation_end=reservation_end, events=events, passes=passes,
                base=base, offsets=offsets, mode=mode, initial=initial.tolist(), ledger=ledger,
                robots=sorted(results,key=lambda x:x["robot"]))


def main():
    p=argparse.ArgumentParser()
    p.add_argument("out",type=Path)
    p.add_argument("--repeat",type=int,choices=(1,2,3,4),required=True)
    a=p.parse_args()
    out=a.out
    out.mkdir(parents=True,exist_ok=False)
    profiles=Path("paper2/b2/profiles.json")
    cfg=json.loads(profiles.read_bytes())["profiles"]["updated"]
    original=json.loads(Path("runs/b2_fleet_001/manifest.json").read_bytes())
    meta=manifest()
    require(meta["settings"]==original["settings"],"different device/runtime")
    files=("b4/__init__.py","b4/plan.py","b4/fleet.py")
    order_path=Path("paper2/b4/ORDER.json")
    require(json.loads(order_path.read_bytes())==json.loads(json.dumps(design())),"changed order")
    meta["b3_sources"]={str(f):digest(f) for f in sorted(Path("b3").glob("*.py"))}
    save(out/"manifest.json",dict(meta,windows=48,repeat=a.repeat,modes=list(MODES),
        profiles={m:cfg for m in MODES}, b4_sources={f:digest(Path(f)) for f in files},
        input_hashes={"profiles.json":digest(profiles),"ORDER.json":digest(order_path),
                      "PROTOCOL.md":digest(Path("paper2/b4/PROTOCOL.md"))}))
    print("Loading frozen policy",flush=True)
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
        prev=None
        for b,phase,arms in schedule(a.repeat):
            if b!=prev:
                roster,obs=initialize(conns,b)
                save(out/f"clients_{b}.json",roster)
                keys=[va.noise_key(5151,100+b,i,0) for i in range(6)]
                for n in range(1,7):
                    policy.sample(obs[:n],keys[:n])
                initial,service=policy.sample(obs,keys)
                save(out/f"initial_{b}.json",dict(keys=keys,hashes=[va.fingerprint_tree(o) for o in obs],
                                                  service=service))
                prev=b
            offsets=[i*TTL//6 for i in range(6)] if phase=="spread" else [0]*3+[PERIOD]*3
            for order,version in enumerate(arms):
                # Same three initial observations and keys, never the trial trajectory.
                probe=[policy.sample(obs[:3],keys[:3])[1] for _ in range(5)]
                row=trial(conns,policy,initial,cfg,offsets,version,48)
                name=f"b{b}_n6_{phase}_{version}"
                record=dict(block=b,phase=phase,version=version,order=order,repeat=a.repeat,
                            initial_service=service,probe=probe,**row)
                (out/(name+".json")).write_text(json.dumps(record,separators=(",",":"),allow_nan=False)+"\n")
                print(name,len(row["ledger"]),flush=True)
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
