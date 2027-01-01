#!/usr/bin/env python3
"""Build several commits with the same flags and compare their bench times in pairs.

Base and candidate of a pair run at the same moment on two different physical cores, and swap the
cores for the next pair, so that both see the same noise. Every build exists once for every padding:
a few unused bytes in front of the hot code, which move all of it relative to the cache lines. So the
mean over the paddings does not hang on the luck of one layout.
"""
import argparse
import json
import math
import os
import pathlib
import random
import re
import shutil
import statistics
import subprocess
import sys
import time

p = argparse.ArgumentParser()
p.add_argument("--config", required=True)
p.add_argument("--comp", required=True)
p.add_argument("--arch", required=True)
p.add_argument("--out", required=True)
p.add_argument("--seed", type=int, default=0)
a = p.parse_args()
cfg = json.load(open(a.config))
out = pathlib.Path(a.out)
out.mkdir(parents=True, exist_ok=True)
repo = pathlib.Path.cwd()
build_root = repo.parent / "builds"
build_root.mkdir(exist_ok=True)
base = cfg["base"]
cands = cfg["candidates"]
pads = cfg.get("pads", [0])
pairs = cfg.get("pairs", 64)
expected = cfg.get("signature", 2828018)
bench_args = cfg.get("bench", "bench").split()
rng = random.Random(a.seed)


def sh(cmd, **kw):
    return subprocess.run(cmd, shell=isinstance(cmd, str), check=True, text=True,
                          capture_output=True, **kw).stdout


model = re.search(r"Model name:\s*(.*)", sh("lscpu")).group(1)
flags = open("/proc/cpuinfo").read()
arch = a.arch
if arch == "best":
    arch = "x86-64-avx512icl" if "avx512_vbmi2" in flags else "x86-64-bmi2"
if arch == "x86-64-avx512icl" and "avx512_vbmi2" not in flags:
    arch = "x86-64-bmi2"
compiler = sh("g++ --version" if a.comp == "gcc" else "clang++ --version").split("\n")[0]
print(f"RESULT cpu {model} | {compiler} | {arch} | seed {a.seed}", flush=True)

# one logical cpu of every physical core
cores = {}
for d in sorted(pathlib.Path("/sys/devices/system/cpu").glob("cpu[0-9]*")):
    sib = d / "topology/thread_siblings_list"
    if sib.exists():
        cores.setdefault(sib.read_text().strip(), int(d.name[3:]))
slots = sorted(cores.values())[:2]
if len(slots) < 2:
    slots = [0, 1]
print("RESULT cores used", slots, "of", sorted(cores), flush=True)

net_dir = None


def build(name, ref, pad):
    global net_dir
    d = build_root / f"{name}_{pad}"
    sh(["git", "worktree", "add", "--detach", "-f", str(d), ref])
    src = d / "src"
    if net_dir:
        for f in net_dir.glob("nn-*.nnue"):
            if not (src / f.name).exists():
                os.link(f, src / f.name)
    if pad:
        with open(src / "misc.cpp", "a") as f:
            f.write('\nasm(".pushsection .text.hot,\\"ax\\",@progbits; .skip %d, 0xCC; .popsection");\n'
                    % pad)
            f.write('asm(".pushsection .text,\\"ax\\",@progbits; .skip %d, 0xCC; .popsection");\n' % pad)
    t = time.time()
    r = subprocess.run(["make", f"-j{os.cpu_count()}", "profile-build", f"ARCH={arch}",
                        f"COMP={a.comp}"], cwd=src, text=True, capture_output=True)
    (out / f"build_{name}_{pad}.log").write_text(r.stdout + r.stderr)
    if r.returncode:
        print(r.stdout[-3000:], r.stderr[-3000:])
        sys.exit(f"build of {name} failed")
    if not net_dir:
        net_dir = src
    exe = build_root / f"sf_{name}_{pad}"
    shutil.copy(src / "stockfish", exe)
    text = re.search(r"\.text\s+(\d+)", sh(["size", "-A", str(exe)])).group(1)
    print(f"RESULT built {name} pad {pad} in {time.time() - t:.0f} s, .text {text}", flush=True)
    return exe


def start(exe, cpu):
    return subprocess.Popen(["taskset", "-c", str(cpu), str(exe)] + bench_args,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)


def finish(proc):
    err = proc.stderr.read()
    _, status, ru = os.wait4(proc.pid, 0)
    proc.returncode = status
    ms = int(re.search(r"Total time \(ms\)\s*:\s*(\d+)", err).group(1))
    nodes = int(re.search(r"Nodes searched\s*:\s*(\d+)", err).group(1))
    return ms, nodes, ru.ru_utime + ru.ru_stime


names = [base["name"]] + [c["name"] for c in cands]
refs = {base["name"]: base["ref"], **{c["name"]: c["ref"] for c in cands}}
exes = {(n, pad): build(n, refs[n], pad) for pad in pads for n in names}

signatures = {}
for key, exe in exes.items():
    ms, nodes, cpu = finish(start(exe, slots[0]))
    signatures[key] = nodes
    print(f"RESULT signature {key[0]} pad {key[1]}: {nodes}, {1000 * nodes / ms:.0f} nps", flush=True)
bad = {k: v for k, v in signatures.items() if expected and v != expected}
if bad and not cfg.get("allow_other_signature"):
    sys.exit(f"wrong signature: {bad}")

rows = []
jobs = [(c["name"], pad) for c in cands for pad in pads]
deadline = time.time() + 60 * cfg.get("minutes", 30)
done = 0
for i in range(pairs):
    rng.shuffle(jobs)
    for swap in (0, 1):
        for name, pad in jobs:
            s = slots[::-1] if swap ^ (i & 1) else slots
            pb, pc = start(exes[base["name"], pad], s[0]), start(exes[name, pad], s[1])
            rb, rc = finish(pb), finish(pc)
            rows.append(dict(cand=name, pad=pad, i=i, swap=swap, slot=s[1], base_ms=rb[0],
                             cand_ms=rc[0], base_cpu=rb[2], cand_cpu=rc[2]))
    done = i + 1
    if time.time() > deadline:
        break
json.dump(rows, open(out / "pairs.json", "w"))


def summary(values):
    m = statistics.fmean(values)
    sd = statistics.stdev(values) if len(values) > 1 else float("nan")
    return m, 1.98 * sd / math.sqrt(len(values)), sd


print(f"RESULT {done} rounds, each with two pairs for every candidate and padding")
for what in ("ms", "cpu"):
    for c in cands:
        per_pad = []
        for pad in pads + ["all"]:
            # one value for each round: mean over both core assignments
            by_round = {}
            for r in rows:
                if r["cand"] == c["name"] and pad in ("all", r["pad"]):
                    d = math.log(r["base_" + what] / r["cand_" + what])
                    by_round.setdefault((r["i"], r["pad"]), []).append(d)
            values = [100 * statistics.fmean(v) for v in by_round.values()]
            m, ci, sd = summary(values)
            if pad != "all":
                per_pad.append(m)
            med = statistics.median(values)
            print(f"RESULT {what:3} {c['name']:>24} pad {pad!s:>3}: speed {m:+.3f} % +- {ci:.3f} "
                  f"(median {med:+.3f}, sd {sd:.2f}, n {len(values)})")
        if len(per_pad) > 1:
            m, _, sd = summary(per_pad)
            t = {2: 12.7, 3: 4.30, 4: 3.18, 5: 2.78, 6: 2.57}.get(len(per_pad), 2.45)
            print(f"RESULT {what:3} {c['name']:>24} over paddings: {m:+.3f} % +- "
                  f"{t * sd / math.sqrt(len(per_pad)):.3f}, sd between paddings {sd:.3f}")
