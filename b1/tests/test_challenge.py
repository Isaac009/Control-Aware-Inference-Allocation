"""Synthetic paired challenge data. Timing fixtures do not measure a policy."""

from contextlib import nullcontext
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from b0.tests.test_fleet_audit import MS, START
from b1.challenge_audit import PERIOD, TTL, _census, _rates, _thresholds, report, write_csv
from b1.tests.test_fleet_audit import roster, trace


def trial(b, phase, version, order):
    base = START + order * 10*TTL
    offsets = ([0]*3+[PERIOD]*3 if phase == "groups" else [i*TTL//6 for i in range(6)])
    row = dict(base=base, block=b, phase=phase, mode="fixed", version=version, order=order,
               offsets=offsets, initial=trace()["initial"]*6, robots=[], ledger=[])
    # Each robot terminates after its first request. The denials arrive later.
    for i, offset in enumerate(offsets):
        start = base+offset
        cap = start+TTL
        client = trace()["robots"][0]
        steps = client["steps"][:6]
        for step in steps:
            for k in ("tick", "begin", "end"):
                step[k] += start-START
        steps[-1]["done"] = True
        h = dict(robot=i, window=1, key=10*b+i, capture=cap, observed=cap, sent=cap+MS,
                 observation="obs")
        request = dict(**h, ready=cap+242*MS, actions=None, used=None, installed=False)
        row["robots"].append(dict(robot=i, start=start, steps=steps, requests=[request],
                                  terminal=True))
        if i == 0 or offset != offsets[i-1]:
            row["ledger"].append(dict(kind="decision", decision=cap+240*MS,
                                      sent=cap+241*MS, pending={}, denied=[], batches=[]))
        event = row["ledger"][-1]
        event["pending"][str(i)] = dict(h, enqueued=cap+2*MS)
        event["denied"].append(str(i))
    return row


def cohort():
    refit = (Path(__file__).resolve().parents[2]/"paper2/b1/refit.json").read_bytes()
    table = json.loads(refit)
    files = {"refit.json": table, "manifest.json": dict(
        windows=48, clock="monotonic_ns", profiles=table["profiles"], modes=table["modes"],
        input_hashes={"refit.json": sha256(refit).hexdigest()})}
    for b in (3, 4, 5):
        files[f"clients_{b}.json"] = roster(b)
        for j, phase in enumerate(("spread", "groups")):
            for v, version in enumerate(("original", "updated")):
                name = f"b{b}_n6_{phase}_{version}.json"
                files[name] = trial(b, phase, version, (b+j+v)%2)

    def read_bytes(path):
        return refit if path.name == "refit.json" else json.dumps(files[path.name]).encode()
    return files, read_bytes


class ChallengeAuditTests(unittest.TestCase):
    def test_matched_arms_early_exit_and_csv(self):
        _, read = cohort()
        with patch.object(Path, "read_bytes", read):
            result = report(Path("fixture"))
        json.dumps(result, sort_keys=True, allow_nan=False)
        self.assertEqual(len(result["paired"]), 6)
        self.assertEqual(result["paired"]["b3_n6_spread"]["first_version"], "updated")
        for w in result["by_version"].values():
            self.assertEqual(w["stats"]["assigned"], 36*48)
            self.assertEqual(w["stats"]["unissued"], 36*47)
            self.assertEqual(w["stats"]["early_terminals"], 36)
            self.assertEqual(w["rates"]["missed_or_denied_per_assigned"], 1/48)
            self.assertEqual(w["rates"]["missed_or_denied_per_issued"], 1)
            self.assertEqual(w["opportunities"]["decisions"], 0)
            self.assertEqual(w["opportunities"]["no_choice"], 6)
            self.assertEqual(w["streaks"]["right_censored_by_length"], {1: 36})
            self.assertEqual(w["streaks"]["longest_observed"], 1)
        self.assertEqual(result["updated_minus_original"]["stats"]["denied"], 0)
        stream = StringIO()
        with patch.object(Path, "open", return_value=nullcontext(stream)):
            write_csv(result, "unused.csv")
        rows = list(csv.DictReader(StringIO(stream.getvalue())))
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[0]["first_cue"], "")
        self.assertEqual(rows[0]["assigned"], "288")

    def test_reject_wrong_order_profile_noise_or_clock(self):
        for problem in ("order", "profile", "noise", "clock", "initial"):
            files, read = cohort()
            row = files["b3_n6_spread_original.json"]
            if problem == "order":
                row["order"] = 0
            elif problem == "profile":
                files["manifest.json"]["profiles"]["updated"]["planning_ns"] += 1
            elif problem == "noise":
                row["robots"][0]["requests"][0]["key"] += 1
                row["ledger"][0]["pending"]["0"]["key"] += 1
            elif problem == "initial":
                row["initial"][0][9][0] += 1
            else:
                row["base"] = START
            with self.subTest(problem=problem), patch.object(Path, "read_bytes", read):
                with self.assertRaises(ValueError):
                    report(Path("fixture"))

    def test_pre_exit_first_cue_and_strict_deadline(self):
        profile = dict(planning_ns=0, return_ns=0,
                       profile_ns={str(i): (100 if i == 1 else 150)*MS for i in range(1, 7)})
        # The later robot carries the cue. If both were to fit, the other budget
        # must be strictly below the 130 ms remaining at this queue.
        row = dict(initial=[], robots=[], ledger=[])
        for i in range(2):
            row["initial"].append([[0]*7 for _ in range(10)])
            steps = [dict(command=[0]*7, end=1, mask=i) for _ in range(5)]
            row["robots"].append(dict(steps=steps, requests=[dict(capture=1000)]))
        q = {str(i): dict(capture=1000, window=1, enqueued=1001+i) for i in range(2)}
        now = 1000+120*MS
        row["ledger"] = [dict(kind="decision", decision=now, pending=q, batches=[["0"]])]
        info = dict(first_exit_ns=now+1, stats=dict(decisions_before_first_exit=1,
                                                   served=1, dispatches=1))
        opts, first, crossings = _census(row, info, profile, {1: 130*MS, 2: 130*MS})
        self.assertEqual((opts["redirect_decisions"], opts["first_B"]), (1, 1))
        self.assertEqual(first["cue"], "B")
        self.assertFalse(first["other_budget_fits_all"])
        self.assertEqual(crossings["outside_other_budget"], 1)
        row["robots"].reverse()
        opts, first, _ = _census(row, info, profile, {1: 100*MS, 2: 130*MS-1})
        self.assertTrue(first["other_budget_fits_all"])
        self.assertEqual((opts["first_A"], opts["first_B"]), (1, 0))

    def test_zero_issued_and_threshold_ticks(self):
        stats = dict(missed=0, denied=0, missed_or_denied=0, on_time=0, issued=0,
                     unissued=48, assigned=48, robot_steps=1, overruns=0)
        self.assertIsNone(_rates(stats)["missed_or_denied_per_issued"])
        table = _thresholds({1: 2*PERIOD, 2: TTL-PERIOD, 3: TTL})
        self.assertEqual(table[1]["earliest_tick"], 3)
        self.assertEqual(table[2]["max_feasible_age_ns"], PERIOD-1)
        self.assertEqual(table[2]["slack_after_one_tick_ns"], 0)
        self.assertIsNone(table[3]["earliest_tick"])


if __name__ == "__main__":
    unittest.main()
