import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from b1.paired_audit import report, write_csv
from caia.controls_report import TASKS


def chunk(value):
    return [[value]*7 for _ in range(10)]


def save(path, record):
    data = json.dumps(record).encode()
    path.write_bytes(gzip.compress(data) if path.suffix == ".gz" else data)
    return sha256(data).hexdigest()


def branch(robot, arm, key):
    """Tick-five grant changes the next buffer. Grant ends before both denials."""
    old = [robot+1]*7
    fallback = [0]*6 + [robot+1]
    commands = [[("old", old)]*5]
    if arm == 0:
        commands.append([("old", [robot+4]*7)])
    elif arm == 1:
        commands.extend([[("fallback", fallback)]*3 + [("new", [robot+8]*7)]*2,
                         [("old", [robot+8]*7)]*3 + [("new", [robot+9]*7)]*2])
    else:
        commands.extend([[("fallback", fallback)]*5,
                         [("fallback", fallback)]*3 + [("new", [robot+9]*7)]*2])
    result = []
    for offset, entries in enumerate(commands):
        steps = [dict(t=6+offset*5+j, source=source, command=cmd, state=str(cmd), done=False)
                 for j, (source, cmd) in enumerate(entries)]
        result.append(dict(w=offset+1, key=key+offset, observation=f"view{robot}_{offset}",
                           tick=([5, 3, 3][offset] if offset >= arm else None),
                           actions=chunk(robot+[4, 8, 9][offset]) if offset >= arm else None, steps=steps))
    result[-1]["steps"][-1]["done"] = True
    return result


class PairedAuditTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.trials = [dict(name=f"trial{i}", cue=None) for i in range(21)]
        self.args = self.path/"pairs", self.path/"fleet", self.path/"screen.json"

    def fixture(self):
        pairs, fleet, screen = self.args
        pairs.mkdir()
        fleet.mkdir()
        self.trials[0]["cue"] = "B"
        roster, people, robots, pending = [], [], [], {}
        for i in range(3):
            suite, task_id, name = TASKS[(i+1) % 4]
            roster.append(dict(suite=suite, task_id=task_id, name=name, start=12))
            view = f"view{i}_0"
            people.append(dict(client=str(i), task=name, start=12, w=1, source="snapshot",
                               observation=view, horizon=300))
            pending[str(i)] = dict(key=i, window=1, observation=view, capture=0)
            req = dict(ready=200_000_000, capture=0, actions=chunk(i) if i != 1 else None)
            robots.append(dict(requests=[req], steps=[dict(command=[i+1]*7)]*5))
        save(fleet/"clients_1.json", roster)
        group = ["2", "0"]
        event = dict(decision=10_000_000, batches=[group], denied=["1"], pending=pending)
        save(fleet/"manifest.json", dict(settings={}, profile=dict(
            profile_ns={"2": 187_500_000}, planning_ns=500_000, return_ns=2_000_000)))
        digest = save(fleet/"trial0.json", dict(block=1, robots=robots, ledger=[event],
                                               initial=[chunk(i+1) for i in range(3)]))
        record = dict(name="trial0", block=1, sha256=digest, index=0, grant="0", swap_in="1",
                      size=2, windows=[1, 1], predicted_ready=200_000_000, ticks=[5, 5],
                      cue="B", cue_type="contact", same_pair_size_cue={"0": True, "1": True})
        screen_hash = save(screen, dict(pilot=[record], trials=self.trials))
        save(pairs/"manifest.json", dict(records=[record], screen_sha256=screen_hash, settings={},
                                         draws=4, continuation=3, timing="injected", denial_windows=[1, 2]))
        save(pairs/"case_0.json", dict(record=record, clients=people[:2], group=group, position=1))
        for draw in range(4):
            histories, services = [], []
            for i in range(2):
                key = 100*(draw+1)+10*i
                histories.extend(branch(i, arm, key) for arm in range(3))
                services.append(dict(members=["2", str(i)], keys=[2, key],
                                     actions=[chunk(2), chunk(i+4)], timing=dict(total_ns=20+i)))
            save(pairs/f"case_0_draw_{draw}.json.gz", dict(index=0, draw=draw, services=services,
                 histories=histories, grant_position=draw%3, outcomes=[1]*6))

    def test_all_histories_and_csv(self):
        self.fixture()
        result = report(*self.args)
        self.assertEqual(result["totals"]["branches"], 24)
        self.assertEqual(result["totals"]["same_pair_both_checks"], 1)
        self.assertEqual(result["totals"]["fallback_steps"], (3+8)*2*4)
        self.assertEqual(result["cases"][0]["draws"][0]["first_different_index"], [5, 5, 8]*2)
        self.assertEqual(result["scoring"]["coverage"]["scored_disagreements"], 1)
        self.assertEqual(result["scoring"]["secondary"]["summary"]["n_draws"], 4)
        output = self.path/"out.csv"
        write_csv(result, output)
        with output.open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["B_second_only_first_change"], "8")

    def test_corruption(self):
        self.fixture()
        path = self.args[0]/"case_0_draw_0.json.gz"
        original = gzip.decompress(path.read_bytes())
        for keys, bad in [
            (("grant_position",), 1),
            (("services", 1, "members", 0), "1"),
            (("services", 0, "keys", 0), 55),
            (("services", 1, "actions", 0), chunk(50)),
            (("histories", 2, 1, "actions"), chunk(12)),
            (("histories", 5, 1, "tick"), 3),
            (("histories", 4, 1, "tick"), None),
            (("histories", 1, 2, "key"), 888),  # Grant has already ended.
            (("histories", 2, 1, "steps", 2, "state"), "changed"),
            (("histories", 4, 1, "steps", 0, "command", 6), 0),
            (("histories", 0, 1, "observation"), "changed"),
            (("histories", 3, 1, "steps", 0, "done"), False),
            (("outcomes", 5), 0),
        ]:
            with self.subTest(keys=keys):
                result = json.loads(original)
                node = result
                for key in keys[:-1]:
                    node = node[key]
                node[keys[-1]] = bad
                save(path, result)
                with self.assertRaises(ValueError):
                    report(*self.args)

    def test_empty_pilot(self):
        save(self.args[2], dict(pilot=[], trials=self.trials))
        result = report(*self.args)
        self.assertEqual(result["scoring"]["coverage"]["scored"], 0)
        self.assertIsNone(result["service_check"]["median_abs_gap_ns"])
        self.assertEqual(result["cases"], [])

    def test_changed_screen(self):
        self.fixture()
        self.args[2].write_bytes(self.args[2].read_bytes()+b"\n")
        with self.assertRaisesRegex(ValueError, "screen"):
            report(*self.args)

    def test_changed_timing(self):
        self.fixture()
        path = self.args[1]/"manifest.json"
        meta = json.loads(path.read_bytes())
        meta["profile"]["return_ns"] += 1
        save(path, meta)
        with self.assertRaisesRegex(ValueError, "budget"):
            report(*self.args)


if __name__ == "__main__":
    unittest.main()
