from copy import deepcopy
import json
from pathlib import Path
from unittest import TestCase

from b3.sensitivity import replay
from b4.replay import scenarios,simulate,describe,TTL


class Tapes(TestCase):
    def test_previous_replay(self):
        # B3 recordings are held constant. Verify unchanged arms against the old engine.
        predicted,planning,tail,profiles=scenarios()
        curve=json.loads(Path("paper2/b2/profiles.json").read_bytes())["profiles"]["updated"]
        for source in ("fixed","proactive"):
            row=json.loads(Path(f"runs/b3_fleet_001/b12_n6_spread_{source}.json").read_bytes())
            for m in ("fixed","proactive"):
                for service in profiles.values():
                    alt=simulate(row,m,predicted,planning,tail,service)
                    self.assertEqual(alt,replay(row,m,curve,dict(profile_ns=service)))

    def test_balanced_denials(self):
        # Three inline requests, with capacity for two at a time. Repeat for six windows.
        predicted,planning,tail,profiles=scenarios()
        row=dict(base=0,offsets=[0]*6,events=[],robots=[])
        for i in range(6):
            n=6 if i<3 else 0
            row["robots"].append(dict(robot=i,requests=[dict(window=w+1) for w in range(n)]))
            for w in range(1,n+1):
                row["events"].append(dict(kind="request",robot=i,window=w,arrival=w*TTL+120_000_000))
            row["events"].append(dict(kind="drain",robot=i,window=n,arrival=(n+1)*TTL))
        params=predicted,planning,tail,profiles["p95"]
        base=simulate(row,"proactive",*params)
        guard=simulate(row,"guarded",*params)
        self.assertEqual(len(base),len(guard))
        self.assertEqual(describe(row,base),(1,6))
        self.assertEqual(describe(row,guard),(0,1))
        corrupt=deepcopy(row)
        corrupt["events"].pop()
        with self.assertRaises(ValueError):
            simulate(corrupt,"guarded",*params)
