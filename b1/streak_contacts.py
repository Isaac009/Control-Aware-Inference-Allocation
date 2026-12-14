"""Descriptive link between actual contiguous losses and the pre-capture contact mask."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path

from b0.control import TTL
from b1.screen import prefix


def episodes(name, row):
    for i, client in enumerate(row["robots"]):
        current = None
        for r in client["requests"]:
            if r["actions"] is None or r["ready"] >= r["capture"] + TTL:
                w = r["window"]
                if current is None:
                    current = dict(trial=name, robot=i, start=w, events=[], censored=True)
                p = prefix(row, i, w)
                current["events"].append(dict(window=w, contact=p["contact"], bilateral=p["bilateral"],
                         transitions=p["transitions"], stale=p["stale_steps"], buffer=p["buffer"],
                         reason="denied" if r["actions"] is None else "expired"))
            elif current is not None:
                current["censored"] = False
                yield current
                current = None
        if current is not None:
            yield current


def summarize(runs):
    paths = [r["events"] for r in runs]
    return dict(runs=len(paths), censored=sum(r["censored"] for r in runs),
                requests=sum(map(len, paths)), onset=sum(p[0]["contact"] for p in paths),
                onset_transition=sum(bool(p[0]["transitions"]) for p in paths),
                any_contact=sum(any(x["contact"] for x in p) for p in paths),
                throughout=sum(all(x["contact"] for x in p) for p in paths),
                any_followup_contact=sum(any(x["contact"] for x in p[1:]) for p in paths),
                contact_requests=sum(x["contact"] for p in paths for x in p))


def report(root, source, version):
    runs = []
    for name, info in source["workloads"].items():
        if info.get("version") != version:
            continue
        filename = name+".json"
        data = (root/filename).read_bytes()
        if sha256(data).hexdigest() != source["sha256"][filename]:
            raise ValueError("changed trial")
        observed = list(episodes(name, json.loads(data)))
        d = info["streaks"]
        x = summarize(observed)
        if (x["runs"], x["censored"], x["requests"]) != (d["episodes"], d["right_censored"], d["affected_requests"]):
            raise ValueError("incorrect sequence accounting")
        runs.extend(observed)
    return dict(all=summarize(runs), single=summarize([r for r in runs if len(r["events"]) == 1]),
                consecutive=summarize([r for r in runs if len(r["events"]) >= 2]), episodes=runs)


if __name__=="__main__":
    p = ArgumentParser()
    for name in ("fleet","challenge","reports"):
        p.add_argument(name,type=Path)
    a = p.parse_args()
    main = json.loads((a.reports/"fleet.json").read_bytes())
    check = json.loads((a.reports/"challenge.json").read_bytes())
    result = dict(fleet=report(a.fleet,main,None),
                  **{v:report(a.challenge,check,v) for v in ("original","updated")},
                  scope="Loss runs within clients. Contact requires three prior completed samples at a capture. "
                        "Throughout refers to every loss capture in a run, with no claim about intervening substeps. "
                        "Censored runs may continue. This is a post-screen descriptive breakdown.")
    print(json.dumps(result, indent=2, sort_keys=True))
