"""Validate paired log provenance and count pre-dispatch opportunities."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from math import isfinite
from pathlib import Path
from statistics import median

from caia import batching, handoff


def require(ok,why):
    if not ok:
        raise ValueError(why)


def valid_chunk(chunk):
    return len(chunk)==10 and all(len(a)==7 and all(isfinite(v) for v in a) for a in chunk)


def audit(row,meta):
    n=row["clients"]
    dt=meta["period_ns"]
    windows=row["windows"]
    tail=meta["return_ns"]
    allowance=meta["planning_ns"]
    profile={int(k):v for k,v in meta["profile_ns"].items()}
    require(n in meta["clients"] and windows==meta["windows"] and
            len(row["initial"])==n and [r["robot"] for r in row["robots"]]==list(range(n)),
            "incomplete workload")
    require(all(valid_chunk(chunk) for chunk in row["initial"]), "invalid initial actions")
    served={}
    carried={}
    finish=0
    stats=Counter()
    choices=Counter()
    sizes=Counter()
    # After a client ends, subsequent work no longer has the original client count.
    first_exit=min((r["requests"][-1]["expiry"] if r["reason"]=="expired"
                    else max(r["steps"][-1]["end"], r["steps"][-1]["latch"]+dt))
                   for r in row["robots"])
    for d in row["ledger"]:
        q=d["pending"]
        now=d["decision"]
        require(now>=finish,"overlapping dispatches")
        require(all(q.get(key)==v for key,v in carried.items()),"pending request lost or changed")
        for key,v in q.items():
            i=int(key)
            w=v["window"]
            require(0<=i<n and v["robot"]==i and 1<=w<=len(row["robots"][i]["requests"])
                    and (i,w) not in served and v["sent"]<=v["enqueued"]<=now, "invalid pending request")
            r=row["robots"][i]["requests"][w-1]
            require(all(v[k]==r[k] for k in ("window","capture","observed","sent","key")),
                    "pending request mismatch")
        pending=[batching.Request(i,x["enqueued"],x["capture"]+5*dt-1-tail) for i,x in q.items()]
        batches=batching.plan_batches(pending,now_ns=now,duration_ns=profile,
                                      gpu_free_ns=now+allowance,max_wait_ns=row["wait_ns"])
        require([[int(r.request_id) for r in b.requests] for b in batches]==d["batches"]
                and [b.finish_ns for b in batches]==d["finishes"]
                and all(b.on_time for b in batches)==d["on_time"],"dispatch replay")
        stats["dispatches"]+=1
        stats["dispatches_before_first_exit"]+=int(now<first_exit)
        sizes[len(d["batches"][0])]+=1
        if len(batches)==1:
            stats["one_batch"]+=1
        else:
            stats["split_on_time" if d["on_time"] else "split_overload"]+=1
        if not d["on_time"]:
            stats["predicted_overload"]+=1
        if len(q)>1:
            stats["multiple_pending"]+=1
        # Reconstruct alternative assignments using only pre-dispatch estimates.
        any_swap=False
        for a,b in batching.exchanges(batches):
            def client(key):
                v=q[key]
                return handoff.Request(key+"."+str(v["window"]), v["capture"],dt,remaining=5)
            first,second=[b.finish_ns+tail for b in batches[:2]]
            work=batches[-1].finish_ns-batches[0].start_ns
            shape=str([len(b.requests) for b in batches])
            swap=handoff.assess_swap(client(a.request_id),client(b.request_id),"actual",
                                      handoff.Plan(first,second,work,shape),
                                      handoff.Plan(second,first,work,shape),decision_ns=now)
            choices[swap.reason]+=1
            if swap.reason=="buffer_end":
                lo=[pair[0] for pair in swap.bounds]
                stats["boundary_only_candidates"]+=int(lo[0]<lo[1] and lo[2]<lo[3])
            if swap.slots:
                any_swap=True
                if len(batches[0].requests)==len(batches[1].requests):
                    stats["same_size_candidates"]+=1
        stats["decisions_with_timing_choice"]+=int(any_swap)
        service=d["service"]
        require(now<=service["start_ns"]<service["finish_ns"]<=d["sent"],"server ordering")
        require(service["finish_ns"]-service["start_ns"]==service["total_ns"]==
                service["transform_ns"]+service["sample_ns"]+service["decode_ns"],"service accounting")
        stats["above_frozen_budget"]+=int(service["total_ns"]>profile[len(d["batches"][0])])
        stats["over_planning_allowance"]+=int(service["start_ns"]-now>allowance)
        finish=d["sent"]
        for i in d["batches"][0]:
            v=q[str(i)]
            key=(i,v["window"])
            require(key not in served and v["robot"]==i and
                    v["capture"]<=v["observed"]<=v["sent"]<=v["enqueued"]<=now,"request timing")
            served[key]=(v,service)
        carried={k:v for k,v in q.items() if int(k) not in d["batches"][0]}
    require(not carried,"unserved pending request")
    delays=[]
    lags=[]
    capture_lag=[]
    installs=Counter()
    outcomes=Counter()
    for robot in row["robots"]:
        i=robot["robot"]
        outcomes[robot["reason"]]+=1
        steps=robot["steps"]
        updates=robot["requests"]
        require(robot["t0"]==row["base"]+i*row["spacing_ns"] and
                len(steps)>0 and len(updates)==(len(steps)-1)//5 and len(updates)<=windows,"episode length")
        if robot["reason"]=="complete":
            require(len(steps)==5*(windows+1),"false completion")
        require(robot["reason"] in ("complete","terminal","expired"),"reason missing")
        overlap=set()
        previous=None
        for j,r in enumerate(updates,1):
            v,s=served[i,j]
            require(valid_chunk(r["actions"]), "invalid actions")
            require(steps[j*5-1]["end"]<=r["observed"]<=r["sent"]<=steps[j*5]["begin"],
                    "observation clock")
            require(r["window"]==j and all(r[k]==v[k] for k in ("capture","observed","sent","key")) and
                    r["capture"]==robot["t0"]+5*dt*j and r["ready"]>=s["finish_ns"]
                    and r["expiry"]==r["capture"]+5*dt,"response consistency")
            delays.append((r["ready"]-r["capture"])/1e6)
            capture_lag.append((r["observed"]-r["capture"])/1e6)
            stats["return_over_allowance"]+=int(r["ready"]-s["finish_ns"]>tail)
            stats["late"]+=int(r["late"])
            stats["on_time_tick_5"]+=int(not r["late"] and r["ready"]>=r["capture"]+4*dt)
            stats["early_unused"]+=int(not r["late"] and r["ready"]<r["capture"]+4*dt and r["used"] is None)
            require(r["ready"]<r["expiry"] or r["late"],"undercounted late response")
            require(not r["late"] or (j==len(updates) and robot["reason"]!="complete"),"continued past expiry")
            if r["used"] is not None:
                require(1<=r["used"]<min(5,len(steps)-5*j) and
                        r["ready"]<r["capture"]+dt*r["used"],"late command")
            installs[str(r["used"]) if r["used"] is not None else "none"]+=1
        require(robot["reason"]!="expired" or updates[-1]["late"],"bad expiry")
        for pos,x in enumerate(steps):
            w,j=divmod(pos,5)
            require((w,j)==(x["w"],x["j"]) and x["latch"]==robot["t0"]+dt*pos
                    and x["latch"]<=x["begin"]<x["end"],"clock order")
            if previous is not None:
                require(x["begin"]>=previous["end"] and
                        abs(x["time_s"]-previous["time_s"]-dt/1e9)<1e-8,"simulation clock drift")
            previous=x
            lags.append((x["begin"]-x["latch"])/1e6)
            stats["overruns"]+=int(x["end"]>x["latch"]+dt)
            fresh=False
            if w:
                _,s=served[i,w]
                if x["begin"]<s["finish_ns"] and x["end"]>s["start_ns"]:
                    overlap.add(w)
                used=updates[w-1]["used"]
                fresh=used is not None and used<=j
            source=w if fresh or not w else w-1
            actions=updates[source-1]["actions"] if source else row["initial"][i]
            index=j if fresh or not w else j+5
            require(x["fresh"]==fresh and x["command"]==actions[index],"action provenance")
        stats["overlap_requests"]+=len(overlap)
        stats["robot_steps"]+=len(steps)
    require(len(served)==len(delays),"unmatched dispatch")
    stats["requests"]=len(delays)
    stats["unissued_windows"]=windows*n-len(delays)
    return dict(clients=n,spacing_ns=row["spacing_ns"],wait_ns=row["wait_ns"],stats=stats,
                client_end=outcomes,batch_histogram=sizes,exchange_reasons=choices,install_tick=installs,
                median_ready_ms=median(delays) if delays else None,max_lag_ms=max(lags),
                max_capture_lag_ms=max(capture_lag,default=None),
                error_free_pacing=(stats["overruns"]==0 and stats["late"]==0))


def report(root):
    meta=json.loads((root/"manifest.json").read_text())
    runs={}
    for n in meta["clients"]:
        for spacing,wait in product(([0] if n==1 else [0,5*meta["period_ns"]//n]),
                                    ([0] if n==1 else [0,5_000_000])):
            name=f"n{n}_spacing{spacing}_wait{wait}"
            data=(root/(name+".json")).read_bytes()
            row=json.loads(data)
            require((n,spacing,wait)==(row["clients"],row["spacing_ns"],row["wait_ns"]),"workload ID")
            runs[name]=dict(sha256=sha256(data).hexdigest(),**audit(row,meta))
    totals=Counter()
    for run in runs.values():
        totals.update(run["stats"])
    return dict(scope="Engineering checks only. No performance, prevalence or counterfactual claim.",
                totals=totals,workloads=runs)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("run",type=Path)
    print(json.dumps(report(parser.parse_args().run),indent=2))
