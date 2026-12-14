"""Audit actual handoffs, command provenance, and pacing in a short live run."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import Path
import statistics

from caia.handoff import handoff_tick


def audit(rows,n,windows,dt,status):
    if not rows or rows[0]["kind"]!="initial" or any(x["clients"]!=n for x in rows):
        raise ValueError("missing initial batch or wrong client count")
    steps=[x for x in rows if x["kind"]=="step"]
    responses=[x for x in rows if x["kind"]=="response"]
    expected_count=5*(windows+1)
    if not steps or status not in ("complete","terminal","response_deadline"):
        raise ValueError("missing clock events or unexpected status")
    if len(steps)>expected_count or (status=="complete" and len(steps)!=expected_count):
        raise ValueError("incomplete run labeled complete")
    last_window=(len(steps)-1)//5
    if [r["window"] for r in responses]!=list(range(1,last_window+1)):
        raise ValueError("response gap")
    if status=="response_deadline" and (not responses or len(steps)%5):
        raise ValueError("deadline stop requires a completed response window")
    # The single control thread emits each response after its window's final step.
    kinds=["initial"]
    for w in range(last_window+1):
        kinds.extend(["step"]*min(5,len(steps)-5*w))
        if w:
            kinds.append("response")
    if kinds!=[r["kind"] for r in rows]:
        raise ValueError("unexpected or misplaced trace record")
    for batch in [rows[0],*responses]:
        actions=batch["actions"]
        if len(actions)!=n or any(len(chunk)!=10 or any(
                len(cmd)!=7 or not all(map(isfinite,cmd)) for cmd in chunk) for chunk in actions):
            raise ValueError("invalid policy output")
    start=steps[0]["latch_ns"]
    last_end=start
    clock_times=[None]*n
    lag=[]
    overruns=0
    latencies=[]
    handoffs=Counter()
    async_windows=set()
    for r in responses:
        t0=start+r["window"]*5*dt
        service=r["service"]
        if not (t0==r["nominal_capture_ns"]<=r["observed_ns"]<=r["submitted_ns"]
                <=service["start_ns"]<service["finish_ns"]) or r["deadline_ns"]!=t0+5*dt:
            raise ValueError("response timestamp order")
        earliest=handoff_tick(t0,service["finish_ns"],dt)
        used=r["used_tick"]
        observed_ticks=min(5,len(steps)-5*r["window"])
        if used is not None and not (type(used) is int and earliest<=used<observed_ticks):
            raise ValueError("update used before ready or after expiry")
        final=r["window"]==last_window
        if r["terminal"]!=(final and status=="terminal"):
            raise ValueError("response terminal flag conflicts with run status")
        if (not r["terminal"] and r["missing_at_deadline"]!=(final and status=="response_deadline")
                or r["missing_at_deadline"] and used is not None):
            raise ValueError("deadline flag conflicts with run status or installation")
        if service["finish_ns"]>=r["deadline_ns"] and not r["missing_at_deadline"]:
            raise ValueError("unreported expiry")
        handoffs[str(used) if used is not None else "none"]+=1
        latencies.append((service["finish_ns"]-t0)/1e6)
    for i,x in enumerate(steps):
        w,k=divmod(i,5)
        if (w,k)!=(x["window"],x["tick"]) or x["latch_ns"]!=start+i*dt:
            raise ValueError("control tick gap")
        if w:
            r=responses[w-1]
            fresh=r["used_tick"] is not None and k>=r["used_tick"]
            source=r if fresh else (responses[w-2] if w>1 else rows[0])
            index=k if fresh else k+5
        else:
            fresh,source,index=False,rows[0],k
        if fresh!=x["from_new"] or x["command"]!=[a[index] for a in source["actions"]]:
            raise ValueError("unaligned action")
        if len(x["events"])!=n or x["actual_ns"]<max(x["latch_ns"],last_end):
            raise ValueError("missing clients or early execution")
        if w and k==0 and not (last_end<=r["observed_ns"]<=r["submitted_ns"]<=x["actual_ns"]):
            raise ValueError("capture outside inter-step interval")
        if any(e["done"] for e in x["events"])!=(status=="terminal" and i==len(steps)-1):
            raise ValueError("terminal step conflicts with run status")
        lag.append((x["actual_ns"]-x["latch_ns"])/1e6)
        overruns+=int(max(event["end_ns"] for event in x["events"])>x["latch_ns"]+dt)
        for robot,event in enumerate(x["events"]):
            if event["robot"]!=robot or not max(last_end,x["actual_ns"])<=event["begin_ns"]<event["end_ns"]:
                raise ValueError("bad physics timing")
            last_end=event["end_ns"]
            if w and event["begin_ns"]<r["service"]["finish_ns"] and event["end_ns"]>r["service"]["start_ns"]:
                async_windows.add(w)
            previous=clock_times[robot]
            if previous is not None and not isclose(event["time_s"]-previous, dt/1e9,abs_tol=1e-9):
                raise ValueError("physics clock mismatch")
            clock_times[robot]=event["time_s"]
    # A terminal step bypasses waiting for the cutoff. A pending future at
    # that earlier poll alone is insufficient evidence of a deadline miss.
    misses=sum(x["missing_at_deadline"] and (not x["terminal"] or
               x["service"]["finish_ns"]>=x["deadline_ns"]) for x in responses)
    return dict(clients=n,status=status,control_ticks=len(steps),robot_steps=len(steps)*n,
                requested_batches=len(responses),batches_overlapping_physics=len(async_windows),
                deadline_misses=misses,overrun_ticks=overruns,max_latch_lag_ms=max(lag),
                median_ready_ms=statistics.median(latencies) if latencies else None,
                max_ready_ms=max(latencies,default=None),installed_ticks=dict(handoffs),
                trace_consistent=True,full_paced_run=(status=="complete" and not misses
                and not overruns and len(async_windows)==windows))


def report(root):
    manifest=json.loads((root/"manifest.json").read_text())
    statuses=json.loads((root/"status.json").read_text())
    if set(statuses)!={"1","2"}:
        raise ValueError("need both runs")
    results=[]
    for n in (1,2):
        raw=(root/f"live_{n}.jsonl").read_bytes()
        result=audit([json.loads(x) for x in raw.splitlines()],n,manifest["windows"],
                     manifest["period_ns"],statuses[str(n)]["status"])
        results.append(dict(trace_sha256=sha256(raw).hexdigest(),**result))
    return dict(scope="Paced single-host controller engineering check, no outcome or contention claim.",
                results=results)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("run",type=Path)
    print(json.dumps(report(p.parse_args().run),indent=2))
