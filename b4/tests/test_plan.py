import json
from pathlib import Path
from unittest import TestCase

from b0.control import TTL
from b0.plan import plan
from b0.verify import substitutions
from b3.plan import dispatch as original
from b4.measure import annotate, order_checks, THRESHOLD
from b4.plan import MODES, admit, dispatch, LAG, schedule

BUDGET=json.loads(Path("paper2/b2/profiles.json").read_bytes())["profiles"]["updated"]
COST={int(k):v for k,v in BUDGET["profile_ns"].items()}
P,R=BUDGET["planning_ns"],BUDGET["return_ns"]


def requests(offsets):
    return {str(i):dict(robot=i,capture=t+TTL,enqueued=t+TTL+1_000_000)
            for i,t in enumerate(offsets)}


class Priority(TestCase):
    def test_choice(self):
        q=requests([0]*3)
        args=q,TTL+120_000_000,COST,P,R
        self.assertEqual(admit(*args,"guarded",[0,0,2,0,0,0]),[["0","2"]])
        self.assertEqual(admit(*args,"guarded",[1,1,1,0,0,0]),[["0","1"]])
        for m in MODES[:3]:
            self.assertEqual(admit(*args,m,[0,0,2,0,0,0]),[["0","1"]])

    def test_guarded_feasible(self):
        for offsets in ([0,0,0,50_000_000,50_000_000,50_000_000],
                        [i*TTL//6 for i in range(6)]):
            for n in range(1,7):
                q=requests(offsets[:n])
                deadlines={k:h["capture"]+TTL for k,h in q.items()}
                for t in range(max(h["enqueued"] for h in q.values()),2*TTL,20_000_000):
                    standard=plan(q,t,COST,P,R)
                    for streak in ([0]*6,[0,1,0,2,0,4],[2,1,0,1,0,2]):
                        g=admit(q,t,COST,P,R,"guarded",streak)
                        self.assertEqual(list(map(len,g)),list(map(len,standard)))
                        substitutions(g,deadlines,t,COST,R,P)
                        if not any(streak):
                            self.assertEqual(g,standard)

    def test_single_is_first_only(self):
        offsets=[i*TTL//6 for i in range(6)]
        q=requests([0])
        args=q,TTL+1_000_000,COST,P,R
        rest=offsets,0,[1,0,0,0,0,0],set(),48
        # At most two more future releases can join a single all-fit batch.
        self.assertEqual(dispatch(*args,"single",*rest),TTL+offsets[2]+LAG)
        self.assertLess(dispatch(*args,"proactive",*rest),dispatch(*args,"single",*rest))
        for m in ("proactive","guarded"):
            self.assertEqual(dispatch(*args,m,*rest),original(*args,"proactive",*rest))
        alone=offsets,0,[1,0,0,0,0,0],set(range(1,6)),48
        self.assertEqual(dispatch(*args,"single",*alone),dispatch(*args,"fixed",*alone))
        with self.assertRaises(ValueError):
            dispatch(*args,"unobserved",*rest)

    def test_balanced(self):
        order_checks()
        self.assertEqual(len({(b,p) for r in range(1,5) for b,p,_ in schedule(r)}),12)

    def test_preprobe(self):
        cells={i:dict(pre_ns=THRESHOLD-(i%2),pooled_ns=THRESHOLD,
                    repeat=i//6+1,block=i%6+13,phase="spread") for i in range(24)}
        support=annotate(cells)
        self.assertEqual(support["fast"]["cells"],12)
        self.assertEqual(support["slow20"]["cells"],24)
        self.assertEqual(cells[0]["speed"],"slow")
        self.assertEqual(cells[0]["half"],"upper12")
        self.assertEqual(cells[1]["rank"],1)
