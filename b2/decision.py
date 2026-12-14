"""Join the predeclared resource gates. Exploratory probes cannot promote cases."""
from argparse import ArgumentParser
from pathlib import Path
import json


def service_times(root):
    data=json.loads((root/"service.json").read_bytes())
    result={}
    for key,item in data["services"].items():
        result[key]=dict(warm_sample_ns=[x["sample_ns"] for x in item["calls"][1:]],
                         adapter_ns=item["adapter_timing"]["total_ns"])
    return result


def decision(folder):
    def load(name):
        return json.loads((folder/(name+".json")).read_bytes())
    fleet,queue,probes=map(load,("fleet","scarcity","probes"))
    feedback,integrated=load("feedback"),load("integrated")
    original,updated=[fleet["by_version"][v]["stats"] for v in ("original","updated")]
    rates=[s["missed_or_denied"]/s["issued"] for s in (original,updated)]
    supported=queue["selected"]
    updated_blocks=sorted({x["block"] for x in supported if x["version"]=="updated"})
    gate=feedback["pairs"]["tuned"]
    potential={x["block"] for x in supported if x["version"]=="updated" and
               x["supported"]["minimum"] and x["oracle_fast"] is False}
    if potential:
        raise ValueError("potentially qualifying cases need prespecified probes before a decision")
    counts=dict(selected_trials=len(supported),updated_supported_blocks=len(updated_blocks),
                eligible_before_probes=sorted(potential),required_blocks=2)
    fast=0
    for w in queue["workloads"].values():
        for x in w["before"]:
            if x["models"]["fast"]["shortfall"]:
                fast+=1
    if len(probes["cases"])!=fast:
        raise ValueError("missing exploratory probes")
    timing={}
    for pair in feedback["pairs"].values():
        for name in pair["runs"]:
            timing[name]=service_times(Path("runs")/name)
    return dict(timing_decision=fleet["timing_decision"],loss_rates=rates,
                change_percentage_points=100*(rates[1]-rates[0]),fast_queues=fast,
                visible_decisions=sum(s["decisions_before_first_exit"] for s in (original,updated)),
                assignments=sum(s["clients"] for s in (original,updated)),
                issued=sum(s["issued"] for s in (original,updated)), service_times=timing,
                deployed_runtime_control=gate["passed"],offline_control=integrated["passed"],
                **counts, label_gate=gate["passed"] and len(potential)>=counts["required_blocks"],
                scope="For this archive there are no qualifying cases before the repeated-probe step. "
                "An offline control cannot certify tuned fleet inference.")


if __name__=="__main__":
    p=ArgumentParser()
    p.add_argument("folder",type=Path)
    print(json.dumps(decision(p.parse_args().folder),sort_keys=True,indent=2))
