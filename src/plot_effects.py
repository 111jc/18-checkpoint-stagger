"""Standalone vector figure of paired observations and their Student intervals."""
from pathlib import Path
import argparse
import csv
import math
import reportlab
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT=Path(__file__).resolve().parents[1]


def read(path):
    with path.open(encoding="utf8",newline="") as f:
        return list(csv.DictReader(f))


def draw(tables, path):
    runs=read(tables/"runs.csv")
    paired=read(tables/"paired.csv")
    rows=[]
    figure_data=[]
    for cap,base in [(4,"serial"),(16,"freq")]:
        g={(r["seed"],r["method"]):float(r["slot_s"]) for r in runs if int(r["cap"])==cap}
        blocks=[(seed,100*(v/g[seed,base]-1)) for (seed,method),v in g.items() if method=="coord" and (seed,base) in g]
        values=[v for seed,v in blocks]
        p=next(r for r in paired if (int(r["cap"]),r["method"],r["base"],r["metric"])==(cap,"coord",base,"slot_pct"))
        interval=[float(p[k]) for k in ("lo","delta","hi")]
        rows.append((values,interval))
        for seed,v in blocks:
            figure_data.append([cap,base,seed,*[format(x,".10g") for x in (v,*interval)]])
    with path.with_suffix(".csv").open("w",encoding="utf8",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(["cap_mib_s","control","seed","paired_change_pct","lower95","mean_pct","upper95"])
        writer.writerows(figure_data)
    all_values=[v for dots,interval in rows for v in dots+interval]+[-5,0]
    lo=5*math.floor((min(all_values)-.8)/5)
    hi=5*math.ceil((max(all_values)+.8)/5)
    x=lambda v:60+(v-lo)*180/(hi-lo)
    fonts=Path(reportlab.__file__).resolve().parent/"fonts"
    pdfmetrics.registerFont(TTFont("ChartText",str(fonts/"Vera.ttf")))
    pdfmetrics.registerFont(TTFont("ChartBold",str(fonts/"VeraBd.ttf")))
    c=canvas.Canvas(str(path),pagesize=(252,106),invariant=1,initialFontName="ChartText")
    c.setTitle("Paired slot-time change under the two write budgets")
    c.setFont("ChartText",8)
    for tick in range(lo,hi+1,5):
        c.setStrokeColor(HexColor("#374151") if tick==0 else HexColor("#d2d6d9"))
        c.setLineWidth(.85 if tick in (-5,0) else .35)
        c.setDash([2,2] if tick==-5 else [])
        c.line(x(tick),25,x(tick),95)
        c.setFillColor(HexColor("#202328"))
        c.drawCentredString(x(tick),13,str(tick))
    c.setDash([])
    c.drawCentredString(152,1,"Change in R  (%)")
    for i,(dots,interval) in enumerate(rows):
        y=73-36*i
        c.setFont("ChartBold",9)
        c.setFillColor(HexColor("#232a32"))
        c.drawString(1,y+5,["4 MiB/s","16 MiB/s"][i])
        c.setFont("ChartText",8)
        c.drawString(1,y-6,["FIFO","Freq"][i])
        color=HexColor(["#12636b","#613957"][i])
        c.setStrokeColor(color)
        c.setFillColor(color)
        c.setLineWidth(1.3)
        l,avg,h=map(x,interval)
        c.line(l,y-2,h,y-2)
        for edge in (l,h):
            c.line(edge,y-4,edge,y)
        c.rect(avg-2.2,y-4.2,4.4,4.4,stroke=0,fill=1)
        c.setLineWidth(.85)
        for j,d in enumerate(dots):
            c.circle(x(d),y+8+3*(j%2),1.75,stroke=1,fill=0)
    c.showPage()
    c.save()


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--tables",type=Path,default=ROOT/"results/tables")
    p.add_argument("--out",type=Path,default=ROOT/"paper/generated/effects.pdf")
    a=p.parse_args()
    a.out.parent.mkdir(parents=True,exist_ok=True)
    draw(a.tables,a.out)
