"""Counterfactual screen from prospectively chosen, verified capture prefixes.

One decision is intervened on. Further inference is always granted at tick 3.
Responses are regenerated from each branch's own observations and tape.
The simulated times are prescribed, independent of profiling overhead.
"""
import argparse
import gzip
import json
from pathlib import Path

import numpy as np
import vla_adapter as va
from caia.inference import FrozenPolicy, save
from caia.probe import create, digest
from b0.common import provenance
from b0.qualify import block


def require(ok, what):
    if not ok:
        raise ValueError(what)


def replay(data, clients, header):
    i = header["robot"]
    robot = data["robots"][i]
    meta = clients[i]
    task, actual = create(i%4, start=meta["start"])
    require(actual == meta, "client identity")
    task.restore(task.snapshot())
    end = 5*header["window"]
    for k, step in enumerate(robot["steps"][:end]):
        done = task.step(step["command"], render=k%5==4)
        require(not done and va.arr_sha(task.state_vector())==step["state"],
                f"prefix drift client {i} after command {k+1}")
    obs = task.observe()
    require(task.t == end and va.fingerprint_tree(obs) == header["observation"],
            "capture replay")
    return task, obs


def branch_setup(row, clients, rec):
    dispatch = row["ledger"][rec["index"]]
    q, group = dispatch["pending"], dispatch["batches"][0]
    a, b = rec["grant"], rec["swap_in"]
    require(b in dispatch["denied"] and a in group and rec["size"]==len(group),
            "assignment")
    obs, snapshots, tasks, old, last, info = {}, [], [], [], [], []
    for k in group + [b]:
        task, obs[k] = replay(row, clients, q[k])
        if k in (a,b):
            i = int(k)
            w = q[k]["window"]
            snap = task.snapshot()
            snapshots.append(snap)
            tasks.append(task)
            twin, _ = create(i%4, start=clients[i]["start"])
            twin.restore(snap)
            tasks.append(twin)
            previous = row["robots"][i]["requests"][w-2] if w>1 else None
            require(previous is None or previous["installed"], "invalid buffer")
            old.append(row["initial"][i] if w==1 else previous["actions"])
            last.append(row["robots"][i]["steps"][5*w-1]["command"])
            info.append(dict(client=k, task=clients[i]["name"], start=clients[i]["start"],
                             w=w, source=snap.fingerprint, observation=q[k]["observation"],
                             horizon=task.horizon))
        else:
            task.close()
    return q,group,obs,snapshots,tasks,old,last,info


def simulate(policy, rec, row, clients, index, out):
    setup = branch_setup(row, clients, rec)
    q,group,obs,snaps,tasks,old,last,info = setup
    a,b = rec["grant"],rec["swap_in"]
    pos = group.index(a)
    save(out/f"case_{index}.json", dict(record=rec, clients=info, group=group, position=pos))
    try:
        for draw in range(4):
            for k,t in enumerate(tasks):
                t.restore(snaps[k//2])
            # A fresh per-robot tape. Other batch members keep the logged keys.
            def tape(i, offset):
                return va.noise_key(6204,index,draw,int(info[i]["client"]),info[i]["w"]+offset)
            choices = [group, [b if k==a else k for k in group]]
            answers = []
            services = []
            for i, members in enumerate(choices):
                keys = [tape(i,0) if j==pos else q[k]["key"] for j,k in enumerate(members)]
                actions, timing = policy.sample([obs[k] for k in members],keys)
                answers.append(actions)
                services.append(dict(members=members, keys=keys, timing=timing,
                                     actions=actions.tolist()))
            # The counterfactual must leave every non-focal output invariant.
            require(all(np.array_equal(answers[0][j],answers[1][j]) for j in range(len(group))
                        if j!=pos), "neighbor changed action")
            histories = [[] for _ in tasks]
            source = [old[k//2] for k in range(4)]
            previous = [last[k//2] for k in range(4)]
            active = set(range(4))
            offset = 0
            # Alternate which copy is granted by draw to balance position.
            fresh_slot = draw%2
            pad = obs[a]
            while active:
                views = [t.observe() if k in active else pad for k,t in enumerate(tasks)]
                keys = [tape(k//2,offset) for k in range(4)]
                if offset:
                    next_chunks,_ = policy.sample(views,keys)
                for k in sorted(active):
                    who = k//2
                    grant = (k%2==fresh_slot)
                    if offset:
                        chunk, tick = next_chunks[k], 3
                    else:
                        chunk = answers[who][pos] if grant else None
                        tick = rec["ticks"][who] if grant else None
                    previous[k], steps = block(tasks[k],source[k],chunk,previous[k],tick)
                    histories[k].append(dict(w=info[who]["w"]+offset, key=keys[k],
                        observation=va.fingerprint_tree(views[k]), tick=tick,
                        actions=chunk.tolist() if chunk is not None else None, steps=steps))
                    source[k] = chunk
                    if steps[-1]["done"] or tasks[k].t>=tasks[k].horizon:
                        active.remove(k)
                offset += 1
            ordered = [histories[i+which] for i in (0,2) for which in (fresh_slot,1-fresh_slot)]
            result = dict(index=index, draw=draw, services=services, grant_position=fresh_slot,
                          histories=ordered, outcomes=[int(h[-1]["steps"][-1]["done"]) for h in ordered])
            with gzip.open(out/f"case_{index}_draw_{draw}.json.gz","xt",encoding="utf-8") as f:
                json.dump(result,f,allow_nan=False,separators=(",",":"))
            print("case",index,"draw",draw,"done",result["outcomes"],flush=True)
    finally:
        for t in tasks:
            t.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out",type=Path)
    parser.add_argument("--fleet",type=Path,required=True)
    parser.add_argument("--screen",type=Path,required=True)
    args = parser.parse_args()
    out, root = args.out, args.fleet
    chosen = json.loads(args.screen.read_text())["pilot"]
    require(chosen, "no supported pairs")
    out.mkdir(parents=True,exist_ok=False)
    meta = provenance()
    require(meta["settings"]==json.loads((root/"manifest.json").read_text())["settings"],
            "settings mismatch")
    save(out/"manifest.json",dict(meta, screen_sha256=digest(args.screen), records=chosen,
                                  draws=4, continuation=3, timing="injected"))
    policy = FrozenPolicy()
    for index,record in enumerate(chosen):
        path = root/(record["name"]+".json")
        require(digest(path)==record["sha256"], "changed fleet inputs")
        row = json.loads(path.read_text())
        clients = json.loads((root/f'clients_{row["block"]}.json').read_text())
        print("replaying",index,record["name"],flush=True)
        simulate(policy,record,row,clients,index,out)


if __name__ == "__main__":
    main()
