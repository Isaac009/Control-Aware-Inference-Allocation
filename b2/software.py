"""Renderer sensitivity only. Run the B1 case 1 B prefix with one software worker at a time."""
import argparse
from hashlib import sha256
import json
import multiprocessing as mp
import os
from pathlib import Path
import traceback

from b2 import observe
from b2.observe import REPEATS, ROUTES, SOURCES, TRIAL, require


ENV = dict(MUJOCO_GL="osmesa", PYOPENGL_PLATFORM="osmesa", LIBGL_ALWAYS_SOFTWARE="1",
           GALLIUM_DRIVER="llvmpipe", LP_NUM_THREADS="1", CUDA_VISIBLE_DEVICES="",
           JAX_PLATFORMS="cpu", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
FIELDS = ("settings", "versions", "libero", "openpi", "sha256")


def check_runtime(runtime, original):
    for k in ("versions", "libero", "openpi"):
        require(runtime[k] == original[k], "runtime drift " + k)
    for key, value in original["sha256"].items():
        # The CPU launcher does not require the XLA GPU autotune cache.
        if key.endswith("/runtime/xla_autotune_default.txt") and key not in runtime["sha256"]:
            continue
        require(runtime["sha256"].get(key) == value, "changed source " + key)
    for k, v in original["settings"].items():
        if k != "XLA_FLAGS":
            require(runtime["settings"][k] == ENV.get(k, v), "setting drift " + k)


def worker(conn, index, roster, steps):
    try:
        os.nice(10)
        from caia.probe import create
        from b1.contact import geometry

        # The initial renderer output can legitimately differ from the EGL roster.
        # Measure it once, then enforce this exact software roster on every path.
        task, client = create(3, start=12)
        try:
            client = dict(client, geometry=geometry(task, 3))
            require(dict(client, observation=roster["observation"]) == roster, "nonvisual roster drift")
        finally:
            task.close()
        arrays = {}
        order = ROUTES[index:] + ROUTES[:index]
        runs = [observe.exercise(mode, client, steps, arrays) for mode in order]
        conn.send(("ok", dict(worker=index, pid=os.getpid(), initial=client["observation"],
                              runs=runs), arrays))
    except Exception:
        conn.send(("error", traceback.format_exc()))
        raise
    finally:
        conn.close()


def collect(index, roster, steps):
    ctx = mp.get_context("spawn")
    reader, writer = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=worker, args=(writer, index, roster, steps))
    proc.start()
    writer.close()
    try:
        if not reader.poll(600):
            raise TimeoutError("software observation worker")
        msg = reader.recv()
        if msg[0] != "ok":
            raise RuntimeError(msg[1])
        proc.join(30)
        require(proc.exitcode == 0, "software worker did not exit cleanly")
        return msg[1], msg[2]
    finally:
        reader.close()
        if proc.is_alive():
            proc.terminate()
        proc.join(5)


def run(out, fleet):
    require({k: os.environ.get(k) for k in ENV} == ENV, "use CPU OSMesa with LP_NUM_THREADS=1")
    from b2.common import manifest
    from caia.inference import save

    blobs = {k: (fleet/k).read_bytes() for k in SOURCES}
    require({k: sha256(v).hexdigest() for k, v in blobs.items()} == SOURCES, "changed B1 evidence")
    baseline = json.loads(blobs["manifest.json"])
    runtime = manifest()
    check_runtime(runtime, baseline)
    roster = json.loads(blobs["clients_1.json"])[2]
    robot = json.loads(blobs[TRIAL])["robots"][2]
    live = [x["observation"] for x in robot["requests"][:11]]
    steps = robot["steps"][:55]
    require(robot["robot"] == 2 and all(x["source"] == "old" for x in steps[50:]), "wrong denial")
    out.mkdir(parents=True, exist_ok=False)
    save(out/"manifest.json", dict(runtime, inputs=SOURCES, roster=roster, live=live,
                                   original={k: baseline[k] for k in FIELDS}, renderer=ENV,
                                   repeats=REPEATS, workers=len(ROUTES), routes=list(ROUTES),
                                   parallel_workers=1))
    workers, arrays = [], {}
    for index in range(len(ROUTES)):
        sample, values = collect(index, roster, steps)
        workers.append(sample)
        arrays.update(values)
        print("completed software worker", index, flush=True)
    save(out/"observations.json", dict(workers=workers, components=observe.summarize(workers, arrays)))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--fleet", required=True, type=Path)
    args = p.parse_args()
    run(args.out, args.fleet)
