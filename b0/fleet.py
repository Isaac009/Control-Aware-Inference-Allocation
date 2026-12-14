"""Paced simulation with explicit denials, hard expiry and continuing clients."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import multiprocessing as mp
from pathlib import Path
from queue import Queue, Empty
from time import monotonic_ns as clock, sleep
import traceback

import numpy as np
import vla_adapter as va
from caia.fleet import read_requests
from caia.inference import FrozenPolicy, save
from caia.live import wait_until
from caia.probe import create, digest
from b0.common import provenance
from b0.control import PERIOD, TTL, accept, select
from b0.plan import plan, wait_until as dispatch_time


def monitor(conn, responses):
    while True:
        seq, actions = conn.recv()
        responses[seq] = (clock(), actions)
        if seq == 0:
            break


def simulate(task, number, block, conn, windows, start, initial):
    old, last = initial, None
    requests, steps, received = [], [], {}
    done = False
    with ThreadPoolExecutor(max_workers=1) as pool:
        watcher = pool.submit(monitor, conn, received)
        for w in range(windows+1):
            cap = start+w*TTL
            wait_until(cap)
            if w:
                observed = clock()
                obs = task.observe()
                key = va.noise_key(5151, block, number, w)
                header = dict(robot=number, window=w, key=key, capture=cap, observed=observed,
                              observation=va.fingerprint_tree(obs), sent=clock())
                conn.send(("request", header, obs))
            latch, new = None, None
            for j in range(5):
                tick = cap+j*PERIOD
                wait_until(tick)
                if w and latch is None and w in received:
                    ready, answer = received[w]
                    if answer is not None and ready < tick and accept(w, w, ready, cap):
                        latch, new = j, answer
                if w:
                    source, action = select(old, new, j, latch, last)
                else:
                    source, action = "initial", initial[j]
                last = np.asarray(action, dtype=np.float64)
                begin = clock()
                done = task.step(last, render=j==4)
                end = clock()
                steps.append(dict(w=w, j=j, tick=tick, begin=begin, end=end,
                                  time=float(task.data.time), source=source, command=last.tolist(),
                                  state=va.arr_sha(task.state_vector()), done=bool(done)))
                if done:
                    break
            if w:
                if not done and w not in received:
                    wait_until(cap+TTL)
                old = None
                if w in received:
                    ready, answer = received[w]
                    if answer is not None and accept(w,w,ready,cap):
                        old = answer
                requests.append(dict(**header, used=latch, installed=old is not None))
            if done:
                break
        # Complete outstanding messages, including replies that arrived after expiry.
        conn.send(("drain", len(requests)))
        watcher.result(timeout=30)
        if sorted(received) != list(range(len(requests)+1)):
            raise ValueError("response sequence")
        for r in requests:
            ready, actions = received[r["window"]]
            r.update(ready=ready, actions=actions.tolist() if actions is not None else None)
    return dict(robot=number, start=start, steps=steps, requests=requests, terminal=bool(done))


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
                task, meta = create(i%4, start=6+2*block+i//4)
                snap = task.snapshot()
                for j in range(5):
                    task.step(va.WAIT, render=j==4)
                task.restore(snap)
                conn.send(("init", meta, task.observe()))
            else:
                task.restore(snap)
                result = simulate(task, i, block, conn, *msg[1:])
                conn.send(("end", result))
    except Exception:
        conn.send(("error", traceback.format_exc()))
        raise
    finally:
        if task is not None:
            task.close()


def trial(conns, policy, initial, cfg, offsets, mode, windows):
    costs = {int(k):v for k,v in cfg["profile_ns"].items()}
    planning, tail = cfg["planning_ns"], cfg["return_ns"]
    inbox, pending, draining, ledger, results = Queue(), {}, {}, [], []
    base = clock()+300_000_000
    with ThreadPoolExecutor(max_workers=len(conns)) as readers:
        for i,c in enumerate(conns):
            c.send(("run",windows,base+offsets[i],initial[i]))
            readers.submit(read_requests,i,c,inbox)
        while len(results) < len(conns):
            # Drain all arrivals before choosing a batch. A drain message is
            # the reader's final event, so the main process collects its result.
            while True:
                try:
                    arrival,i,msg = inbox.get(timeout=0 if pending or draining else 40)
                except Empty:
                    break
                if msg[0] == "request":
                    info = dict(**msg[1], enqueued=arrival)
                    k = str(i)
                    if k in pending:
                        # A complete additional window elapsed with no dispatch.
                        prev = pending.pop(k)[0]
                        if prev["capture"]+TTL > arrival:
                            raise ValueError("premature supersession")
                        conns[i].send((prev["window"],None))
                        ledger.append(dict(kind="superseded", request=prev, decision=clock()))
                    pending[k] = (info,msg[2])
                elif msg[0] == "drain":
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
                if len(results) < len(conns) and not draining and not inbox.qsize():
                    # A reader may still be waiting for the next scheduled request.
                    continue
                continue
            q = {k:v[0] for k,v in pending.items()}
            now = clock()
            until = dispatch_time(q,now,costs,planning,tail,mode,offsets,base)
            if until > now:
                sleep(min(0.0004, (until-now)/1e9))
                continue
            batches = plan(q,now,costs,planning,tail)
            grant = {k for group in batches for k in group}
            denied = sorted(set(q)-grant)
            for k in denied:
                meta, _ = pending.pop(k)
                conns[int(k)].send((meta["window"],None))
            row = dict(kind="decision",pending=q,decision=now,batches=batches,denied=denied)
            if batches:
                group = batches[0]
                actions, service = policy.sample([pending[k][1] for k in group],
                                                 [q[k]["key"] for k in group])
                row["service"] = service
                for k, a in zip(group, actions):
                    conns[int(k)].send((q[k]["window"],a))
                    del pending[k]
            row["sent"] = clock()
            ledger.append(row)
    return dict(base=base, offsets=offsets, mode=mode, initial=initial.tolist(), ledger=ledger,
                robots=sorted(results,key=lambda x:x["robot"]))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out",type=Path)
    p.add_argument("--windows",type=int,default=16)
    args = p.parse_args()
    out = args.out
    out.mkdir(parents=True,exist_ok=False)
    folder = Path("paper2/b0")
    assert json.loads((folder/"controls.json").read_text())["passed"]
    table = json.loads((folder/"calibration.json").read_text())["refit"]
    policy = FrozenPolicy()
    meta = provenance()
    source = json.loads(Path("runs/fleet_002/manifest.json").read_text())
    assert meta["settings"] == source["settings"]
    save(out/"manifest.json",dict(meta, gpu=policy.gpu, windows=args.windows, profile=table,
            inputs={k:digest(folder/k) for k in ("PROTOCOL.md","controls.json","calibration.json")}))
    ctx = mp.get_context("spawn")
    conns, procs = [], []
    try:
        for i in range(6):
            c, worker_conn = ctx.Pipe()
            proc = ctx.Process(target=worker,args=(i,worker_conn),daemon=True)
            proc.start()
            worker_conn.close()
            procs.append(proc)
            conns.append(c)
        for block in range(2):
            for c in conns:
                c.send(("init",block))
            obs, clients = [], []
            for c in conns:
                if not c.poll(100):
                    raise TimeoutError("setup")
                msg = c.recv()
                if msg[0] != "init":
                    raise RuntimeError(msg[1])
                clients.append(msg[1])
                obs.append(msg[2])
            save(out/f"clients_{block}.json",clients)
            initial = {}
            for n in range(1,7):
                initial[n],_ = policy.sample(obs[:n],[va.noise_key(5151,block,i,0) for i in range(n)])
                print("warmed",block,n,flush=True)
            for n in (4,5,6):
                for j,(phase,offsets) in enumerate((
                        ("sync",[0]*n), ("spread",[i*TTL//n for i in range(n)]),
                        ("groups",[0 if i < n//2 else PERIOD for i in range(n)]))):
                    modes = ["fixed","calendar"]
                    if (block+n+j)%2:
                        modes.reverse()
                    for mode in modes:
                        name = f"b{block}_n{n}_{phase}_{mode}"
                        row = trial(conns[:n],policy,initial[n],table,offsets,mode,args.windows)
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


if __name__ == "__main__":
    main()
