"""Reconstruct the server's event frontier for every pass, including waits."""
from collections import Counter, defaultdict
import json
from math import ceil
from pathlib import Path
import sys

from b0.control import TTL
from b0.plan import wait_until
from b3.plan import MODES, dispatch, schedule


def check(condition, msg):
    if not condition:
        raise ValueError(msg)


def distribution(times):
    values = sorted(times)
    if not values:
        return dict(n=0, sum_ns=0)
    return dict(n=len(values), sum_ns=sum(values), max_ns=values[-1],
                **{f"p{p}_ns":values[ceil(len(values)*p/100)-1] for p in (50,95,99)})


def verify(row, cfg, samples, counts):
    events = row["events"]
    ledger = iter(row["ledger"])
    entries = {(r["robot"],r["window"]):r for c in row["robots"] for r in c["requests"]}
    latest = [0]*6
    closed = set()
    headers = {}
    index = 0
    last = row["base"]
    costs = {int(k):v for k,v in cfg["profile_ns"].items()}
    planning, tail = cfg["planning_ns"], cfg["return_ns"]
    mode = row["version"]
    counts["trials"] += 1
    started = None
    cpu = 0
    waiting = False
    extended = False

    def advance(stop, before):
        nonlocal index, last
        check(index <= stop <= len(events), "nonmonotone event cursor")
        for e in events[index:stop]:
            i, w = e["robot"], e["window"]
            check(row["base"] <= e["arrival"] <= e["seen_ns"] <= before
                  and last <= e["seen_ns"] and i not in closed, "future or closed event")
            last = e["seen_ns"]
            if e["kind"] == "drain":
                check(w == latest[i] == len(row["robots"][i]["requests"])
                      and row["robots"][i]["steps"][-1]["end"] <= e["arrival"],"invalid drain")
                closed.add(i)
                continue
            check(e["kind"] == "request" and w == latest[i]+1, "bad request order")
            h = entries[i,w]
            check(h["sent"] <= e["arrival"], "request queued before sending")
            if str(i) in headers:
                old = headers.pop(str(i))
                replacement = next(ledger)
                check(replacement["kind"] == "superseded" and replacement["request"] == old
                      and last <= replacement["decision"] <= before
                      and old["capture"]+TTL <= e["arrival"], "supersession drift")
                last = replacement["decision"]
            latest[i] = w
            headers[str(i)] = dict({k:h[k] for k in (
                "robot","window","capture","observed","sent","observation","key")},
                enqueued=e["arrival"])
        index = stop

    for p in row["passes"]:
        begin, end = p["begin"], p["end"]
        advance(p["seen"],begin)
        check(last <= begin <= end and headers, "bad pass clock")
        check(sorted([v["robot"],v["window"]] for v in headers.values()) == p["pending"],
              "visibility mismatch")
        args = (headers,begin,costs,planning,tail)
        timing = (row["offsets"],row["base"])
        until = dispatch(*args,mode,*timing,latest,closed,48)
        check(until == p["until"] >= begin, "wait replay failed")
        if started is None:
            started = begin
        samples["evaluation"].append(end-begin)
        counts["passes"] += 1
        cpu += end-begin
        last = end
        if until > begin:
            waiting = True
            counts["wait_passes"] += 1
            if until > wait_until(*args,"fixed",*timing):
                extended = True
                counts["extended_passes"] += 1
            continue
        d = next(ledger)
        check(d["kind"] == "decision" and d["decision"] == begin
              and d["pending"] == headers and end <= d["sent"], "decision mismatch")
        counts["decisions"] += 1
        counts["decisions_after_wait"] += int(waiting)
        counts["decisions_after_extension"] += int(extended)
        samples["cumulative_evaluation_per_decision"].append(cpu)
        samples["non_evaluation_time_to_final_pass"].append(begin-started-(cpu-end+begin))
        counts["cumulative_over_planning"] += int(cpu > planning)
        for k in d["denied"]:
            del headers[k]
        if d["batches"]:
            s = d["service"]
            size = len(d["batches"][0])
            check(s["start_ns"] >= end, "inference started before plan")
            samples["final_decision_to_model"].append(s["start_ns"]-begin)
            samples["including_wait_to_model"].append(s["start_ns"]-started)
            samples[f"service_{size}"].append(s["total_ns"])
            counts[f"over_service_{size}"] += int(s["total_ns"] > costs[size])
            counts["final_over_planning"] += int(s["start_ns"]-begin > planning)
            for k in d["batches"][0]:
                h = headers.pop(k)
                samples["enqueue_to_model"].append(s["start_ns"]-h["enqueued"])
        last = d["sent"]
        waiting = extended = False
        started = None
        cpu = 0
    advance(len(events),row["finished_ns"])
    check(not headers and started is None and len(closed)==6 and next(ledger,None) is None
          and last <= row["finished_ns"], "incomplete replay")


def report(paths):
    cfg = json.loads(Path("paper2/b2/profiles.json").read_text())["profiles"]["updated"]
    out = {}
    for mode in MODES:
        durations = defaultdict(list)
        counts = Counter()
        for repeat,path in enumerate(paths,1):
            for block,phase,_ in schedule(repeat):
                row = json.loads((path/f"b{block}_n6_{phase}_{mode}.json").read_bytes())
                check(row["version"]==row["mode"]==mode and row["repeat"]==repeat, "wrong mode")
                verify(row,cfg,durations,counts)
        out[mode] = dict(counts=counts,durations={k:distribution(v) for k,v in durations.items()})
    return out


if __name__ == "__main__":
    check(len(sys.argv)==3, "supply both B3 run directories")
    print(json.dumps(report([Path(s) for s in sys.argv[1:]]),indent=2,sort_keys=True))
