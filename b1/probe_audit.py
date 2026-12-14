"""Compare original and all-pending batches on the same saved decision inputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from struct import pack

from b0.control import PERIOD, TTL
from b1.paired_audit import valid


def require(ok, message):
    if not ok:
        raise ValueError(message)


def values(batch):
    require(valid(batch), "nonfinite or malformed action chunk")
    return [x for cmd in batch for x in cmd]


def chunk_hash(batch):
    return sha256(b"float64(10, 7)" + pack("<70d", *values(batch))).hexdigest()


def slack(remaining, durations, planning):
    require(remaining.keys() == durations.keys(), "wrong client")
    return min(remaining[k] - planning - dt for k, dt in durations.items())


def audit(probe, row, rec, planning):
    require(rec["name"] == probe["source"] and len(probe["samples"]) == 24, "probe assignment")
    event = row["ledger"][rec["index"]]
    q, original = event["pending"], event["batches"][0]
    require(len(event["batches"]) == 1 and rec["grant"] in original and
            rec["swap_in"] in event["denied"] and set(event["denied"]) == set(q)-set(original),
            "unexpected queue")
    groups = dict(original=original, joint=original+[k for k in q if k not in original])
    remaining = {k: q[k]["capture"] + TTL - event["decision"] for k in q}
    require(all(0 < x <= TTL for x in remaining.values()), "expired input")
    clients = probe["background"]
    require(len(clients) == len(row["robots"]) and
            all(0 <= x["overruns"] <= x["ticks"] and x["ticks"] > 0 for x in clients), "missing load")
    outputs, measures, hashes = probe["outputs"], {}, {}
    for mode, group in groups.items():
        require(len(outputs[mode]) == len(group), "output size")
        hashes[mode] = {k: chunk_hash(y) for k, y in zip(group, outputs[mode])}
        measures[mode] = dict(size=len(group), slack_ns=[], service_ns=[], last_receipt_ns=[])
    clock = probe["start"] + 5*PERIOD
    for i, sample in enumerate(probe["samples"]):
        mode = ("original", "joint", "joint", "original")[i%4]
        members = groups[mode]
        y, t, serv, receipts = measures[mode], sample["start"], sample["service"], sample["receipts"]
        require(sample["rep"] == i//2 and sample["mode"] == mode and sample["members"] == members
                and set(receipts) == set(members), "misordered sample")
        require(clock <= t <= serv["start_ns"] < serv["finish_ns"] and
                serv["finish_ns"]-serv["start_ns"] == serv["total_ns"] ==
                serv["transform_ns"]+serv["sample_ns"]+serv["decode_ns"], "service time")
        for k, r in receipts.items():
            require(r["at"] >= serv["finish_ns"] and r["sha256"] == hashes[mode][k],
                    "action delivery mismatch")
        clock = max(r["at"] for r in receipts.values())
        y["slack_ns"].append(slack({k: remaining[k] for k in members},
                                    {k: r["at"]-t for k, r in receipts.items()}, planning))
        y["service_ns"].append(serv["total_ns"])
        y["last_receipt_ns"].append(clock-t)
    for y in measures.values():
        x = y["slack_ns"]
        y.update(passed=sum(z > 0 for z in x), median_slack_ns=median(x), worst_slack_ns=min(x),
                 best_slack_ns=max(x), median_service_ns=median(y["service_ns"]),
                 median_last_receipt_ns=median(y["last_receipt_ns"]))
    live, changes = [], []
    for j, k in enumerate(original):
        issued = row["robots"][int(k)]["requests"][q[k]["window"]-1]
        require(issued["key"] == q[k]["key"] and issued["observation"] == q[k]["observation"],
                "changed key or input")
        x = outputs["original"][j]
        live.append(chunk_hash(issued["actions"]) == hashes["original"][k])
        changes.append(max(abs(a-b) for a,b in zip(values(x), values(outputs["joint"][j]))))
    return dict(name=rec["name"], cue=rec["cue"], remaining_ns=remaining, **measures,
                live_matches=sum(live), retained=len(live), changed_with_width=sum(x>0 for x in changes),
                max_abs_change=max(changes), background_ticks=sum(c["ticks"] for c in clients),
                background_overruns=sum(c["overruns"] for c in clients))


def report(root, fleet, screen):
    hashes = {}
    def load(path, key, expected=None):
        blob = path.read_bytes()
        hashes[key] = sha256(blob).hexdigest()
        require(expected is None or hashes[key] == expected, "changed file "+key)
        return json.loads(blob)
    meta = load(root/"manifest.json", "manifest.json")
    source = load(fleet/"manifest.json", "fleet/manifest.json")
    require(meta["settings"] == source["settings"] and meta["probe_planning_ns"] == 500000,
            "runtime or planning changed")
    selection = load(screen, "screen.json", meta["input_hashes"]["screen.json"])["pilot"]
    require(len(list(root.glob("probe_*.json"))) == len(selection), "unexpected probe count")
    cases = []
    for i, rec in enumerate(selection):
        filename = rec["name"]+".json"
        row = load(fleet/filename, "fleet/"+filename, rec["sha256"])
        p = f"probe_{i}.json"
        cases.append(audit(load(root/p,p), row, rec, meta["probe_planning_ns"]))

    def pool(rows):
        return dict(cases=len(rows), per_mode=len(rows)*12,
                    **{mode+"_pass":sum(c[mode]["passed"] for c in rows) for mode in ("original","joint")},
                    **{k:sum(c[k] for c in rows) for k in
                       ("retained","live_matches","changed_with_width","background_ticks","background_overruns")},
                    max_abs_change=max((c["max_abs_change"] for c in rows), default=None))
    return dict(cases=cases, all=pool(cases), redirects=pool([c for c in cases if c["cue"]=="B"]),
                sha256=hashes, planning_ns=meta["probe_planning_ns"],
                scope="A pass requires strictly positive slack for every included client, charging "
                      "planning once on top of measured response times. Counts are repeated timing "
                      "probes on the same inputs. Output changes compare retained robot chunks once "
                      "per queue. The probe does not observe counterfactual live service or task outcomes.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for arg in ("root","fleet","screen"):
        p.add_argument(arg, type=Path)
    a = p.parse_args()
    print(json.dumps(report(a.root,a.fleet,a.screen), indent=2, sort_keys=True, allow_nan=False))
