"""Prospective B2 timing audit, including common exposure and outage onsets."""

import argparse
from collections import Counter
import csv
from fractions import Fraction
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path

from b0.control import TTL
from b1.calibration import dispatches
from b1.challenge_audit import (
    COUNTS, OPPORTUNITIES, PHASES, VERSIONS, _budgets, _census, _delta, _pool, _rates,
    _thresholds,
)
from b1.fleet_audit import _check, _coverage, _roster, _workload
from b1.screen import prefix
from b1.streak_contacts import summarize


BLOCKS = (6, 7, 8)
FROZEN = Path(__file__).resolve().parents[1] / "paper2/b1/refit.json"
EVIDENCE = FROZEN.parent.parent / "b2"


def _streams(name, row, exit_ns):
    """Separate each client's issued prefix, including requests still in flight at exit."""
    streams = []
    for i, client in enumerate(row["robots"]):
        events = []
        for r in client["requests"]:
            w, expiry = r["window"], r["capture"] + TTL
            p = prefix(row, i, w)
            reason = "denied" if r["actions"] is None else "missed" if r["ready"] >= expiry else None
            events.append(dict(window=w, reason=reason, contact=p["contact"], buffer=p["buffer"],
                               stale=p["stale_steps"], bilateral=p["bilateral"],
                               transitions=p["transitions"], full_fleet=expiry <= exit_ns))
        streams.append(dict(trial=name, robot=i, events=events))
    return streams


def _outages(streams, *, details=False):
    runs = []
    for s in streams:
        for loss, group in groupby(s["events"], lambda e: e["reason"] is not None):
            if not loss:
                continue
            path = list(group)
            runs.append(dict(trial=s["trial"], robot=s["robot"], start=path[0]["window"],
                             censored=path[-1]["window"] == len(s["events"]), events=path))

    def counts(episodes):
        onset = [r["events"][0] for r in episodes]
        return dict(**summarize(episodes), onset_buffer=sum(e["buffer"] for e in onset),
                    onset_contact_buffer=sum(e["buffer"] and e["contact"] for e in onset),
                    onset_bilateral=sum(e["bilateral"] for e in onset),
                    onset_stale=sum(e["stale"] > 0 for e in onset))

    result = dict(all=counts(runs), single=counts([r for r in runs if len(r["events"]) == 1]),
                  consecutive=counts([r for r in runs if len(r["events"]) >= 2]))
    if details:
        result["episodes"] = runs
    return result


def _check_outages(outages, streaks):
    counts = outages["all"]
    _check((counts["runs"], counts["requests"], counts["censored"],
            outages["consecutive"]["runs"], outages["single"]["runs"])
           == (streaks["episodes"], streaks["affected_requests"], streaks["right_censored"],
               streaks["consecutive"], streaks["singles"]), "loss runs disagree with B1 audit")


def _losses(events):
    counts = Counter(e["reason"] for e in events)
    issued = sum(counts.values())
    lost = counts["denied"] + counts["missed"]
    _check(counts[None]+lost == issued, "unknown reply status")
    return dict(issued=issued, denied=counts["denied"], missed=counts["missed"],
                missed_or_denied=lost, on_time=counts[None],
                missed_or_denied_per_issued=lost/issued if issued else None)


def _onset_rates(outages, n):
    runs = outages["consecutive"]
    return dict(consecutive_per_issued=runs["runs"]/n if n else None,
                consecutive_contact_per_issued=runs["onset"]/n if n else None)


def _matched(pairs, full_fleet):
    """Trim both arms before classifying runs. Never bridge robots or use a later outcome."""
    included = {v: [] for v in VERSIONS}
    tails = {v: [] for v in VERSIONS}
    outcomes = {(a, b): 0 for a in (False, True) for b in (False, True)}
    for pair in pairs:
        for a, b in zip(pair["original"], pair["updated"], strict=True):
            _check(a["robot"] == b["robot"], "unmatched robot")
            limit = min(len(a["events"]), len(b["events"]))
            if full_fleet:
                limit = min(sum(e["full_fleet"] for e in c["events"]) for c in (a, b))
            for c, v in zip((a, b), VERSIONS):
                included[v].append(dict(c, events=c["events"][:limit]))
                tails[v].extend(c["events"][limit:])
            for left, right in zip(a["events"][:limit], b["events"][:limit], strict=True):
                _check(left["window"] == right["window"] and
                       (not full_fleet or left["full_fleet"] and right["full_fleet"]),
                       "nonmatching paired window")
                outcomes[left["reason"] is not None, right["reason"] is not None] += 1
    n = sum(outcomes.values())
    result = dict(n=n, both_on_time=outcomes[False, False], both_lost=outcomes[True, True],
                  original_only_lost=outcomes[True, False], updated_only_lost=outcomes[False, True])
    for v, streams in included.items():
        stats = _losses(e for s in streams for e in s["events"])
        _check(stats["issued"] == n and stats["missed_or_denied"] ==
               result[v+"_only_lost"] + result["both_lost"], "matched counts inconsistent")
        outages = _outages(streams)
        result[v] = dict(**stats, excluded=_losses(tails[v]), outages=outages,
                         **_onset_rates(outages, n))
    delta = result["updated_only_lost"] - result["original_only_lost"]
    result.update(updated_minus_original=delta, rate_difference=delta/n if n else None)
    return result


def _sensitivity(pairs):
    return dict(common=_matched(pairs, False), full_fleet=_matched(pairs, True))


def _cell_summary(paired, workloads):
    """Give each phase/block cell equal weight, then omit one entire block at a time."""
    result = {}
    for subset in ("observed", "common", "full_fleet"):
        differences = {}
        for cell, row in paired.items():
            arms = ([workloads[cell+"_"+v]["stats"] for v in VERSIONS] if subset == "observed"
                    else [row["matched"][subset][v] for v in VERSIONS])
            if all(a["issued"] for a in arms):
                old, new = (Fraction(a["missed_or_denied"], a["issued"]) for a in arms)
                differences[cell] = new-old

        def mean(exclude=None):
            values = [d for k, d in differences.items() if paired[k]["block"] != exclude]
            return dict(cells=len(values), mean_rate_difference=float(sum(values)/len(values))
                        if values else None)

        result[subset] = dict(**mean(), lower=sum(d < 0 for d in differences.values()),
                              higher=sum(d > 0 for d in differences.values()),
                              tied=sum(d == 0 for d in differences.values()),
                              undefined=len(paired)-len(differences),
                              omit_block={str(b): mean(b) for b in BLOCKS})
    return result


def _trial(name, row, meta, roster, initial, prefixes, keys, budgets):
    version = row["version"]
    other = "updated" if version == "original" else "original"
    profile = meta["profiles"][version]
    w = _workload(row, dict(meta, profile=profile), roster, initial, prefixes, keys)
    stats = w["stats"]
    stats.update(issued=stats["requests"], on_time=stats["served"]-stats["missed"],
                 early_terminals=sum(c["terminal"] and len(c["steps"]) < 5*(1+meta["windows"])
                                     for c in row["robots"]))
    _check(stats["issued"]+stats["unissued"] == stats["assigned"] and
           stats["on_time"]+stats["missed_or_denied"] == stats["issued"], "missing assignments")
    samples = list(dispatches(row))
    opportunities, first, changes = _census(row, w, profile, budgets[other])
    streams = _streams(name, row, w["first_exit_ns"])
    outages = _outages(streams, details=True)
    _check_outages(outages, w["streaks"])
    w.update(version=version, order=row["order"], rates=_rates(stats),
             coverage=_coverage(samples, profile, stats), same_batches=changes,
             opportunities=opportunities, first=first, outages=outages)
    w["rates"].update(_onset_rates(outages, stats["issued"]))
    return w, samples, streams


def _aggregate(records, profile):
    pool = _pool([(w, samples) for w, samples, _ in records], profile)
    pool["outages"] = _outages([s for _, _, streams in records for s in streams])
    _check_outages(pool["outages"], pool["streaks"])
    pool["rates"].update(_onset_rates(pool["outages"], pool["stats"]["issued"]))
    return pool


def _timing_decision(arms):
    """Apply the three prespecified comparisons to all issued requests."""
    a, b = (arms[v]["stats"] for v in VERSIONS)
    if not a["issued"] or not b["issued"]:
        return dict(prefer_updated=None, reason="no issued requests in at least one arm")
    tests = dict(loss_rate_lower=b["missed_or_denied"]*a["issued"] < a["missed_or_denied"]*b["issued"],
                 late_at_most_one_percent=100*b["missed"] <= b["issued"],
                 consecutive_rate_not_higher=b["consecutive"]*a["issued"] <= a["consecutive"]*b["issued"])
    return dict(prefer_updated=all(tests.values()), **tests)


def report(root: Path):
    hashes, workloads, paired = {}, {}, {}
    identities, initial, prefixes, keys = {}, {}, {}, {}
    records = {v: [] for v in VERSIONS}
    pairs = []

    def load(name):
        data = (Path(root) / name).read_bytes()
        hashes[name] = sha256(data).hexdigest()
        return json.loads(data)

    meta = load("manifest.json")
    frozen = FROZEN.read_bytes()
    refit = json.loads(frozen)
    profiles = meta["profiles"]
    _check(meta["clock"] == "monotonic_ns" and meta["windows"] == 48
           and set(profiles) == set(VERSIONS)
           and all(meta["modes"][f"6_{p}"] == "fixed" for p in PHASES), "unexpected B2 design")
    _check(meta["input_hashes"]["refit.json"] == sha256(frozen).hexdigest()
           and profiles == refit["profiles"] and meta["modes"] == refit["modes"],
           "timing tables differ from B1 refit")
    for key in ("PROTOCOL.md", "profiles.json"):
        _check(meta["input_hashes"][key] == sha256((EVIDENCE/key).read_bytes()).hexdigest(),
               "changed B2 evidence: "+key)
    budgets = {v: _budgets(profiles[v]) for v in VERSIONS}
    for b in BLOCKS:
        roster = load(f"clients_{b}.json")
        _roster(roster, b, identities)
        for j, phase in enumerate(PHASES):
            cell = f"b{b}_n6_{phase}"
            sequence = VERSIONS if (b+j)%2 == 0 else VERSIONS[::-1]
            pair, end = {}, None
            for order, version in enumerate(sequence):
                name = f"{cell}_{version}"
                row = load(name+".json")
                _check((row["block"], row["phase"], row["version"], row["mode"],
                        len(row["robots"])) == (b, phase, version, "fixed", 6)
                       and type(row["order"]) is int and row["order"] == order,
                       "unexpected workload or arm order")
                _check(end is None or row["base"] > end, "arm chronology mismatch")
                record = _trial(name, row, meta, roster, initial, prefixes, keys, budgets)
                end = max(max(c["steps"][-1]["end"], c["requests"][-1]["ready"]
                              if c["requests"] else 0) for c in row["robots"])
                workloads[name], _, pair[version] = record
                records[version].append(record)
            pairs.append(pair)
            paired[cell] = dict(block=b, phase=phase, first_version=sequence[0],
                                matched=_sensitivity([pair]), **_delta(
                                    workloads[cell+"_original"], workloads[cell+"_updated"]))
    arms = {v: _aggregate(records[v], profiles[v]) for v in VERSIONS}
    phases = {p: {v: _aggregate([r for r in records[v] if r[0]["phase"] == p], profiles[v])
                  for v in VERSIONS} for p in PHASES}
    matched = _sensitivity(pairs)
    for subset in matched.values():
        for v in VERSIONS:
            counts = subset[v]
            for k in ("issued", "missed", "denied", "on_time"):
                _check(counts[k]+counts["excluded"][k] == arms[v]["stats"][k],
                       "unaccounted requests in common exposure comparison")
    return dict(sha256=hashes, refit_sha256=meta["input_hashes"]["refit.json"],
                input_hashes=meta["input_hashes"], timing_decision=_timing_decision(arms),
                workloads=workloads, by_version=arms, by_phase=phases, paired=paired,
                updated_minus_original=_delta(arms["original"], arms["updated"]),
                thresholds={v: _thresholds(budgets[v]) for v in VERSIONS},
                matched=matched, cell_summary=_cell_summary(paired, workloads),
                scope="B2 timing only. Updated minus original. Assigned counts request slots. "
                      "Denials include supersessions. A served reply at expiry is late. "
                      "Coverage rates count budget exceedances per executed batch. Opportunities "
                      "stop at the first exit. Same-batch diagnostics hold dispatch times fixed. "
                      "Onset counts runs with three prior completed target-contact samples "
                      "at the first loss. Consecutive counts runs of at least two losses. "
                      "An onset buffer is the initial or previous installed chunk. Common uses "
                      "the same robot and issued window in each paired cell. Full fleet also "
                      "requires expiry by both arms' first exits on their relative clocks. "
                      "Streaks are recomputed per prefix and right-censored at its last request. "
                      "Common indices need not have identical states. Stopping can depend on "
                      "service. Cells share starts within blocks. Cell means weight defined "
                      "cells equally. Block omissions are descriptive sensitivity checks.")


def write_csv(result, path):
    metadata = ("block", "phase", "mode", "version", "order", "clients")
    rates = tuple(result["by_version"]["original"]["rates"])
    onsets = ("runs", "censored", "onset", "onset_buffer", "onset_contact_buffer", "onset_stale")
    subsets = ("common", "full_fleet")
    fields = ("issued", "missed", "denied", "missed_or_denied", "missed_or_denied_per_issued")
    with Path(path).open("w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["name", *metadata, *COUNTS, *rates, "longest_streak", "right_censored",
                      "total_budget_exceedance_rate", *OPPORTUNITIES, "first_cue", "first_kind",
                      *("consecutive_"+k for k in onsets),
                      *(s+"_"+k for s in subsets for k in fields)])
        for name, w in result["workloads"].items():
            first = w["first"] or {}
            match = result["paired"][name.rsplit("_", 1)[0]]["matched"]
            out.writerow([name, *(w[k] for k in metadata), *(w["stats"][k] for k in COUNTS),
                          *(w["rates"][k] for k in rates), w["streaks"]["longest_observed"],
                          w["streaks"]["right_censored"], w["coverage"]["all"]["rate"]["total"],
                          *(w["opportunities"][k] for k in OPPORTUNITIES), first.get("cue"),
                          first.get("cue_type"), *(w["outages"]["consecutive"][k] for k in onsets),
                          *(match[s][w["version"]][k] for s in subsets for k in fields)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    data = report(args.root)
    if args.csv:
        write_csv(data, args.csv)
    print(json.dumps(data, indent=2, sort_keys=True, allow_nan=False))
