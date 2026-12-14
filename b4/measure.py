"""Immutable source checks, B4 probe stratification and real wall-clock accounting."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys

from b0.control import TTL
from b3.decision import timings
from b3.dispatch_audit import check, distribution
from b3.fleet_audit import _service
from b4.plan import MODES, PHASES, design, schedule

THRESHOLD = 125_000_000
FIELDS = ("transform_ns","sample_ns","decode_ns","total_ns")
PROCESSES = range(1,5)
BLOCKS = range(13,19)


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def validate_sources(meta,repeat):
    original = json.loads(Path("runs/b3_fleet_001/manifest.json").read_bytes())
    fields = ("settings","host","python","versions","openpi","libero","sha256",
              "b0_sources","b1_sources","b2_sources")
    check(all(meta[k]==original[k] for k in fields),"different runtime or frozen assets")
    for k in ("sha256","b0_sources","b1_sources","b2_sources","b3_sources","b4_sources"):
        for path,h in meta[k].items():
            if not Path(path).is_absolute():
                check(h==digest(path),"changed source "+path)
    check(set(meta["b3_sources"])=={str(p) for p in Path("b3").glob("*.py")}
          and set(meta["b4_sources"])=={"b4/__init__.py","b4/plan.py","b4/fleet.py"},
          "wrong acquisition sources")
    profiles = Path("paper2/b2/profiles.json")
    p95 = json.loads(profiles.read_bytes())["profiles"]["updated"]
    frozen = Path("paper2/b4")
    expected = {k:digest(frozen/k) for k in ("PROTOCOL.md","ORDER.json")}
    expected["profiles.json"] = digest(profiles)
    check(meta["input_hashes"]==expected and meta["profiles"]==dict.fromkeys(MODES,p95)
          and meta["repeat"]==repeat and meta["modes"]==list(MODES) and meta["windows"]==48
          and meta["clock"]=="monotonic_ns","unmatched protocol, arm or service curve")
    return expected


def order_checks():
    actual = design()
    check(json.loads(Path("paper2/b4/ORDER.json").read_bytes())==json.loads(json.dumps(actual)),
          "frozen crossover mismatch")
    seen = defaultdict(list)
    for r in PROCESSES:
        cells = actual[r]
        check(len(cells)==6 and set(a[0] for b,p,a in cells)==set(MODES),"order by process")
        for b,p,a in cells:
            check(b in BLOCKS and p in PHASES and sorted(a)==sorted(MODES),"wrong cell")
            seen[b,p].append((r,a))
    for b in BLOCKS:
        for p in PHASES:
            pair = seen[b,p]
            check(len(pair)==2 and pair[0][0]!=pair[1][0] and pair[0][1]==pair[1][1][::-1],
                  "missing reversed occurrence")
    for p in PHASES:
        rows = [a for cells in actual.values() for b,phase,a in cells if phase==p]
        check(all(Counter(row[i] for row in rows)==dict.fromkeys(MODES,3) for i in range(4)),
              "position bias")
        pairs = Counter(z for a in rows for z in zip(a,a[1:]))
        check(len(pairs)==12 and set(pairs.values())=={3},"predecessor bias")


def annotate(cells):
    check(len(cells)==24,"incomplete crossover")
    ranked = sorted(cells.values(),key=lambda c:(c["pre_ns"],c["repeat"],c["block"],c["phase"]))
    for i,c in enumerate(ranked):
        c.update(rank=i+1,half="lower12" if i<12 else "upper12",
                 speed="fast" if c["pre_ns"]<THRESHOLD else "slow",
                 speed20="fast20" if c["pooled_ns"]<THRESHOLD else "slow20")
    support = {}
    for label in ("fast","slow","lower12","upper12","fast20","slow20"):
        selected = [c for c in ranked if label in (c["half"],c["speed"],c["speed20"])]
        support[label] = dict(cells=len(selected),blocks=sorted(set(c["block"] for c in selected)),
            processes=sorted(set(c["repeat"] for c in selected)),
            spread=sum(c["phase"]=="spread" for c in selected))
    return support


def components(rows):
    return {k:distribution([s[k] for s in rows]) for k in FIELDS}


def common(rows):
    # Same client and nominal window only. All four arms must have issued.
    shared,full = {},{}
    for arm,row in rows.items():
        last = min(c["steps"][-1]["end"] for c in row["robots"])
        shared[arm] = {(r["robot"],r["window"]):r for c in row["robots"] for r in c["requests"]}
        full[arm] = {k for k,r in shared[arm].items() if r["capture"]+TTL<=last}
    common_keys = set.intersection(*(set(v) for v in shared.values()))
    complete = set.intersection(*full.values())
    out = {}
    for arm,r in shared.items():
        lost = {k for k,v in r.items() if v["actions"] is None or v["ready"]>=v["capture"]+TTL}
        out[arm] = dict(common_issued=len(common_keys),common_loss=len(lost & common_keys),
                        full_issued=len(complete),full_loss=len(lost & complete))
    return out


def report(paths):
    check(len(paths)==4,"supply the four B4 directories in order")
    order_checks()
    end = 0
    trials,cells,hashes = {},{},{}
    latencies = defaultdict(list)
    for repeat,root in enumerate(paths,1):
        files = hashes[str(repeat)] = {}
        def read(stem):
            path = root/(stem+".json")
            data = path.read_bytes()
            files[path.name] = sha256(data).hexdigest()
            return json.loads(data)

        meta = read("manifest")
        pinned = validate_sources(meta,repeat)
        prev = None
        for b,phase,arms in schedule(repeat):
            if b!=prev:
                warm = read(f"initial_{b}")["service"]
                read(f"clients_{b}")
                _service(warm,end,warm["finish_ns"])
                prev,end = b,warm["finish_ns"]
            key = f"r{repeat}_b{b}_{phase}"
            rows,observations,actual = {},[],[]
            for order,arm in enumerate(arms):
                row = rows[arm] = read(f"b{b}_n6_{phase}_{arm}")
                check((row["repeat"],row["block"],row["phase"],row["mode"],row["order"])==
                      (repeat,b,phase,arm,order) and row["initial_service"]==warm,
                      "unexpected trial order or initial data")
                probes = row["probe"]
                check(len(probes)==5,"missing warm probe")
                for s in probes:
                    _service(s,end,row["base"])
                    end = s["finish_ns"]
                check(row["base"]>end and row["finished_ns"]>row["base"] and
                      row["reservation_end"]==row["base"]+max(row["offsets"])+49*TTL,
                      "overlapping trial or invalid cutoff")
                end = max(row["finished_ns"],row["reservation_end"])
                services = [d["service"] for d in row["ledger"] if d.get("batches")
                            and len(d["batches"][0])==3]
                actual.extend(services)
                observations.extend(probes)
                latencies["probe"].extend(probes)
                if not order:
                    latencies["pre"].extend(probes)
                latencies[arm].extend(services)
                latencies[f"r{repeat}_{arm}"].extend(services)
                trials[key+"_"+arm] = dict(repeat=repeat,block=b,phase=phase,mode=arm,order=order,
                    reserved_ns=row["reservation_end"]-row["base"],**timings(row),
                    probe_ns=[s["total_ns"] for s in probes],
                    service_3=components(services))
            for arm,subset in common(rows).items():
                trials[key+"_"+arm].update(subset)
            med3 = median(x["total_ns"] for x in actual) if actual else None
            cells[key] = dict(repeat=repeat,block=b,phase=phase,arms=list(arms),
                pre_ns=median(x["total_ns"] for x in observations[:5]),
                pooled_ns=median(x["total_ns"] for x in observations),triple_ns=med3,
                calls_3=len(actual))
        check(set(files)=={p.name for p in root.glob("*.json")} and len(files)==31,
              "unexpected or missing raw files")
    support = annotate(cells)
    for name,c in cells.items():
        for arm in MODES:
            trials[name+"_"+arm].update({k:c[k] for k in ("pre_ns","speed","speed20","half")})
    return dict(trials=trials,cells=cells,support=support,sha256=hashes,input_hashes=pinned,
        timing={name:components(samples) for name,samples in latencies.items()},
        probe_shifts=sum(c["speed"]+"20"!=c["speed20"] for c in cells.values()),
        service_shifts=sum(c["triple_ns"] is not None and
                     (c["triple_ns"]<THRESHOLD)!=(c["speed"]=="fast") for c in cells.values()),
        missing_triples=sum(c["triple_ns"] is None for c in cells.values()),
        scope="Each cell uses the first five calls before any arm for classification. The 20-call "
              "median includes probes after earlier arms. Observed width-three calls depend on scheduling. "
              "Durations after the trial base exclude load, setup, probes and shared first chunk.")


if __name__=="__main__":
    print(json.dumps(report([Path(p) for p in sys.argv[1:]]),indent=2,sort_keys=True,allow_nan=False))
