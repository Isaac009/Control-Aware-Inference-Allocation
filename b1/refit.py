"""Prospective service-table challenge, fitted from the original B1 fleet only."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from b1.calibration import dispatches
from b1.fleet_audit import report
from b0.calibration import fit, evaluate


def prepare(root):
    audit=report(root)
    old=json.loads((root/"manifest.json").read_bytes())
    blocks={i:[] for i in range(3)}
    for name in audit["workloads"]:
        blob=(root/(name+".json")).read_bytes()
        if audit["sha256"][name+".json"]!=sha256(blob).hexdigest():
            raise ValueError("changed input")
        row=json.loads(blob)
        blocks[row["block"]].extend(dispatches(row))
    pooled=sum(blocks.values(),[])
    cross={}
    for i,held in blocks.items():
        training=[x for key,values in blocks.items() if key!=i for x in values]
        # An omitted synchronous control may leave no observations at a size.
        # Keep its original service budget instead of borrowing test rows.
        table=fit(training,{int(k):[v] for k,v in old["profile"]["profile_ns"].items()})
        for size,record in table["per_size"].items():
            if record["n"]==0:
                record["source"]="original_budget"
        cross[i]=dict(fit=table,validation=evaluate(held,table))
    return dict(source=audit["sha256"],profiles=dict(original=old["profile"],updated=fit(pooled,{})),
                modes=old["modes"],leave_one_block_out=cross)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    print(json.dumps(prepare(p.parse_args().root),indent=2,sort_keys=True))
