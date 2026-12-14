"""Synthetic paired completions only."""

import json
import unittest

from b0.value import score


A = [1, 0, 0, 0]
B = [0, 0, 1, 0]
TIE = [1, 1, 0, 0]


def trial(name, outcomes, tasks=("drawer", "milk")):
    return dict(name=name, tasks=list(tasks), outcomes=outcomes)


class ValueTests(unittest.TestCase):
    def test_no_opportunities_is_not_zero_effect(self):
        result = score([])
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["reason"], "no_opportunities")
        self.assertEqual(result["summary"]["n_draws"], 0)
        self.assertIsNone(result["summary"]["mean_held_out_gain_over_edf"])
        self.assertIsNone(result["summary"]["mean_alternative_minus_edf"])
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))

    def test_grant_direction_rescues_and_spoils(self):
        draws = [[0, 1, 1, 0], [1, 0, 0, 1], [1, 1, 1, 0], [0, 1, 0, 0]]
        r = score([trial("x", draws)])["pairs"][0]
        self.assertEqual(r["grants"]["A"], dict(granted=2, denied=3, rescues=1,
                                              spoils=2, effect=-0.25))
        self.assertEqual(r["grants"]["B"], dict(granted=2, denied=1, rescues=2,
                                              spoils=1, effect=0.25))
        self.assertEqual(r["edf"], [0, 2, 1, 0])
        self.assertEqual(r["alternative"], [2, 0, 2, 1])
        self.assertEqual(r["alternative_minus_edf"], [2, -2, 1, 1])
        self.assertEqual(r["mean_alternative_minus_edf"], 0.5)

    def test_tie_chooses_deadline_only_in_opposite_half(self):
        result = score([trial("x", [A, B, B, TIE])])
        r = result["pairs"][0]
        self.assertEqual(r["half_preferences"], ["tie", "B"])
        self.assertEqual(r["held_out_recipients"], ["B", "A"])
        self.assertEqual(r["held_out_gains"], [-1, 1, 0, 0])
        self.assertIsNone(r["stable_recipient"])
        self.assertEqual(result["summary"]["draw_ties"], 1)
        self.assertEqual(result["summary"]["half_ties"], 1)
        self.assertEqual(result["summary"]["pair_ties"], 0)

    def test_opposing_halves_can_have_negative_held_out_gain(self):
        result = score([trial("x", [B, B, A, A]), trial("y", [TIE]*4)])
        r = result["pairs"][0]
        self.assertEqual(r["held_out_recipients"], ["A", "B"])
        self.assertEqual(r["mean_held_out_gain_over_edf"], -0.5)
        self.assertIsNone(r["stable_recipient"])
        s = result["summary"]
        self.assertEqual(s["opposite_halves"], 1)
        self.assertEqual(s["mean_held_out_gain_over_edf"], -0.25)
        self.assertEqual((s["n_pairs"], s["n_draws"], s["pair_ties"]), (2, 8, 2))

    def test_same_unordered_tasks_and_different_strict_winners(self):
        # Both trials prefer the non-EDF robot. The winning task changed.
        result = score([trial("x", [B]*4), trial("y", [B]*4, ("milk", "drawer"))])
        self.assertEqual(result["status"], "screen_signal")
        self.assertEqual(result["summary"]["mean_held_out_gain_over_edf"], 1)
        self.assertEqual(result["shifts"], [
            dict(tasks=["drawer", "milk"], trials=["x", "y"],
                 preferred_tasks=["milk", "drawer"])])
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))

    def test_label_swap_tie_unrelated_tasks_and_one_trial_are_insufficient(self):
        first = trial("x", [B]*4)
        for more in ([], [trial("y", [A]*4, ("milk", "drawer"))],
                     [trial("y", [A, A, A, B])], [trial("y", [A]*4, ("plate", "milk"))]):
            with self.subTest(more=more):
                result = score([first] + more)
                self.assertEqual(result["status"], "inconclusive")
                self.assertEqual(result["shifts"], [])
        tasks = ["drawer", "drawer"]
        self.assertFalse(score([trial("x", [B]*4, tasks),
                                trial("y", [A]*4, tasks)])["shifts"])

    def test_no_positive_gain_even_with_shift(self):
        result = score([trial("x", [A]*4), trial("y", [A]*4, ("milk", "drawer"))])
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["reason"], "nonpositive_held_out_gain")
        self.assertEqual(result["summary"]["stable_a"], 2)
        self.assertEqual(result["summary"]["n_shifts"], 1)

    def test_invalid_or_incomplete_inputs_cannot_silently_drop_draws(self):
        x = trial("x", [A]*4)
        for rows in ([x, x], [{}], [trial("", [A]*4)], [trial("x", [A]*4, ("one",))],
                     [trial("x", [A]*3)], [trial("x", [A]*5)], [trial("x", [[0]]*4)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                score(rows)
        for bad in (-1, 2, None, 0.5, "1", float("nan")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                score([trial("x", [A, A, A, [1, bad, 0, 0]])])


if __name__ == "__main__":
    unittest.main()
