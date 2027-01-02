#!/usr/bin/env python3
"""Build one commit with many sets of compiler options, for measure.py.

All of them use the same profile, as the options only take effect after the profile is read.
"""
import argparse
import concurrent.futures
import json
import os
import pathlib
import re
import shutil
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
root = pathlib.Path.cwd().parent / "flagbuilds"
root.mkdir(exist_ok=True)
cxx = cfg.get("cxx", {}).get(a.comp)
index = {"arch": a.arch, "comp": cxx or a.comp, "builds": {}}


def sh(cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kw).stdout


def make(src, *args):
    cmd = ["make", *args, f"ARCH={a.arch}", f"COMP={a.comp}"] + ([f"COMPCXX={cxx}"] if cxx else [])
    return subprocess.run(cmd, cwd=src, text=True, capture_output=True)


print("RESULT", sh([cxx or ("g++" if a.comp == "gcc" else "clang++"), "--version"]).split("\n")[0], a.arch, flush=True)
prof = root / "prof"
sh(["git", "worktree", "add", "--detach", "-f", str(prof), cfg["base"]["ref"]])
src = prof / "src"
mk = (src / "Makefile").read_text()
mark = "### ==========================================================================\n### Section 4. Public Targets\n"
assert mk.count(mark) == 1
(src / "Makefile").write_text(mk.replace(mark, "CXXFLAGS += $(FLAGS_TO_TRY)\n\n" + mark))
for step in (["net"], ["objclean", "profileclean"], [f"-j{os.cpu_count()}", f"{a.comp}-profile-make"]):
    r = make(src, *step)
    if r.returncode:
        sys.exit(r.stdout[-3000:] + r.stderr[-6000:])
subprocess.run(["./stockfish", "bench"], cwd=src, check=True, capture_output=True)
make(src, "objclean")
net = max(src.glob("nn-*.nnue"), key=lambda f: f.stat().st_size)
weights = net.read_bytes()
(out / "net").write_bytes(weights)
print("RESULT profile files", len(list((src / "profdir").rglob("*.gcda"))) + len(list(src.glob("*.profraw"))), flush=True)


def build(c):
    t = time.time()
    d = root / f"v_{c['name']}"
    shutil.copytree(src, d / "src", ignore=shutil.ignore_patterns("*.nnue", "stockfish"))
    s = d / "src"
    os.link(net, s / net.name)
    # the names of the profile files hold the folder of the objects
    old, new = str(src).replace("/", "#"), str(s).replace("/", "#")
    for f in (s / "profdir").rglob("*.gcda") if (s / "profdir").exists() else []:
        f.rename(f.with_name(f.name.replace(old, new)))
    r = make(s, "-j2", f"{a.comp}-profile-use", "FLAGS_TO_TRY=" + c.get("flags", ""))
    (out / f"build_{c['name']}.log").write_text(r.stdout + r.stderr)
    exe = s / "stockfish"
    if r.returncode or not exe.exists():
        return f"RESULT FAILED {c['name']}: " + " / ".join(re.findall(r"error: .*", r.stderr)[:2])
    missing = len(re.findall(r"missing-profile|profile count data file not found", r.stderr))
    text = re.search(r"\.text\s+(\d+)", sh(["size", "-A", str(exe)])).group(1)
    data = exe.read_bytes()
    at = data.find(weights)
    file = f"sf_{c['name']}_0"
    (out / file).write_bytes(data[:at] + data[at + len(weights):])
    index["builds"][f"{c['name']}|0"] = dict(file=file, at=at, size=len(data))
    shutil.rmtree(d)
    return f"RESULT built {c['name']} in {time.time() - t:.0f} s, .text {text}, {missing} missing profiles, {c.get('flags', '')}"


with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
    for line in pool.map(build, [cfg["base"]] + cfg["candidates"]):
        print(line, flush=True)
json.dump(index, open(out / "index.json", "w"), indent=1)
