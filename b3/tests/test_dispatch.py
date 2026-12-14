from collections import defaultdict, Counter
from copy import deepcopy
import json
from pathlib import Path
from unittest import TestCase

from b3.dispatch_audit import distribution, verify
from b3.mechanism import inspect


class Events(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads(Path("paper2/b2/profiles.json").read_bytes())["profiles"]["updated"]
        cls.row = json.loads(Path("runs/b3_fleet_001/b9_n6_spread_fixed.json").read_bytes())

    def test_distribution(self):
        self.assertEqual(distribution(range(20))["p95_ns"],18)
        self.assertEqual(distribution([])["n"],0)

    def test_replay(self):
        counts = Counter()
        durations = defaultdict(list)
        verify(self.row,self.cfg,durations,counts)
        self.assertEqual(counts["passes"],counts["wait_passes"]+counts["decisions"])
        self.assertEqual(sum(durations["evaluation"]),
                         sum(durations["cumulative_evaluation_per_decision"]))
        parts=inspect(self.row,self.cfg)
        self.assertEqual(sum(c["decisions"] for c in parts.values()), counts["decisions"])
        self.assertEqual(sum(c["extra_wait_ns"] for c in parts.values()),0)

    def test_tampering(self):
        for key in ("pending","seen","until","arrival","seen_ns","end"):
            r=deepcopy(self.row)
            if key=="pending":
                r["passes"][0][key]=[]
            elif key in ("arrival","seen_ns"):
                r["events"][0][key]=r["finished_ns"]+1
            elif key=="end":
                r["passes"][0][key]=r["finished_ns"]+1
            else:
                r["passes"][0][key]+=1
            with self.assertRaises(ValueError):
                verify(r,self.cfg,defaultdict(list),Counter())
