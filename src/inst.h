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
    const char* name       = "";
    int         fresh      = 0;  // 1 needs the fresh error to agree, 2 learns from the fresh error
    int         cap        = 0;  // 1 learns from losing captures too, 2 from all captures
    bool        rep        = false;
    int         r50        = 0;  // 1 sixteen buckets for all keys, 2 four buckets for pawns
    bool        sign       = false;
    bool        flags      = false;
    bool        complexity = false;
    bool        oldCont    = false;
    int         split      = 0;  // 1 none, 2 minor by queens, 3 non-pawn by enemy queen, 4 pawn by rooks
    int         extra      = 0;  // 1 threats, 2 and 3 key difference, 4 pawns with kings
    int         scale      = 1024;
    int         lr         = 1024;
    int         logSize    = 17;
    bool        none       = false;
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
    add("base");
    add("gate_fresh").fresh       = 1;
    add("fresh").fresh            = 2;
    add("cap_losing").cap         = 1;
    add("cap_all").cap            = 2;
    add("rep").rep                = true;
    add("r50_16").r50             = 1;
    add("r50_pawn4").r50          = 2;
    add("sign").sign              = true;
    add("cont_flags").flags       = true;
    add("complexity").complexity  = true;
    add("no_cont6").oldCont       = true;
    add("no_queen_split").split   = 1;
    add("size19").logSize         = 19;
    add("split_minor_q").split    = 2;
    add("split_np_enemy_q").split = 3;
    add("split_pawn_rook").split  = 4;
    for (int e = 1; e <= 4; ++e)
    {
        constexpr const char* N[] = {"", "x_threats", "x_diff2", "x_diff4", "x_pawnkings"};
        Cfg&                  g   = add(N[e]);
        g.extra                   = e;
        g.scale                   = 920;
    }
    add("lr_080").lr = 819;
    add("lr_125").lr = 1280;
    add("none").none = true;
    if (i != NSH)
        std::abort();
    return c;
}

inline const std::array<Cfg, NSH> cfg = make_cfg();

struct Bundle {
    i16 pawn[4], minor[2], np[2][2], extra;
};

struct Set {
    std::vector<Bundle> uni;
    std::vector<i16>    cont;
};

inline std::vector<Set> sets;

struct Keys {
    Key  pawn, minor, np[2], extra[5];
    int  q, oq[2], rk, b50, c50;
    int  ci[3], mt, fl;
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
    Keys        x{};
    const Color us  = pos.side_to_move();
    const Move  m   = (ss - 1)->currentMove;
    const int   r   = pos.rule50_count();
    const auto  stm = [&](u64 k) { return Key((mix(k) & ~u64(1)) ^ u64(us)); };

    x.pawn      = pos.pawn_key();
    x.minor     = pos.minor_piece_key();
    x.np[WHITE] = pos.non_pawn_key(WHITE);
    x.np[BLACK] = pos.non_pawn_key(BLACK);
    x.extra[1]  = stm(u64(pos.threats_by(ALL_PIECES) & pos.pieces(us)));
    x.extra[2]  = stm(u64(pos.diff_key(2)));
    x.extra[3]  = stm(u64(pos.diff_key(4)));
    x.extra[4] =
      stm(u64(pos.pawn_key()) ^ mix(u64(pos.square<KING>(WHITE)) * 64 + u64(pos.square<KING>(BLACK)) + 1));
    x.q         = bool(pos.pieces(QUEEN));
    x.oq[WHITE] = bool(pos.pieces(BLACK, QUEEN));
    x.oq[BLACK] = bool(pos.pieces(WHITE, QUEEN));
    x.rk        = bool(pos.pieces(ROOK));
    x.b50       = std::clamp((r - 8) / 8, 0, 15);
    x.c50       = r < 10 ? 0 : r < 24 ? 1 : r < 50 ? 2 : 3;
    x.ok        = m.is_ok();
    if (x.ok)
    {
        const auto* first = &w.continuationCorrectionHistory[NO_PIECE][0];
        x.ci[0]           = int((ss - 2)->continuationCorrectionHistory - first);
        x.ci[1]           = int((ss - 4)->continuationCorrectionHistory - first);
        x.ci[2]           = int((ss - 6)->continuationCorrectionHistory - first);
        x.mt              = int(pos.piece_on(m.to_sq())) * 64 + int(m.to_sq());
        x.fl              = (ss - 1)->instFlags;
    }
    return x;
}

inline Bundle& uni(int k, Key key, int b) {
    const usize n = usize(1) << cfg[k].logSize;
    return sets[k].uni[usize(key & (n - 1)) + usize(b) * n];
}

inline i16& ct(int k, const Keys& x, int i) {
    const bool f = cfg[k].flags;
    return sets[k].cont[(usize(x.ci[i]) * 1024 + usize(x.mt)) * (f ? 4 : 1) + usize(f ? x.fl : 0)];
}

inline int sg(const Cfg& c, Key k) { return c.sign && (k >> 63) ? -1 : 1; }

struct Slot {
    i16* e[5];
    int  s[5];
    int  n;
};

inline Slot slots(int k, const Keys& x) {
    const Cfg& c  = cfg[k];
    const int  b  = c.r50 == 1 ? x.b50 : 0;
    const int  bp = c.r50 == 2 ? x.c50 : b;
    Slot       t{};
    t.e[0] = &uni(k, x.pawn, bp).pawn[c.split == 1 ? 0 : c.split == 4 ? x.q + 2 * x.rk : x.q];
    t.s[0] = sg(c, x.pawn);
    t.e[1] = &uni(k, x.minor, b).minor[c.split == 2 ? x.q : 0];
    t.s[1] = sg(c, x.minor);
    for (Color col : {WHITE, BLACK})
    {
        t.e[2 + col] = &uni(k, x.np[col], b).np[col][c.split == 3 ? x.oq[col] : 0];
        t.s[2 + col] = sg(c, x.np[col]);
    }
    t.n = 4;
    if (c.extra)
    {
        t.e[4] = &uni(k, x.extra[c.extra], 0).extra;
        t.s[4] = 1;
        t.n    = 5;
    }
    return t;
}

inline int value(int k, const Keys& x) {
    const Cfg& c = cfg[k];
    if (c.none)
        return 0;
    const Slot t = slots(k, x);
    i64 v = 14120 * (*t.e[0] * t.s[0]) + 9650 * (*t.e[1] * t.s[1])
          + 12401 * (*t.e[2] * t.s[2] + *t.e[3] * t.s[3]);
    if (c.oldCont)
    {
        v += x.ok ? 8336 * (ct(k, x, 0) + ct(k, x, 1)) : 54650;
        v = v * 1138 / 1024;
    }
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
    if (c.none)
        return;
    bonus        = bonus * c.lr / 1024;
    const Slot t = slots(k, x);
    upd(*t.e[0], bonus * t.s[0]);
    upd(*t.e[1], bonus * 144 / 128 * t.s[1]);
    upd(*t.e[2], bonus * 179 / 128 * t.s[2]);
    upd(*t.e[3], bonus * 179 / 128 * t.s[3]);
    if (c.extra)
        upd(*t.e[4], bonus * 144 / 128);
    if (x.ok)
    {
        upd(ct(k, x, 0), bonus * 124 / 128);
        upd(ct(k, x, 1), bonus * 70 / 128);
        if (!c.oldCont)
            upd(ct(k, x, 2), bonus * 32 / 128);
    }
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
inline u64    flb[2][3][4], evd[2][4];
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
                std::fprintf(out(), "E %llu %d %d %s %.1f %.4f %llu\n", (unsigned long long) games, s,
                             b, cfg[k].name, acc[k][s][b].e, acc[k][s][b].w,
                             (unsigned long long) acc[k][s][b].c);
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
        const Cfg&  c = cfg[k];
        const usize n = (usize(1) << c.logSize) * (c.r50 == 1 ? 16 : c.r50 == 2 ? 4 : 1);
        Bundle      b;
        for (i16& v : b.pawn)
            v = -5;
        for (i16& v : b.minor)
            v = -5;
        for (auto& a : b.np)
            for (i16& v : a)
                v = -5;
        b.extra = 0;
        sets[k].uni.assign(n, b);
        sets[k].cont.assign(usize(1024) * 1024 * (c.flags ? 4 : 1), i16(5));
    }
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
}

inline void repetition(const Worker& w, const Position& pos, Stack* ss, int depth, int raw) {
    const Keys x = make_keys(w, pos, ss);
    const int  e = corrected(0, x, raw);
    const int  b = bucket(depth);
    ++repS[b][e < -300 ? 1 : e < -100 ? 2 : e < -30 ? 3 : e < 0 ? 4 : e < 30 ? 5 : 6];
    repE[b] += std::max(-e, 0);
    for (int k = 0; k < NSH; ++k)
        if (cfg[k].rep)
        {
            const int v = corrected(k, x, raw);
            if (v < 0)
                update(k, x, 1057 * std::min(-v * depth * 12 / 128, 256) / 1024);
        }
}

inline void multicut(const Worker& w, const Position& pos, const Stack* ss, int v) {
    const Keys x = make_keys(w, pos, ss);
    for (int k = 0; k < NSH; ++k)
    {
        const int old = ss->instEval[k];
        const int now = cfg[k].fresh ? corrected(k, x, ss->instRaw) : old;
        const int e   = cfg[k].fresh == 2 ? now : old;
        if (v > e && v > now)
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

    for (int k = 0; k < NSH; ++k)
    {
        const Cfg& c = cfg[k];
        if (cap && !(c.cap == 2 || (c.cap == 1 && losing)))
            continue;
        const int old = ss->instEval[k];
        const int now = c.fresh ? corrected(k, x, ss->instRaw) : old;
        const int e   = c.fresh == 2 ? now : old;
        if ((v > e) != bool(best) || (v > now) != bool(best))
            continue;
        int bonus;
        if (c.complexity)
            bonus = std::clamp(int((v - e) * depth * (best ? 12 : 19) / 128
                                   * (1.0 + std::log2(ss->instCplx + 1.0) / 10.0) / 1.2),
                               -CORRECTION_HISTORY_LIMIT / 4, CORRECTION_HISTORY_LIMIT / 4);
        else
            bonus = std::clamp((v - e) * depth * (best ? 12 : 19) / 128,
                               -CORRECTION_HISTORY_LIMIT / 4, CORRECTION_HISTORY_LIMIT / 4);
        update(k, x, 1057 * bonus / 1024);
    }
}

}  // namespace Stockfish::Inst

#endif
