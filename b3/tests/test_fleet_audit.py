"""Synthetic B3 timing fixtures. Neither the simulator nor a policy is run."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b0.tests.test_fleet_audit import META, MS, START
from b1.tests.test_challenge import roster, trial
from b1.tests.test_fleet_audit import trace
from b3 import fleet_audit as audit
from b3.plan import MODES, schedule


def fingerprint(x):
    return sha256(str(x).encode()).hexdigest()


def shift(value, delta):
    if isinstance(value, list):
        return [shift(v, delta) for v in value]
    if isinstance(value, dict):
        return {k: shift(v, delta) for k, v in value.items()}
    return value+delta if type(value) is int and value >= START else value


def decorate(row, repeat, service):
    for i, c in enumerate(row["robots"]):
        for s in c["steps"]:
            s["state"] = fingerprint(s["state"])
        for r in c["requests"]:
            r.update(key=audit._noise(row["block"], i, r["window"]),
                     observation=fingerprint(r["observation"]))
    for event in row["ledger"]:
        for h in event["pending"].values():
            r = row["robots"][h["robot"]]["requests"][h["window"]-1]
            h.update(key=r["key"], observation=r["observation"])
    row.update(mode=row["version"], repeat=repeat, initial_service=service,
               finished_ns=row["base"]+5*audit.TTL,
               reservation_end=row["base"]+max(row["offsets"])+49*audit.TTL)
    return row


def cohort(root):
    def save(path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content))

    runtime = dict(host="host", versions={}, python="3", openpi="a", libero="b",
                   sha256={}, settings={"MUJOCO_GL": "egl"})
    save(root/"runs/b2_fleet_001/manifest.json", runtime)
    inputs = {}
    for path in ("paper2/b3/PROTOCOL.md", "paper2/b2/profiles.json", "b3/plan.py", "b3/fleet.py"):
        data = (audit.ROOT/path).read_bytes()
        (root/path).parent.mkdir(parents=True, exist_ok=True)
        (root/path).write_bytes(data)
        inputs[path] = sha256(data).hexdigest()
    profile = json.loads((root/"paper2/b2/profiles.json").read_bytes())["profiles"]["updated"]
    meta = dict(runtime, windows=48, clock="monotonic_ns", modes=list(MODES),
                profiles=dict.fromkeys(MODES, profile), b0_sources={}, b1_sources={}, b2_sources={},
                b3_sources={p: h for p, h in inputs.items() if p.startswith("b3/")},
                input_hashes={Path(p).name: h for p, h in inputs.items() if p.startswith("paper2/")})
    start = START
    for repeat in (1, 2):
        run = root/str(repeat)
        save(run/"manifest.json", dict(meta, repeat=repeat))
        for b, phase, versions in schedule(repeat):
            if not (run/f"clients_{b}.json").exists():
                clients = roster(b)
                for c in clients:
                    for field in ("bddl_sha256", "initial", "observation"):
                        c[field] = fingerprint(c[field])
                service = dict(start_ns=start, finish_ns=start+3*MS, transform_ns=MS,
                               sample_ns=MS, decode_ns=MS, total_ns=3*MS)
                save(run/f"clients_{b}.json", clients)
                save(run/f"initial_{b}.json", dict(keys=[audit._noise(b, i, 0) for i in range(6)],
                     hashes=[c["observation"] for c in clients], service=service))
                start += audit.TTL
            for order, arm in enumerate(versions):
                row = trial(b, phase, arm, order)
                row = decorate(shift(row, start-row["base"]), repeat, service)
                save(run/f"b{b}_n6_{phase}_{arm}.json", row)
                start = row["reservation_end"]+audit.TTL


class FleetAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cohort(cls.root)

    def result(self):
        with patch.object(audit, "ROOT", self.root):
            return audit.report(self.root/"1", self.root/"2")

    def test_both_repeats(self):
        data = self.result()
        self.assertEqual(len(data["workloads"]), 48)
        self.assertEqual(data["workloads"]["r2_b12_n6_groups_fixed"]["order"], 0)
        self.assertEqual(data["across_repeats"]["robots"], 24)
        self.assertEqual(data["totals"]["stats"]["assigned"], 48*6*48)
        self.assertEqual(data["totals"]["stats"]["successes"], 48*6)
        self.assertEqual(data["by_version"]["proactive"]["stats"]["denied"], 16*6)
        self.assertEqual(data["by_repeat"]["1"]["stats"]["right_censored"], 24*6)
        self.assertEqual(audit._noise(6, 0, 1), 2261144662)
        json.dumps(data, sort_keys=True, allow_nan=False)

    def test_reject_drift_or_wrong_order(self):
        for file, field, value in (
            ("1/manifest.json", ("input_hashes", "PROTOCOL.md"), "bad"),
            ("1/manifest.json", ("profiles", "calendar", "planning_ns"), 1),
            ("1/manifest.json", ("settings", "MUJOCO_GL"), "other"),
            ("1/manifest.json", ("b3_sources", "b3/plan.py"), "bad"),
            ("1/initial_9.json", ("keys", 0), 0),
            ("1/b9_n6_spread_fixed.json", ("order",), 2),
            ("1/b9_n6_spread_fixed.json", ("reservation_end",), START),
            ("1/b9_n6_spread_fixed.json", ("finished_ns",), START),
            ("1/b9_n6_spread_calendar.json", ("initial", 0, 9, 6), -7),
            ("2/clients_12.json", (0, "initial"), fingerprint("other")),
            ("2/manifest.json", ("repeat",), 1),
        ):
            path = self.root/file
            before = path.read_bytes()
            data = parent = json.loads(before)
            for name in field[:-1]:
                parent = parent[name]
            parent[field[-1]] = value
            with self.subTest(file=file, field=field):
                try:
                    path.write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
                        self.result()
                finally:
                    path.write_bytes(before)

    def test_supersession_expiry_and_recovery(self):
        row = decorate(dict(trace(), block=9, order=0, version="proactive"), 1, {})
        client = row["robots"][0]
        client["terminal"] = client["steps"][-1]["done"] = True
        cap = START+2*audit.TTL
        row["ledger"][0] = dict(kind="superseded", decision=cap+4*MS,
                                request=row["ledger"][0]["pending"]["0"])
        client["requests"][0]["ready"] = cap+5*MS

        def check(r):
            return audit._trial(r, META["profile"], roster(9), {}, {}, {})[0]

        info = check(row)
        self.assertEqual(info["mode"], "proactive")
        stats = info["stats"]
        self.assertEqual([stats[k] for k in ("superseded", "missed", "on_time", "recoveries")],
                         [1, 1, 1, 1])
        self.assertEqual(stats["fallback_steps"], 7)
        self.assertEqual(stats["consecutive"], 1)
        for issue in ("supersession", "latch", "key", "expiry", "command", "duration"):
            invalid = deepcopy(row)
            c = invalid["robots"][0]
            if issue == "supersession":
                c["requests"][0]["ready"] = cap+MS
            elif issue == "latch":
                c["requests"][2]["ready"] += 11*MS
            elif issue == "key":
                c["requests"][2]["key"] = invalid["ledger"][2]["pending"]["0"]["key"] = 0
            elif issue == "expiry":
                c["requests"][1]["installed"] = True
            elif issue == "command":
                c["steps"][14]["command"][-1] += 1
            else:
                invalid["ledger"][1]["service"]["sample_ns"] += 1
            with self.subTest(issue=issue), self.assertRaises(ValueError):
                check(invalid)
        row["finished_ns"] = row["reservation_end"]+2
        client["steps"][-1]["end"] = row["reservation_end"]
        self.assertEqual(check(row)["stats"]["successes"], 1)
        client["steps"][-1]["end"] += 1
        self.assertEqual(check(row)["stats"]["outside_cutoff"], 1)


if __name__ == "__main__":
    unittest.main()
