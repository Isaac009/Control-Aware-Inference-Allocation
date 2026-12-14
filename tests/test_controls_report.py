import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from caia.controls_report import TASKS, audit, report


def fixture(index=0):
    suite, task_id, name = TASKS[index]
    trials = []
    for delay, tick in ((75, 2), (75, 2), (85, 2), (125, 3)):
        rows = [dict(i=i, command=[0.04 if i >= tick else 0.0] + [0.0] * 5 + [-1],
                     done=False, state=f"{i}-{int(i >= tick)}",
                     simulation_time_s=1.05 + 0.05 * i,
                     step_ns=((48 + index) if i == 4 else i + 1) * 1_000_000)
                for i in range(5)]
        trials.append(dict(delay_ms=delay, tick=tick, trace=rows, final=str(tick)))
    meta = dict(suite=suite, task_id=task_id, name=name, start=0, freq=20,
                prompt=name, bddl_sha256="bddl", initial="initial", observation="obs")
    return dict(task=meta, source="initial", trials=trials, replay=True,
                sham=True, first_divergence=2, changed_at_expected_tick=True)


class ControlReportTests(unittest.TestCase):
    def test_aggregate_and_missing(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "manifest.json").write_text(json.dumps(
                dict(clock="monotonic_ns", settings={"MUJOCO_GL": "fake"})))
            for i in range(4):
                (root / f"control_{i}.json").write_text(json.dumps(fixture(i)))
            result = report(root)
            self.assertEqual(result["renderer"], "fake")
            self.assertTrue(result["controls_ok"])
            self.assertEqual(result["all"]["simulation_delta"]["n"], 64)
            self.assertEqual(result["all"]["steps"], 80)
            self.assertEqual(result["all"]["rendered_step"], {
                "n": 16, "min_ms": 48, "max_ms": 51, "at_or_over_period": 8})
            self.assertEqual(result["tasks"][1]["rendered_step"]["max_ms"], 49)
            self.assertEqual(len(result["sha256"]), 5)
            (root / "control_2.json").unlink()
            with self.assertRaises(ValueError):
                report(root)

    def test_incomplete_records(self):
        for key, value in (("tick", 1), ("trace", []), ("final", "")):
            record = fixture()
            record["trials"][2][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit(record, TASKS[0])

    def test_recomputes_all_paths_and_commands(self):
        for j in range(4):
            record = fixture()
            record["trials"][j]["trace"][1]["state"] = "modified"
            result = audit(record, TASKS[0])
            self.assertFalse(result["controls_ok"])
            self.assertFalse(result["reported_flags_match"])
        record = fixture()
        record["trials"][3]["trace"][2]["command"][0] = 0.04
        self.assertFalse(audit(record, TASKS[0])["controls_ok"])

    def test_rejects_clock_or_final_mismatch(self):
        record = fixture()
        record["trials"][0]["trace"][4]["simulation_time_s"] += 0.002
        self.assertFalse(audit(record, TASKS[0])["clock_ok"])
        record = fixture()
        record["trials"][2]["final"] = "modified"
        self.assertFalse(audit(record, TASKS[0])["sham"])
        for row in record["trials"][1]["trace"]:
            row["simulation_time_s"] += 0.5
        self.assertFalse(audit(record, TASKS[0])["restored_time_ok"])


if __name__ == "__main__":
    unittest.main()
