"""Provisional synchronous queue diagnostics from caia.inference warm timings.

Run with python -m caia.opportunities runs/profile_001. This replays measured
durations in hypothetical queues. It never loads a policy or runs a simulator.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from itertools import accumulate
from pathlib import Path

from caia import batching, handoff

PERIOD_NS = 50_000_000
REMAINING = 5
DEADLINE_NS = PERIOD_NS * REMAINING - 1  # decoded strictly before the latch


def _warm(manifest, trace):
    sizes, repeats = manifest["sizes"], manifest["repeats"]
    if (manifest.get("clock") != "monotonic_ns" or type(repeats) is not int or repeats < 2
            or any(type(s) is not int or s < 1 for s in sizes)
            or 1 not in sizes or len(set(sizes)) != len(sizes)):
        raise ValueError("Expected monotonic clock, unique sizes including 1 and >=2 rounds")
    times = {s: [] for s in sorted(sizes)}
    seen = set()
    last = 0
    for line in trace.splitlines():
        row = json.loads(line)
        if row["phase"] != "warm":
            continue
        size, elapsed = row["size"], row["total_ns"]
        start, end = row["start_ns"], row["finish_ns"]
        if (any(type(i) is not int for i in (size, elapsed, start, end))
                or size not in times or size in seen or elapsed <= 0
                or end - start != elapsed or start < last):
            raise ValueError("Malformed warm timing or inconsistent round order")
        times[size].append(elapsed)
        last = end
        seen.add(size)
        if len(seen) == len(times):
            seen.clear()
    if seen or any(len(values) != repeats for values in times.values()):
        raise ValueError("Incomplete warm timing rounds")
    return times


def _ticks(durations, residual):
    return [handoff.handoff_tick(0, residual + d, PERIOD_NS) for d in accumulate(durations)]


def _holdout(shape, predicted, residual, held):
    """Replay a frozen shape, using a different warm round per batch.

    Blocks do not overlap within this scenario. Scenarios reuse the same rows.
    """
    n = len(held[1]) // len(shape)
    exact = safe = distinct = 0
    for block in range(n):
        start = block * len(shape)
        ticks = _ticks((held[s][start + i] for i, s in enumerate(shape)), residual)
        exact += ticks == predicted
        safe += ticks[-1] <= REMAINING
        if len(ticks) >= 2 and ticks[0] < ticks[1] < REMAINING and ticks[-1] <= REMAINING:
            distinct += 1
    return dict(blocks=n, exact_tick_vector=exact, all_on_time=safe,
                first_two_distinct_usable_and_all_on_time=distinct)


def _queue(count, durations, residuals, held):
    # Fixed IDs break EDF ties. All clients have the same age and command clock.
    pending = [batching.Request(f"r{i:06d}", 0, DEADLINE_NS) for i in range(count)]
    contexts = []
    groups = defaultdict(list)
    for residual in residuals:
        plan = batching.plan_batches(pending, now_ns=0, gpu_free_ns=residual,
                                     duration_ns=durations)
        shape = tuple(len(b.requests) for b in plan)
        ticks = _ticks((durations[s] for s in shape), residual)
        row = dict(residual_ns=residual, batch_sizes=list(shape), ticks=ticks,
                   all_on_time=all(b.on_time for b in plan), timing_exchanges=0,
                   holdout=_holdout(shape, ticks, residual, held))
        contexts.append(row)
        if not row["all_on_time"]:
            row["reason"] = "overload"
            continue
        if len(plan) == 1:
            row["reason"] = "single_batch"
            continue
        # Exchangeable homogeneous clients all see exactly the same two slots.
        # Use a fixed representative pair and keep its identity across contexts.
        pairs = list(batching.exchanges(plan))
        a, b = (r.request_id for r in pairs[0])
        early, late = plan[0].finish_ns, plan[1].finish_ns
        work = plan[-1].finish_ns - residual
        swap = handoff.assess_swap(
            handoff.Request(a, 0, PERIOD_NS, remaining=REMAINING),
            handoff.Request(b, 0, PERIOD_NS, remaining=REMAINING), str(residual),
            handoff.Plan(early, late, work, str(shape)),
            handoff.Plan(late, early, work, str(shape)))
        row.update(reason=swap.reason, representative=[a, b],
                   timing_exchanges=len(pairs) if swap.slots else 0)
        groups[a, b, shape].append(swap)

    witnesses = []
    for (a, b, shape), swaps in groups.items():
        slots = sorted({s.slots[:2] for s in swaps if s.slots})
        witnesses.append(dict(pair=[a, b], batch_sizes=list(shape),
                              tick_pairs=[list(p) for p in slots],
                              possible_test=handoff.support_level(swaps)))
    maximum = max(durations)
    missing = sorted(set(range(1, min(count, maximum) + 1)) - durations.keys())
    return dict(clients=count, joint_size_profiled=count in durations,
                missing_sizes_within_profile=missing, at_or_above_largest=count >= maximum,
                artificial_cap_stress=count > maximum, witnesses=witnesses, contexts=contexts)


def report(root):
    root = Path(root)
    manifest = (root / "manifest.json").read_bytes()
    trace = (root / "timing.jsonl").read_bytes()
    samples = _warm(json.loads(manifest), trace)
    cut = len(samples[1]) // 2
    # Nearest-rank p95. At fewer than 20 samples this is the observed maximum.
    rank = (95 * cut + 99) // 100
    durations = {s: sorted(v[:cut])[rank - 1] for s, v in samples.items()}
    held = {s: v[cut:] for s, v in samples.items()}
    service = [dict(size=s, fit_n=cut, frozen_p95_ns=durations[s], holdout_n=len(v),
                    holdout_above_budget=sum(t > durations[s] for t in v),
                    holdout_max_ns=max(v)) for s, v in held.items()]
    residuals = sorted({durations[1] * i // 4 for i in range(5)})
    largest = max(durations)
    counts = sorted(set(range(1, largest + 1)) | {largest + 1, 2 * largest})
    return dict(
        scope="Provisional timing diagnostic only. No study gate or task outcomes.",
        sha256={"manifest.json": hashlib.sha256(manifest).hexdigest(),
                "timing.jsonl": hashlib.sha256(trace).hexdigest()},
        period_ns=PERIOD_NS, remaining=REMAINING, largest_profiled_size=largest,
        residual_ns=residuals, service=service,
        scenarios=[_queue(n, durations, residuals, held) for n in counts],
        caveats=[
            "Frozen nearest-rank p95 of first-half warm total_ns per size includes host "
            "transforms, synchronized sampling and decode. It excludes camera, network, "
            "scoring, clock uncertainty, actuator and concurrent simulation costs.",
            "Synthetic simultaneous captures at tick zero. Residual work varies from zero "
            "to one frozen singleton duration in quarters. Natural arrival prevalence is unknown.",
            "Only measured batch sizes compete. Missing sizes can create artificial splits. "
            "At or above the largest measurement, inspect cap sensitivity. Larger batches "
            "are untested, not known to be infeasible.",
            "Exchanges count alternative assignments in the first two batches. Only distinct "
            "slot pairs for the same synthetic pair and shape permit a reversal test. Pooled "
            "ticks do not establish this. Neither service order nor action parity was validated live.",
            "Holdout replays use consecutive disjoint warm rounds per frozen plan, with "
            "shared data across scenarios. Zero blocks means untested. Deadline success "
            "alone permits tick 5, which cannot alter a command before the next capture.",
        ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.run), indent=2, allow_nan=False))
