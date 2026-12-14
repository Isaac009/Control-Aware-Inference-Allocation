"""Archived checks guard the endpoints that determine the B2 resource decision."""
import json
from pathlib import Path
from unittest import TestCase, skipUnless

from b2.probe_audit import measure
from b2.integrated_audit import report as integrated


def read(p):
    return Path(p).read_bytes()


@skipUnless(Path("runs/b2_probe_001/queue_0.json").exists(), "requires B2 timing traces")
class ProbeEvidence(TestCase):
    def setUp(self):
        self.plan=json.loads(read("paper2/b2/plans.json"))
        self.case=self.plan["selected"][0]
        self.record=json.loads(read("runs/b2_probe_001/queue_0.json"))
        self.row=json.loads(read("runs/b2_fleet_001/"+self.case["name"]+".json"))

    def test_pass(self):
        result=measure(self.record,self.row,self.case,self.plan)
        self.assertEqual(result["plans"]["original"]["passes"],12)
        self.assertEqual(result["plans"]["exchange"]["passes"],11)
        self.assertEqual(result["plans"]["joint"]["passes"],0)

    def test_strict_positive_margin(self):
        trial=self.record["samples"][0]
        d=self.row["ledger"][self.case["index"]]
        k=next(iter(trial["receipts"]))
        limit=d["pending"][k]["capture"]+250000000-d["decision"]
        trial["receipts"][k]["at"]=trial["start"]+limit-self.plan["planning"]
        # Shift every later measurement to preserve non-overlap.
        for x in self.record["samples"][1:]:
            x["start"]+=500000000
            for v in x["receipts"].values():
                v["at"]+=500000000
            for c in x["calls"]:
                c["service"]["start_ns"]+=500000000
                c["service"]["finish_ns"]+=500000000
        result=measure(self.record,self.row,self.case,self.plan)
        self.assertEqual(result["plans"]["original"]["passes"],11)
        self.assertEqual(result["plans"]["original"]["minimum"],0)

    def test_receipt_tamper(self):
        item=next(iter(self.record["samples"][0]["receipts"].values()))
        item["sha256"]="absent"
        with self.assertRaisesRegex(ValueError,"missing chunk"):
            measure(self.record,self.row,self.case,self.plan)


class Integrated(TestCase):
    def test_no_self_replication(self):
        root=Path("runs/b2_integrated_001")
        with self.assertRaisesRegex(ValueError,"distinct"):
            integrated(root,root)
