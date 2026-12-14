"""Prospective B2 paired service comparison using the archived B1 executor."""
import argparse
import json
import multiprocessing as mp
from pathlib import Path
import vla_adapter as va
from b0.control import PERIOD, TTL
from b0.fleet import trial
from b0.paired import require
from b1.challenge import initialize, worker
from b2.common import manifest
from caia.inference import FrozenPolicy, save
from caia.probe import digest


def main():
    p=argparse.ArgumentParser()
    p.add_argument("out",type=Path)
    p.add_argument("--fleet",type=Path,required=True)
    p.add_argument("--evidence",type=Path,default=Path("paper2/b1"))
    a=p.parse_args()
    out=a.out
    out.mkdir(parents=True,exist_ok=False)
    tables=json.loads((a.evidence/"refit.json").read_bytes())
    original=json.loads((a.fleet/"manifest.json").read_bytes())
    folder=Path("paper2/b2")
    meta=manifest()
    require(meta["settings"]==original["settings"],"different device/runtime")
    save(out/"manifest.json",dict(meta,windows=48,modes=tables["modes"],profiles=tables["profiles"],
         input_hashes={"refit.json":digest(a.evidence/"refit.json"),
             "PROTOCOL.md":digest(folder/"PROTOCOL.md"),"profiles.json":digest(folder/"profiles.json")}))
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
        for b in (6,7,8):
            roster,obs=initialize(conns,b)
            save(out/f"clients_{b}.json",roster)
            for n in range(1,7):
                initial,_=policy.sample(obs[:n],[va.noise_key(5151,100+b,i,0) for i in range(n)])
            for j,phase in enumerate(("spread","groups")):
                offsets=[i*TTL//6 for i in range(6)] if j==0 else [0]*3+[PERIOD]*3
                versions=["original","updated"]
                if (b+j)%2:
                    versions.reverse()
                for order,version in enumerate(versions):
                    row=trial(conns,policy,initial,tables["profiles"][version],offsets,tables["modes"]["6_"+phase],48)
                    name=f"b{b}_n6_{phase}_{version}"
                    save(out/(name+".json"),dict(block=b,phase=phase,version=version,order=order,**row))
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
