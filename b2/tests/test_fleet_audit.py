"""B2 synthetic paired timing traces and common-prefix edge cases."""

from contextlib import nullcontext
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from b1.tests.test_challenge import roster, trial
from b2.fleet_audit import (
    EVIDENCE, FROZEN, _cell_summary, _outages, _sensitivity, _timing_decision, report, write_csv,
)


def cohort():
    inputs = {p.name: p.read_bytes() for p in (FROZEN, EVIDENCE/"PROTOCOL.md", EVIDENCE/"profiles.json")}
    refit = json.loads(inputs["refit.json"])
    files = {"manifest.json": dict(windows=48, clock="monotonic_ns", profiles=refit["profiles"],
                                   modes=refit["modes"],
                                   input_hashes={k: sha256(v).hexdigest() for k, v in inputs.items()})}
    for b in (6, 7, 8):
        files[f"clients_{b}.json"] = roster(b)
        for j, phase in enumerate(("spread", "groups")):
            for i, version in enumerate(("original", "updated")):
                name = f"b{b}_n6_{phase}_{version}.json"
                files[name] = trial(b, phase, version, (b+j+i)%2)

    def read(path):
        return inputs[path.name] if path.name in inputs else json.dumps(files[path.name]).encode()
    return files, read


def stream(pattern, full, contact=(), robot=0):
    events = []
    for i, symbol in enumerate(pattern, 1):
        events.append(dict(window=i, reason={"D": "denied", "M": "missed", ".": None}[symbol],
                           contact=i in contact, bilateral=False, transitions=[], stale=0,
                           buffer=i == 1 or pattern[i-2] == ".", full_fleet=i <= full))
    return dict(robot=robot, trial="illustration", events=events)


class FleetAuditTests(unittest.TestCase):
    def test_twelve_trials_and_csv(self):
        _, read = cohort()
        with patch.object(Path, "read_bytes", read):
            result = report(Path("synthetic"))
        json.dumps(result, sort_keys=True, allow_nan=False)
        self.assertEqual(len(result["workloads"]), 12)
        self.assertEqual(result["paired"]["b6_n6_spread"]["first_version"], "original")
        self.assertEqual(result["paired"]["b8_n6_groups"]["first_version"], "updated")
        for arm in result["by_version"].values():
            self.assertEqual(arm["stats"]["assigned"], 36*48)
            self.assertEqual(arm["stats"]["early_terminals"], 36)
            self.assertEqual(arm["outages"]["single"]["censored"], 36)
            self.assertEqual(arm["rates"]["consecutive_per_issued"], 0)
        self.assertEqual(result["matched"]["common"]["both_lost"], 36)
        self.assertEqual(result["matched"]["full_fleet"]["n"], 0)
        self.assertIsNone(result["matched"]["full_fleet"]["rate_difference"])
        self.assertEqual(result["cell_summary"]["full_fleet"]["undefined"], 6)
        self.assertEqual(result["cell_summary"]["common"]["tied"], 6)
        self.assertFalse(result["timing_decision"]["prefer_updated"])
        out = StringIO()
        with patch.object(Path, "open", return_value=nullcontext(out)):
            write_csv(result, "unused.csv")
        rows = list(csv.DictReader(StringIO(out.getvalue())))
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[0]["common_issued"], "6")
        self.assertEqual(rows[0]["full_fleet_missed_or_denied_per_issued"], "")
        self.assertNotIn(None, rows[0])

    def test_reject_unpaired_or_mutated_input(self):
        for scenario in ("protocol", "start", "order", "noise", "profile", "mask"):
            files, read = cohort()
            row = files["b6_n6_spread_updated.json"]
            if scenario == "protocol":
                files["manifest.json"]["input_hashes"]["PROTOCOL.md"] = "wrong"
            elif scenario == "start":
                files["clients_6.json"][0]["start"] -= 6
            elif scenario == "order":
                row["order"] = 0
            elif scenario == "noise":
                row["robots"][0]["requests"][0]["key"] += 1
                row["ledger"][0]["pending"]["0"]["key"] += 1
            elif scenario == "profile":
                files["manifest.json"]["profiles"]["updated"]["planning_ns"] += 1
            else:
                row["robots"][0]["steps"][4]["mask"] = 1
            with self.subTest(scenario=scenario), patch.object(Path, "read_bytes", read):
                with self.assertRaises(ValueError):
                    report(Path("synthetic"))

    def test_common_window_not_minimum_of_arm_totals(self):
        pair = dict(original=[stream(".DMD.", 3, [3]), stream("D", 1, robot=1)],
                    updated=[stream(".D", 1), stream("M.DD", 2, [3, 4], robot=1)])
        result = _sensitivity([pair])
        shared = result["common"]
        self.assertEqual(shared["n"], 3)
        self.assertEqual(shared["both_lost"], 2)
        self.assertEqual(shared["original"]["excluded"]["missed"], 1)
        self.assertEqual(shared["updated"]["excluded"]["denied"], 2)
        self.assertEqual(shared["original"]["outages"]["consecutive"]["runs"], 0)
        self.assertEqual(shared["original"]["outages"]["single"]["censored"], 2)
        self.assertEqual(result["full_fleet"]["n"], 2)
        self.assertEqual(result["full_fleet"]["both_lost"], 1)
        self.assertEqual(result["full_fleet"]["both_on_time"], 1)

    def test_separate_exposure_at_onset_from_later_contact(self):
        result = _outages([stream("DM.DDD", 6, [2, 4]), stream("D", 1, [1], robot=1)],
                          details=True)
        repeated = result["consecutive"]
        self.assertEqual(repeated["runs"], 2)
        self.assertEqual(repeated["onset"], 1)
        self.assertEqual(repeated["onset_contact_buffer"], 1)
        self.assertEqual(repeated["onset_buffer"], 2)
        self.assertEqual(repeated["any_contact"], 2)
        self.assertEqual(repeated["censored"], 1)
        self.assertEqual(result["single"]["censored"], 1)
        self.assertEqual([r["start"] for r in result["episodes"]], [1, 4, 1])

    def test_joint_and_cell_weighting(self):
        cells, workloads = {}, {}
        for label, block, a, b in (("small", 6, "D", "."), ("big", 8, "....", "M.D.")):
            pair = dict(original=[stream(a, len(a))], updated=[stream(b, len(b))])
            cells[label] = dict(block=block, matched=_sensitivity([pair]))
            for v in ("original", "updated"):
                workloads[label+"_"+v] = dict(stats=cells[label]["matched"]["common"][v])
        full = cells["big"]["matched"]["common"]
        self.assertEqual(full["updated_only_lost"], 2)
        self.assertEqual(full["original_only_lost"], 0)
        self.assertEqual(full["rate_difference"], .5)
        summary = _cell_summary(cells, workloads)["common"]
        self.assertEqual(summary["mean_rate_difference"], -.25)
        self.assertEqual(summary["omit_block"]["6"]["mean_rate_difference"], .5)
        self.assertEqual(summary["omit_block"]["8"]["mean_rate_difference"], -1)

    def test_prespecified_decision_exact_endpoints(self):
        a = dict(issued=200, missed=0, missed_or_denied=20, consecutive=4)
        b = dict(issued=100, missed=1, missed_or_denied=9, consecutive=2)
        arms = dict(original=dict(stats=a), updated=dict(stats=b))
        self.assertTrue(_timing_decision(arms)["prefer_updated"])
        for key, value in (("missed", 2), ("missed_or_denied", 10), ("consecutive", 3)):
            with self.subTest(key=key):
                self.assertFalse(_timing_decision(dict(arms, updated=dict(stats=dict(b, **{key: value}))))
                                 ["prefer_updated"])


if __name__ == "__main__":
    unittest.main()
