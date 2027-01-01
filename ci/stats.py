import glob, sys
import numpy as np

REC = 80
take = int(sys.argv[1])
a = [np.fromfile(f, dtype=np.int16) for f in sorted(glob.glob("probe_*.bin"))]
a = np.concatenate([x[: len(x) // REC * REC].reshape(-1, REC) for x in a])
print("RESULT records", len(a))
rng = np.random.default_rng(1)
out = []
for t, name in ((1, "moves"), (2, "futility"), (3, "depth"), (5, "razor")):
    b = a[a[:, 0] == t]
    print("RESULT", name, len(b), "by depth", np.bincount(b[:, 1], minlength=16)[:16].tolist())
    print("RESULT", name, "fail high", float((b[:, 65] > 0).mean()) if t != 3 else float((b[:, 65] >= 0).mean()),
          "nodes of probes", float((2.0 ** (b[:, 68] / 16)).sum()))
    if len(b) > take:
        b = b[np.sort(rng.choice(len(b), take, replace=False))]
    out.append(b)
np.concatenate(out).tofile("sample.bin")
