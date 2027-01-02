#!/usr/bin/env python3
"""Compare the bench times of the builds of build.py or flags.py.

pair: base and candidate run at the same moment on two different physical cores, and swap the cores
      for the next pair, so that both see the same noise.
quad: two base and two candidate processes fill all threads of two physical cores, one of each kind
      on every core. That is how fishtest uses a machine. Both versions have the same number of
      processes, as processes of one executable share the network in memory.

Every build can exist for several paddings, so the mean over the paddings does not hang on the luck
of one code layout. Times are cpu times. Busy neighbours on the host cause outliers, so the result
is the mean of the middle half of the values, and its range comes from a bootstrap.
"""
import argparse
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

p = argparse.ArgumentParser()
p.add_argument("--config", required=True)
p.add_argument("--builds", required=True)
p.add_argument("--out", required=True)
p.add_argument("--seed", type=int, default=0)
a = p.parse_args()
cfg = json.load(open(a.config))
builds = pathlib.Path(a.builds).resolve()
index = json.load(open(builds / "index.json"))
out = pathlib.Path(a.out).resolve()
out.mkdir(parents=True, exist_ok=True)
base = cfg["base"]
pads = cfg.get("pads", [0])
cands = [c for c in cfg["candidates"] if f"{c['name']}|{pads[0] + c.get('shift', 0)}" in index["builds"]]
rounds = cfg.get("rounds", 16)
benches = cfg.get("benches", [{"args": "bench", "mode": "pair"}])
rng = random.Random(a.seed)


def sh(cmd):
    return subprocess.run(cmd, check=True, text=True, capture_output=True).stdout


model = re.search(r"Model name:\s*(.*)", sh(["lscpu"])).group(1)
print(f"RESULT cpu {model} | {index['comp']} {index['arch']} | seed {a.seed}", flush=True)

# the logical cpus of two physical cores
cores = {}
for d in sorted(pathlib.Path("/sys/devices/system/cpu").glob("cpu[0-9]*")):
    sib = d / "topology/thread_siblings_list"
    if sib.exists():
        cores.setdefault(sib.read_text().strip(), []).append(int(d.name[3:]))
used = sorted(cores.values())[:2]
if len(used) < 2 or min(map(len, used)) < 2:
    print("RESULT no two cores with two threads here", cores)
    used = [[0, 1], [2, 3]]
print("RESULT cores", used, flush=True)

net = builds / "net"
weights = net.read_bytes() if net.exists() else b""
exes = {}
for key, b in index["builds"].items():
    name, pad = key.split("|")
    data = (builds / b["file"]).read_bytes()
    exe = out / b["file"]
    exe.write_bytes(data[:b["at"]] + weights + data[b["at"]:] if b["at"] >= 0 else data)
    assert exe.stat().st_size == b["size"]
    exe.chmod(0o755)
    exes[name, int(pad)] = exe


def start(exe, cpu, bench):
    return subprocess.Popen(["taskset", "-c", str(cpu), str(exe)] + bench.split(),
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)


def finish(proc):
    err = proc.stderr.read()
    _, status, ru = os.wait4(proc.pid, 0)
    proc.returncode = status
    assert status == 0, err[-500:]
    nodes = int(re.search(r"Nodes searched\s*:\s*(\d+)", err).group(1))
    return ru.ru_utime + ru.ru_stime, nodes


hw = False
if subprocess.run("command -v perf", shell=True, capture_output=True).returncode == 0:
    t = subprocess.run(["perf", "stat", "-x,", "-e", "instructions:u", "true"], text=True, capture_output=True).stderr
    hw = bool(re.search(r"^\d+,", t, re.M))
print("RESULT hardware counters", hw, flush=True)
events = cfg.get("events", "instructions,cycles,branch-misses,L1-dcache-load-misses,L1-icache-load-misses").split(",")
bad = []
for args in dict.fromkeys(b["args"] for b in benches):
    expected = None
    for (name, pad), exe in exes.items():
        cpu, nodes = finish(start(exe, used[0][0], args))
        expected = expected or nodes
        if nodes != expected:
            bad.append((args, name, nodes))
        extra = ""
        if hw and pad == pads[0]:
            t = subprocess.run(["perf", "stat", "-x,", "-e", ",".join(e + ":u" for e in events), "taskset", "-c",
                                str(used[0][0]), str(exe)] + args.split(), text=True, capture_output=True).stderr
            c = dict((m[1], int(m[0])) for m in re.findall(r"^(\d+),,([\w\-.]+):u", t, re.M))
            extra = ", " + ", ".join(f"{k} {v / 1e6:.1f} M" for k, v in c.items())
        print(f"RESULT signature {name} pad {pad}, {args}: {nodes}, {nodes / cpu / 1000:.0f} knps{extra}", flush=True)
if bad:
    sys.exit(f"wrong signature: {bad}")

rows = []
jobs = [(c["name"], pad, pad + c.get("shift", 0), k) for c in cands for pad in pads for k in range(len(benches))]
deadline = time.time() + 60 * cfg.get("minutes", 25)
done = 0
for i in range(rounds):
    rng.shuffle(jobs)
    for name, pad, cand_pad, k in jobs:
        args, mode = benches[k]["args"], benches[k].get("mode", "pair")
        b, c = exes[base["name"], pad], exes[name, cand_pad]
        for swap in rng.sample((0, 1), 2):
            (a0, a1), (b0, b1) = used
            if mode == "pair":
                plan = [(b, a0), (c, b0)] if not swap else [(c, a0), (b, b0)]
            else:
                plan = [(b, a0), (c, a1), (c, b0), (b, b1)] if not swap else [(c, a0), (b, a1), (b, b0), (c, b1)]
            procs = [(exe, start(exe, cpu, args)) for exe, cpu in plan]
            t = {b: 0.0, c: 0.0}
            for exe, proc in procs:
                t[exe] += finish(proc)[0]
            rows.append([name, pad, k, i, swap, round(t[b], 4), round(t[c], 4)])
    done = i + 1
    if time.time() > deadline:
        break
json.dump(dict(cpu=model, comp=index["comp"], arch=index["arch"], seed=a.seed, benches=benches, pads=pads,
               cols=["cand", "pad", "bench", "round", "swap", "base", "new"], rows=rows), open(out / "pairs.json", "w"))


def middle(v):
    v = sorted(v)
    k = len(v) // 4
    return statistics.fmean(v[k:len(v) - k])


print(f"RESULT {done} rounds, each with two runs for every candidate and padding")
for k, bench in enumerate(benches):
    for c in cands:
        by_pad = {}
        for name, pad, kk, i, swap, tb, tc in rows:
            if name == c["name"] and kk == k:
                by_pad.setdefault(pad, {}).setdefault(i, []).append(100 * math.log(tb / tc))
        by_pad = {pad: [statistics.fmean(v) for v in d.values()] for pad, d in by_pad.items()}
        est = statistics.fmean(middle(v) for v in by_pad.values())
        boot = sorted(statistics.fmean(middle(rng.choices(v, k=len(v))) for v in by_pad.values()) for _ in range(2000))
        print(f"RESULT {bench.get('mode', 'pair')} {bench['args']} | {c['name']:>14}: speed {est:+.2f} % [{boot[49]:+.2f}, {boot[1949]:+.2f}]"
              + ", paddings " + " ".join(f"{middle(v):+.2f}" for v in by_pad.values())
              + f", plain mean {statistics.fmean(x for v in by_pad.values() for x in v):+.2f}", flush=True)
