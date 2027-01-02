"""Self-play screen of many switches at once.

Every game pair plays a set of switches against the opposite set, so each game informs
every switch. The sets are the rows of a 16 x 16 Hadamard matrix, where the columns are
orthogonal. Effects of two switches together cancel between a set and its opposite.

play:   screen.py play <engine> <book> <seed> <minutes> <out file>
report: screen.py report <files>
"""
import math
import random
import re
import subprocess
import sys
import time

NAMES = "DECAY TTC FRESH QTM REP CAPL KP QSM PCB EVD CM QCK CPX".split()
COLUMNS = [1, 2, 4, 8, 15, 7, 11, 13, 14, 3, 5, 6, 9]  # columns of the Hadamard matrix, all different
FULL = (1 << len(NAMES)) - 1
PAIRS = 80


def mask(row):
    m = 0
    for i, c in enumerate(COLUMNS):
        if bin(row & c).count("1") % 2:
            m |= 1 << i
    return m


def play(engine, book, seed, minutes, out):
    end = time.time() + 60 * minutes
    rng = random.Random(seed)
    chunk = 0
    while True:
        rows = list(range(16))
        rng.shuffle(rows)
        for row in rows:
            if time.time() > end:
                return
            chunk += 1
            a = mask(row)
            b = FULL ^ a
            if rng.random() < 0.5:
                a, b = b, a
            cmd = ["./fastchess"]
            for name, m in (("a", a), ("b", b)):
                cmd += ["-engine", "cmd=" + engine, "name=" + name, "option.Mask=%d" % m]
            cmd += ["-each", "tc=2+0.02", "proto=uci", "option.Hash=16", "option.Threads=1"]
            cmd += ["-openings", "file=" + book, "format=epd", "order=random"]
            cmd += ["-srand", str(seed * 100000 + chunk), "-rounds", str(PAIRS), "-games", "2", "-repeat"]
            cmd += ["-concurrency", "4", "-recover", "-report", "penta=true", "-ratinginterval", "0"]
            cmd += ["-resign", "movecount=3", "score=600", "-draw", "movenumber=34", "movecount=8", "score=20"]
            r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            p = re.findall(r"Ptnml\(0-2\): \[(\d+), (\d+), (\d+), (\d+), (\d+)\]", r.stdout)
            bad = len(re.findall(r"loses on time|disconnect|stall|illegal", r.stdout))
            if not p:
                print(r.stdout[-1500:])
                sys.exit("no result")
            with open(out, "a") as f:
                f.write("%d %d %s %d\n" % (a, b, " ".join(p[-1]), bad))
            print(chunk, a, b, p[-1], "problems", bad, flush=True)


def normalized(p):
    n = sum(p)
    s = [0, 0.25, 0.5, 0.75, 1]
    m = sum(x * y for x, y in zip(p, s)) / n
    var = sum(x * (y - m) ** 2 for x, y in zip(p, s)) / n
    c = 800 / math.log(10) / math.sqrt(2)
    return c * (m - 0.5) / math.sqrt(var), c / math.sqrt(n), 400 / math.log(10) * 4 * (m - 0.5)


def report(files):
    rows = [list(map(int, x.split())) for f in files for x in open(f) if x.strip()]
    tot = [sum(r[i] for r in rows) for i in range(2, 7)]
    print("chunks", len(rows), "pairs", sum(tot), "games", 2 * sum(tot), "problems", sum(r[7] for r in rows))
    print("side a against side b, must be near zero: %+.2f +- %.2f nElo" % (normalized(tot)[0], 1.96 * normalized(tot)[1]))
    for i, name in enumerate(NAMES):
        p = [0] * 5
        for r in rows:
            q = r[2:7] if r[0] >> i & 1 else r[6:1:-1]
            p = [x + y for x, y in zip(p, q)]
        e, se, elo = normalized(p)
        print("%-6s %s  %+6.2f +- %.2f nElo (95%%)  %+5.2f Elo" % (name, p, e, 1.96 * se, elo))


if sys.argv[1] == "play":
    play(sys.argv[2], sys.argv[3], int(sys.argv[4]), float(sys.argv[5]), sys.argv[6])
else:
    report(sys.argv[2:])
