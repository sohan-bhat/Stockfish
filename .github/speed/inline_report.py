# Attribute sampled addresses to inlined functions and to source lines.
# usage: inline_report.py <binary> <file with "hexaddress count" lines>
import collections
import re
import shutil
import subprocess
import sys

binary, path = sys.argv[1:3]
counts = {}
for line in open(path):
    address, count = line.split()
    counts[int(address, 16)] = counts.get(int(address, 16), 0) + int(count)
total = sum(counts.values())

tool = next(t for t in ("llvm-symbolizer", "llvm-symbolizer-18", "llvm-symbolizer-17",
                        "llvm-symbolizer-16") if shutil.which(t))
addresses = sorted(counts)
text = subprocess.run([tool, "--obj=" + binary, "--inlining", "--demangle", "-s"],
                      input="\n".join(hex(a) for a in addresses) + "\n",
                      capture_output=True, text=True).stdout
blocks = text.strip("\n").split("\n\n")
assert len(blocks) == len(addresses), (len(blocks), len(addresses))


def short(name):
    name = re.sub(r"Stockfish::|\(anonymous namespace\)::|std::", "", name)
    depth, result = 0, []
    for c in name:
        if c == "(" and not "".join(result).endswith("operator"):
            break
        result.append(c)
    return "".join(result)[:110]


inner = collections.Counter()
anywhere = collections.Counter()
outer = collections.Counter()
lines = collections.Counter()
outer_inner = collections.Counter()
for address, block in zip(addresses, blocks):
    rows = block.split("\n")
    frames = [(short(rows[i]), rows[i + 1]) for i in range(0, len(rows) - 1, 2)]
    c = counts[address]
    inner[frames[0][0]] += c
    outer[frames[-1][0]] += c
    for name in {f[0] for f in frames}:
        anywhere[name] += c
    lines[frames[0][1].rsplit(":", 1)[0] + "  " + frames[0][0]] += c
    outer_inner[" < ".join(f[0][:60] for f in frames[:4])] += c

for title, counter, n in (("outer function (real symbol)", outer, 45),
                          ("function anywhere in the inline chain", anywhere, 130),
                          ("innermost inlined function", inner, 90),
                          ("inline chain, innermost first", outer_inner, 120),
                          ("source line", lines, 250)):
    print(f"\n=== {title}, {total} samples")
    for name, c in counter.most_common(n):
        print(f"{100 * c / total:6.2f}%  {name}")
