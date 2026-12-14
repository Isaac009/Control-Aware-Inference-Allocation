"""Eligibility and label-integrity regressions, independent of raw runs."""
from copy import deepcopy
import unittest

from b0.control import TTL
from b0.paired_audit import history
from b0.screen import inspect_queue


class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.row = {"robots":[{"requests":[{"installed":True}]} for _ in range(3)]}
        self.d = {"decision":140_000_000, "pending":{
            str(j):{"capture":0, "enqueued":100+j, "window":2} for j in range(3)}}
        self.costs = {1:100_000_000,2:135_000_000,3:150_000_000}

    def test_earliest_grant_tied_deadlines(self):
        groups, options, count = inspect_queue(self.row,self.d,self.costs,0,0)
        self.assertEqual(groups,[["0"]])
        self.assertEqual(count,2)
        self.assertEqual([o["swap_in"] for o in options],["1","2"])
        self.assertEqual(options[0]["ticks"],[5,5])

    def test_only_valid_prior_buffers(self):
        self.row["robots"][1]["requests"][0]["installed"] = False
        _, options, count = inspect_queue(self.row,self.d,self.costs,0,0)
        self.assertEqual(count,2)
        self.assertEqual([o["swap_in"] for o in options],["2"])
        self.row["robots"][0]["requests"][0]["installed"] = False
        self.assertFalse(inspect_queue(self.row,self.d,self.costs,0,0)[1])

    def test_zero_capacity_and_joint_batch(self):
        for now, expected in [(TTL-self.costs[1],0),(1_000_000,3)]:
            self.d["decision"] = now
            groups, options, count = inspect_queue(self.row,self.d,self.costs,0,0)
            self.assertEqual(sum(map(len,groups)),expected)
            self.assertEqual((options,count),([],0))


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        self.old = [[i]*7 for i in range(10)]
        self.info = dict(w=1,horizon=15,observation="obs")
        self.client = dict(steps=[{"command":a} for a in self.old[:5]])
        self.h = []
        for w in (1,2):
            rows=[]
            for i in range(5):
                tag,action = ("old",self.old[5+i]) if w==1 else (
                    ("fallback",[0]*6+[9]) if i<3 else ("new",self.old[i]))
                rows.append(dict(t=w*5+i+1, command=action,source=tag,state="state",
                                 done=(w==2 and i==4)))
            self.h.append(dict(w=w, key=w, tick=None if w==1 else 3, observation="obs",
                               actions=None if w==1 else self.old, steps=rows))

    def test_fallback_then_recovery(self):
        label,steps = history(self.info,self.client,self.old,None,self.h,None,1)
        self.assertEqual((label,len(steps)),(1,10))

    def test_reject_corruption(self):
        for attr,value in (("command",[0]*7),("source","old"),("t",99),("done",True)):
            h=deepcopy(self.h)
            h[1]["steps"][0][attr]=value
            with self.subTest(attr=attr), self.assertRaises(ValueError):
                history(self.info,self.client,self.old,None,h,None,1)
        with self.assertRaises(ValueError):
            history(self.info,self.client,self.old,None,self.h[:1],None,1)
