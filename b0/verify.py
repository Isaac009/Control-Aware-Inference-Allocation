"""Independent offline B0 oracle for a visible, compatible request set.

All requests are available at decision_ns. Planning is paid once. Each batch
occupies one server for its profiled duration, then a nonblocking return tail
must finish *strictly before* each served client's absolute deadline. No new
arrivals or waiting benefit a plan under this model. The oracle can omit any
request. It never imports the scheduler it is intended to check.
"""

from __future__ import annotations

from typing import Hashable, Iterable, Mapping, TypeVar


Client = TypeVar("Client", bound=Hashable)


def optimum(deadlines: Mapping[Client, int], decision_ns: int, duration_ns: Mapping[int, int],
            tail_ns: int = 0, planning_ns: int = 0) -> tuple[int, int]:
    """Return maximum admitted count and minimum total service ns at that count.

    Enumerate every served subset and every possible last batch in that subset.
    The earliest feasible finish of an exact prefix subset dominates its later
    finishes, since the next batch has no release constraint. This covers all
    batch partitions and orders without imposing an EDF or tie-breaking rule.
    Runtime is O(3**n), memory O(2**n). Use only for small snapshots.
    """
    n = len(deadlines)
    if n > 8:
        raise ValueError("Offline oracle supports at most eight requests")
    if any(type(t) is not int for t in (decision_ns, tail_ns, planning_ns, *deadlines.values())):
        raise ValueError("Clocks, deadlines and overheads must be integer nanoseconds")
    if min(tail_ns, planning_ns) < 0:
        raise ValueError("Return and planning overheads must be nonnegative")
    if (any(type(k) is not int or k <= 0 or type(v) is not int or v <= 0
            for k, v in duration_ns.items())
            or any(k not in duration_ns for k in range(1, n + 1))):
        raise ValueError("Need positive integer durations for every possible batch size")

    # Every request is assigned one bit. The strict budget for each possible
    # final batch is determined by its earliest individual deadline.
    budget = [d - decision_ns - planning_ns - tail_ns for d in deadlines.values()]
    limits = [0] * (1 << n)
    earliest = {0: 0}
    best = (0, 0)
    for mask in range(1, 1 << n):
        limits[mask] = min(b for i, b in enumerate(budget) if mask & (1 << i))
        last = mask
        while last:
            prior = earliest.get(mask ^ last)
            if prior is not None:
                finish = prior + duration_ns[last.bit_count()]
                if finish < limits[last] and (mask not in earliest or finish < earliest[mask]):
                    earliest[mask] = finish
            last = (last - 1) & mask
        if mask in earliest:
            best = min(best, (-mask.bit_count(), earliest[mask]))
    return -best[0], best[1]


def substitutions(batches: Iterable[Iterable[Client]], deadlines: Mapping[Client, int],
                  decision_ns: int, duration_ns: Mapping[int, int], tail_ns: int = 0,
                  planning_ns: int = 0) -> set[tuple[Client, Client]]:
    """Validate an optimal plan and return (served, denied) substitutions.

    Replace exactly one member in place. Everyone else's dispatch and finish
    stay fixed because the service model depends only on batch size. These
    alternatives are individually feasible, not necessarily jointly feasible.
    """
    target = optimum(deadlines, decision_ns, duration_ns, tail_ns, planning_ns)
    ready = {}
    service = 0
    for batch in batches:
        members = tuple(batch)
        if not members or len(members) > len(deadlines):
            raise ValueError("Invalid batch size")
        service += duration_ns[len(members)]
        at = decision_ns + planning_ns + service + tail_ns
        for member in members:
            if member not in deadlines or member in ready:
                raise ValueError("Unknown or repeated client in plan")
            if at >= deadlines[member]:
                raise ValueError("Served request misses its deadline")
            ready[member] = at
    if (len(ready), service) != target:
        raise ValueError("Plan does not maximize admissions and then minimize service")
    denied = set(deadlines).difference(ready)
    return {(a, b) for a, at in ready.items() for b in denied if at < deadlines[b]}
