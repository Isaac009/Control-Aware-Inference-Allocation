"""Freeze the admission contrasts using clocks, assignments and buffer availability only."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from b0.control import PERIOD, TTL
from b0.plan import plan
from b0.verify import substitutions


def inspect_queue(row, d, costs, planning, tail):
    q = d["pending"]
    now = d["decision"]
    deadlines = {k: v["capture"]+TTL for k,v in q.items()}
    groups = plan(q,now,costs,planning,tail)
    pairs = substitutions(groups,deadlines,now,costs,tail,planning)
    def has_buffer(k):
        w = q[k]["window"]
        return w == 1 or row["robots"][int(k)]["requests"][w-2]["installed"]
    options = []
    if groups:
        ready = now+planning+costs[len(groups[0])]+tail
        for i in groups[0]:
            for j in sorted(q, key=lambda k:(deadlines[k],q[k]["enqueued"],k)):
                if (i,j) in pairs and has_buffer(i) and has_buffer(j):
                    options.append(dict(grant=i, swap_in=j, size=len(groups[0]),
                        windows=[q[k]["window"] for k in (i,j)],
                        ages_ns=[now-q[k]["capture"] for k in (i,j)],
                        predicted_ready=ready,
                        ticks=[(ready-q[k]["capture"])//PERIOD+1 for k in (i,j)]))
    return groups, options, len(pairs)


def screen(root, base=Path("paper2/evidence/stage_a.json")):
    root = Path(root)
    meta = json.loads((root/"manifest.json").read_text())
    cfg = meta["profile"]
    planning, tail = cfg["planning_ns"], cfg["return_ns"]
    online = {int(k):v for k,v in cfg["profile_ns"].items()}
    earlier = json.loads(base.read_text())["sensitivity"]
    tables = {"refit": online}
    for name in ("fleet_median", "frozen"):
        tables[name] = {int(k):v for k,v in earlier[name]["service_ns"].items() if int(k)<=6}
    by_mode = {mode:Counter() for mode in ("fixed","calendar")}
    cohorts = {}
    cells = {}
    events = {k:[] for k in by_mode}
    for block in (0,1):
        for n in (4,5,6):
            for phase in ("sync","spread","groups"):
                for mode in by_mode:
                    name = f"b{block}_n{n}_{phase}_{mode}"
                    data = (root/(name+".json")).read_bytes()
                    row = json.loads(data)
                    if (row["block"],row["mode"],row["phase"],len(row["robots"])) != (block,mode,phase,n):
                        raise ValueError("condition mismatch")
                    stop = min(r["steps"][-1]["end"] if r["terminal"] else
                               max(r["steps"][-1]["end"], r["steps"][-1]["tick"]+PERIOD)
                               for r in row["robots"])
                    stats = Counter(trials=1, assigned=n*meta["windows"], eligible=0,
                                    forecast_denials=0, late=0, denied=0, opportunities=0,
                                    missed_or_denied=0, multiple=0, decisions=0)
                    for r in row["robots"]:
                        for x in r["requests"]:
                            stats["issued"] += 1
                            if x["actions"] is None:
                                stats["denied"] += 1
                            elif x["ready"] >= x["capture"]+TTL:
                                stats["late"] += 1
                    stats["missed_or_denied"] = stats["denied"]+stats["late"]
                    stats["unissued"] = stats["assigned"]-stats["issued"]
                    chosen = None
                    for j,d in enumerate(row["ledger"]):
                        if d["kind"] != "decision":
                            stats["superseded"] += 1
                            continue
                        before = d["decision"] < stop
                        stats["decisions"] += 1
                        stats["multiple"] += int(len(d["pending"])>=2)
                        stats["pre_exit"] += int(before)
                        stats["forecast_denials"] += int(bool(d["denied"]))
                        candidates = {}
                        for label, costs in tables.items():
                            groups, opts, pairs = inspect_queue(row,d,costs,planning,tail)
                            if label == "refit":
                                if groups != d["batches"]:
                                    raise ValueError("schedule replay failed")
                                stats["opportunities"] += int(pairs>0)
                                stats["options"] += len(opts)
                            if opts and before:
                                stats["eligible_"+label] += 1
                            candidates[label] = opts
                        if not candidates["refit"] or not before:
                            continue
                        stats["eligible"] += 1
                        record = dict(name=name, sha256=sha256(data).hexdigest(), index=j,
                                      **candidates["refit"][0])
                        record["same_pair_support"] = {label:any(
                            (opt["grant"],opt["swap_in"],opt["size"]) ==
                            (record["grant"],record["swap_in"],record["size"]) for opt in opts)
                            for label,opts in candidates.items()}
                        if chosen is None:
                            chosen = record
                            events[mode].append(record)
                    stats["trials_with_choice"] = int(chosen is not None)
                    by_mode[mode].update(stats)
                    cell = cells.setdefault(f"n{n}_{phase}_{mode}",Counter())
                    cell.update(stats)
                    cohorts[name] = dict(stats=stats, first=chosen)
    selected = min(by_mode, key=lambda m:(by_mode[m]["missed_or_denied"]/by_mode[m]["issued"], m!="fixed"))
    return dict(scope="Development selection. Alternative profiles replan the observed queues only.",
                timing_tables=tables, by_mode=by_mode, cells=cells, selected=selected,
                first_per_trial=events, pilot=events[selected][:8], trials=cohorts)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    print(json.dumps(screen(p.parse_args().root),indent=2))
