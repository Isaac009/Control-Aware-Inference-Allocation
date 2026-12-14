"""Offline audit of B1 case 1 camera and policy components at windows 10 and 11."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import combinations
import json
import math
from pathlib import Path

from b2.observe import REPEATS, ROUTES, SOURCES, digest, require


TRACE = "cef7f9f3b043f32d545ecc4561eb847640e8675633121f4bdaf33aa10c4e3be3"
LIVE = "62caa615c482008ca7dec3fe75ec79d87b89fb952765ca3510d07189038edcaa"
ROSTER = "623b1b600de18820740680d8d777d501c9e35975539bad67aaa16736023a83fc"
RUNTIME = "13f4e626e14ec0d4b5d3742fed2c28a09d965679022b9a81950ad017bb6d87ca"
STATES = {"10": "9d25484969b2258eee7c4a8363acc6db0420c01a0fe18755df35ff957e6a3bd9",
          "11": "7aa3c703f86656d5a1e08727dcad8ab5296d87294775157bb13ed2f6e47bd348"}
PRIOR = {"2c365335fb788962e808c023ec15ad5bd79886ecda360cc63cd18ccf9961745b": "B1 single, draw 1",
         "a3352562b11b94fdd8e2b4bace47a2cc503b6f90842ec03a773bd43f6607e8b5": "B1 other denials"}


def valid(h):
    return isinstance(h, str) and len(h) == 64 and all(c in "0123456789abcdef" for c in h)


def check_component(info, hashes):
    require(info["hashes"] == sorted(hashes) and all(map(valid, hashes)), "component census")
    shape = info["shape"]
    require(all(type(x) is int and x > 0 for x in shape), "component shape")
    pairs = list(combinations(sorted(hashes), 2))
    require([c["hashes"] for c in info["comparisons"]] == [list(p) for p in pairs],
            "missing or repeated comparison")
    for c in info["comparisons"]:
        n = c["changed"]
        require(c["elements"] == math.prod(shape) and 0 <= n <= c["elements"]
                and 0 <= c["mean_abs"] <= c["max_abs"] and math.isfinite(c["max_abs"])
                and (n > 0) == (c["max_abs"] > 0), "invalid difference")
        pixels = c["changed_pixels"]
        if len(shape) == 3 and shape[-1] == 3:
            require(0 <= pixels <= math.prod(shape[:2]) and pixels <= n <= 3*pixels,
                    "invalid changed pixel count")
        else:
            require(pixels is None, "pixel count on non-image")
        require(len(c["examples"]) == min(n, 4), "example count")
        for e in c["examples"]:
            a, b = e["values"]
            require(0 < abs(a-b) <= c["max_abs"] and len(e["index"]) == len(shape)
                    and all(0 <= i < size for i, size in zip(e["index"], shape)), "bad example")


def window_summary(rows, window, components, live):
    captures = [row["captures"][window] for row in rows]
    require({"policy/observation/image", "policy/observation/wrist_image",
             "policy/observation/state"} <= set(components)
            and any(k.startswith("raw/") for k in components), "missing observation fields")
    for c in captures:
        require(c["state"] == STATES[window] and valid(c["observation"])
                and c["components"].keys() == components.keys(), "state or observation schema drift")
    changed = []
    for name, info in components.items():
        check_component(info, {c["components"][name] for c in captures})
        if len(info["hashes"]) > 1:
            changed.append(name)

    variants, by_route, by_worker = {}, {}, {}
    for row, cap in zip(rows, captures):
        h = cap["observation"]
        policy = {k: v for k, v in cap["components"].items() if k.startswith("policy/")}
        entry = variants.setdefault(h, dict(policy=policy, live=h == live, prior=PRIOR.get(h),
                                            by_route=Counter(), by_worker=Counter()))
        require(entry["policy"] == policy, "inconsistent component hashes for the same policy input")
        entry["by_route"][row["route"]] += 1
        entry["by_worker"][row["worker"]] += 1
        by_route.setdefault(row["route"], Counter())[h] += 1
        by_worker.setdefault(row["worker"], Counter())[h] += 1
    require(len({digest(v["policy"]) for v in variants.values()}) == len(variants),
            "observation variation outside logged policy fields")
    spans = {}
    for key in changed:
        comparisons = components[key]["comparisons"]
        pixels = [c["changed_pixels"] for c in comparisons if c["changed_pixels"] is not None]
        spans[key] = dict(pairs=len(comparisons),
                          max_abs=max(c["max_abs"] for c in comparisons),
                          pixel_range=[min(pixels), max(pixels)] if pixels else None)
    prior = []
    for left, right in combinations([live, *PRIOR], 2):
        if left not in variants or right not in variants:
            continue
        for key, h in variants[left]["policy"].items():
            g = variants[right]["policy"][key]
            if h == g:
                continue
            c = next(c for c in components[key]["comparisons"] if c["hashes"] == sorted([h, g]))
            prior.append(dict(left=PRIOR.get(left, "B1 live"), right=PRIOR.get(right, "B1 live"),
                              component=key, changed_pixels=c["changed_pixels"],
                              changed_elements=c["changed"], max_abs=c["max_abs"]))
    return dict(n=len(rows), match_live=sum(c["observation"] == live for c in captures),
                live=live, variants=variants, by_route=by_route, by_worker=by_worker,
                changed_components=changed, components=components,
                pairwise_ranges=spans, reproduced_prior_differences=prior,
                all_routes_exact=len(variants) == 1 and live in variants)


def audit(meta, data):
    runtime = {k: meta[k] for k in ("settings", "versions", "libero", "openpi", "sha256")}
    require(meta["inputs"] == SOURCES and digest(meta["live"]) == LIVE
            and digest(meta["roster"]) == ROSTER and digest(runtime) == RUNTIME,
            "B1 reference or runtime drift")
    require(meta["routes"] == list(ROUTES) and meta["workers"] == len(ROUTES)
            and meta["repeats"] == REPEATS, "wrong design")
    workers = data["workers"]
    require(len(workers) == len({r["pid"] for r in workers}) == len(ROUTES),
            "expected independent workers")
    prompt = sha256(meta["roster"]["prompt"].encode()).hexdigest()
    rows, resets, prefix = [], {}, Counter()
    for i, worker in enumerate(workers):
        expected = ROUTES[i:] + ROUTES[:i]
        require(worker["worker"] == i and tuple(x["mode"] for x in worker["runs"]) == expected,
                "changed worker or order")
        for run in worker["runs"]:
            route = run["mode"]
            key = "w10" if route == "snapshot" else "episode"
            h = run["reset_source"]
            require(valid(h) and resets.setdefault(key, h) == h, "inconsistent reset source")
            require([x["draw"] for x in run["trials"]] == list(range(REPEATS)), "incomplete repeats")
            for x in run["trials"]:
                require(x["trace"] == TRACE and x["captures"].keys() == STATES.keys()
                        and all(c["prompt"] == prompt for c in x["captures"].values()),
                        "command, state, contact or prompt drift")
                if route == "fleet":
                    require(len(x["views"]) == 9 and all(map(valid, x["views"])), "incomplete prefix")
                    for j, view in enumerate(x["views"]):
                        prefix["compared"] += 1
                        prefix["matched"] += view == meta["live"][j]
                else:
                    require(x["views"] is None, "unexpected captures")
                rows.append(dict(worker=i, route=route, **x))
    require(resets["w10"] != resets["episode"], "same reset at different times")
    require(data["components"].keys() == STATES.keys(), "wrong capture windows")
    windows = {w: window_summary(rows, w, data["components"][w], meta["live"][int(w)-1])
               for w in STATES}
    passed = all(r["all_routes_exact"] for r in windows.values()) and prefix["compared"] == prefix["matched"]
    return dict(exact_observation_replay=passed, workers=len(workers), paths=len(rows),
                recorded_steps=55, prefix_windows_1_to_9=prefix, reset_sources=resets,
                trace=TRACE, windows=windows, acquisition=meta["acquisition"],
                scope="B1 case 1, robot B, same 55 commands, state hashes, contacts and terminal flags. "
                      "Fleet-style captures use the recorded commands without wall pacing or policy calls. "
                      "Each snapshot path shares its worker's first 50 steps. Live archives retain whole "
                      "input hashes only. Numerical differences compare newly captured components.",
                control="Capture once for branches sharing a task, start and verified command/state prefix. "
                        "Reuse the exact bytes until command divergence. Archive full input batches and "
                        "keys. Check independently rendered copies separately before claiming exact replay.")


def report(root):
    root = Path(root)
    files = {f: (root/f).read_bytes() for f in ("manifest.json", "observations.json")}
    meta = json.loads(files["manifest.json"])
    require(meta["acquisition"] == sha256(Path(__file__).with_name("observe.py").read_bytes()).hexdigest(),
            "acquisition changed")
    result = audit(meta, json.loads(files["observations.json"]))
    return dict(result, files={k: sha256(v).hexdigest() for k, v in files.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    print(json.dumps(report(parser.parse_args().root), indent=2, allow_nan=False))
