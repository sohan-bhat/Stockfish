#!/usr/bin/env python3
"""Compare the bench times of one executable with several nets, in pairs on two physical cores."""
import json
import math
import os
import pathlib
import random
import re
import statistics
import subprocess
import sys
import time

d = pathlib.Path(sys.argv[1]).resolve()
seed, minutes = int(sys.argv[2]), float(sys.argv[3])
rng = random.Random(seed)
exe = d / "stockfish"
exe.chmod(0o755)
nets = {re.search(r"wrote (\S+)", (d / f"{o}.log").read_text()).group(1): o for o in ("climbed", "best", "sorted")}
base = [n.name for n in (d / "nets").glob("*.nnue") if n.name not in nets][0]
model = re.search(r"Model name:\s*(.*)", subprocess.run(["lscpu"], text=True, capture_output=True).stdout).group(1)
print("RESULT cpu", model, "base", base, nets, flush=True)


def start(net, cpu):
    p = subprocess.Popen(["taskset", "-c", str(cpu), str(exe)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE, text=True)
    p.stdin.write(f"setoption name EvalFile value {d}/nets/{net}\nbench\nquit\n")
    p.stdin.close()
    return p


def finish(p):
    err = p.stderr.read()
    p.wait()
    assert re.search(r"Nodes searched\s*:\s*2828018", err), err[-400:]
    return int(re.search(r"Total time \(ms\)\s*:\s*(\d+)", err).group(1))


rows, end = [], time.time() + 60 * minutes
jobs = [(n, mode) for n in nets for mode in ("pair", "quad")]
i = 0
while time.time() < end:
    rng.shuffle(jobs)
    for net, mode in jobs:
        v = []
        for swap in (0, 1):
            b, c = base, net
            if mode == "pair":
                plan = [(b, 0), (c, 2)] if not swap else [(c, 0), (b, 2)]
            else:
                plan = [(b, 0), (c, 1), (c, 2), (b, 3)] if not swap else [(c, 0), (b, 1), (b, 2), (c, 3)]
            t = {b: 0, c: 0}
            for n, p in [(n, start(n, cpu)) for n, cpu in plan]:
                t[n] += finish(p)
            v.append(100 * math.log(t[b] / t[c]))
        rows.append((nets[net], mode, statistics.fmean(v)))
    i += 1


def middle(v):
    v = sorted(v)
    k = len(v) // 4
    return statistics.fmean(v[k:len(v) - k])


for mode in ("pair", "quad"):
    for o in nets.values():
        v = [r[2] for r in rows if r[0] == o and r[1] == mode]
        boot = sorted(middle(rng.choices(v, k=len(v))) for _ in range(2000))
        print(f"RESULT {mode} {o:>8}: speed {middle(v):+.2f} % [{boot[49]:+.2f}, {boot[1949]:+.2f}], plain mean {statistics.fmean(v):+.2f}, {len(v)} rounds", flush=True)
json.dump(rows, open("rows.json", "w"))
