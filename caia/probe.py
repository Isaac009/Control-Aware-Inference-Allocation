"""Small deterministic simulator and latch qualification on fresh non-task-6 starts."""
import argparse
import hashlib
import importlib.metadata as metadata
import json
import os
import platform
import subprocess
from pathlib import Path
from time import monotonic_ns as clock

import numpy as np
import vla_adapter as va
from caia.handoff import handoff_tick

TASKS = (
    ("libero_object", 7, "pick_up_the_milk_and_place_it_in_the_basket"),
    ("libero_goal", 0, "open_the_middle_drawer_of_the_cabinet"),
    ("libero_goal", 5, "push_the_plate_to_the_front_of_the_stove"),
    ("libero_goal", 9, "put_the_wine_bottle_on_the_rack"),
)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def manifest():
    v = Path(os.environ["CAIA_VLA_ROOT"])
    def revision(repo):
        return subprocess.check_output(["git", "-C", v / repo, "rev-parse", "HEAD"], text=True).strip()
    files = [Path(va.__file__), v / "prior_manifests/pi05_gcs_manifest.json",
             v / "openpi-cache/big_vision/paligemma_tokenizer.model",
             Path(os.environ["CAIA_CKPT"]) / "params/_METADATA",
             *Path("caia").glob("*.py"), Path("scripts/runtime.sh")]
    if os.getenv("CAIA_KERNELS") == "tuned":
        files.append(v / "runtime/xla_autotune_default.txt")
    return dict(host=platform.node(), python=platform.python_version(),
                versions={k:metadata.version(k) for k in ("numpy", "mujoco", "jax", "jaxlib", "torch", "robosuite")},
                openpi=revision("openpi"), libero=revision("openpi/third_party/libero"),
                clock="monotonic_ns", sha256={str(f):digest(f) for f in files},
                settings={k:os.environ.get(k) for k in ("MUJOCO_GL", "LP_NUM_THREADS", "XLA_FLAGS",
                          "CUDA_VISIBLE_DEVICES", "CAIA_CKPT", "LIBERO_CONFIG_PATH")})


def create(index, start=0):
    suite, task_id, name = TASKS[index]
    spec = va.task_spec(suite, task_id)
    if spec["name"] != name:
        raise ValueError((spec["name"],name))
    task = va.Task(suite, task_id, start, spec=spec)
    meta = dict(suite=suite, task_id=task_id, name=name, start=start, prompt=spec["prompt"],
                bddl_sha256=digest(spec["bddl"]), initial=va.arr_sha(spec["init_states"][start]),
                observation=va.fingerprint_tree(task.observe()), freq=task.env.control_freq)
    return task,meta


def test_executor(task):
    # Synthetic low-amplitude pulses isolate controller semantics from policy behavior.
    start = task.snapshot()
    old = np.tile(va.WAIT, (5, 1))
    new = old.copy()
    new[:,0] = 0.04
    trials = []
    for delay_ms in (75,75,85,125):
        task.restore(start)
        tick = handoff_tick(0, delay_ms * 1_000_000)
        rows = []
        for i in range(5):
            action = old[i] if i < tick else new[i]
            t0 = clock()
            done = task.step(action, render=i==4)
            t1 = clock()
            rows.append(dict(i=i,step_ns=t1-t0,simulation_time_s=float(task.data.time),
                             done=done,command=action.tolist(),state=va.arr_sha(task.state_vector())))
            if done:
                raise RuntimeError("Unexpected early terminal in latch control")
        trials.append(dict(delay_ms=delay_ms,tick=tick,trace=rows,final=task.obs_digest()))
    paths = [[r["state"] for r in t["trace"]] for t in trials]
    diff = next((i for i,(a,b) in enumerate(zip(paths[0],paths[3])) if a!=b),None)
    return dict(source=start.fingerprint,trials=trials,
                replay=paths[0]==paths[1] and trials[0]["final"]==trials[1]["final"],
                sham=paths[0]==paths[2] and trials[0]["final"]==trials[2]["final"],
                first_divergence=diff,changed_at_expected_tick=diff==2)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    args = p.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    (args.output/"manifest.json").write_text(json.dumps(manifest(),indent=2))
    for i in range(len(TASKS)):
        task,meta = create(i)
        try:
            result = test_executor(task)
            (args.output/f"control_{i}.json").write_text(json.dumps(dict(task=meta,**result),indent=2))
            print(meta["name"], result["replay"], result["sham"], result["first_divergence"],
                  [round(t["trace"][-1]["step_ns"]/1e6,2) for t in result["trials"]])
            if not all(result[k] for k in ("replay","sham","changed_at_expected_tick")):
                raise RuntimeError("Control invalid")
        finally:
            task.close()


if __name__ == "__main__":
    main()
