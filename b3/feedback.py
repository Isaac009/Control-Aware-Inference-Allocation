"""Descriptive client feedback checks on paired B3 runs. No simulator imports."""

import argparse
from collections import Counter
from itertools import combinations
import json
from pathlib import Path

from b0.fleet_audit import PERIOD, TTL, _check, _client
from b3.plan import MODES


BLOCKS = (9, 10, 11, 12)
PHASES = ("spread", "groups")


def _batches(row):
    """Tag each returned chunk with its actual lane and ordered batch input hashes."""
    requests = {(r["robot"], r["window"]): r for robot in row["robots"]
                for r in robot["requests"]}
    for event in row["ledger"]:
        if event["kind"] == "superseded" or not event["batches"]:
            continue
        # Later proposed batches are replanned after the first call.
        members = event["batches"][0]
        headers = [event["pending"][k] for k in members]
        inputs = tuple((h["observation"], h["key"]) for h in headers)
        for lane, (k, h) in enumerate(zip(members, headers)):
            r = requests[int(k), h["window"]]
            _check("batch" not in r and str(h["robot"]) == k and
                   inputs[lane] == (r["observation"], r["key"]), "invalid dispatch header")
            r["batch"] = (lane, inputs)
    _check(all(("batch" in r) == (r["actions"] is not None) for r in requests.values()),
           "dispatch and returned chunks disagree")


def _load(root, repeat):
    def read(filename):
        return json.loads((Path(root) / filename).read_bytes())

    meta = read("manifest.json")
    _check(meta["repeat"] == repeat and set(meta["modes"]) == set(MODES)
           and meta["windows"] == 48, "unexpected B3 repeat or design")
    traces = {mode: {} for mode in MODES}
    for b in BLOCKS:
        roster = read(f"clients_{b}.json")
        start = read(f"initial_{b}.json")
        _check(len(roster) == len(start["keys"]) == len(start["hashes"]) == 6,
               "incomplete initial data")
        for phase in PHASES:
            for mode in MODES:
                row = read(f"b{b}_n6_{phase}_{mode}.json")
                _check((row["block"], row["phase"], row["version"], row["mode"], row["repeat"])
                       == (b, phase, mode, mode, repeat) and len(row["initial"]) == 6
                       and [c["robot"] for c in row["robots"]] == list(range(6)),
                       "incorrect trial identity")
                _batches(row)
                for i, client in enumerate(row["robots"]):
                    _client(client, row["initial"][i], row["base"] + row["offsets"][i],
                            meta["windows"], Counter())
                    client.update(identity=tuple(roster[i][k] for k in
                                                 ("suite", "task_id", "start", "bddl_sha256")),
                                  initial_state=roster[i]["initial"],
                                  initial_observation=start["hashes"][i],
                                  initial_key=start["keys"][i], initial_chunk=row["initial"][i],
                                  cutoff_success=client["terminal"] and
                                  client["steps"][-1]["end"] <= row["reservation_end"])
                    traces[mode][b, phase, i] = client
    return traces


def _control(traces):
    eligible = Counter(dict.fromkeys(range(1, 6), 0))
    used = Counter(eligible)
    ages = Counter(dict.fromkeys(range(10), 0))
    counts = Counter(dict.fromkeys((
        "issued denied late on_time installed in_window installed_without_latch "
        "on_time_uninstalled installed_unused feedback_steps new old fallback fallback_runs"
    ).split(), 0))
    for c in traces.values():
        for r in c["requests"]:
            counts["issued"] += 1
            if r["actions"] is None:
                counts["denied"] += 1
                continue
            delay = r["ready"] - r["capture"]
            if delay >= TTL:
                counts["late"] += 1
                continue
            counts["on_time"] += 1
            eligible[delay // PERIOD + 1] += 1
            if not r["installed"]:
                counts["on_time_uninstalled"] += 1
                continue
            counts["installed"] += 1
            if r["used"] is not None:
                used[r["used"]] += 1
                counts["in_window"] += 1
            else:
                counts["installed_without_latch"] += 1
                # At j=0 a new reply cannot yet be latched. Check actual use.
                next_step = (r["window"] + 1) * 5
                if next_step < len(c["steps"]):
                    _check(c["steps"][next_step]["source"] == "old", "unused next buffer")
                    used[5] += 1
                else:
                    counts["installed_unused"] += 1
        previous = None
        for s in c["steps"][5:]:
            source = s["source"]
            counts["feedback_steps"] += 1
            counts[source] += 1
            if source == "fallback":
                counts["fallback_runs"] += previous != source
            else:
                ages[s["j"] + (5 if source == "old" else 0)] += 1
            previous = source
    n = sum(ages.values())
    return dict(**counts, eligible_tick=eligible, first_use_tick=used, command_age_ticks=ages,
                mean_age_ms=50 * sum(j * k for j, k in ages.items()) / n if n else None)


def _pair(left, right):
    _check(left.keys() == right.keys(), "different client assignments")
    counts = Counter(dict.fromkeys((
        "clients initial_state_changes initial_observation_changes initial_chunk_changes "
        "initial_prefix_changes initial_matches state_changes "
        "length_changes terminal_changes common_steps source_changes command_changes "
        "prefix_states prefix_state_changes common_requests left_only_requests right_only_requests "
        "prefix_observations prefix_observation_changes shared_inputs both_denied left_only_returned "
        "right_only_returned both_returned chunk_changes"
    ).split(), 0))
    first_command, first_sources = Counter(), Counter()
    first_state, first_observation = Counter(), Counter()
    outcomes = {k: Counter(both=0, left_only=0, right_only=0, neither=0)
                for k in ("terminal", "cutoff_success")}
    widths = {}
    strata = {k: dict(n=0, chunk_changes=0, max_abs=None)
              for k in ("same_width", "different_width", "same_ordered_batch_and_lane")}
    for ident, a in left.items():
        b = right[ident]
        _check((a["identity"], a["initial_key"]) == (b["identity"], b["initial_key"]),
               "unmatched start or initial key")
        counts["clients"] += 1
        fields = ("initial_state", "initial_observation", "initial_chunk")
        for field in fields:
            counts[field+"_changes"] += a[field] != b[field]
        initial = [[(s["command"], s["state"], s["done"]) for s in c["steps"][:5]]
                   for c in (a, b)]
        counts["initial_prefix_changes"] += initial[0] != initial[1]
        counts["initial_matches"] += initial[0] == initial[1] and all(a[k] == b[k] for k in fields)
        counts["terminal_changes"] += a["terminal"] != b["terminal"]
        for field, table in outcomes.items():
            if a[field] == b[field]:
                table["both" if a[field] else "neither"] += 1
            else:
                table["left_only" if a[field] else "right_only"] += 1
        counts["length_changes"] += len(a["steps"]) != len(b["steps"])
        first, changed_state = None, False
        for j, (x, y) in enumerate(zip(a["steps"], b["steps"])):
            counts["common_steps"] += 1
            counts["source_changes"] += x["source"] != y["source"]
            if x["state"] != y["state"]:
                counts["state_changes"] += 1
                if not changed_state:
                    first_state[j] += 1
                    changed_state = True
            if x["command"] != y["command"]:
                counts["command_changes"] += 1
                if first is None:
                    first = j
                    first_command[j] += 1
                    first_sources[x["source"] + "/" + y["source"]] += 1
            if first is None:
                counts["prefix_states"] += 1
                counts["prefix_state_changes"] += x["state"] != y["state"]

        n = len(a["requests"]) - len(b["requests"])
        counts["left_only_requests"] += max(n, 0)
        counts["right_only_requests"] += max(-n, 0)
        changed_view = False
        for x, y in zip(a["requests"], b["requests"]):
            w = x["window"]
            _check(w == y["window"] and x["key"] == y["key"], "unmatched request or noise")
            counts["common_requests"] += 1
            shared = x["observation"] == y["observation"]
            # Capture precedes command 5*w, even if that very command diverges.
            if first is None or 5*w <= first:
                counts["prefix_observations"] += 1
                counts["prefix_observation_changes"] += not shared
            if not shared:
                if not changed_view:
                    first_observation[w] += 1
                    changed_view = True
                continue
            counts["shared_inputs"] += 1
            u, v = x["actions"], y["actions"]
            if u is None or v is None:
                if u is v:
                    counts["both_denied"] += 1
                else:
                    counts["left_only_returned" if v is None else "right_only_returned"] += 1
                continue
            counts["both_returned"] += 1
            counts["chunk_changes"] += u != v
            m, n = len(x["batch"][1]), len(y["batch"][1])
            by_width = widths.setdefault(f"{m}/{n}", dict(n=0, chunk_changes=0))
            by_width["n"] += 1
            by_width["chunk_changes"] += u != v
            groups = ["same_width" if m == n else "different_width"]
            if x["batch"] == y["batch"]:
                groups.append("same_ordered_batch_and_lane")
            delta = max(abs(s-t) for p, q in zip(u, v) for s, t in zip(p, q))
            for name in groups:
                item = strata[name]
                item["n"] += 1
                item["chunk_changes"] += u != v
                item["max_abs"] = max(item["max_abs"] or 0.0, delta)
    return dict(**counts, outcomes=outcomes, by_width=widths, **strata, first_command_step=first_command,
                first_command_sources=first_sources, first_state_step=first_state,
                first_observation_window=first_observation)


def report(first, second):
    a, b = _load(first, 1), _load(second, 2)
    runs = {}
    for i, traces in enumerate((a, b), 1):
        runs[str(i)] = dict(
            control={k: _control(traces[k]) for k in MODES},
            pairs={f"{x}_vs_{y}": _pair(traces[x], traces[y]) for x, y in combinations(MODES, 2)})
    return dict(runs=runs, repeat_pairs={k: _pair(a[k], b[k]) for k in MODES},
                scope="Descriptive comparisons by block, phase and robot. Repeat pairs use 1 then 2. "
                      "Terminal outcomes include late completions. Cutoff success requires "
                      "the final step to end by the reservation boundary. Each start occurs in "
                      "both phases. Initial matches require equal initial state, observation, full chunk and "
                      "startup commands, states and done flags. Common steps and requests stop "
                      "at the shorter trace. Prefix states follow "
                      "identical commands, prefix observations precede the first changed command. "
                      "Step indices start at zero including startup. Request windows start at one. "
                      "Shared inputs require the same focal observation hash and noise key. "
                      "Returns include late chunks. Width and action comparisons require two returns "
                      "on shared inputs. Ordered batch and lane is a subset of same width. "
                      "Chunk equality compares all 70 logged numbers without tolerance. "
                      "Eligibility requires receipt strictly before a tick. Tick 5 first use requires "
                      "actual next-buffer consumption. Ages count nominal 50 ms ticks since the "
                      "source capture, excluding startup steps and fallback. The initial tail uses "
                      "nominal capture zero. Fallback holds the gripper and zeros relative pose. "
                      "Starts recur and stopping can differ. Hashes do not verify model tensors. "
                      "Timing, peers, rendering and runtime may vary. These traces cannot isolate "
                      "a causal effect of width or scheduling.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.first, args.second), allow_nan=False, indent=2, sort_keys=True))
