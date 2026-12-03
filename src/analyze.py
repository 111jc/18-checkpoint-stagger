"""Reconstruct every observation, paired contrast and guardrail from the raw JSONL."""
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import argparse
import csv
import json
import math
import statistics as stats

from bench import METHODS, PROJECT
from storage import MIB
from training import Training, array_hash
from scipy.stats import t as student


@lru_cache(maxsize=64)
def reference(seed, target):
    s = Training(seed)
    dataset_sha = array_hash(s.x, s.y)
    trace = [(s.digest(),None)]
    for _ in range(target):
        loss = s.advance()
        trace.append((s.digest(),loss))
    return dataset_sha,trace


def write_csv(path, rows):
    if not rows:
        return
    with path.open("w", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def ci(a):
    n = len(a)
    if n == 0:
        return [None,None,None]
    mean = stats.mean(a)
    half = student.ppf(.975,n-1)*stats.stdev(a)/math.sqrt(n) if n>1 else float("nan")
    return [mean,mean-half,mean+half]


def reduce_run(records):
    meta = records[0]
    cfg, seed, cap, method = (meta[k] for k in ("config","seed","cap_mib_s","method"))
    target = cfg["target"]
    start = next(e for e in records if e["kind"]=="start")
    t0 = start["start"]
    out = dict(seed=seed,cap=cap,method=method,setup_s=start["setup_s"])
    events = []
    jobs = []
    for j in (0,1):
        data_sha, ref = reference(seed*101+j,target)
        assert next(e for e in records if e["kind"]=="initial" and e["j"]==j)["data_sha256"] == data_sha
        step = durable = high = worst = lost = replay = n = checks = 0
        wall = train = redo = dropped = read = bytes_read = file_read = boot = freeze_s = kernel = 0.
        capture = t0
        started = 0.
        restored_version = None
        lineage = {}
        pauses = []
        pending_fault = None
        for e in (v for v in records if v.get("j")==j):
            k = e["kind"]
            if k == "initial_ready":
                assert e["info"]["digest"]==ref[0][0]
                restored_version=e["info"]["version"]
                checks+=1
            elif k == "fault_request":
                pending_fault = e
            elif k == "pause":
                assert e["duration"] >= 0
                pauses.append(e["duration"])
            elif k == "finished":
                finish=e["end"]-t0
                wall=max(wall,e["end"]-capture)
            elif k == "inventory":
                assert e["step"]==step==durable==target and e["digest"]==ref[target][0]
                checks+=1
                files=e["files"]
                commits={f.split("/")[0] for f in files if f.endswith("/manifest.json")}
                written=e["bytes"]
                orphan=sum(v for f,v in files.items() if f.split("/")[0] not in commits)
                assert written==sum(files.values()) and written<=cfg["quota_mib_job"]*MIB
            elif k == "worker":
                w=e["info"]
                if w["kind"]=="update":
                    step+=1
                    assert step==w["step"] and (w["digest"],w["loss"])==ref[step]
                    n+=1
                    checks+=1
                    duration=w["duration"]
                    train+=duration
                    kernel+=w["kernel_digest_s"]
                    if step<=high:
                        replay+=1
                        redo+=duration
                    high=max(high,step)
                    assert step not in lineage
                    lineage[step]=duration
                    worst=max(worst,step-durable)
                elif w["kind"]=="frozen":
                    freeze_s+=w["freeze_s"]
                elif w["kind"]=="commit":
                    assert durable<=w["step"]<=step
                    wall=max(wall,w["at"]-capture)
                    capture=max(t0,w["captured"])
                    durable=w["step"]
                    restored_version=w["version"]
                elif w["kind"]=="exit":
                    assert step==w["step"] and w["digest"]==ref[step][0]
                    assert pending_fault is not None
                    checks+=1
                    started=w["at"]
                elif w["kind"]=="ready":
                    assert w["digest"]==ref[w["step"]][0] and not w["rejected"]
                    checks+=1
                    delta=step-w["step"]
                    assert 0<=delta<=cfg["age_steps"]
                    lost+=delta
                    dropped+=sum(lineage.pop(i) for i in range(w["step"]+1,step+1))
                    read+=w["read_s"]
                    file_read+=w.get("file_read_s",0.)
                    bytes_read+=w["read_bytes"]
                    boot+=w["at"]-started-w["read_s"]
                    if w["version"]!=restored_version:
                        # If publication beat its notification, count the old age through rediscovery.
                        wall=max(wall,w["at"]-capture)
                        capture=max(t0,w["captured"])
                        restored_version=w["version"]
                    events.append(dict(seed=seed,cap=cap,method=method,job=j,index=pending_fault["index"],
                                       requested_ms=(pending_fault["scheduled"]-t0)*1000,
                                       exit_ms=(started-t0)*1000,ready_ms=(w["at"]-t0)*1000,
                                       exited_step=step,restored_step=w["step"],lost=delta,
                                       read_ms=1000*w["read_s"],read_bytes=w["read_bytes"],digest=w["digest"]))
                    step=durable=w["step"]
                    pending_fault=None
        assert n-target==lost==replay and len(lineage)==target and worst<=cfg["age_steps"]
        residual=finish-train-sum(pauses)-read-boot
        assert residual>=-0.002
        jobs.append(dict(finish=finish,train_s=train,kernel_s=kernel,replay_s=redo,lost_s=dropped,
                         lost_steps=lost,read_s=read,read_bytes=int(bytes_read),file_read_s=file_read,
                         boot_s=boot,freeze_s=freeze_s,other_s=residual,max_age=worst,max_wall_s=wall,
                         write_bytes=written,orphan_bytes=orphan,commits=len(commits),updates=n,
                         checks=checks,pauses=pauses,data_sha256=data_sha,final_digest=ref[target][0]))
    pauses=sorted(jobs[0]["pauses"]+jobs[1]["pauses"])
    out.update(slot_s=sum(j["finish"] for j in jobs),makespan_s=max(j["finish"] for j in jobs),
               job0_s=jobs[0]["finish"],job1_s=jobs[1]["finish"],pause_s=sum(pauses),
               pauses=len(pauses),p99_ms=1000*pauses[math.ceil(.99*len(pauses))-1],
               max_age=max(j["max_age"] for j in jobs),max_wall_s=max(j["max_wall_s"] for j in jobs))
    for k in ("train_s","kernel_s","replay_s","lost_steps","lost_s","read_s","file_read_s","read_bytes",
              "boot_s","freeze_s","other_s","write_bytes","orphan_bytes","commits","updates","checks"):
        out[k]=sum(j[k] for j in jobs)
    for i,j in enumerate(jobs):
        out[f"job{i}_data_sha256"]=j["data_sha256"]
        out[f"job{i}_final_sha256"]=j["final_digest"]
    out["slot_with_setup_s"]=out["slot_s"]+2*out["setup_s"]
    out["wall_ok"]=int(out["max_wall_s"]<=cfg.get("wall_age_screen_s",float("inf")))
    out["max_fault_delay_ms"]=max(e["exit_ms"]-e["requested_ms"] for e in events)
    paired_shock=[e["exit_ms"] for e in events if e["index"]==1]
    out["shock_skew_ms"]=max(paired_shock)-min(paired_shock)
    assert len(events)==3
    return out,events


def analyze(raw, out, config, split):
    out.mkdir(exist_ok=True,parents=True)
    cfg=json.loads(config.read_text(encoding="utf8"))
    rows, faults, failures=[],[],[]
    for seed in cfg["seeds"]:
        for cap in cfg["caps_mib_s"]:
            for method in METHODS:
                f=raw/f"{split}-{seed}-{cap}-{method}.jsonl"
                if not f.exists():
                    failures.append(dict(seed=seed,cap=cap,method=method,reason="missing log"))
                    continue
                a=[json.loads(l) for l in f.read_text(encoding="utf8").splitlines()]
                assert a[0]["config"]==cfg
                if a[-1]["kind"]!="success":
                    failures.append(dict(seed=seed,cap=cap,method=method,reason=a[-1].get("error",a[-1]["kind"])))
                    continue
                r,e=reduce_run(a)
                rows.append(r)
                faults.extend(e)
    write_csv(out/"runs.csv",rows)
    write_csv(out/"faults.csv",faults)
    (out/"failures.json").write_text(json.dumps(failures,indent=2),encoding="utf8")
    summary, paired = [],[]
    groups=defaultdict(list)
    for r in rows:
        groups[(r["cap"],r["method"])].append(r)
    for cap in cfg["caps_mib_s"]:
        for m in METHODS:
            grp=groups[(cap,m)]
            if not grp:
                continue
            s=dict(cap=cap,method=m,n=len(grp))
            for k in ("slot_s","slot_with_setup_s","setup_s","job0_s","job1_s","makespan_s","pause_s","p99_ms","lost_steps",
                      "lost_s","replay_s","train_s","kernel_s","boot_s","read_s","file_read_s","read_bytes",
                      "freeze_s","other_s","write_bytes","orphan_bytes","commits","pauses"):
                s[k]=stats.mean(r[k] for r in grp)
            s["lo_s"],s["hi_s"]=ci([r["slot_s"] for r in grp])[1:]
            s["max_age"]=max(r["max_age"] for r in grp)
            s["max_wall_s"]=max(r["max_wall_s"] for r in grp)
            s["wall_pass"]=sum(r["wall_ok"] for r in grp)
            s["checked_states"]=sum(r["checks"] for r in grp)
            summary.append(s)
        comparisons=[("coord",b) for b in METHODS if b!="coord"]+[("random","sync"),("even","async")]
        for m,b in comparisons:
            aa={r["seed"]:r for r in groups[cap,m]}
            bb={r["seed"]:r for r in groups[cap,b]}
            ids=sorted(aa.keys() & bb.keys())
            if not ids:
                continue
            for metric in ("slot_s","slot_with_setup_s","slot_pct","job0_pct","job1_pct","p99_ms","pause_s","lost_steps",
                           "lost_s","replay_s","boot_s","read_s","write_bytes"):
                if metric.endswith("_pct"):
                    key=metric[:-4]+"_s"
                    v=[100*(aa[i][key]/bb[i][key]-1) for i in ids]
                else:
                    v=[aa[i][metric]-bb[i][metric] for i in ids]
                mean,low,high=ci(v)
                paired.append(dict(cap=cap,method=m,base=b,metric=metric,n=len(v),delta=mean,lo=low,hi=high))
    write_csv(out/"summary.csv",summary)
    write_csv(out/"paired.csv",paired)
    verdict=[]
    for cap in cfg["caps_mib_s"]:
        if "primary_baseline" not in cfg:
            continue
        b=cfg["primary_baseline"][str(cap)]
        d={p["metric"]:p for p in paired if (p["cap"],p["method"],p["base"])==(cap,"coord",b)}
        complete=len(groups[cap,"coord"])==len(groups[cap,b])==len(cfg["seeds"])
        guard=complete and all(r["wall_ok"] for r in groups[cap,"coord"]+groups[cap,b])
        fair=complete and all(d[k]["hi"]<=cfg["job_noninferiority_pct"] for k in ("job0_pct","job1_pct"))
        gain=complete and d["slot_pct"]["hi"]<=-cfg["minimum_gain_pct"]
        verdict.append(dict(cap=cap,base=b,complete=complete,age_screen=bool(guard),fair=bool(fair),
                            substantive_gain=bool(gain),qualifies=bool(guard and fair and gain)))
    (out/"verdict.json").write_text(json.dumps(verdict,indent=2),encoding="utf8")
    print(f"{len(rows)} runs; {len(failures)} failed/missing; {len(faults)} restarts; "
          f"{sum(r['checks'] for r in rows)} exact state checks; {sum(r['updates'] for r in rows)} exact update/loss checks")
    return rows,summary,paired


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("raw",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--config",type=Path,default=PROJECT/"config/test.json")
    p.add_argument("--split",default="test")
    a=p.parse_args()
    analyze(a.raw,a.out,a.config,a.split)
