"""Boundary, peer retention and evidence that a set swap need not fit a given slot."""
from unittest import TestCase
from b2.scarcity import exchange, feasible_sets
from b2.plans import schedule


class ChoiceTests(TestCase):
    def setUp(self):
        self.profile = dict(profile_ns={"1":10,"2":18,"3":25,"4":30},planning_ns=0,return_ns=0)

    def test_expiry_is_not_a_choice(self):
        x = feasible_sets({"a":10,"b":11},0,self.profile)
        self.assertEqual(x,dict(maximum=1,solo=["b"],choices=[["b"]],shortfall=0))

    def test_forced_order(self):
        x = feasible_sets({"a":11,"b":12,"c":21},0,self.profile)
        self.assertEqual(x["maximum"],2)
        self.assertTrue(exchange(x,"a","b",{"c"}))
        self.assertFalse(exchange(x,"c","b",{"a"}))

    def test_no_drop_if_all_fit(self):
        x = feasible_sets({"a":30,"b":30,"c":30},0,self.profile)
        self.assertEqual(x["shortfall"],0)
        self.assertFalse(exchange(x,"a","b",set()))

    def test_extra_peer(self):
        x = dict(choices=[["a","c"], ["b","d"]])
        self.assertFalse(exchange(x,"a","b",set()))
        x["choices"].append(["b","c"])
        self.assertTrue(exchange(x,"a","b",set()))
        self.assertFalse(exchange(x,"a","b",{"d"}))

    def test_split(self):
        q={k:dict(capture=v,enqueued=v) for k,v in zip("abcd",[0,30,31,32])}
        event=dict(pending=q,batches=[list("bcd")],denied=["a"],decision=100)
        plans=schedule(event,self.profile)
        self.assertEqual(plans["split"],[["a"],list("bcd")])
        self.assertEqual(plans["exchange"],[list("acd")])
