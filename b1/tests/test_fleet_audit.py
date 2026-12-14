"""Synthetic contact and outage traces for the B1 offline auditor."""

from collections import Counter
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from b0.tests.test_fleet_audit import META, START, fixture
from b1.fleet_audit import (
    TASKS, TARGETS, TTL, _coverage, _roster, _runs, _streaks, _workload, dispatches, report,
)


def roster(block):
    clients = []
    for i in range(6):
        index = (i+block) % 4
        suite, task_id, name = TASKS[index]
        geometry = dict(left=[1], right=[2], target=[3], body=TARGETS[index],
                        names={"1": "left", "2": "right", "3": "object"})
        clients.append(dict(suite=suite, task_id=task_id, name=name, freq=20,
                            start=10+2*block+i//4, geometry=geometry, initial="state",
                            observation="obs", bddl_sha256=name))
    return clients


def trace():
    row = fixture()
    steps = row["robots"][0]["steps"]
    for s in steps:
        s.update(mask=0, pairs=[], fingers=[0.02, -0.02])
    steps[5].update(mask=3, pairs=[[3, 1], [2, 3]])
    steps[6].update(mask=1, pairs=[[1, 3], [1, 4]])
    steps[7].update(mask=0, pairs=[[2, 4]])
    return row


def cohort():
    # Every robot terminates during its initial chunk, with no requests issued.
    row = trace()
    step = dict(row["robots"][0]["steps"][0], done=True)
    modes = {}
    files = {}
    for block in range(3):
        files[f"clients_{block}.json"] = roster(block)
        for n in (4, 5, 6):
            for phase, offsets in (("groups", [0 if i < n//2 else TTL//5 for i in range(n)]),
                                   ("spread", [i*TTL//n for i in range(n)]),
                                   ("sync", [0]*n)):
                if phase == "sync" and n != 4+block:
                    continue
                mode = modes[f"{n}_{phase}"] = "calendar" if phase == "groups" else "fixed"
                robots = []
                for i, offset in enumerate(offsets):
                    s = dict(step, **{k: step[k]+offset for k in ("tick", "begin", "end")})
                    robots.append(dict(robot=i, start=START+offset, steps=[s],
                                       requests=[], terminal=True))
                files[f"b{block}_n{n}_{phase}_{mode}.json"] = dict(
                    base=START, initial=row["initial"]*n, ledger=[], offsets=offsets,
                    phase=phase, mode=mode, robots=robots, block=block)
    costs = {str(i): i*20_000_000 for i in range(1, 7)}
    files["manifest.json"] = dict(windows=48, modes=modes, clock="monotonic_ns",
                                  profile=dict(META["profile"], profile_ns=costs))
    return files


class FleetAuditTests(unittest.TestCase):
    def test_contact_coverage_and_recovery(self):
        row = trace()
        w = _workload(row, META, roster(0), {}, {}, {})
        stats = w["stats"]
        self.assertEqual((stats["finger_contact_steps"], stats["target_contact_steps"],
                          stats["bilateral_target_steps"]), (3, 2, 1))
        self.assertEqual(w["streaks"]["closed_by_length"], {2: 1})
        self.assertEqual(stats["consecutive"], 1)
        self.assertEqual(stats["right_censored"], 0)
        coverage = _coverage(list(dispatches(row)), META["profile"], stats)
        self.assertEqual(coverage["all"]["n"], 2)
        self.assertEqual(coverage["per_size"][1]["rate"]["total"], .5)
        self.assertIsNone(coverage["per_size"][2]["rate"]["total"])
        self.assertEqual(coverage["per_size"][2]["n"], 0)

    def test_runs_close_at_timely_reply_and_censor_at_boundaries(self):
        closed, censored = Counter(), Counter()
        for pattern in ("DTMDTD", "MD", "TT", ""):
            requests = [dict(actions=None if p == "D" else [], capture=0,
                             ready=TTL if p == "M" else TTL-1) for p in pattern]
            _runs(dict(requests=requests), closed, censored)
        result = _streaks(closed, censored)
        self.assertEqual(result["closed_by_length"], {1: 1, 2: 1})
        self.assertEqual(result["right_censored_by_length"], {1: 1, 2: 1})
        self.assertEqual((result["episodes"], result["singles"], result["consecutive"],
                          result["affected_requests"]), (4, 2, 2, 6))

    def test_reject_contact_or_clock_corruption(self):
        for change in (dict(pairs=[[3, 4]], mask=0), dict(mask=2), dict(mask=True),
                       dict(fingers=[float("nan"), 0]), dict(fingers=[1]), dict(tick=0)):
            row = trace()
            row["robots"][0]["steps"][5].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                _workload(row, META, roster(0), {}, {}, {})

    def test_reject_roster_corruption(self):
        for field in ("target", "names", "body", "start", "task_id"):
            clients = roster(2)
            c = clients[1]
            if field in ("start", "task_id"):
                c[field] += 1
            else:
                c["geometry"][field] = {"target": [1], "names": {}, "body": TARGETS[0]}[field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                _roster(clients, 2, {})

    def test_all_cells_and_unissued_slots(self):
        files = cohort()
        with patch.object(Path, "read_bytes", lambda path: json.dumps(files[path.name]).encode()):
            result = report(Path("synthetic"))
            self.assertEqual(len(result["workloads"]), 21)
            self.assertEqual(result["totals"]["clients"], 105)
            self.assertEqual(result["totals"]["unissued"], 105*48)
            self.assertEqual(result["totals"]["episodes"], 0)
            self.assertEqual(result["by_load"]["5"]["clients"], 35)
            self.assertEqual(result["by_phase"]["sync"]["trials"], 3)
            self.assertEqual(result["by_mode"]["calendar"]["trials"], 9)
            json.dumps(result, sort_keys=True, allow_nan=False)
            files["b2_n6_sync_fixed.json"]["block"] = 0
            with self.assertRaises(ValueError):
                report(Path("synthetic"))


if __name__ == "__main__":
    unittest.main()
