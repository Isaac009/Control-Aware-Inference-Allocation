"""Maximum-cardinality admission, minimum service, then EDF. No future state."""
from functools import lru_cache
from b0.control import TTL


@lru_cache(None)
def shapes(n):
    if n == 0:
        return ((),)
    return tuple((k,)+suffix for k in range(n,0,-1) for suffix in shapes(n-k))


def plan(q, now, costs, planning, tail):
    """Greedily take earliest feasible deadlines for each fixed batch slot.

    All have arrived. An omitted earlier-deadline job cannot fit a later slot.
    Compare all compositions before rejecting any request.
    """
    order = sorted(q, key=lambda k: (q[k]["capture"], q[k]["enqueued"], k))
    deadlines = [q[k]["capture"]+TTL for k in order]
    n = len(order)
    if n > 6:
        raise ValueError("too many clients")
    for count in range(n, 0, -1):
        best = None
        selected = None
        for sizes in shapes(count):
            work = sum(costs[s] for s in sizes)
            if best and work > best[0]:
                continue
            pos = 0
            groups = []
            ids = []
            ready = now + planning + tail
            for size in sizes:
                ready += costs[size]
                while pos < n and deadlines[pos] <= ready:
                    pos += 1
                if pos + size > n:
                    break
                groups.append(order[pos:pos+size])
                ids.extend(range(pos,pos+size))
                pos += size
            else:
                key = (work, ids, sizes)
                if best is None or key < best:
                    best = key
                    selected = groups
        if selected:
            return selected
    return []


def wait_until(q, now, costs, planning, tail, mode, offsets, base):
    """Maximum 5 ms coalescing, optionally extend for known periodic releases.

    Never consult future observations, execution results or arrival jitter.
    """
    m, n = len(q), len(offsets)
    if m >= n:
        return now
    first = min(v["capture"] for v in q.values())
    cutoff = first + TTL - planning - tail - 1
    oldest = min(v["enqueued"] for v in q.values())
    until = min(oldest + 5_000_000, cutoff - costs[m+1])
    if mode == "calendar":
        visible = {v["robot"] for v in q.values()}
        releases = []
        for i, phase in enumerate(offsets):
            if i in visible:
                continue
            origin = base + phase
            k = max(1, (now-origin-15_000_000)//TTL + 1)
            t = origin + k*TTL
            if t <= first + 50_000_000:
                releases.append(t)
        for k, release in enumerate(sorted(releases), 1):
            # Allow 15 ms from scheduled capture to enqueue, close to Stage A p95.
            if release + 15_000_000 + costs[m+k] <= cutoff:
                until = max(until, release + 15_000_000)
    return max(now, until)
