"""B1 paired native completions at fixed future service, with the full trial census."""

from statistics import mean

from b0.value import score as b0_score


RULES = ("edf", "cue", "earlier_tick", "lower_id", "task_only")
THRESHOLD = 0.01  # Extra completions per assigned robot in the frozen B1 screen.


def _name(row):
    if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not row["name"].strip():
        raise ValueError("Expected a named trial")
    return row["name"]


def _validate(pairs, trials, assigned):
    if type(assigned) is not int or assigned <= 0:
        raise ValueError("Invalid assigned robot denominator")
    if assigned == 105 and len(trials) != 21:
        raise ValueError("B1 requires the 21 trial census")
    if not trials or assigned < len(trials) or len(pairs) > 8:
        raise ValueError("Missing trials, insufficient assignments or pilot cap exceeded")
    census = {}
    for trial in trials:
        name = _name(trial)
        if name in census or "cue" not in trial or trial["cue"] not in (None, "A", "B"):
            raise ValueError(f"{name}: duplicate trial or invalid cue")
        census[name] = trial["cue"]
    eligible = sum(c is not None for c in census.values())
    if 2 * eligible > assigned:
        raise ValueError("Each eligible trial needs two different robots")
    seen = set()
    for row in pairs:
        name = _name(row)
        if (name in seen or row.get("cue") not in ("A", "B")
                or row["cue"] != census.get(name)):
            raise ValueError(f"{name}: repeated, absent or inconsistent trial")
        seen.add(name)
        if type(row.get("block")) is not int or row["block"] not in range(3):
            raise ValueError(f"{name}: invalid block")
        if row.get("cue_type") not in ("contact", "reachable", "both"):
            raise ValueError(f"{name}: invalid cue type")
        for key in ("tasks", "ids", "ticks"):
            if not isinstance(row.get(key), (list, tuple)) or len(row[key]) != 2:
                raise ValueError(f"{name}: expected two {key}")
        if any(not isinstance(t, str) or not t.strip() for t in row["tasks"]):
            raise ValueError(f"{name}: invalid task names")
        if (any(type(i) is not int or i not in range(6) for i in row["ids"])
                or row["ids"][0] == row["ids"][1]):
            raise ValueError(f"{name}: invalid client IDs")
        if any(type(t) is not int or t not in range(1, 6) for t in row["ticks"]):
            raise ValueError(f"{name}: invalid grant ticks")
        if row["cue_type"] != "contact" and row["ticks"]["AB".index(row["cue"])] == 5:
            raise ValueError(f"{name}: no buffered gripper transition is reachable at tick five")
        draws = row.get("outcomes")
        if (not isinstance(draws, (list, tuple)) or len(draws) != 4 or
                any(not isinstance(d, (list, tuple)) or len(d) != 6 or
                    any(type(x) not in (int, bool) or x not in (0, 1) for x in d)
                    for d in draws)):
            raise ValueError(f"{name}: expected four draws of six binary completions")
    return dict(assigned=assigned, trials=len(trials), eligible=eligible,
                no_opportunity=len(trials)-eligible, disagreements=sum(c == "B" for c in census.values()),
                scored=len(pairs), scored_disagreements=sum(p["cue"] == "B" for p in pairs),
                unscored=[n for n, c in census.items() if c and n not in seen],
                missing_disagreements=[n for n, c in census.items() if c == "B" and n not in seen])


def _case(pair, row, pairs, ledger):
    # Other workloads in this block reuse starts and noise. Exclude them all.
    support, effects = [], []
    for task in pair["tasks"]:
        values = [other["grants"][side]["effect"]
                  for src, other in zip(pairs, ledger)
                  if src["block"] != pair["block"]
                  for side, label in zip("AB", src["tasks"]) if label == task]
        support.append(len(values))
        effects.append(mean(values) if values else None)
    ticks, ids = pair["ticks"], pair["ids"]
    recipients = dict(edf="A", cue=pair["cue"],
                      earlier_tick="B" if ticks[1] < ticks[0] else "A",
                      lower_id="B" if ids[1] < ids[0] else "A",
                      task_only="B" if all(support) and effects[1] > effects[0] else "A")
    gains = {k: row["mean_alternative_minus_edf"] if side == "B" else 0
             for k, side in recipients.items()}
    delta = row["alternative_minus_edf"] if pair["cue"] == "B" else [0]*4
    halves = [mean(delta[:2]), mean(delta[2:])]
    return dict(name=row["name"], block=pair["block"], tasks=row["tasks"], ids=list(ids),
                ticks=list(ticks), cue=pair["cue"], cue_type=pair["cue_type"],
                recipients=recipients, gains=gains, task_support=support, task_effects=effects,
                cue_half_gains=halves, repeated_improvement=min(halves) > 0,
                repeated_harm=max(halves) < 0)


def _metrics(cases, ledger, rule):
    gains = [c["gains"][rule] for c in cases]
    wins = losses = rescues = spoils = 0
    for c in cases:
        if c["recipients"][rule] == "B":
            row = ledger[c["name"]]
            delta = row["alternative_minus_edf"]
            wins += sum(x > 0 for x in delta)
            losses += sum(x < 0 for x in delta)
            # Changing EDF to B takes A's grant away and gives one to B.
            a, b = row["grants"]["A"], row["grants"]["B"]
            rescues += a["spoils"] + b["rescues"]
            spoils += a["rescues"] + b["spoils"]
    return dict(n=len(cases), switches=sum(c["recipients"][rule] == "B" for c in cases),
                total_gain=sum(gains), mean_gain=mean(gains) if gains else None,
                robot_rescues=rescues, robot_spoils=spoils,
                wins=wins, losses=losses, ties=4*len(cases)-wins-losses)


def _arm(pairs, coverage, denial):
    # Grant is unchanged. Only the unserved robot's outage length varies.
    ledger = b0_score([dict(name=p["name"], tasks=p["tasks"],
                            outcomes=[[d[0], d[denial], d[3], d[3+denial]]
                                      for d in p["outcomes"]]) for p in pairs])
    rows = ledger["pairs"]
    cases = [_case(p, r, pairs, rows) for p, r in zip(pairs, rows)]
    by_name = {r["name"]: r for r in rows}
    rules = {k: _metrics(cases, by_name, k) for k in RULES}
    filters = dict(contact=lambda c: c["cue_type"] in ("contact", "both"),
                   reachable=lambda c: c["cue_type"] in ("reachable", "both"),
                   both=lambda c: c["cue_type"] == "both",
                   contact_only=lambda c: c["cue_type"] == "contact",
                   reachable_only=lambda c: c["cue_type"] == "reachable",
                   equal_ticks=lambda c: c["ticks"][0] == c["ticks"][1],
                   unequal_ticks=lambda c: c["ticks"][0] != c["ticks"][1],
                   disagreements=lambda c: c["cue"] == "B",
                   task_supported=lambda c: all(c["task_support"]))
    subgroups = {k: _metrics([c for c in cases if test(c)], by_name, "cue")
                 for k, test in filters.items()}
    total = rules["cue"]["total_gain"]
    assigned = coverage["assigned"]
    radius = 2 * len(coverage["missing_disagreements"])
    bounds = [(total-radius) / assigned, (total+radius) / assigned]
    blocks = sorted({c["block"] for c in cases if c["repeated_improvement"]})
    margins = {k: (total - rules[k]["total_gain"]) / len(cases) if cases else None
               for k in ("earlier_tick", "lower_id", "task_only")}
    summary = dict(
        denials=denial, n_pairs=len(cases), n_draws=4*len(cases),
        total_cue_gain=total, mean_cue_gain=rules["cue"]["mean_gain"],
        gain_per_assigned=None if radius else total / assigned, bounds_per_assigned=bounds,
        ceiling_per_assigned=2 * coverage["disagreements"] / assigned,
        repeat_cases=sum(c["repeated_improvement"] for c in cases), repeat_blocks=blocks,
        repeat_harms=sum(c["repeated_harm"] for c in cases),
        cue_minus_alternatives=margins, threshold=THRESHOLD,
        lower_meets_threshold=bounds[0] >= THRESHOLD,
        upper_below_threshold=bounds[1] < THRESHOLD,
        replicated_across_blocks=len(blocks) >= 2,
        beats_scored_alternatives=bool(cases) and all(m > 0 for m in margins.values()),
        task_support_complete=bool(cases) and all(all(c["task_support"]) for c in cases),
    )
    return dict(summary=summary, ledger=ledger, cases=cases, rules=rules, subgroups=subgroups)


def score(pairs, trials, assigned=105):
    """Compare preselected B1 grants with the deadline recipient A.

    Trials list every assignment context, including cue=None for no opportunity.
    Each scored trial has four draws of [A grant, A deny once, A deny twice,
    B grant, B deny once, B deny twice]. Gains are differences in native counts.
    Conditional means weight trials equally. Bounds cover unscored cue switches
    only and do not quantify sampling uncertainty. A repeated block requires a
    strict improvement in both halves of at least one case in that block.
    """
    if not isinstance(pairs, (list, tuple)) or not isinstance(trials, (list, tuple)):
        raise ValueError("Expected a list of pairs and a list of trial records")
    coverage = _validate(pairs, trials, assigned)
    return dict(coverage=coverage, primary=_arm(pairs, coverage, 1),
                secondary=_arm(pairs, coverage, 2),
                scope="Fixed-service paired screen. Rule wins, losses and ties count draws. "
                      "Contact and reachable subgroups overlap. The B0 ledger is diagnostic. "
                      "Secondary stress cannot qualify the primary test. Check service support "
                      "separately. No fleet throughput or independent-draw inference.")
