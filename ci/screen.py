"""Self-play screen of many switches at once.

Every match plays a set of switches against the opposite set, so each game informs every
switch. The sets are the rows of a 16 x 16 Hadamard matrix with a new random assignment of
switches to columns in every block of 16 matches.

play:   screen.py play <engine> <book> <seed> <minutes> <out file> <number of switches>
report: screen.py report <number of switches> <files>
"""
import math
import os
import random
import re
import subprocess
import sys
import threading
import time

PAIRS = 12


def worker(k, engine, lines, seed, end, out, count, lock):
    rng = random.Random(seed * 100 + k)
    full = (1 << count) - 1
    while True:
        columns = rng.sample(range(1, 16), count)
        flip = rng.getrandbits(count)
        rows = list(range(16))
        rng.shuffle(rows)
        for row in rows:
            if time.time() > end:
                return
            a = flip
            for i, c in enumerate(columns):
                if bin(row & c).count("1") % 2:
                    a ^= 1 << i
            b = full ^ a
            book = "book%d.epd" % k
            with open(book, "w") as f:
                f.writelines(rng.sample(lines, PAIRS))
            cmd = ["./fastchess"]
            for name, m in (("a", a), ("b", b)):
                cmd += ["-engine", "cmd=" + engine, "name=" + name, "option.Mask=%d" % m]
            cmd += ["-each", "tc=2+0.02", "proto=uci", "option.Hash=16", "option.Threads=1"]
            cmd += ["-openings", "file=" + book, "format=epd", "order=sequential"]
            cmd += ["-rounds", str(PAIRS), "-games", "2", "-repeat", "-concurrency", "1", "-recover"]
            cmd += ["-report", "penta=true", "-ratinginterval", "0", "-srand", str(rng.getrandbits(30))]
            cmd += ["-resign", "movecount=3", "score=600", "-draw", "movenumber=34", "movecount=8", "score=20"]
            d = "w%d" % k
            os.makedirs(d, exist_ok=True)
            r = subprocess.run([x.replace("./", "../") if x.startswith("./") else x.replace("cmd=./", "cmd=../")
                                .replace("file=book", "file=../book") for x in cmd],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=d)
            p = re.findall(r"Ptnml\(0-2\): \[(\d+), (\d+), (\d+), (\d+), (\d+)\]", r.stdout)
            bad = len(re.findall(r"loses on time|disconnect|stall|illegal", r.stdout))
            with lock:
                if not p:
                    print("no result", r.stdout[-1500:], flush=True)
                    continue
                with open(out, "a") as f:
                    f.write("%d %d %s %d\n" % (a, b, " ".join(p[-1]), bad))


def play(engine, book, seed, minutes, out, count):
    lines = open(book).readlines()
    end = time.time() + 60 * minutes
    lock = threading.Lock()
    ts = [threading.Thread(target=worker, args=(k, engine, lines, seed, end, out, count, lock)) for k in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    report(count, [out])


def normalized(p):
    n = sum(p)
    s = [0, 0.25, 0.5, 0.75, 1]
    m = sum(x * y for x, y in zip(p, s)) / n
    var = sum(x * (y - m) ** 2 for x, y in zip(p, s)) / n
    c = 800 / math.log(10) / math.sqrt(2)
    return c * (m - 0.5) / math.sqrt(var), c / math.sqrt(n), 400 / math.log(10) * 4 * (m - 0.5)


def report(count, files):
    rows = [list(map(int, x.split())) for f in files for x in open(f) if x.strip()]
    tot = [sum(r[i] for r in rows) for i in range(2, 7)]
    print("matches", len(rows), "pairs", sum(tot), "games", 2 * sum(tot), "problems", sum(r[7] for r in rows))
    for i in range(count):
        p = [0] * 5
        for r in rows:
            q = r[2:7] if r[0] >> i & 1 else r[6:1:-1]
            p = [x + y for x, y in zip(p, q)]
        e, se, elo = normalized(p)
        print("switch %2d %s  %+6.2f +- %.2f nElo (95%%)  %+5.2f Elo" % (i, p, e, 1.96 * se, elo))


if sys.argv[1] == "play":
    play(sys.argv[2], sys.argv[3], int(sys.argv[4]), float(sys.argv[5]), sys.argv[6], int(sys.argv[7]))
else:
    report(int(sys.argv[2]), sys.argv[3:])
