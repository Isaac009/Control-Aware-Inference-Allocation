"""Reconcile all four potential outcomes per tape with the saved action ledgers."""
import argparse
from collections import Counter
import csv
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import median

from b0.control import PERIOD, TTL
from b0.value import score


def check(ok, message):
    if not ok:
        raise ValueError(message)


def valid(chunk):
    return len(chunk)==10 and all(len(cmd)==7 and all(math.isfinite(v) for v in cmd) for cmd in chunk)


def history(info, client, initial, tick, h, first_chunk, first_key):
    seq = info["w"]
    old = initial if seq==1 else client["requests"][seq-2]["actions"]
    t = 5*seq
    last = client["steps"][t-1]["command"]
    check(h and old is not None and h[0]["observation"]==info["observation"] and
          h[0]["actions"]==first_chunk and h[0]["key"]==first_key, "initial condition")
    done = False
    steps = []
    for offset, window in enumerate(h):
        expected = 3 if offset else tick
        new = window["actions"]
        check(window["w"]==seq+offset and window["tick"]==expected and
              bool(window["observation"]) and type(window["key"]) is int and
              ((expected is None and new is None) or (expected is not None and valid(new))),
              "unexpected intervention or incomplete chunk")
        check(1<=len(window["steps"])<=5,"empty or long control window")
        for j, step in enumerate(window["steps"]):
            check(not done and t < info["horizon"] and step["t"]==t+1, "episode clock")
            if new is not None and j>=expected:
                tag,cmd = "new",new[j]
            elif old is not None:
                tag,cmd = "old",old[5+j]
            else:
                tag,cmd = "fallback",[0.]*6+[last[-1]]
            check(step["source"]==tag and step["command"]==cmd and step["state"] and
                  type(step["done"]) is bool,"invalid action source or terminal")
            done, last = step["done"],cmd
            t += 1
            steps.append(step)
        check(done or len(window["steps"])==5,"truncated window")
        old = new
    check(done or t==info["horizon"],"missing terminal or horizon")
    return int(done), steps


def report(root, fleet, screen):
    meta = json.loads((root/"manifest.json").read_text())
    raw = screen.read_bytes()
    chosen = json.loads(raw)["pilot"]
    check(meta["records"]==chosen and meta["screen_sha256"]==sha256(raw).hexdigest()
          and meta["draws"]==4 and meta["continuation"]==3, "changed screen")
    pairs, audit_rows, hashes = [], [], {}
    totals = Counter()
    cost_differences = []
    tape_keys = set()
    for idx, rec in enumerate(chosen):
        data = (fleet/(rec["name"]+".json")).read_bytes()
        check(sha256(data).hexdigest()==rec["sha256"],"fleet changed")
        row = json.loads(data)
        details = json.loads((root/f"case_{idx}.json").read_bytes())
        people = details["clients"]
        d = row["ledger"][rec["index"]]
        group = d["batches"][0]
        a,b = rec["grant"],rec["swap_in"]
        pos = group.index(a)
        check(details["record"]==rec and group==details["group"] and details["position"]==pos
              and b in d["denied"],"case assignment")
        roster = json.loads((fleet/f'clients_{row["block"]}.json').read_text())
        for key,p in zip((a,b),people):
            m = roster[int(key)]
            r = d["pending"][key]
            check(p["client"]==key and p["task"]==m["name"] and p["start"]==m["start"]
                  and p["w"]==r["window"] and p["observation"]==r["observation"] and p["source"]
                  and p["horizon"]==(280 if m["suite"]=="libero_object" else 300), "prefix record")
        recipient = row["robots"][int(a)]["requests"][people[0]["w"]-1]
        delay = recipient["ready"] - recipient["capture"]
        totals["actual_on_time"] += delay<TTL
        totals["same_pair_both_checks"] += all(rec["same_pair_support"].values())
        trial = dict(name=rec["name"],tasks=[c["task"] for c in people],outcomes=[])
        per_case = dict(name=rec["name"], observed_delay_ms=delay/1e6, actual_tick=delay//PERIOD+1,
                        actual_on_time=delay<TTL, draws=[])
        seen = set()
        for draw in range(4):
            path = root/f"case_{idx}_draw_{draw}.json.gz"
            blob = path.read_bytes()
            hashes[path.name] = sha256(blob).hexdigest()
            result = json.loads(gzip.decompress(blob))
            check(result["index"]==idx and result["draw"]==draw and result["grant_position"]==draw%2
                  and len(result["histories"])==4 and len(result["services"])==2,"incomplete draw")
            one,two = result["services"]
            cost_differences.append(abs(one["timing"]["total_ns"]-two["timing"]["total_ns"]))
            check(one["members"]==group and two["members"]==[b if k==a else k for k in group],
                  "wrong peer or position")
            for replay in (one,two):
                check(len(replay["keys"])==len(replay["actions"])==len(group)
                      and all(valid(y) for y in replay["actions"]), "wrong service size")
            for j,k in enumerate(group):
                if k!=a:
                    check(one["keys"][j]==two["keys"][j]==d["pending"][k]["key"] and
                          one["actions"][j]==two["actions"][j],"peer changed")
            labels, lengths, divergence = [], [], []
            for i,person in enumerate(people):
                service = result["services"][i]
                key = service["keys"][pos]
                check(key not in seen and key not in tape_keys,"reused intervention draw")
                seen.add(key)
                full = result["histories"][2*i:2*i+2]
                steps = []
                for arm,h in enumerate(full):
                    granted = arm==0
                    robot = int(person["client"])
                    y,path_steps = history(person,row["robots"][robot],row["initial"][robot],
                        rec["ticks"][i] if granted else None,h,
                        service["actions"][pos] if granted else None,key)
                    labels.append(y)
                    lengths.append(path_steps[-1]["t"])
                    steps.append(path_steps)
                    totals["branches"] += 1
                    totals["steps"] += len(path_steps)
                    totals["completed"] += y
                    totals["grant_success" if granted else "denial_success"] += y
                    totals["fallback_steps"] += sum(s["source"]=="fallback" for s in path_steps)
                check(all(x["key"]==y["key"] for x,y in zip(*full)),"unmatched future tape")
                for w in max(full,key=len):
                    check(w["key"] not in tape_keys,"duplicate tape key across cases or offsets")
                    tape_keys.add(w["key"])
                for x,y in zip(*full):
                    if x["observation"]==y["observation"] and x["actions"] and y["actions"]:
                        check(x["actions"]==y["actions"], "divergent answer from identical input and key")
                first = next((j for j,(x,y) in enumerate(zip(*steps))
                              if x["command"] != y["command"]),None)
                divergence.append(first)
                check(first is None or first>=rec["ticks"][i],"premature divergence")
                for j,(x,y) in enumerate(zip(*steps)):
                    if j==first:
                        break
                    check(x["state"]==y["state"] and x["done"]==y["done"],"state mismatch before treatment")
                totals["pairs_with_action_change"] += first is not None
                totals["rescues"] += labels[-2]>labels[-1]
                totals["spoils"] += labels[-2]<labels[-1]
            check(labels==result["outcomes"],"terminal label mismatch")
            trial["outcomes"].append(labels)
            totals["deadline_completions"] += labels[0]+labels[3]
            totals["alternative_completions"] += labels[1]+labels[2]
            per_case["draws"].append(dict(outcomes=labels, terminal_steps=lengths,
                                          first_different_index=divergence))
        pairs.append(trial)
        audit_rows.append(per_case)
    check(len(list(root.glob("case_*_draw_*.json.gz")))==4*len(chosen),"unexpected records")
    timing = dict(n=len(cost_differences), median_abs_gap_ns=median(cost_differences),
                  max_abs_gap_ns=max(cost_differences),
                  scope="Wall time of offline label generation, including JIT on first use. "
                        "Only fixed slot timings affect simulated actions.")
    return dict(totals=totals, scoring=score(pairs), cases=audit_rows, hashes=hashes,
                service_check=timing,
                scope="Single grant intervention at injected timing, native success only. "
                      "Equal batch shapes and peer outputs. No live throughput comparison.")


def write_csv(result,path):
    with path.open("w",newline="") as f:
        out = csv.writer(f,lineterminator="\n")
        out.writerow(["trial","task_A","task_B","draw","A_grant","A_denied","B_grant","B_denied",
                      "deadline","alternative","held_out_recipient","held_out_gain",
                      "A_first_changed_index","B_first_changed_index"])
        for row,c in zip(result["scoring"]["pairs"],result["cases"]):
            for j,d in enumerate(c["draws"]):
                out.writerow([row["name"],*row["tasks"],j,*d["outcomes"],row["edf"][j],
                    row["alternative"][j],row["held_out_recipients"][j//2],
                    row["held_out_gains"][j],*d["first_different_index"]])


if __name__=="__main__":
    p = argparse.ArgumentParser()
    for name in ("root","fleet","screen"):
        p.add_argument(name,type=Path)
    p.add_argument("--csv",type=Path)
    args = p.parse_args()
    result = report(args.root,args.fleet,args.screen)
    if args.csv:
        write_csv(result, args.csv)
    print(json.dumps(result,indent=2,allow_nan=False))
