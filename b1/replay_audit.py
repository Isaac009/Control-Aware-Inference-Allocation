"""Narrow audit of the original B1 screen and its one prescribed replay.

Strict paired_audit remains unchanged and fails on the original observations.
The discrepancy exception here is bound to the complete original evidence.
No observations, actions or labels are rewritten.
"""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
from statistics import median

from b0.control import PERIOD, TTL
from b1.paired_audit import assignment, check, history, prefix, services, write_csv
from b1.value import score


# Digest of the sorted, keyed input SHA-256 map returned in report()["hashes"].
INPUTS = "c8cdd1ccb115e7e1513aec88d70a966cc0e965977d78c3759c8b323b421571ab"
REPEAT_INPUTS = "56ba681a8ea59bf986095a6a0e4e5c1396b9e6dee60dafe81bd9e509f1a8f75b"
PLAN = "205354a013eb70a7042be1ed23cd483fbe7dccbacdfb53a6a33e952c4ec4fe57"
LIVE = "5a1d4bd0a1f61c2c8007b50929a5e5c84b053dc3002b87d96a5e674bd623cd5c"
SINGLE = "2c365335fb788962e808c023ec15ad5bd79886ecda360cc63cd18ccf9961745b"
OTHER = "a3352562b11b94fdd8e2b4bace47a2cc503b6f90842ec03a773bd43f6607e8b5"


def _live(audit, windows, path, robot, idx, draw, side, arm, repeat):
    seq = windows[0]["w"]
    first = prefix(path, robot["steps"][5*seq:])
    for offset, (branch, live) in enumerate(zip(windows, robot["requests"][seq-1:])):
        if first is not None and first < 5*offset:
            break
        check(live["window"] == branch["w"], "misaligned live window")
        counts = audit["live_by_offset"].setdefault(str(offset), dict(comparisons=0, matched=0))
        counts["comparisons"] += 1
        x, y = branch["observation"], live["observation"]
        counts["matched"] += x == y
        if x != y:
            check((idx, side, offset, live["window"]) == (0, 1, 1, 11)
                  and arm in (1, 2) and y == LIVE, "unexpected live observation mismatch")
            expected = SINGLE if draw == 0 and arm == 1 else OTHER
            check(x == expected or (repeat and x in (SINGLE, OTHER)), "unknown observation hash")
            audit["live_mismatches"].append(dict(
                case_index=idx, draw=draw, robot="AB"[side], denial=arm, window=live["window"],
                consumed=branch["actions"] is not None, branch=x, live=y))


def _matched(histories, paths, tick, seen, audit, idx, draw, side, repeat):
    """Same checks as paired_audit.matched, recording the one investigated recapture."""
    for w in max(histories, key=len):
        check(w["key"] not in seen, "duplicate key across robots, draws or offsets")
        seen.add(w["key"])
    differences = []
    for a, b in combinations(range(3), 2):
        first = prefix(paths[a], paths[b], tick if a == 0 else 8)
        differences.append(first)
        for offset, (x, y) in enumerate(zip(histories[a], histories[b])):
            check(x["key"] == y["key"], "unmatched tape")
            same = x["observation"] == y["observation"]
            if first is None or 5*offset <= first:
                audit["branch_comparisons"] += 1
                if not same:
                    check((idx, side, a, b, offset, x["w"]) == (0, 1, 1, 2, 1, 11)
                          and (repeat or draw == 0) and x["actions"] and y["actions"] is None
                          and {x["observation"], y["observation"]} <= {LIVE, SINGLE, OTHER},
                          "unexpected observation change before action")
                    audit["branch_mismatches"].append(dict(
                        case_index=idx, draw=draw, robot="AB"[side], window=x["w"],
                        first_command_difference=first, single=x["observation"],
                        double=y["observation"], single_consumed=True, double_consumed=False))
            if same and x["actions"] and y["actions"]:
                check(x["actions"] == y["actions"], "different actions for identical input and key")
    return differences


def _run(root, fleet, screen, repeat=False):
    """Mirror the strict report loop so the diagnostic can retain raw first-case histories."""
    audit = dict(branch_comparisons=0, branch_mismatches=[], live_by_offset={}, live_mismatches=[])
    first_draws = []
    root, fleet, screen = map(Path, (root, fleet, screen))
    hashes, seen = {}, set()

    def load(path, key, digest=None):
        blob = path.read_bytes()
        hashes[key] = sha256(blob).hexdigest()
        check(digest is None or digest == hashes[key], "fleet changed")
        return json.loads(gzip.decompress(blob) if path.suffix == ".gz" else blob)

    selection = load(screen, "screen.json")
    chosen = selection["pilot"][:1] if repeat else selection["pilot"]
    meta = load(root/"manifest.json", "manifest.json")
    check(meta["records"] == chosen and meta["screen_sha256"] == hashes["screen.json"]
          and meta["draws"] == 4 and meta["continuation"] == 3 and meta["timing"] == "injected"
          and meta["denial_windows"] == [1, 2], "changed screen or timing")
    if repeat:
        check(meta["worker_rotation"] == 2 and meta["diagnostic"] == PLAN, "wrong replay plan")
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
            if idx == 0:
                first_draws.append(result)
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
                    _live(audit, windows, path, row["robots"][robot], idx, draw, i, arm, repeat)
                    paths.append(path)
                    labels.append(int(path[-1]["done"]))
                    lengths.append(path[-1]["t"])
                    totals["branches"] += 1
                    totals["steps"] += len(path)
                    totals["completed"] += labels[-1]
                    totals["fallback_steps"] += sum(s["source"] == "fallback" for s in path)
                    totals["early_terminals"] += path[-1]["t"] < person["horizon"]
                changed = _matched(full, paths, rec["ticks"][i], seen, audit, idx, draw, i, repeat)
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
    result = dict(totals=totals, cases=cases, hashes=hashes, service_check=timing, discrepancy=audit,
                scope="Single and double denial at prescribed service times. First differences are "
                      "zero-based command offsets for grant vs single, grant vs double, single vs double "
                      "in order for A then B. Null means identical commands through shared follow-up.")
    check(sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
          == (REPEAT_INPUTS if repeat else INPUTS), "unexpected B1 evidence")
    if not repeat:
        check(len(audit["branch_mismatches"]) == 1 and len(audit["live_mismatches"]) == 8,
              "unexpected discrepancy census")
        result["scoring"] = score(pairs, selection["trials"], assigned=105)
        result["omission"] = dict(excluded=pairs[0]["name"],
                                  scoring=score(pairs[1:], selection["trials"], assigned=105),
                                  scope="Exclude case 1 and refit task-only choices. Keep the trial census.")
    return result, first_draws, meta


def _compare(original, repeat):
    """Measure cross-run drift on the two pinned archives. Ignore wall times.

    A matched focal input and key do not imply an identical six-view batch.
    Report such action changes even if they do not change terminal success.
    """
    counts = Counter(histories=0, identical_histories=0, identical_commands=0,
                     identical_states=0, identical_terminal_flags=0, identical_outcomes=0,
                     shared_windows=0, comparable_views=0, comparable_views_matched=0,
                     served_followups_same_view_key=0, changed_same_view_actions=0)
    differences, changed_views, changed_actions = [], [], []
    for draw, (base, again) in enumerate(zip(original, repeat, strict=True)):
        for x, y in zip(base["services"], again["services"], strict=True):
            check(all(x[k] == y[k] for k in ("members", "keys", "actions")), "replay service drift")
        for i, (left, right) in enumerate(zip(base["histories"], again["histories"], strict=True)):
            a, b = ([s for w in windows for s in w["steps"]] for windows in (left, right))
            first = prefix(a, b, earliest=13 if i%3 == 2 else 8)
            check(first is not None or len(a) == len(b), "unequal length with identical commands")
            label = dict(draw=draw, robot="AB"[i//3], denial=i%3)
            for offset, (x, y) in enumerate(zip(left, right)):
                check(all(x[k] == y[k] for k in ("w", "key", "tick")), "replay key or clock drift")
                counts["shared_windows"] += 1
                if first is not None and first < 5*offset:
                    continue
                counts["comparable_views"] += 1
                same = x["observation"] == y["observation"]
                counts["comparable_views_matched"] += same
                if not same:
                    check(i >= 3 and offset in (1, 2), "unexpected repeat observation discrepancy")
                    changed_views.append(dict(**label, offset=offset, original=x["observation"],
                                              repeat=y["observation"], consumed=x["actions"] is not None))
                elif offset and x["actions"] is not None:
                    counts["served_followups_same_view_key"] += 1
                    if x["actions"] != y["actions"]:
                        counts["changed_same_view_actions"] += 1
                        gap = max(abs(s-t) for u, v in zip(x["actions"], y["actions"])
                                  for s, t in zip(u, v))
                        changed_actions.append(dict(**label, offset=offset, key=x["key"],
                                                    max_abs_action_difference=gap))
            counts["histories"] += 1
            counts["identical_histories"] += left == right
            counts["identical_commands"] += first is None
            counts["identical_states"] += [s["state"] for s in a] == [s["state"] for s in b]
            counts["identical_terminal_flags"] += [s["done"] for s in a] == [s["done"] for s in b]
            counts["identical_outcomes"] += a[-1]["done"] == b[-1]["done"]
            if left != right:
                differences.append(dict(**label, first_command_difference=first,
                                        terminal_steps=[a[-1]["t"], b[-1]["t"]],
                                        outcomes=[int(a[-1]["done"]), int(b[-1]["done"])]))
    return dict(counts=counts, differences=differences, changed_views=changed_views,
                changed_same_view_actions=changed_actions,
                scope="Original then repeat. Compare views and follow-up actions only through "
                      "matching command prefixes. Other views in the batch can differ.")


def report(root, fleet, screen, diagnostic=None):
    result, first, meta = _run(root, fleet, screen)
    result["scope"] += (" Strict audit failed. Original histories retained. Indices are zero-based. "
                        "Live and branch views compared only while preceding commands match.")
    result["diagnostic"] = dict(status="not_supplied")
    if diagnostic is not None:
        repeat, second, other = _run(diagnostic, fleet, screen, repeat=True)
        for k in ("case_0.json", "screen.json", "fleet/manifest.json"):
            check(result["hashes"][k] == repeat["hashes"][k], "replay input drift")
        for k in ("versions", "openpi", "libero", "sha256", "b0_sources"):
            check(meta[k] == other[k], "replay runtime drift")
        for k in ("b1/paired.py", "b1/contact.py"):
            check(meta["b1_sources"][k] == other["b1_sources"][k], "replay code drift")
        check(other["b1_sources"]["b1/replay.py"] ==
              sha256(Path(__file__).with_name("replay.py").read_bytes()).hexdigest(),
              "replay implementation drift")
        repeat.update(status="completed", comparison=_compare(first, second),
                      scope="Case 1 only, replayed from start with rotated workers. "
                            "Timing excluded from history comparisons. No repeat contributes to scoring.")
        result["diagnostic"] = repeat
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("root", "fleet", "screen"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--diagnostic", type=Path)
    args = parser.parse_args()
    result = report(args.root, args.fleet, args.screen, args.diagnostic)
    if args.csv:
        write_csv(result, args.csv)
    print(json.dumps(result, indent=2, allow_nan=False))
