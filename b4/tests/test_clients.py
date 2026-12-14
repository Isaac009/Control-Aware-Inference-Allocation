"""Synthetic client-side tests. No simulator, policy or GPU needed."""

from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from b1.tests.test_challenge import roster, trial
from b1.tests.test_fleet_audit import trace
from b3.tests.test_fleet_audit import decorate, fingerprint
from b4.clients import TTL, _assignment, _noise, _trial, report
from b4.plan import schedule


def fixture():
    row = decorate(dict(trace(), block=13, order=0, version="guarded"), 1, {})
    client = row["robots"][0]
    client["terminal"] = client["steps"][-1]["done"] = True
    return row, client


def cohort(roots):
    for repeat, root in enumerate(roots, 1):
        root.mkdir()
        for b, phase, arms in schedule(repeat):
            entries = roster(b)
            for entry in entries:
                for key in ("initial", "bddl_sha256", "observation"):
                    entry[key] = fingerprint(entry[key])
            warm = dict(keys=[_noise(b, i, 0) for i in range(6)],
                        hashes=[fingerprint((repeat, i)) for i in range(6)], service={})
            (root/f"clients_{b}.json").write_text(json.dumps(entries))
            (root/f"initial_{b}.json").write_text(json.dumps(warm))
            for order, mode in enumerate(arms):
                row = decorate(trial(b, phase, mode, order), repeat, {})
                # Robot 0 completes before an on-time reply. Change only the
                # unused returned chunk in the guarded arm on the shared input.
                event = row["ledger"][0]
                event["denied"].remove("0")
                event["batches"] = [["0"]]
                request = row["robots"][0]["requests"][0]
                request["actions"] = deepcopy(row["initial"][0])
                request["actions"][9][1] += int(mode == "guarded")
                (root/f"b{b}_n6_{phase}_{mode}.json").write_text(json.dumps(row))


class ClientTests(unittest.TestCase):
    def test_expiry_recovery_and_cutoff(self):
        row, client = fixture()
        rec = _assignment(row, client, roster(13)[0])
        self.assertEqual((rec["status"], rec["issued"], rec["unissued"]), ("DLT", 3, 45))
        self.assertEqual((rec["lost"], rec["max_loss"], rec["max_denied"]), (2, 2, 1))
        self.assertEqual((rec["consecutive"], rec["right_censored"], rec["long_runs"]), (1, 0, 0))
        self.assertEqual((rec["fallback_lengths"], rec["max_fallback"], rec["recoveries"]), ([7], 7, 1))
        self.assertEqual((rec["new_steps"], rec["old_steps"], rec["mean_age_ms"]), (3, 5, 275))
        self.assertEqual(rec["exit_ns"], client["steps"][-1]["end"])
        row["finished_ns"] = row["reservation_end"] + 1
        client["steps"][-1]["end"] = row["reservation_end"]
        self.assertTrue(_assignment(row, client, roster(13)[0])["success"])
        client["steps"][-1]["end"] += 1
        self.assertFalse(_assignment(row, client, roster(13)[0])["success"])

    def test_five_losses_censored_at_termination(self):
        row, client = fixture()
        # Extend the late second request with three denials. All commands
        # after step 9 are now one uninterrupted fallback run.
        client["steps"] = client["steps"][:15]
        client["requests"].pop()
        for w in range(3, 6):
            delta = (w - 2)*TTL
            r = dict(client["requests"][1], actions=None, window=w, key=_noise(13, 0, w))
            for key in ("capture", "observed", "sent", "ready"):
                r[key] += delta
            client["requests"].append(r)
            for s in client["steps"][10:15]:
                step = dict(s, w=w, time=s["time"]+delta/1e9)
                for key in ("tick", "begin", "end"):
                    step[key] += delta
                client["steps"].append(step)
        client["steps"][-1]["done"] = True
        row["finished_ns"] = row["base"] + 6*TTL
        rec = _assignment(row, client, roster(13)[0])
        self.assertEqual((rec["status"], rec["max_loss"], rec["max_denied"]), ("DLDDD", 5, 3))
        self.assertEqual((rec["consecutive"], rec["long_runs"], rec["right_censored"]), (1, 1, 1))
        self.assertEqual((rec["fallback_lengths"], rec["recoveries"]), ([20], 0))

    def test_detect_corrupt_client(self):
        for path, value in ((("steps", 14, "command", 6), -1), (("steps", 6, "mask"), 3),
                            (("steps", 1, "state"), "x"), (("requests", 0, "key"), 1),
                            (("requests", 1, "installed"), True),
                            (("requests", 2, "used"), 1)):
            row, client = fixture()
            obj = client
            for key in path[:-1]:
                obj = obj[key]
            obj[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                _assignment(row, client, roster(13)[0])

    def test_initial_chunk_and_prefix_match_both_phases(self):
        chunks, prefixes = {}, {}

        def verify(row):
            return _trial(row, (1, 13, row["phase"], "fixed", 0), roster(13),
                          dict(keys=[_noise(13, i, 0) for i in range(6)],
                               hashes=[fingerprint(i) for i in range(6)], service={}),
                          chunks, prefixes)

        verify(decorate(trial(13, "spread", "fixed", 0), 1, {}))
        row = decorate(trial(13, "groups", "fixed", 0), 1, {})
        row["initial"][0][9][0] += 1
        with self.assertRaisesRegex(ValueError, "initial batch"):
            verify(row)
        row["initial"][0][9][0] -= 1
        row["robots"][1]["steps"][1]["state"] = fingerprint("other")
        with self.assertRaisesRegex(ValueError, "trajectory"):
            verify(row)

    def test_crossover_matched_feedback(self):
        with TemporaryDirectory() as tmp:
            roots = [Path(tmp)/str(i) for i in range(1, 5)]
            cohort(roots)
            data = report(*roots)
            json.dumps(data, allow_nan=False, sort_keys=True)
            self.assertEqual(len(data["assignments"]), 576)
            self.assertEqual(data["across_repeats"]["initial_hash_changed"], 36)
            self.assertEqual(data["by_mode"]["fixed"]["on_time_uninstalled"], 24)
            pair = data["arm_pairs"]["fixed_vs_guarded"]
            self.assertEqual((pair["initial_matches"], pair["both_denied"]), (144, 120))
            self.assertEqual(pair["same_ordered_batch_and_lane"]["chunk_changes"], 24)
            self.assertEqual(pair["command_changes"], 0)
            repeat = data["repeat_pairs"]["guarded"]
            self.assertEqual((repeat["clients"], repeat["initial_observation_changes"]), (72, 72))
            self.assertEqual(repeat["chunk_changes"], 0)
            with self.assertRaises((ValueError, FileNotFoundError)):
                report(*roots[::-1])
            b = schedule(4)[0][0]
            path = roots[-1]/f"clients_{b}.json"
            entries = json.loads(path.read_bytes())
            entries[0]["initial"] = fingerprint("changed start")
            path.write_text(json.dumps(entries))
            with self.assertRaisesRegex(ValueError, "roster"):
                report(*roots)


if __name__ == "__main__":
    unittest.main()
