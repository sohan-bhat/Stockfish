import collections
import glob
import math
import sys

folder = sys.argv[1]
err = collections.defaultdict(lambda: collections.defaultdict(float))
names, blocks = [], set()
for f in sorted(glob.glob(folder + "/inst_*.txt")):
    for line in open(f):
        p = line.split()
        if p[0] == "E":
            block = (f, p[1])
            blocks.add(block)
            if p[4] not in names:
                names.append(p[4])
            for i, m in enumerate(("e", "w", "c", "lo", "hi")):
                err[(p[4], m, p[2], p[3])][block] += float(p[5 + i])
        elif p[0] == "N":
            err[("N", "n", p[2], p[3])][(f, p[1])] += float(p[4])
blocks = sorted(blocks)
print("blocks", len(blocks))


def total(name, m, sets, buckets, block):
    return sum(err[(name, m, s, b)].get(block, 0.0) for s in sets for b in buckets)


def table(title, sets, buckets):
    n = sum(total("N", "n", sets, buckets, b) for b in blocks)
    print("\n== %s, nodes %.4g" % (title, n))
    print("%-18s %9s | change in %% of the base error, one standard error" % ("set", "mean err"))
    kinds = ("e", "w", "c", "lo", "hi")
    base = {m: [total("base", "w" if m in ("lo", "hi") else m, sets, buckets, b) for b in blocks] for m in kinds}
    for k in names:
        cols = []
        for m in kinds:
            x = [total(k, m, sets, buckets, b) for b in blocks]
            sb, sx = sum(base[m]), sum(x)
            if sb == 0:
                cols.append("   nan")
                continue
            r = sx / sb
            g = len(blocks)
            var = sum((a - r * c) ** 2 for a, c in zip(x, base[m])) * g / max(g - 1, 1)
            cols.append("%s %+7.3f +- %.3f" % ({"e": "units", "w": "score", "c": "side", "lo": "score at 0.80", "hi": "score at 1.25"}[m], 100 * (r - 1), 100 * math.sqrt(var) / sb))
            if m == "e":
                mean = sx / max(n, 1)
        print("%-18s %9.3f | %s" % (k, mean, " | ".join(cols)))


A = ["0", "1", "2", "3"]
table("quiet or no best move, all depths", ["0"], A)
table("quiet or no best move, depth 1 to 2", ["0"], ["0"])
table("quiet or no best move, depth 3 to 5", ["0"], ["1"])
table("quiet or no best move, depth 6 to 9", ["0"], ["2"])
table("quiet or no best move, depth 10 and more", ["0"], ["3"])
table("best move is a capture, all depths", ["1"], A)
table("all nodes", ["0", "1"], A)

cnt = collections.defaultdict(list)
shadow, hist = {}, {}
for f in sorted(glob.glob(folder + "/cnt_*.txt")):
    seen = collections.Counter()
    for line in open(f):
        p = line.split()
        if p[0] == "S":
            x = [float(y) for y in p[2:]]
            old = shadow.setdefault(p[1], [0.0] * len(x))
            shadow[p[1]] = [a + b for a, b in zip(old, x)]
            continue
        if p[0] == "H":
            hist[(f, p[1], int(p[2]))] = [int(y) for y in p[3:]]
            continue
        key = (p[1], seen[p[1]])
        seen[p[1]] += 1
        v = [float(x) for x in p[2:]]
        cnt[key] = [a + b for a, b in zip(cnt[key], v)] if cnt[key] else v


def c(name, i=0):
    return cnt[(name, i)]


print("\n== counters")
S, Q = c("nodesS"), c("nodesQ")[0]
print("search nodes by depth bucket", ["%.4g" % x for x in S], "qsearch nodes %.4g" % Q, "mismatch", c("mismatch"))
r = c("repS")
for b in range(4):
    row = r[7 * b: 7 * b + 7]
    print("repetition depth bucket", b, "hits %.4g" % sum(row), "per 1000 nodes %.3f" % (1000 * sum(row) / max(S[b], 1)), "in check, eval <-300,<-100,<-30,<0,<30,more:", ["%.3g" % x for x in row], "mean size below zero %.1f" % (c("repE")[b] / max(sum(row[1:5]), 1)))
print("repetition in qsearch, not in check and in check", c("repQ"), "per 1000 %.3f" % (1000 * sum(c("repQ")) / max(Q, 1)), "in singular search", c("repX"))
fh, fh1, ix = c("fh"), c("fh1"), c("fhIdx")
for q, n in ((0, "capture"), (1, "quiet")):
    for b in range(4):
        i = 4 * q + b
        print("fail high by a", n, "depth bucket", b, "count %.4g" % fh[i], "first move %.4f" % (fh1[i] / max(fh[i], 1)), "mean index %.3f" % (ix[i] / max(fh[i], 1)))
print("fail high on the first move, all: %.5f" % (sum(fh1) / max(sum(fh), 1)))
mv = c("mv")
cats = ["capture before quiets, tt move quiet", "capture before quiets, other tt move", "quiet, tt move quiet", "quiet, other tt move", "capture that failed ProbCut below beta", "capture that failed ProbCut above beta", "capture not tried by ProbCut", "capture after quiets"]
for k, name in enumerate(cats):
    for b in range(4):
        out = []
        for i in range(1, 8):
            o = ((k * 8 + i) * 4 + b) * 2
            out.append("%d:%.3g/%.4f" % (i, mv[o], mv[o + 1] / max(mv[o], 1)))
        print("tried and share that failed high,", name, "depth bucket", b, " ".join(out))
q = c("qs")
print("qsearch move loop not in check %.4g" % q[0], "quiet tt move %.4g" % q[1], "lower bound %.4g" % q[2], "from depth>qs %.4g" % q[3], "PV %.4g" % q[4], "mean gap %.1f" % (q[5] / max(q[2], 1)), "gap<30 %.4g" % q[6], "gap<100 %.4g" % q[7], "depth>=1 %.4g" % q[8], "depth>=3 %.4g" % q[9])
print("fail low bonus [zero or not][all, cut, pv][depth bucket]", ["%.4g" % x for x in c("flb")])
print("eval difference update [tt miss or hit][depth bucket]", ["%.4g" % x for x in c("evd")])
f, w = c("flip"), c("flipW")
for t, n in ((0, "upper bound"), (1, "lower bound")):
    for b in range(4):
        o = (t * 4 + b) * 2
        tot = f[o] + f[o + 1]
        print("correction update,", n, "depth bucket", b, "count %.4g" % tot, "fresh error gone or reversed %.4f" % (f[o + 1] / max(tot, 1)), "mean stale error %.1f fresh %.1f" % (w[o] / max(tot, 1), w[o + 1] / max(tot, 1)))
cb, ce = c("capBest"), c("capErr")
for b in range(4):
    print("correction candidates depth bucket", b, "quiet or none, losing capture, other capture:", ["%.4g (%.1f)" % (cb[3 * b + i], ce[3 * b + i] / max(cb[3 * b + i], 1)) for i in range(3)])
for i, n in enumerate((1, 2, 3, 4, 6)):
    g = c("grav", i)
    print("continuation history ply", n, "updates %.4g" % g[0], "mean size %.0f" % (g[1] / g[0]), "mean of the five %.0f" % (g[2] / g[0]), "distance %.0f" % (g[3] / g[0]), "bonus %.0f" % (g[6] / g[0]), "decay by own value %.4f" % (g[4] / g[6] / 30000), "by the mean %.4f" % (g[5] / g[6] / 30000), "opposite signs %.3f" % (g[7] / g[0]))
    h = c("chH", i)
    t = sum(h)
    print("   sizes in thousands", " ".join("%.3f" % (x / t) for x in h))
print("table cutoffs [depth bucket][no error, error]", ["%.4g" % x for x in c("ttc")])
g = c("quiet")
print("quiet updates %.4g" % g[0], "main %.0f pawn %.0f bonus %.0f continuation sum %.0f" % tuple(g[i] / g[0] for i in (1, 2, 3, 4)), "same sign main and pawn %.3f, main and continuation %.3f, bonus above zero %.3f" % (g[5] / g[0], g[6] / g[0], g[7] / g[0]))

print("\n== shadows of the continuation histories, mismatch with the base", c("chMis"))
for k, v in shadow.items():
    n = max(v[0], 1)
    print("%-12s updates %.4g" % (k, v[0]), "rms of the sum %.0f" % math.sqrt(v[1] / n), "of ply 1 and 2 %.0f" % math.sqrt(v[2] / n), "of ply 1 %.0f" % math.sqrt(v[3] / n), "ply 1 at the limit %.4f" % (v[4] / n), "mean of ply 1 %.0f" % (v[5] / n))


def auc(bad, good):
    b, a = 0, 0.0
    for x, y in zip(bad, good):
        a += y * (b + 0.5 * x)
        b += x
    return a / max(b * sum(good), 1)


files = sorted({k[0] for k in hist})
for order, name in enumerate(("first quiet", "second to fourth quiet", "later quiet")):
    for b in range(1, 4):
        g = (order * 4 + b) * 2
        ref = [auc(hist[(f, "base", g)], hist[(f, "base", g + 1)]) for f in files]
        out = []
        for k in shadow:
            x = [auc(hist[(f, k, g)], hist[(f, k, g + 1)]) - r for f, r in zip(files, ref)]
            m = sum(x) / len(x)
            sd = math.sqrt(sum((y - m) ** 2 for y in x) / max(len(x) - 1, 1) / len(x))
            out.append("%s %+.2f(%.2f)" % (k, 100 * m, 100 * sd))
        n = sum(sum(hist[(f, "base", g + i)]) for f in files for i in (0, 1))
        h = sum(sum(hist[(f, "base", g + 1)]) for f in files)
        print(name, "depth bucket", b, "moves %.3g" % n, "good %.4f" % (h / max(n, 1)), "area for the base %.4f" % (sum(ref) / len(ref)), "| change x100:", " ".join(out))
