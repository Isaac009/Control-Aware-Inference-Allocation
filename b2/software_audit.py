"""Audit exact software repeats separately from agreement with archived EGL inputs."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from b2.observe import REPEATS, ROUTES, SOURCES, digest, require
from b2.observe_audit import LIVE, ROSTER, RUNTIME, STATES, TRACE, valid, window_summary
from b2.software import ENV, check_runtime


def census(values, live):
    require(all(map(valid, values)), "missing observation fingerprint")
    return dict(n=len(values), match_live=values.count(live), live=live,
                hashes=Counter(values), exact_software=len(set(values)) == 1)


def audit(meta, data):
    require(meta["renderer"] == ENV and meta["parallel_workers"] == 1
            and meta["inputs"] == SOURCES and digest(meta["original"]) == RUNTIME
            and digest(meta["live"]) == LIVE and digest(meta["roster"]) == ROSTER,
            "wrong renderer or B1 inputs")
    check_runtime(meta, meta["original"])
    require(meta["routes"] == list(ROUTES) and meta["workers"] == len(ROUTES)
            and meta["repeats"] == REPEATS, "wrong design")
    for script in ("observe.py", "software.py"):
        h = sha256(Path(__file__).with_name(script).read_bytes()).hexdigest()
        require(meta["b2_sources"]["b2/" + script] == h, "acquisition drift")
    workers = data["workers"]
    require(len(workers) == len({w["pid"] for w in workers}) == len(ROUTES),
            "missing independent software worker")
    initial = census([w["initial"] for w in workers], meta["roster"]["observation"])
    rows, sources = [], {"episode": [], "w10": []}
    prompt = sha256(meta["roster"]["prompt"].encode()).hexdigest()
    for i, worker in enumerate(workers):
        require(worker["worker"] == i and
                tuple(run["mode"] for run in worker["runs"]) == ROUTES[i:]+ROUTES[:i],
                "unexpected route or worker")
        for run in worker["runs"]:
            mode = run["mode"]
            key = "w10" if mode == "snapshot" else "episode"
            require(valid(run["reset_source"]), "invalid reset source")
            sources[key].append(run["reset_source"])
            require([x["draw"] for x in run["trials"]] == list(range(REPEATS)), "incomplete draws")
            for x in run["trials"]:
                require(x["trace"] == TRACE and x["captures"].keys() == STATES.keys()
                        and all(v["prompt"] == prompt for v in x["captures"].values()),
                        "trace or prompt drift")
                require((mode == "fleet" and len(x["views"]) == 9)
                        or (mode != "fleet" and x["views"] is None), "wrong capture schedule")
                rows.append(dict(worker=i, route=mode, **x))
    require(set(sources["episode"]).isdisjoint(sources["w10"]), "same resets at different times")
    require(data["components"].keys() == STATES.keys(), "wrong capture windows")
    prefix = {str(j+1): census([r["views"][j] for r in rows if r["route"] == "fleet"], meta["live"][j])
              for j in range(9)}
    windows = {}
    for w in STATES:
        z = window_summary(rows, w, data["components"][w], meta["live"][int(w)-1])
        z["all_routes_equal_live"] = z.pop("all_routes_exact")
        z["exact_software"] = len(z["variants"]) == 1 and not z["changed_components"]
        windows[w] = z
    all_views = {**prefix, **windows}
    consistent = initial["exact_software"] and all(v["exact_software"] for v in all_views.values())
    same_reset = all(len(set(x)) == 1 for x in sources.values())
    return dict(exact_observation_replay=consistent, exact_reset_sources=same_reset,
                workers=len(workers), paths=len(rows), recorded_steps=55, trace=TRACE,
                initial=initial, prefix_windows_1_to_9=prefix, windows=windows,
                reset_sources={k: Counter(v) for k, v in sources.items()},
                egl_comparison=dict(comparisons=sum(v["n"] for v in all_views.values()),
                                    matched=sum(v["match_live"] for v in all_views.values()),
                                    differing_windows=[w for w, v in all_views.items()
                                                       if v["match_live"] != v["n"]]),
                scope="Serialized single-threaded OSMesa, three separate workers, identical B1 "
                      "command, state, contact and terminal traces. The first 50 commands are shared "
                      "by a worker's four snapshot paths. Exactness compares software repeats. "
                      "EGL comparisons use live whole-input hashes at windows 1–11, with the initial "
                      "view separate. Renderer and concurrency both change. No policy calls or timings.")


def report(root):
    root = Path(root)
    files = {name: (root/name).read_bytes() for name in ("manifest.json", "observations.json")}
    result = audit(json.loads(files["manifest.json"]), json.loads(files["observations.json"]))
    return dict(result, files={k: sha256(v).hexdigest() for k, v in files.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    print(json.dumps(report(parser.parse_args().root), indent=2, allow_nan=False))
