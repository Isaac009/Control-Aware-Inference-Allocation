"""Small synthetic action paths for the offline B0 control audit."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from b0.control_audit import TASKS, report


def episode(masked, horizon, terminal=None):
    steps, windows = [], []
    length = terminal or horizon
    for w in range((length+4)//5):
        actions = [[float(w+1)]*6 + [float(i+1)] for i in range(10)]
        rows = []
        for j in range(min(5, length-5*w)):
            t = w*5+j+1
            if masked and 31 <= t <= 38:
                source, cmd = "fallback", [0]*6 + [10]
            elif (w and j < 3) or (masked and w == 5):
                source, cmd = "old", windows[-1]["actions"][j+5]
            else:
                source, cmd = "new", actions[j]
            state = f"{'outage' if masked and t >= 29 else 'normal'}-{t}"
            rows.append(dict(t=t, source=source, command=cmd, state=state, done=t == terminal))
        windows.append(dict(w=w, actions=actions, steps=rows, key=7*w,
                            observation=f"obs-{w}", accepted=not (masked and w in (5, 6))))
        steps.extend(rows)
    controls = None
    if masked and length > 25:
        rows = deepcopy(steps[25:38])
        if length > 38:
            rows.extend(dict(t=t, source="fallback", command=[0]*6 + [10],
                             state=f"no-recovery-{t}", done=False) for t in (39, 40))
        paths = [dict(delay=d, states=deepcopy(rows), final="same")
                 for d in (None, 250_000_000, 300_000_000)]
        controls = dict(prefix=25, snapshot="origin", paths=paths)
    return dict(horizon=horizon, length=length, controls=controls, windows=windows,
                success=terminal is not None)


class ControlAuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        tasks = [dict(suite=s, task_id=i, name=name, start=5, freq=20,
                      initial="start", observation="obs-0", bddl_sha256="hash")
                 for s, i, name in TASKS]
        self.data = dict(manifest=dict(timing="injected", latch=3, masked=[5, 6], start=5),
                         tasks=tasks, reference=[episode(False, 50+i*5, 42) for i in range(4)],
                         masked=[episode(True, 50+i*5) for i in range(4)])

    def audit(self):
        for name, obj in self.data.items():
            (self.root / f"{name}.json").write_text(json.dumps(obj))
        return report(self.root)

    def test_controller_recovery_is_distinct_from_task_success(self):
        results = self.audit()
        self.assertTrue(results["passed"])
        self.assertEqual(len(results["sha256"]), 4)
        for i, task in enumerate(results["tasks"]):
            self.assertEqual(task["onset_step"], 29)
            self.assertEqual(task["first_command_difference"], 29)
            self.assertEqual(task["first_state_difference"], 29)
            self.assertEqual(task["recovery_step"], 39)
            self.assertEqual(task["fallback_steps"], list(range(31, 39)))
            self.assertEqual(task["reference"], dict(success=True, length=42))
            self.assertEqual(task["masked"], dict(success=False, length=50+i*5))

    def test_terminal_before_recovery_does_not_qualify(self):
        for t in (20, 33, 38):
            self.data["masked"][0] = episode(True, 50, t)
            self.data["reference"][0] = episode(False, 50, t)
            out = self.audit()
            self.assertFalse(out["passed"])
            self.assertFalse(out["tasks"][0]["recovery_observed"])
            self.assertTrue(out["tasks"][0]["masked"]["success"])

    def test_rejected_path_and_masked_trajectory_must_match(self):
        record = self.data["masked"][0]
        record["controls"]["paths"][1]["final"] = "wrong"
        record["controls"]["paths"][2]["states"][0]["state"] = "wrong"
        record["windows"][7]["steps"][1]["state"] = "wrong"
        detail = self.audit()["tasks"][0]["controls"]
        self.assertFalse(detail["passed"])
        self.assertFalse(detail["identical_paths"])
        self.assertFalse(detail["identical_finals"])
        self.assertFalse(detail["matches_masked_until_recovery"])

    def test_outage_acceptance_command_and_source(self):
        record = self.data["masked"][0]
        bad = record["windows"][6]
        for key, value in (("command", [0]*7), ("source", "old"), ("t", 32), ("done", True)):
            old = bad["steps"][0][key]
            bad["steps"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.audit()
            bad["steps"][0][key] = old
        bad["accepted"] = True
        with self.assertRaises(ValueError):
            self.audit()

    def test_key_and_unexecuted_prefix_actions_are_paired(self):
        self.data["masked"][0]["windows"][8]["key"] += 1
        self.data["masked"][0]["windows"][5]["actions"][9][2] = 77
        task = self.audit()["tasks"][0]
        self.assertFalse(task["paired_keys"])
        self.assertFalse(task["prefix_match"])
        self.assertFalse(task["passed"])

    def test_missing_episode_and_truncated_control(self):
        self.data["masked"][0]["controls"]["paths"][1]["states"].pop()
        with self.assertRaises(ValueError):
            self.audit()
        self.data["reference"].pop()
        with self.assertRaises(ValueError):
            self.audit()

    def test_observation_must_belong_to_assigned_task(self):
        self.data["tasks"][0]["observation"] = "another task"
        with self.assertRaises(ValueError):
            self.audit()


if __name__ == "__main__":
    unittest.main()
