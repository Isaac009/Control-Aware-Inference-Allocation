"""Compare the offline scheduler with direct enumeration of ordered batches."""

from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest

from b0.control import TTL
from b2.oracle import Job, arrivals, report, solve, verify


MS = 1_000_000


def profile(single, pair=300, head=0, tail=0):
    return dict(planning_ns=head*MS, return_ns=tail*MS,
                profile_ns={str(i): (single if i == 1 else pair)*MS for i in range(1, 7)})


def brute(jobs, cfg, free=0):
    """Try every nonempty subset as the next batch, with no EDF restriction."""
    if not jobs:
        return free
    best = None
    for size in range(1, min(6, len(jobs))+1):
        for batch in combinations(jobs, size):
            start = max(free, max(j.release for j in batch))
            finish = start + cfg["planning_ns"] + cfg["profile_ns"][str(size)]
            if any(finish + cfg["return_ns"] >= j.capture + TTL for j in batch):
                continue
            rest = [j for j in jobs if j not in batch]
            end = brute(rest, cfg, finish)
            if end is not None and (best is None or end < best):
                best = end
    return best


class OracleTests(unittest.TestCase):
    def test_exhaustive_comparison_including_inversions_and_ties(self):
        rng = random.Random(612)
        feasible = 0
        for trial in range(240):
            jobs = []
            for i in range(2 + trial % 5):
                cap = rng.randrange(12)*25*MS
                jobs.append(Job(i, 1, cap, cap + rng.randrange(8)*20*MS))
            # Include nonmonotone tables to catch invalid pruning assumptions.
            costs = [rng.randrange(35, 260)*MS for _ in range(6)]
            if trial % 2:
                costs.sort()
            cfg = dict(profile_ns={str(i+1): v for i, v in enumerate(costs)},
                       planning_ns=rng.randrange(6)*MS, return_ns=rng.randrange(25)*MS)
            expected = brute(jobs, cfg)
            result = solve(jobs, cfg)
            self.assertIs(result["feasible"], expected is not None, trial)
            if result["feasible"]:
                feasible += 1
                schedule = json.loads(json.dumps(result["schedule"]))
                self.assertGreater(verify(jobs, cfg, schedule), 0)
                start, batch = schedule[-1]
                self.assertEqual(start + cfg["planning_ns"] + cfg["profile_ns"][str(len(batch))],
                                 expected, trial)
        self.assertGreater(feasible, 20)
        self.assertLess(feasible, 220)

    def test_idle_for_a_joint_batch_or_invert_deadline_order(self):
        jobs = [Job(0, 1, 0, 0), Job(1, 1, 10*MS, 90*MS)]
        result = solve(jobs, profile(140, 155, head=2, tail=2))
        self.assertEqual(result["schedule"], [[90*MS, [[0, 1], [1, 1]]]])
        self.assertEqual(result["min_slack_ns"], MS)
        jobs = [Job(0, 1, 0, 120*MS), Job(1, 1, 20*MS, 20*MS)]
        result = solve(jobs, profile(80))
        self.assertEqual(result["schedule"], [[20*MS, [[1, 1]]], [120*MS, [[0, 1]]]])

    def test_serial_planning_overlapping_tail_and_strict_deadline(self):
        jobs = [Job(i, 1, 0, 0) for i in range(2)]
        cfg = profile(100, head=1, tail=25)
        self.assertEqual(solve(jobs, cfg)["schedule"][1][0], 101*MS)
        cfg["return_ns"] = 48*MS
        result = solve(jobs, cfg)
        self.assertFalse(result["feasible"])
        self.assertEqual(result["individually_impossible"], [])
        self.assertGreater(result["states"], 1)
        cfg["return_ns"] -= 1
        self.assertEqual(solve(jobs, cfg)["min_slack_ns"], 1)
        late = [Job(0, 1, 0, 100*MS)]
        self.assertEqual(solve(late, profile(150))["individually_impossible"], [[0, 1]])

    def test_batch_limit_and_full_agreeable_horizon(self):
        cfg = profile(130, 130)
        self.assertFalse(solve([Job(i, 1, 0, 0) for i in range(7)], cfg)["feasible"])
        jobs = [Job(i, w, w*TTL, w*TTL+i) for w in range(1, 49) for i in range(6)]
        result = solve(jobs[::-1], cfg)
        self.assertEqual(len(result["schedule"]), 48)
        self.assertEqual(result["states"], 289)
        self.assertGreater(verify(jobs, cfg, result["schedule"]), 0)
        self.assertEqual(solve([], cfg)["schedule"], [])

    def test_invalid_certificates_and_inputs(self):
        jobs = [Job(i, 1, 0, 5) for i in range(2)]
        cfg = profile(100, 150)
        for bad in ([], [[5, []]], [[5, [[0, 1], [0, 1]]]], [[4, [[0, 1], [1, 1]]]],
                    [[100*MS, [[0, 1], [1, 1]]]], [[5, [[0, 1]]], [100*MS, [[1, 1]]]]):
            with self.subTest(schedule=bad), self.assertRaises(ValueError):
                verify(jobs, cfg, bad)
        with self.assertRaises(ValueError):
            solve(jobs*2, cfg)
        with self.assertRaises(ValueError):
            solve([Job(0, 1, 1, 0)], cfg)
        for bad in (dict(cfg, planning_ns=-1), dict(cfg, return_ns=1.0),
                    dict(cfg, profile_ns={"1": 1}), profile(0)):
            with self.assertRaises(ValueError):
                solve(jobs, bad)


def trace():
    # The first request was captured before exit and queued after it. The
    # second was captured exactly at exit. The third lacks an enqueue time.
    row = dict(version="original", block=6, phase="spread", ledger=[], robots=[])
    for i, cap in enumerate((0, 20*MS, 40*MS)):
        header = dict(robot=i, window=1, capture=cap)
        r = dict(header, actions=None if i == 0 else [], ready=cap+TTL+i-2)
        row["robots"].append(dict(robot=i, requests=[r]))
        if i != 2:
            header["enqueued"] = cap + 30*MS
        if i == 0:
            row["ledger"].append(dict(kind="superseded", request=header))
        else:
            row["ledger"].append(dict(kind="decision", pending={str(i): header}))
    return row


class TraceTests(unittest.TestCase):
    def test_repeated_header_versus_changed_header(self):
        row = trace()
        event = row["ledger"][1]
        row["ledger"].append(json.loads(json.dumps(event)))
        jobs, losses = arrivals(row)
        self.assertEqual(len(jobs), 3)
        self.assertEqual(losses, {(0, 1), (2, 1)})
        event["pending"]["1"]["enqueued"] += 1
        with self.assertRaises(ValueError):
            arrivals(row)

    def test_report_scopes_missing_releases_and_hashes(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            data = json.dumps(trace()).encode()
            (root/"trial.json").write_bytes(data)
            info = dict(first_exit_ns=20*MS, stats=dict(issued=3, missed_or_denied=2))
            fleet = dict(workloads=dict(trial=info), sha256={"trial.json": sha256(data).hexdigest()})
            audit, profiles = root/"fleet.json", root/"profiles.json"
            audit.write_text(json.dumps(fleet))
            profiles.write_text(json.dumps(dict(profiles=dict(fast=profile(100)))))
            result = report(root, audit, profiles)
            w = result["workloads"]["trial"]
            self.assertEqual(w["before_first_exit"]["fast"]["schedule"], [[30*MS, [[0, 1]]]])
            self.assertEqual(w["all_issued"]["fast"]["missing_releases"], [[2, 1]])
            self.assertIsNone(w["all_issued"]["fast"]["feasible"])
            v = result["by_cell_version"]["3_spread"]["original"]
            self.assertEqual(v["before_first_exit"]["fast"]["feasible_with_misses_or_denials"], 1)
            self.assertEqual(v["all_issued"]["fast"]["unknown"], 1)
            self.assertEqual(v["all_issued"]["fast"]["observed_missed_or_denied"], 2)
            (root/"trial.json").write_bytes(data + b" ")
            with self.assertRaises(ValueError):
                report(root, audit, profiles)


if __name__ == "__main__":
    unittest.main()
