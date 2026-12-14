import unittest
from pathlib import Path

from b0.calibration import Sample, dispatches, evaluate, fit, p95, report, waits


class CalibrationTests(unittest.TestCase):
    def test_nearest_rank_and_invalid_times(self):
        self.assertEqual(p95(range(1, 20)), 19)
        self.assertEqual(p95(reversed(range(1, 21))), 19)
        for values in ([], [-1], [1.5], [True]):
            with self.assertRaises(ValueError):
                p95(values)

    def test_only_executed_batch_and_its_last_receipt(self):
        trace = dict(robots=[dict(requests=[dict(ready=t) for t in times])
                             for times in ([20, 180], [155], [300])],
                     ledger=[dict(decision=40, service=dict(start_ns=50, finish_ns=150, total_ns=100),
                                  batches=[[0, 1], [2]], pending={"0": {"window": 2}, "1": {"window": 1}})])
        self.assertEqual(list(dispatches(trace)), [Sample(2, 100, 10, 30)])

    def test_warm_fallback_envelope_floors_and_weak_sample(self):
        rows = [Sample(1, 110, 5, 10)] * 20 + [Sample(2, 100, 1, 1)]
        table = fit(rows, {s: [s * 50] for s in range(3, 7)})
        self.assertEqual(list(table["profile_ns"].values()), [110, 110, 150, 200, 250, 300])
        self.assertFalse(table["per_size"][1]["weak_sample"])
        self.assertTrue(table["per_size"][2]["weak_sample"])
        self.assertEqual(table["per_size"][3]["source"], "warm_fallback")
        self.assertIsNone(table["per_size"][3]["return_p95_ns"])
        self.assertEqual((table["planning_ns"], table["return_ns"]), (500_000, 2_000_000))

    def test_fixed_table_component_and_total_exceedance(self):
        training = [Sample(1, 10, 700_000, 1), Sample(2, 20, 1, 3_000_000)]
        table = fit(training, {s: [50] for s in range(3, 7)})
        rows = [Sample(1, 10, 700_000, 3_000_000), Sample(1, 20, 1, 1),
                Sample(2, 20, 700_001, 3_000_001)]
        metrics = evaluate(rows, table)
        self.assertEqual(metrics["all"]["over"], dict(service=1, planning=1, return_path=1, total=1))
        self.assertIsNone(metrics["per_size"][3]["rate"]["service"])
        self.assertEqual(table["profile_ns"][1], 10)

    def test_attrition_and_wait_population(self):
        rows = [dict(clients=n, wait_ns=0, client_end={"expired": 1, "complete": n - 1},
                     stats=dict(requests=7, unissued_windows=1, late=1)) for n in (3, 4, 7)]
        result = waits(rows)["all"][0]
        self.assertEqual(result["clients"], 4)
        self.assertEqual(result["misses_per_issued"], 1 / 7)
        self.assertEqual(result["on_time_per_assigned"], 6 / 8)

    @unittest.skipUnless(Path("runs/fleet_002/manifest.json").is_file(), "local fleet traces absent")
    def test_development_runs(self):
        data = report()
        self.assertEqual([r["n"] for r in data["refit"]["per_size"].values()], [485, 189, 78, 36, 49, 10])
        self.assertEqual(data["fit_001"]["per_size"][6]["n"], 1)
        self.assertEqual(data["holdout_002"]["fit_001"]["per_size"][6]["over"]["total"], 3)
        self.assertEqual(data["holdout_002"]["stage_a"]["all"]["over"]["total"], 27)
        self.assertEqual(data["holdout_002"]["fit_001"]["all"]["over"]["total"], 8)
        for ns, issued, misses in ((0, 412, 20), (5_000_000, 523, 13)):
            row = data["waits"]["pooled"]["all"][ns]
            self.assertEqual((row["assigned"], row["issued"], row["misses"]), (600, issued, misses))


if __name__ == "__main__":
    unittest.main()
