"""Self-contained SVG for speed strata and per-assignment interruption tails."""
from math import ceil
from pathlib import Path
import json
import sys

from b4.plan import MODES

TITLES = ("Fixed","Single batch","Two batches","Guarded")
COLORS = ("#56657e","#a5551b","#0a6f79","#6d4d98")


def render(groups,measure,decision):
    ordered = sorted(measure["cells"].values(),key=lambda c:c["rank"])
    rows = [("all","All groups"),("lower12","Faster half"),("upper12","Slower half"),
            ("fast","Below 125 ms"),("slow","125 ms or more")]
    largest=max(groups[name][m]["loss_pct"] for name,_ in rows if name in groups for m in MODES)
    limit=max(1,ceil(largest))
    parts=['<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="718" viewBox="0 0 1080 718" role="img" aria-labelledby="title desc">',
           '<title id="title">B4 · Lost updates and long interruptions</title>',
           '<desc id="desc">Pooled loss rates by measured service speed, followed by per-client outage counts and maxima. Lower is better.</desc>',
           '<rect width="1080" height="718" fill="white"/>',
           '<g font-family="DejaVu Sans, sans-serif" style="font-variant-numeric:tabular-nums">']

    def label(x,y,s,size=15,weight=400,color="#20374a",anchor="start"):
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{s}</text>')

    def box(x,y,w,h,fill):
        parts.append(f'<rect x="{x}" y="{y}" width="{w:.2f}" height="{h}" fill="{fill}" rx="2"/>')

    def rule(y):
        box(28,y,1022,1,"#cbd6dc")

    label(28,39,"How often did clients lose an update?",26,700)
    lo,hi=ordered[0]["pre_ns"]/1e6,ordered[-1]["pre_ns"]/1e6
    label(28,68,f"Median service time for three clients ranged from {lo:.2f} to {hi:.2f} ms across {len(ordered)} matched groups.",16)
    label(28,95,f"Bars show losses as a share of issued requests. All bars use the same 0–{limit}% scale.",15)
    cols=[238,445,652,859]
    label(28,136,"Probe speed",16,700)
    for x,h,c in zip(cols,TITLES,COLORS):
        label(x,136,h,16,700,c)
    rule(148)
    for j,(key,title) in enumerate(rows):
        y=(177,220,258,301,339)[j]
        n=len(ordered) if key=="all" else measure["support"][key]["cells"]
        label(28,y,f"{title} ({n})",15,700 if not j else 400)
        for x,m,c in zip(cols,MODES,COLORS):
            if key not in groups:
                label(x,y,"No groups",14,color="#617180")
                continue
            value=groups[key][m]["loss_pct"]
            box(x,y-12,112,12,"#eef2f4")
            box(x,y-12,value/limit*112,12,c)
            label(x+183,y,f"{value:.2f}%",14,700 if not j else 400,anchor="end")
    for y in (194,275,358):
        rule(y)
    msg=("Both absolute speed bins met the coverage requirement." if decision["absolute_coverage"] else
         "Coverage was insufficient to establish performance across the 125 ms threshold.")
    label(28,384,msg,15,700)
    label(28,415,"Each group uses the first five probe calls. The faster and slower halves are defined by rank.",14)
    label(28,468,"How long did interruptions last?",24,700)
    n=groups["all"]["fixed"]["assigned"]
    label(28,497,f"Each of {n} assignments per rule contributes its longest run of consecutive losses, including zero.",15)
    fields=[("p95_max","95th percentile"),("longest","Longest run"),("clients_over_four","Above four losses")]
    for x,title,col in zip(cols,TITLES,COLORS):
        label(x,536,title,16,700,col)
    rule(548)
    for i,(field,title) in enumerate(fields):
        y=578+37*i
        label(28,y,title)
        for x,m in zip(cols,MODES):
            v=groups["all"][m][field]
            s=f"{v} of {n}" if i==2 else f"{v} updates" if v!=1 else "1 update"
            color="#a33323" if (i==2 and v or i<2 and v>4) else "#20374a"
            label(x,y,s,16,700,color)
    rule(670)
    label(28,697,"The four-loss ceiling is a development criterion. Repeated starts share the same six blocks.",14)
    return "\n".join(parts+["</g></svg>"])


if __name__=="__main__":
    folder=Path(sys.argv[1])
    print(render(*(json.loads((folder/(k+".json")).read_bytes()) for k in ("groups","measure","decision"))))
