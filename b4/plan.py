"""Seeded crossover and B4 dispatch rules. Times are integer nanoseconds."""
from itertools import combinations
import random

from b0.control import TTL
from b0.plan import plan
from b3.plan import dispatch as original, forecast, LAG

MODES = ("fixed", "single", "proactive", "guarded")
PHASES = ("spread","groups")
SEED = 2026121404


def design():
    # Each unordered pair of processes shares one block. A Williams row and
    # its reverse give complementary order for each block and phase.
    rng = random.Random(SEED)
    blocks = list(range(13,19))
    rng.shuffle(blocks)
    orders = {r:[] for r in range(1,5)}
    ids = list(MODES)
    rng.shuffle(ids)
    while True:
        for cells in orders.values():
            cells.clear()
        for index,(r,s) in enumerate(combinations(orders,2)):
            b = blocks[index]
            for j,phase in enumerate(PHASES):
                k = (index+j)%2 + 2*rng.randrange(2)
                row = tuple(ids[(i+k)%4] for i in (0,1,3,2))
                orders[r].append((b,phase,row))
                orders[s].append((b,phase,row[::-1]))
        if all(len(set(a[0] for b,p,a in cells))==4 for cells in orders.values()):
            break
    for r,cells in orders.items():
        order = sorted({b for b,_,_ in cells})
        rng.shuffle(order)
        rng.shuffle(cells)
        cells.sort(key=lambda x:order.index(x[0]))
    return orders


def schedule(repeat):
    return design()[repeat]


def dispatch(q,now,costs,planning,tail,mode,offsets,base,latest,closed,windows):
    if mode not in MODES:
        raise ValueError("unknown arm")
    ref = "proactive" if mode=="guarded" else "fixed" if mode=="single" else mode
    until = original(q,now,costs,planning,tail,ref,offsets,base,latest,closed,windows)
    if mode!="single" or len(q)==len(offsets):
        return until
    # Same B3 first-batch choices, score with the second batch empty.
    deadline = min(v["capture"] for v in q.values())+TTL
    future = forecast(q,now,offsets,base,latest,closed,windows)
    for j,t in enumerate(future,1):
        if t+LAG+costs[len(q)+j]+planning+tail < deadline:
            until = max(until,t+LAG)
    return until


def admit(q,now,costs,planning,tail,mode,streak):
    """Keep the ordinary plan's launch slots. Only the recipients may change."""
    if mode not in MODES:
        raise ValueError("unknown arm")
    batches = plan(q,now,costs,planning,tail)
    count = sum(map(len,batches))
    if (mode!="guarded" or not count or count==len(q)
            or not any(streak[int(k)] for k in q)):
        return batches
    ordered = sorted(q,key=lambda k:(q[k]["capture"],q[k]["enqueued"],k))
    # Candidate subsets occur in lexicographic EDF order. Retain the first
    # maximum-score feasible one. A later batch remains provisional.
    ready = now+planning+tail
    slots = []
    for batch in batches:
        ready += costs[len(batch)]
        slots += [ready]*len(batch)
    best,answer = -1,None
    for subset in combinations(ordered,count):
        if any(t>=q[k]["capture"]+TTL for k,t in zip(subset,slots)):
            continue
        score = sum(streak[int(k)] for k in subset)
        if score>best:
            best,answer = score,subset
    if answer is None:
        raise ValueError("lost original feasible plan")
    result = []
    pos = 0
    for batch in batches:
        result.append(list(answer[pos:pos+len(batch)]))
        pos += len(batch)
    return result
