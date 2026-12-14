from itertools import combinations
import json
from pathlib import Path
from unittest import TestCase

from b0.control import TTL
from b0.plan import wait_until
from b3.plan import MODES, LAG, dispatch, choose, forecast, schedule

CFG = json.loads(Path("paper2/b2/profiles.json").read_text())["profiles"]["updated"]
COST = {int(k):v for k,v in CFG["profile_ns"].items()}
FIX = CFG["planning_ns"]+CFG["return_ns"]
SPREAD = [i*TTL//6 for i in range(6)]
GROUPS = [0]*3+[50_000_000]*3


def reference(m, now, deadline, future):
    # Check the suffix shortcut against all second-batch subsets.
    choices = []
    for j in range(len(future)+1):
        depart = now if not j else future[j-1]+LAG
        end = depart+COST[m+j]+FIX
        if end >= deadline:
            continue
        for k in range(len(future)-j+1):
            for batch in combinations(future[j:], k):
                margin = deadline-end
                if batch:
                    done = max(end, max(batch)+LAG)+COST[k]+FIX
                    margin = min(margin, min(batch)+TTL-done)
                if margin > 0:
                    choices.append((-j-k, COST[m+j]+COST.get(k,0), -margin, depart))
    return min(choices)[-1] if choices else now


class Plan(TestCase):
    def test_all_subsets(self):
        for phases in [SPREAD, GROUPS]:
            for n in range(1,6):
                for now in range(0,TTL,2_500_000):
                    future = [t for t in phases[n:] if t+LAG>now]
                    self.assertEqual(choose(n,now,TTL,COST,FIX,future),
                                     reference(n,now,TTL,future))

    def test_strict_expiry(self):
        edge = TTL-LAG-COST[2]-FIX
        self.assertEqual(choose(1,0,TTL,COST,FIX,[edge]),0)
        self.assertEqual(choose(1,0,TTL,COST,FIX,[edge-1]),edge+LAG-1)

    def test_causality(self):
        q={"0":dict(robot=0,capture=TTL)}
        # A past estimate, a visible request, an already observed window,
        # and a drain can never create duplicate future demand.
        self.assertEqual(forecast(q,TTL+LAG, GROUPS,0,[1,0,0,0,1,0],{5},48),
                         [TTL+50_000_000])
        self.assertEqual(forecast(q,TTL+LAG, GROUPS,0,[1]*6,set(),1),[])

    def test_wait_rules(self):
        q={"0":dict(robot=0,capture=TTL,enqueued=TTL+4_000_000)}
        args=q, TTL+4_000_000, COST, FIX, 0
        def call(mode, offsets):
            return dispatch(*args,mode,offsets,0,[1]+[0]*5,set(),48)
        for mode in MODES[:2]:
            self.assertEqual(call(mode,SPREAD),wait_until(*args,mode,SPREAD,0))
        self.assertGreater(call("proactive",SPREAD),call("fixed",SPREAD))
        self.assertLess(call("proactive",GROUPS),call("calendar",GROUPS))
        self.assertEqual(call("proactive",[0,75_000_000]),TTL+90_000_000)
        self.assertEqual(call("calendar",[0,75_000_000]),TTL+9_000_000)
        with self.assertRaises(ValueError):
            call("oracle",SPREAD)

    def test_mirror(self):
        def cells(r):
            return [(b,p,m) for b,p,modes in schedule(r) for m in modes]
        self.assertEqual(len(set(cells(1))),24)
        self.assertEqual(cells(1), cells(2)[::-1])
        with self.assertRaises(ValueError):
            schedule(3)
