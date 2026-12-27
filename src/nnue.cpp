#include "nnue.h"

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <vector>

#include "position.h"

#if defined(__AVX2__)
#include <immintrin.h>
#elif defined(__SSE2__)
#include <emmintrin.h>
#endif

// `make EVALFILE=<net>` compiles that network into the binary as the default evaluation, laid out as Header describes.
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
extern "C" const char chesssi_net[], chesssi_net_end[];
#endif

namespace {

constexpr int Inputs = 768;
constexpr int ThreatInputs = 60144;
constexpr int MaxHidden = 4096;
constexpr int MaxKingBuckets = 32;
constexpr int MaxOutBuckets = 16;
constexpr int Scale = 400;
constexpr int QA = 255, QB = 64;
constexpr int Parts = 16, Units = 16, Facts = 12; // of a network with a hidden layer on its part sums

// A network as the search uses it: this header, then each table of Network at the next multiple of 64 bytes. The tables
// are read where they lie. So the network compiled into the program is never copied, and all running processes read the
// same memory: with twelve games at once the last-level cache then holds its rows once and not twelve times.
struct Header {
    char magic[4];         // "CSNR", or "CSNQ" with a hidden layer on the part sums
    int32_t hidden;        // H
    int32_t kingBuckets;
    int32_t outBuckets;
    int32_t threatWidth;   // T
    uint8_t bucketMap[32]; // mirrored king square (rank * 4 + file a-d) -> king bucket
    uint8_t unused[12];
};
static_assert(sizeof(Header) == 64);

// Each side sees the board with its own king on files a-d (mirrored if need be) and picks its rows by that king's
// bucket. Its H units are the bias plus a row for each piece, and threats add to units [0, T/2) and [H/2, H/2 + T/2).
// The output is the sum of clamp(unit i) * clamp(unit i + H/2) * weight over both sides, with weights by piece count.
//
// A CSNQ network adds a small hidden layer. The output's own sum falls into 16 parts: for each side, by (i >> 1) & 7. A
// hidden unit is clamp(offset + an offset for each fact about the material + the sum of part * weight), and the output
// gains the sum of unit * weight, again with weights by piece count.
struct Network {
    const char* data = nullptr; // the header, and size bytes from it
    size_t size = 0;
    int hidden = 0, kingBuckets = 0, outBuckets = 0, threatWidth = 0;
    uint8_t bucketMap[32] = {};
    const int8_t* rows = nullptr;       // [kingBuckets * Inputs][H], in steps of 4 / QA
    const int8_t* threats = nullptr;    // [ThreatInputs + 1][T], in steps of 1 / QA and ThreatIndex's order; the last is zero
    const int16_t* bias = nullptr;      // [H], in steps of 4 / QA
    const int16_t* outWeights = nullptr; // [outBuckets][H], in steps of 1 / QB
    const int32_t* outBias = nullptr;   // [outBuckets], in steps of 1 / (QA * QB)
    // With a hidden layer only. A part or a unit is 1 at QA * QA * QB / 4096, about 1016, and weights are in steps of 1 / 1024.
    const int16_t* partWeights = nullptr;   // [Parts / 2][Units][2]: the weights of parts 2 * i and 2 * i + 1 lie together
    const int32_t* unitOffsets = nullptr;   // [1 + Facts][Units]: the offset, then material_facts()'s
    const int16_t* unitWeights = nullptr;   // [outBuckets][Units]
};

Network net;
NNUE::Vector<char> ownBytes; // the network's bytes unless they are the ones compiled in
int loadedGeneration = 0;

bool sound(const Header& h) {
    return h.hidden > 0 && h.hidden <= MaxHidden && h.hidden % 128 == 0 && h.kingBuckets > 0 && h.kingBuckets <= MaxKingBuckets
        && h.outBuckets > 0 && h.outBuckets <= MaxOutBuckets && h.threatWidth > 0 && h.threatWidth <= h.hidden && h.threatWidth % 128 == 0
        && std::all_of(h.bucketMap, h.bucketMap + 32, [&](uint8_t b) { return b < h.kingBuckets; });
}

// Points n at the tables behind a header; false if the bytes are no network.
bool view(const char* data, size_t size, Network& n) {
    Header h;
    if (size < sizeof h)
        return false;
    std::memcpy(&h, data, sizeof h);
    const bool parts = std::memcmp(h.magic, "CSNQ", 4) == 0;
    if ((!parts && std::memcmp(h.magic, "CSNR", 4) != 0) || !sound(h))
        return false;
    size_t at = sizeof h;
    auto table = [&]<typename T>(const T*& p, size_t count) {
        p = reinterpret_cast<const T*>(data + at);
        at += (count * sizeof(T) + 63) / 64 * 64;
    };
    table(n.rows, size_t(h.kingBuckets) * Inputs * h.hidden);
    table(n.threats, size_t(ThreatInputs + 1) * h.threatWidth);
    table(n.bias, h.hidden);
    table(n.outWeights, size_t(h.outBuckets) * h.hidden);
    table(n.outBias, h.outBuckets);
    if (parts) {
        table(n.partWeights, Parts * Units);
        table(n.unitOffsets, (1 + Facts) * Units);
        table(n.unitWeights, size_t(h.outBuckets) * Units);
        // 512 pairs a side keep a part below 2^30. A unit's sum stays below 16 * 2^15 * 2^11 + 4 * 2^22 < 2^31.
        if (at != size || h.hidden > 1024
            || !std::all_of(n.partWeights, n.partWeights + Parts * Units, [](int w) { return w >= -2048 && w <= 2048; })
            || !std::all_of(n.unitOffsets, n.unitOffsets + (1 + Facts) * Units, [](int w) { return w >= -(1 << 22) && w <= 1 << 22; }))
            return false;
    }
    if (at != size || !std::all_of(n.outWeights, n.outWeights + size_t(h.outBuckets) * h.hidden, [](int w) { return w >= -128 && w <= 128; }))
        return false;
    n.data = data;
    n.size = size;
    n.hidden = h.hidden;
    n.kingBuckets = h.kingBuckets;
    n.outBuckets = h.outBuckets;
    n.threatWidth = h.threatWidth;
    std::copy_n(h.bucketMap, 32, n.bucketMap);
    return true;
}

// What `persp` sees on square s is s ^ orientation: ranks flipped for Black, and files flipped while that side's king
// stands on files e-h.
inline int orientation(const Position& pos, Color persp) {
    const int o = persp == WHITE ? 0 : 56;
    return file_of(pos.king_square(persp)) >= 4 ? o ^ 7 : o;
}

inline int king_bucket(Color persp, Square king) {
    const Square seen = persp == WHITE ? king : king ^ 56, mirrored = seen & 4 ? seen ^ 7 : seen;
    return net.bucketMap[(mirrored >> 3) * 4 + (mirrored & 3)];
}

// The row of piece p on s from `persp`'s point of view: own pieces first, offset by king bucket.
inline const int8_t* board_row(Color persp, Piece p, Square s, int orient, int bucket) {
    const int side = color_of(p) == persp ? 0 : 384;
    return net.rows + size_t(bucket * Inputs + side + type_of(p) * 64 + (s ^ orient)) * net.hidden;
}

// One perspective's half of an accumulator from scratch: the bias plus the row of every piece. The trainer
// clips weights to +-1.98, so 32 pieces plus the bias stay within int16.
void refresh_half(const Position& pos, Color persp, int16_t* half) {
    const int h = net.hidden;
    const int o = orientation(pos, persp);
    const int kb = king_bucket(persp, pos.king_square(persp));
    std::copy_n(net.bias, h, half);
    for (Bitboard b = pos.pieces(); b;) {
        const Square s = pop_lsb(b);
        const int8_t* row = board_row(persp, pos.piece_on(s), s, o, kb);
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
                  const int8_t* const* removed, int removedCount,
                  const int8_t* const* added, int addedCount) {
    __m256i sums[Registers];
    for (int j = 0; j < Registers; ++j)
        sums[j] = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(cached + lane + 16 * j));
    for (int k = 0; k < removedCount; ++k)
        for (int j = 0; j < Registers; ++j) {
            const auto row = _mm256_cvtepi8_epi16(_mm_loadu_si128(reinterpret_cast<const __m128i*>(removed[k] + lane + 16 * j)));
            sums[j] = _mm256_sub_epi16(sums[j], row);
        }
    for (int k = 0; k < addedCount; ++k)
        for (int j = 0; j < Registers; ++j) {
            const auto row = _mm256_cvtepi8_epi16(_mm_loadu_si128(reinterpret_cast<const __m128i*>(added[k] + lane + 16 * j)));
            sums[j] = _mm256_add_epi16(sums[j], row);
        }
    for (int j = 0; j < Registers; ++j) {
        _mm256_storeu_si256(reinterpret_cast<__m256i*>(cached + lane + 16 * j), sums[j]);
        _mm256_storeu_si256(reinterpret_cast<__m256i*>(output + lane + 16 * j), sums[j]);
    }
}
#endif

void rebuild_half(const Position& pos, Color persp, int16_t* half) {
    const int h = net.hidden;
    if (cache.generation != loadedGeneration) {
        for (auto& side : cache.entries)
            for (auto& flip : side)
                for (int b = 0; b < net.kingBuckets; ++b)
                    flip[b] = {NNUE::Vector<int16_t>(net.bias, net.bias + h), {}};
        cache.generation = loadedGeneration;
    }
    const int o = orientation(pos, persp);
    const int kb = king_bucket(persp, pos.king_square(persp));
    CacheEntry& e = cache.entries[persp][o & 7 ? 1 : 0][kb];
    // Each board contributes at most one row per occupied square in either list.
    const int8_t* removed[64];
    const int8_t* added[64];
    int removedCount = 0, addedCount = 0;
    for (Piece p = 0; p < 12; ++p) {
        const Bitboard now = pos.pieces(color_of(p), type_of(p));
        for (Bitboard b = e.pieces[p] & ~now; b;)
            removed[removedCount++] = board_row(persp, p, pop_lsb(b), o, kb);
        for (Bitboard b = now & ~e.pieces[p]; b;)
            added[addedCount++] = board_row(persp, p, pop_lsb(b), o, kb);
        e.pieces[p] = now;
    }
#if defined(__AVX2__)
    for (int lane = 0; lane < h; lane += 64)
        rebuild_tile<4>(e.half.data(), half, lane, removed, removedCount, added, addedCount);
#else
    for (int k = 0; k < removedCount; ++k)
        for (int i = 0; i < h; ++i)
            e.half[i] -= removed[k][i];
    for (int k = 0; k < addedCount; ++k)
        for (int i = 0; i < h; ++i)
            e.half[i] += added[k][i];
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
            return ((d.subSq[k] ^ now) & 4) != 0 || king_bucket(persp, d.subSq[k]) != king_bucket(persp, now);
    return false;
}

// acc[i] = prev[i] + the added rows - the removed rows, in one pass; A and S are known at compile
// time so the loop vectorizes.
template <int A, int S>
void apply_rows(const int16_t* prev, int16_t* acc, const int8_t* const* add, const int8_t* const* sub, int n) {
    for (int i = 0; i < n; ++i) {
        int16_t v = prev[i];
        for (int k = 0; k < A; ++k)
            v += add[k][i];
        for (int k = 0; k < S; ++k)
            v -= sub[k][i];
        acc[i] = v;
    }
}

template <int A, int S>
void apply_both(const int16_t* prev, int16_t* acc, const NNUE::Delta& d, const Position& pos) {
    const int h = net.hidden;
    for (Color c : {WHITE, BLACK}) {
        if (reoriented(d, pos, c)) {
            rebuild_half(pos, c, acc + c * h);
            continue;
        }
        const int o = orientation(pos, c);
        const int kb = king_bucket(c, pos.king_square(c));
        const int8_t* add[A];
        const int8_t* sub[S];
        for (int k = 0; k < A; ++k)
            add[k] = board_row(c, d.addPiece[k], d.addSq[k], o, kb);
        for (int k = 0; k < S; ++k)
            sub[k] = board_row(c, d.subPiece[k], d.subSq[k], o, kb);
        apply_rows<A, S>(prev + c * h, acc + c * h, add, sub, h);
    }
}

void apply_board(const int16_t* prev, int16_t* acc, const NNUE::Delta& d, const Position& pos) {
    switch (d.adds * 4 + d.subs) {
    case 1 * 4 + 1: apply_both<1, 1>(prev, acc, d, pos); break; // quiet move, promotion
    case 1 * 4 + 2: apply_both<1, 2>(prev, acc, d, pos); break; // capture
    case 2 * 4 + 2: apply_both<2, 2>(prev, acc, d, pos); break; // castling
    default: std::abort();                                       // do_move makes no other delta
    }
}

// Threat inputs: one input for each (attacker, its square, attacked piece, its square) on the
// board, as Stockfish, PlentyChess, Reckless and others feed the first layer. Kings neither attack nor are attacked
// here; a pair that attacks each other with the same piece type counts once; an attack a queen, bishop or rook
// already implies from the other end is left to that end.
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
    const int w = net.threatWidth;
    const int8_t* base = net.threats;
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
    const int o = orientation(pos, persp);
    const uint32_t views = threat_views(o, o);
    const Bitboard occ = pos.pieces();
    ThreatRows r;
    std::fill(half, half + net.threatWidth, 0);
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
    const int w = net.threatWidth;
    bool fresh[2];
    int orient[2];
    for (Color c : {WHITE, BLACK}) {
        fresh[c] = false;
        for (int k = 0; k < d.subs; ++k)
            if (d.subPiece[k] == make_piece(c, KING))
                fresh[c] = ((d.subSq[k] ^ pos.king_square(c)) & 4) != 0;
        orient[c] = orientation(pos, c);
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
        const BothSliders seen = slider_attacks(s, kept);
        sliders |= (seen.bishop & diagonal) | (seen.rook & straight);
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

// Turns a network file as nnue/fast_streaming/train.py writes it (magic "CSNF", or "CSNP" with a hidden layer on the part
// sums) into a ready one: the board's rows and bias go from 16 bits in steps of 1 / QA to steps of 4 / QA, the threats' rows
// into ThreatIndex's order, the parts' weights from [Units][Parts] into Network's order. Empty if it is no such file.
NNUE::Vector<char> prepare(const char* data, size_t size) {
    Header h = {};
    constexpr size_t FileHeader = offsetof(Header, unused);
    if (size < FileHeader)
        return {};
    const bool parts = std::memcmp(data, "CSNP", 4) == 0;
    if (!parts && std::memcmp(data, "CSNF", 4) != 0)
        return {};
    std::memcpy(&h, data, FileHeader);
    if (!sound(h))
        return {};
    std::memcpy(h.magic, parts ? "CSNQ" : "CSNR", 4);

    const size_t rows = size_t(h.kingBuckets) * Inputs * h.hidden, threats = size_t(ThreatInputs) * h.threatWidth;
    const size_t out = size_t(h.outBuckets) * h.hidden, width = h.threatWidth;
    constexpr size_t PartBytes = 2 * Parts * Units, OffsetBytes = 4 * (1 + Facts) * Units;
    const size_t unitBytes = 2 * size_t(h.outBuckets) * Units;
    if (size != FileHeader + 2 * rows + 2 * h.hidden + threats + 2 * out + 4 * h.outBuckets + (parts ? PartBytes + OffsetBytes + unitBytes : 0))
        return {};
    NNUE::Vector<char> ready;
    ready.reserve(size);
    ready.resize(sizeof h);
    std::memcpy(ready.data(), &h, sizeof h);
    auto table = [&](size_t bytes) { // room for the next table
        const size_t at = ready.size();
        ready.resize(at + (bytes + 63) / 64 * 64);
        return ready.data() + at;
    };
    const char* from = data + FileHeader;
    // Halves go to the even neighbour: always up, they would add half a step per piece to every unit.
    auto quarter = [](const char* p) {
        int16_t v;
        std::memcpy(&v, p, 2);
        const int q = (v + 2) >> 2;
        return (v & 3) == 2 ? q & ~1 : q;
    };
    char* to = table(rows);
    for (size_t i = 0; i < rows; ++i)
        to[i] = char(std::clamp(quarter(from + 2 * i), -127, 127));
    from += 2 * rows;
    const char* bias = from;
    from += 2 * h.hidden;
    to = table(threats + width);
    for (size_t k = 0; k < size_t(ThreatInputs); ++k)
        if (threatIndex.fileRow[k] >= 0)
            std::memcpy(to + k * width, from + size_t(threatIndex.fileRow[k]) * width, width);
    from += threats;
    to = table(2 * h.hidden);
    for (int i = 0; i < h.hidden; ++i) {
        const int16_t b = int16_t(quarter(bias + 2 * i));
        std::memcpy(to + 2 * i, &b, 2);
    }
    std::memcpy(table(2 * out), from, 2 * out);
    from += 2 * out;
    std::memcpy(table(4 * h.outBuckets), from, 4 * h.outBuckets);
    if (parts) {
        from += 4 * h.outBuckets;
        to = table(PartBytes);
        for (int u = 0; u < Units; ++u)
            for (int i = 0; i < Parts; ++i)
                std::memcpy(to + 2 * (i / 2 * 2 * Units + 2 * u + i % 2), from + 2 * (u * Parts + i), 2);
        from += PartBytes;
        std::memcpy(table(OffsetBytes), from, OffsetBytes);
        std::memcpy(table(unitBytes), from + OffsetBytes, unitBytes);
    }
    return ready;
}

// Switches to the network in these bytes. `own` is the memory behind them if it is not the program's own image.
bool adopt(const char* data, size_t size, NNUE::Vector<char> own) {
    if (threatIndex.fileRow.empty())
        threatIndex.init();
    if (NNUE::Vector<char> ready = prepare(data, size); !ready.empty()) {
        own = std::move(ready);
        data = own.data();
        size = own.size();
    }
    Network n;
    if (!view(data, size, n))
        return false;
    ownBytes.swap(own);
    net = n;
    ++loadedGeneration;
    return true;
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
    NNUE::Vector<int16_t> fresh(2 * size_t(NNUE::hidden()));
    NNUE::refresh(pos, fresh.data());
    if (!std::equal(fresh.begin(), fresh.end(), acc)) {
        std::fprintf(stderr, "accumulator differs from a full refresh after a move to %s\n", pos.fen().c_str());
        std::abort();
    }
    checkedRebuilds += reoriented(d, pos, WHITE) + reoriented(d, pos, BLACK);
    ++checkedUpdates;
}
#endif

// The output layer. x * w fits int16 (255 * 128 at most, checked on load), so clamp(x0) * w * clamp(x1) is summed two by
// two into int32 lanes, which a block of 128 pairs cannot overflow. Without the vector forms below, compilers turn every
// clamp into jumps on the data.
#if defined(__AVX2__)
using Vec = __m256i;
inline Vec load(const int16_t* p) { return _mm256_loadu_si256(reinterpret_cast<const Vec*>(p)); }
inline Vec times4(Vec a) { return _mm256_slli_epi16(a, 2); }
inline Vec add16(Vec a, Vec b) { return _mm256_add_epi16(a, b); }
inline Vec add32(Vec a, Vec b) { return _mm256_add_epi32(a, b); }
inline Vec clamped(Vec a) { return _mm256_min_epi16(_mm256_max_epi16(a, _mm256_setzero_si256()), _mm256_set1_epi16(QA)); }
inline Vec add_pairs(Vec sum, Vec a, Vec b) {
#if defined(__AVXVNNI__)
    return _mm256_dpwssd_avx_epi32(sum, a, b);
#else
    return add32(sum, _mm256_madd_epi16(a, b));
#endif
}
inline Vec add_products(Vec sum, Vec x0, Vec w, Vec x1) { return add_pairs(sum, _mm256_mullo_epi16(x0, w), x1); }
inline __m128i fold(Vec a) { return _mm_add_epi32(_mm256_castsi256_si128(a), _mm256_extracti128_si256(a, 1)); }
#elif defined(__SSE2__)
using Vec = __m128i;
inline Vec load(const int16_t* p) { return _mm_loadu_si128(reinterpret_cast<const Vec*>(p)); }
inline Vec times4(Vec a) { return _mm_slli_epi16(a, 2); }
inline Vec add16(Vec a, Vec b) { return _mm_add_epi16(a, b); }
inline Vec add32(Vec a, Vec b) { return _mm_add_epi32(a, b); }
inline Vec clamped(Vec a) { return _mm_min_epi16(_mm_max_epi16(a, _mm_setzero_si128()), _mm_set1_epi16(QA)); }
inline Vec add_products(Vec sum, Vec x0, Vec w, Vec x1) { return add32(sum, _mm_madd_epi16(_mm_mullo_epi16(x0, w), x1)); }
inline __m128i fold(Vec a) { return a; }
#endif

#if defined(__SSE2__)
// The sums over i < pairs, a multiple of 64, by lanes: pair i goes to lane (i >> 1) & 7 (& 3 with SSE).
template <bool Threats>
inline Vec pair_sums(const int16_t* x0, const int16_t* x1, const int16_t* t0, const int16_t* t1, const int16_t* w, int pairs) {
    constexpr int Lanes = sizeof(Vec) / 2;
    auto units = [](const int16_t* x, const int16_t* t, int i) {
        const Vec board = times4(load(x + i));
        if constexpr (Threats)
            return clamped(add16(board, load(t + i)));
        else
            return clamped(board);
    };
    Vec sums[4] = {};
    for (int i = 0; i < pairs; i += 4 * Lanes)
        for (int j = 0, k = i; j < 4; ++j, k += Lanes)
            sums[j] = add_products(sums[j], units(x0, t0, k), load(w + k), units(x1, t1, k));
    return add32(add32(sums[0], sums[1]), add32(sums[2], sums[3]));
}
#endif

// The sum over i < pairs, a multiple of 64. x0 and x1 are board units in steps of 4; t0 and t1 are the threats' part of
// the same units, or null where threats feed none.
template <bool Threats>
int64_t sum_pairs(const int16_t* x0, const int16_t* x1, const int16_t* t0, const int16_t* t1, const int16_t* w, int pairs) {
    int64_t total = 0;
#if defined(__SSE2__)
    for (int b = 0; b < pairs; b += 128) {
        __m128i s = fold(pair_sums<Threats>(x0 + b, x1 + b, Threats ? t0 + b : nullptr, Threats ? t1 + b : nullptr, w + b, std::min(pairs - b, 128)));
        s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0x4E));
        s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0xB1));
        total += _mm_cvtsi128_si32(s);
    }
#else
    for (int i = 0; i < pairs; ++i) {
        const int a = std::clamp(4 * x0[i] + (Threats ? t0[i] : 0), 0, QA), b = std::clamp(4 * x1[i] + (Threats ? t1[i] : 0), 0, QA);
        total += a * w[i] * b;
    }
#endif
    return total;
}

// The rows of unitOffsets for the material, the same for both sides: pawns apart, 3 at most; then the pieces: equal, one
// minor for another, worth within 2 (N B 3, R 5, Q 9), more; then queens on, and opposite bishops with no others.
struct MaterialFacts {
    int pawns, pieces, others;
};
MaterialFacts material_facts(const Position& pos) {
    auto apart = [&](Bitboard b) { return popcount(b & pos.pieces(WHITE)) - popcount(b & pos.pieces(BLACK)); };
    constexpr Bitboard Dark = 0xAA55AA55AA55AA55;
    const Bitboard bishops = pos.pieces(BISHOP), queens = pos.pieces(QUEEN);
    const int knight = apart(pos.pieces(KNIGHT)), bishop = apart(bishops), rook = apart(pos.pieces(ROOK)), queen = apart(queens);
    const int worth = 3 * (knight + bishop) + 5 * rook + 9 * queen;
    const int pieces = !(knight | bishop | rook | queen) ? 0 : !((knight + bishop) | rook | queen) ? 1 : std::abs(worth) <= 2 ? 2 : 3;
    const bool opposite = bishop == 0 && (bishops & Dark) && (bishops & ~Dark) && popcount(bishops) == 2;
    return {1 + std::min(std::abs(apart(pos.pieces(PAWN))), 3), 5 + pieces, 9 + (queens != 0) + 2 * opposite};
}

// The output of a network with a hidden layer on the part sums, in steps of 1 / (QA * QB) and without the bias. The
// trainer's offsets make up for what the shifts by 12 and by 10 drop.
int64_t output_with_units(const Position& pos, const int16_t* acc, const int16_t* w, int bucket) {
    const int h = net.hidden, half = h / 2, fed = net.threatWidth / 2;
    const MaterialFacts facts = material_facts(pos);
    const int32_t* offsets[4] = {net.unitOffsets, net.unitOffsets + facts.pawns * Units, net.unitOffsets + facts.pieces * Units, net.unitOffsets + facts.others * Units};
    const int16_t* out = net.unitWeights + bucket * Units;
    const Color us = pos.side_to_move();
#if defined(__AVX2__)
    auto load32 = [](const int32_t* p) { return _mm256_loadu_si256(reinterpret_cast<const Vec*>(p)); };
    Vec part[2];
    for (Color c : {us, ~us}) {
        const int16_t* x = acc + c * h;
        const int16_t* t = acc + 2 * h + c * net.threatWidth;
        part[c != us] = add32(pair_sums<true>(x, x + half, t, t + fed, w, fed), pair_sums<false>(x + fed, x + half + fed, nullptr, nullptr, w + fed, half - fed));
        w += half;
    }
    const Vec both = add32(part[0], part[1]);
    const Vec wide = _mm256_add_epi64(_mm256_cvtepi32_epi64(_mm256_castsi256_si128(both)), _mm256_cvtepi32_epi64(_mm256_extracti128_si256(both, 1)));
    const __m128i two = _mm_add_epi64(_mm256_castsi256_si128(wide), _mm256_extracti128_si256(wide, 1));
    const int64_t linear = _mm_cvtsi128_si64(_mm_add_epi64(two, _mm_unpackhi_epi64(two, two)));

    // Packing works within 128-bit halves, so the quarters come out as 0 2 1 3 and are put back.
    auto pack = [](Vec a, Vec b) { return _mm256_permute4x64_epi64(_mm256_packs_epi32(a, b), 0xD8); };
    const Vec inputs = pack(_mm256_srai_epi32(part[0], 12), _mm256_srai_epi32(part[1], 12));
    Vec units[2];
    for (int r = 0; r < 2; ++r) {
        Vec sum = add32(add32(load32(offsets[0] + 8 * r), load32(offsets[1] + 8 * r)), add32(load32(offsets[2] + 8 * r), load32(offsets[3] + 8 * r)));
        for (int i = 0; i < Parts / 2; ++i)
            sum = add_pairs(sum, _mm256_permutevar8x32_epi32(inputs, _mm256_set1_epi32(i)), load(net.partWeights + (2 * i + r) * 16));
        units[r] = _mm256_min_epi32(_mm256_max_epi32(_mm256_srai_epi32(sum, 10), _mm256_setzero_si256()), _mm256_set1_epi32(QA * QA * QB / 4096));
    }
    __m128i s = fold(_mm256_madd_epi16(pack(units[0], units[1]), load(out)));
    s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0x4E));
    s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0xB1));
    const int64_t added = _mm_cvtsi128_si32(s);
#else
    int32_t part[Parts] = {};
    for (Color c : {us, ~us}) {
        const int16_t* x = acc + c * h;
        const int16_t* t = acc + 2 * h + c * net.threatWidth;
        for (int i = 0; i < half; ++i) {
            const int a = std::clamp(4 * x[i] + (i < fed ? t[i] : 0), 0, QA), b = std::clamp(4 * x[i + half] + (i < fed ? t[i + fed] : 0), 0, QA);
            part[8 * (c != us) + (i >> 1 & 7)] += a * w[i] * b;
        }
        w += half;
    }
    int64_t linear = 0, added = 0;
    for (int i = 0; i < Parts; ++i) {
        linear += part[i];
        part[i] = std::clamp(part[i] >> 12, -32768, 32767);
    }
    for (int u = 0; u < Units; ++u) {
        int32_t sum = offsets[0][u] + offsets[1][u] + offsets[2][u] + offsets[3][u];
        for (int i = 0; i < Parts; ++i)
            sum += part[i] * net.partWeights[i / 2 * 2 * Units + 2 * u + i % 2];
        added += std::clamp(sum >> 10, 0, QA * QA * QB / 4096) * out[u];
    }
#endif
    return linear / QA + (added * 257 >> 14); // a unit times a weight of 1 is 1016 * 1024, and 257 / 2^14 makes QA * QB of it
}

} // namespace

bool NNUE::load(const std::string& path) {
    std::ifstream in(path, std::ios::binary | std::ios::ate);
    if (!in)
        return false;
    Vector<char> bytes(size_t(in.tellg()));
    in.seekg(0);
    if (!in.read(bytes.data(), std::streamsize(bytes.size())))
        return false;
    const char* data = bytes.data();
    const size_t size = bytes.size();
    return adopt(data, size, std::move(bytes));
}

bool NNUE::load_embedded() {
#ifdef EVALFILE
    return adopt(chesssi_net, size_t(chesssi_net_end - chesssi_net), {});
#else
    return false;
#endif
}

bool NNUE::save(const std::string& path) {
    std::ofstream out(path, std::ios::binary);
    return net.data && out.write(net.data, std::streamsize(net.size)) && out.flush();
}

bool NNUE::has_embedded() {
#ifdef EVALFILE
    return true;
#else
    return false;
#endif
}

bool NNUE::loaded() {
    return net.data;
}

int NNUE::generation() {
    return loadedGeneration;
}

int NNUE::hidden() {
    return net.hidden + net.threatWidth;
}

void NNUE::refresh(const Position& pos, int16_t* acc) {
    for (Color c : {WHITE, BLACK}) {
        refresh_half(pos, c, acc + c * net.hidden);
        refresh_threats(pos, c, acc + 2 * net.hidden + c * net.threatWidth);
    }
}

void NNUE::apply(const int16_t* prev, int16_t* acc, const Delta& d, const Position& pos) {
    apply_board(prev, acc, d, pos);
}

void NNUE::apply_threats(const int16_t* prev, int16_t* acc, const Delta& d, const Position& pos) {
    ::apply_threats(prev + 2 * net.hidden, acc + 2 * net.hidden, d, pos);
#ifdef CHECK_ACC
    check(acc, d, pos);
#endif
}

int NNUE::evaluate(const Position& pos) {
    const int h = net.hidden, half = h / 2, fed = net.threatWidth / 2;
    const int16_t* acc = pos.accumulator();
    Vector<int16_t> fresh;
    if (!acc) {
        fresh.resize(2 * size_t(hidden()));
        refresh(pos, fresh.data());
        acc = fresh.data();
    }
    const int bucket = std::min((popcount(pos.pieces()) - 2) / 4, net.outBuckets - 1);
    const int16_t* w = net.outWeights + size_t(bucket) * h; // the side to move has the first half
    if (net.partWeights)
        return int((output_with_units(pos, acc, w, bucket) + net.outBias[bucket]) * Scale / (QA * QB));
    int64_t sum = 0;
    for (Color c : {pos.side_to_move(), ~pos.side_to_move()}) {
        const int16_t* x = acc + c * h;
        const int16_t* t = acc + 2 * h + c * net.threatWidth;
        sum += sum_pairs<true>(x, x + half, t, t + fed, w, fed) + sum_pairs<false>(x + fed, x + half + fed, nullptr, nullptr, w + fed, half - fed);
        w += half;
    }
    sum = sum / QA + net.outBias[bucket];
    return int(sum * Scale / (QA * QB));
}
