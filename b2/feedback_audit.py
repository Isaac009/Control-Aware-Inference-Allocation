"""Check B2 policy-boundary arrays and identical-grant feedback paths offline."""

import argparse
from collections import Counter
import gzip
from hashlib import sha256
from itertools import combinations
import json
from math import prod
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from b1.paired_audit import assignment, check, history, services, valid


LANES = {"3": [0, 3, 4], "6": list(range(6))}
BASE = Path("runs/b1_pairs_001")
REPEAT = Path("runs/b1_pairs_002")
FLEET = Path("runs/b1_fleet_001")
CASE = "case_1.json"
DRAW = "case_1_draw_0.json.gz"
INPUTS = (Path("paper2/b2/FEEDBACK.md"), BASE/CASE, BASE/DRAW,
          FLEET/"clients_0.json", Path("paper2/b2/PROTOCOL.md"))


def _digest(path):
    with path.open("rb") as f:
        h = sha256()
        for chunk in iter(lambda: f.read(1024*1024), b""):
            h.update(chunk)
        return h.hexdigest()


def _json(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def _reference():
    evidence = _json(Path("paper2/b1/repeat.json"))["sha256"]
    for source in (BASE, REPEAT):
        for name in ("manifest.json", CASE, DRAW):
            check(_digest(source/name) == evidence[source.name+"/"+name], "archived B1 input drift")
    details = _json(BASE/CASE)
    rec = details["record"]
    fleet = FLEET/(rec["name"]+".json")
    check(rec == _json(Path("paper2/b1/screen.json"))["pilot"][1]
          and _digest(fleet) == rec["sha256"] and details == _json(REPEAT/CASE), "B1 selection")
    row = _json(fleet)
    d = assignment(rec, row, details, _json(FLEET/"clients_0.json"))
    refs = {}
    for source in (BASE, REPEAT):
        record = _json(source/DRAW)
        h = record["histories"]
        check((record["index"], record["draw"], record["grant_position"]) == (1, 0, 0)
              and len(h) == 6, "wrong historical draw")
        services(record["services"], d, details["position"], rec["swap_in"], row)
        for lane, path in enumerate(h):
            i = lane//3
            info, pos = details["clients"][i], details["position"]
            robot = int(info["client"])
            service = record["services"][i]
            history(info, row["robots"][robot], row["initial"][robot], rec["ticks"][i],
                    lane%3, path, service["actions"][pos], service["keys"][pos])
        refs[source.name] = h
    for a, b in zip(*refs.values(), strict=True):
        check(a[0] == b[0] and a[1]["observation"] == b[1]["observation"]
              and a[1]["key"] == b[1]["key"], "B1 first continuation changed")
    return refs


def _tensor(archive, desc, expected, used):
    name, shape = desc["file"], desc["shape"]
    dtype = np.dtype(desc["dtype"])
    check(name == expected and name not in used and dtype.kind in "fiub"
          and dtype.str == desc["dtype"] and shape and all(type(x) is int and x > 0 for x in shape)
          and prod(shape)*dtype.itemsize == archive.getinfo(name).file_size, "bad array descriptor")
    used.add(name)
    raw = archive.read(name)
    check(sha256(raw).hexdigest() == desc["sha256"], "array digest mismatch")
    array = np.frombuffer(raw, dtype=dtype).reshape(shape)
    check(np.isfinite(array).all(), "nonfinite tensor")
    return array


def _diff(a, b):
    """Include signed-zero and dtype changes even when numeric distance is zero."""
    if a.shape != b.shape:
        return dict(exact=False, max_abs=None, shapes=[list(a.shape), list(b.shape)])
    identical = a.dtype.str == b.dtype.str and a.tobytes() == b.tobytes()
    if identical:
        return dict(exact=True, elements=a.size, max_abs=0.0, changed=0, lanes=[])
    gap = np.abs(a.astype(np.float64)-b.astype(np.float64))
    changed = a != b
    if a.dtype.str == b.dtype.str:
        left, right = (np.ascontiguousarray(x).view(np.uint8).reshape(*x.shape, -1) for x in (a, b))
        changed = (left != right).any(axis=-1)
    return dict(exact=False, elements=a.size, max_abs=float(gap.max()), changed=int(changed.sum()),
                lanes=np.flatnonzero(changed.reshape(len(a), -1).any(axis=1)).tolist(),
                types=[a.dtype.str, b.dtype.str])


def _comparisons(pairs):
    changes = {}
    n = 0
    for label, a, b in pairs:
        n += 1
        result = _diff(a, b)
        if not result["exact"]:
            changes[label] = result
    return dict(comparisons=n, matches=n-len(changes), exact=not changes, changes=changes,
                max_abs=max((v["max_abs"] for v in changes.values() if v["max_abs"] is not None),
                            default=0.0))


def _timing(data):
    parts = [data[k] for k in ("transform_ns", "sample_ns", "decode_ns")]
    check(all(type(x) is int and x >= 0 for x in parts) and
          data["finish_ns"]-data["start_ns"] == data["total_ns"] == sum(parts) > 0,
          "service clock mismatch")


def _model_schema(inputs, n):
    layout = {"rng": ("<u4", (2,)), "noise": ("<f4", (n, 10, 32)),
              "state": ("<f8", (n, 32)), "leaf:.state": ("<f4", (n, 32)),
              "leaf:.tokenized_prompt": ("<i4", (n, 200)),
              "leaf:.tokenized_prompt_mask": ("|b1", (n, 200))}
    for camera in ("base_0_rgb", "left_wrist_0_rgb", "right_wrist_0_rgb"):
        layout[f"leaf:.images['{camera}']"] = ("<f4", (n, 224, 224, 3))
        layout[f"leaf:.image_masks['{camera}']"] = ("|b1", (n,))
    check({k: (v.dtype.str, v.shape) for k, v in inputs.items()} == layout,
          "wrong pi05 input schema")
    check(not inputs["rng"].any() and inputs["state"].astype(np.float32).tobytes()
          == inputs["leaf:.state"].tobytes(), "RNG or decoder state mismatch")


def _width(archive, width, data, used, ref):
    n, lanes = int(width), LANES[width]
    m = data["inputs"]
    check(m["lanes"] == lanes and m["source"] == [ref[i][1]["observation"] for i in lanes]
          and m["keys"] == [ref[i][1]["key"] for i in lanes] and m["structure"]
          and isinstance(m["kwargs"], dict) and len(data["calls"]) == 3,
          "wrong continuation, sample arguments or repeat count")

    def array(desc, name):
        return _tensor(archive, desc, width+"/"+name, used)

    inputs = {k: array(m[k], path) for k, path in
              (("rng", "rng"), ("noise", "noise"), ("state", "decode_states"))}
    leaves = m["leaves"]
    check({v["file"] for v in leaves.values()} == {f"{width}/observation/{i}"
          for i in range(len(leaves))} and leaves, "incomplete observation tree")
    for key, desc in leaves.items():
        inputs["leaf:"+key] = array(desc, desc["file"].split("/", 1)[1])
    _model_schema(inputs, n)
    calls = {"normalized": [], "decoded": []}
    for j, c in enumerate(data["calls"]):
        norm, actions = array(c["normalized"], f"norm/{j}"), array(c["actions"], f"actions/{j}")
        check(type(c["sample_ns"]) is int and c["sample_ns"] > 0
              and norm.shape == inputs["noise"].shape and norm.dtype == np.float32
              and actions.shape == (n, 10, 7) and actions.dtype == np.float64, "bad model output")
        calls["normalized"].append(norm)
        calls["decoded"].append(actions)
    adapter = array(data["adapter"], "adapter")
    check(adapter.shape == (n, 10, 7) and adapter.dtype == np.float64, "invalid adapter output")
    _timing(data["adapter_timing"])
    return dict(inputs=inputs, meta=m, adapter=adapter, **calls)


def _within(run, refs):
    results = {k: _comparisons((f"{i}-{j}", run[k][i], run[k][j])
                              for i, j in combinations(range(3), 2)) for k in ("normalized", "decoded")}
    results["adapter"] = _comparisons((str(j), a, run["adapter"])
                                      for j, a in enumerate(run["decoded"]))
    lanes = run["meta"]["lanes"]
    keys, source = run["meta"]["keys"], run["meta"]["source"]
    check(all(_diff(run["inputs"]["noise"][i], run["inputs"]["noise"][j])["exact"]
              for i, j in combinations(range(len(lanes)), 2) if keys[i] == keys[j]),
          "duplicate noise keys yield different arrays")
    duplicates = [(i, j) for i, j in combinations(range(len(lanes)), 2)
                  if source[i] == source[j] and keys[i] == keys[j]]
    results["copies"] = _comparisons(
        (f"{i}-{j}/{label}", array[[i]], array[[j]])
        for i, j in duplicates for label, array in (
            [(k, v) for k, v in run["inputs"].items() if k != "rng"]
            + [(f"{k}/{idx}", v) for k in ("normalized", "decoded") for idx, v in enumerate(run[k])]
            + [("adapter", run["adapter"])]))
    historical = {}
    for name, ref in refs.items():
        positions = [j for j, lane in enumerate(lanes) if ref[lane][1]["actions"] is not None]
        active = [lanes[j] for j in positions]
        check(active == ([0, 1, 3, 4] if len(lanes) == 6 else [0, 3, 4]), "B1 masked lanes")
        target = np.asarray([ref[i][1]["actions"] for i in active], dtype=np.float64)
        outputs = run["decoded"]+[run["adapter"]]
        historical[name] = dict(lanes=active, **_comparisons(
            (label, a[positions], target) for label, a in zip(("0", "1", "2", "adapter"), outputs)))
    return dict(consistent=all(v["exact"] for v in results.values()), **results,
                input_arrays=len(run["inputs"]), input_bytes=sum(x.nbytes for x in run["inputs"].values()),
                historical=historical)


def _between(left, right):
    """When comparing widths, select matching original lanes from the larger batch."""
    a, b = left["meta"], right["meta"]
    subset = a["lanes"] != b["lanes"]
    positions = [b["lanes"].index(i) for i in a["lanes"]]
    def select(x):
        return x[positions] if subset else x

    li, ri = left["inputs"], right["inputs"]
    fields = [k for k in ("structure", "kwargs") if a[k] != b[k]]
    fields.extend(k for k in ("keys", "source") if a[k] != [b[k][j] for j in positions])
    missing = sorted(set(li)^set(ri))
    inputs = _comparisons((k, li[k], ri[k] if k == "rng" else select(ri[k]))
                          for k in sorted(set(li)&set(ri)))
    inputs.update(missing=missing, metadata_changes=fields)
    inputs["exact"] &= not fields and not missing
    comparisons = {k: _comparisons((str(j), x, select(y)) for j, (x, y) in
                                   enumerate(zip(left[k], right[k], strict=True)))
                   for k in ("normalized", "decoded")}
    comparisons["adapter"] = _diff(left["adapter"], select(right["adapter"]))
    return dict(inputs=inputs, exact=inputs["exact"] and all(v["exact"] for v in comparisons.values()),
                **comparisons)


def _sham(rows, ref):
    """Check source and clock, retaining actual path differences for the comparison."""
    check(1 <= len(rows) <= 6, "wrong sham horizon")
    paths = [[] for _ in range(6)]
    ended = False
    for offset, row in enumerate(rows):
        check(not ended and len(row["steps"]) == 6, "continued after terminal or missing lane")
        if offset:
            check(row["tick"] == 3 and all(len(row[k]) == 6 for k in ("keys", "observations", "actions"))
                  and all(valid(a) for a in row["actions"]), "bad sham service")
            _timing(row["timing"])
        for lane, steps in enumerate(row["steps"]):
            focal = ref[3*(lane//3)]
            if offset == 0:
                check(len(steps) == 5 and all(
                    (x["source"], x["t"], x["command"]) == (y["source"], y["t"], y["command"])
                    and type(x["done"]) is bool and (not x["done"] or j == 4)
                    and len(x["state"]) == 64
                    for j, (x, y) in enumerate(zip(steps, focal[0]["steps"], strict=True))),
                    "invalid initial grant")
                paths[lane].append(dict(focal[0], steps=steps))
                ended |= steps[-1]["done"]
                continue
            key = row["keys"][lane]
            obs = row["observations"][lane]
            check(key == focal[offset]["key"] and isinstance(obs, str) and len(obs) == 64
                  and all(c in "0123456789abcdef" for c in obs), "wrong key or fingerprint")
            old, new = paths[lane][-1]["actions"], row["actions"][lane]
            check(1 <= len(steps) <= 5 and (len(steps) == 5 or steps[-1]["done"]), "truncated sham")
            for j, step in enumerate(steps):
                tag, command = ("old", old[5+j]) if j < 3 else ("new", new[j])
                check(step["t"] == 5*(focal[0]["w"]+offset)+j+1 and step["source"] == tag
                      and step["command"] == command and len(step["state"]) == 64
                      and type(step["done"]) is bool and (not step["done"] or j == len(steps)-1),
                      "invalid sham clock, terminal or command provenance")
            ended |= steps[-1]["done"]
            paths[lane].append(dict(steps=steps, observation=obs, key=key, actions=new))
    check(ended or len(rows) == 6, "missing sham capture")
    return paths


def _path_comparison(pairs):
    totals = Counter(dict.fromkeys(("pairs", "identical", "observations", "observation_changes",
                                   "actions", "action_changes", "commands", "command_changes",
                                   "prefix_observations", "prefix_observation_changes",
                                   "prefix_actions", "prefix_action_changes", "prefix_states",
                                   "prefix_state_changes", "prefix_terminal_changes"), 0))
    differences = []
    maximum = dict(actions=0.0, commands=0.0, prefix_actions=0.0)
    for label, left, right in pairs:
        totals["pairs"] += 1
        first = None
        changes = {}
        for offset, (a, b) in enumerate(zip(left, right)):
            if offset:
                check(a["key"] == b["key"], "unmatched feedback key")
                diff = _diff(np.asarray(a["actions"]), np.asarray(b["actions"]))
                for prefix in (("", "prefix_") if first is None else ("",)):
                    totals[prefix+"observations"] += 1
                    totals[prefix+"observation_changes"] += a["observation"] != b["observation"]
                    totals[prefix+"actions"] += 1
                    totals[prefix+"action_changes"] += not diff["exact"]
                    maximum[prefix+"actions"] = max(maximum[prefix+"actions"], diff["max_abs"])
                if a["observation"] != b["observation"]:
                    changes.setdefault("observation_offsets", []).append(offset)
                if not diff["exact"]:
                    changes.setdefault("action_offsets", []).append(offset)
            for j, (x, y) in enumerate(zip(a["steps"], b["steps"])):
                delta = _diff(np.asarray(x["command"]), np.asarray(y["command"]))
                totals["commands"] += 1
                maximum["commands"] = max(maximum["commands"], delta["max_abs"])
                if not delta["exact"]:
                    totals["command_changes"] += 1
                    if first is None:
                        first = changes["first_changed_command"] = 5*offset+j
                elif first is None:
                    totals["prefix_states"] += 1
                    for field, name in (("state", "state"), ("done", "terminal")):
                        if x[field] != y[field]:
                            totals["prefix_"+name+"_changes"] += 1
                            changes.setdefault(name+"_indices", []).append(5*offset+j)
        lengths = [sum(len(w["steps"]) for w in path) for path in (left, right)]
        if lengths[0] != lengths[1]:
            changes["lengths"] = lengths
        if changes:
            differences.append(dict(lanes=label, **changes))
        else:
            totals["identical"] += 1
    return dict(exact=not differences, counts=totals, max_abs=maximum, differences=differences)


def _device(value):
    index, uuid, model, driver = [s.strip() for s in value.split(",")]
    check(index.isdigit() and uuid.startswith("GPU-") and model and driver, "invalid GPU identity")
    return dict(index=int(index), uuid=uuid, model=model, driver=driver)


def _run(root, refs, baseline, gpu, inputs):
    meta = _json(root/"manifest.json")
    mode = meta["kernels"]
    device, original = _device(meta["gpu"]), _device(gpu)
    check(mode in ("tuned", "strict") and meta["inputs"] == inputs
          and device["model"] == original["model"] and device["driver"] == original["driver"]
          and meta["host"] == baseline["host"]
          and (device["uuid"] == original["uuid"]) == (device["index"] == original["index"]),
          "runtime, protocol or source drift")
    for key in ("openpi", "libero", "versions", "clock", "b0_sources"):
        check(meta[key] == baseline[key], "B1 runtime mismatch: "+key)
    settings, sources = dict(baseline["settings"]), dict(baseline["sha256"])
    settings["CUDA_VISIBLE_DEVICES"] = device["uuid"]
    if mode == "strict":
        settings["XLA_FLAGS"] = "--xla_gpu_deterministic_ops=true --xla_gpu_autotune_level=0"
        sources = {k: v for k, v in sources.items() if not k.endswith("xla_autotune_default.txt")}
    check(meta["settings"] == settings and meta["sha256"] == sources and
          meta["b1_sources"]["b1/paired.py"] == baseline["b1_sources"]["b1/paired.py"]
          and meta["b2_sources"]["b2/feedback.py"] == _digest(Path("b2/feedback.py")), "code drift")
    data = _json(root/"service.json")
    files = {name: _digest(root/name) for name in ("manifest.json", "service.json", "arrays.zip", "sham.json")}
    ref = refs[BASE.name]
    check(data["archive"] == files["arrays.zip"] and data["steps"] == [h[0]["steps"] for h in ref]
          and data["services"].keys() == LANES.keys(), "archive, width or first steps changed")
    with ZipFile(root/"arrays.zip") as archive:
        used = set()
        widths = {k: _width(archive, k, data["services"][k], used, ref) for k in LANES}
        check(len(used) == len(archive.namelist()) and used == set(archive.namelist()),
              "unaccounted or duplicate array files")
    within = {k: _within(w, refs) for k, w in widths.items()}
    paths = _sham(_json(root/"sham.json"), ref)
    sham = _path_comparison((f"{i}-{j}", paths[i], paths[j]) for origin in (0, 3)
                            for i, j in combinations(range(origin, origin+3), 2))
    sham.update(followups=len(paths[0])-1, steps=[sum(len(w["steps"]) for w in path) for path in paths],
                terminals=sum(p[-1]["steps"][-1]["done"] for p in paths))
    sham["initial_state_mismatch_lanes"] = [i for i, path in enumerate(paths)
        if path[0]["steps"] != ref[3*(i//3)][0]["steps"]]
    sham["first_recapture_mismatch_lanes"] = [i for i, path in enumerate(paths)
        if len(path) > 1 and path[1]["observation"] != ref[3*(i//3)][1]["observation"]]
    sham["complete"] = all(n == 30 for n in sham["steps"])
    summary = dict(kernels=mode, device=device, same_device_as_b1=device == original,
                   sha256=files, arrays=len(used), widths=within, sham=sham,
                   width_control=_between(widths["3"], widths["6"]))
    return summary, widths, paths


def _compare(left, right):
    widths = {k: _between(left[1][k], right[1][k]) for k in LANES}
    sham = _path_comparison((str(i), a, b) for i, (a, b) in enumerate(zip(left[2], right[2])))
    service_ok = all(w["exact"] for w in widths.values()) and all(
        w["consistent"] for r in (left, right) for w in r[0]["widths"].values())
    complete = all(r[0]["sham"]["complete"] for r in (left, right))
    sham_ok = sham["exact"] and all(s["exact"] and not s["initial_state_mismatch_lanes"]
                                  and not s["first_recapture_mismatch_lanes"]
                                  for s in (left[0]["sham"], right[0]["sham"]))
    captures = []
    for offset in range(1, min(len(left[2][0]), len(right[2][0]))):
        a, b = ([path[offset] for path in run[2]] for run in (left, right))
        changed = [i for i, (x, y) in enumerate(zip(a, b)) if x["observation"] != y["observation"]]
        outputs = _diff(*(np.asarray([w["actions"] for w in path]) for path in (a, b)))
        captures.append(dict(offset=offset, changed_observation_lanes=changed, actions=outputs))
    return dict(widths=widths, sham=sham, sham_captures=captures, complete=complete, service_exact=service_ok,
                feedback_exact=sham_ok, passed=complete and service_ok and sham_ok)


def report(*paths, extra=None):
    check(len(paths) in (2, 4), "provide one or two pairs of fresh processes")
    paired = len(paths)
    paths = [Path(p) for p in paths]
    if extra is not None:
        paths.append(Path(extra))
    check(len({p.resolve() for p in paths}) == len(paths) == len({p.name for p in paths}),
          "distinct run directories required")
    refs = _reference()
    inputs = {str(p): _digest(p) for p in INPUTS}
    baseline, gpu = _json(BASE/"manifest.json"), _json(FLEET/"manifest.json")["gpu"]
    runs = [_run(p, refs, baseline, gpu, inputs) for p in paths]
    pairs = {}
    for j in range(0, paired, 2):
        left, right = runs[j:j+2]
        mode = left[0]["kernels"]
        check(mode == right[0]["kernels"] and mode not in pairs, "kernel pair mismatch")
        check(left[0]["device"] == right[0]["device"], "different GPUs within a process pair")
        pairs[mode] = dict(runs=[p.name for p in paths[j:j+2]], device=left[0]["device"],
                           same_device_as_b1=left[0]["same_device_as_b1"], **_compare(left, right))

    def diagnostic(i, j):
        a, b = runs[i], runs[j]
        data = _compare(a, b)
        del data["passed"]
        same_gpu = a[0]["device"] == b[0]["device"]
        same_kernel = a[0]["kernels"] == b[0]["kernels"]
        return dict(runs=[paths[i].name, paths[j].name], same_device=same_gpu,
                    device_indices=[a[0]["device"]["index"], b[0]["device"]["index"]],
                    same_kernel=same_kernel, device_and_kernel_changed=not same_gpu and not same_kernel,
                    **data)

    cross = [diagnostic(k, k+2) for k in range(2)] if paired == 4 else []
    additional = None if extra is None else dict(
        run=paths[-1].name, comparisons=[diagnostic(i, -1) for i in range(paired)])
    return dict(inputs=inputs, b1_device=_device(gpu), pairs=pairs, cross_kernel=cross, extra=additional,
                b1_repeat_sha256=_digest(REPEAT/DRAW),
                runs={p.name: r[0] for p, r in zip(paths, runs)},
                scope="A pass applies to a same-device pair only. It requires all three direct "
                      "samples including the cold call, adapter "
                      "parity, exact model-boundary inputs and outputs between processes at each "
                      "width, and complete matching sham paths within and across processes. "
                      "Width changes, different kernels, any extra run and B1 outputs are diagnostic "
                      "comparisons. Different devices between pairs confound the kernel comparison. "
                      "B1 has decoded commands only for unmasked lanes. Changed lane indices refer "
                      "to positions within the compared slice. Sham views and states use logged "
                      "fingerprints. Prefix states stop before the first changed command. "
                      "Actions include whole chunks. Comparisons after command divergence describe "
                      "different paths. Array equality includes dtype, shape and bytes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, nargs="+")
    parser.add_argument("--extra", type=Path, help="Additional unpaired run for sensitivity only")
    args = parser.parse_args()
    print(json.dumps(report(*args.runs, extra=args.extra), indent=2, sort_keys=True, allow_nan=False))
