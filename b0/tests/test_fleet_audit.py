"""Deterministic synthetic B0 traces. Durations are test inputs only."""

from copy import deepcopy
import unittest

from b0.fleet_audit import audit

MS = 1_000_000
START = 10**16
TTL = 250*MS
META = dict(windows=3, profile=dict(profile_ns={"1": 80*MS},
                                    planning_ns=MS, return_ns=2*MS))


def fixture():
    # Denied, a reply exactly at expiry, then recovery at tick 2.
    initial = [[1.0]*6 + [j] for j in range(10)]
    proposed = [[2.0]*6 + [j] for j in range(10)]
    ledger, steps, requests = [], [], []
    for w in range(4):
        cap = START+w*TTL
        if w:
            h = dict(robot=0, window=w, key=w, capture=cap, observed=cap, sent=cap+MS,
                     observation=str(w))
            denied = w == 1
            now = cap + (200 if denied else 6)*MS
            event = dict(kind="decision", pending={"0": dict(**h, enqueued=cap+2*MS)},
                         decision=now, batches=[] if denied else [["0"]],
                         denied=["0"] if denied else [], sent=now+MS)
            if not denied:
                event["service"] = dict(start_ns=now+MS, finish_ns=now+81*MS,
                                        total_ns=80*MS, sample_ns=78*MS,
                                        decode_ns=MS, transform_ns=MS)
                event["sent"] = now+82*MS
            ledger.append(event)
            requests.append(dict(**h, ready=cap+[0, 203, 250, 89][w]*MS,
                                 actions=None if denied else deepcopy(proposed),
                                 used=2 if w == 3 else None, installed=w == 3))
        for j in range(5):
            tick = cap+j*50*MS
            if w == 0:
                src, cmd = "initial", initial[j]
            elif w == 1:
                src, cmd = "old", initial[5+j]
            elif w == 3 and j >= 2:
                src, cmd = "new", proposed[j]
            else:
                src, cmd = "fallback", [0]*6+[9]
            steps.append(dict(w=w, j=j, tick=tick, begin=tick+2*MS, end=tick+3*MS,
                              time=(len(steps)+1)*0.05, source=src, command=cmd[:],
                              state=f"state-{w}-{j}", done=False))
    client = dict(start=START, robot=0, requests=requests, steps=steps, terminal=False)
    return dict(offsets=[0], base=START, block=0, phase="sync", mode="fixed",
                initial=[initial], ledger=ledger, robots=[client])


class FleetAuditTests(unittest.TestCase):
    def test_denial_expiry_and_recovery(self):
        stats = audit(fixture(), META)["stats"]
        expected = dict(requests=3, denied=1, served=2, missed=1, missed_or_denied=2,
                        fallback_steps=7, fallback_runs=1, recoveries=1,
                        over_total=1, over_return=1, over_planning=0, over_service=0,
                        robot_steps=20, installed=1, used=1, unissued=0, overruns=0)
        self.assertEqual({k: stats[k] for k in expected}, expected)

    def test_bad_plan_and_request_rejected(self):
        for problem in ("denied", "not_optimal", "key", "unresolved", "duration"):
            row = fixture()
            d = row["ledger"][0]
            if problem == "denied":
                d["denied"] = []
            elif problem == "not_optimal":
                d["decision"] -= 100*MS
            elif problem == "key":
                d["pending"]["0"]["key"] += 1
            elif problem == "unresolved":
                row["ledger"].pop()
            else:
                row["ledger"][1]["service"]["decode_ns"] += 1
            with self.subTest(problem=problem), self.assertRaises(ValueError):
                audit(row, META)

    def test_reject_invalid_response_or_action(self):
        for problem in ("early", "denial", "late", "wrong_grip", "wrong_old", "clock", "new"):
            row = fixture()
            r = row["robots"][0]
            if problem == "early":
                r["requests"][2]["ready"] += 11*MS  # Strictly before tick 2 required.
            elif problem == "denial":
                r["requests"][0]["actions"] = row["initial"][0]
            elif problem == "late":
                r["requests"][1]["installed"] = True
            elif problem == "wrong_grip":
                r["steps"][13]["command"][6] = -1
            elif problem == "wrong_old":
                r["steps"][5]["command"] = row["initial"][0][0]
            elif problem == "clock":
                r["steps"][9]["time"] += 0.001
            else:
                r["steps"][-1]["source"] = "old"
            with self.subTest(problem=problem), self.assertRaises(ValueError):
                audit(row, META)

    def test_terminal_before_late_response_and_unissued(self):
        row = fixture()
        client = row["robots"][0]
        client["terminal"] = True
        client["steps"] = client["steps"][:13]
        client["steps"][-1]["done"] = True
        client["steps"][-1]["end"] += 50*MS
        client["requests"].pop()
        row["ledger"].pop()
        result = audit(row, META)
        self.assertEqual(result["first_exit_ns"], client["steps"][-1]["end"])
        self.assertEqual(result["stats"]["unissued"], 1)
        self.assertEqual(result["stats"]["overruns"], 1)
        self.assertEqual(result["stats"]["recoveries"], 0)

    def test_supersession_is_not_a_service(self):
        row = fixture()
        first = row["ledger"][0]
        cap = START + 2*TTL
        row["ledger"][0] = dict(kind="superseded", decision=cap+4*MS,
                                request=first["pending"]["0"])
        row["robots"][0]["requests"][0]["ready"] = cap+5*MS
        stats = audit(row, META)["stats"]
        self.assertEqual(stats["superseded"], 1)
        self.assertEqual(stats["denied"], 1)
        self.assertEqual(stats["dispatches"], 2)


if __name__ == "__main__":
    unittest.main()
