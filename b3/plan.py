"""Causal two-batch lookahead for a periodic fleet. All times in ns."""
from b0.control import TTL
from b0.plan import wait_until

LAG = 15_000_000
MODES = ("fixed", "calendar", "proactive")


def forecast(q, now, offsets, base, latest, closed, windows):
    """At most one as-yet unseen release per non-pending client."""
    limit = min(x["capture"] for x in q.values()) + TTL
    visible = {x["robot"] for x in q.values()}
    future = []
    for i, phase in enumerate(offsets):
        if i in visible or i in closed:
            continue
        origin = base + phase
        k = max(latest[i]+1, (now-origin-LAG)//TTL+1)
        t = origin + k*TTL
        if k <= windows and t+LAG < limit:
            future.append(t)
    return sorted(future)


def choose(m, now, deadline, costs, overhead, future):
    """Return departure target for all pending jobs. No advance grants.

    The first batch must fit all live requests. For any fixed last release
    and size, the latest contiguous suffix has the easiest deadlines in
    batch two. Enumerate all such suffixes including an empty batch.
    """
    best = None
    target = now
    n = len(future)
    for j in range(n+1):
        depart = future[j-1]+LAG if j else now
        first = depart + costs[m+j] + overhead
        if first >= deadline:
            continue
        slack = deadline-first
        for stop in range(j, n+1):
            # Never execute this tail until its inputs are actually visible.
            for size in range(stop-j+1):
                work = costs[m+j]
                margin = slack
                if size:
                    ready = max(first, future[stop-1]+LAG) + costs[size] + overhead
                    room = future[stop-size] + TTL - ready
                    if room <= 0:
                        break
                    work += costs[size]
                    margin = min(slack, room)
                score = (-j-size, work, -margin, depart)
                if best is None or score < best:
                    best, target = score, depart
    return target


def dispatch(q, now, costs, planning, tail, mode, offsets, base, latest, closed, windows):
    if mode not in MODES:
        raise ValueError("unknown wait policy")
    fixed = wait_until(q, now, costs, planning, tail, mode, offsets, base)
    if mode != "proactive" or len(q) == len(offsets):
        return fixed
    future = forecast(q, now, offsets, base, latest, closed, windows)
    if not future:
        return fixed
    deadline = min(x["capture"] for x in q.values()) + TTL
    return max(fixed, choose(len(q), now, deadline, costs, planning+tail, future))


def schedule(repeat):
    cells = []
    for block in range(9, 13):
        for p, phase in enumerate(("spread", "groups")):
            k = (block-9+p) % len(MODES)
            cells.append((block, phase, MODES[k:]+MODES[:k]))
    if repeat == 1:
        return cells
    if repeat == 2:
        return [(b, p, arms[::-1]) for b, p, arms in reversed(cells)]
    raise ValueError("repeat must be 1 or 2")
