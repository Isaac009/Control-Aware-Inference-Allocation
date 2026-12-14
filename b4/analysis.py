"""Combine audited client, dispatch and probe records without pooling independent starts."""
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import sys

from b3.decision import HOUR
from b3.dispatch_audit import check
from b4.clients import TASKS
from b4.measure import BLOCKS, PROCESSES
from b4.plan import MODES, PHASES, schedule


def p95(values):
    return sorted(values)[(95*len(values)-1)//100]


def trials(measure,clients,dispatch):
    by_key=defaultdict(list)
    for a in clients["assignments"]:
        by_key[a["repeat"],a["block"],a["phase"],a["mode"]].append(a)
    check(len(by_key)==len(measure["trials"])==len(dispatch["trials"])==96,"missing trials")
    for repeat in PROCESSES:
        for b,phase,arms in schedule(repeat):
            cell=f"r{repeat}_b{b}_{phase}"
            for order,arm in enumerate(arms):
                key=cell+"_"+arm
                obs=measure["trials"][key]
                ledger=dispatch["trials"][key]
                counts=ledger["counts"]
                robot=by_key[repeat,b,phase,arm]
                check([r["robot"] for r in robot]==list(range(6)) and
                      all(r["order"]==order==obs["order"] for r in robot),"client pairing")
                stats=Counter({k:sum(r[k] for r in robot) for k in (
                    "issued","unissued","served","denied","late","episodes","consecutive",
                    "long_runs","right_censored","success","terminal","delayed_latch","robot_steps",
                    "overruns","fallback_steps","installed","used")})
                stats.update(assigned=len(robot),clients_over_four=sum(r["max_loss"]>4 for r in robot),
                    loss=sum(r["lost"] for r in robot),probe_ns=sum(obs["probe_ns"]),
                    censored_long_runs=sum(len(r["status"].split("T")[-1])>=5 for r in robot))
                stats.update({k:obs[k] for k in ("common_issued","common_loss","full_issued","full_loss",
                    "reserved_ns","spill_ns","initial_ns","drain_ns","last_command_ns",
                    "last_receipt_ns","last_model_ns","last_send_ns")})
                stats.update({k:counts.get(k,0) for k in ("passes","decisions","wait_passes",
                    "alternative_decisions","informative_decisions","actual_changed_first_batch",
                    "actual_changed_denials","guarded_changed_first_batch","single_vs_proactive_different")})
                stats.update({f"width_{i}":ledger["widths"][str(i)] for i in range(1,7)})
                for t in TASKS:
                    stats[t+"_assigned"]=sum(r["task"]==t for r in robot)
                    stats[t+"_success"]=sum(r["task"]==t and r["success"] for r in robot)
                check(all(stats[k]==counts.get(k,0) for k in ("served","denied","late")) and
                      stats["issued"]+stats["unissued"]==288 and
                      stats["loss"]==stats["denied"]+stats["late"] and
                      stats["issued"]==stats["denied"]+stats["served"] and
                      sum(i*stats[f"width_{i}"] for i in range(1,7))==stats["served"],
                      "exposure mismatch "+key)
                yield dict(repeat=repeat,block=b,phase=phase,mode=arm,order=order,
                           cell=cell,pre_ns=obs["pre_ns"],speed=obs["speed"],
                           half=obs["half"],speed20=obs["speed20"],stats=stats,
                           maxima=[r["max_loss"] for r in robot],
                           denied_maxima=[r["max_denied"] for r in robot],
                           fallback_maxima=[r["max_fallback"] for r in robot])


def aggregate(rows):
    counts=Counter()
    maxima,denied,fallback=[],[],[]
    for row in rows:
        counts.update(row["stats"])
        maxima.extend(row["maxima"])
        denied.extend(row["denied_maxima"])
        fallback.extend(row["fallback_maxima"])
    n=counts["issued"]
    rate=HOUR*counts["success"]
    reserved=counts["reserved_ns"]
    occupied=reserved+counts["spill_ns"]
    warm=occupied+counts["initial_ns"]
    check(n and len(maxima)==counts["assigned"],"empty or incomplete cohort")
    return dict(counts,loss_pct=100*counts["loss"]/n,late_pct=100*counts["late"]/n,
                runs_per_100=100*counts["consecutive"]/n,
                affected_pct=100*counts["clients_over_four"]/len(maxima),
                longest=max(maxima),p95_max=p95(maxima),longest_denied=max(denied),
                p95_denied=p95(denied),longest_fallback=max(fallback),p95_fallback=p95(fallback),
                max_histogram=dict(Counter(maxima)),per_hour=rate/reserved,
                with_spill=rate/occupied,with_spill_and_initial=rate/warm,
                including_probes=rate/(warm+counts["probe_ns"]))


def strata(rows):
    groups=defaultdict(list)
    for row in rows:
        tags=["all",row["cell"],row["phase"],row["speed"],row["half"],row["speed20"],
              f'repeat_{row["repeat"]}',f'block_{row["block"]}']
        for b in BLOCKS:
            if b!=row["block"]:
                tags.append(f"omit_{b}")
        for name in tags:
            groups[name].append(row)
    result={}
    for k,selection in groups.items():
        result[k]={m:aggregate(r for r in selection if r["mode"]==m) for m in MODES}
        check(len({a["reserved_ns"] for a in result[k].values()})==1,
              "unmatched charged time "+k)
    return result


def table(path,records):
    with path.open("x",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)


def report(folder):
    def read(stem):
        return json.loads((folder/(stem+".json")).read_bytes())
    speed,clients,dispatch=read("measure"),read("clients"),read("dispatch")
    data=list(trials(speed,clients,dispatch))
    groups=strata(data)
    trial_csv=[]
    for row in data:
        trial_csv.append(dict({k:v for k,v in row.items() if k not in
            ("stats","maxima","denied_maxima","fallback_maxima")},
            **{k:v for k,v in aggregate([row]).items() if k!="max_histogram"}))
    table(folder/"trials.csv",trial_csv)
    table(folder/"assignments.csv",[
        dict(r,fallback_lengths=" ".join(map(str,r["fallback_lengths"]))) for r in clients["assignments"]])
    return groups


if __name__=="__main__":
    print(json.dumps(report(Path(sys.argv[1])),indent=2,sort_keys=True,allow_nan=False))
