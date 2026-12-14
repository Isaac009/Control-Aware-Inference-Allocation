"""Deterministic simulation controls and independent reference episodes.

Timing interventions use fixed tick indices. Wall times here are not a fleet trial.
A masked answer is computed only to challenge rejection of an obsolete response.
"""
import argparse
from pathlib import Path

import numpy as np
import vla_adapter as va
from caia.inference import FrozenPolicy, save
from caia.probe import create
from b0.common import provenance
from b0.control import accept, select, PERIOD, TTL

LATCH = 3
OUTAGE = (5, 6)


def block(task, old, new, last, latch):
    records = []
    for j in range(5):
        tag, command = select(old, new, j, latch, last)
        last = np.asarray(command, dtype=np.float64)
        before = float(task.data.time)
        done = task.step(last, render=j == 4)
        assert abs(float(task.data.time) - before - 0.05) < 1e-8
        assert np.isfinite(task.state_vector()).all()
        records.append(dict(t=task.t, source=tag, command=last.tolist(),
                            state=va.arr_sha(task.state_vector()), done=bool(done)))
        if done:
            break
    return last, records


def controls(task, old, last, prefix):
    snap = task.snapshot()
    paths = []
    for delay in (None, TTL, TTL+PERIOD):
        task.restore(snap)
        x = last
        steps = []
        prev = old
        for w in range(5, 8):
            # Check both an expired release and a superseded sequence.
            if delay is not None:
                assert not accept(w, w, w*TTL+delay, w*TTL)
                assert not accept(w-1, w, w*TTL+1, w*TTL)
            x, rows = block(task, prev, None, x, None)
            steps.extend(rows)
            prev = None
            if rows[-1]["done"]:
                break
        paths.append(dict(delay=delay, states=steps, final=task.obs_digest()))
    task.restore(snap)
    if any(paths[0]["states"] != r["states"] or paths[0]["final"] != r["final"] for r in paths[1:]):
        raise AssertionError("different outcomes for denied and rejected releases")
    return dict(prefix=prefix, snapshot=snap.fingerprint, paths=paths)


def run(policy, tasks, outage):
    obs = [task.observe() for task in tasks]
    rows = [dict(horizon=t.horizon, windows=[], controls=None) for t in tasks]
    last = [None]*4
    old = [None]*4
    active = set(range(4))
    for w in range(max(t.horizon for t in tasks)//5):
        for i in sorted(active):
            obs[i] = tasks[i].observe()
        keys = [va.noise_key(3301, i, w) for i in range(4)]
        actions, timing = policy.sample(obs, keys)
        for i in sorted(active):
            task = tasks[i]
            if outage and w == OUTAGE[0]:
                rows[i]["controls"] = controls(task, old[i], last[i], task.t)
            missing = outage and w in OUTAGE
            ready = w*TTL + (TTL if missing else 125_000_000)
            valid = accept(w, w, ready, w*TTL)
            chunk = actions[i] if valid else None
            last[i], steps = block(task, old[i], chunk, last[i], 0 if not w else LATCH)
            rows[i]["windows"].append(dict(w=w, key=keys[i], accepted=valid,
                observation=va.fingerprint_tree(obs[i]), actions=actions[i].tolist(), steps=steps))
            old[i] = chunk
            if steps[-1]["done"] or task.t >= task.horizon:
                rows[i].update(success=steps[-1]["done"], length=task.t)
                active.remove(i)
        if not active:
            break
    assert not active
    return rows


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    out = p.parse_args().out
    out.mkdir(parents=True, exist_ok=False)
    save(out/"manifest.json", dict(provenance(), timing="injected", latch=LATCH, masked=OUTAGE, start=5))
    policy = FrozenPolicy()
    tasks = []
    meta = []
    try:
        for i in range(4):
            t, m = create(i, start=5)
            tasks.append(t)
            meta.append(m)
        save(out/"tasks.json", meta)
        snaps = [t.snapshot() for t in tasks]
        for label in ("reference", "masked"):
            for task, snap in zip(tasks, snaps):
                task.restore(snap)
            result = run(policy, tasks, label=="masked")
            save(out/(label+".json"), result)
            print(label, [(r["length"], r["success"]) for r in result], flush=True)
    finally:
        for t in tasks:
            t.close()


if __name__ == "__main__":
    main()
