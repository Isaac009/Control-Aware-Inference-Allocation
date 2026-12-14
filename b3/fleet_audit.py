"""Reconstruct both B3 fleets from client records and the service ledger."""

import argparse
from collections import Counter
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re

import numpy as np

from b0.control import TTL, WINDOW
from b0.fleet_audit import _check
from b1.calibration import dispatches
from b1.challenge_audit import _rates
from b1.fleet_audit import _coverage, _roster, _streaks, _workload


ROOT = Path(__file__).resolve().parents[1]
BLOCKS = (9, 10, 11, 12)
PHASES = ("spread", "groups")
VERSIONS = ("fixed", "calendar", "proactive")
WINDOWS = 48
CLIENTS = 6


@lru_cache(None)
def _noise(block, i, w):
    seed = np.random.SeedSequence([20261123, 5151, 100+block, i, w])
    return int(seed.generate_state(1)[0])


def _digest(path):
    return sha256(path.read_bytes()).hexdigest()


def _fingerprint(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def _integers(obj, names):
    return all(type(obj[k]) is int and obj[k] >= 0 for k in names)


def _service(s, after, before):
    parts = ("transform_ns", "sample_ns", "decode_ns")
    _check(_integers(s, (*parts, "start_ns", "finish_ns", "total_ns"))
           and after <= s["start_ns"] < s["finish_ns"] <= before
           and s["finish_ns"]-s["start_ns"] == s["total_ns"] == sum(s[k] for k in parts),
           "invalid service interval or decomposition")


def _ledger(row):
    """Check FIFO order and integer clocks in addition to B0's plan and reply checks."""
    done, replaced = Counter(), {}
    for event in row["ledger"]:
        now = event["decision"]
        _check(type(now) is int and now <= row["finished_ns"], "decision outside trial")
        superseded = event["kind"] == "superseded"
        if superseded:
            old = event["request"]
            k = str(old["robot"])
            q = {k: old}
        else:
            q = event["pending"]
        for k, h in q.items():
            _check(_integers(h, ("robot", "window", "capture", "observed", "sent", "enqueued", "key"))
                   and h["window"] == done[k]+1, "invalid header or non-FIFO dispatch")
            if k in replaced:
                _check(h["enqueued"] <= replaced.pop(k), "replacement arrived after rejection")
        if superseded:
            r = row["robots"][old["robot"]]["requests"][old["window"]-1]
            _check("service" not in event, "service on supersession")
            replaced[k] = r["ready"]
            done[k] += 1
        else:
            _check(type(event["sent"]) is int and event["sent"] <= row["finished_ns"],
                   "dispatch outside trial")
            done.update(event["denied"])
            if event["batches"]:
                _service(event["service"], now, event["sent"])
                done.update(event["batches"][0])
    _check(not replaced and all(done[str(i)] == len(c["requests"])
                                for i, c in enumerate(row["robots"])), "unfinished FIFO")


def _trial(row, profile, roster, initial, prefixes, keys):
    block = row["block"]
    _check(_integers(row, ("base", "finished_ns", "reservation_end"))
           and all(type(v) is int for v in row["offsets"])
           and row["reservation_end"] == row["base"]+max(row["offsets"])+(WINDOWS+1)*TTL,
           "invalid trial clocks")
    # Proactive can only extend the fixed wait. Verify that floor with B0, then
    # audit the full wait rule on the original trace in b3.dispatch_audit.
    baseline = dict(row, mode="fixed") if row["mode"] == "proactive" else row
    w = _workload(baseline, dict(windows=WINDOWS, profile=profile), roster, initial, prefixes, keys)
    _ledger(row)
    for i, c in enumerate(row["robots"]):
        _check(_integers(c, ("robot", "start")) and c["steps"][-1]["end"] <= row["finished_ns"]
               and all(_integers(s, ("w", "j")) and _fingerprint(s["state"]) for s in c["steps"]),
               "invalid step or state fingerprint")
        for r in c["requests"]:
            _check(_integers(r, ("robot", "window")) and _fingerprint(r["observation"])
                   and r["key"] == _noise(block, i, r["window"])
                   and r["ready"] <= row["finished_ns"], "invalid observation, noise or receipt")
    # B3 uses the actual last command end, even for clients reaching the horizon.
    exits = [c["steps"][-1]["end"] for c in row["robots"]]
    w["first_exit_ns"] = min(exits)
    stats = w["stats"]
    success = sum(c["terminal"] and end <= row["reservation_end"]
                  for c, end in zip(row["robots"], exits, strict=True))
    stats.update(issued=stats["requests"], on_time=stats["served"]-stats["missed"],
                 successes=success, outside_cutoff=stats["terminals"]-success,
                 reserved_ns=row["reservation_end"]-row["base"],
                 decisions_before_first_exit=sum(e["kind"] == "decision"
                     and e["decision"] < w["first_exit_ns"] for e in row["ledger"]),
                 early_terminals=sum(c["terminal"] and len(c["steps"]) < WINDOW*(WINDOWS+1)
                                     for c in row["robots"]))
    _check(stats["issued"]+stats["unissued"] == stats["assigned"]
           and stats["on_time"]+stats["missed_or_denied"] == stats["issued"],
           "inconsistent request counts")
    samples = list(dispatches(row))
    w.update(mode=row["mode"], version=row["version"], order=row["order"], repeat=row["repeat"],
             rates=_rates(stats), coverage=_coverage(samples, profile, stats))
    return w, samples


def _pool(records, profile):
    stats, closed, censored = Counter(), Counter(), Counter()
    samples = []
    for w, batches in records:
        stats.update(w["stats"])
        closed.update(w["streaks"]["closed_by_length"])
        censored.update(w["streaks"]["right_censored_by_length"])
        samples.extend(batches)
    return dict(stats=stats, rates=_rates(stats), streaks=_streaks(closed, censored),
                coverage=_coverage(samples, profile, stats))


def _manifest(meta, repeat):
    original = json.loads((ROOT/"runs/b2_fleet_001/manifest.json").read_bytes())
    runtime = ("settings", "host", "python", "versions", "openpi", "libero", "sha256")
    _check(all(meta[k] == original[k] for k in runtime), "B2 runtime or frozen policy changed")
    for name, digest in meta["sha256"].items():
        if not Path(name).is_absolute():
            _check(_digest(ROOT/name) == digest, "changed runtime file "+name)
    for source in ("b0", "b1", "b2", "b3"):
        files = ([ROOT/"b3/plan.py", ROOT/"b3/fleet.py"] if source == "b3"
                 else sorted((ROOT/source).glob("*.py")))
        _check(meta[source+"_sources"] == {str(f.relative_to(ROOT)): _digest(f) for f in files},
               "changed "+source+" source hashes")
    profiles = ROOT/"paper2/b2/profiles.json"
    profile = json.loads(profiles.read_bytes())["profiles"]["updated"]
    inputs = {"profiles.json": _digest(profiles),
              "PROTOCOL.md": _digest(ROOT/"paper2/b3/PROTOCOL.md")}
    _check(meta["input_hashes"] == inputs and meta["profiles"] == dict.fromkeys(VERSIONS, profile),
           "changed protocol or timing parameters")
    _check(_integers(meta, ("repeat", "windows")) and meta["repeat"] == repeat
           and meta["clock"] == "monotonic_ns" and meta["windows"] == WINDOWS
           and meta["modes"] == list(VERSIONS), "unexpected B3 design")
    return profile


def report(first, second):
    hashes, workloads, records = {}, {}, []
    identities, starts, previous_obs, previous_actions, previous_prefixes = {}, {}, {}, {}, {}
    keys = {}
    comparisons = Counter(robots=0, roster_hash_changed=0, initial_hash_changed=0,
                          initial_chunk_changed=0, prefix_changed=0)
    roster_to_initial = {}
    end = 0
    for repeat, root in enumerate((Path(first), Path(second)), 1):
        files = hashes[str(repeat)] = {}

        def load(name):
            data = (root/name).read_bytes()
            files[name] = sha256(data).hexdigest()
            return json.loads(data)

        meta = load("manifest.json")
        profile = _manifest(meta, repeat)
        initial, prefixes = {}, {}
        differences = 0
        for b in BLOCKS if repeat == 1 else BLOCKS[::-1]:
            roster = load(f"clients_{b}.json")
            _roster(roster, b, identities)
            warm = load(f"initial_{b}.json")
            _check(len(warm["keys"]) == CLIENTS and _integers(warm["keys"], range(CLIENTS))
                   and warm["keys"] == [_noise(b, i, 0) for i in range(CLIENTS)]
                   and len(warm["hashes"]) == CLIENTS and all(map(_fingerprint, warm["hashes"])),
                   "invalid initial keys or observations")
            _service(warm["service"], end, warm["service"]["finish_ns"])
            end = warm["service"]["finish_ns"]
            for i, client in enumerate(roster):
                fields = {k: v for k, v in client.items() if k != "observation"}
                _check(all(_fingerprint(client[k]) for k in ("bddl_sha256", "initial", "observation"))
                       and starts.setdefault((b, i), fields) == fields, "roster changed across repeats")
                obs = client["observation"], warm["hashes"][i]
                differences += obs[0] != obs[1]
                old = previous_obs.setdefault((b, i), obs)
                if repeat == 2:
                    comparisons["robots"] += 1
                    comparisons["roster_hash_changed"] += old[0] != obs[0]
                    comparisons["initial_hash_changed"] += old[1] != obs[1]
            for phase in PHASES if repeat == 1 else PHASES[::-1]:
                shift = (b-9+PHASES.index(phase)) % len(VERSIONS)
                arms = VERSIONS[shift:]+VERSIONS[:shift]
                for order, arm in enumerate(arms if repeat == 1 else arms[::-1]):
                    name = f"b{b}_n6_{phase}_{arm}"
                    row = load(name+".json")
                    _check(_integers(row, ("block", "repeat", "order", "base"))
                           and (row["block"], row["repeat"], row["phase"], row["mode"],
                                row["version"], row["order"], len(row["robots"]))
                           == (b, repeat, phase, arm, arm, order, CLIENTS), "trial or order mismatch")
                    _check(row["initial_service"] == warm["service"] and row["base"] > end,
                           "trial overlap or changed initial service")
                    record = _trial(row, profile, roster, initial, prefixes, keys)
                    end = max(row["finished_ns"], row["reservation_end"])
                    records.append(record)
                    workloads[f"r{repeat}_{name}"] = record[0]
            for i, chunk in enumerate(initial[b, CLIENTS]):
                prefix = prefixes[b, CLIENTS, i]
                comparisons["initial_chunk_changed"] += previous_actions.setdefault((b, i), chunk) != chunk
                comparisons["prefix_changed"] += previous_prefixes.setdefault((b, i), prefix) != prefix
        roster_to_initial[str(repeat)] = differences
        _check({p.name for p in root.glob("*.json")} == files.keys(), "unexpected run files")

    def group(field, labels):
        return {str(k): _pool((r for r in records if r[0][field] == k), profile) for k in labels}

    return dict(sha256=hashes, input_hashes=meta["input_hashes"], totals=_pool(records, profile),
                by_version=group("version", VERSIONS), by_repeat=group("repeat", (1, 2)),
                workloads=workloads, across_repeats=comparisons, roster_to_initial_changes=roster_to_initial,
                scope="Six simulated clients per trial. Assigned counts scheduled request slots. "
                      "Successes are native terminal steps completed by reservation end. "
                      "Denials include supersessions. A reply at expiry is late. Streaks end at a "
                      "timely response or are censored at each client's last issued request. "
                      "Every dispatch uses the B0 admission plan. The separate dispatch audit checks "
                      "intake and the full waiting rules. Initial images, chunks and simulated "
                      "prefixes are compared across repeats without assuming exact EGL replay.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.first, args.second), indent=2, sort_keys=True, allow_nan=False))
