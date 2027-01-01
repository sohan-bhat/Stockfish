import glob, sys
import numpy as np

REC = 96
reduced, other = int(sys.argv[1]), int(sys.argv[2])
a = [np.fromfile(f, dtype=np.int16) for f in sorted(glob.glob("probe_*.bin"))]
a = [x[: len(x) // REC * REC].reshape(-1, REC) for x in a]
n = sum(len(x) for x in a)
print("RESULT records", n)
t = np.concatenate([x[:, 0] for x in a])
dep = np.concatenate([x[:, 1] for x in a])
fl = np.concatenate([x[:, 57] for x in a])
red = (t == 1) & (fl == 0) & (dep >= 3)
rng = np.random.default_rng(1)
keep = np.zeros(n, bool)
for name, m, take in (("reduced moves", red, reduced), ("other moves", (t == 1) & ~red, other),
                      ("futility", t == 2, other), ("depth", t == 3, other), ("razor", t == 5, other)):
    i = np.flatnonzero(m)
    k = min(take, len(i))
    print("RESULT", name, len(i), "kept", k, "by depth", np.bincount(dep[i], minlength=16)[:16].tolist())
    keep[rng.choice(i, k, replace=False)] = True
with open("sample.bin", "wb") as f:
    o = 0
    for x in a:
        x[keep[o:o + len(x)]].tofile(f)
        o += len(x)
