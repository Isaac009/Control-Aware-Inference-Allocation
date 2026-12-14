"""Small synthetic traces in the same order as caia.live.run."""
import unittest

from caia.live_report import audit

DT = 50_000_000


def trace(used=2, finish=75_000_000):
    def actions(base):
        return [[[base + i] * 7 for i in range(10)] for _ in range(2)]

    old, new = actions(0), actions(10)
    rows = [dict(kind="initial", clients=2, actions=old)]
    for i in range(10):
        w, k = divmod(i, 5)
        latch = i * DT
        fresh = w == 1 and used is not None and k >= used
        events = [dict(robot=j, begin_ns=latch+10+5*j, end_ns=latch+15+5*j,
                       time_s=(i+1)/20, done=False) for j in range(2)]
        command = [chunk[k if fresh else i][:] for chunk in (new if fresh else old)]
        rows.append(dict(kind="step", clients=2, window=w, tick=k, latch_ns=latch,
                         actual_ns=latch+5, from_new=fresh, command=command, events=events))
    t0 = 5*DT
    rows.append(dict(kind="response", clients=2, window=1, actions=new,
                     nominal_capture_ns=t0, observed_ns=t0+1, submitted_ns=t0+2,
                     service=dict(start_ns=t0+3, finish_ns=t0+finish), used_tick=used,
                     deadline_ns=t0+5*DT, missing_at_deadline=finish >= 5*DT, terminal=False))
    return rows


def check(rows, status="complete"):
    return audit(rows, 2, 1, DT, status)


class LiveReportTests(unittest.TestCase):
    def test_pacing_and_overrun_are_separate_from_consistency(self):
        rows = trace()
        result = check(rows)
        self.assertTrue(result["full_paced_run"])
        self.assertEqual(result["robot_steps"], 20)
        self.assertEqual(result["installed_ticks"], {"2": 1})
        rows[-2]["events"][1]["end_ns"] = 10*DT + 1
        result = check(rows)
        self.assertTrue(result["trace_consistent"])
        self.assertEqual(result["overrun_ticks"], 1)
        self.assertFalse(result["full_paced_run"])

    def test_latch_equality_is_too_late(self):
        with self.assertRaises(ValueError):
            check(trace(2, 2*DT))
        self.assertTrue(check(trace(3, 2*DT))["full_paced_run"])

    def test_deadline_and_buffer_end(self):
        self.assertEqual(check(trace(None, 4*DT))["deadline_misses"], 0)
        late = trace(None, 5*DT)
        self.assertEqual(check(late, "response_deadline")["deadline_misses"], 1)
        with self.assertRaises(ValueError):
            check(late, "complete")
        with self.assertRaises(ValueError):
            check(trace(), "response_deadline")

    def test_early_terminal_with_pending_response(self):
        rows = trace(None)
        del rows[7:-1]  # End at the first tick of the second window.
        rows[-2]["events"][0]["done"] = True
        rows[-1].update(terminal=True, missing_at_deadline=True)
        result = check(rows, "terminal")
        self.assertEqual(result["deadline_misses"], 0)
        self.assertEqual(result["control_ticks"], 6)
        rows[-1].update(used_tick=2, missing_at_deadline=False)
        with self.assertRaises(ValueError):
            check(rows, "terminal")

    def test_rejects_corrupt_records(self):
        for corrupt in (
            lambda r: r.insert(1, r[0]),
            lambda r: r.pop(2),
            lambda r: r[-1]["actions"][0].pop(),
            lambda r: r[6]["command"][1].pop(),
            lambda r: r[1]["events"][0].update(done=True),
            lambda r: r[3]["events"][1].update(time_s=0.0),
            lambda r: r[1]["events"][1].update(begin_ns=11),
            lambda r: r[2].update(latch_ns=DT+1),
            lambda r: r[-1].update(missing_at_deadline=True),
            lambda r: r[-1].update(terminal=True),
        ):
            rows = trace()
            corrupt(rows)
            with self.subTest(line=corrupt.__code__.co_firstlineno), self.assertRaises(ValueError):
                check(rows)


if __name__ == "__main__":
    unittest.main()
