from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path
from unittest import TestCase

from b0.control import PERIOD, TTL
from b4.dispatch_audit import priority_oracle, summarize, verify


MS = 1_000_000
CFG = json.loads(Path("paper2/b2/profiles.json").read_bytes())["profiles"]["updated"]


def trace(mode="guarded"):
    """A contested queue with one supersession, one late delivery and one early wake."""
    clients = [dict(robot=i, requests=[], steps=[dict(end=4*TTL)]) for i in range(6)]
    events, passes, ledger = [], [], []
    row = dict(version=mode, mode=mode, base=0, offsets=[0]*3+[PERIOD]*3, robots=clients,
               passes=passes, events=events, ledger=ledger, finished_ns=4*TTL+100)

    def request(i, w, arrival, seen):
        h = dict(robot=i, window=w, capture=w*TTL, observed=arrival-2, sent=arrival-1,
                 key=i*10+w, observation="obs")
        clients[i]["requests"].append(dict(h, actions=None, ready=None))
        events.append(dict(kind="request", robot=i, window=w, arrival=arrival, seen_ns=seen))
        return dict(h, enqueued=arrival)

    for w in (1, 2, 3):
        cap = w*TTL
        if w == 2:
            old = request(2, 1, cap-20*MS, cap+15*MS)
        q = {}
        for i in range(3 if w == 2 else 2):
            arrival = cap+((4 if w == 1 else 16)+i)*MS
            q[str(i)] = request(i, w, arrival, arrival)
            if w == 1:
                begin = arrival+1
                wait = {"fixed": 9, "single": 65, "proactive": 15, "guarded": 15}[mode]
                passes.append(dict(begin=begin, end=begin+2, until=cap+wait*MS,
                                   pending=[[j, w] for j in range(len(q))], seen=len(events)))
        if w == 1:
            # These drains were not visible at either of the first two passes.
            for c in clients[3:]:
                c["steps"][-1]["end"] = cap+25*MS
                events.append(dict(kind="drain", robot=c["robot"], window=0,
                                   arrival=cap+25*MS, seen_ns=cap+25*MS+c["robot"]))
        if w == 2:
            ledger.append(dict(kind="superseded", request=old, decision=arrival+2))
            clients[2]["requests"][0]["ready"] = arrival+1
        # At this time one client fits the updated service profile, two do not.
        begin = cap+135*MS
        passes.append(dict(begin=begin, end=begin+2, until=begin, seen=len(events),
                           pending=[[j, w] for j in range(len(q))]))
        guarded = mode == "guarded"
        winner = "1" if guarded and w == 2 else "0"
        prior = ([0, 0, 0], [0, 1, 1], [1, 0, 2] if guarded else [0, 2, 2])[w-1]
        finish = begin+10+100*MS
        service = dict(start_ns=begin+10, finish_ns=finish, total_ns=100*MS,
                       transform_ns=20*MS, sample_ns=79*MS, decode_ns=MS)
        ledger.append(dict(kind="decision", pending=q, decision=begin, prior_denials=prior+[0]*3,
                           batches=[[winner]], denied=sorted(set(q)-{winner}), service=service,
                           sent=finish+10))
        for k in q:
            r = clients[int(k)]["requests"][w-1]
            if k == winner:
                r.update(actions=[1], ready=cap+TTL if w == 2 else finish+20)
            else:
                r.update(ready=begin+5)
    for c in clients[:3]:
        events.append(dict(kind="drain", robot=c["robot"], window=len(c["requests"]),
                           arrival=4*TTL, seen_ns=4*TTL+c["robot"]))
    return row


def replay(row, cfg=CFG):
    samples, counts = defaultdict(list), Counter()
    verify(row, cfg, samples, counts)
    return summarize(samples, counts)


class Dispatch(TestCase):
    def test_priority_and_receipts(self):
        for mode in ("fixed", "single", "proactive", "guarded"):
            result = replay(trace(mode))
            counts = result["counts"]
            self.assertEqual((counts["passes"], counts["wait_passes"], counts["decisions"]), (5, 2, 3))
            self.assertEqual(counts["interrupted_waits"], 1)
            self.assertEqual(counts["single_vs_proactive_different"], 2)
            self.assertEqual(counts["single_longer"], 2)
            self.assertEqual(counts["superseded"], 1)
            self.assertEqual((counts["served"], counts["denied"], counts["late"]), (3, 5, 1))
            self.assertEqual(counts["informative_decisions"], 2)
            changes = 1 if mode == "guarded" else 2
            for field in ("changed_denials", "changed_first_batch"):
                self.assertEqual(counts["guarded_"+field], changes)
                self.assertEqual(counts["actual_"+field], int(mode == "guarded"))
            self.assertEqual(result["widths"]["1"], 3)
            self.assertEqual(counts["over_service_1"], 3)
            self.assertEqual(counts["over_return"], 1)
            times = result["durations"]
            self.assertEqual(times["different_target_gap"]["p95_ns"], 50*MS)
            self.assertEqual(times["final_decision_to_model"]["p95_ns"], 10)
            self.assertEqual(times["wait_evaluation"]["sum_ns"], 4)
            self.assertEqual(times["evaluation"]["sum_ns"],
                             times["cumulative_evaluation_per_decision"]["sum_ns"])

    def test_guarded_strict_second_slot(self):
        # The two highest priorities cannot both fit. The second would expire at 200 ns.
        q = {str(i): dict(capture=t, enqueued=i) for i, t in enumerate((180, 200, 300))}
        result = priority_oracle(q, TTL, {1: 100}, 0, 0, [["0"], ["2"]], [9, 3, 0])
        self.assertEqual(result, [["0"], ["2"]])

    def test_provisional_admission_keeps_streak(self):
        # Two sequential singletons fit at the second decision. An actual slow
        # service then leaves too little slack to dispatch the provisional job.
        cfg = dict(CFG, profile_ns={str(i): (60 if i == 1 else 150)*MS for i in range(1, 7)})
        row = trace()
        for wait in row["passes"][:2]:
            wait["until"] = TTL+65*MS
        p, d = row["passes"][3], row["ledger"][2]
        now = p["begin"]-20*MS
        p.update(begin=now, end=now+2, until=now)
        d.update(decision=now, batches=[["1"], ["2"]], denied=["0"])
        after = d["sent"]+1
        row["passes"].insert(4, dict(begin=after, end=after+2, until=after,
                                     pending=[[2, 2]], seen=p["seen"]))
        row["ledger"].insert(3, dict(kind="decision", pending={"2": d["pending"]["2"]},
                                     decision=after, prior_denials=[1, 0, 1, 0, 0, 0],
                                     batches=[], denied=["2"], sent=after+4))
        row["robots"][2]["requests"][1]["ready"] = after+10
        self.assertEqual(replay(row, cfg)["counts"]["decisions"], 4)
        row["ledger"][3]["prior_denials"][2] = 0
        with self.assertRaisesRegex(ValueError, "denial history"):
            replay(row, cfg)

    def test_tampering(self):
        source = trace()
        for mutation in (
                lambda r: r["passes"][0].update(until=TTL+20*MS),
                lambda r: r["passes"][1].update(seen=1, pending=[[0, 1]]),
                lambda r: r["passes"][1].update(pending=[[0, 1]]),
                lambda r: r["events"][0].update(seen_ns=2*TTL),
                lambda r: r["events"][-1].update(window=1),
                lambda r: r["events"].pop(),
                lambda r: r["ledger"][1].update(decision=TTL),
                lambda r: r["ledger"][1]["request"].update(window=2),
                lambda r: r["ledger"][2].update(prior_denials=[0, 1, 0, 0, 0, 0]),
                lambda r: r["ledger"][2].update(batches=[["0"]], denied=["1", "2"]),
                lambda r: r["ledger"][2].update(denied=["0"]),
                lambda r: r["ledger"][2].update(batches=[]),
                lambda r: r["ledger"][2]["service"].update(total_ns=0),
                lambda r: r["ledger"][2]["service"].update(start_ns=TTL),
                lambda r: r["ledger"][3].update(prior_denials=[1, 1, 2, 0, 0, 0]),
                lambda r: r["robots"][1]["requests"][0].update(actions=[0]),
                lambda r: r["robots"][1]["requests"][1].update(ready=2*TTL),
                lambda r: r["robots"][2]["requests"][0].update(actions=[0])):
            with self.subTest(line=mutation.__code__.co_firstlineno):
                row = deepcopy(source)
                mutation(row)
                with self.assertRaises(ValueError):
                    replay(row)
