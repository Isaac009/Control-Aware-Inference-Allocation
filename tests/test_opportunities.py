"""Deterministic synthetic warm timing fixtures for the provisional report."""

import json
from pathlib import Path
import tempfile
import unittest

from caia.opportunities import report


def write_run(root, times):
    sizes = sorted(times)
    repeats = len(times[1])
    manifest = dict(sizes=sizes, repeats=repeats, clock="monotonic_ns")
    (root / "manifest.json").write_text(json.dumps(manifest))
    rows = [dict(phase="compile", size=1, total_ns=10**10)]
    t = 10**11
    for i in range(repeats):
        for s in sizes if i % 2 == 0 else sizes[::-1]:
            duration = times[s][i] * 1_000_000
            rows.append(dict(phase="warm", size=s, start_ns=t, finish_ns=t + duration,
                             total_ns=duration))
            t += duration + 1
    (root / "timing.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))


class OpportunityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def summarize(self, times):
        write_run(self.root, times)
        return report(self.root)

    def test_joint_batch_and_sparse_unmeasured_cases(self):
        result = self.summarize({1: [52]*8, 2: [74]*8, 4: [95]*8})
        by_n = {row["clients"]: row for row in result["scenarios"]}
        self.assertTrue(all(c["reason"] == "single_batch" for c in by_n[2]["contexts"]))
        self.assertFalse(by_n[2]["witnesses"])
        three = by_n[3]
        self.assertFalse(three["joint_size_profiled"])
        self.assertEqual(three["missing_sizes_within_profile"], [3])
        self.assertEqual(three["witnesses"], [dict(pair=["r000000", "r000002"],
                         batch_sizes=[2, 1], tick_pairs=[[2, 3], [3, 4]],
                         possible_test="reversal")])
        self.assertEqual(three["contexts"][0]["timing_exchanges"], 2)
        self.assertEqual(three["contexts"][0]["holdout"]["exact_tick_vector"], 2)
        self.assertTrue(by_n[4]["at_or_above_largest"])
        self.assertFalse(by_n[4]["artificial_cap_stress"])
        self.assertTrue(by_n[5]["artificial_cap_stress"])

    def test_holdout_never_changes_eligibility(self):
        result = self.summarize({1: [50, 52, 52, 52, 300, 300, 300, 300]})
        singleton = result["service"][0]
        self.assertEqual(singleton["frozen_p95_ns"], 52_000_000)
        self.assertEqual(singleton["holdout_above_budget"], 4)
        ctx = result["scenarios"][1]["contexts"][0]
        self.assertEqual(ctx["reason"], "supported")
        self.assertEqual(ctx["holdout"], dict(blocks=2, exact_tick_vector=0,
                         all_on_time=0, first_two_distinct_usable_and_all_on_time=0))

    def test_boundary_and_deadline(self):
        cases = [(10, "same_tick"), (50, "supported"), (100, "buffer_end"),
                 (125, "overload")]
        for duration, reason in cases:
            with self.subTest(ms=duration):
                two = self.summarize({1: [duration]*4})["scenarios"][1]
                ctx = two["contexts"][0]
                self.assertEqual(ctx["reason"], reason)
                self.assertEqual(ctx["timing_exchanges"], int(reason == "supported"))
                if duration == 50:
                    self.assertEqual(ctx["ticks"], [2, 3])
                if duration == 100:
                    self.assertTrue(ctx["all_on_time"])

    def test_repeated_identical_slots_support_one_context(self):
        two = self.summarize({1: [34]*4})["scenarios"][1]
        self.assertEqual(two["witnesses"][0]["tick_pairs"], [[1, 2], [2, 3]])
        # Only the first residual gets a usable pair at 90 ms per service.
        two = self.summarize({1: [90]*4})["scenarios"][1]
        self.assertEqual(two["witnesses"][0]["possible_test"], "scalar")

    def test_nearest_rank_p95(self):
        samples = list(range(1, 21)) + [21]*20
        self.assertEqual(self.summarize({1: samples})["service"][0]["frozen_p95_ns"],
                         19_000_000)

    def test_incomplete_and_corrupted_traces_fail(self):
        path = self.root / "timing.jsonl"
        for corruption in ("partial", "reordered", "duration"):
            write_run(self.root, {1: [5]*4, 2: [8]*4})
            rows = list(map(json.loads, path.read_text().splitlines()))
            if corruption == "partial":
                rows.pop()
            elif corruption == "reordered":
                rows[1], rows[2] = rows[2], rows[1]
            else:
                rows[1]["total_ns"] += 1
            path.write_text("\n".join(map(json.dumps, rows)))
            with self.subTest(corruption=corruption), self.assertRaises(ValueError):
                report(self.root)


if __name__ == "__main__":
    unittest.main()
