"""Enumerate contested recipients and retain actual losing choices, without outcomes."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path

from b0.control import TTL, PERIOD
from b0.verify import optimum, substitutions
from b1.screen import prefix


def budget(p):
    return ({int(k):v for k,v in p["profile_ns"].items()},p["return_ns"],p["planning_ns"])


def feasible_sets(ddls, now, profile):
    """All cardinality-maximal recipient sets, without cost or deadline tie-breaking."""
    costs,ret,planning = budget(profile)
    # Same dispatch model as b0.plan. Planning paid once for the visible queue.
    solo = {k for k,t in ddls.items() if now+costs[1]+ret+planning<t}
    width = len(solo)
    earliest = {frozenset():now+planning}
    for count in range(1,width+1):
        for members in combinations(sorted(solo),count):
            group = frozenset(members)
            best = None
            for n in range(1,count+1):
                for batch in combinations(members,n):
                    start = earliest.get(group.difference(batch))
                    if start is None:
                        continue
                    end = start+costs[n]
                    if end+ret < min(ddls[k] for k in batch) and (best is None or end<best):
                        best = end
            if best is not None:
                earliest[group]=best
    admitted=max(map(len,earliest))
    choices = [g for g in earliest if len(g)==admitted]
    if admitted != optimum(ddls,now,costs,ret,planning)[0]:
        raise ValueError("inconsistent optimal count")
    return dict(solo=sorted(solo),shortfall=len(solo)-admitted,maximum=admitted,
                choices=[sorted(g) for g in choices])


def exchange(t,a,b,keep):
    """Retain the actual peers, and any extra clients made possible by faster service."""
    possible = {frozenset(g) for g in t["choices"]}
    return any(a in g and b not in g and keep <= g and (g-{a})|{b} in possible for g in possible)


def inspect(row,event,j,profiles):
    q = event["pending"]
    now = event["decision"]
    ddls = {k:x["capture"]+TTL for k,x in q.items()}
    version = row["version"]
    live = profiles[version]
    stats = {k:feasible_sets(ddls,now,p) for k,p in profiles.items()}
    batches = event["batches"]
    admitted = {k for g in batches for k in g}
    if sorted(admitted) not in stats[version]["choices"] or set(event["denied"]) != set(q)-admitted:
        raise ValueError("unexpected admission")
    serving = substitutions(batches,ddls,now,*budget(live))
    members = batches[0] if batches else []
    predicted = now+live["planning_ns"]+live["return_ns"]+(
                live["profile_ns"][str(len(members))] if members else 0)
    order = sorted(event["denied"],key=lambda b:(ddls[b],q[b]["enqueued"],b))
    alternatives = []
    for a in members:
        for b in order:
            if (a,b) not in serving:
                continue
            supported = {k:exchange(t,a,b,admitted-{a}) for k,t in stats.items()}
            alternatives.append(dict(grant=a,swap_in=b,ticks=[1+(predicted-q[k]["capture"])//PERIOD
                                                               for k in (a,b)],supported=supported))
    clients = {}
    for k,h in q.items():
        f = prefix(row,int(k),h["window"])
        clients[k] = dict(window=h["window"],remaining_ns=ddls[k]-now,
            buffer=f["buffer"],previous_loss=not f["buffer"],contact=f["contact"],stale=f["stale_steps"],
            solo_slack_ns={s:ddls[k]-now-p["planning_ns"]-p["return_ns"]-p["profile_ns"]["1"]
                           for s,p in profiles.items()})
    return dict(index=j,decision=now,clients=clients,denied=order,admitted=sorted(admitted),
                batches=batches,models=stats,substitutions=alternatives)


def metrics(records,model):
    c=Counter(decisions=0,denied=0,impossible=0,shortfall_decisions=0,
              shortfall_requests=0,choices=0,actual_pairs=0,pairs=0,actionable=0,
              denied_impossible=0,denied_any_max=0,denied_all_max=0,denied_no_max=0,
              repeat_loser=0,contact_loser=0,with_both_buffers=0)
    for r in records:
        t=r["models"][model]
        c["decisions"]+=1
        c["denied"]+=len(r["denied"])
        c["impossible"]+=len(r["clients"])-len(t["solo"])
        c["shortfall_decisions"]+=t["shortfall"]>0
        c["shortfall_requests"]+=t["shortfall"]
        c["choices"]+=len(t["choices"])>1
        for b in r["denied"]:
            c["denied_impossible"]+=b not in t["solo"]
            c["denied_any_max"]+=any(b in g for g in t["choices"])
            c["denied_all_max"]+=all(b in g for g in t["choices"])
            c["denied_no_max"]+=not any(b in g for g in t["choices"])
        c["actual_pairs"]+=len(r["substitutions"])
        valid=[x for x in r["substitutions"] if x["supported"][model]]
        c["actionable"]+=bool(valid)
        c["pairs"]+=len(valid)
        c["repeat_loser"]+=sum(r["clients"][k]["previous_loss"] for k in {x["swap_in"] for x in valid})
        c["contact_loser"]+=sum(r["clients"][k]["contact"] for k in {x["swap_in"] for x in valid})
        c["with_both_buffers"]+=sum(all(r["clients"][x[k]]["buffer"] for k in ("grant","swap_in"))
                                      for x in valid)
    return dict(c)


def report(root, fleet, profiles, oracle):
    rows,chosen={},[]
    for name,info in sorted(fleet["workloads"].items()):
        data=(root/(name+".json")).read_bytes()
        h=sha256(data).hexdigest()
        if h != fleet["sha256"][name+".json"]:
            raise ValueError("trial changed")
        row=json.loads(data)
        prior,later=[],[]
        for j,d in enumerate(row["ledger"]):
            if d["kind"]!="decision":
                continue
            target=prior if d["decision"]<info["first_exit_ns"] else later
            target.append(inspect(row,d,j,profiles))
        if len(prior)!=info["stats"]["decisions_before_first_exit"]:
            raise ValueError("incomplete pre-exit census")
        first = next(((r,s) for r in prior for s in r["substitutions"] if s["supported"]["fast"]),None)
        if first:
            r,s=first
            chosen.append(dict(name=name,block=row["block"],version=row["version"],sha256=h,
                 index=r["index"],**s,clients=r["clients"],
                 oracle_fast=oracle["workloads"][name]["before_first_exit"]["fast"]["feasible"]))
        rows[name]=dict(version=row["version"],before=prior,after=later)
    pools={}
    for version in ("original","updated"):
        pools[version]={}
        for scope in ("before","after"):
            records=[r for trial in rows.values() if trial["version"]==version for r in trial[scope]]
            pools[version][scope]={k:metrics(records,k) for k in profiles}
    return dict(totals=pools,selected=chosen,workloads=rows,
                scope="Visible-queue planning cost paid once. Solo means individually feasible. "
                      "Choices count snapshots with multiple maximum recipient sets. Actionable counts "
                      "a first-slot same-cost actual substitution surviving the named model's maximum "
                      "sets while keeping other admissions. Denied counts explicit planning denials. "
                      "Repeated and contact losers count distinct substitutable losers in each decision. "
                      "Shortfalls and impossible requests are exposures to queue snapshots, not unique clients.")


if __name__=="__main__":
    p=ArgumentParser()
    for arg in ("root","fleet","profiles","oracle"):
        p.add_argument(arg,type=Path)
    args=p.parse_args()
    read=lambda f:json.loads(f.read_bytes())
    data=report(args.root,read(args.fleet),read(args.profiles)["profiles"],read(args.oracle))
    print(json.dumps(data,sort_keys=True,separators=(",",":")))
