"""Render the paired timing and native task differences as standalone SVG."""
import json
from math import ceil
from pathlib import Path
import sys


def render(data):
    labels = [("all","All trials"),("repeat_1","First process"),("repeat_2","Reverse order"),
              ("spread","Even spacing"),("groups","Two groups")]
    labels += [(f"block_{b}",f"Block {b}") for b in range(9,13)]
    panels = [("fixed","Against fixed batching"),("calendar","Against calendar batching")]
    effects = {m:data["comparisons"][m]["differences"] for m,_ in panels}
    maximum = max(abs(effects[m][key]["reduction_pp"]) for key,_ in labels for m,_ in panels)
    limit = max(1,ceil(maximum*1.05))
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="580" viewBox="0 0 1040 580" role="img" aria-labelledby="title desc">',
             '<title id="title">B3 · Proactive dispatch compared with two baselines</title>',
             '<desc id="desc">Bars to the right mean fewer updates lost. Task counts show the change in native completions by cutoff. The same starts recur across patterns and processes.</desc>',
             '<rect width="1040" height="580" fill="#ffffff"/>',
             '<g font-family="DejaVu Sans, sans-serif" fill="#173245" style="font-variant-numeric:tabular-nums">']
    def text(x,y,msg,size=14,align="start",bold=False,color="#173245"):
        parts.append(f'<text x="{x}" y="{y}" text-anchor="{align}" font-size="{size}" '
                     f'font-weight="{700 if bold else 400}" fill="{color}">{msg}</text>')
    def line(x,y,x2,y2,color="#c7d4da",width=1):
        parts.append(f'<path d="M{x} {y} L{x2} {y2}" fill="none" stroke="{color}" stroke-width="{width}"/>')
    text(25,37,"Does proactive dispatch prevent lost updates?",24,bold=True)
    text(25,66,"Bars show the reduction in loss rate, in percentage points. Positive values favor proactive dispatch.",16)
    yvals = [162,209,247,294,332,379,417,455,493]
    parts.append('<rect x="15" y="139" width="1010" height="40" fill="#edf3f6"/>')
    for y in (185,270,355,519):
        line(23,y,1015,y)
    for (_,label),y in zip(labels,yvals):
        text(26,y+4,label,15,bold=y==162)
    for (m,title),left in zip(panels,(178,605)):
        mid=left+112
        text(left,101,title,17,bold=True)
        text(left,128,f"−{limit} pp",13)
        text(mid,128,"0",13,"middle")
        text(mid+112,128,f"+{limit} pp",13,"end")
        text(left+314,128,"Gain",13,"end",True)
        text(left+390,128,"Tasks",13,"end",True)
        line(mid,137,mid,507,"#7793a1",1.3)
        for (key,_),y in zip(labels,yvals):
            item = effects[m][key]
            value,n = item["reduction_pp"],item["success_change"]
            width = round(112*value/limit,2)
            tint = "#006d65" if value>0 else "#b43f26" if value<0 else "#50616d"
            parts.append(f'<rect x="{mid+min(width,0)}" y="{y-7}" width="{abs(width)}" height="14" rx="2" fill="{tint}"/>')
            text(left+314,y+5,f"{value:+.2f}" if value else "0.00",15,"end",True,tint)
            text(left+390,y+5,f"{n:+d}" if n else "0",15,"end",y==162)
    line(581,88,581,508)
    text(25,545,"Gain = baseline loss percentage − proactive loss percentage. Tasks = proactive successes − baseline successes.",14)
    text(25,567,"Each row pools counts within its subset. The same four blocks recur across processes and arrival patterns.",14)
    return "\n".join(parts+["</g></svg>"])


if __name__ == "__main__":
    print(render(json.loads(Path(sys.argv[1]).read_bytes())))
