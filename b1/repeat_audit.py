"""Fresh-process replication of every original paired intervention. No pooling."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from itertools import combinations
import gzip
import json
from pathlib import Path

from b1.paired_audit import assignment, check, history, prefix, services
from b1.value import score


def compare(row, rec, info, first, second, counts, differences):
    people = info["clients"]
    pos = info["position"]
    event = row["ledger"][rec["index"]]
    draw = first["draw"]
    for record in (first,second):
        check(record["draw"] == draw and record["index"] == first["index"]
              and record["grant_position"] == draw%3 and len(record["histories"]) == 6,
              "misaligned records")
        services(record["services"], event, pos, rec["swap_in"], row)
    for i, (a,b) in enumerate(zip(first["services"],second["services"])):
        check(a["keys"] == b["keys"], "changed intervention keys")
        counts["services"] += 1
        counts["identical_services"] += a["actions"] == b["actions"]
    outcomes = []
    histories = second["histories"]
    for role, (x, y) in enumerate(zip(first["histories"], histories)):
        side, arm = divmod(role, 3)
        who = people[side]
        robot = int(who["client"])
        service = second["services"][side]
        paths = [s for w in x for s in w["steps"]]
        path = history(who, row["robots"][robot],row["initial"][robot],rec["ticks"][side],
                       arm,y,service["actions"][pos],service["keys"][pos])
        outcomes.append(int(path[-1]["done"]))
        first_diff = prefix(paths, path)
        counts["histories"] += 1
        counts["identical_histories"] += x == y
        counts["identical_commands"] += first_diff is None and len(paths) == len(path)
        counts["identical_outcomes"] += paths[-1]["done"] == path[-1]["done"]
        counts["identical_lengths"] += len(paths) == len(path)
        if x != y:
            differences.append(dict(draw=draw, robot="AB"[side], denial=arm, first_command=first_diff,
                                    steps=[len(paths),len(path)], outcomes=[int(paths[-1]["done"]),outcomes[-1]]))
        for h, (u,v) in enumerate(zip(x,y)):
            check(all(u[k] == v[k] for k in ("key","w","tick")), "changed keys or intervention")
            if first_diff is not None and 5*h > first_diff:
                break
            counts["comparable_views"] += 1
            counts["different_views"] += u["observation"] != v["observation"]
            if h and u["observation"] == v["observation"] and u["actions"] is not None:
                counts["same_focal_input_followups"] += 1
                counts["changed_focal_chunks"] += u["actions"] != v["actions"]
        live = row["robots"][robot]
        delta = prefix(path, live["steps"][5*who["w"]:])
        for j, (w, r) in enumerate(zip(y, live["requests"][who["w"]-1:])):
            if delta is not None and 5*j > delta:
                break
            counts["live_comparisons"] += 1
            counts["live_mismatches"] += w["observation"] != r["observation"]
    check(outcomes == second["outcomes"], "changed label")
    for i in (0,3):
        for a,b in combinations(range(i,i+3),2):
            ha,hb = histories[a], histories[b]
            paths = [[s for w in h for s in w["steps"]] for h in (ha,hb)]
            changed = prefix(*paths, rec["ticks"][i//3] if a==i else 8)
            for j,(u,v) in enumerate(zip(ha,hb)):
                check(u["key"] == v["key"], "unmatched noise")
                if changed is None or 5*j <= changed:
                    counts["within_draw_comparisons"] += 1
                    counts["within_draw_mismatches"] += u["observation"] != v["observation"]
                if u["observation"] == v["observation"] and u["actions"] and v["actions"]:
                    check(u["actions"] == v["actions"], "inconsistent within-draw feedback")
    # Require all six branches to be present. No inference about padding or absent outputs.
    for left,right in zip(zip(*first["histories"]),zip(*histories)):
        if left[0]["w"] == people[0]["w"]:
            continue
        counts["full_followup_batches"] += 1
        if all(a["observation"] == b["observation"] and a["key"] == b["key"] for a,b in zip(left,right)):
            counts["matching_full_inputs"] += 1
            counts["changed_logged_outputs"] += any(a["actions"] != b["actions"] for a,b in zip(left,right))
    return outcomes


def report(fleet, original, repeat, screen):
    digest = {}
    def read(path):
        blob = path.read_bytes()
        digest[path.parent.name+"/"+path.name] = sha256(blob).hexdigest()
        return json.loads(gzip.decompress(blob) if path.suffix == ".gz" else blob)
    base = read(original/"manifest.json")
    rerun = read(repeat/"manifest.json")
    for k in ("settings","versions","libero","openpi","sha256","b0_sources","screen_sha256",
              "records","draws","continuation","denial_windows","timing"):
        check(base[k] == rerun[k],"changed "+k)
    for key,h in base["b1_sources"].items():
        check(rerun["b1_sources"][key] == h,"code drift")
    selection = json.loads(screen.read_bytes())
    check(base["screen_sha256"] == sha256(screen.read_bytes()).hexdigest()
          and base["records"] == selection["pilot"], "screen changed")
    cases, pairs, pooled = [], [], Counter()
    focal, redirects = set(), set()
    for j,rec in enumerate(selection["pilot"]):
        filename = rec["name"]+".json"
        row = read(fleet/filename)
        check(digest[fleet.name+"/"+filename] == rec["sha256"], "trial changed")
        name = f"case_{j}.json"
        info = read(repeat/name)
        check(read(original/name) == info, "capture or roster changed")
        assignment(rec, row, info, read(fleet/f'clients_{rec["block"]}.json'))
        for client in info["clients"]:
            start = (client["task"], client["start"])
            focal.add(start)
            if rec["cue"] == "B":
                redirects.add(start)
        stats, differences, labels = Counter(), [], []
        for draw in range(4):
            f = f"case_{j}_draw_{draw}.json.gz"
            a,b = read(original/f),read(repeat/f)
            check(a["index"] == j and a["draw"] == draw, "wrong draw")
            labels.append(compare(row,rec,info,a,b,stats,differences))
        cases.append(dict(name=rec["name"], cue=rec["cue"], counts=stats, differences=differences))
        pooled.update(stats)
        pair = {k:rec[k] for k in ("name","block","cue","cue_type","ticks")}
        pair.update(tasks=[c["task"] for c in info["clients"]], ids=[int(c["client"]) for c in info["clients"]],
                    outcomes=labels)
        pairs.append(pair)
    check(len(list(repeat.glob("case_*"))) == 5*len(cases), "extra cases")
    return dict(cases=cases, counts=pooled, scoring=score(pairs,selection["trials"],105), sha256=digest,
                task_start_pairs=sorted(focal), redirect_task_start_pairs=sorted(redirects),
                scope="Same scheduled cases, original then repeat. Identical services compare all actions "
                      "in same-width intervention batches. Follow-up batches compare logged observations, "
                      "noise keys and unmasked chunks only while all six branches are active. Timings are "
                      "excluded. No pooling. Draw and case indices in trace files are zero-based.")


if __name__ == "__main__":
    p = ArgumentParser()
    for k in ("fleet","original","repeat","screen"):
        p.add_argument(k, type=Path)
    args = p.parse_args()
    print(json.dumps(report(args.fleet,args.original,args.repeat,args.screen), sort_keys=True, indent=2))
