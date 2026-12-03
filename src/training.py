"""Deterministic, restartable single-threaded NumPy training workload."""
import os
for _key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "BLIS_NUM_THREADS"):
    os.environ[_key] = "1"

import hashlib
import json
import numpy as np

D, H, K, BATCH, ROWS = 128, 128, 16, 64, 1024
PARAMS = D * H + H * K


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def dataset(seed):
    rng = np.random.Generator(np.random.PCG64(seed + 19001))
    x = rng.standard_normal((ROWS, D), dtype=np.float32)
    teacher = rng.standard_normal((D, K), dtype=np.float32)
    y = (x @ teacher).argmax(axis=1).astype("<i4")
    return x, y


def array_hash(*arrays):
    h = hashlib.sha256()
    for a in arrays:
        h.update(a.tobytes(order="C"))
    return h.hexdigest()


class Training:
    def __init__(self, seed):
        self.seed = seed
        self.x, self.y = dataset(seed)
        self.rng = np.random.Generator(np.random.PCG64(seed))
        self.weights = self.rng.standard_normal(PARAMS, dtype=np.float32) * np.float32(0.045)
        self.m = np.zeros_like(self.weights)
        self.v = np.zeros_like(self.weights)
        self.step = self.cursor = self.lr_tick = 0
        self.lr = 0.002

    def meta(self):
        return dict(seed=self.seed, step=self.step, cursor=self.cursor, lr_tick=self.lr_tick,
                    lr=self.lr, rng=self.rng.bit_generator.state)

    def digest(self):
        h = hashlib.sha256(canonical(self.meta()))
        for a in (self.weights, self.m, self.v):
            h.update(a.tobytes())
        return h.hexdigest()

    def advance(self):
        ids = (np.arange(BATCH) + self.cursor) % ROWS
        x, y = self.x[ids], self.y[ids]
        w1 = self.weights[:D * H].reshape(D, H)
        w2 = self.weights[D * H:].reshape(H, K)
        relu = np.maximum(x @ w1, 0)
        mask = (self.rng.random(relu.shape, dtype=np.float32) >= 0.125).astype(np.float32) / 0.875
        hidden = relu * mask
        logits = hidden @ w2
        p = np.exp(logits - logits.max(axis=1, keepdims=True))
        p /= p.sum(axis=1, keepdims=True)
        rows = np.arange(BATCH)
        loss = float(-np.log(p[rows, y]).mean())
        p[rows, y] -= 1
        p /= BATCH
        dh = ((p @ w2.T) * mask) * (relu > 0)
        grad = np.concatenate(((x.T @ dh).ravel(), (hidden.T @ p).ravel()))
        self.step += 1
        self.cursor += BATCH
        self.m *= 0.9
        self.m += 0.1 * grad
        self.v *= 0.999
        self.v += 0.001 * (grad * grad)
        self.weights -= self.lr * (self.m / (1 - 0.9**self.step)) / (
            np.sqrt(self.v / (1 - 0.999**self.step)) + 1e-8)
        self.lr_tick += 1
        self.lr = 0.002 / (1 + self.lr_tick / 40)
        return loss.hex()

    @classmethod
    def restore(cls, meta, model, optim):
        if len(model) != 4 * PARAMS or len(optim) != 8 * PARAMS:
            raise ValueError("wrong array size")
        s = cls(meta["seed"])
        s.step, s.cursor, s.lr_tick, s.lr = (meta[k] for k in ("step", "cursor", "lr_tick", "lr"))
        if s.step < 0 or s.cursor != BATCH * s.step or s.lr_tick != s.step:
            raise ValueError("inconsistent counters")
        s.rng.bit_generator.state = meta["rng"]
        s.weights[:] = np.frombuffer(model, dtype="<f4")
        s.m[:], s.v[:] = np.frombuffer(optim, dtype="<f4").reshape(2, PARAMS)
        return s
