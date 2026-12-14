"""Short single-host controller qualification, one inference thread and a paced physics loop.

This measures the implementation overhead and command actually latched. It is
not a task-success study. A late simulation frame or response is recorded.
"""
from concurrent.futures import ThreadPoolExecutor
import argparse
import json
from pathlib import Path
from time import monotonic_ns as clock, sleep

import numpy as np
import vla_adapter as va
from caia.probe import create, manifest
from caia.inference import FrozenPolicy, save

DT = 50_000_000
WINDOW = 5


def wait_until(t):
    seconds = (t - clock()) / 1e9
    if seconds > 0:
        sleep(seconds)


def run(tasks, policy, pool, stream, windows):
    clients = len(tasks)
    def emit(kind, **values):
        stream.write(json.dumps(dict(kind=kind, clients=clients, **values))+"\n")
    def keys(w):
        return [va.noise_key(1214, clients, i, w) for i in range(clients)]
    obs = [t.observe() for t in tasks]
    warm, _ = policy.sample(obs,keys(0))
    old, initial = pool.submit(policy.sample,obs,keys(0)).result()
    if not np.array_equal(warm,old):
        raise ValueError("inference thread changed output")
    emit("initial", metadata=initial, key=keys(0), actions=old.tolist())
    base = clock()+20_000_000
    for w in range(windows+1):
        start = base + w*WINDOW*DT
        wait_until(start)
        future = None
        if w:
            observed = clock()
            batch = [t.observe() for t in tasks]
            submit = clock()
            future = pool.submit(policy.sample,batch,keys(w))
        use = None
        terminal = False
        for j in range(WINDOW):
            latch = start + j*DT
            wait_until(latch)
            now = clock()
            if future and use is None and future.done():
                new,timing = future.result()
                if timing["finish_ns"] < latch:
                    use = j
            if w==0:
                actions = old[:,j]
            elif use is None:
                actions = old[:,j+WINDOW]
            else:
                actions = new[:,j]
            events = []
            for i,t in enumerate(tasks):
                before = clock()
                done = t.step(actions[i],render=(j==WINDOW-1))
                after = clock()
                terminal |= done
                events.append(dict(robot=i,begin_ns=before,end_ns=after,time_s=float(t.data.time),
                                   done=done,state=va.arr_sha(t.state_vector())))
            emit("step",window=w,tick=j,latch_ns=latch,actual_ns=now,
                 from_new=use is not None,command=actions.tolist(),events=events)
            if terminal:
                break
        if future:
            # Poll at the next latch. No blocking inference inside the paced step loop.
            cutoff = start+WINDOW*DT
            if not terminal and not future.done():
                wait_until(cutoff)
            available = future.done()
            new,timing = future.result()
            late = not available or timing["finish_ns"] >= cutoff
            emit("response",window=w,nominal_capture_ns=start,observed_ns=observed,
                 submitted_ns=submit,deadline_ns=cutoff,service=timing,used_tick=use,
                 missing_at_deadline=late,terminal=terminal,actions=new.tolist(),key=keys(w))
            if late and not terminal:
                return "response_deadline"
            old = new
        if terminal:
            return "terminal"
    return "complete"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("output",type=Path)
    p.add_argument("--windows",type=int,default=12)
    args=p.parse_args()
    out=args.output
    out.mkdir(parents=True,exist_ok=False)
    save(out/"manifest.json", dict(manifest(), windows=args.windows, period_ns=DT))
    policy = FrozenPolicy()
    print("loaded",policy.gpu)
    summaries = {}
    with ThreadPoolExecutor(max_workers=1) as pool:
        for n in (1,2):
            tasks, metas = [], []
            try:
                for i in range(n):
                    t,m = create(i,start=n)
                    tasks.append(t)
                    metas.append(m)
                save(out/f"clients_{n}.json",metas)
                with (out/f"live_{n}.jsonl").open("x",buffering=1) as stream:
                    status=run(tasks,policy,pool,stream,args.windows)
                summaries[n]=dict(status=status)
                print(n,status,flush=True)
                save(out/"status.json",summaries)
            finally:
                for task in tasks:
                    task.close()


if __name__=="__main__":
    main()
