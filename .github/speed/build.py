#!/usr/bin/env python3
"""Build several commits with the same flags, each with several paddings, for measure.py.

The network is the same in all of them and by far the largest part of a binary, so it is cut out of
each and stored once.
"""
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import time

p = argparse.ArgumentParser()
p.add_argument("--config", required=True)
p.add_argument("--comp", required=True)
p.add_argument("--arch", required=True)
p.add_argument("--out", required=True)
a = p.parse_args()
cfg = json.load(open(a.config))
out = pathlib.Path(a.out).resolve()
out.mkdir(parents=True, exist_ok=True)
root = pathlib.Path.cwd().parent / "builds"
root.mkdir(exist_ok=True)
pads = cfg.get("pads", [0])
net = None
index = {"arch": a.arch, "comp": a.comp, "builds": {}}


def sh(cmd):
    return subprocess.run(cmd, check=True, text=True, capture_output=True).stdout


print("RESULT", sh(["g++" if a.comp == "gcc" else "clang++", "--version"]).split("\n")[0], a.arch, flush=True)


def build(name, ref, pad):
    global net
    d = root / f"{name}_{pad}"
    sh(["git", "worktree", "add", "--detach", "-f", str(d), ref])
    src = d / "src"
    if net:
        os.link(net, src / net.name)
    if pad:
        # Unused bytes in front of the hot and the other code move it relative to the cache lines
        with open(src / "misc.cpp", "a") as f:
            for section in (".text.hot", ".text"):
                f.write(f'\nasm(".pushsection {section},\\"ax\\",@progbits; .skip {pad}, 0xCC; .popsection");\n')
    t = time.time()
    r = subprocess.run(["make", f"-j{os.cpu_count()}", "profile-build", f"ARCH={a.arch}", f"COMP={a.comp}"],
                       cwd=src, text=True, capture_output=True)
    (out / f"build_{name}_{pad}.log").write_text(r.stdout + r.stderr)
    if r.returncode:
        print(r.stdout[-3000:], r.stderr[-6000:])
        sys.exit(f"build of {name} failed")
    if not net:
        net = max(src.glob("nn-*.nnue"), key=lambda f: f.stat().st_size)
        (out / "net").write_bytes(net.read_bytes())
    exe = src / "stockfish"
    text = re.search(r"\.text\s+(\d+)", sh(["size", "-A", str(exe)])).group(1)
    data, weights = exe.read_bytes(), net.read_bytes()
    at = data.find(weights)
    if at < 0:
        sys.exit("network not found in the binary")
    file = f"sf_{name}_{pad}"
    (out / file).write_bytes(data[:at] + data[at + len(weights):])
    index["builds"][f"{name}|{pad}"] = dict(file=file, at=at, size=len(data))
    print(f"RESULT built {name} pad {pad} in {time.time() - t:.0f} s, .text {text}", flush=True)
    subprocess.run(["git", "worktree", "remove", "--force", str(d)] if net.parent != src else ["true"], check=True)


for c in [cfg["base"]] + cfg["candidates"]:
    for pad in pads:
        build(c["name"], c["ref"], pad + c.get("shift", 0))
json.dump(index, open(out / "index.json", "w"), indent=1)
