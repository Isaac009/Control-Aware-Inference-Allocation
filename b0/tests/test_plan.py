"""Compare the online scheduler to the subset oracle and check control timing."""

from random import Random
import unittest

from b0.control import PERIOD, TTL, WINDOW, accept, select
from b0.plan import plan, wait_until
from b0.verify import optimum


MS = 1_000_000
BASE = 10**16  # Preserve one-nanosecond boundaries beyond exact float precision.


def request(i, capture, lag=0):
    return dict(robot=i, capture=capture, enqueued=capture + lag)


class PlannerTests(unittest.TestCase):
    def test_against_oracle(self):
        rng = Random(5151)
        for n in range(7):
            for trial in range(80):
                with self.subTest(n=n, trial=trial):
                    costs = {i: rng.randrange(1, 260) * MS for i in range(1, n+1)}
                    planning, tail = rng.randrange(4) * MS, rng.randrange(8) * MS
                    q = {}
                    for i in range(n):
                        age = rng.randrange(290) * MS
                        q[str(i)] = request(i, BASE-age, rng.randrange(age+1))
                    deadlines = {k: r["capture"] + TTL for k, r in q.items()}
                    groups = plan(q, BASE, costs, planning, tail)
                    seen, work = set(), 0
                    for group in groups:
                        self.assertTrue(group)
                        work += costs[len(group)]
                        for k in group:
                            self.assertNotIn(k, seen)
                            self.assertLess(BASE + planning + work + tail, deadlines[k])
                            seen.add(k)
                    self.assertEqual((len(seen), work),
                                     optimum(deadlines, BASE, costs, tail, planning))

    def test_strict_cutoff_and_nonblocking_return(self):
        q = {"a": request(0, BASE-TTL+7), "b": request(1, BASE-TTL+10)}
        self.assertEqual(plan(q, BASE, {1: 3, 2: 5}, 1, 2), [["a"], ["b"]])
        q["a"]["capture"] -= 1  # First receipt now exactly at expiry.
        self.assertEqual(plan(q, BASE, {1: 3, 2: 5}, 1, 2), [["b"]])

    def test_edf_enqueue_and_id_ties(self):
        q = {"3": request(3, BASE-1, 1), "2": request(2, BASE-2, 2),
             "1": request(1, BASE-1), "0": request(0, BASE-1)}
        costs = {1: 140*MS, 2: 170*MS, 3: 210*MS, 4: TTL}
        self.assertEqual(plan(q, BASE, costs, 0, 0), [["2", "0", "1"]])
        with self.assertRaises(ValueError):
            plan({i: request(i, BASE) for i in range(7)}, BASE, costs, 0, 0)


class WaitTests(unittest.TestCase):
    def dispatch(self, mode, offsets, elapsed=10*MS, cost=150*MS):
        capture = BASE + 3*TTL
        q = {"0": request(0, capture, 10*MS)}
        t = wait_until(q, capture+elapsed, {2: cost, 3: 200*MS},
                       MS, 2*MS, mode, offsets, BASE)
        return t - capture

    def test_fixed_wait_from_enqueue_clipped_by_slack(self):
        self.assertEqual(self.dispatch("fixed", [0]), 10*MS)
        self.assertEqual(self.dispatch("fixed", [0, PERIOD], 13*MS), 15*MS)
        self.assertEqual(self.dispatch("fixed", [0, PERIOD], 17*MS), 17*MS)
        self.assertEqual(self.dispatch("fixed", [0, PERIOD], cost=235*MS), 12*MS-1)
        self.assertEqual(self.dispatch("fixed", [0, PERIOD], cost=240*MS), 10*MS)

    def test_calendar_one_tick_inclusive_and_15ms_ingress(self):
        self.assertEqual(self.dispatch("calendar", [0, PERIOD]), 65*MS)
        self.assertEqual(self.dispatch("calendar", [0, PERIOD+1]), 15*MS)
        self.assertEqual(self.dispatch("calendar", [0, PERIOD], 65*MS), 65*MS)
        self.assertEqual(self.dispatch("calendar", [0, PERIOD], cost=182*MS), 15*MS)
        self.assertEqual(self.dispatch("calendar", [0, PERIOD], cost=182*MS-1), 65*MS)

    def test_calendar_only_extends_for_feasible_joint_batches(self):
        # Size two fits at +35 ms. The next release requires size three at +65 ms.
        self.assertEqual(self.dispatch("calendar", [0, PERIOD, 20*MS]), 35*MS)


class ControllerTests(unittest.TestCase):
    def test_supersession_and_expiry(self):
        self.assertEqual((PERIOD, WINDOW, TTL), (50*MS, 5, 250*MS))
        for seq, delay in ((1, 1), (3, 1), (2, -1), (2, TTL), (2, TTL+PERIOD)):
            self.assertFalse(accept(seq, 2, BASE+delay, BASE))
        self.assertTrue(accept(2, 2, BASE, BASE))
        self.assertTrue(accept(2, 2, BASE+TTL-1, BASE))

    def test_buffer_fallback_and_recovery(self):
        old = [[float(i)]*7 for i in range(10)]
        new = [[float(i+10)]*7 for i in range(10)]
        last = [1.0]*6 + [-0.75]
        for j in range(WINDOW):
            self.assertEqual(select(old, new, j, None, last), ("old", old[5+j]))
            self.assertEqual(select(old, None, j, None, last), ("old", old[5+j]))
            recovery = ("new", new[j]) if j >= 3 else ("fallback", [0.0]*6 + [-0.75])
            self.assertEqual(select(None, new, j, 3, last), recovery)
            expected = ("new", new[j]) if j >= 3 else ("old", old[5+j])
            self.assertEqual(select(old, new, j, 3, last), expected)
        for j in (-1, WINDOW):
            with self.assertRaises(ValueError):
                select(old, new, j, 3, last)


if __name__ == "__main__":
    unittest.main()
