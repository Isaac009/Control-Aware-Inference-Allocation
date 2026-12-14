from unittest import TestCase
import json
from pathlib import Path

from b3.plan import MODES, TTL
from b3.sensitivity import replay


def arrivals(delay):
    events = [dict(robot=i,window=1,kind="request",arrival=TTL+delay)
              for i in range(6)]
    events += [dict(robot=i,window=1,kind="drain",arrival=2*TTL+delay)
               for i in range(6)]
    return dict(base=0,offsets=[0]*6,robots=[dict(requests=[{}]) for i in range(6)],
                events=events)


class CommonService(TestCase):
    def setUp(self):
        self.cfg=json.loads(Path("paper2/b2/profiles.json").read_bytes())["profiles"]["updated"]

    def test_joint_fit_and_strict_expiry(self):
        cutoff=TTL-self.cfg["profile_ns"]["6"]-self.cfg["planning_ns"]-self.cfg["return_ns"]
        for mode in MODES:
            self.assertEqual(replay(arrivals(cutoff-1),mode,self.cfg,self.cfg),set())
            self.assertEqual(len(replay(arrivals(cutoff),mode,self.cfg,self.cfg)),1)
            self.assertEqual(len(replay(arrivals(TTL),mode,self.cfg,self.cfg)),6)

    def test_held_arrivals(self):
        row=arrivals(4_000_000)
        result=replay(row,"proactive",self.cfg,self.cfg)
        for client in row["robots"]:
            client.update(terminal=False)
            client["requests"][0].update(ready=9*TTL,actions=None)
        self.assertEqual(result,replay(row,"proactive",self.cfg,self.cfg))
        row["events"].pop()
        with self.assertRaises(ValueError):
            replay(row,"fixed",self.cfg,self.cfg)
