"""Isolate transformed arrays and sham feedback for an archived B1 disagreement."""
import argparse
from hashlib import sha256
import gzip
import json
import multiprocessing as mp
import os
from pathlib import Path
from time import monotonic_ns
from zipfile import ZipFile, ZIP_DEFLATED

import numpy as np
import vla_adapter as va
from b0.paired import require
from b1.paired import setup, worker, read
from b2.common import manifest
from caia.inference import FrozenPolicy, save
from caia.probe import digest


def advance(conns, instructions):
    for conn,(chunk,tick) in zip(conns,instructions,strict=True):
        conn.send(("step", chunk, tick))
    rows = [read(conn,"steps") for conn in conns]
    return [x[1] for x in rows], [x[2] for x in rows]


def reset(conns,old,last):
    for n,c in enumerate(conns):
        c.send(("reset",old[n//3],last[n//3]))
    for c in conns:
        read(c,"ready")


def retain(archive, name, value):
    a = np.ascontiguousarray(value)
    require(a.dtype.kind in "fiub" and np.isfinite(a).all(), "invalid tensor")
    data = a.tobytes()
    archive.writestr(name, data)
    return dict(file=name,dtype=a.dtype.str,shape=list(a.shape),sha256=sha256(data).hexdigest())


def service(policy, views, keys, lanes, archive):
    import jax
    from openpi.models import model
    p = policy.pi.policy
    width = len(lanes)
    inputs = [p._input_transform(jax.tree.map(lambda x:x, views[i])) for i in lanes]
    data = jax.tree.map(lambda *x:jax.device_put(np.stack(x)), *inputs)
    batch = model.Observation.from_dict(data)
    noise = jax.device_put(policy.pi.noise([keys[i] for i in lanes]))
    rng = jax.random.key(0)
    # Save every leaf at the actual model boundary, including normalized images.
    items, tree = jax.tree_util.tree_flatten_with_path(batch)
    leaves = {jax.tree_util.keystr(path):retain(archive,f"{width}/observation/{i}",v)
              for i,(path,v) in enumerate(items)}
    require(len(leaves) == len(items), "ambiguous leaf names")
    meta = dict(lanes=lanes,source=[va.fingerprint_tree(views[i]) for i in lanes],
                keys=[keys[i] for i in lanes],kwargs=p._sample_kwargs,
                rng=retain(archive,f"{width}/rng",jax.random.key_data(rng)),
                noise=retain(archive,f"{width}/noise",noise),
                state=retain(archive,f"{width}/decode_states",np.stack([x["state"] for x in inputs])),
                structure=str(tree),leaves=leaves)
    calls=[]
    for j in range(3):
        t = monotonic_ns()
        norm = np.asarray(p._sample_actions(rng,batch,noise=noise,**p._sample_kwargs))
        sample = monotonic_ns()-t
        decoded = np.stack([p._output_transform({"state":row["state"],"actions":v})["actions"]
                            for row,v in zip(inputs,norm)]).astype(np.float64)
        require(decoded.shape == (width,10,7), "bad shape")
        calls.append(dict(normalized=retain(archive,f"{width}/norm/{j}",norm),
                          actions=retain(archive,f"{width}/actions/{j}",decoded), sample_ns=sample))
    reference,elapsed=policy.sample([views[i] for i in lanes],[keys[i] for i in lanes])
    return dict(inputs=meta,calls=calls,adapter=retain(archive,f"{width}/adapter",reference),
                adapter_timing=elapsed)


def run(out,policy,conns,source,root):
    rec = json.loads((source/"case_1.json").read_bytes())["record"]
    ref = json.loads(gzip.decompress((source/"case_1_draw_0.json.gz").read_bytes()))["histories"]
    path=root/(rec["name"]+".json")
    require(digest(path)==rec["sha256"] and rec["block"]==0, "changed source")
    row = json.loads(path.read_bytes())
    roster=json.loads((root/"clients_0.json").read_bytes())
    _,_,_,info,old,last = setup(conns,row,roster,rec)
    reset(conns,old,last)
    steps, views = advance(conns,[(h[0]["actions"],h[0]["tick"]) for h in ref])
    require(all(v is not None for v in views), "premature terminal")
    fingerprints=[va.fingerprint_tree(v) for v in views]
    require(steps==[h[0]["steps"] for h in ref] and fingerprints==[h[1]["observation"] for h in ref],
            "changed B1 continuation inputs")
    keys=[h[1]["key"] for h in ref]
    services={}
    with ZipFile(out/"arrays.zip","x",compression=ZIP_DEFLATED,compresslevel=2) as archive:
        for lanes in ([0,3,4],list(range(6))):
            services[str(len(lanes))]=service(policy,views,keys,lanes,archive)
            print("width",len(lanes),"done",flush=True)
    save(out/"service.json",dict(services=services,archive=digest(out/"arrays.zip"),steps=steps))
    # Reset to the same captured states, then give every copy its original grant.
    reset(conns,old,last)
    seed = [ref[3*(i//3)][0] for i in range(6)]
    steps,views = advance(conns,[(w["actions"],w["tick"]) for w in seed])
    history = [dict(steps=steps)]
    for offset in range(1,6):
        if not all(v is not None for v in views):
            break
        keys = [va.noise_key(8123,1,0,int(p["client"]),p["w"]+offset) for p in info for _ in range(3)]
        hashes = [va.fingerprint_tree(v) for v in views]
        actions,timing = policy.sample(views,keys)
        steps,views = advance(conns,[(a,3) for a in actions])
        history.append(dict(steps=steps,keys=keys,observations=hashes,actions=actions.tolist(),
                            tick=3,timing=timing))
    save(out/"sham.json",history)
    print("sham windows",len(history)-1,flush=True)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("out",type=Path)
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    source,root=Path("runs/b1_pairs_001"),Path("runs/b1_fleet_001")
    inputs=[Path("paper2/b2/FEEDBACK.md"),source/"case_1.json",source/"case_1_draw_0.json.gz",
            root/"clients_0.json",Path("paper2/b2/PROTOCOL.md")]
    meta=manifest()
    policy=FrozenPolicy()
    save(a.out/"manifest.json",dict(meta,inputs={str(f):digest(f) for f in inputs},gpu=policy.gpu,
         kernels=os.environ["CAIA_KERNELS"]))
    ctx=mp.get_context("spawn")
    conns,procs=[],[]
    try:
        for i in range(6):
            c,peer=ctx.Pipe()
            proc=ctx.Process(target=worker,args=(peer,),daemon=True)
            proc.start()
            peer.close()
            conns.append(c)
            procs.append(proc)
        run(a.out,policy,conns,source,root)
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
