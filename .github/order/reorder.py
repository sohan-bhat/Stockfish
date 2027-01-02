#!/usr/bin/env python3
"""Write a net with its transformer neurons in another order. Its evaluations stay the same."""
import hashlib
import pathlib
import struct
import sys

import numpy as np

net, order, outdir = sys.argv[1:4]
THREATS, PAIRS, PSQ = map(int, sys.argv[4:7])
L1, L2 = 1024, 32
perm = np.loadtxt(order, dtype=np.int64)
assert sorted(perm) == list(range(L1 // 2))
perm = np.concatenate([perm, perm + L1 // 2])
raw = np.fromfile(net, dtype=np.uint8)
new = raw.copy()
size = struct.unpack("<I", raw[8:12].tobytes())[0]
at = 12 + size
table, raws, stored = struct.unpack("<III", raw[at:at + 12].tobytes())
at += 12 + 2 * raws
at += 4  # hash of the transformer
print("description", size, "stacks", raws, stored, "transformer at", at)


def columns(start, rows, width):
    a = raw[start:start + rows * L1 * width].reshape(rows, L1, width)
    new[start:start + rows * L1 * width] = a[:, perm, :].reshape(-1)
    return start + rows * L1 * width


at = columns(at, 1, 2)  # biases
at = columns(at, THREATS + PAIRS, 1)
at = columns(at, PSQ, 1)
left = raw.size - at
assert left % stored == 0, (left, stored)
each = left // stored
print("bytes of a layer stack", each)
for s in range(stored):
    columns(at + s * each + 4 + 4 * L2, L2, 1)  # hash of the stack, biases, weights of the first layer
data = new.tobytes()
name = f"nn-{hashlib.sha256(data).hexdigest()[:12]}.nnue"
(pathlib.Path(outdir) / name).write_bytes(data)
print("RESULT wrote", name, "for", order)
