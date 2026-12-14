"""B1 case 1, robot B. Replay the recorded commands without loading the policy.

Three independent EGL workers each exercise all three paths in rotated order.
Only hashes and numerical differences leave the acquisition program.
"""
import argparse
from hashlib import sha256
from itertools import combinations
import json
import multiprocessing as mp
import os
from pathlib import Path
import traceback

import numpy as np


TRIAL = "b1_n5_spread_calendar.json"
SOURCES = {
    TRIAL: "a6f880b173c763d4bc2ce28a47bb13cd08d303d84963b700e6d2416419d324c7",
    "manifest.json": "a3f7fd68aa15b99f82d5c597eebfec4e319f73f0e8f2b9768886f98da7eddc52",
    "clients_1.json": "7cfe7b8647a9c3fd56f26a89e30d86f466360a71ef9118ae2eaf059389bdc034",
}
ROUTES = ("fleet", "prefix", "snapshot")
REPEATS = 4
STEPS = ("command", "state", "mask", "pairs", "fingers", "done")


def digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, allow_nan=False).encode()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def delta(a, b):
    """Difference over exact values. Convert before subtracting unsigned pixels."""
    require(a.dtype == b.dtype and a.shape == b.shape, "component schema changed")
    gap = np.abs(a.astype(np.float64) - b.astype(np.float64))
    where = np.argwhere(a != b)
    pixels = None
    if a.ndim == 3 and a.shape[-1] == 3:
        pixels = int(np.count_nonzero((a != b).any(axis=-1)))
    return dict(changed=len(where), elements=a.size, changed_pixels=pixels,
                max_abs=float(gap.max()), mean_abs=float(gap.mean()),
                examples=[dict(index=i.tolist(), values=[a[tuple(i)].item(), b[tuple(i)].item()])
                          for i in where[:4]])


def capture(task, va, arrays):
    view = task.observe()
    raw = task.raw_observe()
    components = {}
    for source, tree in (("raw", raw), ("policy", view)):
        for key, value in sorted(tree.items()):
            if key == "prompt":
                continue
            a = np.asarray(value)
            require(a.dtype.kind in "biuf" and a.size and np.isfinite(a).all(),
                    f"bad {source} component {key}")
            h = va.arr_sha(a)
            if h not in arrays:
                arrays[h] = a.copy()
            components[source + "/" + key] = h
    return dict(observation=va.fingerprint_tree(view), components=components,
                prompt=sha256(view["prompt"].encode()).hexdigest(),
                state=va.arr_sha(task.state_vector()))


def advance(task, geom, va, steps, start, stop, seen, fleet_views=None):
    from b1.contact import measure
    for i in range(start, stop):
        x = steps[i]
        cmd = np.asarray(x["command"], dtype=np.float64)
        command = cmd.tolist()
        terminal = task.step(cmd, render=i%5 == 4)
        record = dict(command=command, state=va.arr_sha(task.state_vector()),
                      done=bool(terminal), **measure(task, geom))
        require(task.t == i+1 and not terminal and record == {k: x[k] for k in STEPS},
                f"command, state, terminal or contact drift at step {i+1}")
        seen.append(record)
        if fleet_views is not None and (i+1)%5 == 0 and i < 49:
            fleet_views.append(va.fingerprint_tree(task.observe()))


def exercise(mode, meta, steps, arrays):
    import vla_adapter as va
    from b1.contact import geometry
    from caia.probe import create

    task, actual = create(3, start=12)
    try:
        geom = geometry(task, 3)
        require(dict(actual, geometry=geom) == meta, "roster drift")
        initial = task.snapshot()
        for j in range(5):
            task.step(va.WAIT, render=j == 4)
        task.restore(initial)
        prefix = []
        if mode == "snapshot":
            # B1 paired.worker takes this exact intervention snapshot once.
            advance(task, geom, va, steps, 0, 50, prefix)
            loaded = capture(task, va, arrays)
            snap = task.snapshot()
        else:
            # Match the fleet and b1.replay initial observation after warmup.
            task.observe()
            loaded, snap = None, initial

        trials = []
        for draw in range(REPEATS):
            task.restore(snap)
            seen = prefix.copy()
            views = [] if mode == "fleet" else None
            if not prefix:
                advance(task, geom, va, steps, 0, 50, seen, views)
            before = capture(task, va, arrays)
            require(loaded is None or loaded == before, "snapshot changed the captured input")
            require(before["state"] == steps[49]["state"], "w10 state drift")
            advance(task, geom, va, steps, 50, 55, seen)
            after = capture(task, va, arrays)
            require(after["state"] == steps[54]["state"], "w11 state drift")
            trials.append(dict(draw=draw, views=views, trace=digest(seen),
                               captures={"10": before, "11": after}))
        return dict(mode=mode, reset_source=snap.fingerprint, trials=trials)
    finally:
        task.close()


def worker(conn, index, meta, steps):
    try:
        arrays = {}
        order = ROUTES[index:] + ROUTES[:index]
        results = [exercise(mode, meta, steps, arrays) for mode in order]
        conn.send(("ok", dict(worker=index, pid=os.getpid(), runs=results), arrays))
    except Exception:
        conn.send(("error", traceback.format_exc()))
        raise
    finally:
        conn.close()


def summarize(workers, arrays):
    """Keep all unique hash pairs, including pairs without a live counterpart."""
    result = {}
    for w in ("10", "11"):
        groups = {}
        for item in workers:
            for run in item["runs"]:
                for trial in run["trials"]:
                    for key, h in trial["captures"][w]["components"].items():
                        groups.setdefault(key, set()).add(h)
        result[w] = {}
        for k, hashes in sorted(groups.items()):
            a = arrays[min(hashes)]
            comparisons = [dict(hashes=[x, y], **delta(arrays[x], arrays[y]))
                           for x, y in combinations(sorted(hashes), 2)]
            result[w][k] = dict(dtype=str(a.dtype), shape=list(a.shape), hashes=sorted(hashes),
                                comparisons=comparisons)
    return result


def run(out, fleet):
    from b1.common import manifest
    from caia.probe import digest as file_hash
    from caia.inference import save

    require({k: file_hash(fleet/k) for k in SOURCES} == SOURCES, "changed B1 evidence")
    base = json.loads((fleet/"manifest.json").read_bytes())
    runtime = manifest()
    for k in ("settings", "versions", "libero", "openpi", "sha256"):
        require(runtime[k] == base[k], "runtime drift " + k)
    meta = json.loads((fleet/"clients_1.json").read_bytes())[2]
    robot = json.loads((fleet/TRIAL).read_bytes())["robots"][2]
    steps = robot["steps"][:55]
    require(robot["robot"] == 2 and all(s["source"] == "old" for s in steps[50:]),
            "wrong denial")
    live = [r["observation"] for r in robot["requests"][:11]]
    out.mkdir(parents=True, exist_ok=False)
    save(out/"manifest.json", dict(runtime, inputs=SOURCES, live=live, roster=meta,
                                   acquisition=file_hash(Path(__file__)), repeats=REPEATS,
                                   workers=len(ROUTES), routes=list(ROUTES)))
    ctx = mp.get_context("spawn")
    jobs, workers, arrays = [], [], {}
    try:
        for i in range(len(ROUTES)):
            reader, writer = ctx.Pipe(duplex=False)
            proc = ctx.Process(target=worker, args=(writer, i, meta, steps))
            proc.start()
            writer.close()
            jobs.append((proc, reader))
        for proc, conn in jobs:
            if not conn.poll(180):
                raise TimeoutError("observation worker")
            msg = conn.recv()
            if msg[0] != "ok":
                raise RuntimeError(msg[1])
            workers.append(msg[1])
            arrays.update(msg[2])
            print("completed observation worker", msg[1]["worker"], flush=True)
            proc.join(30)
            require(proc.exitcode == 0, "worker did not exit cleanly")
    finally:
        for proc, conn in jobs:
            conn.close()
            if proc.is_alive():
                proc.terminate()
            proc.join(5)
    save(out/"observations.json", dict(workers=workers, components=summarize(workers, arrays)))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--fleet", required=True, type=Path)
    args = p.parse_args()
    run(args.out, args.fleet)
