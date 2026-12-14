"""Use the original as its own positive control, then corrupt a replicated label."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
import gzip
import json
import shutil
from b1.repeat_audit import report
from b1.streak_contacts import summarize

FLEET, ORIGINAL, SCREEN = map(Path,("runs/b1_fleet_001","runs/b1_pairs_001","paper2/b1/screen.json"))


class Repeat(TestCase):
    @skipUnless((ORIGINAL/"manifest.json").exists(), "local traces unavailable")
    def test_repeat_and_labels(self):
        data = report(FLEET, ORIGINAL, ORIGINAL, SCREEN)
        self.assertEqual(data["counts"]["identical_commands"],168)
        self.assertEqual(data["counts"]["identical_outcomes"],168)
        self.assertEqual(data["counts"]["changed_logged_outputs"],0)
        self.assertEqual(data["counts"]["within_draw_mismatches"],1)
        with TemporaryDirectory() as tmp:
            new = Path(tmp)/"replica"
            shutil.copytree(ORIGINAL,new)
            f = new/"case_0_draw_0.json.gz"
            trace = json.loads(gzip.decompress(f.read_bytes()))
            trace["outcomes"][0] ^= 1
            f.write_bytes(gzip.compress(json.dumps(trace).encode()))
            with self.assertRaisesRegex(ValueError,"changed label"):
                report(FLEET, ORIGINAL, new, SCREEN)

    def test_consecutive_contacts(self):
        rows = [dict(censored=True,events=[dict(contact=x,transitions=[]) for x in p])
                for p in [(False,True),(True,True),(True,False)]]
        s = summarize(rows)
        self.assertEqual((s["any_contact"],s["throughout"],s["onset"],s["contact_requests"]), (3,1,2,4))
        self.assertEqual(s["censored"],3)
