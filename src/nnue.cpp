#include "nnue.h"

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <vector>

#include "position.h"

#if defined(__AVX2__)
#include <immintrin.h>
#elif defined(__SSE2__)
#include <emmintrin.h>
#endif

// `make EVALFILE=<net>` compiles that network into the binary as the default evaluation.
#ifdef EVALFILE
#ifdef _WIN32 // COFF has no .previous; the compiler expects .text after top-level asm
#define NET_SECTION ".section .rdata,\"dr\"\n"
#define NET_SECTION_END ".text\n"
#else
#define NET_SECTION ".section .rodata\n"
#define NET_SECTION_END ".previous\n"
#endif
asm(NET_SECTION ".balign 64\n"
    ".globl chesssi_net\nchesssi_net:\n"
    ".incbin \"" EVALFILE "\"\n"
    ".globl chesssi_net_end\nchesssi_net_end:\n"
    NET_SECTION_END);
extern "C" const unsigned char chesssi_net[], chesssi_net_end[];
static const unsigned char* const EmbeddedNet = chesssi_net;
static const unsigned char* const EmbeddedNetEnd = chesssi_net_end;
#endif

namespace {

constexpr int Inputs = 768;
constexpr int MaxKingBuckets = 32;
constexpr int MaxOutBuckets = 16;
constexpr int Scale = 400;
constexpr int QA = 255, QB = 64;

// File layout written by nnue/train.py, all little-endian.
struct Network {
    int hidden = 0;
    bool mirrored = false;            // magic "CSNM", "CSNK", "CSNO", or "CSNL"
    bool pairwise = false;            // magic "CSNO" or "CSNL": pairwise clamp(a[i]) * clamp(a[i + H/2])
    bool mlp = false;                 // magic "CSNL": pairwise uint8 -> L1(16, int8) -> L2(32) -> L3(1) + skip
    int numBuckets = 1;               // 1 for CSNN/CSNM, 1..MaxKingBuckets for CSNK/CSNO/CSNL
    int outBuckets = 1;               // 1 for CSNN/CSNM/CSNK, 1..MaxOutBuckets for CSNO/CSNL
    int l1Size = 0;                   // 16 for CSNL (15 nonlinear + 1 direct skip)
    int l2Size = 0;                   // 32 for CSNL
    int threatHidden = 0;             // 128 for CSNT (leaf-only decoupled threat stream)
    int threatVocab = 0;              // 3072 for CSNT
    uint8_t bucketMap[32] = {};       // mirrored king square (rank * 4 + file_0..3) -> bucket
    NNUE::Vector<int16_t> ftWeights;  // [numBuckets * Inputs][hidden]
    NNUE::Vector<int16_t> ftBias;     // [hidden]
    NNUE::Vector<int16_t> threatWeights; // [threatVocab * threatHidden] (CSNT)
    NNUE::Vector<int16_t> threatBias;   // [threatHidden] (CSNT)
    bool fullThreats = false;            // magic "CSNF": 60,144 threat inputs in the first layer
    int fullWidth = 0;                   // T: threats feed units [0, T/2) and [H/2, H/2 + T/2) (CSNF)
    NNUE::Vector<int8_t> fullWeights;    // [ThreatInputs + 1][T] (CSNF); the last row stays zero
    NNUE::Vector<int16_t> outWeights; // [outBuckets * (pairwise ? hidden + threatHidden : 2 * hidden)] (non-MLP)
    NNUE::Vector<int32_t> outBias;    // [outBuckets] (non-MLP)
    // CSNL MLP head weights (aligned & transposed [OB][H/4][16][4] for vpdpbusd + NNZ skip)
    NNUE::Vector<int8_t> l1Weights;   // [outBuckets * hidden * 16]
    NNUE::Vector<float> l1Bias;       // [outBuckets * 16]
    NNUE::Vector<float> l2Weights;    // [outBuckets * 15 * 32] (transposed at load for AVX2 FMA)
    NNUE::Vector<float> l2Bias;       // [outBuckets * 32]
    NNUE::Vector<float> l3Weights;    // [outBuckets * 32]
    NNUE::Vector<float> l3Bias;       // [outBuckets]
};

Network net;
void sort_threat_rows(Network& n);
int loadedGeneration = 0;

// What `persp` sees on square s is s ^ orientation: ranks flipped for Black, and with a mirrored network
// files flipped while that side's king stands on files e-h.
inline int orientation(const Position& pos, Color persp, bool mirrored) {
    int o = persp == WHITE ? 0 : 56;
    return mirrored && file_of(pos.king_square(persp)) >= 4 ? o ^ 7 : o;
}

inline int king_bucket_sq(Color persp, Square ksq) {
    Square rk = persp == WHITE ? ksq : ksq ^ 56;
    Square ms = (rk & 4) ? (rk ^ 7) : rk;
    return net.bucketMap[(ms >> 3) * 4 + (ms & 3)];
}

inline int king_bucket(const Position& pos, Color persp, bool mirrored) {
    return mirrored && net.numBuckets > 1 ? king_bucket_sq(persp, pos.king_square(persp)) : 0;
}

// Feature index from `persp`'s point of view: own pieces first, offset by king bucket.
inline int feature(Color persp, Piece p, Square s, int orient, int bucket = 0) {
    int side = color_of(p) == persp ? 0 : 384;
    return bucket * Inputs + side + type_of(p) * 64 + (s ^ orient);
}

// Reads `count` values from a byte buffer, advancing `pos`; false if the buffer is too short.
template <typename T>
bool read(const char* data, size_t size, size_t& pos, T* out, size_t count) {
    size_t bytes = count * sizeof(T);
    if (size - pos < bytes)
        return false;
    std::memcpy(out, data + pos, bytes);
    pos += bytes;
    return true;
}

bool parse(const char* data, size_t size) {
    size_t pos = 0;
    char magic[4];
    Network n;
    if (!read(data, size, pos, magic, 4))
        return false;
    bool isPlain = std::memcmp(magic, "CSNN", 4) == 0;
    bool isMirrored = std::memcmp(magic, "CSNM", 4) == 0;
    bool isKing = std::memcmp(magic, "CSNK", 4) == 0;
    bool isPairOut = std::memcmp(magic, "CSNO", 4) == 0 || std::memcmp(magic, "CSNF", 4) == 0;
    bool isMlp = std::memcmp(magic, "CSNL", 4) == 0;
    bool isThreat = std::memcmp(magic, "CSNT", 4) == 0;
    n.fullThreats = std::memcmp(magic, "CSNF", 4) == 0;
    if ((!isPlain && !isMirrored && !isKing && !isPairOut && !isMlp && !isThreat) || !read(data, size, pos, &n.hidden, 1) || n.hidden <= 0
        || n.hidden > 4096 || n.hidden % 32 != 0)
        return false;
    if ((isPairOut || isMlp || isThreat) && n.hidden % 64 != 0)
        return false;
    n.mirrored = isMirrored || isKing || isPairOut || isMlp || isThreat;
    n.pairwise = isPairOut || isMlp || isThreat;
    n.mlp = isMlp;
    if (isKing || isPairOut || isMlp || isThreat) {
        if (!read(data, size, pos, &n.numBuckets, 1) || n.numBuckets <= 0 || n.numBuckets > MaxKingBuckets)
            return false;
        if ((isPairOut || isMlp || isThreat) && (!read(data, size, pos, &n.outBuckets, 1) || n.outBuckets <= 0 || n.outBuckets > MaxOutBuckets))
            return false;
        if (n.fullThreats && (!read(data, size, pos, &n.fullWidth, 1) || n.fullWidth <= 0 || n.fullWidth > n.hidden || n.fullWidth % 128 != 0))
            return false;
        if (isMlp) {
            if (!read(data, size, pos, &n.l1Size, 1) || !read(data, size, pos, &n.l2Size, 1)
                || n.l1Size != 16 || n.l2Size != 32)
                return false;
        }
        if (isThreat) {
            if (!read(data, size, pos, &n.threatHidden, 1) || !read(data, size, pos, &n.threatVocab, 1)
                || n.threatHidden <= 0 || n.threatHidden > 512 || n.threatHidden % 32 != 0 || (n.threatVocab != 3072 && n.threatVocab != 6144))
                return false;
        }
        if (!read(data, size, pos, n.bucketMap, 32))
            return false;
        for (uint8_t b : n.bucketMap)
            if (b >= n.numBuckets)
                return false;
    }
    n.ftWeights.resize(size_t(n.numBuckets) * Inputs * n.hidden);
    n.ftBias.resize(n.hidden);
    if (!read(data, size, pos, n.ftWeights.data(), n.ftWeights.size())
        || !read(data, size, pos, n.ftBias.data(), n.ftBias.size()))
        return false;
    if (n.fullThreats) {
        n.fullWeights.resize(size_t(60144 + 1) * n.fullWidth);
        if (!read(data, size, pos, n.fullWeights.data(), size_t(60144) * n.fullWidth))
            return false;
    }
    if (isMlp) {
        n.l1Weights.resize(size_t(n.outBuckets) * size_t(n.hidden) * 16);
        n.l1Bias.resize(size_t(n.outBuckets) * 16);
        n.l2Weights.resize(size_t(n.outBuckets) * 32 * 15);
        n.l2Bias.resize(size_t(n.outBuckets) * 32);
        n.l3Weights.resize(size_t(n.outBuckets) * 32);
        n.l3Bias.resize(size_t(n.outBuckets));
        std::vector<float> l2Raw(size_t(n.outBuckets) * 32 * 15);
        if (!read(data, size, pos, n.l1Weights.data(), n.l1Weights.size())
            || !read(data, size, pos, n.l1Bias.data(), n.l1Bias.size())
            || !read(data, size, pos, l2Raw.data(), l2Raw.size())
            || !read(data, size, pos, n.l2Bias.data(), n.l2Bias.size())
            || !read(data, size, pos, n.l3Weights.data(), n.l3Weights.size())
            || !read(data, size, pos, n.l3Bias.data(), n.l3Bias.size()))
            return false;
        // Transpose l2Weights [OB][32][15] -> [OB][15][32] so L2 runs in 4 YMM FMA registers.
        for (int ob = 0; ob < n.outBuckets; ++ob)
            for (int j = 0; j < 32; ++j)
                for (int o = 0; o < 15; ++o)
                    n.l2Weights[size_t(ob) * 15 * 32 + size_t(o) * 32 + j] = l2Raw[size_t(ob) * 32 * 15 + size_t(j) * 15 + o];
    } else {
        if (isThreat) {
            n.threatWeights.resize(size_t(n.threatVocab) * n.threatHidden);
            n.threatBias.resize(n.threatHidden);
            if (!read(data, size, pos, n.threatWeights.data(), n.threatWeights.size())
                || !read(data, size, pos, n.threatBias.data(), n.threatBias.size()))
                return false;
        }
        size_t outStride = n.pairwise ? size_t(n.hidden + n.threatHidden) : 2 * size_t(n.hidden);
        n.outWeights.resize(size_t(n.outBuckets) * outStride);
        n.outBias.resize(size_t(n.outBuckets));
        if (!read(data, size, pos, n.outWeights.data(), n.outWeights.size())
            || !read(data, size, pos, n.outBias.data(), n.outBias.size()))
            return false;
        for (int16_t w : n.outWeights)
            if (w < -128 || w > 128)
                return false;
    }
    if (n.fullThreats)
        sort_threat_rows(n);
    net = std::move(n);
    ++loadedGeneration;
    return true;
}

} // namespace

bool NNUE::load(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in)
        return false;
    std::vector<char> bytes((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    return parse(bytes.data(), bytes.size());
}

bool NNUE::load_embedded() {
#ifdef EVALFILE
    return parse(reinterpret_cast<const char*>(EmbeddedNet), size_t(EmbeddedNetEnd - EmbeddedNet));
#else
    return false;
#endif
}

bool NNUE::has_embedded() {
#ifdef EVALFILE
    return true;
#else
    return false;
#endif
}

bool NNUE::loaded() {
    return loadedGeneration != 0;
}

int NNUE::generation() {
    return loadedGeneration;
}

int NNUE::hidden() {
    return net.hidden + net.fullWidth;
}

namespace {

// One perspective's half of an accumulator from scratch: the bias plus the row of every piece. The trainer
// clips weights to +-1.98, so 32 pieces plus the bias stay within int16.
void refresh_half(const Position& pos, Color persp, int16_t* half) {
    const int h = net.hidden;
    const int o = orientation(pos, persp, net.mirrored);
    const int kb = king_bucket(pos, persp, net.mirrored);
    std::copy(net.ftBias.begin(), net.ftBias.end(), half);
    for (Bitboard b = pos.pieces(); b;) {
        Square s = pop_lsb(b);
        const int16_t* row = &net.ftWeights[size_t(feature(persp, pos.piece_on(s), s, o, kb)) * h];
        for (int i = 0; i < h; ++i)
            half[i] += row[i];
    }
}

// Finny refresh cache, per thread: for each perspective, mirror flip and king bucket, the half last built
// for it and the pieces it was built from. A rebuild diffs against that entry, usually a few pieces instead
// of all 32. Integer sums come out the same in any order, so the result equals refresh_half's.
struct CacheEntry {
    NNUE::Vector<int16_t> half;
    Bitboard pieces[12] = {}; // by Piece
};
thread_local struct {
    int generation = 0;
    CacheEntry entries[2][2][MaxKingBuckets]; // [perspective][files flipped][king bucket]
} cache;

#if defined(__AVX2__)
template<int Registers>
void rebuild_tile(int16_t* cached, int16_t* output, int lane,
                  const int16_t* const* removed, int removedCount,
                  const int16_t* const* added, int addedCount) {
    __m256i sums[Registers];
    for (int j = 0; j < Registers; ++j)
        sums[j] = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(cached + lane + 16 * j));
    for (int k = 0; k < removedCount; ++k)
        for (int j = 0; j < Registers; ++j) {
            const auto row = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(removed[k] + lane + 16 * j));
            sums[j] = _mm256_sub_epi16(sums[j], row);
        }
    for (int k = 0; k < addedCount; ++k)
        for (int j = 0; j < Registers; ++j) {
            const auto row = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(added[k] + lane + 16 * j));
            sums[j] = _mm256_add_epi16(sums[j], row);
        }
    for (int j = 0; j < Registers; ++j) {
        _mm256_storeu_si256(reinterpret_cast<__m256i*>(cached + lane + 16 * j), sums[j]);
        _mm256_storeu_si256(reinterpret_cast<__m256i*>(output + lane + 16 * j), sums[j]);
    }
}
#endif

void rebuild_half(const Position& pos, Color persp, int16_t* half) {
    if (cache.generation != loadedGeneration) {
        for (int s = 0; s < 2; ++s)
            for (int f = 0; f < 2; ++f)
                for (int b = 0; b < net.numBuckets; ++b)
                    cache.entries[s][f][b] = {net.ftBias, {}};
        cache.generation = loadedGeneration;
    }
    const int h = net.hidden;
    const int o = orientation(pos, persp, true);
    const int kb = king_bucket(pos, persp, true);
    CacheEntry& e = cache.entries[persp][o & 7 ? 1 : 0][kb];
#if defined(__AVX2__)
    // Each board contributes at most one row per occupied square in either list.
    const int16_t* removed[64];
    const int16_t* added[64];
    int removedCount = 0, addedCount = 0;
    for (Piece p = 0; p < 12; ++p) {
        const Bitboard now = pos.pieces(color_of(p), type_of(p));
        for (Bitboard b = e.pieces[p] & ~now; b;) {
            const int index = feature(persp, p, pop_lsb(b), o, kb);
            removed[removedCount++] = &net.ftWeights[size_t(index) * h];
        }
        for (Bitboard b = now & ~e.pieces[p]; b;) {
            const int index = feature(persp, p, pop_lsb(b), o, kb);
            added[addedCount++] = &net.ftWeights[size_t(index) * h];
        }
        e.pieces[p] = now;
    }
    int lane = 0;
    for (; lane + 64 <= h; lane += 64)
        rebuild_tile<4>(e.half.data(), half, lane, removed, removedCount, added, addedCount);
    // Loaded hidden widths are multiples of 32.
    if (lane < h)
        rebuild_tile<2>(e.half.data(), half, lane, removed, removedCount, added, addedCount);
#else
    for (Piece p = 0; p < 12; ++p) {
        const Bitboard now = pos.pieces(color_of(p), type_of(p));
        for (Bitboard b = e.pieces[p] & ~now; b;) {
            const int16_t* row = &net.ftWeights[size_t(feature(persp, p, pop_lsb(b), o, kb)) * h];
            for (int i = 0; i < h; ++i)
                e.half[i] -= row[i];
        }
        for (Bitboard b = now & ~e.pieces[p]; b;) {
            const int16_t* row = &net.ftWeights[size_t(feature(persp, p, pop_lsb(b), o, kb)) * h];
            for (int i = 0; i < h; ++i)
                e.half[i] += row[i];
        }
        e.pieces[p] = now;
    }
    std::copy(e.half.begin(), e.half.end(), half);
#endif
}

// Whether the move d that led to pos changed how `persp` sees the board: when that side's king crossed
// the d/e line or entered a different king bucket.
bool reoriented(const NNUE::Delta& d, const Position& pos, Color persp) {
    const Piece king = make_piece(persp, KING);
    const Square now = pos.king_square(persp);
    for (int k = 0; k < d.subs; ++k)
        if (d.subPiece[k] == king)
            return ((d.subSq[k] ^ now) & 4) != 0
                || (net.numBuckets > 1 && king_bucket_sq(persp, d.subSq[k]) != king_bucket_sq(persp, now));
    return false;
}

// acc[i] = prev[i] + the added rows - the removed rows, in one pass; A and S are known at compile
// time so the loop vectorizes.
template <int A, int S>
void apply_rows(const int16_t* prev, int16_t* acc, const int16_t* const* add, const int16_t* const* sub, int n) {
    for (int i = 0; i < n; ++i) {
        int16_t v = prev[i];
        for (int k = 0; k < A; ++k)
            v += add[k][i];
        for (int k = 0; k < S; ++k)
            v -= sub[k][i];
        acc[i] = v;
    }
}

template <bool Mirrored, int A, int S>
void apply_both(const int16_t* prev, int16_t* acc, const NNUE::Delta& d, const Position& pos) {
    const int h = net.hidden;
    for (int persp = 0; persp < 2; ++persp) {
        const Color c = Color(persp);
        if (Mirrored && reoriented(d, pos, c)) {
            rebuild_half(pos, c, acc + persp * h);
            continue;
        }
        const int o = orientation(pos, c, Mirrored);
        const int kb = king_bucket(pos, c, Mirrored);
        const int16_t* add[2];
        const int16_t* sub[2];
        for (int k = 0; k < A; ++k)
            add[k] = &net.ftWeights[size_t(feature(c, d.addPiece[k], d.addSq[k], o, kb)) * h];
        for (int k = 0; k < S; ++k)
            sub[k] = &net.ftWeights[size_t(feature(c, d.subPiece[k], d.subSq[k], o, kb)) * h];
        apply_rows<A, S>(prev + persp * h, acc + persp * h, add, sub, h);
    }
}

template <bool Mirrored>
void apply_delta(const int16_t* prev, int16_t* acc, const NNUE::Delta& d, const Position& pos) {
    switch (d.adds * 4 + d.subs) {
    case 1 * 4 + 1: apply_both<Mirrored, 1, 1>(prev, acc, d, pos); break; // quiet move, promotion
    case 1 * 4 + 2: apply_both<Mirrored, 1, 2>(prev, acc, d, pos); break; // capture
    case 2 * 4 + 2: apply_both<Mirrored, 2, 2>(prev, acc, d, pos); break; // castling
    default: std::abort();                                                 // do_move makes no other delta
    }
}

// Out of line, so the mirrored code stays out of the plain update's function body: inlined beside it, it left
// plain networks 0.4% slower.
[[gnu::noinline]] void apply_mirrored(const int16_t* prev, int16_t* acc, const NNUE::Delta& d, const Position& pos) {
    apply_delta<true>(prev, acc, d, pos);
}

// Full threat inputs (magic "CSNF"): one input for each (attacker, its square, attacked piece, its square) on the
// board, as Stockfish, PlentyChess, Reckless and others feed the first layer. Kings neither attack nor are attacked
// here; a pair that attacks each other with the same piece type counts once; an attack a queen, bishop or rook
// already implies from the other end is left to that end.
constexpr int ThreatInputs = 60144;
constexpr uint8_t ThreatTargets[6] = {0b001011, 0b011111, 0b001111, 0b001111, 0b011111, 0}; // by attacker: P N B R Q

// One word names a threat's row for both perspectives: White's in the low half, Black's in the high half. The rows are
// numbered so that a view's number is the threat's own number XOR 1 if the view mirrors the files, XOR 2 if it is
// Black's (GPT-6's design). Loading a network puts its rows in this order.
struct ThreatIndex {
    uint32_t group[12][12];   // [attacker][attacked]: first number << 16 | the edge bit that drops the threat
    uint16_t edge[5][64][64]; // [type][from][to], seen from the attacker's side: 4 * rank + (from on files e-h) + drop bits
    std::vector<int32_t> fileRow; // the file's row for each number, -1 if no board reaches it
    void init();
};
ThreatIndex threatIndex;

// The threats a move creates and ends. An entry is written before the count moves on, so a threat that does not count
// costs a store and no branch.
struct ThreatRows {
    int adds = 0, subs = 0;
    uint32_t add[136], sub[136];
};

// The bits that turn a threat's number into White's row (low half) and Black's (high half).
inline uint32_t threat_views(int orientWhite, int orientBlack) {
    return uint32_t(orientWhite & 1) | uint32_t(2 | (orientBlack & 1)) << 16;
}

// Lists the attack from one square of piece a on t; two pieces of one type that attack each other count once.
inline void put_threat(uint32_t* list, int& n, uint32_t views, const uint32_t* group, const uint16_t* edge, Piece t, Square to) {
    const uint32_t g = group[t], e = edge[to];
    list[n] = ((g >> 16) + (e & 4095)) * 65537 ^ views;
    n += (g & e) == 0;
}

inline Bitboard threat_attacks(Piece p, Square s, Bitboard occ) {
    return type_of(p) == PAWN ? PawnAttacks[color_of(p)][s] : attacks_bb(type_of(p), s, occ);
}

inline Bitboard threat_target_mask(const Position& pos, PieceType a) {
    Bitboard m = pos.pieces(PAWN) | pos.pieces(KNIGHT) | pos.pieces(ROOK);
    if (a != PAWN)
        m |= pos.pieces(BISHOP);
    if (a == KNIGHT || a == QUEEN)
        m |= pos.pieces(QUEEN);
    return m;
}

template <int Regs>
void add_threat_rows_n(int16_t* out, const int16_t* in, const ThreatRows& r, int shift) {
    const int w = net.fullWidth;
    const int8_t* base = net.fullWeights.data();
#if defined(__AVX2__)
    for (int lane = 0; lane < w; lane += 16 * Regs) {
        __m256i v[Regs];
        for (int j = 0; j < Regs; ++j)
            v[j] = _mm256_load_si256(reinterpret_cast<const __m256i*>(in + lane + 16 * j));
        for (int k = 0; k < r.adds; ++k) {
            const int8_t* p = base + size_t(uint16_t(r.add[k] >> shift)) * w + lane;
            for (int j = 0; j < Regs; ++j)
                v[j] = _mm256_add_epi16(v[j], _mm256_cvtepi8_epi16(_mm_load_si128(reinterpret_cast<const __m128i*>(p + 16 * j))));
        }
        for (int k = 0; k < r.subs; ++k) {
            const int8_t* p = base + size_t(uint16_t(r.sub[k] >> shift)) * w + lane;
            for (int j = 0; j < Regs; ++j)
                v[j] = _mm256_sub_epi16(v[j], _mm256_cvtepi8_epi16(_mm_load_si128(reinterpret_cast<const __m128i*>(p + 16 * j))));
        }
        for (int j = 0; j < Regs; ++j)
            _mm256_store_si256(reinterpret_cast<__m256i*>(out + lane + 16 * j), v[j]);
    }
#else
    std::copy(in, in + w, out);
    for (int k = 0; k < r.adds; ++k)
        for (int i = 0; i < w; ++i)
            out[i] += base[size_t(uint16_t(r.add[k] >> shift)) * w + i];
    for (int k = 0; k < r.subs; ++k)
        for (int i = 0; i < w; ++i)
            out[i] -= base[size_t(uint16_t(r.sub[k] >> shift)) * w + i];
#endif
}

void add_threat_rows(int16_t* out, const int16_t* in, const ThreatRows& r, Color persp) { add_threat_rows_n<8>(out, in, r, 16 * persp); }

void refresh_threats(const Position& pos, Color persp, int16_t* half) {
    const int o = orientation(pos, persp, true);
    const uint32_t views = threat_views(o, o);
    const Bitboard occ = pos.pieces();
    ThreatRows r;
    std::fill(half, half + net.fullWidth, 0);
    for (Bitboard b = occ & ~pos.pieces(KING); b;) {
        const Square from = pop_lsb(b);
        const Piece a = pos.piece_on(from);
        const int side = color_of(a) ? 56 : 0;
        for (Bitboard t = threat_attacks(a, from, occ) & threat_target_mask(pos, type_of(a)); t;) {
            const Square to = pop_lsb(t);
            put_threat(r.add, r.adds, views, threatIndex.group[a], threatIndex.edge[type_of(a)][from ^ side], pos.piece_on(to), to ^ side);
            if (r.adds == 128) {
                add_threat_rows(half, half, r, persp);
                r.adds = 0;
            }
        }
    }
    add_threat_rows(half, half, r, persp);
}

// acc = prev with the threats the move d created and ended. An attack changes only if one of its ends moved, or a
// slider's line opened or closed, so only pieces on the changed squares or seeing one of them are looked at.
void apply_threats(const int16_t* prev, int16_t* acc, const NNUE::Delta& d, const Position& pos) {
    const int w = net.fullWidth;
    bool fresh[2];
    int orient[2];
    for (Color c : {WHITE, BLACK}) {
        fresh[c] = false;
        for (int k = 0; k < d.subs; ++k)
            if (d.subPiece[k] == make_piece(c, KING))
                fresh[c] = ((d.subSq[k] ^ pos.king_square(c)) & 4) != 0;
        orient[c] = orientation(pos, c, true);
    }
    const uint32_t views = threat_views(orient[WHITE], orient[BLACK]);
    ThreatRows rows;
    const Bitboard occNew = pos.pieces();
    Bitboard changed = 0, left = 0;
    for (int k = 0; k < d.subs; ++k)
        left |= square_bb(d.subSq[k]);
    for (int k = 0; k < d.adds; ++k)
        changed |= square_bb(d.addSq[k]);
    changed |= left;
    const Bitboard occOld = (occNew & ~changed) | left, kept = occNew & ~changed;
    // Pieces by type, before and after, to drop the targets an attacker's type does not count without a branch each.
    const Bitboard queensNew = pos.pieces(QUEEN), bishopsNew = pos.pieces(BISHOP), kings = pos.pieces(KING);
    Bitboard queensOld = queensNew & kept, bishopsOld = bishopsNew & kept, kingsOld = kings & kept;
    Piece before[2];
    for (int k = 0; k < d.subs; ++k) {
        const Bitboard b = square_bb(d.subSq[k]);
        const PieceType t = type_of(d.subPiece[k]);
        queensOld |= t == QUEEN ? b : 0;
        bishopsOld |= t == BISHOP ? b : 0;
        kingsOld |= t == KING ? b : 0;
        before[k] = d.subPiece[k];
    }
    const Bitboard noKingOld = ~kingsOld, noQueenOld = ~(kingsOld | queensOld), pawnOld = ~(kingsOld | queensOld | bishopsOld);
    const Bitboard noKingNew = ~kings, noQueenNew = ~(kings | queensNew), pawnNew = ~(kings | queensNew | bishopsNew);
    const Bitboard maskOld[6] = {pawnOld, noKingOld, noQueenOld, noQueenOld, noKingOld, 0};
    const Bitboard maskNew[6] = {pawnNew, noKingNew, noQueenNew, noQueenNew, noKingNew, 0};
    auto gone = [&](Piece a, Square from, Bitboard targets) {
        const int side = color_of(a) ? 56 : 0;
        const uint32_t* group = threatIndex.group[a];
        const uint16_t* edge = threatIndex.edge[type_of(a)][from ^ side];
        for (targets &= maskOld[type_of(a)]; targets;) {
            const Square to = pop_lsb(targets);
            const Piece t = to == d.subSq[0] ? before[0] : d.subs > 1 && to == d.subSq[1] ? before[1] : pos.piece_on(to);
            put_threat(rows.sub, rows.subs, views, group, edge, t, to ^ side);
        }
    };
    auto made = [&](Piece a, Square from, Bitboard targets) {
        const int side = color_of(a) ? 56 : 0;
        const uint32_t* group = threatIndex.group[a];
        const uint16_t* edge = threatIndex.edge[type_of(a)][from ^ side];
        for (targets &= maskNew[type_of(a)]; targets;) {
            const Square to = pop_lsb(targets);
            put_threat(rows.add, rows.adds, views, group, edge, pos.piece_on(to), to ^ side);
        }
    };
    const Bitboard diagonal = (bishopsNew | queensNew) & kept;
    const Bitboard straight = (pos.pieces(ROOK) | queensNew) & kept;
    // With only the pieces that stayed on the board, a changed square sees every slider that saw it before or after.
    Bitboard sliders = 0, leapers = 0;
    for (Bitboard b = changed; b;) {
        const Square s = pop_lsb(b);
        sliders |= (bishop_attacks(s, kept) & diagonal) | (rook_attacks(s, kept) & straight);
        leapers |= (PawnAttacks[BLACK][s] & pos.pieces(WHITE, PAWN)) | (PawnAttacks[WHITE][s] & pos.pieces(BLACK, PAWN))
                 | (KnightAttacks[s] & pos.pieces(KNIGHT));
    }
    for (Bitboard b = leapers & kept; b;) {
        const Square from = pop_lsb(b);
        const Piece a = pos.piece_on(from);
        const Bitboard hit = threat_attacks(a, from, 0) & changed;
        gone(a, from, hit & occOld);
        made(a, from, hit & occNew);
    }
    while (sliders) {
        const Square from = pop_lsb(sliders);
        const Piece a = pos.piece_on(from);
        const Bitboard was = threat_attacks(a, from, occOld) & occOld, is = threat_attacks(a, from, occNew) & occNew;
        const Bitboard same = was & is & ~changed;
        gone(a, from, was & ~same);
        made(a, from, is & ~same);
    }
    for (int k = 0; k < d.subs; ++k)
        if (type_of(d.subPiece[k]) != KING)
            gone(d.subPiece[k], d.subSq[k], threat_attacks(d.subPiece[k], d.subSq[k], occOld) & occOld);
    for (int k = 0; k < d.adds; ++k)
        if (type_of(d.addPiece[k]) != KING)
            made(d.addPiece[k], d.addSq[k], threat_attacks(d.addPiece[k], d.addSq[k], occNew) & occNew);
#ifdef LIST_ONLY // timing aid, right only with zero weights
    asm volatile("" : : "r"(&rows) : "memory");
    rows.adds = rows.subs = 0;
#endif
    for (Color c : {WHITE, BLACK}) {
        if (fresh[c])
            refresh_threats(pos, c, acc + c * w);
        else
            add_threat_rows(acc + c * w, prev + c * w, rows, c);
    }
}

void ThreatIndex::init() {
    // The file's order: [attacker is theirs][type][target is theirs][type], then from and to as the perspective sees them.
    int base[2][6][2][6], edges[7] = {}, total = 0;
    static uint16_t rank[7][64][64]; // 6 = their pawn
    for (int t = 0; t < 7; ++t) {
        if (t == KING)
            continue;
        for (Square from = 0; from < 64; ++from) {
            const bool pawn = t == PAWN || t == 6;
            if (pawn && (rank_of(from) == 0 || rank_of(from) == 7))
                continue;
            for (Bitboard b = pawn ? PawnAttacks[t == 6][from] : attacks_bb(PieceType(t), from, 0); b;)
                rank[t][from][pop_lsb(b)] = uint16_t(edges[t]++);
        }
    }
    for (int side = 0; side < 2; ++side)
        for (int t = 0; t < 6; ++t)
            for (int ts = 0; ts < 2; ++ts)
                for (int tt = 0; tt < 6; ++tt) {
                    base[side][t][ts][tt] = total;
                    if (ThreatTargets[t] >> tt & 1)
                        total += edges[t];
                }
    auto file_row = [&](Color persp, int orient, Piece a, Square from, Piece t, Square to, bool& counts) {
        const int at = type_of(a), tt = type_of(t), side = color_of(a) != persp, tside = color_of(t) != persp;
        from ^= orient;
        to ^= orient;
        counts = !(at == tt && (at != PAWN || side != tside) && from < to);
        return base[side][at][tside][tt] + rank[at == PAWN && side ? 6 : at][from][to];
    };

    // Our order. Of two pieces of one type that attack each other (pawns: of opposite colours), one keeps the threat: the
    // one further from its own home rank, then further from the nearer edge file, then on the higher square. That is
    // settled on the board, before any view mirrors it. Bits 12 to 14 of an edge say that the other end keeps the threat,
    // for two pieces of one colour, a white attacker and a black one.
    auto fold = [](Square s) { return file_of(s) >= 4 ? s ^ 7 : s; };
    int half[5] = {};
    for (int t = PAWN; t < KING; ++t)
        for (Square from = 0; from < 64; ++from) {
            if (file_of(from) >= 4 || (t == PAWN && (rank_of(from) == 0 || rank_of(from) == 7)))
                continue;
            for (Bitboard b = t == PAWN ? PawnAttacks[WHITE][from] : attacks_bb(PieceType(t), from, 0); b;) {
                const Square to = pop_lsb(b);
                for (int m = 0; m < 2; ++m) {
                    const Square u = from ^ 7 * m, v = to ^ 7 * m;
                    const int p = fold(u), q = fold(v), o = q ^ 56;
                    edge[t][u][v] = uint16_t(4 * half[t] + m + 4096 * (p < q || (p == q && u < v))
                                             + 8192 * (p < o || (p == o && u < v)) + 16384 * (p < o || (p == o && u > v)));
                }
                ++half[t];
            }
        }
    uint32_t first = 0;
    for (int at = PAWN; at < KING; ++at)
        for (int tt = PAWN; tt < KING; ++tt)
            for (int opposite = 0; opposite < 2; ++opposite) {
                if (!(ThreatTargets[at] >> tt & 1))
                    continue;
                for (Color c : {WHITE, BLACK}) {
                    const bool mutual = at == tt && (at != PAWN || opposite);
                    group[make_piece(c, PieceType(at))][make_piece(Color(c ^ opposite), PieceType(tt))] =
                        (first + 2 * c) << 16 | (!mutual ? 0 : !opposite ? 4096 : c == WHITE ? 8192 : 16384);
                }
                first += 4 * half[at];
            }

    // Every threat a board can hold (no pawn on the first or last rank) must name one row of the file in all four views,
    // and of two that are one threat seen from both ends exactly one must count.
    bool sound = total == ThreatInputs && first == ThreatInputs;
    fileRow.assign(ThreatInputs, -1);
    for (Piece a = 0; a < 12; ++a)
        for (Piece t = 0; t < 12; ++t) {
            if (type_of(a) == KING || !(ThreatTargets[type_of(a)] >> type_of(t) & 1))
                continue;
            for (Square from = 0; from < 64; ++from) {
                if (type_of(a) == PAWN && (rank_of(from) == 0 || rank_of(from) == 7))
                    continue;
                for (Bitboard b = type_of(a) == PAWN ? PawnAttacks[color_of(a)][from] : attacks_bb(type_of(a), from, 0); b;) {
                    const Square to = pop_lsb(b);
                    if (type_of(t) == PAWN && (rank_of(to) == 0 || rank_of(to) == 7))
                        continue;
                    const int side = color_of(a) ? 56 : 0;
                    uint32_t list[2];
                    int n = 0;
                    put_threat(list, n, 0, group[a], edge[type_of(a)][from ^ side], t, to ^ side);
                    if (type_of(a) == type_of(t) && (type_of(a) != PAWN || a != t)) {
                        const int other = color_of(t) ? 56 : 0;
                        int back = 0;
                        put_threat(list + 1, back, 0, group[t], edge[type_of(t)][to ^ other], a, from ^ other);
                        sound = sound && n + back == 1;
                    }
                    if (!n)
                        continue;
                    for (Color c : {WHITE, BLACK})
                        for (int m = 0; m < 2; ++m) {
                            const int orient = 56 * c ^ 7 * m;
                            bool counts;
                            int row = file_row(c, orient, a, from, t, to, counts);
                            if (!counts)
                                row = file_row(c, orient, t, to, a, from, counts);
                            const uint32_t number = (list[0] & 0xffff) ^ uint32_t(2 * c | m);
                            sound = sound && counts && number < uint32_t(ThreatInputs) && (fileRow[number] < 0 || fileRow[number] == row);
                            if (sound)
                                fileRow[number] = row;
                        }
                }
            }
        }
    if (!sound)
        std::abort();
}

// Puts the threat rows of a network just read from a file in the engine's order.
void sort_threat_rows(Network& n) {
    if (threatIndex.fileRow.empty())
        threatIndex.init();
    NNUE::Vector<int8_t> sorted(n.fullWeights.size());
    const size_t w = size_t(n.fullWidth);
    for (size_t k = 0; k < threatIndex.fileRow.size(); ++k)
        if (threatIndex.fileRow[k] >= 0)
            std::copy_n(n.fullWeights.data() + size_t(threatIndex.fileRow[k]) * w, w, sorted.data() + k * w);
    n.fullWeights = std::move(sorted);
}

#ifdef CHECK_ACC
// With -DCHECK_ACC added to CXXFLAGS, every updated accumulator is compared with one built from scratch, and the
// counts print at exit, so a run shows how many updates it checked and how many halves were rebuilt. Every
// evaluation's threat term is compared too, with the features listed in the decoder's order and summed in memory.
std::atomic<uint64_t> checkedUpdates{0}, checkedRebuilds{0}, checkedThreats{0};
struct CheckReport {
    ~CheckReport() {
        std::fprintf(stderr, "accumulator check: %llu updates, %llu half rebuilds, all equal to a full refresh\n",
                     (unsigned long long)checkedUpdates, (unsigned long long)checkedRebuilds);
        std::fprintf(stderr, "threat check: %llu evaluations, all equal to the decoder's order summed in memory\n",
                     (unsigned long long)checkedThreats);
    }
} checkReport;

void check(const int16_t* acc, const NNUE::Delta& d, const Position& pos) {
    const int h = net.hidden;
    std::vector<int16_t> fresh(2 * size_t(h));
    for (int persp = 0; persp < 2; ++persp) {
        refresh_half(pos, Color(persp), fresh.data() + persp * h);
        checkedRebuilds += net.mirrored && reoriented(d, pos, Color(persp));
    }
    if (net.fullThreats) {
        NNUE::Vector<int16_t> threats(2 * size_t(net.fullWidth));
        for (int persp = 0; persp < 2; ++persp)
            refresh_threats(pos, Color(persp), threats.data() + persp * net.fullWidth);
        if (!std::equal(threats.begin(), threats.end(), acc + 2 * h)) {
            std::fprintf(stderr, "threat accumulator differs after a move to %s\n", pos.fen().c_str());
            std::abort();
        }
    }
    if (!std::equal(fresh.begin(), fresh.end(), acc)) {
        std::fprintf(stderr, "accumulator differs from a full refresh after a move to %s\n", pos.fen().c_str());
        std::abort();
    }
    ++checkedUpdates;
}
#endif

constexpr int MaxThreatHidden = 512;
constexpr int MaxThreats = 32;

// The threat stream's inputs for one position (CSNT): rows of net.threatWeights, [0] as White sees the board and
// [1] as Black does.
struct ThreatList {
    int count = 0;
    uint16_t rows[2][MaxThreats + 8]; // listing writes one row past the count
};

// Lists a position's threat features: one for each piece in each channel's mask. At most 32 count; when there are
// more they are taken channel by channel, White's pieces first, low squares first, as the trainer's decoder takes
// them. decoderOrder lists every position that way (CHECK_ACC compares the two).
void threat_features(const Position& pos, ThreatList& list, bool decoderOrder = false) {
    const Bitboard occ = pos.pieces();
    const Bitboard wp = pos.pieces(WHITE, PAWN), bp = pos.pieces(BLACK, PAWN);
    Bitboard pawnAtt[2] = {
        ((wp & ~FILE_A) << 7) | ((wp & ~FILE_H) << 9),
        ((bp & ~FILE_A) >> 9) | ((bp & ~FILE_H) >> 7)
    };
    Bitboard minorAtt[2] = {0, 0}, rookAtt[2] = {0, 0}, majorAtt[2] = {0, 0}, kingAtt[2];
    for (int c = 0; c < 2; ++c) {
        Color col = Color(c);
        for (Bitboard b = pos.pieces(col, KNIGHT); b;) minorAtt[c] |= KnightAttacks[pop_lsb(b)];
        for (Bitboard b = pos.pieces(col, BISHOP); b;) minorAtt[c] |= bishop_attacks(pop_lsb(b), occ);
        for (Bitboard b = pos.pieces(col, ROOK); b;)   rookAtt[c]  |= rook_attacks(pop_lsb(b), occ);
        majorAtt[c] = rookAtt[c];
        for (Bitboard b = pos.pieces(col, QUEEN); b;) {
            Square sq = pop_lsb(b);
            majorAtt[c] |= rook_attacks(sq, occ) | bishop_attacks(sq, occ);
        }
        kingAtt[c] = KingAttacks[pos.king_square(col)];
    }
    Bitboard anyAtt[2] = {
        pawnAtt[0] | minorAtt[0] | majorAtt[0] | kingAtt[0],
        pawnAtt[1] | minorAtt[1] | majorAtt[1] | kingAtt[1]
    };
    const int orientW = orientation(pos, WHITE, true);
    const int orientB = orientation(pos, BLACK, true);
    const Bitboard pcs[2] = {pos.pieces(WHITE), pos.pieces(BLACK)};
    const int nChan = (net.threatVocab == 6144) ? 8 : 4;
    Bitboard masks[8][2];
    int tType[8];
    if (nChan == 4) {
        masks[0][0] = pcs[0] & anyAtt[1] & ~anyAtt[0]; masks[0][1] = pcs[1] & anyAtt[0] & ~anyAtt[1]; tType[0] = 3;
        masks[1][0] = pcs[0] & pawnAtt[1];             masks[1][1] = pcs[1] & pawnAtt[0];             tType[1] = 0;
        masks[2][0] = pcs[0] & minorAtt[1];            masks[2][1] = pcs[1] & minorAtt[0];            tType[2] = 1;
        masks[3][0] = pcs[0] & majorAtt[1];            masks[3][1] = pcs[1] & majorAtt[0];            tType[3] = 2;
    } else {
        Bitboard wr = pos.pieces(WHITE, ROOK), br = pos.pieces(BLACK, ROOK);
        Bitboard wq = pos.pieces(WHITE, QUEEN), bq = pos.pieces(BLACK, QUEEN);
        Bitboard wk = pos.pieces(WHITE, KING), bk = pos.pieces(BLACK, KING);
        Bitboard bAhead = bp >> 8; bAhead |= bAhead >> 8; bAhead |= bAhead >> 16; bAhead |= bAhead >> 32;
        Bitboard blkW = bAhead | ((bAhead & ~FILE_A) >> 1) | ((bAhead & ~FILE_H) << 1);
        Bitboard wAhead = wp << 8; wAhead |= wAhead << 8; wAhead |= wAhead << 16; wAhead |= wAhead << 32;
        Bitboard blkB = wAhead | ((wAhead & ~FILE_A) >> 1) | ((wAhead & ~FILE_H) << 1);
        masks[0][0] = pcs[0] & anyAtt[1] & ~anyAtt[0]; masks[0][1] = pcs[1] & anyAtt[0] & ~anyAtt[1]; tType[0] = 3; // hanging
        masks[1][0] = ((pcs[0] & ~wp & ~wk) & pawnAtt[1]) | ((wr | wq) & minorAtt[1]) | (wq & rookAtt[1]);
        masks[1][1] = ((pcs[1] & ~bp & ~bk) & pawnAtt[0]) | ((br | bq) & minorAtt[0]) | (bq & rookAtt[0]);
        tType[1] = 4; // attacked by strictly lower-value piece
        masks[2][0] = wp & ~blkW;                      masks[2][1] = bp & ~blkB;                      tType[2] = 7; // passed pawn
        masks[3][0] = pcs[0] & pawnAtt[1];             masks[3][1] = pcs[1] & pawnAtt[0];             tType[3] = 0; // pawn att
        masks[4][0] = pcs[0] & minorAtt[1];            masks[4][1] = pcs[1] & minorAtt[0];            tType[4] = 1; // minor att
        masks[5][0] = pcs[0] & majorAtt[1];            masks[5][1] = pcs[1] & majorAtt[0];            tType[5] = 2; // major att
        masks[6][0] = pcs[0] & anyAtt[1] & (minorAtt[0] | majorAtt[0]);
        masks[6][1] = pcs[1] & anyAtt[0] & (minorAtt[1] | majorAtt[1]);
        tType[6] = 6; // contested (under attack + piece-defended)
        masks[7][0] = pcs[0] & pawnAtt[0];             masks[7][1] = pcs[1] & pawnAtt[1];             tType[7] = 5; // pawn-defended outpost
    }

    // A feature's row is channel * 768 + piece * 64 + square, with the piece and the square as that side sees
    // them. A mask holds only pieces of its own colour, so one walk over the pieces that are in any mask finds
    // every feature: each piece writes a row for every channel and keeps the ones whose mask it is in. No branch
    // then depends on how the features are spread over the masks; the decoder's order has a loop per mask, each
    // ending on a branch the predictor keeps missing. While every feature counts, the sums are the same in either
    // order.
    Bitboard chan[8], listed = 0;
    int total = 0;
    for (int k = 0; k < nChan; ++k) {
        chan[k] = masks[k][0] | masks[k][1];
        listed |= chan[k];
        total += popcount(chan[k]);
    }
    int n = 0;
    if (total <= MaxThreats && !decoderOrder) {
        while (listed) {
            const Bitboard bit = listed & -listed;
            const Square sq = pop_lsb(listed);
            const Piece p = pos.piece_on(sq);
            const int rowW = p * 64 + (sq ^ orientW);
            const int rowB = (p < 6 ? p + 6 : p - 6) * 64 + (sq ^ orientB);
            for (int k = 0; k < nChan; ++k) {
                list.rows[0][n] = uint16_t(tType[k] * 768 + rowW);
                list.rows[1][n] = uint16_t(tType[k] * 768 + rowB);
                n += (chan[k] & bit) != 0;
            }
        }
    } else {
        for (int k = 0; k < nChan && n < MaxThreats; ++k)
            for (int c = 0; c < 2 && n < MaxThreats; ++c)
                for (Bitboard b = masks[k][c]; b && n < MaxThreats; ++n) {
                    const Square sq = pop_lsb(b);
                    const int pt = int(type_of(pos.piece_on(sq)));
                    list.rows[0][n] = uint16_t(((tType[k] * 2 + (c == 0 ? 0 : 1)) * 6 + pt) * 64 + (sq ^ orientW));
                    list.rows[1][n] = uint16_t(((tType[k] * 2 + (c == 1 ? 0 : 1)) * 6 + pt) * 64 + (sq ^ orientB));
                }
    }
    list.count = n;
}

// The threat stream's two halves, [0] from White's side: the bias plus the listed rows.
void threat_accumulate(const ThreatList& list, int16_t (&buf)[2][MaxThreatHidden]) {
    const int ht = net.threatHidden;
#if defined(__SSE2__) && !defined(__AVX2__)
    // Without AVX2 every evaluation's threat sums are taken here, and the compiler does not vectorise the loops
    // below: GCC 13 at -O3 unrolls the loop over the rows and jams the two copies of the loop inside it, then finds
    // no vector form for the result and adds one value at a time. So the sums are written out for SSE2, 32 values
    // at a time (a width is a multiple of 32): four registers from the bias through every row, stored once.
    const int16_t* table = net.threatWeights.data();
    for (int persp = 0; persp < 2; ++persp)
        for (int lane = 0; lane < ht; lane += 32) {
            const __m128i* bias = reinterpret_cast<const __m128i*>(net.threatBias.data() + lane);
            __m128i s0 = _mm_loadu_si128(bias + 0), s1 = _mm_loadu_si128(bias + 1);
            __m128i s2 = _mm_loadu_si128(bias + 2), s3 = _mm_loadu_si128(bias + 3);
            for (int k = 0; k < list.count; ++k) {
                const __m128i* row = reinterpret_cast<const __m128i*>(table + size_t(list.rows[persp][k]) * ht + lane);
                s0 = _mm_add_epi16(s0, _mm_loadu_si128(row + 0));
                s1 = _mm_add_epi16(s1, _mm_loadu_si128(row + 1));
                s2 = _mm_add_epi16(s2, _mm_loadu_si128(row + 2));
                s3 = _mm_add_epi16(s3, _mm_loadu_si128(row + 3));
            }
            __m128i* out = reinterpret_cast<__m128i*>(buf[persp] + lane);
            _mm_storeu_si128(out + 0, s0);
            _mm_storeu_si128(out + 1, s1);
            _mm_storeu_si128(out + 2, s2);
            _mm_storeu_si128(out + 3, s3);
        }
#else
    for (int persp = 0; persp < 2; ++persp) {
        int16_t* out = buf[persp];
        std::memcpy(out, net.threatBias.data(), size_t(ht) * sizeof(int16_t));
        for (int k = 0; k < list.count; ++k) {
            const int16_t* row = &net.threatWeights[size_t(list.rows[persp][k]) * ht];
            for (int i = 0; i < ht; ++i)
                out[i] = int16_t(out[i] + row[i]);
        }
    }
#endif
}

#if defined(__AVX2__)
inline int32_t sum_lanes(__m256i lanes) {
    __m128i s = _mm_add_epi32(_mm256_castsi256_si128(lanes), _mm256_extracti128_si256(lanes, 1));
    s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0x4E));
    s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0xB1));
    return _mm_cvtsi128_si32(s);
}

// The pairwise leaf's threat term for a stream of width 128. Both perspectives' sums stay in registers, sixteen
// values in each, from the bias through every row to the products clamp(t[i]) * clamp(t[i + 64]) * w[i]: nothing
// is stored and loaded again. weightsW and weightsB are the output weights for White's and for Black's sums.
int64_t threat_leaf_128(const ThreatList& list, const int16_t* weightsW, const int16_t* weightsB) {
    const __m256i* bias = reinterpret_cast<const __m256i*>(net.threatBias.data());
    const int16_t* table = net.threatWeights.data();
    __m256i w0 = _mm256_loadu_si256(bias + 0), w1 = _mm256_loadu_si256(bias + 1);
    __m256i w2 = _mm256_loadu_si256(bias + 2), w3 = _mm256_loadu_si256(bias + 3);
    __m256i w4 = _mm256_loadu_si256(bias + 4), w5 = _mm256_loadu_si256(bias + 5);
    __m256i w6 = _mm256_loadu_si256(bias + 6), w7 = _mm256_loadu_si256(bias + 7);
    __m256i b0 = w0, b1 = w1, b2 = w2, b3 = w3, b4 = w4, b5 = w5, b6 = w6, b7 = w7;
    for (int k = 0; k < list.count; ++k) {
        const __m256i* pw = reinterpret_cast<const __m256i*>(table + size_t(list.rows[0][k]) * 128);
        const __m256i* pb = reinterpret_cast<const __m256i*>(table + size_t(list.rows[1][k]) * 128);
        w0 = _mm256_add_epi16(w0, _mm256_loadu_si256(pw + 0));
        w1 = _mm256_add_epi16(w1, _mm256_loadu_si256(pw + 1));
        w2 = _mm256_add_epi16(w2, _mm256_loadu_si256(pw + 2));
        w3 = _mm256_add_epi16(w3, _mm256_loadu_si256(pw + 3));
        w4 = _mm256_add_epi16(w4, _mm256_loadu_si256(pw + 4));
        w5 = _mm256_add_epi16(w5, _mm256_loadu_si256(pw + 5));
        w6 = _mm256_add_epi16(w6, _mm256_loadu_si256(pw + 6));
        w7 = _mm256_add_epi16(w7, _mm256_loadu_si256(pw + 7));
        b0 = _mm256_add_epi16(b0, _mm256_loadu_si256(pb + 0));
        b1 = _mm256_add_epi16(b1, _mm256_loadu_si256(pb + 1));
        b2 = _mm256_add_epi16(b2, _mm256_loadu_si256(pb + 2));
        b3 = _mm256_add_epi16(b3, _mm256_loadu_si256(pb + 3));
        b4 = _mm256_add_epi16(b4, _mm256_loadu_si256(pb + 4));
        b5 = _mm256_add_epi16(b5, _mm256_loadu_si256(pb + 5));
        b6 = _mm256_add_epi16(b6, _mm256_loadu_si256(pb + 6));
        b7 = _mm256_add_epi16(b7, _mm256_loadu_si256(pb + 7));
    }
    const __m256i lo = _mm256_setzero_si256(), hi = _mm256_set1_epi16(QA);
    // Sixteen pairs: x0 * w fits int16, and vpmaddwd adds its products with x1 two by two into int32.
    auto term = [&](__m256i x0, __m256i x1, const int16_t* w) {
        const __m256i v0 = _mm256_min_epi16(_mm256_max_epi16(x0, lo), hi);
        const __m256i v1 = _mm256_min_epi16(_mm256_max_epi16(x1, lo), hi);
        return _mm256_madd_epi16(_mm256_mullo_epi16(v0, _mm256_loadu_si256(reinterpret_cast<const __m256i*>(w))), v1);
    };
    const __m256i white = _mm256_add_epi32(_mm256_add_epi32(term(w0, w4, weightsW), term(w1, w5, weightsW + 16)),
                                           _mm256_add_epi32(term(w2, w6, weightsW + 32), term(w3, w7, weightsW + 48)));
    const __m256i black = _mm256_add_epi32(_mm256_add_epi32(term(b0, b4, weightsB), term(b1, b5, weightsB + 16)),
                                           _mm256_add_epi32(term(b2, b6, weightsB + 32), term(b3, b7, weightsB + 48)));
    return int64_t(sum_lanes(white)) + sum_lanes(black);
}
#endif

} // namespace

void NNUE::refresh(const Position& pos, int16_t* acc) {
    refresh_half(pos, WHITE, acc);
    refresh_half(pos, BLACK, acc + net.hidden);
    if (net.fullThreats)
        for (Color c : {WHITE, BLACK})
            refresh_threats(pos, c, acc + 2 * net.hidden + c * net.fullWidth);
}

void NNUE::apply(const int16_t* prev, int16_t* acc, const Delta& d, const Position& pos) {
    if (net.mirrored)
        apply_mirrored(prev, acc, d, pos);
    else
        apply_delta<false>(prev, acc, d, pos);
    if (net.fullThreats)
        apply_threats(prev + 2 * net.hidden, acc + 2 * net.hidden, d, pos);
#ifdef CHECK_ACC
    check(acc, d, pos);
#endif
}

int NNUE::evaluate(const Position& pos) {
    const int h = net.hidden;
    const int16_t* acc = pos.accumulator();
    Vector<int16_t> fresh;
    if (!acc) {
        fresh.resize(2 * size_t(h + net.fullWidth));
        refresh(pos, fresh.data());
        acc = fresh.data();
    }
    const int16_t* halves[2] = {acc + (pos.side_to_move() == WHITE ? 0 : h), acc + (pos.side_to_move() == WHITE ? h : 0)};

    // SCReLU: clamp to [0, QA] and square, so the sum carries QA * QA * QB; dividing by QA once
    // leaves QA * QB, the scale of the output bias. x * w fits int16 (255 * 128 at most, checked on
    // load), so x * (x * w) can be summed in int32 over chunks of 32 and then widened: the int16
    // products vectorize to twice the lanes of the plain x * x * w form, with the same result.
    if (net.mlp) {
        const int halfH = h / 2;
        const int pc = popcount(pos.pieces());
        const int ob = net.outBuckets > 1 ? std::clamp((pc - 2) / 4, 0, net.outBuckets - 1) : 0;
        alignas(32) uint8_t x[4096];
#if defined(__AVX2__)
        // Stockfish-style branchless NNZ index table: maps 8-bit non-zero mask to packed uint16 offsets.
        static const struct NnzTable {
            alignas(16) uint16_t idx[256][8];
            uint8_t cnt[256];
            NnzTable() {
                for (int m = 0; m < 256; ++m) {
                    int k = 0;
                    for (int b = 0; b < 8; ++b)
                        if (m & (1 << b))
                            idx[m][k++] = uint16_t(b);
                    for (int j = k; j < 8; ++j)
                        idx[m][j] = 0;
                    cnt[m] = uint8_t(k);
                }
            }
        } nnzTab;
        alignas(32) uint16_t nnzIdx[1024 + 8];
        int nnzCount = 0;
        const __m256i lo = _mm256_setzero_si256(), hi = _mm256_set1_epi16(QA);
        int chunkBase = 0;
        for (int half = 0; half < 2; ++half) {
            const int16_t* a0 = halves[half];
            const int16_t* a1 = a0 + halfH;
            uint8_t* dst = x + size_t(half) * halfH;
            for (int i = 0; i < halfH; i += 32) {
                __m256i v00 = _mm256_min_epi16(_mm256_max_epi16(_mm256_loadu_si256(reinterpret_cast<const __m256i*>(a0 + i)), lo), hi);
                __m256i v10 = _mm256_min_epi16(_mm256_max_epi16(_mm256_loadu_si256(reinterpret_cast<const __m256i*>(a1 + i)), lo), hi);
                __m256i v01 = _mm256_min_epi16(_mm256_max_epi16(_mm256_loadu_si256(reinterpret_cast<const __m256i*>(a0 + i + 16)), lo), hi);
                __m256i v11 = _mm256_min_epi16(_mm256_max_epi16(_mm256_loadu_si256(reinterpret_cast<const __m256i*>(a1 + i + 16)), lo), hi);
                __m256i p0 = _mm256_srli_epi16(_mm256_mullo_epi16(v00, v10), 9);
                __m256i p1 = _mm256_srli_epi16(_mm256_mullo_epi16(v01, v11), 9);
                __m256i packed = _mm256_permute4x64_epi64(_mm256_packus_epi16(p0, p1), 0xD8);
                _mm256_store_si256(reinterpret_cast<__m256i*>(dst + i), packed);
                int zmask = _mm256_movemask_ps(_mm256_castsi256_ps(_mm256_cmpeq_epi32(packed, lo)));
                int nz = (~zmask) & 0xFF;
                __m128i offs = _mm_add_epi16(_mm_load_si128(reinterpret_cast<const __m128i*>(nnzTab.idx[nz])),
                                             _mm_set1_epi16(int16_t(chunkBase)));
                _mm_storeu_si128(reinterpret_cast<__m128i*>(nnzIdx + nnzCount), offs);
                nnzCount += nnzTab.cnt[nz];
                chunkBase += 8;
            }
        }
        // 2x unrolled independent accumulator pairs eliminate vpdpbusd 5-cycle latency stall!
        __m256i acc0a = _mm256_setzero_si256(), acc1a = _mm256_setzero_si256();
        __m256i acc0b = _mm256_setzero_si256(), acc1b = _mm256_setzero_si256();
        const int8_t* wBase = &net.l1Weights[size_t(ob) * size_t(h) * 16];
        const int32_t* x4 = reinterpret_cast<const int32_t*>(x);
#if !defined(__AVXVNNI__)
        const __m256i ones = _mm256_set1_epi16(1);
#endif
        int k = 0;
        for (; k + 1 < nnzCount; k += 2) {
            int c0 = nnzIdx[k], c1 = nnzIdx[k + 1];
            __m256i xv0 = _mm256_set1_epi32(x4[c0]);
            __m256i xv1 = _mm256_set1_epi32(x4[c1]);
            const __m256i* wp0 = reinterpret_cast<const __m256i*>(wBase + size_t(c0) * 64);
            const __m256i* wp1 = reinterpret_cast<const __m256i*>(wBase + size_t(c1) * 64);
#if defined(__AVXVNNI__)
            acc0a = _mm256_dpbusd_avx_epi32(acc0a, xv0, _mm256_loadu_si256(wp0 + 0));
            acc1a = _mm256_dpbusd_avx_epi32(acc1a, xv0, _mm256_loadu_si256(wp0 + 1));
            acc0b = _mm256_dpbusd_avx_epi32(acc0b, xv1, _mm256_loadu_si256(wp1 + 0));
            acc1b = _mm256_dpbusd_avx_epi32(acc1b, xv1, _mm256_loadu_si256(wp1 + 1));
#else
            acc0a = _mm256_add_epi32(acc0a, _mm256_madd_epi16(_mm256_maddubs_epi16(xv0, _mm256_loadu_si256(wp0 + 0)), ones));
            acc1a = _mm256_add_epi32(acc1a, _mm256_madd_epi16(_mm256_maddubs_epi16(xv0, _mm256_loadu_si256(wp0 + 1)), ones));
            acc0b = _mm256_add_epi32(acc0b, _mm256_madd_epi16(_mm256_maddubs_epi16(xv1, _mm256_loadu_si256(wp1 + 0)), ones));
            acc1b = _mm256_add_epi32(acc1b, _mm256_madd_epi16(_mm256_maddubs_epi16(xv1, _mm256_loadu_si256(wp1 + 1)), ones));
#endif
        }
        if (k < nnzCount) {
            int c0 = nnzIdx[k];
            __m256i xv0 = _mm256_set1_epi32(x4[c0]);
            const __m256i* wp0 = reinterpret_cast<const __m256i*>(wBase + size_t(c0) * 64);
#if defined(__AVXVNNI__)
            acc0a = _mm256_dpbusd_avx_epi32(acc0a, xv0, _mm256_loadu_si256(wp0 + 0));
            acc1a = _mm256_dpbusd_avx_epi32(acc1a, xv0, _mm256_loadu_si256(wp0 + 1));
#else
            acc0a = _mm256_add_epi32(acc0a, _mm256_madd_epi16(_mm256_maddubs_epi16(xv0, _mm256_loadu_si256(wp0 + 0)), ones));
            acc1a = _mm256_add_epi32(acc1a, _mm256_madd_epi16(_mm256_maddubs_epi16(xv0, _mm256_loadu_si256(wp0 + 1)), ones));
#endif
        }
        acc0a = _mm256_add_epi32(acc0a, acc0b);
        acc1a = _mm256_add_epi32(acc1a, acc1b);
        alignas(32) int32_t l1i[16];
        _mm256_store_si256(reinterpret_cast<__m256i*>(l1i + 0), acc0a);
        _mm256_store_si256(reinterpret_cast<__m256i*>(l1i + 8), acc1a);

        constexpr float L1Scale = 1.0f / (127.0f * 64.0f);
        const float* b1 = &net.l1Bias[size_t(ob) * 16];
        float h1[15];
        for (int o = 0; o < 15; ++o) {
            float v = std::clamp(float(l1i[o]) * L1Scale + b1[o], 0.0f, 1.0f);
            h1[o] = v * v;
        }
        float skip = float(l1i[15]) * L1Scale + b1[15];

        // 4-YMM AVX2 FMA for L2 (15 -> 32) + L3 (32 -> 1)
        const float* w2 = &net.l2Weights[size_t(ob) * 15 * 32];
        const float* b2 = &net.l2Bias[size_t(ob) * 32];
        const float* w3 = &net.l3Weights[size_t(ob) * 32];
        __m256 s0 = _mm256_loadu_ps(b2 + 0);
        __m256 s1 = _mm256_loadu_ps(b2 + 8);
        __m256 s2 = _mm256_loadu_ps(b2 + 16);
        __m256 s3 = _mm256_loadu_ps(b2 + 24);
        for (int o = 0; o < 15; ++o) {
            if (h1[o] == 0.0f)
                continue;
            __m256 hv = _mm256_set1_ps(h1[o]);
            const float* w2o = w2 + size_t(o) * 32;
            s0 = _mm256_fmadd_ps(hv, _mm256_loadu_ps(w2o + 0), s0);
            s1 = _mm256_fmadd_ps(hv, _mm256_loadu_ps(w2o + 8), s1);
            s2 = _mm256_fmadd_ps(hv, _mm256_loadu_ps(w2o + 16), s2);
            s3 = _mm256_fmadd_ps(hv, _mm256_loadu_ps(w2o + 24), s3);
        }
        const __m256 f0 = _mm256_setzero_ps(), f1 = _mm256_set1_ps(1.0f);
        auto screlu_ps = [&](__m256 v) {
            v = _mm256_min_ps(_mm256_max_ps(v, f0), f1);
            return _mm256_mul_ps(v, v);
        };
        __m256 accf = _mm256_mul_ps(screlu_ps(s0), _mm256_loadu_ps(w3 + 0));
        accf = _mm256_fmadd_ps(screlu_ps(s1), _mm256_loadu_ps(w3 + 8), accf);
        accf = _mm256_fmadd_ps(screlu_ps(s2), _mm256_loadu_ps(w3 + 16), accf);
        accf = _mm256_fmadd_ps(screlu_ps(s3), _mm256_loadu_ps(w3 + 24), accf);
        __m128 hi4 = _mm256_extractf128_ps(accf, 1);
        __m128 lo4 = _mm256_castps256_ps128(accf);
        __m128 sum4 = _mm_add_ps(lo4, hi4);
        sum4 = _mm_add_ps(sum4, _mm_movehl_ps(sum4, sum4));
        sum4 = _mm_add_ss(sum4, _mm_shuffle_ps(sum4, sum4, 1));
        float out = skip + net.l3Bias[ob] + _mm_cvtss_f32(sum4);
        return int(out * float(Scale));
#else
        for (int half = 0; half < 2; ++half) {
            const int16_t* a0 = halves[half];
            const int16_t* a1 = a0 + halfH;
            uint8_t* dst = x + size_t(half) * halfH;
            for (int i = 0; i < halfH; ++i) {
                int v0 = std::clamp<int>(a0[i], 0, QA);
                int v1 = std::clamp<int>(a1[i], 0, QA);
                dst[i] = uint8_t((v0 * v1) >> 9);
            }
        }
        int32_t l1i[16] = {};
        const int8_t* wBase = &net.l1Weights[size_t(ob) * size_t(h) * 16];
        for (int c = 0; c < h / 4; ++c) {
            const uint8_t* xc = x + c * 4;
            if ((xc[0] | xc[1] | xc[2] | xc[3]) == 0)
                continue;
            const int8_t* wc = wBase + size_t(c) * 64;
            for (int o = 0; o < 16; ++o)
                l1i[o] += int(xc[0]) * wc[o * 4 + 0] + int(xc[1]) * wc[o * 4 + 1]
                        + int(xc[2]) * wc[o * 4 + 2] + int(xc[3]) * wc[o * 4 + 3];
        }
        constexpr float L1Scale = 1.0f / (127.0f * 64.0f);
        const float* b1 = &net.l1Bias[size_t(ob) * 16];
        float h1[15];
        for (int o = 0; o < 15; ++o) {
            float v = std::clamp(float(l1i[o]) * L1Scale + b1[o], 0.0f, 1.0f);
            h1[o] = v * v;
        }
        float skip = float(l1i[15]) * L1Scale + b1[15];
        const float* w2 = &net.l2Weights[size_t(ob) * 15 * 32];
        const float* b2 = &net.l2Bias[size_t(ob) * 32];
        const float* w3 = &net.l3Weights[size_t(ob) * 32];
        float out = skip + net.l3Bias[ob];
        for (int j = 0; j < 32; ++j) {
            float s = b2[j];
            for (int o = 0; o < 15; ++o)
                s += w2[size_t(o) * 32 + j] * h1[o];
            float v = std::clamp(s, 0.0f, 1.0f);
            out += w3[j] * (v * v);
        }
        return int(out * float(Scale));
#endif
    }

    if (net.pairwise) {
        const int halfH = h / 2;
        const int ht = net.threatHidden;
        const int halfHt = ht / 2;
        const int halfTotal = halfH + halfHt;
        const int pc = popcount(pos.pieces());
        const int ob = net.outBuckets > 1 ? std::clamp((pc - 2) / 4, 0, net.outBuckets - 1) : 0;
        const int16_t* owBase = &net.outWeights[size_t(ob) * size_t(h + ht)];

        // The threat stream (CSNT) is not kept from ply to ply: every evaluation lists the position's threat
        // features and sums their rows.
        const Color stm = pos.side_to_move();
        int64_t sum = 0;
#if !defined(__AVX2__)
        // The full threat inputs join the units they feed here; the AVX2 code joins them inside its own sum.
        alignas(64) int16_t withThreats[2][4096];
        for (int half = 0; net.fullThreats && half < 2; ++half) {
            const int16_t* t = acc + 2 * h + ((stm == WHITE) == (half == 0) ? 0 : net.fullWidth);
            const int halfT = net.fullWidth / 2;
            std::copy(halves[half], halves[half] + h, withThreats[half]);
            for (int side = 0; side < 2; ++side)
                for (int i = 0; i < halfT; ++i)
                    withThreats[half][side * halfH + i] = int16_t(withThreats[half][side * halfH + i] + t[side * halfT + i]);
            halves[half] = withThreats[half];
        }
#endif
#if defined(__AVX2__)
        const __m256i lo = _mm256_setzero_si256(), hi = _mm256_set1_epi16(QA);
        auto pw_term = [&](const int16_t* x0, const int16_t* x1, const int16_t* w, int i, __m256i acc) {
            __m256i v0 = _mm256_min_epi16(_mm256_max_epi16(_mm256_loadu_si256(reinterpret_cast<const __m256i*>(x0 + i)), lo), hi);
            __m256i v1 = _mm256_min_epi16(_mm256_max_epi16(_mm256_loadu_si256(reinterpret_cast<const __m256i*>(x1 + i)), lo), hi);
            __m256i vw = _mm256_mullo_epi16(v0, _mm256_loadu_si256(reinterpret_cast<const __m256i*>(w + i)));
#if defined(__AVXVNNI__)
            return _mm256_dpwssd_avx_epi32(acc, vw, v1);
#else
            return _mm256_add_epi32(acc, _mm256_madd_epi16(vw, v1));
#endif
        };
        // The sum of clamp(x0[i]) * clamp(x1[i]) * w[i] over i < pairs, in blocks whose int32 lanes cannot overflow.
        auto pw_sum = [&](const int16_t* x0, const int16_t* x1, const int16_t* w, int pairs) {
            int64_t total = 0;
            for (int b = 0; b < pairs; b += 128) {
                __m256i a0 = _mm256_setzero_si256(), a1 = a0, a2 = a0, a3 = a0;
                int i = b;
                const int end = std::min(pairs, b + 128);
                for (; i + 64 <= end; i += 64) {
                    a0 = pw_term(x0, x1, w, i, a0);
                    a1 = pw_term(x0, x1, w, i + 16, a1);
                    a2 = pw_term(x0, x1, w, i + 32, a2);
                    a3 = pw_term(x0, x1, w, i + 48, a3);
                }
                for (; i < end; i += 16)
                    a0 = pw_term(x0, x1, w, i, a0);
                total += sum_lanes(_mm256_add_epi32(_mm256_add_epi32(a0, a1), _mm256_add_epi32(a2, a3)));
            }
            return total;
        };
        // The features are listed before the board's products are taken and their rows summed after them.
        // Prefetching the rows as they are listed did not help (0.982 of this speed in one run of 30 rounds).
        ThreatList threats;
        if (ht > 0)
            threat_features(pos, threats);
        // The units threats feed: their board and threat parts are added before the clamp.
        const int halfT = net.fullWidth / 2;
        alignas(64) int16_t joined[2][4096];
        for (int half = 0; net.fullThreats && half < 2; ++half) {
            const int16_t* t = acc + 2 * h + ((stm == WHITE) == (half == 0) ? 0 : net.fullWidth);
            for (int side = 0; side < 2; ++side)
                for (int i = 0; i < halfT; i += 16)
                    _mm256_store_si256(reinterpret_cast<__m256i*>(joined[half] + side * halfT + i),
                                       _mm256_add_epi16(_mm256_load_si256(reinterpret_cast<const __m256i*>(halves[half] + side * halfH + i)),
                                                        _mm256_load_si256(reinterpret_cast<const __m256i*>(t + side * halfT + i))));
        }
        for (int half = 0; half < 2; ++half)
        {
            const int16_t* w = owBase + size_t(half) * halfTotal;
            if (halfT)
                sum += pw_sum(joined[half], joined[half] + halfT, w, halfT);
            sum += pw_sum(halves[half] + halfT, halves[half] + halfH + halfT, w + halfT, halfH - halfT);
        }
        // Each half's threat weights follow its own; the side to move has the first half.
        const int16_t* twWhite = owBase + size_t(stm == WHITE ? 0 : 1) * halfTotal + halfH;
        const int16_t* twBlack = owBase + size_t(stm == WHITE ? 1 : 0) * halfTotal + halfH;
        int64_t threatSum = 0;
        if (ht == 128)
            threatSum = threat_leaf_128(threats, twWhite, twBlack);
        else if (ht > 0) {
            alignas(32) int16_t threatBuf[2][MaxThreatHidden];
            threat_accumulate(threats, threatBuf);
            threatSum = pw_sum(threatBuf[0], threatBuf[0] + halfHt, twWhite, halfHt)
                      + pw_sum(threatBuf[1], threatBuf[1] + halfHt, twBlack, halfHt);
        }
        sum += threatSum;
#ifdef CHECK_ACC
        if (ht > 0) {
            ThreatList ordered;
            threat_features(pos, ordered, true);
            alignas(32) int16_t threatBuf[2][MaxThreatHidden];
            threat_accumulate(ordered, threatBuf);
            if (threatSum != pw_sum(threatBuf[0], threatBuf[0] + halfHt, twWhite, halfHt)
                           + pw_sum(threatBuf[1], threatBuf[1] + halfHt, twBlack, halfHt)) {
                std::fprintf(stderr, "threat term differs from the decoder's order in %s\n", pos.fen().c_str());
                std::abort();
            }
            ++checkedThreats;
        }
#endif
#elif defined(__SSE2__)
        // Without AVX2 the compiler does not vectorise the generic loops below: every clamp becomes conditional jumps
        // on the data, about 150 mispredicted branches an evaluation. Here the same sums are taken eight pairs at a
        // time, as the AVX2 code above takes them sixteen at a time: x0 * w fits int16, and pmaddwd adds its products
        // with x1 two by two into int32. A block of 128 pairs stays inside int32 (at most 128 * 255 * 128 * 255).
        const __m128i lo = _mm_setzero_si128(), hi = _mm_set1_epi16(QA);
        auto pw_term = [&](const int16_t* x0, const int16_t* x1, const int16_t* w, int i, __m128i acc) {
            const __m128i v0 = _mm_min_epi16(_mm_max_epi16(_mm_loadu_si128(reinterpret_cast<const __m128i*>(x0 + i)), lo), hi);
            const __m128i v1 = _mm_min_epi16(_mm_max_epi16(_mm_loadu_si128(reinterpret_cast<const __m128i*>(x1 + i)), lo), hi);
            const __m128i vw = _mm_mullo_epi16(v0, _mm_loadu_si128(reinterpret_cast<const __m128i*>(w + i)));
            return _mm_add_epi32(acc, _mm_madd_epi16(vw, v1));
        };
        // The sum of clamp(x0[i]) * clamp(x1[i]) * w[i] over i < pairs. Half a loaded width is a multiple of 8.
        auto pw_sum = [&](const int16_t* x0, const int16_t* x1, const int16_t* w, int pairs) {
            int64_t total = 0;
            for (int b = 0; b < pairs; b += 128) {
                __m128i a0 = _mm_setzero_si128(), a1 = a0, a2 = a0, a3 = a0;
                int i = b;
                const int end = std::min(pairs, b + 128);
                for (; i + 32 <= end; i += 32) {
                    a0 = pw_term(x0, x1, w, i, a0);
                    a1 = pw_term(x0, x1, w, i + 8, a1);
                    a2 = pw_term(x0, x1, w, i + 16, a2);
                    a3 = pw_term(x0, x1, w, i + 24, a3);
                }
                for (; i < end; i += 8)
                    a0 = pw_term(x0, x1, w, i, a0);
                __m128i s = _mm_add_epi32(_mm_add_epi32(a0, a1), _mm_add_epi32(a2, a3));
                s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0x4E));
                s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0xB1));
                total += _mm_cvtsi128_si32(s);
            }
            return total;
        };
        alignas(32) int16_t threatBuf[2][MaxThreatHidden];
        if (ht > 0) {
            ThreatList threats;
            threat_features(pos, threats);
            threat_accumulate(threats, threatBuf);
        }
        for (int half = 0; half < 2; ++half) {
            const int16_t* w = owBase + size_t(half) * halfTotal;
            sum += pw_sum(halves[half], halves[half] + halfH, w, halfH);
            // Each half's threat weights follow its own; the side to move has the first half.
            if (ht > 0) {
                const int16_t* tx = threatBuf[(stm == WHITE) == (half == 0) ? 0 : 1];
                sum += pw_sum(tx, tx + halfHt, w + halfH, halfHt);
            }
        }
#else
        alignas(32) int16_t threatBuf[2][MaxThreatHidden];
        const int16_t* tHalves[2] = {nullptr, nullptr};
        if (ht > 0) {
            ThreatList threats;
            threat_features(pos, threats);
            threat_accumulate(threats, threatBuf);
            tHalves[0] = threatBuf[stm == WHITE ? 0 : 1];
            tHalves[1] = threatBuf[stm == WHITE ? 1 : 0];
        }
        for (int half = 0; half < 2; ++half) {
            const int16_t* x0 = halves[half];
            const int16_t* x1 = x0 + halfH;
            const int16_t* w = owBase + size_t(half) * halfTotal;
            for (int c = 0; c < halfH; c += 32) {
                int32_t chunk = 0;
                for (int i = c; i < c + 32; ++i) {
                    int16_t v0 = std::clamp<int16_t>(x0[i], 0, QA);
                    int16_t v1 = std::clamp<int16_t>(x1[i], 0, QA);
                    chunk += int32_t(int16_t(v0 * w[i])) * v1;
                }
                sum += chunk;
            }
            if (ht > 0) {
                const int16_t* tx0 = tHalves[half];
                const int16_t* tx1 = tx0 + halfHt;
                const int16_t* tw = owBase + size_t(half) * halfTotal + halfH;
                for (int c = 0; c < halfHt; c += 32) {
                    int32_t chunk = 0;
                    for (int i = c; i < c + 32 && i < halfHt; ++i) {
                        int16_t v0 = std::clamp<int16_t>(tx0[i], 0, QA);
                        int16_t v1 = std::clamp<int16_t>(tx1[i], 0, QA);
                        chunk += int32_t(int16_t(v0 * tw[i])) * v1;
                    }
                    sum += chunk;
                }
            }
        }
#endif
        sum = sum / QA + net.outBias[ob];
        return int(sum * Scale / (QA * QB));
    }

    int64_t sum = 0;
#if defined(__AVX2__)
    // The same integer sum, vectorized by hand: v * w with vpmullw, then (v * w) * v added in pairs
    // into int32 lanes with vpmaddwd (vpdpwssd with AVX-VNNI). A product is at most 255 * 32640, so
    // a block of 256 values sums to under 2^31 in int32 before it is widened. Four accumulators keep
    // four independent chains in flight; with one, each vpdpwssd waited for the previous.
    const __m256i lo = _mm256_setzero_si256(), hi = _mm256_set1_epi16(QA);
    auto term = [&](const int16_t* x, const int16_t* w, int i, __m256i acc) {
        __m256i xv = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(x + i));
        __m256i v = _mm256_min_epi16(_mm256_max_epi16(xv, lo), hi);
        __m256i vw = _mm256_mullo_epi16(v, _mm256_loadu_si256(reinterpret_cast<const __m256i*>(w + i)));
#if defined(__AVXVNNI__)
        return _mm256_dpwssd_avx_epi32(acc, vw, v);
#else
        return _mm256_add_epi32(acc, _mm256_madd_epi16(vw, v));
#endif
    };
    for (int half = 0; half < 2; ++half) {
        const int16_t* x = halves[half];
        const int16_t* w = &net.outWeights[size_t(half) * h];
        for (int b = 0; b < h; b += 256) {
            __m256i a0 = _mm256_setzero_si256(), a1 = a0, a2 = a0, a3 = a0;
            int i = b;
            const int end = std::min(h, b + 256);
            for (; i + 64 <= end; i += 64) {
                a0 = term(x, w, i, a0);
                a1 = term(x, w, i + 16, a1);
                a2 = term(x, w, i + 32, a2);
                a3 = term(x, w, i + 48, a3);
            }
            for (; i < end; i += 16)
                a0 = term(x, w, i, a0);
            __m256i lanes = _mm256_add_epi32(_mm256_add_epi32(a0, a1), _mm256_add_epi32(a2, a3));
            __m128i s = _mm_add_epi32(_mm256_castsi256_si128(lanes), _mm256_extracti128_si256(lanes, 1));
            s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0x4E));
            s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0xB1));
            sum += _mm_cvtsi128_si32(s);
        }
    }
#else
    for (int half = 0; half < 2; ++half) {
        const int16_t* x = halves[half];
        const int16_t* w = &net.outWeights[size_t(half) * h];
        for (int c = 0; c < h; c += 32) {
            int32_t chunk = 0;
            for (int i = c; i < c + 32; ++i) {
                int16_t v = std::clamp<int16_t>(x[i], 0, QA);
                chunk += int32_t(int16_t(v * w[i])) * v;
            }
            sum += chunk;
        }
    }
#endif
    sum = sum / QA + net.outBias[0];
    return int(sum * Scale / (QA * QB));
}
