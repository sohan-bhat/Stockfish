#ifndef INST_H_INCLUDED
#define INST_H_INCLUDED

// Measurement code for one search thread. It never changes the search itself.
//
// Every "set" below is a complete correction history that learns from the same
// unchanged search with its own rule. At the end of a node the evaluation that
// each set gave at the start of the node is compared with the search result.

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

#include <unistd.h>

#include "bitboard.h"
#include "history.h"
#include "misc.h"
#include "position.h"
#include "search.h"
#include "types.h"

namespace Stockfish::Inst {

using Search::Stack;
using Search::Worker;
constexpr int NSH = Search::INST_NSH;

struct Cfg {
    const char* name     = "";
    bool        fresh    = false;  // learn from the error that is left at the end of the node
    int         rep      = 0;      // 1 all, 2 error at most 100, 3 a quarter, 4 depth 6 and more
    bool        ttcut    = false;  // learn at transposition table cutoffs
    int         pawnKey  = 0;      // 1 pawns with kings
    int         minorKey = 0;      // 1 pawns with kings, 2 threatened pieces
    bool        wings    = false;  // split the pawn entry by the wings of the kings too
    int         extra    = 0;      // 1 threatened pieces, 2 pawns with kings
    int         scale    = 1024;
    int         kdN      = 0;  // number of position differences that replace the move pairs
    int         kdOff[4] = {};
    int         kdW[4]   = {};
    int         kdB[4]   = {};
    int         kdLog    = 17;
};

inline std::array<Cfg, NSH> make_cfg() {
    std::array<Cfg, NSH> c{};
    int                  i   = 0;
    auto                 add = [&](const char* n) -> Cfg& {
        if (i >= NSH)
            std::abort();
        c[i].name = n;
        return c[i++];
    };
    const auto kd = [](Cfg& g, std::vector<std::array<int, 3>> v, int log) {
        for (auto& a : v)
        {
            g.kdOff[g.kdN] = a[0];
            g.kdW[g.kdN]   = a[1];
            g.kdB[g.kdN]   = a[2];
            ++g.kdN;
        }
        g.kdLog = log;
    };
    const std::vector<std::array<int, 3>> d246 = {{2, 8335, 124}, {4, 8337, 70}, {6, 6237, 32}};
    add("base");
    add("fresh").fresh     = true;
    add("rep_clip").rep    = 2;
    add("rep_quarter").rep = 3;
    add("rep_deep").rep    = 4;
    add("ttcut").ttcut     = true;
    kd(add("kd246_15"), d246, 15);
    kd(add("kd246_17"), d246, 17);
    kd(add("kd246_17_w150"), {{2, 12500, 124}, {4, 12500, 70}, {6, 9350, 32}}, 17);
    kd(add("kd124_17"), {{1, 6237, 64}, {2, 8335, 124}, {4, 8337, 70}}, 17);
    kd(add("kd1246_17"), {{1, 6237, 64}, {2, 8335, 124}, {4, 8337, 70}, {6, 6237, 32}}, 17);
    kd(add("kd24_17"), {{2, 11000, 124}, {4, 11000, 100}}, 17);
    Cfg& a     = add("x_pawnkings");
    a.extra    = 2;
    a.scale    = 920;
    add("pk_for_pawn").pawnKey   = 1;
    add("pk_for_minor").minorKey = 1;
    add("pawn_wings").wings      = true;
    Cfg& b     = add("x_threats");
    b.extra    = 1;
    b.scale    = 920;
    add("thr_for_minor").minorKey = 2;
    Cfg& d     = add("fresh_kd246");
    d.fresh    = true;
    kd(d, d246, 17);
    Cfg& e     = add("fresh_kd246_pk");
    e.fresh    = true;
    e.minorKey = 1;
    kd(e, d246, 17);
    if (i != NSH)
        std::abort();
    return c;
}

inline const std::array<Cfg, NSH> cfg = make_cfg();

struct Bundle {
    i16 pawn[8], minor, np[2], extra;
};

struct Set {
    std::vector<Bundle> uni;
    std::vector<i16>    cont, kd;
};

inline std::vector<Set> sets;

// Tables of single features. They learn with the bonus of the base.
constexpr int NF    = 18;
constexpr int FBASE = 7;
inline std::vector<i16> ft[NF];

struct Keys {
    Key  pawn, minor, np[2], pk, thr, diff[7], f[NF];
    int  q, wing;
    int  ci[3], mt;
    bool ok;
};

inline u64 mix(u64 k) {
    k ^= k >> 33;
    k *= 0xff51afd7ed558ccdULL;
    k ^= k >> 33;
    k *= 0xc4ceb9fe1a85ec53ULL;
    k ^= k >> 33;
    return k;
}

inline Keys make_keys(const Worker& w, const Position& pos, const Stack* ss) {
    Keys         x{};
    const Color  us  = pos.side_to_move();
    const Move   m   = (ss - 1)->currentMove;
    const auto   stm = [&](u64 k) { return Key((mix(k) & ~u64(1)) ^ u64(us)); };
    const Square wk = pos.square<KING>(WHITE), bk = pos.square<KING>(BLACK);

    x.pawn      = pos.pawn_key();
    x.minor     = pos.minor_piece_key();
    x.np[WHITE] = pos.non_pawn_key(WHITE);
    x.np[BLACK] = pos.non_pawn_key(BLACK);
    x.pk        = stm(u64(pos.pawn_key()) ^ mix(u64(wk) * 64 + u64(bk) + 1));
    x.thr       = stm(u64(pos.threats_by(ALL_PIECES) & pos.pieces(us)));
    for (int n = 1; n <= 6; ++n)
        x.diff[n] = Key(mix(u64(pos.diff_key(n))));
    x.q    = bool(pos.pieces(QUEEN));
    x.wing = (int(wk) & 7) / 4 * 2 + (int(bk) & 7) / 4 * 4;
    x.ok   = m.is_ok();

    const Square ok = us == WHITE ? wk : bk;
    const u64    r = u64(pos.pieces(ROOK)), q = u64(pos.pieces(QUEEN));
    const int    r50 = pos.rule50_count();
    int          i   = FBASE;
    x.f[i++]         = x.pk;
    x.f[i++]         = x.thr;
    x.f[i++]         = x.diff[1];
    x.f[i++]         = x.diff[2];
    x.f[i++]         = x.diff[3];
    x.f[i++]         = x.diff[4];
    x.f[i++]         = x.diff[6];
    x.f[i++]         = stm(u64(pos.material_key()));
    x.f[i++]         = stm(mix(r + 1) ^ mix(q + 2) ^ mix(u64(wk) * 64 + u64(bk) + 3));
    x.f[i++]         = stm(u64(pos.pawn_key()) ^ mix(u64(ok) + 1));
    x.f[i++] = stm(u64(pos.pawn_key()) ^ mix(r50 < 10 ? 1 : r50 < 24 ? 2 : r50 < 50 ? 3 : 4));

    if (x.ok)
    {
        const auto* first = &w.continuationCorrectionHistory[NO_PIECE][0];
        x.ci[0]           = int((ss - 2)->continuationCorrectionHistory - first);
        x.ci[1]           = int((ss - 4)->continuationCorrectionHistory - first);
        x.ci[2]           = int((ss - 6)->continuationCorrectionHistory - first);
        x.mt              = int(pos.piece_on(m.to_sq())) * 64 + int(m.to_sq());
    }
    return x;
}

constexpr usize UNI = usize(1) << 17;

inline Bundle& uni(int k, Key key) { return sets[k].uni[usize(key & (UNI - 1))]; }

inline i16& ct(int k, const Keys& x, int i) {
    return sets[k].cont[usize(x.ci[i]) * 1024 + usize(x.mt)];
}

inline i16& kde(int k, const Keys& x, int i) {
    return sets[k].kd[usize(x.diff[cfg[k].kdOff[i]] & ((u64(1) << cfg[k].kdLog) - 1))];
}

struct Slot {
    i16* e[5];
};

inline Slot slots(int k, const Keys& x) {
    const Cfg& c = cfg[k];
    Slot       t{};
    t.e[0] = &uni(k, c.pawnKey ? x.pk : x.pawn).pawn[x.q + (c.wings ? x.wing : 0)];
    t.e[1] = &uni(k, c.minorKey == 1 ? x.pk : c.minorKey == 2 ? x.thr : x.minor).minor;
    t.e[2] = &uni(k, x.np[WHITE]).np[WHITE];
    t.e[3] = &uni(k, x.np[BLACK]).np[BLACK];
    if (c.extra)
        t.e[4] = &uni(k, c.extra == 1 ? x.thr : x.pk).extra;
    return t;
}

inline int value(int k, const Keys& x) {
    const Cfg& c = cfg[k];
    const Slot t = slots(k, x);
    i64        v = 14120 * *t.e[0] + 9650 * *t.e[1] + 12401 * (*t.e[2] + *t.e[3]);
    if (c.kdN)
        for (int i = 0; i < c.kdN; ++i)
            v += c.kdW[i] * kde(k, x, i);
    else
        v += x.ok ? 8335 * ct(k, x, 0) + 8337 * ct(k, x, 1) + 6237 * ct(k, x, 2) : 76511;
    if (c.extra)
        v = v * c.scale / 1024 + 10000 * *t.e[4];
    return int(v);
}

inline void upd(i16& e, int bonus) {
    const int b = std::clamp(bonus, -CORRECTION_HISTORY_LIMIT, CORRECTION_HISTORY_LIMIT);
    const int v = e;
    e           = i16(v + b - v * std::abs(b) / CORRECTION_HISTORY_LIMIT);
}

inline void update(int k, const Keys& x, int bonus) {
    const Cfg& c = cfg[k];
    const Slot t = slots(k, x);
    upd(*t.e[0], bonus);
    upd(*t.e[1], bonus * 144 / 128);
    upd(*t.e[2], bonus * 179 / 128);
    upd(*t.e[3], bonus * 179 / 128);
    if (c.extra)
        upd(*t.e[4], bonus * 144 / 128);
    if (c.kdN)
        for (int i = 0; i < c.kdN; ++i)
            upd(kde(k, x, i), bonus * c.kdB[i] / 128);
    else if (x.ok)
    {
        upd(ct(k, x, 0), bonus * 124 / 128);
        upd(ct(k, x, 1), bonus * 70 / 128);
        upd(ct(k, x, 2), bonus * 32 / 128);
    }
    if (k == 0)
        for (int i = FBASE; i < NF; ++i)
            upd(ft[i][usize(x.f[i] & (UNI - 1))], bonus);
}

inline int corrected(int k, const Keys& x, int raw) {
    return std::clamp(raw + value(k, x) / 131072, int(VALUE_TB_LOSS_IN_MAX_PLY) + 1,
                      int(VALUE_TB_WIN_IN_MAX_PLY) - 1);
}

inline int bucket(int d) { return d <= 2 ? 0 : d <= 5 ? 1 : d <= 9 ? 2 : 3; }

// Error statistics, [set][best move is a capture][depth bucket]
struct Acc {
    double e, w;
    u64    c;
    double lo, hi;
};
inline Acc acc[NSH][2][4];
inline u64 accN[2][4];

// Counters
inline u64    nodesS[4], nodesQ, mismatch, games;
inline u64    repS[4][7], repQ[2], repX;
inline double repE[4];
inline u64    fh[2][4], fh1[2][4], fhIdx[2][4];
inline u64    mv[8][8][4][2];
inline u64    qs[12];
inline u64    flb[2][3][4], evd[2][4], ttc[4][2];
inline u64    flip[2][4][2];
inline double flipW[2][4][2];
inline u64    capBest[4][3];
inline double capErr[4][3];
struct Grav {
    double n, c, m, cm, bc, bm, b, opp;
};
inline Grav gr[5];
inline u64  chH[5][32];
struct Quiet {
    double n, mn, pw, bo, cs, agreeP, agreeC, big;
};
inline Quiet qu;

inline std::string file_name(const char* kind) {
    const char* d = std::getenv("INST_DIR");
    return std::string(d ? d : "/tmp") + "/" + kind + "_" + std::to_string(getpid()) + ".txt";
}

inline FILE* out() {
    static FILE* f = std::fopen(file_name("inst").c_str(), "w");
    return f;
}

// Totals since the start of the process, written again after every game
inline void totals() {
    if (!nodesS[0])
        return;
    static const std::string path = file_name("cnt");
    FILE*                    f    = std::fopen(path.c_str(), "w");
    if (!f)
        return;
    const auto row = [&](const char* name, const auto* v, int n) {
        std::fprintf(f, "C %s", name);
        for (int i = 0; i < n; ++i)
            std::fprintf(f, " %.8g", double(v[i]));
        std::fprintf(f, "\n");
    };
    row("nodesS", nodesS, 4);
    row("nodesQ", &nodesQ, 1);
    row("mismatch", &mismatch, 1);
    row("repS", &repS[0][0], 28);
    row("repQ", repQ, 2);
    row("repX", &repX, 1);
    row("repE", repE, 4);
    row("fh", &fh[0][0], 8);
    row("fh1", &fh1[0][0], 8);
    row("fhIdx", &fhIdx[0][0], 8);
    row("mv", &mv[0][0][0][0], 8 * 8 * 4 * 2);
    row("qs", qs, 12);
    row("flb", &flb[0][0][0], 24);
    row("evd", &evd[0][0], 8);
    row("flip", &flip[0][0][0], 16);
    row("flipW", &flipW[0][0][0], 16);
    row("capBest", &capBest[0][0], 12);
    row("capErr", &capErr[0][0], 12);
    for (auto& g : gr)
        row("grav", &g.n, 8);
    for (auto& h : chH)
        row("chH", h, 32);
    row("quiet", &qu.n, 8);
    row("ttc", &ttc[0][0], 8);
    std::fclose(f);
}

inline void flush_block();

struct AtExit {
    ~AtExit() {
        flush_block();
        totals();
    }
};
inline AtExit atExit;

inline void flush_block() {
    u64 n = 0;
    for (auto& a : accN)
        for (u64 v : a)
            n += v;
    if (!n || !out())
        return;
    ++games;
    for (int s = 0; s < 2; ++s)
        for (int b = 0; b < 4; ++b)
        {
            std::fprintf(out(), "N %llu %d %d %llu\n", (unsigned long long) games, s, b,
                         (unsigned long long) accN[s][b]);
            for (int k = 0; k < NSH; ++k)
                std::fprintf(out(), "E %llu %d %d %s %.1f %.4f %llu %.4f %.4f\n",
                             (unsigned long long) games, s, b, cfg[k].name, acc[k][s][b].e,
                             acc[k][s][b].w, (unsigned long long) acc[k][s][b].c, acc[k][s][b].lo,
                             acc[k][s][b].hi);
        }
    std::fflush(out());
    for (auto& a : acc)
        for (auto& b : a)
            for (auto& c : b)
                c = Acc{};
    for (auto& a : accN)
        for (u64& v : a)
            v = 0;
}

inline void clear() {
    flush_block();
    totals();
    sets.resize(NSH);
    for (int k = 0; k < NSH; ++k)
    {
        Bundle b;
        for (i16& v : b.pawn)
            v = -5;
        b.minor = b.np[0] = b.np[1] = -5;
        b.extra                     = 0;
        sets[k].uni.assign(UNI, b);
        sets[k].cont.assign(cfg[k].kdN ? 1 : usize(1024) * 1024, i16(5));
        sets[k].kd.assign(cfg[k].kdN ? usize(1) << cfg[k].kdLog : 1, i16(0));
    }
    for (int i = FBASE; i < NF; ++i)
        ft[i].assign(UNI, i16(0));
}

// The corrected evaluations of all sets at the start of a node
inline void enter(const Worker& w, const Position& pos, Stack* ss, int raw, int eval) {
    const Keys x = make_keys(w, pos, ss);
    ss->instRaw  = raw;
    ss->instCplx =
      std::abs(eval) < VALUE_TB_WIN_IN_MAX_PLY ? std::abs(eval - int(ss->staticEval)) : 0;
    for (int k = 0; k < NSH; ++k)
        ss->instEval[k] = corrected(k, x, raw);
    mismatch += ss->instEval[0] != int(ss->staticEval);

    const Slot t   = slots(0, x);
    i16*       f   = ss->instF;
    for (int i = 0; i < 4; ++i)
        f[i] = *t.e[i];
    for (int i = 0; i < 3; ++i)
        f[4 + i] = x.ok ? ct(0, x, i) : i16(0);
    for (int i = FBASE; i < NF; ++i)
        f[i] = ft[i][usize(x.f[i] & (UNI - 1))];
}

inline void repetition(const Worker& w, const Position& pos, Stack* ss, int depth, int raw) {
    const Keys x = make_keys(w, pos, ss);
    const int  e = corrected(0, x, raw);
    const int  b = bucket(depth);
    ++repS[b][e < -300 ? 1 : e < -100 ? 2 : e < -30 ? 3 : e < 0 ? 4 : e < 30 ? 5 : 6];
    repE[b] += std::max(-e, 0);
    for (int k = 0; k < NSH; ++k)
        if (const int r = cfg[k].rep)
        {
            int v = corrected(k, x, raw);
            if (v >= 0 || (r == 4 && depth < 6))
                continue;
            if (r == 2)
                v = std::max(v, -100);
            const int bonus = 1057 * std::min(-v * depth * 12 / 128, 256) / 1024;
            update(k, x, r == 3 ? bonus / 4 : bonus);
        }
}

// A value of the transposition table ends the node
inline void
ttcut(const Worker& w, const Position& pos, const Stack* ss, int v, bool lower, int depth) {
    if (std::abs(v) >= VALUE_TB_WIN_IN_MAX_PLY)
        return;
    const Keys x = make_keys(w, pos, ss);
    for (int k = 0; k < NSH; ++k)
        if (cfg[k].ttcut)
        {
            const int e = ss->instEval[k];
            ++ttc[bucket(depth)][(v > e) == lower];
            if ((v > e) != lower)
                continue;
            const int bonus = std::clamp((v - e) * depth * (lower ? 12 : 19) / 128,
                                         -CORRECTION_HISTORY_LIMIT / 4, CORRECTION_HISTORY_LIMIT / 4);
            update(k, x, bonus / 2);
        }
}

inline void multicut(const Worker& w, const Position& pos, const Stack* ss, int v) {
    const Keys x = make_keys(w, pos, ss);
    for (int k = 0; k < NSH; ++k)
    {
        const int e = cfg[k].fresh ? corrected(k, x, ss->instRaw) : ss->instEval[k];
        if (v > e)
            update(k, x, std::min((v - e) * 755 / 1024, 274));
    }
}

inline double sigmoid(int v) { return 1.0 / (1.0 + std::exp(-v / 200.0)); }

// Compare with the result of the node. The bound is 1 lower, 2 upper, 3 exact.
inline void compare(const Stack* ss, int v, int bound, bool cap, int beta, int depth) {
    if (std::abs(v) >= VALUE_TB_WIN_IN_MAX_PLY)
        return;
    const int    b  = bucket(depth);
    const double sv = sigmoid(v);
    ++accN[cap][b];
    for (int k = 0; k < NSH; ++k)
    {
        const int e = ss->instEval[k];
        Acc&      a = acc[k][cap][b];
        if (((bound & 1) && v > e) || ((bound & 2) && v < e))
        {
            a.e += std::min(std::abs(v - e), 1000);
            a.w += std::abs(sv - sigmoid(e));
        }
        a.c += (e >= beta) != (v >= beta);
        // The same correction a fifth smaller and a quarter larger
        const int lo = ss->instRaw + (e - ss->instRaw) * 4 / 5;
        const int hi = ss->instRaw + (e - ss->instRaw) * 5 / 4;
        if (((bound & 1) && v > lo) || ((bound & 2) && v < lo))
            a.lo += std::abs(sv - sigmoid(lo));
        if (((bound & 1) && v > hi) || ((bound & 2) && v < hi))
            a.hi += std::abs(sv - sigmoid(hi));
    }

    static u64 tick = 0;
    if (++tick % 1009 == 0 && std::abs(v) < 2000 && std::abs(ss->instRaw) < 2000)
    {
        static FILE* f = std::fopen(file_name("smp").c_str(), "wb");
        if (f)
        {
            i16 r[8 + NF] = {i16(ss->instRaw), i16(v), i16(std::clamp(beta, -32000, 32000)),
                             i16(bound), i16(depth), i16(cap), i16(ss->instCplx), i16(games)};
            std::copy(ss->instF, ss->instF + NF, r + 8);
            std::fwrite(r, sizeof(r), 1, f);
        }
    }
}

inline void
learn(const Worker& w, const Position& pos, const Stack* ss, Move best, int v, int depth) {
    const Keys x      = make_keys(w, pos, ss);
    const bool cap    = best && pos.capture(best);
    const bool losing = cap && !pos.see_ge(best, 0);
    const int  b      = bucket(depth);

    const int stale = ss->instEval[0];
    if ((v > stale) == bool(best))
    {
        const int now  = corrected(0, x, ss->instRaw);
        const int kind = !cap ? 0 : losing ? 1 : 2;
        ++capBest[b][kind];
        capErr[b][kind] += std::abs(v - stale);
        if (!cap)
        {
            const bool gone = (v > now) != bool(best);
            ++flip[bool(best)][b][gone];
            flipW[bool(best)][b][0] += std::abs(v - stale);
            flipW[bool(best)][b][1] += std::abs(v - now);
        }
    }

    if (cap)
        return;
    for (int k = 0; k < NSH; ++k)
    {
        const int e = cfg[k].fresh ? corrected(k, x, ss->instRaw) : ss->instEval[k];
        if ((v > e) != bool(best))
            continue;
        const int bonus = std::clamp((v - e) * depth * (best ? 12 : 19) / 128,
                                     -CORRECTION_HISTORY_LIMIT / 4, CORRECTION_HISTORY_LIMIT / 4);
        update(k, x, 1057 * bonus / 1024);
    }
}

}  // namespace Stockfish::Inst

#endif
