"""Synthetic clocks for the fleet audit. These are not measured service rates."""
import unittest

from caia.fleet_report import audit

MS = 1_000_000
META = dict(clients=[3], windows=1, period_ns=50*MS, planning_ns=MS//2,
            return_ns=2*MS, profile_ns={"1": 40*MS, "2": 55*MS, "3": 80*MS})


def fixture():
    # At 428 ms, the oldest client's deadline rules out a batch of three.
    # Clients 1 and 2 can trade slots, with predicted ticks (3,4) and (2,3).
    row = dict(clients=3, windows=1, spacing_ns=86*MS, wait_ns=0, base=0,
               robots=[], initial=[], ledger=[])
    pending = {}
    for i, used in enumerate([None, 3, 3]):
        start = i*86*MS
        cap = start+250*MS
        old = [[100*i+j]*7 for j in range(10)]
        new = [[100*i+10+j]*7 for j in range(10)]
        row["initial"].append(old)
        req = dict(window=1, capture=cap, observed=cap+MS//2, sent=cap+MS, key=i)
        pending[str(i)] = dict(req, robot=i, enqueued=cap+2*MS)
        req.update(ready=(485 if i < 2 else 526)*MS, expiry=cap+250*MS,
                   late=False, actions=new, used=used)
        steps = []
        for pos in range(10):
            w, j = divmod(pos, 5)
            latch = start+pos*50*MS
            fresh = w == 1 and used is not None and j >= used
            steps.append(dict(w=w, j=j, latch=latch, begin=latch+2*MS, end=latch+7*MS,
                              time_s=(pos+1)/20, fresh=fresh, state=f"{i}-{pos}",
                              command=(new[j] if fresh else old[pos])[:]))
        row["robots"].append(dict(robot=i, t0=start, steps=steps, requests=[req],
                                  reason="complete"))
    for ms, batches, offsets in [(428, [[0, 1], [2]], [55, 95]), (484, [[2]], [40])]:
        start = ms*MS+MS//2
        finishes = [start+d*MS for d in offsets]
        q = {str(i): pending[str(i)].copy() for batch in batches for i in batch}
        service = dict(start_ns=start, finish_ns=finishes[0], total_ns=offsets[0]*MS,
                       transform_ns=MS, sample_ns=(offsets[0]-2)*MS, decode_ns=MS)
        row["ledger"].append(dict(decision=ms*MS, pending=q, batches=batches,
                                  finishes=finishes, on_time=True, sent=finishes[0]+MS//2,
                                  service=service))
    return row


class FleetReportTests(unittest.TestCase):
    def test_one_useful_swap_and_one_buffer_end(self):
        out = audit(fixture(), META)
        self.assertEqual(out["exchange_reasons"], {"supported": 1})
        self.assertEqual(out["stats"]["decisions_with_timing_choice"], 1)
        self.assertEqual(out["stats"]["robot_steps"], 30)
        self.assertEqual(out["stats"]["on_time_tick_5"], 1)
        self.assertEqual(out["install_tick"], {"3": 2, "none": 1})
        self.assertTrue(out["error_free_pacing"])

    def test_late_actual_robot_preserves_predispatch_choice(self):
        row = fixture()
        row["robots"][2]["steps"][-1]["end"] += 50*MS
        out = audit(row, META)
        self.assertFalse(out["error_free_pacing"])
        self.assertEqual(out["stats"]["overruns"], 1)
        self.assertEqual(out["stats"]["decisions_with_timing_choice"], 1)

    def test_rejects_inconsistent_provenance(self):
        for fault in ("clock", "simulation", "old", "fresh", "tick", "key",
                      "schedule", "service", "deadline", "accounting", "pending",
                      "capture", "terminal", "chunk", "carry"):
            row = fixture()
            robot = row["robots"][1]
            steps, req = robot["steps"], robot["requests"][0]
            dispatch = row["ledger"][0]
            if fault == "clock":
                steps[2]["latch"] += 1
            elif fault == "simulation":
                steps[7]["time_s"] += 0.001
            elif fault == "old":
                steps[6]["command"][0] += 1
            elif fault == "fresh":
                steps[8]["command"][0] += 1
            elif fault == "tick":
                req["ready"] = steps[8]["latch"]  # Exactly at the boundary is too late.
            elif fault == "key":
                req["key"] += 1
            elif fault == "schedule":
                dispatch["finishes"][0] += 1
            elif fault == "service":
                dispatch["service"]["start_ns"] = dispatch["decision"]-1
            elif fault == "deadline":
                req["expiry"] -= 1
            elif fault == "accounting":
                dispatch["service"]["sample_ns"] += 1
            elif fault == "pending":
                dispatch["pending"]["2"]["key"] += 1
            elif fault == "capture":
                steps[4]["end"] = req["observed"] + 1
            elif fault == "terminal":
                robot.update(reason="terminal", steps=steps[:6])
            elif fault == "chunk":
                req["actions"].pop()
            elif fault == "carry":
                row["ledger"][1]["pending"]["2"]["enqueued"] += 1
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                audit(row, META)
