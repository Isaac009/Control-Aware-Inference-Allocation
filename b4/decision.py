"""Prespecified B4 comparisons. Cross-check independent findings before release."""
from fractions import Fraction
import json
from pathlib import Path
import sys

from b3.dispatch_audit import check
from b4.clients import TASKS
from b4.measure import BLOCKS, PROCESSES
from b4.plan import MODES


def rate(row,key="loss"):
    return Fraction(row[key],row["issued"])


def compare(groups,candidate,base,supported):
    changes={}
    for name,arms in groups.items():
        a,c=arms[candidate],arms[base]
        changes[name]=(rate(c)-rate(a),a["success"]-c["success"])
    timing=dict(
        half_point=changes["all"][0]>=Fraction(1,200),
        four_blocks=sum(changes[f"block_{b}"][0]>0 for b in BLOCKS)>=4,
        three_processes=sum(changes[f"repeat_{r}"][0]>0 for r in PROCESSES)>=3,
        every_deletion=all(changes[f"omit_{b}"][0]>0 for b in BLOCKS),
        both_halves=all(changes[h][0]>0 for h in ("lower12","upper12")))
    tasks=dict(
        all_processes=all(changes[f"repeat_{r}"][1]>0 for r in PROCESSES),
        every_deletion=all(changes[f"omit_{b}"][1]>0 for b in BLOCKS),
        each_task=all(groups["all"][candidate][t+"_success"]>=groups["all"][base][t+"_success"]
                      for t in TASKS))
    absolute=all(changes[k][0]>0 for k in ("fast","slow")) if supported else None
    return dict(timing=all(timing.values()),timing_checks=timing,absolute=absolute,
                task=all(tasks.values()),task_checks=tasks,
                differences={k:dict(reduction_pp=float(d*100),native_change=y)
                             for k,(d,y) in changes.items()})


def guard_test(groups):
    a,b=groups["all"]["guarded"],groups["all"]["proactive"]
    changed=[i for i in BLOCKS if groups[f"block_{i}"]["guarded"]["actual_changed_first_batch"]]
    affected=[i for i in BLOCKS if groups[f"block_{i}"]["proactive"]["clients_over_four"]]
    exposure=dict(ten_changes=a["actual_changed_first_batch"]>=10,
                  three_changed_blocks=len(changed)>=3,three_affected=b["clients_over_four"]>=3,
                  two_affected_blocks=len(affected)>=2)
    criteria=dict(
        fewer_affected=a["clients_over_four"]<b["clients_over_four"],
        deletions=all(groups[f"omit_{i}"]["guarded"]["clients_over_four"]
                      <=groups[f"omit_{i}"]["proactive"]["clients_over_four"] for i in BLOCKS),
        p95=a["p95_max"]<=b["p95_max"],
        runs=rate(a,"consecutive")<=rate(b,"consecutive"),
        loss=rate(a)-rate(b)<=Fraction(1,200),
        native=a["success"]>=b["success"])
    return dict(exposure=all(exposure.values()),exposure_checks=exposure,benefit_checks=criteria,
                benefit=all(criteria.values()) if all(exposure.values()) else None,
                changes=a["actual_changed_first_batch"],blocks_changed=changed,
                violations=b["clients_over_four"],blocks_affected=affected)


def decide(groups,support):
    adequate=all(support[k]["cells"]>=4 and len(support[k]["blocks"])>=3 for k in ("fast","slow"))
    comparison={f"{a}_vs_{b}":compare(groups,a,b,adequate) for a,b in
                [("single","fixed"),("proactive","fixed"),("proactive","single"),("guarded","fixed")]}
    guard=guard_test(groups)
    all_rows=groups["all"]
    controls=all(r["delayed_latch"]==0 for r in all_rows.values())
    f=all_rows["fixed"]
    checks={}
    for m in MODES[1:]:
        result=comparison[m+"_vs_fixed"]
        c=all_rows[m]
        checks[m]=dict(audit=controls,timing=result["timing"],absolute=result["absolute"] is True,
                       late=rate(c,"late")<=Fraction(1,100),
                       runs=rate(c,"consecutive")<=rate(f,"consecutive"),
                       p95=c["p95_max"]<=f["p95_max"],ceiling=c["longest"]<=4,
                       native=c["success"]>=f["success"])
    screened={m:all(row.values()) for m,row in checks.items()}
    keep=[m for m in MODES[1:] if screened[m] and (m!="guarded" or guard["benefit"] is True)]
    if "single" in keep and "proactive" in keep:
        test=comparison["proactive_vs_single"]
        keep.remove("single" if test["timing"] and test["absolute"] else "proactive")
    return dict(absolute_coverage=adequate,first_eligible_latch=controls,
                comparisons=comparison,guard=guard,operational_checks=checks,
                operational=screened,advance=keep,reference_only=not keep)


def reconcile(groups,result,measure,dispatch,ref):
    for k in ("comparisons","first_eligible_latch","operational_checks","operational"):
        check(result[k]==ref[k],"independent decision mismatch on "+k)
    for k,v in ref["guard"].items():
        check(result["guard"][k]==v,"disagreement on guard "+k)
    check(result["absolute_coverage"]==ref["speed"]["support"],"speed coverage mismatch")
    for name,cell in measure["cells"].items():
        audit=ref["speed"]["cells"][name]
        check((cell["pre_ns"],cell["pooled_ns"],cell["speed"])==
              (audit["first_ns"],audit["all_twenty_ns"],audit["speed"]),"probe mismatch")
    check(set(groups)==set(ref["groups"]),"missing subgroup")
    mapping=dict(consecutive="repeated",success="at_cutoff",fallback_steps="fallback",
                 episodes="runs",right_censored="censored",delayed_latch="late_poll",
                 guarded_changed_first_batch="first_batch_changes",per_hour="native_per_hour")
    for name,arms in groups.items():
        for arm,x in arms.items():
            y=ref["groups"][name][arm]
            for k in list(mapping)+["assigned","loss","issued","unissued","denied","late","longest",
                                    "p95_max","clients_over_four","longest_denied","p95_denied",
                                    "long_runs","censored_long_runs","reserved_ns","drain_ns","spill_ns",
                                    "initial_ns","probe_ns","with_spill_and_initial","overruns"]:
                check(x[k]==y[mapping.get(k,k)],f"independent mismatch {name} {arm} {k}")
            for label in ("common","full"):
                for metric in ("loss","issued"):
                    check(x[label+"_"+metric]==y[label][metric],"window matching disagreement")
            for task in TASKS:
                for suffix in ("_success","_assigned"):
                    check(x[task+suffix]==y[task+suffix],"task counts disagree")
            if name=="all":
                d=dispatch["by_mode"][arm]
                check(d["durations"]["evaluation"]["p95_ns"]==y["p95_poll_ns"] and
                      d["durations"]["final_decision_to_model"]["p95_ns"]==y["p95_plan_ns"],
                      "dispatch cost mismatch")


def report(folder):
    def read(name):
        return json.loads((folder/(name+".json")).read_bytes())
    groups,measure=read("groups"),read("measure")
    result=decide(groups,measure["support"])
    reviewer,model=read("referee"),read("replay")
    reconcile(groups,result,measure,read("dispatch"),reviewer)
    check(set(reviewer["replay"])==set(model["scenarios"]),"different replay scenarios")
    for label,independent in reviewer["replay"].items():
        pooled=model["scenarios"][label]["all"]
        for k in ["issued","observed","self_model","self_status_changes"] + [
                m+s for m in MODES for s in ("_loss","_affected","_longest")]:
            check(pooled[k]==independent[k],f"independent replay mismatch {label} {k}")
    return dict(result,reviewer_agreement=True,verified_groups=len(groups))


if __name__=="__main__":
    print(json.dumps(report(Path(sys.argv[1])),indent=2,sort_keys=True,allow_nan=False))
