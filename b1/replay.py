"""Diagnostic for a mismatched follow-up view. Rebuild each draw from episode start."""
import argparse
import json
import multiprocessing as mp
from pathlib import Path
import traceback

import vla_adapter as va
from b0.qualify import block as advance
from b1.common import manifest
from b1.contact import geometry, measure
from b1.paired import require, simulate
from caia.inference import FrozenPolicy, save
from caia.probe import create, digest


def worker(conn):
    task = None
    try:
        while True:
            msg = conn.recv()
            if msg is None:
                return
            if msg[0] == "step":
                _, chunk, tick = msg
                last, steps = advance(task, old, chunk, last, tick)
                old = chunk
                ended = steps[-1]["done"] or task.t >= task.horizon
                conn.send(("steps", steps, None if ended else task.observe()))
                continue
            if msg[0] == "load":
                _, index, meta, prefix, observation = msg
                if task is not None:
                    task.close()
                task, actual = create(index, start=meta["start"])
                geom = geometry(task, index)
                require(dict(actual, geometry=geom) == meta, "roster drift")
                initial = task.snapshot()
                for j in range(5):
                    task.step(va.WAIT, render=j == 4)
                task.restore(initial)
                task.observe()
            else:
                _, old, last = msg
            task.restore(initial)
            for j, x in enumerate(prefix):
                terminal = task.step(x["command"], render=j%5 == 4)
                require(not terminal and va.arr_sha(task.state_vector()) == x["state"], "state drift")
                require(all(x[k] == v for k, v in measure(task, geom).items()), "contact drift")
            view = task.observe()
            require(va.fingerprint_tree(view) == observation, "input drift")
            if msg[0] == "load":
                conn.send(("loaded", view, task.snapshot().fingerprint, task.horizon))
            else:
                conn.send(("ready",))
    except Exception:
        conn.send(("error", traceback.format_exc()))
        raise
    finally:
        if task is not None:
            task.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--fleet", type=Path, required=True)
    p.add_argument("--screen", type=Path, required=True)
    args = p.parse_args()
    root, out = args.fleet, args.out
    rec = json.loads(args.screen.read_bytes())["pilot"][0]
    path = root / (rec["name"] + ".json")
    require(digest(path) == rec["sha256"], "source drift")
    row = json.loads(path.read_bytes())
    roster = json.loads((root / f'clients_{rec["block"]}.json').read_bytes())
    out.mkdir(parents=True, exist_ok=False)
    meta = manifest()
    require(meta["settings"] == json.loads((root / "manifest.json").read_bytes())["settings"], "runtime")
    save(out/"manifest.json", dict(meta, screen_sha256=digest(args.screen), records=[rec],
          draws=4, continuation=3, timing="injected", denial_windows=[1,2], worker_rotation=2,
          diagnostic=digest(Path("paper2/b1/REPLAY.md"))))
    policy = FrozenPolicy()
    ctx = mp.get_context("spawn")
    conns, procs = [], []
    try:
        for _ in range(6):
            c, peer = ctx.Pipe()
            proc = ctx.Process(target=worker, args=(peer,), daemon=True)
            proc.start()
            peer.close()
            conns.append(c)
            procs.append(proc)
        simulate(policy, conns[2:]+conns[:2], row, roster, rec, 0, out)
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


if __name__ == "__main__":
    main()
