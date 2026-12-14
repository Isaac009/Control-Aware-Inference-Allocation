from unittest import TestCase

from b4.analysis import p95
from b4.decision import decide
from b4.clients import TASKS
from b4.plan import MODES


def fixture():
    def arm(m):
        # Synthetic threshold checks only. Counts for each stratum are independent.
        return dict(issued=1000,loss=dict(fixed=30,single=25,proactive=20,guarded=25)[m],
                    success=100 if m=="fixed" else 101,late=10,delayed_latch=0,
                    actual_changed_first_batch=10 if m=="guarded" else 0,
                    clients_over_four=3 if m=="proactive" else 0,
                    consecutive=5,p95_max=2,longest=5 if m=="proactive" else 4,
                    **{t+"_success":25 for t in TASKS})
    names=["all","lower12","upper12","fast","slow"]
    names.extend(f"repeat_{i}" for i in range(1,5))
    names.extend(f"{s}_{i}" for s in ["block","omit"] for i in range(13,19))
    groups={k:{m:arm(m) for m in MODES} for k in names}
    support={k:dict(cells=4,blocks=[13,14,15]) for k in ("fast","slow")}
    return groups,support


class Criteria(TestCase):
    def test_inclusive(self):
        g,s=fixture()
        d=decide(g,s)
        self.assertEqual(d["advance"],["single","guarded"])
        self.assertTrue(d["guard"]["benefit"])
        self.assertFalse(d["operational"]["proactive"])
        self.assertTrue(d["comparisons"]["proactive_vs_single"]["timing"])
        self.assertEqual(p95(range(20)),18)
        self.assertEqual(p95([0]*136+[4]*8),4)

    def test_no_support(self):
        g,s=fixture()
        s["slow"]["cells"]=3
        d=decide(g,s)
        self.assertIsNone(d["comparisons"]["guarded_vs_fixed"]["absolute"])
        self.assertTrue(d["reference_only"])
        g,s=fixture()
        s["fast"]["blocks"]=[14,18]
        self.assertFalse(decide(g,s)["absolute_coverage"])

    def test_inadequate_exposure_is_distinct(self):
        for field,value,arm in (("actual_changed_first_batch",9,"guarded"),
                                ("clients_over_four",2,"proactive")):
            g,s=fixture()
            g["all"][arm][field]=value
            result=decide(g,s)
            self.assertIsNone(result["guard"]["benefit"])
            self.assertFalse(result["guard"]["exposure"])
            self.assertNotIn("guarded",result["advance"])
        g,s=fixture()
        g["all"]["guarded"]["loss"]=26
        self.assertFalse(decide(g,s)["guard"]["benefit"])

    def test_direction_and_tasks(self):
        g,s=fixture()
        g["repeat_1"]["guarded"]["loss"]=30
        g["block_14"]["guarded"]["loss"]=30
        g["block_15"]["guarded"]["loss"]=31
        self.assertTrue(decide(g,s)["comparisons"]["guarded_vs_fixed"]["timing"])
        for name in ("repeat_2","block_16","omit_18","lower12","upper12"):
            g[name]["guarded"]["loss"]=30
            self.assertFalse(decide(g,s)["comparisons"]["guarded_vs_fixed"]["timing"])
            g[name]["guarded"]["loss"]=25
        g["all"]["guarded"]["plate_success"]=24
        self.assertFalse(decide(g,s)["comparisons"]["guarded_vs_fixed"]["task"])
        g["all"]["guarded"]["late"]=11
        self.assertFalse(decide(g,s)["operational"]["guarded"])

    def test_no_advance_on_controller_failure(self):
        g,s=fixture()
        g["all"]["fixed"]["delayed_latch"]=1
        self.assertTrue(decide(g,s)["reference_only"])
