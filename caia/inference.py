"""Profile distinct LIBERO observations in each frozen pi05_libero batch.

All latencies are host monotonic durations. 'sample_ns' includes synchronization.
There is no network in this in-process test. Initialization and JIT are separated.
"""
import argparse
import json
import os
import subprocess
from pathlib import Path
from time import monotonic_ns as clock

import numpy as np
import vla_adapter as va
from caia.probe import create, manifest


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False)+"\n")


class FrozenPolicy:
    def __init__(self):
        import gpu_guard
        import jax
        uuid = os.environ["VLA_GPU_UUID"]
        gpu_guard.start(period=5.0)
        self.gpu = subprocess.check_output([
            "nvidia-smi", "--id="+uuid,
            "--query-gpu=index,uuid,name,driver_version", "--format=csv,noheader"
        ], text=True).strip()
        if len(jax.devices()) != 1 or jax.devices()[0].platform != "gpu":
            raise RuntimeError("Expected one GPU")
        self.pi = va.Pi05(checkpoint=Path(os.environ["CAIA_CKPT"]))

    def sample(self, observations, keys):
        import jax
        from openpi.models import model
        if not observations or len(observations) != len(keys):
            raise ValueError("Provide one noise key per observation")
        p = self.pi.policy
        t0 = clock()
        rows = [p._input_transform(jax.tree.map(lambda x: x, obs)) for obs in observations]
        data = jax.tree.map(lambda *x: jax.device_put(np.stack(x)), *rows)
        batch = model.Observation.from_dict(data)
        noise = jax.device_put(self.pi.noise(keys))
        t1 = clock()
        norm = np.asarray(p._sample_actions(jax.random.key(0), batch, noise=noise, **p._sample_kwargs))
        t2 = clock()
        actions = np.stack([p._output_transform({"state": row["state"], "actions": y})["actions"]
                            for row, y in zip(rows,norm)]).astype(np.float64)
        if actions.shape != (len(rows), 10, 7) or not np.isfinite(actions).all():
            raise ValueError("invalid action batch")
        t3 = clock()
        return actions,dict(start_ns=t0, transform_ns=t1-t0, sample_ns=t2-t1, decode_ns=t3-t2,
                            finish_ns=t3, total_ns=t3-t0)


def profile(out, sizes, repeats):
    out.mkdir(parents=True, exist_ok=False)
    save(out/"manifest.json", dict(manifest(),sizes=sizes,repeats=repeats))
    # Draw several distinct controller states for each task, keeping start 0 for engineering.
    obs, tasks = [], []
    per_task = (max(sizes)+3)//4
    for i in range(4):
        task,meta = create(i)
        try:
            tasks.append(meta)
            rows = [task.observe()]
            for _ in range(per_task-1):
                for j in range(5):
                    task.step(va.WAIT,render=j==4)
                rows.append(task.observe())
            obs.append(rows)
        finally:
            task.close()
    inputs = [obs[i%4][i//4] for i in range(max(sizes))]
    keys = [va.noise_key(1213, i) for i in range(len(inputs))]
    hashes = [va.fingerprint_tree(o) for o in inputs]
    save(out/"inputs.json",dict(tasks=tasks,hashes=hashes,keys=keys))
    if len(set(hashes))!=len(inputs):
        raise ValueError("duplicate observation")
    print("Loading policy",flush=True)
    t = clock()
    policy = FrozenPolicy()
    save(out/"hardware.json",dict(gpu=policy.gpu,load_ns=clock()-t))
    print(policy.gpu, "policy loaded",flush=True)
    with (out/"timing.jsonl").open("x",buffering=1) as trace:
        def call(indices,phase):
            values, timing = policy.sample([inputs[i] for i in indices],[keys[i] for i in indices])
            trace.write(json.dumps(dict(size=len(indices),phase=phase,ids=indices,**timing))+"\n")
            return values
        results = {}
        for size in sizes:
            ids = list(range(size))
            base = call(ids,"compile")
            rev = call(ids[::-1],"permutation")[::-1]
            same = call(ids,"repeat")
            # The other batch members change, but the focal payload and key do not.
            other = call([0]+list(range(len(inputs)-1,len(inputs)-size,-1)),"neighbors")
            if size==1:
                ref,_ = policy.pi.sample(inputs[0], [keys[0]])
                if not np.array_equal(ref,base):
                    raise ValueError("single-request adapter parity failed")
                single = np.stack([call([i],"reference")[0] for i in range(len(inputs))])
            results[size] = dict(repeat_max_abs=float(abs(same-base).max()),
                                 permutation_max_abs=float(abs(base-rev).max()),
                                 neighbor_max_abs=float(abs(base[0]-other[0]).max()),
                                 vs_single_max_abs=float(abs(base-single[:size]).max()),
                                 output_sha256=va.arr_sha(base))
            np.save(out/f"actions_{size}.npy",base,allow_pickle=False)
            save(out/"equivalence.json",results)
            print("parity",size,results[size],flush=True)
        # Rotate the order to avoid a persistent correlation with thermal drift.
        rand = np.random.default_rng(1213)
        for r in range(repeats):
            for s in rand.permutation(sizes):
                call([int(i) for i in rand.choice(len(inputs),int(s),replace=False)],"warm")
    records = [json.loads(line) for line in (out/"timing.jsonl").read_text().splitlines()]
    summary = {}
    for size in sizes:
        ms = [row["total_ns"]/1e6 for row in records if row["phase"]=="warm" and row["size"]==size]
        summary[size] = dict(n=len(ms),median_ms=float(np.median(ms)),p95_ms=float(np.percentile(ms,95)),
                             maximum_ms=max(ms), requests_per_s=1000*size/float(np.mean(ms)))
    save(out/"latency.json",summary)
    print(json.dumps(summary,indent=2),flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--sizes",type=int,nargs="+",default=[1,2,4,8,16])
    parser.add_argument("--repeats",type=int,default=32)
    args=parser.parse_args()
    if not args.sizes or args.sizes[0]!=1 or min(args.sizes)<1 or args.repeats<1:
        parser.error("need 1 first, positive sizes and repeats")
    profile(args.output,args.sizes,args.repeats)
