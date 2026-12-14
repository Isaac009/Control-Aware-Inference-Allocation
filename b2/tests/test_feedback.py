"""Exercise exact array checks and the boundary between observation and action drift."""

from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import unittest
from zipfile import ZipFile

import numpy as np

from b2.feedback_audit import (
    LANES, _between, _diff, _path_comparison, _reference, _sham, _tensor, _within, report,
)


def width(lanes):
    n = len(lanes)
    raw = np.asarray(lanes, dtype=np.float32).reshape(n, 1)
    actions = np.zeros((n, 10, 7), dtype=np.float64)
    meta = dict(lanes=lanes, source=list(map(str, lanes)), keys=lanes, kwargs={}, structure="t")
    return dict(meta=meta, inputs={"rng": np.zeros(2, dtype=np.uint32), "noise": raw},
                normalized=[raw.copy() for _ in range(3)],
                decoded=[actions.copy() for _ in range(3)], adapter=actions.copy())


def path():
    return [dict(key=k, actions=[[1.0]*7]*10, observation="a"*64,
                 steps=[dict(command=[1.0]*7, state="b"*64, done=False) for _ in range(5)])
            for k in range(3)]


class FeedbackTests(unittest.TestCase):
    def test_digest_and_ownership(self):
        blob = np.ones((3, 4), dtype="<f4").tobytes()
        desc = dict(file="x", shape=[3, 4], dtype="<f4", sha256=sha256(blob).hexdigest())
        stream = BytesIO()
        with ZipFile(stream, "w") as archive:
            archive.writestr("x", blob)
        with ZipFile(stream) as archive:
            used = set()
            self.assertEqual(_tensor(archive, desc, "x", used).shape, (3, 4))
            with self.assertRaises(ValueError):
                _tensor(archive, desc, "x", used)
            for change in (dict(sha256="0"*64), dict(shape=[2, 4]), dict(dtype="|O")):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    _tensor(archive, dict(desc, **change), "x", set())

    def test_exact_bytes_not_only_numeric_values(self):
        v = np.asarray([0.0], dtype=np.float64)
        self.assertFalse(_diff(v, -v)["exact"])
        self.assertEqual(_diff(v, -v)["max_abs"], 0.0)
        self.assertFalse(_diff(v, v.astype(np.float32))["exact"])
        self.assertFalse(_diff(v, v[:, None])["exact"])
        self.assertTrue(_diff(v, v.copy())["exact"])

    def test_width_projection_and_cold_call(self):
        small, large = (width(lanes) for lanes in LANES.values())
        self.assertTrue(_between(small, large)["exact"])
        large["normalized"][0][3] += 2
        large["decoded"][0][4, 0, 0] += .5
        large["inputs"]["noise"][0] += 1
        result = _between(small, large)
        self.assertEqual(result["inputs"]["max_abs"], 1)
        self.assertEqual(result["normalized"]["max_abs"], 2)
        self.assertEqual(result["decoded"]["changes"]["0"]["lanes"], [2])
        self.assertTrue(result["adapter"]["exact"])
        hist = [[{}, dict(actions=None if i%3 == 2 else [[0.0]*7]*10)] for i in range(6)]
        large["adapter"][1, 2, 4] = -.75
        check = _within(large, {"b1": hist})
        self.assertFalse(check["consistent"])
        self.assertEqual(check["decoded"]["matches"], 1)
        self.assertEqual(check["adapter"]["max_abs"], .75)
        self.assertEqual(check["historical"]["b1"]["lanes"], [0, 1, 3, 4])
        self.assertEqual(check["historical"]["b1"]["matches"], 2)

    def test_divergence_counts_only_shared_prefix_states(self):
        a = path()
        b = deepcopy(a)
        b[1]["steps"][1]["state"] = "d"*64
        b[1]["steps"][3]["command"][1] += .25
        b[1]["steps"][3]["state"] = "e"*64
        b[1]["observation"] = "b"*64
        b[2]["observation"] = "c"*64
        b[2]["actions"][0][0] += .125
        result = _path_comparison([("0-1", a, b)])
        self.assertFalse(result["exact"])
        self.assertEqual(result["differences"][0]["first_changed_command"], 8)
        self.assertEqual(result["counts"]["prefix_states"], 8)
        self.assertEqual(result["counts"]["prefix_state_changes"], 1)
        self.assertEqual(result["counts"]["prefix_observation_changes"], 1)
        self.assertEqual(result["counts"]["observation_changes"], 2)
        self.assertEqual(result["max_abs"]["commands"], .25)
        self.assertEqual(result["max_abs"]["prefix_actions"], 0)
        self.assertEqual(result["max_abs"]["actions"], .125)

    @unittest.skipUnless(Path("runs/b2_tuned_001/sham.json").is_file(), "no sham records")
    def test_sham_tape_and_source(self):
        refs = _reference()["b1_pairs_001"]
        rows = json.loads(Path("runs/b2_tuned_001/sham.json").read_bytes())
        self.assertEqual(len(_sham(rows, refs)), 6)
        for issue in ("key", "source", "short"):
            changed = deepcopy(rows)
            if issue == "key":
                changed[1]["keys"][4] += 1
            elif issue == "source":
                changed[1]["steps"][0][1]["source"] = "new"
            else:
                changed.pop()
            with self.subTest(issue=issue), self.assertRaises(ValueError):
                _sham(changed, refs)

    @unittest.skipUnless(Path("runs/b2_tuned_002/sham.json").is_file(), "no process pair")
    def test_process_pair(self):
        r = report(Path("runs/b2_tuned_001"), Path("runs/b2_tuned_002"))
        json.dumps(r, allow_nan=False)
        self.assertEqual(len(r["runs"]), 2)
        self.assertEqual(r["pairs"]["tuned"]["widths"]["6"]["inputs"]["comparisons"], 12)
        self.assertEqual(r["runs"]["b2_tuned_001"]["arrays"], 38)


if __name__ == "__main__":
    unittest.main()
