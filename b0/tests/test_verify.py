"""Cross-check the subset oracle against explicit ordered partitions."""

from itertools import permutations
from random import Random
import unittest

from b0.verify import optimum, substitutions


def all_plans(deadlines):
    """All orders of all admitted subsets with every placement of batch cuts."""
    yield ()
    for n in range(1, len(deadlines) + 1):
        for order in permutations(deadlines, n):
            for cuts in range(1 << (n - 1)):
                starts = [0] + [i for i in range(1, n) if cuts & (1 << (i - 1))]
                yield tuple(order[i:j] for i, j in zip(starts, starts[1:] + [n]))


def score(plan, deadlines, durations):
    service = 0
    for batch in plan:
        service += durations[len(batch)]
        if any(service >= deadlines[q] for q in batch):
            return None
    return -sum(map(len, plan)), service


class VerifyTests(unittest.TestCase):
    def test_empty_expired_and_exact_cutoff(self):
        self.assertEqual(optimum({}, 0, {}), (0, 0))
        self.assertEqual(substitutions([], {}, 0, {}), set())
        args = (100, {1: 4, 2: 7}, 3, 1)
        self.assertEqual(optimum({"expired": 10, "exact": 108}, *args), (0, 0))
        self.assertEqual(optimum({"expired": 10, "valid": 109}, *args), (1, 4))
        with self.assertRaises(ValueError):
            substitutions([[1]], {1: 108}, *args)

    def test_overheads_are_not_cumulative_per_batch(self):
        # Ready at 12 and 15. A joint batch would miss the first deadline.
        args = ({0: 13, 1: 16}, 6, {1: 3, 2: 5}, 2, 1)
        self.assertEqual(optimum(*args), (2, 6))
        self.assertEqual(substitutions([[0], [1]], *args), set())

    def test_optimal_denials_can_skip_earlier_deadlines(self):
        args = ({"x": 4, "y": 6, "a": 9, "b": 9, "c": 9}, 0,
                {1: 4, 2: 7, 3: 11, 4: 15, 5: 18})
        self.assertEqual(optimum(*args), (2, 7))
        self.assertEqual(substitutions([["a", "b"]], *args), {("a", "c"), ("b", "c")})
        self.assertEqual(substitutions([["c", "a"]], *args), {("c", "b"), ("a", "b")})

    def test_substitution_preserves_batch_position(self):
        args = ({"first": 5, "second": 12, "third": 12, "out": 11}, 0,
                {1: 4, 2: 7, 3: 11, 4: 17})
        self.assertEqual(optimum(*args), (3, 11))
        self.assertEqual(substitutions([["first"], ["second", "third"]], *args),
                         {("first", "out")})

    def test_reject_invalid_infeasible_or_suboptimal_plans(self):
        args = ({"a": 10, "b": 10}, 0, {1: 4, 2: 7})
        for plan in ([[]], [["a", "x"]], [["a", "a"]], [["b"]], [["a"], ["b"]]):
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                substitutions(plan, *args)
        for profile in ({1: 3}, {1: 3, 2: False}, {1: -3, 2: 9}):
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                optimum(args[0], 0, profile)
        for tail in (-1, 1.5):
            with self.assertRaises(ValueError):
                optimum(*args, tail_ns=tail)

    def test_eight_clients(self):
        self.assertEqual(optimum(dict.fromkeys(range(8), 64), 0,
                                 {k: 8*k for k in range(1, 9)}), (7, 56))

    def test_compare_to_brute_force_including_nonmonotone_profiles(self):
        rng = Random(171)
        for n in range(1, 6):
            profiles = range(1, n + 1)
            for _ in range(8):
                deadlines = {i: rng.randrange(3, 28) for i in range(n)}
                durations = {i: rng.randrange(1, 20) for i in profiles}
                scored = [(s, plan) for plan in all_plans(deadlines)
                          if (s := score(plan, deadlines, durations)) is not None]
                (negative_count, best_time), witness = min(scored)
                args = (deadlines, 0, durations)
                self.assertEqual(optimum(*args), (-negative_count, best_time))
                admitted = {i for batch in witness for i in batch}
                replacements = set()
                for a in admitted:
                    for b in set(deadlines) - admitted:
                        changed = [[b if i == a else i for i in row] for row in witness]
                        if score(changed, deadlines, durations) is not None:
                            replacements.add((a, b))
                self.assertEqual(substitutions(witness, *args), replacements)


if __name__ == "__main__":
    unittest.main()
