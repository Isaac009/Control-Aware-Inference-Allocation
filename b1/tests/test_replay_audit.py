import csv
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from b1 import paired_audit, replay_audit


HERE = Path(__file__).resolve().parents[2]
INPUTS = HERE/"runs/b1_pairs_001", HERE/"runs/b1_fleet_001", HERE/"paper2/b1/screen.json"
REPEAT = HERE/"runs/b1_replay_001"


class ReplayAuditTests(unittest.TestCase):
    def test_unknown_live_mismatch_and_unrelated_cases_fail(self):
        windows = [dict(w=10, observation="capture"),
                   dict(w=11, observation=replay_audit.OTHER, actions=None)]
        robot = dict(steps=[], requests=[None]*9 + [
            dict(window=10, observation="capture"), dict(window=11, observation=replay_audit.LIVE)])
        for case, side, arm, view in ((1, 1, 2, replay_audit.OTHER), (0, 0, 2, replay_audit.OTHER),
                                      (0, 1, 0, replay_audit.OTHER), (0, 1, 2, "unknown")):
            windows[1]["observation"] = view
            with self.assertRaisesRegex(ValueError, "observation"):
                replay_audit._live(dict(live_by_offset={}, live_mismatches=[]),
                                   windows, [], robot, case, 0, side, arm, True)

    def test_divergence_precedes_view(self):
        steps = [dict(command=i, state=str(i), done=False) for i in range(6)]
        robot = dict(steps=[None]*5+steps, requests=[dict(window=1, observation="a"),
                                                    dict(window=2, observation="b")])
        windows = [dict(w=1, observation="a"), dict(w=2, observation="other")]
        for first in (4, 5):
            trace = deepcopy(steps)
            trace[first]["command"] = 100
            audit = dict(live_by_offset={}, live_mismatches=[])
            if first == 4:
                replay_audit._live(audit, windows, trace, robot, 1, 0, 0, 0, False)
                self.assertEqual(audit["live_by_offset"], {"0": dict(comparisons=1, matched=1)})
            else:
                with self.assertRaisesRegex(ValueError, "observation"):
                    replay_audit._live(audit, windows, trace, robot, 1, 0, 0, 0, False)

    def test_comparison_checks_key_and_state(self):
        step = dict(command=7, state="s", done=True)
        w = dict(w=1, key=1, tick=3, observation="o", steps=[step], actions=[[7]])
        draw = dict(services=[], histories=[[w]])
        for key in ("key", "state", "command"):
            other = deepcopy(draw)
            window = other["histories"][0][0]
            (window if key == "key" else window["steps"][0])[key] = "changed"
            with self.assertRaises(ValueError):
                replay_audit._compare([draw], [other])

    @unittest.skipUnless(all(p.exists() for p in INPUTS), "local B1 archives absent")
    def test_pinned_evidence_and_strict_failure(self):
        with self.assertRaisesRegex(ValueError, "observation changed before action"):
            paired_audit.report(*INPUTS)
        result = replay_audit.report(*INPUTS)
        d = result["discrepancy"]
        self.assertEqual((d["branch_comparisons"], len(d["branch_mismatches"])), (288, 1))
        self.assertEqual(d["live_by_offset"], {
            "0": dict(comparisons=168, matched=168), "1": dict(comparisons=100, matched=92),
            "2": dict(comparisons=20, matched=20)})
        self.assertEqual(sum(x["consumed"] for x in d["live_mismatches"]), 4)
        self.assertEqual(result["diagnostic"]["status"], "not_supplied")
        omission = result["omission"]["scoring"]
        self.assertEqual(omission["coverage"]["scored"], 6)
        self.assertEqual(omission["coverage"]["assigned"], 105)
        for arm in ("primary", "secondary"):
            self.assertEqual(result["scoring"][arm]["summary"]["gain_per_assigned"],
                             omission[arm]["summary"]["gain_per_assigned"])
        if not REPEAT.exists():
            return
        full = replay_audit.report(*INPUTS, diagnostic=REPEAT)
        diagnostic = full.pop("diagnostic")
        result.pop("diagnostic")
        self.assertEqual(full, result)
        self.assertEqual(diagnostic["discrepancy"]["live_by_offset"]["1"],
                         dict(comparisons=8, matched=1))
        counts = diagnostic["comparison"]["counts"]
        self.assertEqual((counts["comparable_views"], counts["comparable_views_matched"]), (56, 48))
        self.assertEqual((counts["identical_commands"], counts["identical_outcomes"]), (0, 24))
        self.assertEqual(counts["changed_same_view_actions"], 17)
        self.assertEqual(counts["identical_terminal_flags"], 10)
        with TemporaryDirectory() as temp:
            path = Path(temp)/"rows.csv"
            paired_audit.write_csv(full, path)
            with path.open() as f:
                self.assertEqual(len(list(csv.DictReader(f))), 28)


if __name__ == "__main__":
    unittest.main()
