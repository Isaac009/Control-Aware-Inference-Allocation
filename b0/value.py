"""Descriptive B0 scores in native completions per two-robot opportunity."""

from itertools import combinations
from statistics import mean


def _preference(delta):
    return "A" if delta < 0 else "B" if delta > 0 else "tie"


def _grant(granted, denied):
    """Rescues and spoils are oriented from denial to grant for this robot."""
    return dict(granted=sum(granted), denied=sum(denied),
                rescues=sum(g > d for g, d in zip(granted, denied)),
                spoils=sum(g < d for g, d in zip(granted, denied)),
                effect=mean(granted) - mean(denied))


def _pair(row):
    if not isinstance(row, dict):
        raise ValueError("Expected a trial record")
    name, tasks, draws = (row.get(k) for k in ("name", "tasks", "outcomes"))
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Missing trial name")
    if (not isinstance(tasks, (tuple, list)) or len(tasks) != 2 or
            any(not isinstance(t, str) or not t.strip() for t in tasks)):
        raise ValueError(f"{name}: expected two task names")
    if (not isinstance(draws, (tuple, list)) or len(draws) != 4 or
            any(not isinstance(r, (tuple, list)) or len(r) != 4 or
                any(type(x) not in (int, bool) or x not in (0, 1) for x in r)
                for r in draws)):
        raise ValueError(f"{name}: expected four draws of four binary outcomes")

    ag, ad, bg, bd = zip(*draws)
    edf = [g + d for g, d in zip(ag, bd)]
    alternative = [d + g for d, g in zip(ad, bg)]
    delta = [b - a for a, b in zip(edf, alternative)]
    preferences = [_preference(sum(delta[:2])), _preference(sum(delta[2:]))]
    stable = preferences[0] if preferences[0] == preferences[1] != "tie" else None
    # Indexed by scoring half. Each decision uses only the opposite half.
    recipients = ["B" if pref == "B" else "A" for pref in reversed(preferences)]
    held_out = [delta[i] if recipients[i // 2] == "B" else 0 for i in range(4)]
    return dict(name=name, tasks=list(tasks), outcomes=[list(r) for r in draws],
                grants={"A": _grant(ag, ad), "B": _grant(bg, bd)},
                edf=edf, alternative=alternative, alternative_minus_edf=delta,
                mean_alternative_minus_edf=mean(delta), half_preferences=preferences,
                stable_recipient=stable, stable_task=tasks["AB".index(stable)] if stable else None,
                held_out_recipients=recipients, held_out_gains=held_out,
                mean_held_out_gain_over_edf=mean(held_out))


def score(pairs):
    """Score complete, preselected trials without dropping ties or failures.

    Each record has a unique name, tasks [A, B] and four outcomes in draw order.
    A receives the tuned deadline grant. Each draw gives binary completions in
    order [A granted, A denied, B granted, B denied]. A shift compares the
    preferred *task* in two distinct trials where both halves strictly agree.
    Trial names do not establish independent starts or valid timing controls.
    """
    rows = [_pair(row) for row in pairs]
    if len({r["name"] for r in rows}) != len(rows):
        raise ValueError("Expected one opportunity per unique trial name")

    shifts = []
    for a, b in combinations(rows, 2):
        tasks = sorted(a["tasks"])
        if (tasks == sorted(b["tasks"]) and a["stable_task"] and b["stable_task"]
                and a["stable_task"] != b["stable_task"]):
            shifts.append(dict(tasks=tasks, trials=[a["name"], b["name"]],
                               preferred_tasks=[a["stable_task"], b["stable_task"]]))

    gain = mean(r["mean_held_out_gain_over_edf"] for r in rows) if rows else None
    summary = dict(
        n_pairs=len(rows), n_draws=4 * len(rows), n_shifts=len(shifts),
        draw_ties=sum(r["alternative_minus_edf"].count(0) for r in rows),
        half_ties=sum(r["half_preferences"].count("tie") for r in rows),
        pair_ties=sum(r["mean_alternative_minus_edf"] == 0 for r in rows),
        stable_a=sum(r["stable_recipient"] == "A" for r in rows),
        stable_b=sum(r["stable_recipient"] == "B" for r in rows),
        opposite_halves=sum(set(r["half_preferences"]) == {"A", "B"} for r in rows),
        mean_alternative_minus_edf=mean(r["mean_alternative_minus_edf"] for r in rows)
        if rows else None,
        mean_held_out_gain_over_edf=gain,
    )
    if not rows:
        reason = "no_opportunities"
    elif not shifts:
        reason = "no_replicated_task_shift"
    elif gain <= 0:
        reason = "nonpositive_held_out_gain"
    else:
        reason = "task_shift_and_positive_held_out_gain"
    return dict(status="screen_signal" if shifts and gain > 0 else "inconclusive",
                reason=reason, pairs=rows, summary=summary, shifts=shifts,
                scope="Descriptive screen only. Shift comparisons may share trials. "
                      "Check independence, execution and service validity separately. "
                      "No fleet throughput, significance or generalization estimate.")
