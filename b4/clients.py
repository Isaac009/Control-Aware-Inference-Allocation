"""Reconstruct B4 client commands, outages and matched feedback from raw trials."""

import argparse
from collections import Counter
from itertools import combinations, groupby
import json
from pathlib import Path

from b0.control import PERIOD, TTL, WINDOW
from b0.fleet_audit import _check, _client
from b1.fleet_audit import _contacts, _roster
from b3.dispatch_audit import distribution
from b3.feedback import _batches, _control, _pair
from b3.fleet_audit import CLIENTS, PHASES, WINDOWS, _fingerprint, _integers, _noise
from b4.plan import schedule


MODES = ("fixed", "single", "proactive", "guarded")
TASKS = ("milk", "drawer", "plate", "bottle")
BLOCKS = tuple(range(13, 19))


def _lengths(flags):
    return [sum(group) for active, group in groupby(flags) if active]


def _assignment(row, client, entry):
    """Run the controller audit first, then count contiguous runs on one trace."""
    i, b = client["robot"], row["block"]
    steps, requests = client["steps"], client["requests"]
    stats = Counter()
    _client(client, row["initial"][i], row["base"] + row["offsets"][i], WINDOWS, stats)
    _contacts(client, entry["geometry"], stats)
    exit_ns = steps[-1]["end"]
    _check(_integers(client, ("robot", "start")) and exit_ns <= row["finished_ns"]
           and all(_integers(s, ("w", "j")) and _fingerprint(s["state"])
                   and type(s["time"]) in (int, float) for s in steps),
           "invalid client, step or state")
    for r in requests:
        _check(_integers(r, ("robot", "window")) and _fingerprint(r["observation"])
               and r["key"] == _noise(b, i, r["window"]) and r["ready"] <= row["finished_ns"],
               "invalid request, observation, noise or receipt")
    status = "".join("D" if r["actions"] is None else
                     "L" if r["ready"] >= r["capture"] + TTL else "T" for r in requests)
    losses = _lengths(x != "T" for x in status)
    denials = _lengths(x == "D" for x in status)
    fallback = _lengths(s["source"] == "fallback" for s in steps)
    control = _control({i: client})
    _check(control["late"] == stats["missed"] == status.count("L")
           and control["denied"] == status.count("D")
           and control["on_time"] + sum(losses) == len(requests)
           and control["in_window"] == stats["used"]
           and len(fallback) == stats["fallback_runs"]
           and sum(fallback) == stats["fallback_steps"], "inconsistent client accounting")
    return dict(
        repeat=row["repeat"], block=b, phase=row["phase"], mode=row["mode"], order=row["order"],
        robot=i, task=TASKS[(i + b) % 4], start=entry["start"], exit_ns=exit_ns,
        terminal=client["terminal"], success=client["terminal"] and exit_ns <= row["reservation_end"],
        assigned=WINDOWS, issued=len(requests), unissued=stats["unissued"], status=status,
        served=len(requests)-control["denied"], on_time=control["on_time"],
        denied=control["denied"], late=control["late"], lost=sum(losses),
        episodes=len(losses), consecutive=sum(n >= 2 for n in losses),
        long_runs=sum(n >= 5 for n in losses), max_loss=max(losses, default=0),
        max_denied=max(denials, default=0), right_censored=int(status.endswith(("D", "L"))),
        installed=stats["installed"], used=stats["used"], delayed_latch=stats["delayed_latch"],
        robot_steps=len(steps), overruns=stats["overruns"], fallback_steps=stats["fallback_steps"],
        fallback_runs=len(fallback), fallback_lengths=fallback, max_fallback=max(fallback, default=0),
        recoveries=stats["recoveries"], new_steps=stats["new_steps"], old_steps=stats["old_steps"],
        initial_steps=stats["initial_steps"], mean_age_ms=control["mean_age_ms"])


def _trial(row, expected, roster, warm, chunks, prefixes):
    repeat, b, phase, mode, order = expected
    offsets = ([i*TTL//CLIENTS for i in range(CLIENTS)] if phase == "spread"
               else [0]*3 + [PERIOD]*3)
    _check(_integers(row, ("repeat", "block", "order", "base", "reservation_end", "finished_ns"))
           and (row["repeat"], row["block"], row["phase"], row["mode"], row["order"]) == expected
           and row["version"] == mode and len(row["initial"]) == CLIENTS
           and [c["robot"] for c in row["robots"]] == list(range(CLIENTS)), "trial identity or order")
    _check(row["offsets"] == offsets and all(type(o) is int for o in row["offsets"])
           and row["reservation_end"] == row["base"] + max(offsets) + (WINDOWS+1)*TTL,
           "invalid offsets or reservation")
    _check(row["initial_service"] == warm["service"]
           and chunks.setdefault(b, row["initial"]) == row["initial"], "initial batch changed")
    # This tags the returned actions for matched-input comparisons. The server
    # audit independently checks the decisions, pending queues and service times.
    _check(all("batch" not in r for c in row["robots"] for r in c["requests"]),
           "unexpected batch metadata")
    _batches(row)
    records = []
    for i, client in enumerate(row["robots"]):
        entry = roster[i]
        record = _assignment(row, client, entry)
        prefix = [(s["time"], s["state"], s["pairs"], s["fingers"], s["done"])
                  for s in client["steps"][:WINDOW]]
        _check(prefixes.setdefault((b, i), prefix) == prefix, "pre-request trajectory changed")
        client.update(identity=tuple(entry[k] for k in ("suite", "task_id", "start", "bddl_sha256")),
                      initial_key=warm["keys"][i], initial_state=entry["initial"],
                      initial_observation=warm["hashes"][i], initial_chunk=row["initial"][i],
                      cutoff_success=record["success"])
        records.append(record)
    return records


def _control_summary(traces):
    result = _control(traces)
    result["timing"] = dict(
        step=distribution(s["end"]-s["begin"] for c in traces.values() for s in c["steps"]),
        tick_to_begin=distribution(s["begin"]-s["tick"] for c in traces.values() for s in c["steps"]),
        capture_to_send=distribution(r["sent"]-r["capture"]
                                     for c in traces.values() for r in c["requests"]),
        capture_to_ready=distribution(r["ready"]-r["capture"]
                                      for c in traces.values() for r in c["requests"]))
    return result


def report(*roots):
    _check(len(roots) == 4, "expected four B4 processes in acquisition order")
    traces = {m: {} for m in MODES}
    occurrences = {b: [] for b in BLOCKS}
    identities, starts, previous = {}, {}, {}
    comparisons = Counter(robots=0, roster_hash_changed=0, initial_hash_changed=0,
                          initial_chunk_changed=0, prefix_changed=0)
    assignments, roster_changes = [], {}
    for repeat, root in enumerate(roots, 1):
        def read(name):
            return json.loads((Path(root)/name).read_bytes())

        phases, chunks, prefixes, initial = set(), {}, {}, {}
        changes = 0
        for b, phase, arms in schedule(repeat):
            _check(b in BLOCKS and phase in PHASES and (b, phase) not in phases
                   and sorted(arms) == sorted(MODES), "invalid B4 schedule")
            phases.add((b, phase))
            if b not in initial:
                roster, warm = read(f"clients_{b}.json"), read(f"initial_{b}.json")
                _roster(roster, b, identities)
                _check(warm["keys"] == [_noise(b, i, 0) for i in range(CLIENTS)]
                       and _integers(warm["keys"], range(CLIENTS))
                       and len(warm["hashes"]) == CLIENTS and all(map(_fingerprint, warm["hashes"])),
                       "invalid initial noise or observation")
                for i, entry in enumerate(roster):
                    fields = {k: v for k, v in entry.items() if k != "observation"}
                    _check(_integers(entry, ("task_id", "start", "freq"))
                           and all(_fingerprint(entry[k]) for k in ("bddl_sha256", "initial", "observation"))
                           and starts.setdefault((b, i), fields) == fields, "invalid or changed roster")
                    changes += entry["observation"] != warm["hashes"][i]
                initial[b] = roster, warm
                occurrences[b].append(repeat)
            roster, warm = initial[b]
            for order, mode in enumerate(arms):
                row = read(f"b{b}_n6_{phase}_{mode}.json")
                expected = (repeat, b, phase, mode, order)
                assignments.extend(_trial(row, expected, roster, warm, chunks, prefixes))
                for i, client in enumerate(row["robots"]):
                    traces[mode][repeat, b, phase, i] = client
        _check(len(initial) == 3 and len(phases) == 6, "incomplete process")
        roster_changes[str(repeat)] = changes
        # Count variation in startup only once per start, independent of the
        # number of phase patterns and arms that reuse the warmed batch.
        for b, (roster, warm) in initial.items():
            for i, entry in enumerate(roster):
                now = dict(roster_hash=entry["observation"], initial_hash=warm["hashes"][i],
                           initial_chunk=chunks[b][i], prefix=prefixes[b, i])
                if (b, i) in previous:
                    comparisons["robots"] += 1
                    for field in now:
                        comparisons[field+"_changed"] += previous[b, i][field] != now[field]
                previous[b, i] = now
    _check(all(len(pair) == 2 for pair in occurrences.values()), "missing matched process")

    def occurrence(mode, index):
        return {(b, phase, i): traces[mode][pair[index], b, phase, i]
                for b, pair in occurrences.items() for phase in PHASES for i in range(CLIENTS)}

    return dict(
        assignments=assignments, by_mode={m: _control_summary(traces[m]) for m in MODES},
        arm_pairs={f"{x}_vs_{y}": _pair(traces[x], traces[y]) for x, y in combinations(MODES, 2)},
        repeat_pairs={m: _pair(occurrence(m, 0), occurrence(m, 1)) for m in MODES},
        processes_by_block=occurrences, across_repeats=comparisons,
        roster_to_initial_changes=roster_changes,
        scope="Each status character covers one issued window in order. D is denied including "
              "supersession, L is a returned chunk received at or after expiry, T is timely. "
              "Loss runs combine D and L and are right-censored at the last issued loss if no "
              "timely response follows. Long runs have at least five losses. Fallback lengths "
              "count contiguous commands. Exit is the absolute final step end. Success requires "
              "native termination by reservation end. Used counts in-window latches. First use "
              "at tick 5 requires actual use of a buffered command. Age counts nominal 50 ms "
              "ticks after source capture excluding startup and fallback. Timing includes all "
              "steps and all requests including denials. Arm pairs match within process and "
              "repeat pairs compare the earlier and later process for each block. Common traces "
              "stop at the shorter length. Shared inputs match focal observation hash and noise "
              "key. Chunk comparisons require two returns, including late replies, and compare "
              "all 70 numbers exactly. Width and peer changes are observational.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs=4, type=Path)
    print(json.dumps(report(*parser.parse_args().runs), indent=2, sort_keys=True, allow_nan=False))
