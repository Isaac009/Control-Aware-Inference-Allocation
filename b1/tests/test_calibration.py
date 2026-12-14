import json
from pathlib import Path
import unittest

from b0.calibration import Sample
from b1.calibration import ROOT, choose, dispatches, report, selected


def trial(mode, issued, missed=0, denied=0):
    return dict(clients=4, phase="sync", mode=mode,
                stats=dict(requests=issued, missed=missed, denied=denied))


class CalibrationTests(unittest.TestCase):
    def test_skip_supersession_and_only_denials(self):
        row = dict(ledger=[
            dict(kind="superseded"),
            dict(kind="decision", batches=[], denied=["0"]),
            dict(kind="decision", decision=80, batches=[["0", "1"], ["2"]],
                 pending={"0": {"window": 2}, "1": {"window": 1}},
                 service=dict(start_ns=100, finish_ns=220, total_ns=120))],
            robots=[dict(requests=[dict(ready=t) for t in times])
                    for times in ([70, 228], [225], [500])])
        self.assertEqual(list(dispatches(row)), [Sample(2, 120, 20, 8)])

    def test_weighted_by_issued_not_mean_of_rates(self):
        modes, counts = choose([trial("fixed", 1, 1), trial("fixed", 99, 0, 1),
                                trial("calendar", 50, 1), trial("calendar", 50, 2)])
        self.assertEqual(modes, {"4_sync": "fixed"})
        self.assertEqual(selected(counts, modes), dict(issued=100, missed=1, denied=1,
                                                       missed_or_denied=2, rate=.02))

    def test_ties_and_missing_exposure(self):
        self.assertEqual(choose([trial("calendar", 10, 2), trial("fixed", 5, 0, 1)])[0],
                         {"4_sync": "fixed"})
        self.assertEqual(choose([trial("calendar", 11, 2), trial("fixed", 5, 0, 1)])[0],
                         {"4_sync": "calendar"})
        for extra in ([], [trial("calendar", 0)]):
            with self.assertRaises(ValueError):
                choose([trial("fixed", 5)] + extra)

    @unittest.skipUnless((ROOT/"manifest.json").is_file(), "local B0 cohort absent")
    def test_audited_cohort(self):
        result = report()
        archived = json.loads(Path("paper2/b0/fleet.json").read_bytes())
        self.assertEqual(result["sha256"], archived["sha256"])
        self.assertEqual([r["n"] for r in result["per_size"].values()], [117, 352, 145, 146, 86, 60])
        self.assertEqual(result["coverage"]["b0"]["all"]["over"]["total"], 182)
        self.assertEqual(result["coverage"]["pooled"]["all"]["over"]["total"], 37)
        self.assertEqual(result["selected"]["pooled"]["missed_or_denied"], 117)
        self.assertEqual(set(result["block_tables"]), {"0", "1"})
        self.assertEqual(result["block_modes"]["0"]["5_spread"], "fixed")
        self.assertEqual(result["block_modes"]["1"]["5_spread"], "calendar")
        self.assertEqual(result["modes"]["5_spread"], "calendar")


if __name__ == "__main__":
    unittest.main()
