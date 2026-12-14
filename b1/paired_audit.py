"""Reconstruct all six B1 histories and compare their common prefixes offline."""
import argparse
from collections import Counter
import csv
import gzip
from hashlib import sha256
from itertools import combinations
import json
import math
from pathlib import Path
from statistics import median

from b0.control import PERIOD, TTL
from b1.value import score
from caia.controls_report import TASKS


def check(ok, message):
    if not ok:
        raise ValueError(message)


def valid(chunk):
    return (isinstance(chunk, list) and len(chunk) == 10 and
            all(isinstance(cmd, list) and len(cmd) == 7 and
                all(type(v) in (float, int) and math.isfinite(v) for v in cmd) for cmd in chunk))


def prefix(left, right, earliest=0):
    """First different command, zero-based after capture. States follow commands."""
    for j, (x, y) in enumerate(zip(left, right)):
        if x["command"] != y["command"]:
            check(j >= earliest, "premature divergence")
            return j
        check(x["state"] == y["state"] and x["done"] == y["done"],
              "state or terminal changed before action divergence")
    return None


def history(info, client, initial, tick, arm, windows, chunk, key):
    """arm is the number of denied captures before service resumes."""
    seq = info["w"]
    t = 5*seq
    check(seq == 1 or client["requests"][seq-2]["installed"], "unavailable old buffer")
    old = initial if seq == 1 else client["requests"][seq-2]["actions"]
    last = client["steps"][t-1]["command"]
    check(valid(old) and windows and windows[0]["observation"] == info["observation"]
          and windows[0]["key"] == key and windows[0]["actions"] == (None if arm else chunk),
          "initial condition")
    done, steps = False, []
    for offset, w in enumerate(windows):
        expected = None if offset < arm else (3 if offset else tick)
        new = w["actions"]
        check(w["w"] == seq+offset and w["tick"] == expected and w["observation"]
              and type(w["key"]) is int and (new is None if expected is None else valid(new)),
              "unexpected intervention or incomplete chunk")
        check(1 <= len(w["steps"]) <= 5, "empty or long control window")
        for j, s in enumerate(w["steps"]):
            check(not done and t < info["horizon"] and s["t"] == t+1, "episode clock")
            if new is not None and j >= expected:
                tag, cmd = "new", new[j]
            elif old is not None:
                tag, cmd = "old", old[5+j]
            else:
                tag, cmd = "fallback", [0.]*6 + [last[6]]
            check(s["source"] == tag and s["command"] == cmd and s["state"]
                  and type(s["done"]) is bool, "invalid action source or terminal")
            last, done = cmd, s["done"]
            steps.append(s)
            t += 1
        check(done or len(w["steps"]) == 5, "truncated window")
        old = new
    check(done or t == info["horizon"], "missing terminal or horizon")
    prefix(steps, client["steps"][5*seq:])
    return steps


def matched(histories, paths, tick, seen):
    """Pairwise checks still apply after any one branch terminates."""
    for w in max(histories, key=len):
        check(w["key"] not in seen, "duplicate key across robots, draws or offsets")
        seen.add(w["key"])
    differences = []
    for a, b in combinations(range(3), 2):
        first = prefix(paths[a], paths[b], tick if a == 0 else 8)
        differences.append(first)
        for offset, (x, y) in enumerate(zip(histories[a], histories[b])):
            check(x["key"] == y["key"], "unmatched tape")
            if first is None or 5*offset <= first:
                check(x["observation"] == y["observation"], "observation changed before action")
            if x["observation"] == y["observation"] and x["actions"] and y["actions"]:
                check(x["actions"] == y["actions"], "different actions for identical input and key")
    return differences


def services(replays, event, pos, replacement, row):
    group = event["batches"][0]
    other = group.copy()
    other[pos] = replacement
    check(len(replays) == 2 and [s["members"] for s in replays] == [group, other],
          "wrong peer or position")
    for s in replays:
        check(len(s["keys"]) == len(s["actions"]) == len(group) and all(map(valid, s["actions"]))
              and s["timing"]["total_ns"] > 0, "wrong service size or timing")
    for j, k in enumerate(group):
        if j == pos:
            continue
        header = event["pending"][k]
        actual = row["robots"][int(k)]["requests"][header["window"]-1]
        check(all(s["keys"][j] == header["key"] and s["actions"][j] == actual["actions"]
                  for s in replays), "peer changed")
    return abs(replays[0]["timing"]["total_ns"] - replays[1]["timing"]["total_ns"])


def assignment(rec, row, details, roster):
    event = row["ledger"][rec["index"]]
    group, people = event["batches"][0], details["clients"]
    a, b = rec["grant"], rec["swap_in"]
    check(rec["block"] == row["block"] and details["record"] == rec and group == details["group"]
          and len(group) == rec["size"] and len(people) == 2 and a in group and b in event["denied"]
          and details["position"] == group.index(a), "case assignment")
    for i, (k, p) in enumerate(zip((a, b), people)):
        robot = int(k)
        m = roster[robot]
        h = event["pending"][k]
        delay = rec["predicted_ready"] - h["capture"]
        check((m["suite"], m["task_id"], m["name"]) == TASKS[(robot + row["block"]) % 4]
              and p["client"] == k and p["task"] == m["name"] and p["source"]
              and p["start"] == m["start"] == 10 + 2*row["block"] + robot//4
              and p["w"] == h["window"] == rec["windows"][i] and p["observation"] == h["observation"]
              and p["horizon"] == (280 if m["suite"] == "libero_object" else 300), "prefix record")
        check(0 <= delay < TTL and rec["ticks"][i] == delay//PERIOD+1, "invalid grant timing")
    return event


def report(root, fleet, screen):
    root, fleet, screen = map(Path, (root, fleet, screen))
    hashes, seen = {}, set()

    def load(path, key, digest=None):
        blob = path.read_bytes()
        hashes[key] = sha256(blob).hexdigest()
        check(digest is None or digest == hashes[key], "fleet changed")
        return json.loads(gzip.decompress(blob) if path.suffix == ".gz" else blob)

    selection = load(screen, "screen.json")
    chosen = selection["pilot"]
    profile = None
    if chosen or (root/"manifest.json").exists():
        meta = load(root/"manifest.json", "manifest.json")
        check(meta["records"] == chosen and meta["screen_sha256"] == hashes["screen.json"]
              and meta["draws"] == 4 and meta["continuation"] == 3 and meta["timing"] == "injected",
              "changed screen or timing")
        check(meta.get("denial_windows", [1, 2]) == [1, 2], "changed outage lengths")
        if (fleet/"manifest.json").exists():
            original = load(fleet/"manifest.json", "fleet/manifest.json")
            check(original["settings"] == meta["settings"], "runtime mismatch")
            profile = original["profile"]
    pairs, cases, gaps = [], [], []
    totals = Counter(branches=0, steps=0, completed=0, fallback_steps=0)
    for idx, rec in enumerate(chosen):
        filename = rec["name"] + ".json"
        row = load(fleet/filename, "fleet/"+filename, rec["sha256"])
        roster = f'clients_{row["block"]}.json'
        details = load(root/f"case_{idx}.json", f"case_{idx}.json")
        event = assignment(rec, row, details, load(fleet/roster, "fleet/"+roster))
        if profile is not None:
            budget = profile["planning_ns"] + profile["profile_ns"][str(rec["size"])] + profile["return_ns"]
            check(event["decision"] + budget == rec["predicted_ready"], "changed service budget")
        seen.update(h["key"] for h in event["pending"].values())
        people, pos = details["clients"], details["position"]
        pair = {k: rec[k] for k in ("name", "block", "cue", "cue_type", "ticks")}
        pair.update(tasks=[p["task"] for p in people], ids=[int(p["client"]) for p in people])
        r = row["robots"][pair["ids"][0]]["requests"][people[0]["w"]-1]
        delay = r["ready"] - r["capture"]
        support = rec.get("same_pair_size_cue", {})
        case = dict(**pair, same_pair_size_cue=support, observed_delay_ms=delay/1e6, actual_tick=delay//PERIOD+1,
                    actual_on_time=delay < TTL, draws=[])
        totals["actual_on_time"] += delay < TTL
        totals["same_pair_both_checks"] += len(support) == 2 and all(support.values())
        pair["outcomes"] = []
        for draw in range(4):
            name = f"case_{idx}_draw_{draw}.json.gz"
            result = load(root/name, name)
            check(result["index"] == idx and result["draw"] == draw and result["grant_position"] == draw%3
                  and len(result["histories"]) == 6, "incomplete or misplaced draw")
            gaps.append(services(result["services"], event, pos, rec["swap_in"], row))
            labels, lengths, differences = [], [], []
            for i, person in enumerate(people):
                robot = pair["ids"][i]
                svc = result["services"][i]
                full = result["histories"][3*i:3*i+3]
                paths = []
                for arm, windows in enumerate(full):
                    path = history(person, row["robots"][robot], row["initial"][robot],
                                   rec["ticks"][i], arm, windows, svc["actions"][pos], svc["keys"][pos])
                    paths.append(path)
                    labels.append(int(path[-1]["done"]))
                    lengths.append(path[-1]["t"])
                    totals["branches"] += 1
                    totals["steps"] += len(path)
                    totals["completed"] += labels[-1]
                    totals["fallback_steps"] += sum(s["source"] == "fallback" for s in path)
                    totals["early_terminals"] += path[-1]["t"] < person["horizon"]
                changed = matched(full, paths, rec["ticks"][i], seen)
                differences.extend(changed)
                for k, label in enumerate(("single", "double", "second_only")):
                    totals[label + "_action_change"] += changed[k] is not None
                    totals[label + "_identical_commands"] += changed[k] is None
            check(labels == result["outcomes"], "terminal label mismatch")
            pair["outcomes"].append(labels)
            case["draws"].append(dict(outcomes=labels, terminal_steps=lengths,
                                      first_different_index=differences))
        pairs.append(pair)
        cases.append(case)
    check(len(list(root.glob("case_*.json"))) == len(chosen)
          and len(list(root.glob("case_*_draw_*.json.gz"))) == 4*len(chosen), "unexpected records")
    timing = dict(n=len(gaps), median_abs_gap_ns=median(gaps) if gaps else None,
                  max_abs_gap_ns=max(gaps, default=None),
                  scope="Offline label generation including compilation. Only prescribed ticks affect actions.")
    return dict(totals=totals, scoring=score(pairs, selection["trials"], assigned=105),
                cases=cases, hashes=hashes, service_check=timing,
                scope="Single and double denial at prescribed service times. First differences are "
                      "zero-based command offsets for grant vs single, grant vs double, single vs double "
                      "in order for A then B. Null means identical commands through shared follow-up.")


def write_csv(result, path):
    labels = [f"{robot}_{arm}" for robot in "AB" for arm in ("grant", "deny1", "deny2")]
    changes = [f"{robot}_{arm}_first_change" for robot in "AB" for arm in ("single", "double", "second_only")]
    with Path(path).open("w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["trial", "block", "task_A", "task_B", "id_A", "id_B", "tick_A", "tick_B",
                      "cue", "cue_type", "draw", *labels, "primary_edf", "primary_alternative",
                      "primary_cue_gain", "secondary_edf", "secondary_alternative", "secondary_cue_gain",
                      *changes])
        for case in result["cases"]:
            for draw, record in enumerate(case["draws"]):
                y = record["outcomes"]
                comparisons = []
                for arm in (1, 2):
                    edf, other = y[0]+y[3+arm], y[arm]+y[3]
                    comparisons.extend((edf, other, other-edf if case["cue"] == "B" else 0))
                out.writerow([case["name"], case["block"], *case["tasks"], *case["ids"], *case["ticks"],
                              case["cue"], case["cue_type"], draw, *y, *comparisons,
                              *record["first_different_index"]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("root", "fleet", "screen"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    result = report(args.root, args.fleet, args.screen)
    if args.csv:
        write_csv(result, args.csv)
    print(json.dumps(result, indent=2, allow_nan=False))
