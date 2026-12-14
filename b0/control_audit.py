"""Offline audit of paired b0.qualify traces, independent of the policy and controller."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

from caia.controls_report import TASKS


MASK = [5, 6]
LATCH = 3
PREFIX = 5 * MASK[0]
ONSET = PREFIX + LATCH + 1             # 1-based executed command, not window index
FALLBACK = PREFIX + 5 + 1
RECOVERY = 5 * (MASK[-1] + 1) + LATCH + 1
DELAYS = [None, 250_000_000, 300_000_000]


def _command(x):
    return (isinstance(x, list) and len(x) == 7
            and all(type(v) in (int, float) and math.isfinite(v) for v in x))


def _check_step(row, t, source, command):
    if (type(row["t"]) is not int or row["t"] != t or type(row["done"]) is not bool
            or not row["state"] or not _command(row["command"])
            or row["source"] != source or row["command"] != command):
        raise ValueError(f"Invalid step, action source or command at step {t}")


def _episode(record, masked):
    length, horizon, success = record["length"], record["horizon"], record["success"]
    if (type(length) is not int or type(horizon) is not int or not 0 < length <= horizon
            or type(success) is not bool or (not success and length != horizon)
            or len(record["windows"]) != (length + 4) // 5):
        raise ValueError("Inconsistent episode horizon, length or terminal status")
    steps = []
    previous = None
    for w, win in enumerate(record["windows"]):
        allowed = not (masked and w in MASK)
        actions = win["actions"]
        if (win["w"] != w or win["accepted"] is not allowed or not win["observation"]
                or type(win["key"]) is not int or len(actions) != 10
                or not all(map(_command, actions))
                or len(win["steps"]) != min(5, length - 5*w)):
            raise ValueError(f"Invalid window {w} or admission decision")
        for j, row in enumerate(win["steps"]):
            t = 5*w + j + 1
            if allowed and (w == 0 or j >= LATCH):
                source, command = "new", actions[j]
            elif previous is not None:
                source, command = "old", previous[5+j]
            else:
                source, command = "fallback", [0.0]*6 + [steps[-1]["command"][6]]
            _check_step(row, t, source, command)
            if row["done"] != (t == length and success):
                raise ValueError(f"Incorrect terminal flag at step {t}")
            steps.append(row)
        previous = actions if allowed else None
    return steps


def _controls(masked, steps):
    controls = masked["controls"]
    if len(steps) <= PREFIX:
        if controls is not None:
            raise ValueError("Outage snapshot after terminal")
        return dict(passed=False, reached=False)
    if not controls or controls["prefix"] != PREFIX or not controls["snapshot"]:
        raise ValueError("Missing or misplaced control snapshot")
    paths = controls["paths"]
    if [p["delay"] for p in paths] != DELAYS:
        raise ValueError("Expected denial, deadline and one-tick-late controls")
    old = masked["windows"][MASK[0]-1]["actions"]
    for path in paths:
        rows = path["states"]
        if (not path["final"] or not 1 <= len(rows) <= 15
                or (len(rows) < 15 and not rows[-1]["done"])):
            raise ValueError("Truncated control")
        for j, row in enumerate(rows):
            source, command = (("old", old[5+j]) if j < 5 else
                               ("fallback", [0.0]*6 + [old[9][6]]))
            _check_step(row, PREFIX+j+1, source, command)
            if row["done"] and j != len(rows)-1:
                raise ValueError("Post-terminal control steps")
    baseline = paths[0]["states"]
    identical = all(p["states"] == baseline for p in paths[1:])
    finals = all(p["final"] == paths[0]["final"] for p in paths[1:])
    # Through command 38 the masked trial should reproduce the denial control.
    before_recovery = steps[PREFIX:RECOVERY-1] == baseline[:RECOVERY-1-PREFIX]
    return dict(passed=identical and finals and before_recovery, reached=True,
                delay_ns=DELAYS, denial_steps=len(baseline), identical_paths=identical,
                identical_finals=finals, matches_masked_until_recovery=before_recovery)


def _pair(meta, expected, reference, masked):
    if ((meta["suite"], meta["task_id"], meta["name"]) != expected
            or meta["freq"] != 20 or meta["start"] != 5
            or not all(meta[k] for k in ("initial", "observation", "bddl_sha256"))
            or reference["controls"] is not None or reference["horizon"] != masked["horizon"]):
        raise ValueError("Task, start, frequency, horizon or control assignment mismatch")
    a, b = _episode(reference, False), _episode(masked, True)
    if any(r["windows"][0]["observation"] != meta["observation"] for r in (reference, masked)):
        raise ValueError("Window-zero observation differs from assigned task metadata")
    controls = _controls(masked, b)
    common = list(zip(reference["windows"], masked["windows"]))
    keys_match = all(x["key"] == y["key"] for x, y in common)
    prefix_match = (a[:ONSET-1] == b[:ONSET-1] and all(
        x["observation"] == y["observation"] and x["actions"] == y["actions"]
        for x, y in common[:MASK[0]+1]))

    def first_difference(field):
        return next((x["t"] for x, y in zip(a, b) if x[field] != y[field]), None)

    onset = first_difference("source")
    fallback = [r["t"] for r in b if r["source"] == "fallback"]
    recovery = next((r["t"] for r in b if r["t"] >= FALLBACK and r["source"] == "new"), None)
    recovered = fallback == list(range(FALLBACK, RECOVERY)) and recovery == RECOVERY
    passed = keys_match and prefix_match and onset == ONSET and controls["passed"] and recovered
    return dict(name=meta["name"], horizon=reference["horizon"], passed=passed,
                reference=dict(length=len(a), success=reference["success"]),
                masked=dict(length=len(b), success=masked["success"]),
                paired_keys=keys_match, prefix_match=prefix_match, onset_step=onset,
                first_command_difference=first_difference("command"),
                first_state_difference=first_difference("state"), controls=controls,
                fallback_steps=fallback, recovery_step=recovery, recovery_observed=recovered)


def report(root: Path) -> dict:
    hashes = {}

    def load(name):
        data = (Path(root) / name).read_bytes()
        hashes[name] = hashlib.sha256(data).hexdigest()
        return json.loads(data)

    manifest = load("manifest.json")
    if (manifest["timing"] != "injected" or manifest["latch"] != LATCH
            or manifest["masked"] != MASK or manifest["start"] != 5):
        raise ValueError("Unexpected timing or masked windows")
    meta, refs, masked = load("tasks.json"), load("reference.json"), load("masked.json")
    if any(len(rows) != len(TASKS) for rows in (meta, refs, masked)):
        raise ValueError("Need four tasks and one paired trace per task")
    tasks = [_pair(*args) for args in zip(meta, TASKS, refs, masked)]
    return dict(passed=all(t["passed"] for t in tasks), tasks=tasks, sha256=hashes,
                expected_onset_step=ONSET, expected_recovery_step=RECOVERY,
                scope="One-based command steps. Injected denials and deterministic replay. "
                      "Recovery denotes resumed use of a fresh chunk, independent of task success. "
                      "Control paths exercise the same empty-response input. They do not "
                      "establish rejection under real concurrent message delivery.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    result = report(parser.parse_args().run)
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(0 if result["passed"] else 1)
