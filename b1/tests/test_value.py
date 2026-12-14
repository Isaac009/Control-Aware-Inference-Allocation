"""B1 scoring checks with synthetic binary completions only."""

import json
import unittest

from b1.value import score


A = [1, 0, 0, 0, 0, 0]
B = [0, 0, 0, 1, 0, 0]
TIE = [1, 1, 1, 0, 0, 0]


def pair(name, block=0, **kwargs):
    row = dict(name=name, block=block, tasks=["milk", "drawer"], ids=[0, 1],
               ticks=[5, 4], cue="B", cue_type="contact", outcomes=[B]*4)
    row.update(kwargs)
    return row


def census(pairs):
    return [dict(name=p["name"], cue=p["cue"]) for p in pairs]


class ScoreTests(unittest.TestCase):
    def test_denial_lengths_grant_orientation_and_terminal_counts(self):
        # Switching to B gains two completions under isolated denial and
        # nothing under sustained denial. Each effect uses the same grant.
        p = pair("x", outcomes=[[0, 1, 0, 1, 0, 1]]*4)
        result = score([p], census([p]), 5)
        first, second = result["primary"], result["secondary"]
        self.assertEqual(first["ledger"]["pairs"][0]["edf"], [0]*4)
        self.assertEqual(first["ledger"]["pairs"][0]["alternative"], [2]*4)
        self.assertEqual(first["ledger"]["pairs"][0]["grants"]["A"]["spoils"], 4)
        self.assertEqual(first["ledger"]["pairs"][0]["grants"]["B"]["rescues"], 4)
        self.assertEqual(first["rules"]["cue"]["wins"], 4)
        self.assertEqual(first["rules"]["cue"]["robot_rescues"], 8)
        self.assertEqual(first["rules"]["cue"]["robot_spoils"], 0)
        self.assertEqual(first["summary"]["gain_per_assigned"], 2/5)
        self.assertEqual(second["rules"]["cue"]["ties"], 4)
        self.assertEqual(second["summary"]["gain_per_assigned"], 0)
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))

    def test_primary_and_stress_never_pooled(self):
        pairs = [pair(str(i), block=i, outcomes=[[0, 0, 0, 1, 1, 0]]*4) for i in (0, 1)]
        result = score(pairs, census(pairs), 10)
        self.assertEqual(result["primary"]["summary"]["repeat_blocks"], [])
        self.assertFalse(result["primary"]["summary"]["lower_meets_threshold"])
        self.assertTrue(result["secondary"]["summary"]["replicated_across_blocks"])
        self.assertEqual(result["secondary"]["summary"]["gain_per_assigned"], 0.2)

    def test_no_switch_and_missing_bounds(self):
        pairs = [pair("x"), pair("y", cue="A")]
        trials = census(pairs) + [dict(name="z", cue="B"), dict(name="w", cue="A")]
        trials += [dict(name=str(i), cue=None) for i in range(17)]
        result = score(pairs, trials)
        c = result["coverage"]
        self.assertEqual((c["trials"], c["eligible"], c["no_opportunity"]), (21, 4, 17))
        self.assertEqual(c["missing_disagreements"], ["z"])
        self.assertEqual(c["unscored"], ["z", "w"])
        s = result["primary"]["summary"]
        self.assertEqual(s["mean_cue_gain"], 0.5)
        self.assertEqual(s["total_cue_gain"], 1)
        self.assertIsNone(s["gain_per_assigned"])
        self.assertEqual(s["bounds_per_assigned"], [-1/105, 3/105])
        self.assertEqual(s["ceiling_per_assigned"], 4/105)
        self.assertEqual(result["primary"]["rules"]["cue"]["ties"], 4)

    def test_no_opportunities_and_unscored_no_switch(self):
        trials = [dict(name=str(i), cue=None) for i in range(21)]
        result = score([], trials)
        self.assertIsNone(result["primary"]["summary"]["mean_cue_gain"])
        self.assertEqual(result["primary"]["summary"]["bounds_per_assigned"], [0, 0])
        self.assertFalse(result["primary"]["summary"]["beats_scored_alternatives"])
        trials[0]["cue"] = "A"
        self.assertEqual(score([], trials)["primary"]["summary"]["gain_per_assigned"], 0)
        trials[0]["cue"] = "B"
        self.assertEqual(score([], trials)["primary"]["summary"]["bounds_per_assigned"],
                         [-2/105, 2/105])

    def test_threshold_is_per_assignment_and_replication_is_by_block(self):
        pairs = [pair("x"), pair("y"), pair("z", block=1, outcomes=[A, B, B, B])]
        trials = census(pairs) + [dict(name=str(i), cue=None) for i in range(18)]
        r = score(pairs, trials)["primary"]
        self.assertEqual(r["summary"]["repeat_cases"], 2)
        self.assertEqual(r["summary"]["repeat_blocks"], [0])
        self.assertFalse(r["summary"]["replicated_across_blocks"])
        self.assertTrue(r["summary"]["lower_meets_threshold"])
        self.assertEqual(r["cases"][2]["cue_half_gains"], [0, 1])
        self.assertEqual(r["ledger"]["pairs"][2]["held_out_recipients"], ["B", "A"])
        one = census(pairs[:1]) + [dict(name=str(i), cue=None) for i in range(20)]
        self.assertFalse(score(pairs[:1], one)["primary"]["summary"]["lower_meets_threshold"])

    def test_other_block_task_effects_and_alternatives(self):
        # Both block-0 trials favor EDF. Only block 1 may inform their task rule.
        pairs = [pair("x", ids=[2, 1], ticks=[4, 4], outcomes=[A]*4),
                 pair("y", outcomes=[A]*4), pair("z", 1, tasks=["drawer", "milk"],
                                                outcomes=[A]*4)]
        result = score(pairs, census(pairs), 15)["primary"]
        x, y, z = result["cases"]
        self.assertEqual(x["task_effects"], [0, 1])
        self.assertEqual(x["task_support"], [1, 1])
        self.assertEqual(z["task_support"], [2, 2])
        self.assertEqual(x["recipients"], dict(edf="A", cue="B", earlier_tick="A",
                                               lower_id="B", task_only="B"))
        self.assertEqual(y["recipients"]["earlier_tick"], "B")
        self.assertEqual(z["recipients"]["task_only"], "B")
        self.assertTrue(result["summary"]["task_support_complete"])
        self.assertEqual(result["summary"]["cue_minus_alternatives"]["task_only"], 0)
        self.assertEqual(result["summary"]["repeat_harms"], 3)

    def test_task_abstains_without_both_tasks_or_on_tie(self):
        pairs = [pair("x"), pair("y", 1, tasks=["plate", "drawer"])]
        r = score(pairs, census(pairs), 10)["primary"]
        self.assertEqual(r["cases"][0]["task_effects"], [None, 1])
        self.assertEqual(r["rules"]["task_only"]["switches"], 0)
        self.assertFalse(r["summary"]["task_support_complete"])
        pairs[1] = pair("y", 1, outcomes=[TIE]*4)
        r = score(pairs, census(pairs), 10)["primary"]
        self.assertEqual(r["cases"][0]["task_effects"], [0, 0])
        self.assertEqual(r["cases"][0]["recipients"]["task_only"], "A")

    def test_subgroups_include_overlap_and_separate_tick_ties(self):
        pairs = [pair("x", cue_type="both", ticks=[4, 4]),
                 pair("y", cue_type="reachable", outcomes=[A]*4)]
        r = score(pairs, census(pairs), 10)["primary"]["subgroups"]
        self.assertEqual(r["contact"]["n"], 1)
        self.assertEqual(r["reachable"]["n"], 2)
        self.assertEqual(r["reachable_only"]["mean_gain"], -1)
        self.assertEqual(r["both"]["mean_gain"], 1)
        self.assertEqual(r["equal_ticks"]["mean_gain"], 1)
        self.assertIsNone(r["contact_only"]["mean_gain"])

    def test_reject_inconsistent_or_missing_records(self):
        p = pair("x")
        for changes in (dict(block=-1), dict(block=True), dict(ids=[2, 2]),
                        dict(ticks=[0, 1]), dict(ticks=[3, 6]), dict(tasks=["x"]),
                        dict(cue_type="unknown"), dict(cue_type="both", ticks=[5, 5]),
                        dict(outcomes=[B]*3),
                        dict(outcomes=[[0, 1, 0, 1, 0, None]]*4), dict(outcomes=[[1]]*4)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                score([{**p, **changes}], census([p]), 5)
        for pairs, trials, n in (([p], census([p]), 105), ([p, p], census([p]), 5),
                                 ([p], census([p, p]), 5), ([p], [dict(name="x")], 5),
                                 ([p], [dict(name="x", cue="A")], 5),
                                 ([p], [dict(name="y", cue="B")], 5), ([], [], 0)):
            with self.subTest(trials=trials), self.assertRaises(ValueError):
                score(pairs, trials, n)
        too_many = [pair(str(i)) for i in range(9)]
        with self.assertRaises(ValueError):
            score(too_many, census(too_many), 45)


if __name__ == "__main__":
    unittest.main()
