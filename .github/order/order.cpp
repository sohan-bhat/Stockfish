// Finds an order of the output pairs of the feature transformer that leaves as few blocks of four
// outputs as possible with a nonzero value, for samples written by the ActivationLog of this branch.
#include <algorithm>
#include <array>
#include <cmath>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <numeric>
#include <random>
#include <string>
#include <thread>
#include <vector>

using u64 = std::uint64_t;
constexpr int N = 512, B = 4, NB = N / B, Threads = 4;

struct Data {
    std::size_t      rows = 0, words = 0;
    std::vector<u64> bits;  // one column of rows for each neuron

    u64*       col(int n) { return &bits[n * words]; }
    const u64* col(int n) const { return &bits[n * words]; }
};

// Every record holds the outputs for both perspectives: two rows of the same neurons
Data load(const std::vector<std::string>& files, std::size_t maxRecords, unsigned seed) {
    std::vector<std::array<u64, 16>> rec;
    for (const auto& f : files)
    {
        std::ifstream in(f, std::ios::binary);
        std::array<u64, 16> r;
        while (in.read(reinterpret_cast<char*>(r.data()), sizeof(r)))
            rec.push_back(r);
    }
    std::mt19937_64 rng(seed);
    std::shuffle(rec.begin(), rec.end(), rng);
    if (rec.size() > maxRecords)
        rec.resize(maxRecords);
    rec.resize(rec.size() / 32 * 32);
    Data d;
    d.rows  = rec.size() * 2;
    d.words = d.rows / 64;
    d.bits.assign(N * d.words, 0);
    for (std::size_t i = 0; i < rec.size(); ++i)
        for (int w = 0; w < 16; ++w)
            for (u64 b = rec[i][w]; b; b &= b - 1)
            {
                const int         n = (w % 8) * 64 + __builtin_ctzll(b);
                const std::size_t r = 2 * i + w / 8;
                d.col(n)[r / 64] |= u64(1) << (r % 64);
            }
    return d;
}

template<typename F>
void parallel(F f) {
    std::vector<std::thread> t;
    for (int i = 0; i < Threads; ++i)
        t.emplace_back(f, i);
    for (auto& x : t)
        x.join();
}

using Order = std::vector<int>;

long block_count(const Data& d, const int* n) {
    const u64 *a = d.col(n[0]), *b = d.col(n[1]), *c = d.col(n[2]), *e = d.col(n[3]);
    long       s = 0;
    for (std::size_t w = 0; w < d.words; ++w)
        s += __builtin_popcountll(a[w] | b[w] | c[w] | e[w]);
    return s;
}

double per_eval(const Data& d, const Order& o) {
    long s = 0;
    for (int b = 0; b < NB; ++b)
        s += block_count(d, &o[b * B]);
    return double(s) / (d.rows / 2);
}

// w[i * N + j]: nonzero rows of the block of place i if the neuron of place j moves to place i
std::vector<long> costs(const Data& d, const Order& o) {
    std::vector<std::vector<long>> part(Threads, std::vector<long>(N * N, 0));
    constexpr std::size_t          Chunk = 32;
    parallel([&](int t) {
        auto&            w = part[t];
        std::vector<u64> rest(N * Chunk), col(N * Chunk);
        for (std::size_t s = t * Chunk; s < d.words; s += Threads * Chunk)
        {
            const std::size_t n = std::min(Chunk, d.words - s);
            for (int i = 0; i < N; ++i)
                for (std::size_t k = 0; k < n; ++k)
                    col[i * Chunk + k] = d.col(o[i])[s + k];
            for (int i = 0; i < N; ++i)
                for (std::size_t k = 0; k < n; ++k)
                {
                    u64 x = 0;
                    for (int j = i / B * B; j < i / B * B + B; ++j)
                        if (j != i)
                            x |= col[j * Chunk + k];
                    rest[i * Chunk + k] = x;
                }
            for (int i = 0; i < N; ++i)
                for (int j = 0; j < N; ++j)
                {
                    long c = 0;
                    for (std::size_t k = 0; k < n; ++k)
                        c += __builtin_popcountll(rest[i * Chunk + k] | col[j * Chunk + k]);
                    w[i * N + j] += c;
                }
        }
    });
    for (int t = 1; t < Threads; ++t)
        for (int i = 0; i < N * N; ++i)
            part[0][i] += part[t][i];
    return part[0];
}

// Swaps of two and then cycles of three neurons as long as they help
Order climb(const Data& d, Order o, const char* name) {
    int rounds = 0, cycles = 0;
    while (rounds < 400)
    {
        ++rounds;
        const auto w    = costs(d, o);
        auto       diff = [&](int i, int j) { return w[i * N + j] - w[i * N + i]; };
        struct Move {
            long gain;
            int  i, j, k;
        };
        std::vector<Move> moves;
        for (int i = 0; i < N; ++i)
            for (int j = i + 1; j < N; ++j)
                if (i / B != j / B)
                    if (const long g = -(diff(i, j) + diff(j, i)); g > 0)
                        moves.push_back({g, i, j, -1});
        if (moves.empty())
        {
            std::vector<std::vector<Move>> found(Threads);
            parallel([&](int t) {
                for (int i = t; i < N; i += Threads)
                    for (int j = 0; j < N; ++j)
                        if (j > i && j / B != i / B)
                        {
                            const long a = diff(i, j);
                            for (int k = i + 1; k < N; ++k)
                                if (k / B != i / B && k / B != j / B)
                                    if (const long g = -(a + diff(j, k) + diff(k, i)); g > 0)
                                        found[t].push_back({g, i, j, k});
                        }
            });
            for (auto& f : found)
                moves.insert(moves.end(), f.begin(), f.end());
            ++cycles;
        }
        if (moves.empty())
            break;
        std::sort(moves.begin(), moves.end(), [](const Move& a, const Move& b) { return a.gain > b.gain; });
        std::vector<bool> used(NB);
        for (const Move& m : moves)
        {
            if (used[m.i / B] || used[m.j / B] || (m.k >= 0 && used[m.k / B]))
                continue;
            used[m.i / B] = used[m.j / B] = true;
            if (m.k < 0)
                std::swap(o[m.i], o[m.j]);
            else
            {
                used[m.k / B] = true;
                const int x   = o[m.i];
                o[m.i]        = o[m.j];
                o[m.j]        = o[m.k];
                o[m.k]        = x;
            }
        }
    }
    std::printf("RESULT %s: %d rounds, %d of them with cycles of three\n", name, rounds, cycles);
    std::fflush(stdout);
    return o;
}

Order anneal(const Data& d, Order o, double seconds, double t0, double t1, unsigned seed) {
    std::mt19937_64   rng(seed);
    std::vector<long> cnt(NB);
    for (int b = 0; b < NB; ++b)
        cnt[b] = block_count(d, &o[b * B]);
    long       cur = std::accumulate(cnt.begin(), cnt.end(), 0L), best = cur;
    Order      bestOrder = o;
    const auto start     = std::chrono::steady_clock::now();
    double     temp      = t0;
    std::uniform_real_distribution<double> uni(0.0, 1.0);
    for (u64 it = 0;; ++it)
    {
        if (it % 1024 == 0)
        {
            const double f =
              std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count() / seconds;
            if (f >= 1)
                break;
            temp = t0 * std::pow(t1 / t0, f);
        }
        const int i = int(rng() % N), j = int(rng() % N);
        if (i / B == j / B)
            continue;
        std::swap(o[i], o[j]);
        const long a = block_count(d, &o[i / B * B]), b = block_count(d, &o[j / B * B]);
        const long delta = a + b - cnt[i / B] - cnt[j / B];
        if (delta <= 0 || uni(rng) < std::exp(-double(delta) / temp))
        {
            cnt[i / B] = a;
            cnt[j / B] = b;
            cur += delta;
            if (cur < best)
                best = cur, bestOrder = o;
        }
        else
            std::swap(o[i], o[j]);
    }
    return bestOrder;
}

int main(int argc, char** argv) {
    // order <seconds of annealing> <out prefix> train... -- test... -- bench
    const double                          seconds = std::atof(argv[1]);
    const std::string                     prefix  = argv[2];
    std::vector<std::vector<std::string>> sets(1);
    for (int i = 3; i < argc; ++i)
        if (std::string(argv[i]) == "--")
            sets.emplace_back();
        else
            sets.back().push_back(argv[i]);
    const Data train = load(sets[0], 1200000, 1), test = load(sets[1], 400000, 2), bench = load(sets[2], 400000, 3);
    const Data part = load(sets[0], 65536, 4);
    std::printf("RESULT samples: train %zu, test %zu, bench %zu\n", train.rows / 2, test.rows / 2, bench.rows / 2);
    auto report = [&](const char* name, const Order& o) {
        std::printf("RESULT %-28s nonzero blocks of 256: train %.3f, test %.3f, bench %.3f\n", name,
                    per_eval(train, o), per_eval(test, o), per_eval(bench, o));
        std::fflush(stdout);
    };
    auto save = [&](const char* name, const Order& o) {
        std::ofstream f(prefix + name + ".txt");
        for (int x : o)
            f << x << "\n";
    };
    Order now(N);
    std::iota(now.begin(), now.end(), 0);
    report("net as it is", now);
    {
        double         on = 0;
        std::mt19937_64 rng(5);
        for (int n = 0; n < N; ++n)
            for (std::size_t w = 0; w < test.words; ++w)
                on += __builtin_popcountll(test.col(n)[w]);
        std::printf("RESULT nonzero outputs of 1024: %.2f\n", on / (test.rows / 2));
        Order r = now;
        std::shuffle(r.begin(), r.end(), rng);
        report("random order", r);
        const Order rc = climb(train, r, "climb from random");
        report("random order, climbed", rc);
    }
    const Order climbed = climb(train, now, "climb from the net");
    report("net, climbed", climbed);
    save("climbed", climbed);

    std::vector<Order> res(Threads);
    const double       temps[Threads][2] = {{60, 2}, {150, 3}, {400, 4}, {1000, 5}};
    parallel([&](int t) { res[t] = anneal(part, climbed, seconds, temps[t][0], temps[t][1], 10 + t); });
    Order  best      = climbed;
    double bestValue = per_eval(train, climbed);
    for (int t = 0; t < Threads; ++t)
    {
        const std::string name = "annealed " + std::to_string(int(temps[t][0]));
        report(name.c_str(), res[t]);
        res[t] = climb(train, res[t], name.c_str());
        report((name + ", climbed").c_str(), res[t]);
        if (const double v = per_eval(train, res[t]); v < bestValue)
            best = res[t], bestValue = v;
    }
    save("best", best);

    // The same blocks, the busiest first
    std::vector<std::pair<long, int>> act;
    for (int b = 0; b < NB; ++b)
        act.push_back({-block_count(train, &best[b * B]), b});
    std::sort(act.begin(), act.end());
    Order sorted;
    for (auto [c, b] : act)
        for (int k = 0; k < B; ++k)
            sorted.push_back(best[b * B + k]);
    report("best, sorted", sorted);
    save("sorted", sorted);
    std::printf("RESULT share of evaluations in which a block is nonzero, sorted:");
    for (int i = 0; i < NB; i += 8)
        std::printf(" %.3f", -double(act[i].first) / train.rows);
    std::printf("\nRESULT the same for the net as it is:");
    std::vector<double> v;
    for (int b = 0; b < NB; ++b)
        v.push_back(double(block_count(train, &now[b * B])) / train.rows);
    for (int i = 0; i < NB; i += 8)
        std::printf(" %.3f", v[i]);
    std::printf("\n");
}
