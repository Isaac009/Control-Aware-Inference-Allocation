"""Synthetic timing checks. Durations have no relation to measured GPU costs."""

import unittest

from caia.batching import Batch, Request, exchanges, plan_batches


class BatchingTest(unittest.TestCase):
    def test_joint_batch_after_nonpreemptive_work(self):
        calls = [Request("b", 7, 33), Request("a", 7, 33)]
        batches = plan_batches(calls, now_ns=9, gpu_free_ns=20,
                               duration_ns={1: 10, 2: 13}, max_wait_ns=100)
        self.assertEqual(batches, (Batch(tuple(reversed(calls)), 20, 33),))
        self.assertTrue(batches[0].on_time)
        self.assertEqual(list(exchanges(batches)), [])

    def test_wait_cutoffs_and_replanning(self):
        a = Request("a", 10, 42)
        profile = {1: 10, 2: 15}
        def start(now, budget):
            return plan_batches([a], now_ns=now, duration_ns=profile,
                                max_wait_ns=budget)[0].start_ns

        self.assertEqual(start(12, 8), 18)  # Maximum wait measured from enqueue.
        self.assertEqual(start(16, 8), 18)
        self.assertEqual(start(12, 25), 27)  # Slack for the larger batch.
        self.assertEqual(start(29, 25), 29)
        b = Request("b", 16, 50)
        self.assertEqual(plan_batches([b, a], now_ns=16, duration_ns=profile,
                                      max_wait_ns=25), (Batch((a, b), 16, 31),))

    def test_urgent_request_must_run_alone(self):
        a = Request("a", 1, 11)
        b = Request("b", 0, 21)
        batches = plan_batches([b, a], now_ns=1, duration_ns={1: 10, 2: 11},
                               max_wait_ns=50)
        self.assertEqual(batches, (Batch((a,), 1, 11), Batch((b,), 11, 21)))
        self.assertEqual(list(exchanges(batches)), [])

    def test_sparse_profile_and_larger_first_tiebreak(self):
        pending = [Request(str(i), 0, 100) for i in reversed(range(5))]
        batches = plan_batches(pending, now_ns=0, duration_ns={4: 22, 1: 10})
        self.assertEqual([len(b.requests) for b in batches], [4, 1])
        self.assertEqual(batches[1].finish_ns, 32)
        self.assertEqual([r.request_id for b in batches for r in b.requests],
                         ["0", "1", "2", "3", "4"])

    def test_inefficient_large_batch_does_not_force_joint_dispatch(self):
        calls = [Request(str(i), 0, 100) for i in range(4)]
        plan = plan_batches(calls, now_ns=0, duration_ns={1: 10, 2: 12, 3: 20, 4: 35})
        self.assertEqual([b.finish_ns for b in plan], [12, 24])

    def test_only_interchangeable_calls_in_first_two_batches(self):
        a, b, c, d, e = [Request(k, 0, t) for k, t in zip("abcde", [11, 22, 23, 24, 32])]
        plan = plan_batches([a, b, c, d, e], now_ns=0, duration_ns={1: 10, 2: 11})
        self.assertEqual(list(exchanges(plan)), [(b, c), (b, d)])
        self.assertEqual(plan[0].requests, (a, b))
        self.assertEqual(plan[1].requests, (c, d))
        self.assertEqual(plan[2].requests, (e,))

    def test_overload_retains_every_request_and_suppresses_swaps(self):
        calls = [Request(k, 0, 20) for k in "abc"]
        plan = plan_batches(calls, now_ns=0, duration_ns={1: 10})
        self.assertEqual([b.on_time for b in plan], [True, True, False])
        self.assertEqual([b.requests[0] for b in plan], calls)
        self.assertEqual(list(exchanges(plan)), [])

    def test_empty_input(self):
        self.assertEqual(plan_batches([], now_ns=0, duration_ns={1: 5}), ())
        self.assertEqual(list(exchanges(())), [])

    def test_rejects_invalid_and_future_requests(self):
        a = Request("a", 3, 10)
        for calls in ([a, a], [a, Request("b", 4, 10)]):
            with self.assertRaises(ValueError):
                plan_batches(calls, now_ns=3, duration_ns={1: 3})
        for profile in ({}, {2: 3}, {1: 0}, {1: 1.0}, {True: 4}, {1: 5, -2: 1}):
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                plan_batches([a], now_ns=3, duration_ns=profile)
        with self.assertRaises(ValueError):
            plan_batches([a], now_ns=3, duration_ns={1: 3}, max_wait_ns=-1)
        with self.assertRaises(ValueError):
            Request("bad", 3.0, 9)


if __name__ == "__main__":
    unittest.main()
