"""Independent event ledger and paired statistics for the release review."""
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
import argparse
import csv
import json
import math
import statistics as st

from training import Training, array_hash

ROOT = Path(__file__).resolve().parents[1]
METHODS = ("sync", "random", "async", "freq", "even", "serial", "coord")


def check(cond, label):
    if not cond:
        raise ValueError(label)


@lru_cache(maxsize=48)
def uninterrupted(seed, target):
    state = Training(seed)
    trace = [(state.digest(), None)]
    for _ in range(target):
        loss = state.advance()
        trace.append((state.digest(), loss))
    return array_hash(state.x, state.y), trace


def read_csv(path):
    with path.open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def audit_split(cfgname, split, raw, tables):
    cfg = json.loads((ROOT/"config"/cfgname).read_text(encoding="utf8"))
    published = {(int(r["seed"]),int(r["cap"]),r["method"]):r for r in read_csv(tables/"runs.csv")} if (tables/"runs.csv").exists() else {}
    verified = {}
    outcomes = Counter()
    by_policy = Counter()
    observed_updates = observed_states = loads = incomplete_still_loading = wall_pass = 0
    max_age = 0
    for seed in cfg["seeds"]:
        for cap in cfg["caps_mib_s"]:
            for method in METHODS:
                key = seed, cap, method
                f = raw/f"{split}-{seed}-{cap}-{method}.jsonl"
                e = [json.loads(line) for line in f.read_text(encoding="utf8").splitlines()]
                check(e[0]["config"]==cfg and e[0]["seed"]==seed and e[0]["method"]==method and e[0]["cap_mib_s"]==cap, f.name)
                start = next(x["start"] for x in e if x["kind"]=="start")
                pause = [x["end"]-x["begin"] for x in e if x["kind"]=="pause"]
                for x in (r for r in e if r["kind"]=="fault_request"):
                    t, ids = cfg["faults_ms"][str(seed)][x["index"]]
                    check(x["j"] in ids and abs(x["scheduled"]-start-t/1000)<1e-7, "fault calendar")
                replay = commits = storage = 0
                ending = []
                alive = []
                exposure = 0.0
                for j in (0,1):
                    ck, trace = uninterrupted(seed*101+j,cfg["target"])
                    last = current = high = 0
                    up = True
                    capture = start
                    version = None
                    for x in (v for v in e if v.get("j")==j):
                        k = x["kind"]
                        if k=="initial":
                            check(x["data_sha256"]==ck,"stream")
                        elif k=="initial_ready":
                            check(x["info"]["digest"]==trace[0][0], "initial state")
                            version=x["info"]["version"]
                            observed_states+=1
                        elif k=="worker":
                            w = x["info"]
                            typ = w["kind"]
                            if typ in ("update","ready","exit"):
                                pos = w["step"]
                                check(w["digest"]==trace[pos][0], "observed state")
                                observed_states+=1
                                if typ=="update":
                                    check(pos==current+1 and w["loss"]==trace[pos][1], "loss or continuity")
                                    replay+=int(pos<=high)
                                    high=max(high,pos)
                                    current=pos
                                    observed_updates+=1
                                    max_age=max(max_age,current-last)
                                elif typ=="ready":
                                    check(0<=current-pos<=cfg["age_steps"],"restart work age")
                                    if version!=w["version"]:
                                        exposure=max(exposure,w["at"]-capture)
                                        capture=max(start,w["captured"])
                                        version=w["version"]
                                    current=last=pos
                                    loads+=1
                                    up=True
                                else:
                                    check(pos==current,"exit step")
                                    up=False
                            elif typ=="commit":
                                last=w["step"]
                                exposure=max(exposure,w["at"]-capture)
                                capture=max(start,w["captured"])
                                version=w["version"]
                        elif k=="finished":
                            ending.append(x["end"]-start)
                            exposure=max(exposure,x["end"]-capture)
                        elif k=="inventory":
                            check(x["digest"]==trace[-1][0] and x["step"]==cfg["target"],"final commit")
                            observed_states+=1
                            storage+=sum(x["files"].values())
                            commits+=sum(name.endswith("/manifest.json") for name in x["files"])
                    alive.append(up)
                if e[-1]["kind"]!="success":
                    reason=e[-1].get("error","").splitlines()[-1]
                    outcomes[reason]+=1
                    victim=cfg["faults_ms"][str(seed)][0][1][0]
                    incomplete_still_loading+=int(not alive[victim])
                    check(key not in published, "failed cell in complete table")
                    continue
                check(len(ending)==2, "two terminal commits")
                values=dict(slot_s=sum(ending),pause_s=sum(pause),p99_ms=1000*sorted(pause)[math.ceil(.99*len(pause))-1],
                            lost_steps=replay,write_bytes=storage,commits=commits,job0_s=ending[0],job1_s=ending[1],
                            max_wall_s=exposure)
                for name,value in values.items():
                    check(math.isclose(value,float(published[key][name]),rel_tol=1e-10,abs_tol=1e-8), (key,name,value))
                verified[key]=values
                outcomes["success"]+=1
                wall_pass+=int(exposure<=cfg.get("wall_age_screen_s",float("inf")))
                by_policy[method]+=1
    check(max_age<=cfg["age_steps"],"maximum update exposure")
    check(len(verified)==len(published), "complete-cell inventory")
    comparisons=0
    if split=="test" and raw==ROOT/"results/test":
        # Reference critical value for the two-sided 95% Student interval, df=5.
        critical=2.570581835636305
        for row in read_csv(tables/"paired.csv"):
            cap, m, b, k = int(row["cap"]),row["method"],row["base"],row["metric"]
            if k not in ("slot_s","slot_pct","job0_pct","job1_pct","pause_s","p99_ms","lost_steps","write_bytes"):
                continue
            ratios=k.endswith("_pct")
            field=k[:-4]+"_s" if ratios else k
            differences=[]
            for sd in cfg["seeds"]:
                a0,b0=verified[sd,cap,m][field],verified[sd,cap,b][field]
                differences.append(100*(a0-b0)/b0 if ratios else a0-b0)
            mu=st.mean(differences)
            half=critical*st.stdev(differences)/math.sqrt(len(differences))
            for name,v in zip(("delta","lo","hi"),(mu,mu-half,mu+half)):
                check(math.isclose(float(row[name]),v,rel_tol=1e-8,abs_tol=1e-7),(row,name))
            comparisons+=1
    return dict(cells=sum(outcomes.values()),complete=len(verified),outcomes=dict(outcomes),
                complete_by_policy=dict(sorted(by_policy.items())),observed_update_loss_checks=observed_updates,
                observed_state_checks=observed_states,noninitial_loads=loads,max_observed_update_age=max_age,
                wall_pass_complete=wall_pass if "wall_age_screen_s" in cfg else None,
                failed_with_first_victim_not_ready=incomplete_still_loading,paired_intervals_recomputed=comparisons)


def audit():
    result={}
    for name,config,tag,raw,tables in (
        ("pilot","dev.json","dev","results/dev","results/pilot"),
        ("original","test.json","test","results/test","results/tables"),
        ("repeat","test.json","test","validation/rerun/raw","validation/rerun/tables"),
        ("spacing","review-spacing.json","spacing","validation/spacing/raw","validation/spacing/tables")):
        result[name]=audit_split(config,tag,ROOT/raw,ROOT/tables)
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(__doc__)
    p.add_argument("--out",type=Path,default=ROOT/"validation/review.json")
    a=p.parse_args()
    result=audit()
    a.out.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf8",newline="\n")
    for k,v in result.items():
        print(k,v["complete"],"/",v["cells"],v["observed_update_loss_checks"],"checked updates")
