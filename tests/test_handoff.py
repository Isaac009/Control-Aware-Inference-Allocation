"""Synthetic clocks only. No experiment or outcome data required."""

import unittest
from dataclasses import replace

from caia.handoff import (
    Plan, Request, assess_swap, handoff_tick, support_level, tick_bounds,
)


MS = 1_000_000
A = Request("state-A", 0)
B = Request("state-B", 0)
AB = Plan(80 * MS, 130 * MS, 130 * MS, "1+1")
BA = Plan(130 * MS, 80 * MS, 130 * MS, "1+1")


def case(load="light", delay=0, a=A, b=B, origin=0):
    def shift(plan):
        return replace(plan, a_ready_ns=origin + delay + plan.a_ready_ns,
                       b_ready_ns=origin + delay + plan.b_ready_ns)

    return assess_swap(replace(a, capture_ns=a.capture_ns + origin),
                       replace(b, capture_ns=b.capture_ns + origin), load,
                       shift(AB), shift(BA), decision_ns=origin)


class HandoffTests(unittest.TestCase):
    def test_strict_latches_at_large_absolute_ns(self):
        start = 1_797_000_000_000_000_000
        for offset, expected in ((-1, 0), (0, 1), (50 * MS - 1, 1),
                                 (50 * MS, 2), (250 * MS, 6)):
            self.assertEqual(handoff_tick(start, start + offset), expected)

    def test_uncertainty_inclusive_and_commitment(self):
        self.assertEqual(tick_bounds(0, 99, 50, uncertainty_ns=1), (2, 3))
        self.assertEqual(tick_bounds(0, 99, 50, 3, 1), (3, 3))
        self.assertEqual(tick_bounds(0, 98, 50, uncertainty_ns=1), (2, 2))

    def test_invalid_clock_parameters(self):
        for kwargs in ({"period_ns": 0}, {"committed": -1}, {"period_ns": 1.0},
                       {"uncertainty_ns": -1}, {"committed": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                tick_bounds(0, 1, **kwargs)

    def test_async_order_preserves_per_robot_clock(self):
        b = replace(B, capture_ns=-25 * MS)
        self.assertEqual(case(b=b).slots, (2, 3, 3, 4))
        self.assertEqual(case(b=replace(B, period_ns=40 * MS)).slots, (2, 3, 3, 4))

    def test_same_tick_and_commitment(self):
        self.assertEqual(case(a=replace(A, committed=3)).reason, "same_tick")
        self.assertEqual(case(b=replace(B, period_ns=75 * MS)).reason, "same_tick")

    def test_end_of_buffer_distinct_from_starvation(self):
        self.assertEqual(case(delay=50 * MS).slots, (3, 4, 3, 4))
        self.assertEqual(case(delay=70 * MS).reason, "buffer_end")
        self.assertEqual(case(delay=120 * MS).reason, "expired")

    def test_ambiguous_is_unusable_but_auditable(self):
        swap = case(a=replace(A, uncertainty_ns=20 * MS))
        self.assertEqual(swap.reason, "ambiguous")
        self.assertIsNone(swap.slots)
        self.assertEqual(swap.bounds, ((2, 3), (3, 4), (2, 2), (3, 3)))

    def test_feasibility_rejections(self):
        for ba, reason in ((None, "missing"), (replace(BA, shape=""), "missing"),
                           (replace(BA, a_ready_ns=None), "missing"),
                           (replace(BA, work_ns=None), "missing"),
                           (replace(BA, shape="2+1"), "shape_mismatch"),
                           (replace(BA, work_ns=131 * MS), "work_mismatch"),
                           (replace(BA, b_ready_ns=-1), "before_decision"),
                           (replace(BA, a_ready_ns=20 * MS), "inverted")):
            with self.subTest(ba=ba):
                result = assess_swap(A, B, "light", AB, ba)
                self.assertEqual(result.reason, reason)
                self.assertIsNone(result.slots)
        self.assertEqual(case(b=replace(B, capture_ns=1)).reason, "not_captured")
        with self.assertRaises(ValueError):
            case(b=A)
        within = assess_swap(A, B, "light", AB, replace(BA, work_ns=131 * MS),
                             work_tolerance_ns=MS)
        self.assertEqual(within.slots, (2, 3, 2, 3))

    def test_load_support_needs_one_pair_and_two_slot_choices(self):
        first = case()
        self.assertEqual(support_level([]), "none")
        self.assertEqual(support_level([case(delay=200 * MS)]), "none")
        self.assertEqual(support_level([first, first, case("heavy")]), "scalar")
        for a in (Request("another-state", 0), replace(A, capture_ns=-MS)):
            second = case("heavy", 50 * MS, a=a)
            self.assertEqual(support_level([first, second]), "scalar")
        second = case("heavy", 50 * MS, origin=10 ** 18)
        self.assertEqual(support_level([first, second]), "reversal")

    def test_conflicting_reports_for_one_workload_do_not_create_support(self):
        records = [case(), case(delay=50 * MS)]
        self.assertEqual(support_level(records), "none")
        self.assertEqual(support_level(records + [case()]), "none")

    def test_reversed_client_labels_are_matched(self):
        b = replace(B, capture_ns=-25 * MS, remaining=6)
        first = case(b=b)
        same = case("new", a=b, b=A)
        self.assertEqual(support_level([first, same]), "scalar")
        other = case("new", 50 * MS, a=b, b=A)
        self.assertEqual(support_level([first, other]), "reversal")


if __name__ == "__main__":
    unittest.main()
