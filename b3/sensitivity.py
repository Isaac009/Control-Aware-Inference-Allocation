"""Post-protocol sensitivity only. Hold each observed arrival stream fixed."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

from b0.control import TTL
from b0.plan import plan
from b3.plan import MODES, dispatch, schedule
from b3.dispatch_audit import check, distribution


def replay(row, mode, predicted, service):
    """Use reader stamps as visibility times. Actions and success are undefined."""
    base = row["base"]
    offsets = row["offsets"]
    costs = {int(k):v for k,v in predicted["profile_ns"].items()}
    planning, tail = predicted["planning_ns"], predicted["return_ns"]
    actual = {int(k):v for k,v in service["profile_ns"].items()}
    timeline = sorted(row["events"],key=lambda e:e["arrival"])
    now, index = base,0
    latest = [0]*6
    closed, queue, rejected, issued = set(),{},set(),set()
    while index<len(timeline) or queue:
        if not queue:
            now = max(now,timeline[index]["arrival"])
        while index<len(timeline) and timeline[index]["arrival"]<=now:
            e = timeline[index]
            index += 1
            i,w = e["robot"],e["window"]
            if e["kind"]=="drain":
                closed.add(i)
                continue
            if str(i) in queue:
                old = queue.pop(str(i))
                check(old["capture"]+TTL<=e["arrival"],"premature supersession")
                rejected.add((i,old["window"]))
            latest[i] = w
            queue[str(i)] = dict(robot=i,window=w,capture=base+offsets[i]+TTL*w,
                                 enqueued=e["arrival"])
            issued.add((i,w))
        if not queue:
            continue
        target = dispatch(queue,now,costs,planning,tail,mode,offsets,base,latest,closed,48)
        if target>now:
            now = min(target,timeline[index]["arrival"]) if index<len(timeline) else target
            continue
        batches = plan(queue,now,costs,planning,tail)
        for k in set(queue).difference(key for group in batches for key in group):
            r = queue.pop(k)
            rejected.add((r["robot"],r["window"]))
        now += planning
        if batches:
            now += actual[len(batches[0])]+tail
            for k in batches[0]:
                r = queue.pop(k)
                check(now<r["capture"]+TTL,"service exceeded common p95")
    check(len(issued)==sum(len(c["requests"]) for c in row["robots"])
          and len(closed)==6,"missing events")
    return rejected


def measure(row, samples):
    labels = ["B2_updated"] if row["version"]=="updated" else [
        f'run{row["repeat"]}_{row["mode"]}', f'run{row["repeat"]}_block{row["block"]}',
        row["mode"]]
    for label in labels:
        sample = samples[label]
        for event in row["ledger"]:
            if event.get("batches"):
                width = len(event["batches"][0])
                s = event["service"]
                for k in ("total_ns","transform_ns","sample_ns","decode_ns"):
                    sample[f"{width}_{k}"].append(s[k])
                for key in event["batches"][0]:
                    r = event["pending"][key]
                    sample["served_enqueue_ns"].append(r["enqueued"]-r["capture"])
        for event in row.get("events",[]):
            if event["kind"]=="request":
                capture = row["base"]+row["offsets"][event["robot"]]+TTL*event["window"]
                sample["enqueue_ns"].append(event["arrival"]-capture)
                sample["visibility_lag_ns"].append(event["seen_ns"]-event["arrival"])


def report(roots):
    p95 = json.loads(Path("paper2/b2/profiles.json").read_bytes())["profiles"]["updated"]
    median = json.loads(Path("paper2/b2/plans.json").read_bytes())["profiles"]["median"]
    samples, scenarios = defaultdict(lambda:defaultdict(list)),{}
    for path in sorted(Path("runs/b2_fleet_001").glob("b*_updated.json")):
        measure(json.loads(path.read_bytes()),samples)
    for repeat,root in enumerate(roots,1):
        for b,phase,arms in schedule(repeat):
            for source in arms:
                row = json.loads((root/f"b{b}_n6_{phase}_{source}.json").read_bytes())
                measure(row,samples)
                observed = {(c["robot"],r["window"]) for c in row["robots"] for r in c["requests"]
                            if r["actions"] is None or r["ready"]>=r["capture"]+TTL}
                n = sum(len(c["requests"]) for c in row["robots"])
                for label,service in [("median",median),("p95",p95)]:
                    outcomes = {m:replay(row,m,p95,service) for m in MODES}
                    counts = Counter(streams=1,issued=n,observed=len(observed),
                        self_loss=len(outcomes[source]),
                        self_status_changes=len(outcomes[source]^observed),
                        fixed_vs_proactive_changes=len(outcomes["fixed"]^outcomes["proactive"]),
                        calendar_vs_proactive_changes=len(outcomes["calendar"]^outcomes["proactive"]))
                    counts.update({m:len(x) for m,x in outcomes.items()})
                    groups = scenarios.setdefault(label,defaultdict(Counter))
                    for name in ("all",phase,"source_"+source,"repeat_"+str(repeat),"block_"+str(b)):
                        groups[name].update(counts)
    return dict(scenarios=scenarios,
        latencies={k:{field:distribution(v) for field,v in data.items()} for k,data in samples.items()},
        scope="Exploratory after process 1. For each of the 48 arrival streams, replay all three "
              "rules with B2 p95 planning, one curve for every executed call, a 0.5 ms dispatch cost "
              "and 2 ms return per batch. Denial-only decisions take 0.5 ms. No transport jitter, "
              "polling cost or synchronous drain cost. Each arm's value counts modeled losses. "
              "Self changes compare modeled versus live loss flags under the original rule. "
              "The tapes freeze reader arrivals and drains even if their timing or existence would "
              "change under a different controller. No simulated action, native outcome or causal claim.")


if __name__=="__main__":
    check(len(sys.argv)==3,"supply both B3 run directories")
    print(json.dumps(report([Path(s) for s in sys.argv[1:]]),indent=2,sort_keys=True))
