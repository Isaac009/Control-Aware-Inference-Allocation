import unittest
from collections import Counter
from b1.screen import prefix, annotate, inspect
from b1.contact import classify


class MeasurementTests(unittest.TestCase):
    def test_only_finger_to_target(self):
        geom = dict(left=[1,2], right=[3,4], target=[8,9])
        self.assertEqual(classify(geom,[[4,9],[8,2]]),3)
        self.assertEqual(classify(geom,[[4,7],[5,8]]),0)
        self.assertEqual(classify(geom,[[8,1],[2,7]]),1)

    def test_censor_late_frame_and_keep_every_change(self):
        old = [[0]*6+[s] for s in [-1]*5+[1,-1,-1,1,1]]
        steps = [dict(mask=m,end=t,command=old[0]) for t,m in enumerate([0,1,1,2,0],1)]
        row=dict(initial=[old],robots=[dict(steps=steps,requests=[dict(capture=4)])])
        info=prefix(row,0,1)
        self.assertEqual(info["stale_steps"],1)
        self.assertEqual(info["masks"],[1,1,2])
        self.assertTrue(info["contact"])
        self.assertFalse(info["bilateral"])
        self.assertEqual([d["offset"] for d in info["transitions"]],[0,1,3])
        self.assertEqual(annotate(info,3)["kind"],"both")
        self.assertEqual(annotate(info,4)["kind"],"contact")
        row["robots"][0]["requests"][0]["capture"]=5
        current=prefix(row,0,1)
        self.assertEqual(annotate(current,3)["kind"],"reachable")
        self.assertIsNone(annotate(current,5)["kind"])

    def test_same_queue_different_recipients(self):
        cfg={"profile_ns":{"1":100_000_000,"2":150_000_000},"planning_ns":0,"return_ns":0}
        q={str(i):dict(capture=0,window=1,enqueued=i+1) for i in range(2)}
        d=dict(pending=q,decision=120_000_000)
        flags={(i,1):dict(buffer=True,contact=i==1,bilateral=False,transitions=[]) for i in range(2)}
        choices=inspect({},d,flags,cfg,Counter())
        self.assertEqual([x["cue"] for x in choices],["B"])
        self.assertEqual(choices[0]["ticks"],[5,5])
        flags[0,1]["contact"]=True
        self.assertIsNone(inspect({},d,flags,cfg,Counter())[0]["cue"])
        flags[1,1]["contact"]=False
        self.assertEqual(inspect({},d,flags,cfg,Counter())[0]["cue"],"A")
        flags[1,1]["buffer"]=False
        stats=Counter()
        self.assertIsNone(inspect({},d,flags,cfg,stats)[0]["cue"])
        self.assertEqual(stats["no_buffer_pairs"],1)
        self.assertEqual(stats["eligible_decisions"],0)
