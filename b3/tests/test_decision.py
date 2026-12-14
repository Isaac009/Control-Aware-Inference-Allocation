from copy import deepcopy
from unittest import TestCase

from b0.control import TTL
from b3.decision import aggregate, decide, effect, paired, timings


def grid():
    g = {k:dict(issued=1000,loss=25,consecutive=2,late=0,successes=9,reserved_ns=300)
         for k in ("fixed","calendar","proactive")}
    g["proactive"].update(loss=20,late=10,successes=10)
    keys = ["all","repeat_1","repeat_2"] + [f"{p}_{b}" for b in range(9,13)
                                             for p in ("block","omit")]
    return {k:deepcopy(g) for k in keys}


def toy(base, end):
    reqs = [dict(robot=0,window=w,capture=base+TTL*w,
                 actions=[1] if w!=2 else None,ready=base+TTL*(w+1)-(w!=3))
            for w in (1,2,3)]
    return dict(base=base,reservation_end=base+4*TTL,finished_ns=base+4*TTL+1,
                robots=[dict(requests=reqs,steps=[dict(end=base+end)])],
                initial_service=dict(total_ns=100),ledger=[])


class Decision(TestCase):
    def test_inclusive_boundaries(self):
        g = grid()
        self.assertTrue(decide(g,"calendar")["task"])
        g["all"]["proactive"]["loss"] = 21
        self.assertFalse(decide(g,"fixed")["timing"])
        g = grid()
        for name,count in (("late",11),("consecutive",3),("successes",8)):
            h = deepcopy(g)
            h["all"]["proactive"][name] = count
            self.assertFalse(decide(h,"fixed")["timing"])

    def test_sensitivity(self):
        g = grid()
        g["block_9"]["fixed"]["loss"] = 19
        self.assertTrue(decide(g,"fixed")["timing"])
        g["block_10"]["fixed"]["loss"] = 20
        self.assertFalse(decide(g,"fixed")["timing"])
        for s in ("repeat_2","omit_12"):
            g = grid()
            g[s]["calendar"]["successes"] = 10
            self.assertTrue(decide(g,"calendar")["timing"])
            self.assertFalse(decide(g,"calendar")["task"])
            g[s]["calendar"]["loss"] = 20
            self.assertFalse(decide(g,"calendar")["timing"])
        g["all"]["fixed"]["reserved_ns"] += 1
        with self.assertRaises(ValueError):
            effect(g["all"],"fixed")

    def test_relative_joint_windows(self):
        a,b,c = toy(1,3*TTL),toy(30000,4*TTL),toy(300000,4*TTL)
        stats=paired(dict(fixed=a,calendar=b,proactive=c))
        for r in stats.values():
            self.assertEqual(dict(r),dict(common_issued=3,common_loss=2,full_issued=2,full_loss=1))
        a["robots"][0]["steps"][0]["end"] -= 1
        stats=paired(dict(fixed=a,calendar=b,proactive=c))
        self.assertEqual(stats["proactive"]["full_loss"],0)
        self.assertEqual(stats["proactive"]["full_issued"],1)

    def test_reservation(self):
        a = toy(9999,3*TTL)
        t = timings(a)
        self.assertEqual(t["spill_ns"],1)
        self.assertEqual(t["last_receipt_ns"],4*TTL)
        rows=[dict(stats=dict(issued=20,loss=0,successes=1,consecutive=0,reserved_ns=4*TTL,**t)),
              dict(stats=dict(issued=80,loss=4,successes=0,consecutive=1,reserved_ns=4*TTL,**t))]
        s=aggregate(rows)
        self.assertEqual(s["loss_pct"],4)
        self.assertEqual(s["per_hour"],1800)
        self.assertLess(s["with_spill_and_initial"],s["with_spill"])
        self.assertLess(s["with_spill"],s["per_hour"])
