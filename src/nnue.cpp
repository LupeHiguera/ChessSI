#include "nnue.h"

#include <algorithm>
#include <atomic>
#include <cmath>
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
constexpr int MaxHidden = 4096, MaxThreatHidden = 512;
constexpr int Scale = 400;
constexpr int QA = 255, QB = 64;
// CSNW head input: (a * b + 64) >> 7 for a and b in 0..QA, so 0..WideMax; WideMax times an output's |weights| fits int32.
constexpr int WideShift = 7, WideMax = (QA * QA + (1 << (WideShift - 1))) >> WideShift;

// File layout written by nnue/train.py, all little-endian.
struct Network {
    int hidden = 0;
    bool mirrored = false;            // every magic but "CSNN"
    bool pairwise = false;            // magic "CSNO", "CSNT" or a head: pairwise clamp(a[i]) * clamp(a[i + H/2])
    bool mlp = false;                 // magic "CSNL", "CSNH" or "CSNW": pairwise products -> L1(16) -> L2(32) -> L3(1) + skip
    bool wideL1 = false;              // "CSNW": int16 products and L1 weights; "CSNL"/"CSNH": uint8 products, int8 weights
    int numBuckets = 1;               // 1 for CSNN/CSNM, 1..MaxKingBuckets for the others
    int outBuckets = 1;               // 1 for CSNN/CSNM/CSNK, 1..MaxOutBuckets for the others
    int l1Size = 0;                   // 16 for the heads (15 nonlinear + 1 direct skip)
    int l2Size = 0;                   // 32 for the heads
    float l1Dequant = 0;              // L1's int32 sum times this is the float model's L1 output before its bias
    int threatHidden = 0;             // CSNT/CSNH (CSNW optional): width of the leaf-only threat stream (128)
    int threatVocab = 0;              // CSNT/CSNH (CSNW optional): 3072 or 6144
    uint8_t bucketMap[32] = {};       // mirrored king square (rank * 4 + file_0..3) -> bucket
    NNUE::Vector<int16_t> ftWeights;  // [numBuckets * Inputs][hidden]
    NNUE::Vector<int16_t> ftBias;     // [hidden]
    NNUE::Vector<int16_t> threatWeights; // [threatVocab * threatHidden] (CSNT, CSNH, CSNW)
    NNUE::Vector<int16_t> threatBias;   // [threatHidden] (CSNT, CSNH, CSNW)
    NNUE::Vector<int16_t> outWeights; // [outBuckets * (pairwise ? hidden + threatHidden : 2 * hidden)] (non-MLP)
    NNUE::Vector<int32_t> outBias;    // [outBuckets] (non-MLP)
    // MLP head weights. The head's input per perspective is the H/2 board products, then (CSNH, CSNW) the
    // threatHidden/2 threat products; side to move first. L1 is stored [OB][inputs/4][16][4] for vpdpbusd and the
    // NNZ skip, or for CSNW [OB][inputs/2][16][2] for vpdpwssd.
    NNUE::Vector<int8_t> l1Weights;   // [outBuckets * (hidden + threatHidden) * 16] (CSNL, CSNH)
    NNUE::Vector<int16_t> l1Wide;     // [outBuckets * (hidden + threatHidden) * 16] (CSNW)
    NNUE::Vector<float> l1Bias;       // [outBuckets * 16]
    NNUE::Vector<float> l2Weights;    // [outBuckets * 15 * 32] (transposed at load for AVX2 FMA)
    NNUE::Vector<float> l2Bias;       // [outBuckets * 32]
    NNUE::Vector<float> l3Weights;    // [outBuckets * 32]
    NNUE::Vector<float> l3Bias;       // [outBuckets]
};

Network net;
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
    bool isPairOut = std::memcmp(magic, "CSNO", 4) == 0;
    bool isMlp = std::memcmp(magic, "CSNL", 4) == 0;
    bool isThreat = std::memcmp(magic, "CSNT", 4) == 0;
    bool isHead = std::memcmp(magic, "CSNH", 4) == 0; // CSNL's head with CSNT's threat stream in its input
    bool isWide = std::memcmp(magic, "CSNW", 4) == 0; // CSNH with int16 L1; its threat stream may be absent
    const bool mlp = isMlp || isHead || isWide;
    if ((!isPlain && !isMirrored && !isKing && !isPairOut && !mlp && !isThreat) || !read(data, size, pos, &n.hidden, 1) || n.hidden <= 0
        || n.hidden > MaxHidden || n.hidden % 32 != 0)
        return false;
    if ((isPairOut || mlp || isThreat) && n.hidden % 64 != 0)
        return false;
    n.mirrored = !isPlain;
    n.pairwise = isPairOut || mlp || isThreat;
    n.mlp = mlp;
    n.wideL1 = isWide;
    int l1Scale = 0; // CSNW: the L1 weights are round(w * l1Scale)
    if (!isPlain && !isMirrored) {
        if (!read(data, size, pos, &n.numBuckets, 1) || n.numBuckets <= 0 || n.numBuckets > MaxKingBuckets)
            return false;
        if (n.pairwise && (!read(data, size, pos, &n.outBuckets, 1) || n.outBuckets <= 0 || n.outBuckets > MaxOutBuckets))
            return false;
        if (mlp) {
            if (!read(data, size, pos, &n.l1Size, 1) || !read(data, size, pos, &n.l2Size, 1)
                || n.l1Size != 16 || n.l2Size != 32)
                return false;
        }
        if (isThreat || isHead || isWide) {
            // The head packs its input 32 values at a time, so a CSNH or CSNW stream's half must be a multiple of 32.
            if (!read(data, size, pos, &n.threatHidden, 1) || !read(data, size, pos, &n.threatVocab, 1))
                return false;
            const bool none = isWide && n.threatHidden == 0 && n.threatVocab == 0;
            if (!none && (n.threatHidden <= 0 || n.threatHidden > MaxThreatHidden || n.threatHidden % (mlp ? 64 : 32) != 0
                          || (n.threatVocab != 3072 && n.threatVocab != 6144)))
                return false;
        }
        if (isWide && (!read(data, size, pos, &l1Scale, 1) || l1Scale <= 0 || l1Scale > 32768))
            return false;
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
    if (n.threatHidden > 0) {
        n.threatWeights.resize(size_t(n.threatVocab) * n.threatHidden);
        n.threatBias.resize(n.threatHidden);
        if (!read(data, size, pos, n.threatWeights.data(), n.threatWeights.size())
            || !read(data, size, pos, n.threatBias.data(), n.threatBias.size()))
            return false;
    }
    if (mlp) {
        const size_t inputs = size_t(n.hidden + n.threatHidden);
        if (isWide) {
            // Products are at most WideMax, so an output whose |weights| sum to S fits int32 while WideMax * S does.
            n.l1Wide.resize(size_t(n.outBuckets) * inputs * 16);
            if (!read(data, size, pos, n.l1Wide.data(), n.l1Wide.size()))
                return false;
            for (int ob = 0; ob < n.outBuckets; ++ob)
                for (int o = 0; o < 16; ++o) {
                    int64_t s = 0;
                    for (size_t c = 0; c < inputs / 2; ++c)
                        for (int j = 0; j < 2; ++j)
                            s += std::abs(int(n.l1Wide[((size_t(ob) * inputs / 2 + c) * 16 + o) * 2 + j]));
                    if (s * WideMax > INT32_MAX)
                        return false;
                }
            n.l1Dequant = float(double(1 << WideShift) / (double(QA * QA) * l1Scale));
        } else {
            n.l1Weights.resize(size_t(n.outBuckets) * inputs * 16);
            if (!read(data, size, pos, n.l1Weights.data(), n.l1Weights.size()))
                return false;
            n.l1Dequant = 1.0f / (127.0f * 64.0f);
        }
        n.l1Bias.resize(size_t(n.outBuckets) * 16);
        n.l2Weights.resize(size_t(n.outBuckets) * 32 * 15);
        n.l2Bias.resize(size_t(n.outBuckets) * 32);
        n.l3Weights.resize(size_t(n.outBuckets) * 32);
        n.l3Bias.resize(size_t(n.outBuckets));
        std::vector<float> l2Raw(size_t(n.outBuckets) * 32 * 15);
        if (!read(data, size, pos, n.l1Bias.data(), n.l1Bias.size())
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
    return net.hidden;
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

#ifdef CHECK_ACC
// With -DCHECK_ACC added to CXXFLAGS, every updated accumulator is compared with one built from scratch, and the
// counts print at exit, so a run shows how many updates it checked and how many halves were rebuilt.
std::atomic<uint64_t> checkedUpdates{0}, checkedRebuilds{0};
struct CheckReport {
    ~CheckReport() {
        std::fprintf(stderr, "accumulator check: %llu updates, %llu half rebuilds, all equal to a full refresh\n",
                     (unsigned long long)checkedUpdates, (unsigned long long)checkedRebuilds);
    }
} checkReport;

void check(const int16_t* acc, const NNUE::Delta& d, const Position& pos) {
    const int h = net.hidden;
    std::vector<int16_t> fresh(2 * size_t(h));
    for (int persp = 0; persp < 2; ++persp) {
        refresh_half(pos, Color(persp), fresh.data() + persp * h);
        checkedRebuilds += net.mirrored && reoriented(d, pos, Color(persp));
    }
    if (!std::equal(fresh.begin(), fresh.end(), acc)) {
        std::fprintf(stderr, "accumulator differs from a full refresh after a move to %s\n", pos.fen().c_str());
        std::abort();
    }
    ++checkedUpdates;
}
#endif

// The threat stream's two halves from scratch (CSNT, CSNH): [0] from White's side, [1] from Black's. Each is the
// bias plus the rows of at most 32 threat features, with the same priority order as the trainer's decoder.
void threat_accumulate(const Position& pos, int16_t (&threatBuf)[2][MaxThreatHidden]) {
    const int ht = net.threatHidden;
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
#if defined(__AVX2__)
    if (ht == 128) {
        const __m256i* bp = reinterpret_cast<const __m256i*>(net.threatBias.data());
        __m256i w0 = _mm256_loadu_si256(bp + 0), w1 = _mm256_loadu_si256(bp + 1);
        __m256i w2 = _mm256_loadu_si256(bp + 2), w3 = _mm256_loadu_si256(bp + 3);
        __m256i w4 = _mm256_loadu_si256(bp + 4), w5 = _mm256_loadu_si256(bp + 5);
        __m256i w6 = _mm256_loadu_si256(bp + 6), w7 = _mm256_loadu_si256(bp + 7);
        __m256i b0 = w0, b1 = w1, b2 = w2, b3 = w3, b4 = w4, b5 = w5, b6 = w6, b7 = w7;
        int tCnt = 0;
        for (int pIdx = 0; pIdx < nChan && tCnt < 32; ++pIdx) {
            int tt = tType[pIdx];
            for (int c = 0; c < 2 && tCnt < 32; ++c) {
                for (Bitboard b = masks[pIdx][c]; b && tCnt < 32;) {
                    Square sq = pop_lsb(b);
                    int pt = int(type_of(pos.piece_on(sq)));
                    int fW = ((tt * 2 + (c == 0 ? 0 : 1)) * 6 + pt) * 64 + (sq ^ orientW);
                    int fB = ((tt * 2 + (c == 1 ? 0 : 1)) * 6 + pt) * 64 + (sq ^ orientB);
                    const __m256i* pw = reinterpret_cast<const __m256i*>(&net.threatWeights[size_t(fW) * 128]);
                    const __m256i* pb = reinterpret_cast<const __m256i*>(&net.threatWeights[size_t(fB) * 128]);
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
                    ++tCnt;
                }
            }
        }
        __m256i* dw = reinterpret_cast<__m256i*>(threatBuf[0]);
        __m256i* db = reinterpret_cast<__m256i*>(threatBuf[1]);
        _mm256_store_si256(dw + 0, w0); _mm256_store_si256(dw + 1, w1);
        _mm256_store_si256(dw + 2, w2); _mm256_store_si256(dw + 3, w3);
        _mm256_store_si256(dw + 4, w4); _mm256_store_si256(dw + 5, w5);
        _mm256_store_si256(dw + 6, w6); _mm256_store_si256(dw + 7, w7);
        _mm256_store_si256(db + 0, b0); _mm256_store_si256(db + 1, b1);
        _mm256_store_si256(db + 2, b2); _mm256_store_si256(db + 3, b3);
        _mm256_store_si256(db + 4, b4); _mm256_store_si256(db + 5, b5);
        _mm256_store_si256(db + 6, b6); _mm256_store_si256(db + 7, b7);
    } else
#endif
    {
        std::memcpy(threatBuf[0], net.threatBias.data(), size_t(ht) * sizeof(int16_t));
        std::memcpy(threatBuf[1], net.threatBias.data(), size_t(ht) * sizeof(int16_t));
        int tCnt = 0;
        for (int pIdx = 0; pIdx < nChan && tCnt < 32; ++pIdx) {
            int tt = tType[pIdx];
            for (int c = 0; c < 2 && tCnt < 32; ++c) {
                for (Bitboard b = masks[pIdx][c]; b && tCnt < 32;) {
                    Square sq = pop_lsb(b);
                    int pt = int(type_of(pos.piece_on(sq)));
                    int fW = ((tt * 2 + (c == 0 ? 0 : 1)) * 6 + pt) * 64 + (sq ^ orientW);
                    int fB = ((tt * 2 + (c == 1 ? 0 : 1)) * 6 + pt) * 64 + (sq ^ orientB);
                    const int16_t* wW = &net.threatWeights[size_t(fW) * ht];
                    const int16_t* wB = &net.threatWeights[size_t(fB) * ht];
                    int i = 0;
#if defined(__AVX2__)
                    for (; i + 16 <= ht; i += 16) {
                        __m256i aW = _mm256_load_si256(reinterpret_cast<const __m256i*>(threatBuf[0] + i));
                        __m256i aB = _mm256_load_si256(reinterpret_cast<const __m256i*>(threatBuf[1] + i));
                        aW = _mm256_add_epi16(aW, _mm256_loadu_si256(reinterpret_cast<const __m256i*>(wW + i)));
                        aB = _mm256_add_epi16(aB, _mm256_loadu_si256(reinterpret_cast<const __m256i*>(wB + i)));
                        _mm256_store_si256(reinterpret_cast<__m256i*>(threatBuf[0] + i), aW);
                        _mm256_store_si256(reinterpret_cast<__m256i*>(threatBuf[1] + i), aB);
                    }
#endif
                    for (; i < ht; ++i) {
                        threatBuf[0][i] = int16_t(threatBuf[0][i] + wW[i]);
                        threatBuf[1][i] = int16_t(threatBuf[1][i] + wB[i]);
                    }
                    ++tCnt;
                }
            }
        }
    }
}

#if defined(__AVX2__)
// Branchless NNZ listing, as in Stockfish: an 8-bit mask of non-zero blocks -> the indices of its set bits.
const struct NnzTable {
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
#endif

// The head's first layer for CSNL and CSNH: the products (a * b) >> 9, 0..127, as uint8 times int8 weights, summed
// over the non-zero 4-byte blocks. l1i receives the 16 int32 sums.
void l1_narrow(const int16_t* const halves[2], const int16_t* const tHalves[2], int ob, int32_t* l1i) {
    const int halfH = net.hidden / 2, halfHt = net.threatHidden / 2;
    const int halfIn = halfH + halfHt; // one perspective's share of the head's input
    alignas(32) uint8_t x[MaxHidden + MaxThreatHidden];
#if defined(__AVX2__)
    alignas(32) uint16_t nnzIdx[(MaxHidden + MaxThreatHidden) / 4 + 8];
    int nnzCount = 0;
    const __m256i lo = _mm256_setzero_si256(), hi = _mm256_set1_epi16(QA);
    // dst[i] = clamp(a0[i]) * clamp(a0[n + i]) >> 9 for i < n (a multiple of 32), and the indices of dst's
    // non-zero 4-byte blocks within x appended to nnzIdx.
    auto pack = [&](const int16_t* a0, int n, uint8_t* dst) {
        const int16_t* a1 = a0 + n;
        for (int i = 0; i < n; i += 32) {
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
                                         _mm_set1_epi16(int16_t((dst + i - x) / 4)));
            _mm_storeu_si128(reinterpret_cast<__m128i*>(nnzIdx + nnzCount), offs);
            nnzCount += nnzTab.cnt[nz];
        }
    };
    for (int half = 0; half < 2; ++half) {
        pack(halves[half], halfH, x + size_t(half) * halfIn);
        if (halfHt)
            pack(tHalves[half], halfHt, x + size_t(half) * halfIn + halfH);
    }
    // Two independent accumulator pairs, so consecutive vpdpbusd do not wait on each other.
    __m256i acc0a = _mm256_setzero_si256(), acc1a = _mm256_setzero_si256();
    __m256i acc0b = _mm256_setzero_si256(), acc1b = _mm256_setzero_si256();
    const int8_t* wBase = &net.l1Weights[size_t(ob) * size_t(2 * halfIn) * 16];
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
    _mm256_store_si256(reinterpret_cast<__m256i*>(l1i + 0), _mm256_add_epi32(acc0a, acc0b));
    _mm256_store_si256(reinterpret_cast<__m256i*>(l1i + 8), _mm256_add_epi32(acc1a, acc1b));
#else
    auto pack = [&](const int16_t* a0, int n, uint8_t* dst) {
        for (int i = 0; i < n; ++i)
            dst[i] = uint8_t((std::clamp<int>(a0[i], 0, QA) * std::clamp<int>(a0[n + i], 0, QA)) >> 9);
    };
    for (int half = 0; half < 2; ++half) {
        pack(halves[half], halfH, x + size_t(half) * halfIn);
        if (halfHt)
            pack(tHalves[half], halfHt, x + size_t(half) * halfIn + halfH);
    }
    std::fill(l1i, l1i + 16, 0);
    const int8_t* wBase = &net.l1Weights[size_t(ob) * size_t(2 * halfIn) * 16];
    for (int c = 0; c < 2 * halfIn / 4; ++c) {
        const uint8_t* xc = x + c * 4;
        if ((xc[0] | xc[1] | xc[2] | xc[3]) == 0)
            continue;
        const int8_t* wc = wBase + size_t(c) * 64;
        for (int o = 0; o < 16; ++o)
            l1i[o] += int(xc[0]) * wc[o * 4 + 0] + int(xc[1]) * wc[o * 4 + 1]
                    + int(xc[2]) * wc[o * 4 + 2] + int(xc[3]) * wc[o * 4 + 3];
    }
#endif
}

// The head's first layer for CSNW: the products (a * b + 64) >> 7, 0..WideMax, as int16 times int16 weights, summed
// over the non-zero 2-value blocks. The load checks that no output's sum can leave int32.
void l1_wide(const int16_t* const halves[2], const int16_t* const tHalves[2], int ob, int32_t* l1i) {
    const int halfH = net.hidden / 2, halfHt = net.threatHidden / 2;
    const int halfIn = halfH + halfHt;
    alignas(32) int16_t x[MaxHidden + MaxThreatHidden];
    const int16_t* wBase = &net.l1Wide[size_t(ob) * size_t(2 * halfIn) * 16];
#if defined(__AVX2__)
    alignas(32) uint16_t nnzIdx[(MaxHidden + MaxThreatHidden) / 2 + 8];
    int nnzCount = 0;
    const __m256i lo = _mm256_setzero_si256(), hi = _mm256_set1_epi16(QA), round = _mm256_set1_epi16(1 << (WideShift - 1));
    // dst[i] = (clamp(a0[i]) * clamp(a0[n + i]) + 64) >> 7 for i < n (a multiple of 16), and the indices of dst's
    // non-zero 2-value blocks within x appended to nnzIdx. 255 * 255 + 64 fits uint16.
    auto pack = [&](const int16_t* a0, int n, int16_t* dst) {
        const int16_t* a1 = a0 + n;
        for (int i = 0; i < n; i += 16) {
            __m256i v0 = _mm256_min_epi16(_mm256_max_epi16(_mm256_loadu_si256(reinterpret_cast<const __m256i*>(a0 + i)), lo), hi);
            __m256i v1 = _mm256_min_epi16(_mm256_max_epi16(_mm256_loadu_si256(reinterpret_cast<const __m256i*>(a1 + i)), lo), hi);
            __m256i p = _mm256_srli_epi16(_mm256_add_epi16(_mm256_mullo_epi16(v0, v1), round), WideShift);
            _mm256_store_si256(reinterpret_cast<__m256i*>(dst + i), p);
            int nz = ~_mm256_movemask_ps(_mm256_castsi256_ps(_mm256_cmpeq_epi32(p, lo))) & 0xFF;
            __m128i offs = _mm_add_epi16(_mm_load_si128(reinterpret_cast<const __m128i*>(nnzTab.idx[nz])),
                                         _mm_set1_epi16(int16_t((dst + i - x) / 2)));
            _mm_storeu_si128(reinterpret_cast<__m128i*>(nnzIdx + nnzCount), offs);
            nnzCount += nnzTab.cnt[nz];
        }
    };
    for (int half = 0; half < 2; ++half) {
        pack(halves[half], halfH, x + size_t(half) * halfIn);
        if (halfHt)
            pack(tHalves[half], halfHt, x + size_t(half) * halfIn + halfH);
    }
    __m256i acc0a = _mm256_setzero_si256(), acc1a = _mm256_setzero_si256();
    __m256i acc0b = _mm256_setzero_si256(), acc1b = _mm256_setzero_si256();
    const int32_t* x2 = reinterpret_cast<const int32_t*>(x);
    int k = 0;
    for (; k + 1 < nnzCount; k += 2) {
        int c0 = nnzIdx[k], c1 = nnzIdx[k + 1];
        __m256i xv0 = _mm256_set1_epi32(x2[c0]);
        __m256i xv1 = _mm256_set1_epi32(x2[c1]);
        const __m256i* wp0 = reinterpret_cast<const __m256i*>(wBase + size_t(c0) * 32);
        const __m256i* wp1 = reinterpret_cast<const __m256i*>(wBase + size_t(c1) * 32);
#if defined(__AVXVNNI__)
        acc0a = _mm256_dpwssd_avx_epi32(acc0a, xv0, _mm256_loadu_si256(wp0 + 0));
        acc1a = _mm256_dpwssd_avx_epi32(acc1a, xv0, _mm256_loadu_si256(wp0 + 1));
        acc0b = _mm256_dpwssd_avx_epi32(acc0b, xv1, _mm256_loadu_si256(wp1 + 0));
        acc1b = _mm256_dpwssd_avx_epi32(acc1b, xv1, _mm256_loadu_si256(wp1 + 1));
#else
        acc0a = _mm256_add_epi32(acc0a, _mm256_madd_epi16(xv0, _mm256_loadu_si256(wp0 + 0)));
        acc1a = _mm256_add_epi32(acc1a, _mm256_madd_epi16(xv0, _mm256_loadu_si256(wp0 + 1)));
        acc0b = _mm256_add_epi32(acc0b, _mm256_madd_epi16(xv1, _mm256_loadu_si256(wp1 + 0)));
        acc1b = _mm256_add_epi32(acc1b, _mm256_madd_epi16(xv1, _mm256_loadu_si256(wp1 + 1)));
#endif
    }
    if (k < nnzCount) {
        int c0 = nnzIdx[k];
        __m256i xv0 = _mm256_set1_epi32(x2[c0]);
        const __m256i* wp0 = reinterpret_cast<const __m256i*>(wBase + size_t(c0) * 32);
#if defined(__AVXVNNI__)
        acc0a = _mm256_dpwssd_avx_epi32(acc0a, xv0, _mm256_loadu_si256(wp0 + 0));
        acc1a = _mm256_dpwssd_avx_epi32(acc1a, xv0, _mm256_loadu_si256(wp0 + 1));
#else
        acc0a = _mm256_add_epi32(acc0a, _mm256_madd_epi16(xv0, _mm256_loadu_si256(wp0 + 0)));
        acc1a = _mm256_add_epi32(acc1a, _mm256_madd_epi16(xv0, _mm256_loadu_si256(wp0 + 1)));
#endif
    }
    _mm256_store_si256(reinterpret_cast<__m256i*>(l1i + 0), _mm256_add_epi32(acc0a, acc0b));
    _mm256_store_si256(reinterpret_cast<__m256i*>(l1i + 8), _mm256_add_epi32(acc1a, acc1b));
#else
    auto pack = [&](const int16_t* a0, int n, int16_t* dst) {
        for (int i = 0; i < n; ++i)
            dst[i] = int16_t((std::clamp<int>(a0[i], 0, QA) * std::clamp<int>(a0[n + i], 0, QA) + (1 << (WideShift - 1))) >> WideShift);
    };
    for (int half = 0; half < 2; ++half) {
        pack(halves[half], halfH, x + size_t(half) * halfIn);
        if (halfHt)
            pack(tHalves[half], halfHt, x + size_t(half) * halfIn + halfH);
    }
    std::fill(l1i, l1i + 16, 0);
    for (int c = 0; c < halfIn; ++c) { // 2 * halfIn inputs, two per block
        const int16_t* xc = x + c * 2;
        if ((xc[0] | xc[1]) == 0)
            continue;
        const int16_t* wc = wBase + size_t(c) * 32;
        for (int o = 0; o < 16; ++o)
            l1i[o] += int(xc[0]) * wc[o * 2 + 0] + int(xc[1]) * wc[o * 2 + 1];
    }
#endif
}

} // namespace

void NNUE::refresh(const Position& pos, int16_t* acc) {
    refresh_half(pos, WHITE, acc);
    refresh_half(pos, BLACK, acc + net.hidden);
}

void NNUE::apply(const int16_t* prev, int16_t* acc, const Delta& d, const Position& pos) {
    if (net.mirrored)
        apply_mirrored(prev, acc, d, pos);
    else
        apply_delta<false>(prev, acc, d, pos);
#ifdef CHECK_ACC
    check(acc, d, pos);
#endif
}

int NNUE::evaluate(const Position& pos) {
    const int h = net.hidden;
    const int16_t* acc = pos.accumulator();
    std::vector<int16_t> fresh;
    if (!acc) {
        fresh.resize(2 * size_t(h));
        refresh(pos, fresh.data());
        acc = fresh.data();
    }
    const int16_t* halves[2] = {acc + (pos.side_to_move() == WHITE ? 0 : h), acc + (pos.side_to_move() == WHITE ? h : 0)};

    // SCReLU: clamp to [0, QA] and square, so the sum carries QA * QA * QB; dividing by QA once
    // leaves QA * QB, the scale of the output bias. x * w fits int16 (255 * 128 at most, checked on
    // load), so x * (x * w) can be summed in int32 over chunks of 32 and then widened: the int16
    // products vectorize to twice the lanes of the plain x * x * w form, with the same result.
    if (net.mlp) {
        const int pc = popcount(pos.pieces());
        const int ob = net.outBuckets > 1 ? std::clamp((pc - 2) / 4, 0, net.outBuckets - 1) : 0;
        alignas(32) int16_t threatBuf[2][MaxThreatHidden];
        const int16_t* tHalves[2] = {nullptr, nullptr};
        if (net.threatHidden) {
            threat_accumulate(pos, threatBuf);
            tHalves[0] = threatBuf[pos.side_to_move() == WHITE ? 0 : 1];
            tHalves[1] = threatBuf[pos.side_to_move() == WHITE ? 1 : 0];
        }
        alignas(32) int32_t l1i[16];
        if (net.wideL1)
            l1_wide(halves, tHalves, ob, l1i);
        else
            l1_narrow(halves, tHalves, ob, l1i);

        const float* b1 = &net.l1Bias[size_t(ob) * 16];
        float h1[15];
        for (int o = 0; o < 15; ++o) {
            float v = std::clamp(float(l1i[o]) * net.l1Dequant + b1[o], 0.0f, 1.0f);
            h1[o] = v * v;
        }
        float skip = float(l1i[15]) * net.l1Dequant + b1[15];
        const float* w2 = &net.l2Weights[size_t(ob) * 15 * 32];
        const float* b2 = &net.l2Bias[size_t(ob) * 32];
        const float* w3 = &net.l3Weights[size_t(ob) * 32];
#if defined(__AVX2__)
        // L2 (15 -> 32) in 4 YMM FMA registers, then L3 (32 -> 1)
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
#else
        float out = skip + net.l3Bias[ob];
        for (int j = 0; j < 32; ++j) {
            float s = b2[j];
            for (int o = 0; o < 15; ++o)
                s += w2[size_t(o) * 32 + j] * h1[o];
            float v = std::clamp(s, 0.0f, 1.0f);
            out += w3[j] * (v * v);
        }
#endif
        // CSNW rounds to the nearest centipawn; CSNL and CSNH truncate, as they always have.
        return net.wideL1 ? int(std::lround(out * float(Scale))) : int(out * float(Scale));
    }

    if (net.pairwise) {
        const int halfH = h / 2;
        const int ht = net.threatHidden;
        const int halfHt = ht / 2;
        const int halfTotal = halfH + halfHt;
        const int pc = popcount(pos.pieces());
        const int ob = net.outBuckets > 1 ? std::clamp((pc - 2) / 4, 0, net.outBuckets - 1) : 0;
        const int16_t* owBase = &net.outWeights[size_t(ob) * size_t(h + ht)];

        // Optional decoupled leaf-only Threat Stream (CSNT): ~35 ns, zero do_move overhead!
        alignas(32) int16_t threatBuf[2][MaxThreatHidden];
        const int16_t* tHalves[2] = {nullptr, nullptr};
        if (ht > 0) {
            threat_accumulate(pos, threatBuf);
            Color stm = pos.side_to_move();
            tHalves[0] = threatBuf[stm == WHITE ? 0 : 1];
            tHalves[1] = threatBuf[stm == WHITE ? 1 : 0];
        }
        int64_t sum = 0;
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
        for (int half = 0; half < 2; ++half) {
            const int16_t* x0 = halves[half];
            const int16_t* x1 = x0 + halfH;
            const int16_t* w = owBase + size_t(half) * halfTotal;
            for (int b = 0; b < halfH; b += 128) {
                __m256i a0 = _mm256_setzero_si256(), a1 = a0, a2 = a0, a3 = a0;
                int i = b;
                const int end = std::min(halfH, b + 128);
                for (; i + 64 <= end; i += 64) {
                    a0 = pw_term(x0, x1, w, i, a0);
                    a1 = pw_term(x0, x1, w, i + 16, a1);
                    a2 = pw_term(x0, x1, w, i + 32, a2);
                    a3 = pw_term(x0, x1, w, i + 48, a3);
                }
                for (; i < end; i += 16)
                    a0 = pw_term(x0, x1, w, i, a0);
                __m256i lanes = _mm256_add_epi32(_mm256_add_epi32(a0, a1), _mm256_add_epi32(a2, a3));
                __m128i s = _mm_add_epi32(_mm256_castsi256_si128(lanes), _mm256_extracti128_si256(lanes, 1));
                s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0x4E));
                s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0xB1));
                sum += _mm_cvtsi128_si32(s);
            }
            if (ht > 0) {
                const int16_t* tx0 = tHalves[half];
                const int16_t* tx1 = tx0 + halfHt;
                const int16_t* tw = owBase + size_t(half) * halfTotal + halfH;
                for (int b = 0; b < halfHt; b += 128) {
                    __m256i a0 = _mm256_setzero_si256(), a1 = a0, a2 = a0, a3 = a0;
                    int i = b;
                    const int end = std::min(halfHt, b + 128);
                    for (; i + 64 <= end; i += 64) {
                        a0 = pw_term(tx0, tx1, tw, i, a0);
                        a1 = pw_term(tx0, tx1, tw, i + 16, a1);
                        a2 = pw_term(tx0, tx1, tw, i + 32, a2);
                        a3 = pw_term(tx0, tx1, tw, i + 48, a3);
                    }
                    for (; i < end; i += 16)
                        a0 = pw_term(tx0, tx1, tw, i, a0);
                    __m256i lanes = _mm256_add_epi32(_mm256_add_epi32(a0, a1), _mm256_add_epi32(a2, a3));
                    __m128i s = _mm_add_epi32(_mm256_castsi256_si128(lanes), _mm256_extracti128_si256(lanes, 1));
                    s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0x4E));
                    s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0xB1));
                    sum += _mm_cvtsi128_si32(s);
                }
            }
        }
#else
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
