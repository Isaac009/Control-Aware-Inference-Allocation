"""Recorded evidence checks. No model, simulation, or network required."""
from copy import deepcopy
import json
from pathlib import Path
from unittest import TestCase

from b4.measure import _service, common, components, timings, validate_sources
from b4.plan import schedule
from b4.analysis import aggregate


class Records(TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path("runs/b4_fleet_001")
        cls.meta=json.loads((root/"manifest.json").read_bytes())
        b,p,modes=schedule(1)[0]
        cls.rows={m:json.loads((root/f"b{b}_n6_{p}_{m}.json").read_bytes()) for m in modes}

    def test_pins(self):
        validate_sources(self.meta,1)
        for name in ("ORDER.json","PROTOCOL.md","profiles.json"):
            altered=deepcopy(self.meta)
            altered["input_hashes"][name]="0"*64
            with self.assertRaises(ValueError):
                validate_sources(altered,1)
        with self.assertRaises(ValueError):
            validate_sources(self.meta,2)

    def test_clock(self):
        prev=0
        for r in self.rows.values():
            calls=r["probe"]
            self.assertEqual(components(calls)["total_ns"]["n"],5)
            for s in calls:
                _service(s,prev,r["base"])
                prev=s["finish_ns"]
            self.assertGreater(timings(r)["drain_ns"],0)
            with self.assertRaises(ValueError):
                _service(calls[-1],prev,r["base"])
            with self.assertRaises(ValueError):
                _service(dict(calls[-1],total_ns=0),0,r["base"])
            prev=max(r["finished_ns"],r["reservation_end"])

    def test_indices(self):
        matched=common(self.rows)
        joint=sum(min(len(row["robots"][i]["requests"]) for row in self.rows.values())
                  for i in range(6))
        for m,x in matched.items():
            self.assertEqual(joint,x["common_issued"])
            self.assertLessEqual(x["full_issued"],joint)
            self.assertLessEqual(x["full_loss"],x["common_loss"])

    def test_censoring_and_rates(self):
        rows=[]
        for issued,n,seq in [(100,10,5),(200,0,2)]:
            rows.append(dict(stats=dict(assigned=1,issued=issued,loss=n,late=0,consecutive=n>0,
                clients_over_four=seq>4,reserved_ns=1_000_000_000,success=n==0,
                spill_ns=10,initial_ns=50_000_000,probe_ns=100_000_000),
                maxima=[seq],denied_maxima=[seq],fallback_maxima=[5*seq]))
        x=aggregate(rows)
        self.assertEqual(x["clients_over_four"],1)
        self.assertEqual(x["loss_pct"],1000/300)
        self.assertEqual(x["per_hour"],1800)
        self.assertLess(x["including_probes"],x["with_spill_and_initial"])
        self.assertLess(x["with_spill_and_initial"],x["with_spill"])
