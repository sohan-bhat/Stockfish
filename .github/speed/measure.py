#!/usr/bin/env python3
"""Compare the bench times of the builds of build.py in pairs.

Base and candidate of a pair run at the same moment on two different physical cores, and swap the
cores for the next pair, so that both see the same noise. Every build exists once for every padding,
so the mean over the paddings does not hang on the luck of one code layout.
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
base, cands = cfg["base"], cfg["candidates"]
pads = cfg.get("pads", [0])
rounds = cfg.get("rounds", 16)
# Searches to measure. "nodes" is the number that each build must have, or the same for all if it is
# missing. If "busy", the other threads of both cores search at the same time, as on fishtest.
benches = {b["args"] + " busy" * b.get("busy", False): b for b in cfg.get("benches", [{"args": "bench", "nodes": 2828018}])}
rng = random.Random(a.seed)


def sh(cmd):
    return subprocess.run(cmd, check=True, text=True, capture_output=True).stdout


model = re.search(r"Model name:\s*(.*)", sh(["lscpu"])).group(1)
print(f"RESULT cpu {model} | {index['comp']} {index['arch']} | seed {a.seed} | {' / '.join(benches)}", flush=True)

# one logical cpu of each of two physical cores, and the other logical cpus of them
cores = {}
for d in sorted(pathlib.Path("/sys/devices/system/cpu").glob("cpu[0-9]*")):
    sib = d / "topology/thread_siblings_list"
    if sib.exists():
        cores.setdefault(sib.read_text().strip(), []).append(int(d.name[3:]))
used = sorted(cores.values())[:2]
if len(used) < 2:
    used = [[0], [1]]
slots = [c[0] for c in used]
others = [cpu for c in used for cpu in c[1:]]
print("RESULT cores used", slots, "busy", others, "of", sorted(cores), flush=True)

weights = (builds / "net").read_bytes()
exes = {}
for key, b in index["builds"].items():
    name, pad = key.split("|")
    data = (builds / b["file"]).read_bytes()
    exe = out / b["file"]
    exe.write_bytes(data[:b["at"]] + weights + data[b["at"]:])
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
    ms = int(re.search(r"Total time \(ms\)\s*:\s*(\d+)", err).group(1))
    nodes = int(re.search(r"Nodes searched\s*:\s*(\d+)", err).group(1))
    return ms, nodes, ru.ru_utime + ru.ru_stime


hw = False
if subprocess.run("command -v perf", shell=True, capture_output=True).returncode == 0:
    t = subprocess.run(["perf", "stat", "-x,", "-e", "instructions:u", "true"], text=True, capture_output=True).stderr
    hw = bool(re.search(r"^\d+,", t, re.M))
print("RESULT hardware counters", hw, flush=True)
bad = []
for bench, expected in {b["args"]: b.get("nodes") for b in benches.values()}.items():
    for (name, pad), exe in exes.items():
        ms, nodes, cpu = finish(start(exe, slots[0], bench))
        expected = expected or nodes
        if nodes != expected:
            bad.append((bench, name, nodes))
        extra = ""
        if hw and pad == pads[0]:
            t = subprocess.run(["perf", "stat", "-x,", "-e",
                                "instructions:u,cycles:u,branch-misses:u,L1-dcache-load-misses:u",
                                "taskset", "-c", str(slots[0]), str(exe)] + bench.split(),
                               text=True, capture_output=True).stderr
            c = dict((m[1], int(m[0])) for m in re.findall(r"^(\d+),,([\w\-]+):u", t, re.M))
            extra = ", " + ", ".join(f"{k} {v / 1e6:.1f} M" for k, v in c.items())
        print(f"RESULT signature {name} pad {pad}, {bench}: {nodes}, {1000 * nodes / ms:.0f} nps{extra}", flush=True)
if bad:
    sys.exit(f"wrong signature: {bad}")

rows = []
jobs = [(c["name"], pad, pad + c.get("shift", 0), bench) for c in cands for pad in pads for bench in benches]
deadline = time.time() + 60 * cfg.get("minutes", 25)
done = 0
for i in range(rounds):
    rng.shuffle(jobs)
    jobs.sort(key=lambda j: benches[j[3]].get("busy", False))  # first those without company
    company = []
    for name, pad, cand_pad, bench in jobs:
        if benches[bench].get("busy") and not company:
            company = [start(exes[base["name"], pads[0]], cpu, "bench 16 1 60") for cpu in others]
            time.sleep(1)
        for swap in (0, 1):
            s = slots[::-1] if swap ^ (i & 1) else slots
            args = benches[bench]["args"]
            pb, pc = start(exes[base["name"], pad], s[0], args), start(exes[name, cand_pad], s[1], args)
            rb, rc = finish(pb), finish(pc)
            rows.append(dict(cand=name, pad=pad, bench=bench, i=i, swap=swap, slot=s[1], base_ms=rb[0], cand_ms=rc[0],
                             base_cpu=rb[2], cand_cpu=rc[2]))
    for c in company:
        assert c.poll() is None, "the other threads were not busy all the time"
        c.kill()
        c.wait()
    done = i + 1
    if time.time() > deadline:
        break
json.dump(dict(cpu=model, comp=index["comp"], arch=index["arch"], rows=rows), open(out / "pairs.json", "w"))
T = {2: 12.7, 3: 4.30, 4: 3.18, 5: 2.78, 6: 2.57, 7: 2.45, 8: 2.36}


def summary(values):
    n = len(values)
    sd = statistics.stdev(values) if n > 1 else float("nan")
    return statistics.fmean(values), T.get(n, 2.0) * sd / math.sqrt(n), sd


print(f"RESULT {done} rounds, each with two pairs for every candidate and padding")
for what in ("ms", "cpu"):
    for bench in benches:
        for c in cands:
            per_pad = []
            for pad in pads + ["all"]:
                # one value for each round: mean over both core assignments
                by_round = {}
                for r in rows:
                    if r["cand"] == c["name"] and r["bench"] == bench and pad in ("all", r["pad"]):
                        by_round.setdefault((r["i"], r["pad"]), []).append(math.log(r["base_" + what] / r["cand_" + what]))
                values = [100 * statistics.fmean(v) for v in by_round.values()]
                m, ci, sd = summary(values)
                if pad != "all":
                    per_pad.append(m)
                print(f"RESULT {what:3} {bench} | {c['name']:>12} pad {pad!s:>3}: speed {m:+.3f} % +- {ci:.3f} "
                      f"(median {statistics.median(values):+.3f}, sd {sd:.2f}, pairs {2 * len(values)})")
            if len(per_pad) > 1:
                m, ci, sd = summary(per_pad)
                print(f"RESULT {what:3} {bench} | {c['name']:>12} over paddings: {m:+.3f} % +- {ci:.3f}, sd between paddings {sd:.3f}")
