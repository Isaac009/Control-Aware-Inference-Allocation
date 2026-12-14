"""Necessary conditions, an attainable exchange and a boundary control."""
import unittest

from caia.stage_a import bound, snapshot


class TimingLimits(unittest.TestCase):
    def test_joint_dominance_requires_strict_advantage(self):
        # A tie cannot be ruled out by the merge argument alone.
        self.assertFalse(bound({1: 80, 2: 160}, 50, 0)["timing_rules_out_all"])
        self.assertTrue(bound({1: 80, 2: 159}, 50, 0)["timing_rules_out_all"])

    def test_strict_latch_and_allowance(self):
        p = {1: 80, 2: 117, 3: 129}
        self.assertTrue(bound(p, 50, 3)["timing_rules_out_all"])
        optimistic = bound(p, 50, 2)
        self.assertFalse(optimistic["timing_rules_out_all"])
        self.assertTrue(optimistic["timing_rules_out_same_size"])

    def test_nonmonotonic_service(self):
        # Do not assume the size-2 latency is smallest among larger batches.
        self.assertFalse(bound({1: 90, 2: 121, 3: 85}, 50, 0)["timing_rules_out_same_size"])

    def test_feasible_change_and_boundary(self):
        row = {"wait_ns": 0}
        def probe(capture):
            pending = {str(i): {"enqueued": t + 2, "capture": t}
                       for i, t in enumerate((250, capture, 422))}
            return snapshot(row, {"decision": 428, "pending": pending},
                            {1: 40, 2: 55, 3: 80}, 50, 1, 2)
        self.assertEqual(probe(337)["supported"], 1)
        self.assertEqual(probe(336)["same_tick"], 1)
        self.assertEqual(probe(326)["buffer_end"], 1)
        self.assertEqual(probe(326)["decisions_with_choice"], 0)
        self.assertEqual(probe(276)["legal_pairs"], 0)
