"""Unit and end-to-end checks of B3 feedback comparisons on synthetic traces."""

from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from b3.feedback import BLOCKS, MODES, PERIOD, PHASES, TTL, _batches, _control, _pair, report


def chunk():
    return [[0.0]*6 + [-1.0] for _ in range(10)]


def client(i=0):
    # A tick-5 receipt feeds step 10. Terminal at that step, before the next reply.
    steps = []
    for j in range(11):
        tick = j*PERIOD
        steps.append(dict(w=j//5, j=j%5, tick=tick, begin=tick+2, end=tick+3, time=.05*j,
                          source="initial" if j < 5 else "old", command=chunk()[0],
                          state=str(j), done=j == 10))
    requests = [dict(robot=i, window=w, key=i*10+w, observation=f"obs{i}{w}", capture=w*TTL,
                     observed=w*TTL, sent=w*TTL+1, ready=w*TTL+4*PERIOD, actions=chunk(),
                     installed=w == 1, used=None) for w in (1, 2)]
    return dict(robot=i, start=0, steps=steps, requests=requests, terminal=True)


def stream():
    c = client()
    c.update(identity=(0,), initial_key=0, initial_state="state", initial_observation="obs",
             initial_chunk=chunk(), cutoff_success=True)
    for r in c["requests"]:
        r["batch"] = (0, ((r["observation"], r["key"]),))
    return {0: c}


class FeedbackTests(unittest.TestCase):
    def test_first_batch_only_and_exact_row_link(self):
        robots = [client(i) for i in range(2)]
        for c in robots:
            c["requests"].pop()
        q = {str(i): c["requests"][0].copy() for i, c in enumerate(robots)}
        ledger = [dict(kind="decision", pending=q, batches=[["0"], ["1"]]),
                  dict(kind="decision", pending=q, batches=[["1"]])]
        row = dict(robots=robots, ledger=ledger)
        broken = deepcopy(row)
        broken["ledger"][1]["pending"]["1"]["key"] += 1
        with self.assertRaisesRegex(ValueError, "header"):
            _batches(broken)
        _batches(row)
        self.assertEqual(robots[1]["requests"][0]["batch"], (0, (("obs11", 11),)))

    def test_tick_boundaries_and_right_censoring(self):
        c = client()
        stats = _control({0: c})
        self.assertEqual(stats["eligible_tick"][5], 2)
        self.assertEqual(stats["first_use_tick"][5], 1)
        self.assertEqual(stats["on_time_uninstalled"], 1)
        self.assertEqual(stats["command_age_ticks"][5], 2)
        c["requests"][1]["installed"] = True
        self.assertEqual(_control({0: c})["installed_unused"], 1)
        c["requests"][0].update(ready=TTL+4*PERIOD-1, used=4)
        c["steps"][9]["source"] = "new"
        stats = _control({0: c})
        self.assertEqual(stats["eligible_tick"][4], 1)
        self.assertEqual(stats["first_use_tick"][4], 1)
        self.assertEqual(stats["command_age_ticks"][4], 1)
        self.assertEqual(stats["first_use_tick"][5], 0)

    def test_expiry_and_neutral_fallback_have_no_action_age(self):
        c = client()
        c["requests"][0].update(ready=2*TTL, installed=False)
        c["requests"][1]["actions"] = None
        c["steps"][10]["source"] = "fallback"
        stats = _control({0: c})
        self.assertEqual((stats["late"], stats["denied"], stats["fallback"]), (1, 1, 1))
        self.assertEqual((stats["feedback_steps"], sum(stats["command_age_ticks"].values())), (6, 5))
        self.assertEqual(stats["mean_age_ms"], 350)

    def test_shared_focal_inputs_and_ordered_peers(self):
        a, b = stream(), stream()
        first, last = b[0]["requests"]
        first["batch"] = (1, (("peer", 9), ("obs01", 1)))
        first["actions"][1][1] = .25
        last["actions"][2][2] = -.125
        stats = _pair(a, b)
        self.assertEqual(stats["shared_inputs"], 2)
        self.assertEqual(stats["different_width"], dict(n=1, chunk_changes=1, max_abs=.25))
        self.assertEqual(stats["same_ordered_batch_and_lane"], stats["same_width"])
        self.assertEqual(stats["same_width"]["max_abs"], .125)
        a[0]["requests"][0]["batch"] = (1, (("other", 8), ("obs01", 1)))
        stats = _pair(a, b)
        self.assertEqual(stats["same_width"]["n"], 2)
        self.assertEqual(stats["same_ordered_batch_and_lane"]["n"], 1)
        last["key"] += 1
        with self.assertRaisesRegex(ValueError, "noise"):
            _pair(a, b)

    def test_first_change_and_truncation(self):
        a, b = stream(), stream()
        b[0]["initial_chunk"][9][1] = .125
        b[0]["steps"][9]["state"] = "changed"
        b[0]["steps"][10]["command"][0] = .5
        b[0]["requests"][1]["observation"] = "different"
        stats = _pair(a, b)
        self.assertEqual(stats["initial_matches"], 0)
        self.assertEqual(stats["first_command_step"], {10: 1})
        self.assertEqual(stats["first_state_step"], {9: 1})
        self.assertEqual(stats["prefix_states"], 10)
        self.assertEqual(stats["prefix_state_changes"], 1)
        self.assertEqual(stats["prefix_observation_changes"], 1)
        self.assertEqual(stats["both_returned"], 1)
        b[0]["requests"].pop()
        b[0]["steps"].pop()
        b[0]["requests"][0]["actions"] = None
        stats = _pair(a, b)
        self.assertEqual((stats["left_only_requests"], stats["left_only_returned"]), (1, 1))
        self.assertIsNone(stats["different_width"]["max_abs"])
        self.assertFalse(stats["first_command_step"])

    def test_two_complete_repeats(self):
        with TemporaryDirectory() as temp:
            roots = [Path(temp)/str(i) for i in (1, 2)]
            robots = [client(i) for i in range(6)]
            roster = [dict(suite="suite", task_id=i, start=i, bddl_sha256=str(i), initial=str(i))
                      for i in range(6)]
            ledger = [dict(kind="decision", batches=[list(map(str, range(6)))],
                           pending={str(i): c["requests"][w] for i, c in enumerate(robots)})
                      for w in range(2)]
            for repeat, root in enumerate(roots, 1):
                root.mkdir()
                (root/"manifest.json").write_text(json.dumps(dict(repeat=repeat, modes=MODES, windows=48)))
                for block in BLOCKS:
                    (root/f"clients_{block}.json").write_text(json.dumps(roster))
                    (root/f"initial_{block}.json").write_text(json.dumps(
                        dict(keys=list(range(6)), hashes=["input"]*6)))
                    for phase in PHASES:
                        for mode in MODES:
                            data = dict(block=block, phase=phase, version=mode, mode=mode,
                                        repeat=repeat, robots=robots, initial=[chunk()]*6,
                                        ledger=ledger, base=0, offsets=[0]*6,
                                        reservation_end=10*PERIOD + (3 if repeat == 1 else 2))
                            (root/f"b{block}_n6_{phase}_{mode}.json").write_text(json.dumps(data))
            result = report(*roots)
            self.assertEqual(result["repeat_pairs"]["fixed"]["initial_matches"], 48)
            outcomes = result["repeat_pairs"]["fixed"]["outcomes"]
            self.assertEqual(outcomes["terminal"]["both"], 48)
            self.assertEqual(outcomes["cutoff_success"]["left_only"], 48)
            pairs = result["runs"]["1"]["pairs"]
            self.assertEqual(pairs["calendar_vs_proactive"]["same_width"]["n"], 96)
            json.dumps(result, sort_keys=True, allow_nan=False)
            with self.assertRaisesRegex(ValueError, "repeat"):
                report(roots[0], roots[0])


if __name__ == "__main__":
    unittest.main()
