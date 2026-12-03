"""Process-kill matrix, state-trajectory oracle, and concrete manifest truth table."""
from itertools import product
from multiprocessing import get_context
from pathlib import Path
import argparse
import json
import os
import shutil
import tempfile
import threading
import time

from training import Training, array_hash, canonical
from storage import MIB, SharedRate, digest, freeze, publish, recover

ROOT = Path(__file__).resolve().parents[1]
CTX = get_context("spawn")
QUOTA = 12 * MIB
FOLLOW = 8


def row(s, loss):
    return dict(step=s.step, cursor=s.cursor, lr_tick=s.lr_tick, lr=s.lr.hex(), loss=loss,
                model=array_hash(s.weights), moments=array_hash(s.m, s.v),
                rng=digest(canonical(s.rng.bit_generator.state)), digest=s.digest())


def oracle(seed, target):
    s = Training(seed)
    trace = [row(s, None)]
    for _ in range(target):
        trace.append(row(s, s.advance()))
    return trace


def writer_child(link, root, seed, stage):
    identity = f"case/{seed}"
    rate = SharedRate(root.parent / "rate", 8)
    s, _ = recover(root, identity, seed)
    while s.step < 8:
        s.advance()
    snap = freeze(s, identity)
    frozen = threading.Event()
    mutated = threading.Event()
    def hook(where):
        if stage == "reuse" and where == "before_write":
            frozen.set()
            if not mutated.wait(8):
                raise TimeoutError("in-place reuse")
        if where == stage or (stage == "reuse" and where == "post_commit"):
            link.send(dict(stage=stage, at=time.perf_counter(), live=s.step, captured=8))
            threading.Event().wait(20)
    t = threading.Thread(target=publish, args=(root,snap,rate,QUOTA,hook))
    t.start()
    if stage == "reuse":
        if not frozen.wait(8):
            raise TimeoutError("writer did not start")
        for _ in range(5):
            s.advance()   # overwrites live weights and both in-place Adam buffers
        mutated.set()
    t.join()


def reader_child(link, root, seed):
    s, info = recover(root, f"case/{seed}", seed)
    trace = [row(s, None)]
    for _ in range(FOLLOW):
        trace.append(row(s, s.advance()))
    link.send(dict(info=info, trace=trace))


def kill_case(tmp, stage, n):
    root = tmp / f"{stage}-{n}"
    root.mkdir()
    rate = SharedRate(root / "rate", 8)
    rate.initialize()
    processes, logs = [], []
    for j in range(n):
        seed, path = 3100+j, root / str(j)
        state = Training(seed)
        for _ in range(4):
            state.advance()
        publish(path, freeze(state, f"case/{seed}"), rate, QUOTA)
        parent, child = CTX.Pipe()
        proc = CTX.Process(target=writer_child, args=(child,path,seed,stage))
        proc.start()
        child.close()
        processes.append((proc,parent,seed,path))
    try:
        for proc, link, seed, path in processes:
            assert link.poll(12), (stage, n, proc.exitcode)
            logs.append(dict(seed=seed, reached=link.recv()))
        for (proc, _, _, _), log in zip(processes,logs):
            log["kill_at"] = time.perf_counter()
            proc.terminate()
        for (proc, link, seed, path), log in zip(processes,logs):
            proc.join(5)
            assert proc.exitcode not in (None,0)
            log["exitcode"] = proc.exitcode
            link.close()
            parent, child = CTX.Pipe(False)
            q = CTX.Process(target=reader_child, args=(child,path,seed))
            q.start()
            child.close()
            assert parent.poll(12)
            actual = parent.recv()
            q.join(4)
            assert q.exitcode == 0
            parent.close()
            expected = 8 if stage in ("post_commit","reuse") else 4
            assert actual["info"]["step"] == expected
            ref = oracle(seed, expected+FOLLOW)[expected:]
            ref[0] = dict(ref[0], loss=None)
            assert actual["trace"] == ref
            if stage == "reuse":
                assert log["reached"]["live"] == 13
            log.update(expected=expected, restored=actual, oracle_sha256=digest(canonical(ref)),
                       files={str(p.relative_to(path)):p.stat().st_size for p in path.glob("*/*")})
    finally:
        for proc, link, _, _ in processes:
            if proc.is_alive():
                proc.terminate()
            proc.join()
            link.close()
    return dict(stage=stage, targets=n, jobs=logs)


def mutate(directory, role, kind):
    if kind == "valid":
        return
    file = directory / role
    if kind == "missing":
        file.unlink()
        return
    b = file.read_bytes()
    if kind == "corrupt":
        file.write_bytes(b[:-1] + bytes([b[-1]^1]))
        return
    header, body = b.split(b"\n", 1)
    h = json.loads(header)
    field = {"foreign":"version", "wrong_job":"job", "wrong_step":"step", "wrong_role":"role"}[kind]
    h[field] = h[field]+1 if field=="step" else h[field]+"X"
    changed = canonical(h)+b"\n"+body
    file.write_bytes(changed)
    # Correct length and hash isolate the shard identity check.
    p = directory / "manifest.json"
    m = json.loads(p.read_bytes())
    m["parts"][role] = dict(n=len(changed), sha256=digest(changed))
    p.write_bytes(canonical(m))


def truth_table(tmp):
    zero = SharedRate(tmp / "unused", 0)
    s = Training(4300)
    path = tmp / "truth"
    ident = "case/4300"
    publish(path,freeze(s,ident),zero,QUOTA)
    s.advance()
    publish(path,freeze(s,ident),zero,QUOTA)
    recent = max(path.iterdir())
    master = {f.name:f.read_bytes() for f in recent.iterdir()}
    def reset():
        for p in recent.iterdir():
            p.unlink()
        for name, b in master.items():
            (recent/name).write_bytes(b)
    modes = ["missing","foreign","corrupt","valid"]
    rows = []
    for committed, m, o in product([False,True], modes,modes):
        reset()
        mutate(recent,"model",m)
        mutate(recent,"optim",o)
        if not committed:
            os.replace(recent/"manifest.json", recent/"manifest.tmp")
        st, info = recover(path,ident,4300)
        expected = int(committed and m=="valid" and o=="valid")
        assert st.step == expected
        rows.append(dict(committed=committed,model=m,optim=o,selected=st.step,rejected=info["rejected"]))
    extra = []
    for bad in ["wrong_job","wrong_step","wrong_role","role_set","truncated_manifest","capacity","no_valid"]:
        reset()
        if bad in ("wrong_job","wrong_step","wrong_role"):
            mutate(recent,"optim",bad)
        elif bad=="role_set":
            m=json.loads(master["manifest.json"])
            del m["parts"]["model"]
            (recent/"manifest.json").write_bytes(canonical(m))
        elif bad=="truncated_manifest":
            (recent/"manifest.json").write_bytes(b"{")
        elif bad=="capacity":
            try:
                publish(path,freeze(s,ident),zero,1)
            except OSError:
                assert recover(path,ident,4300)[0].step == 1
                extra.append([bad,"refused; previous commit intact"])
                continue
            raise AssertionError(bad)
        elif bad=="no_valid":
            for f in path.glob("*/manifest.json"):
                f.unlink()
            try:
                recover(path,ident,4300)
            except ValueError:
                extra.append([bad,"refused"])
                continue
            raise AssertionError(bad)
        assert recover(path,ident,4300)[0].step == 0
        extra.append([bad,"fallback"])
    return rows,extra


def validate(out):
    out.mkdir(parents=True, exist_ok=True)
    scratch=ROOT/".scratch"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as t:
        tmp = Path(t)
        matrix = []
        for stage,n in product(["mid_shard","pre_commit","post_commit","reuse"],[1,2]):
            print(f"{stage} x{n}",flush=True)
            matrix.append(kill_case(tmp,stage,n))
        rows,extra = truth_table(tmp)
    data=dict(matrix=matrix,truth=rows,extra=extra,follow=FOLLOW)
    (out/"recovery.json").write_text(json.dumps(data,indent=2),encoding="utf8")
    print(f"{len(matrix)} crash cases, {sum(x['targets'] for x in matrix)} restarts, {len(rows)} truth rows, {len(extra)} edge cases passed")


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,default=ROOT/"validation")
    validate(p.parse_args().out)
