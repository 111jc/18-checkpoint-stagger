"""Immutable two-shard format; commit is one same-directory manifest rename."""
import hashlib
import json
import os
from pathlib import Path
import struct
import time
import uuid

from training import Training, canonical

CLOCK = time.perf_counter
ROLES = ("model", "optim")
MIB = 1 << 20
CHUNK = 16 * 1024


def digest(b):
    return hashlib.sha256(b).hexdigest()


class SharedRate:
    """Cross-process FIFO chunk reservations. The OS releases file locks on exit."""
    def __init__(self, path, mib_s):
        self.path, self.rate = Path(path), mib_s * MIB

    def initialize(self):
        self.path.write_bytes(struct.pack("<d", 0.0))

    def charge(self, n):
        if not self.rate:
            return
        with self.path.open("r+b", buffering=0) as f:
            if os.name == "nt":
                import msvcrt
                while True:
                    try:
                        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        time.sleep(0.00025)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            finish = max(struct.unpack("<d", f.read(8))[0], CLOCK()) + n / self.rate
            f.seek(0)
            f.write(struct.pack("<d", finish))
        delay = finish - CLOCK()
        if delay > 0:
            time.sleep(delay)


def dir_sync(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def freeze(s, identity):
    head = dict(schema=1, job=identity, step=s.step, version=uuid.uuid4().hex)
    captured = CLOCK()
    parts = {}
    for role in ROLES:
        desc = dict(head, role=role)
        if role == "optim":
            desc["training"] = s.meta()
            body = s.m.astype("<f4", copy=False).tobytes() + s.v.astype("<f4", copy=False).tobytes()
        else:
            body = s.weights.astype("<f4", copy=False).tobytes()
        parts[role] = canonical(desc) + b"\n" + body
    return head, parts, captured


def footprint(root):
    return sum(p.stat().st_size for p in root.glob("*/*") if p.is_file())


def publish(root, snap, rate, quota, hook=lambda stage: None):
    head, parts, captured = snap
    start = CLOCK()
    root.mkdir(exist_ok=True, parents=True)
    manifest = dict(head, captured=captured, parts={
        k: dict(n=len(v), sha256=digest(v)) for k, v in parts.items()})
    man = canonical(manifest)
    total = sum(map(len, parts.values())) + len(man)
    # Each job owns this directory and has at most one writer. Reservations are disjoint.
    if footprint(root) + total > quota:
        raise OSError("checkpoint byte quota exhausted")
    path = root / f"{head['step']:08d}-{head['version']}"
    path.mkdir()
    dir_sync(root)
    hook("before_write")
    for role, buf in parts.items():
        with (path / role).open("xb", buffering=0) as f:
            for pos in range(0, len(buf), CHUNK):
                chunk = buf[pos:pos + CHUNK]
                rate.charge(len(chunk))
                if f.write(chunk) != len(chunk):
                    raise OSError("short write")
                if role == "model" and pos == 0:
                    hook("mid_shard")
            os.fsync(f.fileno())
        if digest((path / role).read_bytes()) != manifest["parts"][role]["sha256"]:
            raise OSError("read-back checksum mismatch")
    with (path / "manifest.tmp").open("xb", buffering=0) as f:
        rate.charge(len(man))
        if f.write(man) != len(man):
            raise OSError("short manifest write")
        os.fsync(f.fileno())
    dir_sync(path)
    hook("pre_commit")
    os.replace(path / "manifest.tmp", path / "manifest.json")
    dir_sync(path)
    hook("post_commit")
    return dict(step=head["step"], version=head["version"], captured=captured,
                size=total, service=CLOCK() - start)


def read_candidate(path, identity, seed, count):
    def read(name):
        start = CLOCK()
        b = (path / name).read_bytes()
        count[0] += len(b)
        count[1] += CLOCK() - start
        return b
    man = json.loads(read("manifest.json"))
    if man["schema"] != 1 or man["job"] != identity or set(man["parts"]) != set(ROLES):
        raise ValueError("foreign manifest or incorrect role set")
    if path.name != f"{man['step']:08d}-{man['version']}":
        raise ValueError("foreign directory")
    arrays = {}
    for role in ROLES:
        b = read(role)
        rec = man["parts"][role]
        if len(b) != rec["n"] or digest(b) != rec["sha256"]:
            raise ValueError("size or hash mismatch")
        header, arrays[role] = b.split(b"\n", 1)
        header = json.loads(header)
        if header["role"] != role or any(header[k] != man[k] for k in ("schema", "job", "step", "version")):
            raise ValueError("mixed shard identity")
        if role == "optim":
            meta = header["training"]
    if meta["seed"] != seed or meta["step"] != man["step"]:
        raise ValueError("foreign training state")
    return Training.restore(meta, arrays["model"], arrays["optim"]), man


def recover(root, identity, seed):
    begin = CLOCK()
    count, rejected = [0, 0.0], []
    it = sorted(root.glob("*/manifest.json"), key=lambda f: f.parent.name, reverse=True)
    for candidate in it:
        try:
            s, man = read_candidate(candidate.parent, identity, seed, count)
            return s, dict(step=s.step, captured=man["captured"], version=man["version"],
                           read_bytes=count[0], file_read_s=count[1],
                           read_s=CLOCK() - begin, rejected=rejected)
        except (OSError, KeyError, ValueError, TypeError, OverflowError) as exc:
            rejected.append([candidate.parent.name, str(exc)])
    raise ValueError(f"no valid commit for {identity}: {rejected}")
