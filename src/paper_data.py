"""Generate manuscript tables and numerical fields from audited CSVs."""
from pathlib import Path
import argparse
import csv
import json
import statistics

ROOT = Path(__file__).resolve().parents[1]
NAMES = dict(sync="Sync",random="Rand",async_="Async",freq="Freq",even="Even",serial="FIFO",coord="Coord")
NAMES["async"]=NAMES.pop("async_")
ORDER = ["sync","random","async","freq","even","serial","coord"]


def read(path):
    with path.open(encoding="utf8",newline="") as f:
        return list(csv.DictReader(f))


def generate(tables, validation, out):
    out.mkdir(parents=True,exist_ok=True)
    ss=read(tables/"summary.csv")
    runs=read(tables/"runs.csv")
    paired=read(tables/"paired.csv")
    stats={(int(x["cap"]),x["method"]):x for x in ss}
    def formatted(r,k,d,scale=1):
        return f"{float(r[k])*scale:.{d}f}"
    perf=[]
    for method in ORDER:
        cells=[NAMES[method]]
        for cap in (4,16):
            r=stats[cap,method]
            cells.extend([formatted(r,"slot_s",3),formatted(r,"pause_s",3),formatted(r,"p99_ms",1),
                          formatted(r,"lost_steps",1),formatted(r,"write_bytes",2,1/(1<<20))])
        perf.append(" & ".join(cells)+r" \\")
    ledger=[]
    for cap,method in [(4,"sync"),(4,"serial"),(4,"coord"),(16,"sync"),(16,"freq"),(16,"coord")]:
        r=stats[cap,method]
        ledger.append(" & ".join([str(cap),NAMES[method],formatted(r,"lost_s",0,1000),
                     formatted(r,"replay_s",0,1000),formatted(r,"read_s",1,1000),
                     formatted(r,"boot_s",3),formatted(r,"max_wall_s",3)])+r" \\")
    rec=json.loads((validation/"recovery.json").read_text(encoding="utf8"))
    phases={"mid_shard":r"\bi{Mid-shard}{分片写入中}","pre_commit":r"\bi{Before rename}{发布前}",
            "post_commit":r"\bi{After rename}{发布后}","reuse":r"\bi{Reused buffers}{活缓冲已复用}"}
    from verify import oracle
    from training import canonical
    from hashlib import sha256
    recovery=[]
    for phase,label in phases.items():
        jobs=[j for x in rec["matrix"] if x["stage"]==phase for j in x["jobs"]]
        n=len(jobs)*rec["follow"]
        expected=8 if phase in ("post_commit","reuse") else 4
        matched=0
        for job in jobs:
            obs=job["restored"]["trace"]
            ref=oracle(job["seed"],expected+rec["follow"])[expected:]
            ref[0]=dict(ref[0],loss=None)
            if (job["restored"]["info"]["step"]!=expected or len(obs)!=len(ref) or obs[0]!=ref[0]
                    or sha256(canonical(ref)).hexdigest()!=job["oracle_sha256"]):
                raise ValueError(f"Recovery boundary or reference mismatch: {phase}")
            matched+=sum(x==y for x,y in zip(obs[1:],ref[1:]))
        if matched!=n:
            raise ValueError(f"Continuation mismatch: {phase} {matched}/{n}")
        recovery.append(f"{label} & {len(jobs)} & {expected} & {matched}/{n}"+r" \\")
    for name,rows in (("performance",perf),("ledger",ledger),("recovery",recovery)):
        macro=r"\newcommand{\Rows"+name.capitalize()+"}{%\n"
        (out/(name+".tex")).write_text(macro+"\n".join(rows)+"%\n}\n",encoding="utf8")
    vals={}
    def put(key,val):
        vals[key]=str(val)
    for (cap,method),r in stats.items():
        for k,d in (("slot_s",3),("pause_s",3),("p99_ms",1),("lost_steps",1),("replay_s",3),
                    ("max_wall_s",3),("file_read_s",4),("commits",1)):
            put(f"{k}/{cap}/{method}",formatted(r,k,d))
    for r in paired:
        cap,m,b,k=[r[x] for x in ("cap","method","base","metric")]
        d=3 if k.endswith("_s") else 2
        for col in ("delta","lo","hi"):
            put(f"{col}/{k}/{cap}/{m}/{b}",formatted(r,col,d))
    put("total-runs",len(runs))
    put("total-updates",sum(int(r["updates"]) for r in runs))
    put("total-checks",sum(int(r["checks"]) for r in runs))
    put("total-restores",len(read(tables/"faults.csv")))
    for f in read(tables/"faults.csv"):
        if (f["seed"],f["cap"],f["index"])==("101","4","1") and f["method"] in ("sync","coord"):
            for k in ("exited_step","restored_step"):
                put(f"fault/{f['method']}/{f['job']}/{k}",f[k])
    put("guard-passes",sum(int(r["wall_ok"]) for r in runs))
    put("step-max",max(int(r["max_age"]) for r in runs))
    put("skew-max",f'{max(float(r["shock_skew_ms"]) for r in runs):.1f}')
    put("fault-delay",f'{max(float(r["max_fault_delay_ms"]) for r in runs):.1f}')
    put("mean-setup",f'{statistics.mean(float(r["setup_s"]) for r in runs):.3f}')
    put("mean-read",f'{1000*statistics.mean(float(r["file_read_s"]) for r in runs):.2f}')
    put("mean-kernel",f'{statistics.mean(float(r["kernel_s"]) for r in runs):.3f}')
    put("max-MiB",f'{max(int(r["write_bytes"]) for r in runs)/(1<<20):.2f}')
    put("kill-restores",sum(x["targets"] for x in rec["matrix"]))
    put("kill-updates",sum(x["targets"]*rec["follow"] for x in rec["matrix"]))
    put("truth-count",len(rec["truth"]))
    put("edge-count",len(rec["extra"]))
    audit=json.loads((validation/"review.json").read_text(encoding="utf8"))
    for label in ("repeat","spacing"):
        put(label+"-complete",audit[label]["complete"])
        put(label+"-cells",audit[label]["cells"])
        put(label+"-updates",audit[label]["observed_update_loss_checks"])
        put(label+"-wall-pass",audit[label]["wall_pass_complete"])
    text="\n".join(r"\expandafter\def\csname num@"+k+r"\endcsname{"+v+"}" for k,v in sorted(vals.items()))
    (out/"numbers.tex").write_text(text+"\n",encoding="utf8")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--tables",type=Path,default=ROOT/"results/tables")
    p.add_argument("--validation",type=Path,default=ROOT/"validation")
    p.add_argument("--out",type=Path,default=ROOT/"paper/generated")
    a=p.parse_args()
    generate(a.tables,a.validation,a.out)
