"""Audit caia.probe independently from the saved JSON, without simulator imports.

The last step includes rendering. step_ns covers task.step only. These probes
are not paced at 20 Hz and cannot establish real-time fleet performance.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

TASKS = (
    ("libero_object", 7, "pick_up_the_milk_and_place_it_in_the_basket"),
    ("libero_goal", 0, "open_the_middle_drawer_of_the_cabinet"),
    ("libero_goal", 5, "push_the_plate_to_the_front_of_the_stove"),
    ("libero_goal", 9, "put_the_wine_bottle_on_the_rack"),
)
DELAYS_MS = [75, 75, 85, 125]
PERIOD_NS = 50_000_000


def timings(trials):
    plain, rendered, deltas = [], [], []
    for trial in trials:
        trace = trial["trace"]
        plain.extend(row["step_ns"] for row in trace[:-1])
        rendered.append(trace[-1]["step_ns"])
        # No timestamp precedes step 0, so each trial supplies four deltas.
        times = [row["simulation_time_s"] for row in trace]
        deltas.extend((b - a) * 1e9 for a, b in zip(times, times[1:]))

    def duration(samples):
        return dict(n=len(samples), min_ms=min(samples) / 1e6, max_ms=max(samples) / 1e6)

    def wall(samples):
        return dict(**duration(samples), at_or_over_period=sum(t >= PERIOD_NS for t in samples))

    error = max(abs(dt - PERIOD_NS) for dt in deltas)
    return dict(steps=len(plain) + len(rendered), unrendered_step=wall(plain),
                rendered_step=wall(rendered), simulation_delta=duration(deltas),
                max_clock_error_ns=error, clock_ok=error <= 1)


def audit(record, expected_task):
    meta, trials = record["task"], record["trials"]
    if ((meta["suite"], meta["task_id"], meta["name"]) != expected_task
            or meta["start"] != 0 or meta["freq"] != 20 or not record["source"]
            or not all(meta.get(k) for k in ("prompt", "bddl_sha256", "initial", "observation"))
            or [t["delay_ms"] for t in trials] != DELAYS_MS):
        raise ValueError("Unexpected task, source, frequency or intervention sequence")
    paths, commands, ticks = [], [], []
    for trial in trials:
        rows = trial["trace"]
        tick = trial["delay_ms"] // 50 + 1
        if (trial["tick"] != tick or not trial["final"]
                or [row["i"] for row in rows] != list(range(5))):
            raise ValueError("Incorrect latch or incomplete trial")
        for row in rows:
            if (row["done"] is not False or not row["state"]
                    or type(row["step_ns"]) is not int or row["step_ns"] <= 0
                    or not math.isfinite(row["simulation_time_s"])
                    or len(row["command"]) != 7 or not all(map(math.isfinite, row["command"]))):
                raise ValueError("Unexpected terminal or invalid step data")
        paths.append([row["state"] for row in rows])
        commands.append([row["command"] for row in rows])
        ticks.append(tick)

    def identical(j):
        return (paths[0] == paths[j] and commands[0] == commands[j]
                and trials[0]["final"] == trials[j]["final"])

    def divergence(xs):
        return next((i for i, (a, b) in enumerate(zip(xs[0], xs[3])) if a != b), None)

    pulse_ok = all(cmd[1:] == [0, 0, 0, 0, 0, -1] and math.isclose(
        cmd[0], 0.04 if i >= tick else 0.0, abs_tol=1e-7)
        for tick, sequence in zip(ticks, commands) for i, cmd in enumerate(sequence))
    first = divergence(paths)
    computed = dict(replay=identical(1), sham=identical(2), first_divergence=first,
                    changed_at_expected_tick=first == 2)
    consistent = computed == {key: record[key] for key in computed}
    times = timings(trials)
    first_times = [t["trace"][0]["simulation_time_s"] for t in trials]
    restored_time_ok = (max(first_times) - min(first_times)) * 1e9 <= 1
    ok = (consistent and computed["replay"] and computed["sham"] and times["clock_ok"]
          and restored_time_ok and pulse_ok and first == divergence(commands) == 2)
    # Keep the state and observation fingerprints separate across renderers.
    digests = dict(initial=meta["initial"], observation=meta["observation"],
                   source=record["source"], state_paths=hashlib.sha256(
                       json.dumps(paths).encode()).hexdigest(),
                   finals=[t["final"] for t in trials])
    return dict(name=meta["name"], controls_ok=ok, reported_flags_match=consistent,
                fingerprints=digests, restored_time_ok=restored_time_ok,
                pulse_ok=pulse_ok, ticks=ticks, first_command_change=divergence(commands),
                **computed, **times)


def report(root):
    root = Path(root)
    hashes, tasks, trials = {}, [], []

    def load(name):
        data = (root / name).read_bytes()
        hashes[name] = hashlib.sha256(data).hexdigest()
        return json.loads(data)

    files = [f"control_{i}.json" for i in range(4)]
    if sorted(p.name for p in root.glob("control_*.json")) != files:
        raise ValueError("Expected exactly control_0.json through control_3.json")
    manifest = load("manifest.json")
    if manifest["clock"] != "monotonic_ns":
        raise ValueError("Unknown wall clock")
    for filename, expected in zip(files, TASKS):
        record = load(filename)
        tasks.append(audit(record, expected))
        trials.extend(record["trials"])
    return dict(controls_ok=all(t["controls_ok"] for t in tasks),
                renderer=manifest["settings"]["MUJOCO_GL"],
                period_ms=50, clock_tolerance_ns=1, tasks=tasks, all=timings(trials),
                sha256=hashes, scope="Synthetic commands. Rendered step includes physics. "
                "No wall-clock pacing, VLA inference or contention.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    result = report(args.run)
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(0 if result["controls_ok"] else 1)
