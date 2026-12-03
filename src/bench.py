"""Real subprocess/NTFS experiment. All performance times are monotonic wall time."""
from dataclasses import dataclass
from multiprocessing import get_context
from multiprocessing.connection import wait
from pathlib import Path
import argparse
import json
import math
import os
import random
import sys
import tempfile
import threading
import time
import traceback

from storage import CLOCK, MIB, SharedRate, footprint, freeze, publish, recover
from training import Training, array_hash

PROJECT = Path(__file__).resolve().parents[1]
METHODS = ["sync", "random", "async", "freq", "even", "serial", "coord"]
CTX = get_context("spawn")


def worker(link, root, identity, seed, cap, floor, quota):
    lock = threading.Lock()
    def emit(kind, **kw):
        with lock:
            link.send(dict(kind=kind, at=CLOCK(), **kw))
    try:
        rate = SharedRate(root.parent / "rate", cap)
        state, info = recover(root, identity, seed)
        emit("ready", **info, digest=state.digest(), pid=os.getpid())

        def save(snap):
            try:
                emit("commit", **publish(root, snap, rate, quota))
            except BaseException:
                emit("error", error=traceback.format_exc())

        while True:
            op = link.recv()
            if op == "step":
                start = CLOCK()
                loss = state.advance()
                h = state.digest()
                compute = CLOCK() - start
                if floor > compute:
                    time.sleep(floor - compute)
                emit("update", step=state.step, cursor=state.cursor, loss=loss, digest=h,
                     duration=CLOCK() - start, kernel_digest_s=compute)
            elif op == "save":
                start = CLOCK()
                snap = freeze(state, identity)
                emit("frozen", step=state.step, captured=snap[2], freeze_s=CLOCK() - start)
                threading.Thread(target=save, args=(snap,), daemon=True).start()
            elif op == "exit":
                emit("exit", step=state.step, digest=state.digest())
                os._exit(79)
            elif op == "stop":
                return
            else:
                raise ValueError(op)
    except EOFError:
        return
    except BaseException:
        emit("error", error=traceback.format_exc())
        raise


@dataclass
class Job:
    i: int
    root: Path
    seed: int
    identity: str
    u: float
    size: int = 0
    step: int = 0
    durable: int = 0
    busy: str = "load"
    pending: bool = False
    killing: bool = False
    dead: bool = False
    done: bool = False
    paused: float | None = None
    wait_since: float | None = None
    local_service: float = 0
    stage_s: float = 0
    offset: int = 0
    link: object = None
    process: object = None


def run(cfg, seed, cap, method, out, split):
    tag = f"{split}-{seed}-{cap}-{method}"
    logfile = out / f"{tag}.jsonl"
    if logfile.exists():
        raise FileExistsError(logfile)
    scratch = PROJECT / ".scratch"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, prefix="ckpt-") as td, logfile.open("x", encoding="utf8", buffering=1) as log:
        root = Path(td)
        jobs = []
        def event(kind, **kw):
            log.write(json.dumps(dict(kind=kind, at=CLOCK(), **kw), separators=(",", ":")) + "\n")
        def spawn(j):
            j.link, child = CTX.Pipe()
            j.process = CTX.Process(target=worker, args=(child, j.root, j.identity, j.seed, cap,
                                cfg["step_ms"] / 1000, cfg["quota_mib_job"] * MIB))
            j.process.start()
            child.close()
        def close_pause(j, t):
            if j.paused is not None:
                event("pause", j=j.i, begin=j.paused, end=t, duration=t-j.paused)
                j.paused = None
        def open_pause(j):
            if j.paused is None:
                j.paused = CLOCK()
        def request(j):
            open_pause(j)
            j.pending, j.busy, j.wait_since = True, "save", None
            event("request", j=j.i, step=j.step, durable=j.durable, rate_est=bw, step_est=j.u)
            j.link.send("save")

        period, age, target = (cfg[k] for k in ("period", "age_steps", "target"))
        offsets = random.Random(50107 + seed)
        faults = [[t / 1000, ids] for t, ids in cfg["faults_ms"][str(seed)]]
        event("config", run=tag, method=method, seed=seed, cap_mib_s=cap, split=split,
              config=cfg, offsets_seed=50107 + seed)
        setup = CLOCK()
        rate = SharedRate(root / "rate", cap)
        rate.initialize()
        try:
            for i in range(2):
                s = seed * 101 + i
                j = Job(i, root / f"j{i}", s, f"{tag}/j{i}", cfg["step_ms"] / 1000)
                jobs.append(j)
                st = Training(s)
                initial = publish(j.root, freeze(st, j.identity), rate, cfg["quota_mib_job"] * MIB)
                j.size = initial["size"]
                j.local_service = initial["service"]
                j.offset = offsets.randint(1, period)
                event("initial", j=i, **initial, offset=j.offset, data_sha256=array_hash(st.x, st.y))
                spawn(j)
            bw = sum(j.size for j in jobs) / sum(j.local_service for j in jobs)
            for j in jobs:
                if not j.link.poll(cfg["timeout_s"]):
                    raise TimeoutError("warm-up")
                msg = j.link.recv()
                if msg["kind"] != "ready":
                    raise RuntimeError(msg)
                event("initial_ready", j=j.i, info=msg)
                j.busy = ""
            t0 = CLOCK()
            event("start", start=t0, setup_s=t0-setup, bandwidth_Bps=bw)
            fault_index = 0
            while not all(j.done for j in jobs):
                now = CLOCK()
                if now - t0 > cfg["timeout_s"]:
                    raise TimeoutError(tag)
                if fault_index < len(faults) and now >= t0 + faults[fault_index][0]:
                    offset, ids = faults[fault_index]
                    for i in ids:
                        j = jobs[i]
                        if j.done or j.dead or j.killing or j.busy == "load":
                            raise RuntimeError("fault target unavailable on fixed calendar")
                        event("fault_request", j=i, index=fault_index, scheduled=t0+offset)
                        j.killing = True
                        j.link.send("exit")
                    fault_index += 1

                active = [j for j in jobs if not j.done and not j.dead]
                eligible = []
                for j in active:
                    if j.busy or j.pending or j.killing:
                        continue
                    gap = j.step - j.durable
                    if method == "coord":
                        runway = (age-gap) * j.u
                        want = gap >= period or (gap >= cfg["min_gap"] and runway <= len(active)*j.size/bw)
                    elif method == "freq":
                        # Local CheckFreq-style, with tunable throughput-loss budget.
                        interval = math.ceil(max(j.local_service, j.stage_s/cfg["overhead_budget"]) / j.u)
                        want = gap >= min(age, max(cfg["min_gap"], interval))
                    else:
                        offset = j.offset if method == "random" else (period//2 if method == "even" and j.i == 0 else period)
                        due = offset if j.durable < offset else offset + ((j.durable-offset)//period+1)*period
                        want = j.step >= due
                    if j.step > j.durable and (want or j.step == target or gap >= age):
                        if j.wait_since is None:
                            j.wait_since = now
                        eligible.append(j)
                if method in ("coord", "serial"):
                    if any(j.pending for j in jobs if not j.dead):
                        eligible = []
                    elif eligible:
                        if method == "coord":
                            def priority(j):
                                slack = (age-(j.step-j.durable))*j.u - j.size/bw
                                return (slack, j.wait_since, j.i)
                        else:
                            def priority(j):
                                return (j.wait_since, j.i)
                        eligible = [min(eligible, key=priority)]
                for j in eligible:
                    request(j)
                for j in active:
                    if j.killing or j.busy:
                        continue
                    if j.step == target and j.durable == target:
                        end = CLOCK()
                        close_pause(j, end)
                        j.done = True
                        j.link.send("stop")
                        event("finished", j=j.i, end=end)
                    elif (j.step == target or j.step-j.durable >= age or
                            (method in ("sync", "random") and j.pending)):
                        open_pause(j)
                    else:
                        close_pause(j, CLOCK())
                        j.busy = "step"
                        j.link.send("step")
                links = {j.link:j for j in jobs if not j.done}
                if not links:
                    break
                timeout = 0.05
                if fault_index < len(faults):
                    timeout = max(0, min(timeout, t0+faults[fault_index][0]-CLOCK()))
                for conn in wait(list(links), timeout):
                    j = links[conn]
                    try:
                        msg = conn.recv()
                    except (EOFError, BrokenPipeError):
                        j.process.join(2)
                        if not j.dead or j.process.exitcode != 79:
                            raise RuntimeError(f"unexpected exit {j.process.exitcode}")
                        event("exitcode", j=j.i, code=j.process.exitcode)
                        j.link.close()
                        j.process.close()
                        j.busy, j.dead = "load", False
                        spawn(j)
                        continue
                    kind = msg["kind"]
                    event("worker", j=j.i, info=msg)
                    if kind == "update":
                        if msg["step"] != j.step+1:
                            raise RuntimeError("step discontinuity")
                        j.step, j.busy = msg["step"], ""
                        j.u = .75*j.u + .25*msg["duration"]
                        if j.step - j.durable > age:
                            raise RuntimeError("RPO breach")
                    elif kind == "frozen":
                        j.busy = ""
                        j.stage_s = .75*j.stage_s + .25*msg["freeze_s"]
                    elif kind == "commit":
                        j.pending, j.durable, j.size = False, msg["step"], msg["size"]
                        j.local_service = .75*j.local_service + .25*msg["service"]
                        bw = .75*bw + .25*msg["size"]/msg["service"]
                    elif kind == "exit":
                        close_pause(j, msg["at"])
                        j.dead, j.pending, j.busy = True, False, "dead"
                    elif kind == "ready":
                        j.step = j.durable = msg["step"]
                        j.pending, j.killing, j.busy, j.wait_since = False, False, "", None
                    elif kind == "error":
                        raise RuntimeError(msg["error"])
                    else:
                        raise RuntimeError(kind)
            if fault_index != len(faults):
                raise RuntimeError("unfinished fault calendar")
            for j in jobs:
                st, info = recover(j.root, j.identity, j.seed)
                if st.step != target:
                    raise RuntimeError("missing terminal commit")
                files = {str(p.relative_to(j.root)).replace(os.sep,"/"):p.stat().st_size
                         for p in sorted(j.root.glob("*/*")) if p.is_file()}
                event("inventory", j=j.i, files=files, bytes=footprint(j.root), digest=st.digest(), step=st.step)
            event("success")
        except BaseException:
            event("failure", error=traceback.format_exc())
            raise
        finally:
            for j in jobs:
                if j.process is not None:
                    if j.done:
                        j.process.join(2)
                    if j.process.is_alive():
                        j.process.terminate()
                    j.process.join(3)
                    j.process.close()
                    j.link.close()


def run_suite(config, out, split, methods):
    cfg = json.loads(config.read_text(encoding="utf8"))
    out.mkdir(parents=True, exist_ok=True)
    failures = []
    for index, seed in enumerate(cfg["seeds"]):
        caps = cfg["caps_mib_s"] if index % 2 == 0 else list(reversed(cfg["caps_mib_s"]))
        for cap in caps:
            order = list(methods)
            random.Random(seed * 991 + cap).shuffle(order)
            for method in order:
                print(f"{split} {seed} {cap} {method}", flush=True)
                try:
                    run(cfg, seed, cap, method, out, split)
                except FileExistsError:
                    raise
                except Exception as exc:
                    failures.append((seed,cap,method,str(exc)))
                    print(f"FAILED {seed} {cap} {method}: {exc}", flush=True)
    if failures:
        raise RuntimeError(f"preserved {len(failures)} failed cells: {failures}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("config", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--split", default="test")
    p.add_argument("--methods", nargs="+", choices=METHODS, default=METHODS)
    a = p.parse_args()
    run_suite(a.config, a.out, a.split, a.methods)
