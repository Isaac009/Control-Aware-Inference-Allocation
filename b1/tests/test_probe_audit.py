from unittest import TestCase
from b1.probe_audit import audit, chunk_hash, slack
from b0.control import TTL, PERIOD


class ProbeTests(TestCase):
    def test_strict_expiry_and_individual_deadline(self):
        self.assertEqual(slack({"0": 100, "1": 125}, {"0": 90, "1": 110}, 10), 0)
        self.assertEqual(slack({"0": 100, "1": 125}, {"0": 89, "1": 110}, 10), 1)
        with self.assertRaisesRegex(ValueError, "wrong client"):
            slack({"0": 100}, {"1": 90}, 10)

    def fixture(self):
        x, y = [[1.]*7]*10, [[2.]*7]*10
        header = dict(key=3, observation="a", capture=0, window=1)
        event = dict(pending={"0":header,"1":dict(header,key=4)}, decision=TTL-100,
                     batches=[["0"]],denied=["1"])
        row = dict(ledger=[event], robots=[dict(requests=[dict(header, actions=x)]), {}])
        probe = dict(source="demo", samples=[], background=[dict(ticks=24,overruns=1)]*2,
                     outputs=dict(original=[x],joint=[y,x]), start=0)
        for i in range(24):
            mode = ("original","joint","joint","original")[i%4]
            t = PERIOD*5+200*i
            svc = dict(start_ns=t+5, finish_ns=t+65, transform_ns=10, sample_ns=40, decode_ns=10,
                       total_ns=60)
            receipts = {str(k):dict(at=t+89+k,sha256=chunk_hash(cmd))
                        for k,cmd in enumerate(probe["outputs"][mode])}
            probe["samples"].append(dict(rep=i//2, mode=mode, members=list(receipts), receipts=receipts,
                                         start=t, service=svc))
        return probe, row, dict(name="demo", index=0, grant="0",swap_in="1",cue="B"), 10

    def test_timing_crossover(self):
        data = audit(*self.fixture())
        self.assertEqual(data["original"]["passed"], 12)
        self.assertEqual(data["joint"]["passed"], 0)
        self.assertEqual(data["live_matches"], 1)
        self.assertEqual(data["max_abs_change"], 1.)
        self.assertEqual(data["background_overruns"], 2)

    def test_changed_input_or_missing_load(self):
        args = self.fixture()
        args[0]["samples"][1]["receipts"]["1"]["sha256"] = "bad"
        with self.assertRaisesRegex(ValueError, "delivery"):
            audit(*args)
        args = self.fixture()
        args[0]["background"].pop()
        with self.assertRaisesRegex(ValueError, "load"):
            audit(*args)
