from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import unittest

import numpy as np

from b2 import observe, observe_audit


HERE = Path(__file__).resolve().parents[2]
FLEET = HERE/"runs/b1_fleet_001"
RUN = HERE/"runs/b2_observe_001"


class ObserveTests(unittest.TestCase):
    def test_pixel_gap_avoids_wraparound(self):
        a = np.zeros((3, 4, 3), np.uint8)
        b = a.copy()
        b[2, 1] = [1, 255, 0]
        result = observe.delta(a, b)
        self.assertEqual(result["max_abs"], 255)
        self.assertEqual(result["changed_pixels"], 1)
        self.assertEqual(result["changed"], 2)
        self.assertEqual(result["examples"][0], dict(index=[2, 1, 0], values=[0, 1]))
        self.assertIsNone(observe.delta(a.ravel(), b.ravel())["changed_pixels"])
        with self.assertRaises(ValueError):
            observe.delta(a, b.astype(np.float64))

    def test_component_census_and_numeric_validation(self):
        hashes = ["a"*64, "b"*64]
        images = [np.zeros((3, 4, 3), np.uint8) for _ in hashes]
        images[-1][0, 0] = [1, 0, 0]
        rows = [dict(captures={w: dict(components={"camera": h}) for w in ("10", "11")})
                for h in hashes]
        info = observe.summarize([dict(runs=[dict(trials=rows)])], dict(zip(hashes, images)))
        camera = info["10"]["camera"]
        observe_audit.check_component(camera, hashes)
        with self.assertRaises(ValueError):
            observe_audit.check_component(dict(camera, comparisons=[]), hashes)
        camera["comparisons"][0]["changed_pixels"] = 0
        with self.assertRaises(ValueError):
            observe_audit.check_component(camera, hashes)

    @unittest.skipUnless(FLEET.exists(), "B1 inputs are local archives")
    def test_paths_and_failure_modes(self):
        meta = json.loads((FLEET/"manifest.json").read_bytes())
        roster = json.loads((FLEET/"clients_1.json").read_bytes())[2]
        robot = json.loads((FLEET/observe.TRIAL).read_bytes())["robots"][2]
        live = [x["observation"] for x in robot["requests"][:11]]
        meta.update(routes=list(observe.ROUTES), repeats=observe.REPEATS, workers=3,
                    roster=roster, inputs=observe.SOURCES, live=live, acquisition="test")
        trace = observe.digest([{k: x[k] for k in observe.STEPS} for x in robot["steps"][:55]])
        fields = ["raw/agentview_image", "policy/observation/image", "policy/observation/wrist_image",
                  "policy/observation/state"]
        prompt = sha256(roster["prompt"].encode()).hexdigest()
        captures = {w: dict(components=dict.fromkeys(fields, "a"*64), state=s,
                            observation=live[int(w)-1], prompt=prompt)
                    for w, s in observe_audit.STATES.items()}
        workers = []
        for i in range(3):
            modes = observe.ROUTES[i:] + observe.ROUTES[:i]
            runs = []
            for mode in modes:
                trials = [dict(draw=j, views=live[:9] if mode == "fleet" else None,
                               trace=trace, captures=deepcopy(captures)) for j in range(4)]
                runs.append(dict(mode=mode, trials=trials,
                                 reset_source=("d" if mode == "snapshot" else "e")*64))
            workers.append(dict(worker=i, pid=i+1, runs=runs))
        arrays = {"a"*64: np.zeros((1, 1, 3), np.uint8), "b"*64: np.ones((1, 1, 3), np.uint8)}
        data = dict(workers=workers, components=observe.summarize(workers, arrays))
        self.assertTrue(observe_audit.audit(meta, data)["exact_observation_replay"])
        trial = workers[0]["runs"][0]["trials"][0]
        view = trial["captures"]["11"]
        view["components"]["policy/observation/image"] = "b"*64
        view["observation"] = "f"*64
        data["components"] = observe.summarize(workers, arrays)
        result = observe_audit.audit(meta, data)
        self.assertFalse(result["exact_observation_replay"])
        self.assertEqual(result["windows"]["11"]["match_live"], 35)
        self.assertEqual(result["windows"]["11"]["changed_components"], ["policy/observation/image"])
        for node, key, value in [(trial, "trace", "other"), (view, "state", "wrong"),
                                 (trial, "draw", 1), (workers[1], "pid", 1),
                                 (view, "observation", live[10])]:
            with self.subTest(key=key):
                previous, node[key] = node[key], value
                with self.assertRaises(ValueError):
                    observe_audit.audit(meta, data)
                node[key] = previous

    @unittest.skipUnless((RUN/"observations.json").exists(), "B2 local archive absent")
    def test_local_run(self):
        result = observe_audit.report(RUN)
        self.assertEqual(result["paths"], 36)
        self.assertEqual(result["prefix_windows_1_to_9"]["compared"], 108)


if __name__ == "__main__":
    unittest.main()
