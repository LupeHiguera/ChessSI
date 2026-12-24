#pragma once

#include <bit>
#if defined(__AVX2__)
#include <immintrin.h>
#endif

#include "types.h"

constexpr Bitboard FILE_A = 0x0101010101010101ULL;
constexpr Bitboard FILE_H = FILE_A << 7;
constexpr Bitboard RANK_1 = 0xFFULL;
constexpr Bitboard RANK_2 = RANK_1 << 8;
constexpr Bitboard RANK_3 = RANK_1 << 16;
constexpr Bitboard RANK_6 = RANK_1 << 40;
constexpr Bitboard RANK_7 = RANK_1 << 48;
constexpr Bitboard RANK_8 = RANK_1 << 56;

constexpr Bitboard square_bb(Square s) { return 1ULL << s; }
constexpr Bitboard file_bb(Square s) { return FILE_A << file_of(s); }
constexpr Bitboard rank_bb(Square s) { return RANK_1 << (8 * rank_of(s)); }

inline int popcount(Bitboard b) { return std::popcount(b); }
inline Square lsb(Bitboard b) { return std::countr_zero(b); }
inline Square pop_lsb(Bitboard& b) {
    Square s = lsb(b);
    b &= b - 1;
    return s;
}

extern Bitboard PawnAttacks[2][64];
extern Bitboard KnightAttacks[64];
extern Bitboard KingAttacks[64];

// The lines through a square, each without the square itself. Diagonal and file first: that puts the two
// halves of a bishop's attacks, and the file with nothing, in the same places of the two 128-bit halves.
struct alignas(32) SliderMasks {
    Bitboard diag, file, anti;
    Bitboard none; // always 0
};

extern SliderMasks LineMasks[64];
extern uint8_t RankAttacks[8][64]; // by file and the six inner squares of the rank

// Attacks along a file or diagonal. Subtracting the slider's bit borrows up to the first piece above it, and the
// same on the byte-reversed board finds the first piece below. It needs at most one square of the line on each rank.
inline Bitboard line_attacks(Square s, Bitboard occ, Bitboard mask) {
    const Bitboard o = occ & mask, r = square_bb(s);
    return ((o - r) ^ __builtin_bswap64(__builtin_bswap64(o) - __builtin_bswap64(r))) & mask;
}

inline Bitboard rank_attacks(Square s, Bitboard occ) {
    const int shift = 8 * rank_of(s);
    return Bitboard(RankAttacks[file_of(s)][(occ >> (shift + 1)) & 63]) << shift;
}

inline Bitboard rook_attacks(Square s, Bitboard occ) {
    return line_attacks(s, occ, LineMasks[s].file) | rank_attacks(s, occ);
}
inline Bitboard bishop_attacks(Square s, Bitboard occ) {
    return line_attacks(s, occ, LineMasks[s].diag) | line_attacks(s, occ, LineMasks[s].anti);
}

struct BothSliders {
    Bitboard bishop, rook;
};

// Both at once, in one register with AVX2.
inline BothSliders slider_attacks(Square s, Bitboard occ) {
#if defined(__AVX2__)
    const __m256i mask = _mm256_load_si256(reinterpret_cast<const __m256i*>(&LineMasks[s]));
    const __m256i reverse = _mm256_setr_epi8(7, 6, 5, 4, 3, 2, 1, 0, 15, 14, 13, 12, 11, 10, 9, 8,
                                             7, 6, 5, 4, 3, 2, 1, 0, 15, 14, 13, 12, 11, 10, 9, 8);
    const __m256i o = _mm256_and_si256(_mm256_set1_epi64x(int64_t(occ)), mask);
    const __m256i r = _mm256_set1_epi64x(int64_t(square_bb(s)));
    const __m256i up = _mm256_sub_epi64(o, r);
    const __m256i down = _mm256_sub_epi64(_mm256_shuffle_epi8(o, reverse), _mm256_shuffle_epi8(r, reverse));
    const __m256i lines = _mm256_and_si256(_mm256_xor_si256(up, _mm256_shuffle_epi8(down, reverse)), mask);
    const __m128i both = _mm_or_si128(_mm256_castsi256_si128(lines), _mm256_extracti128_si256(lines, 1));
    return {Bitboard(_mm_cvtsi128_si64(both)), Bitboard(_mm_extract_epi64(both, 1)) | rank_attacks(s, occ)};
#else
    return {bishop_attacks(s, occ), rook_attacks(s, occ)};
#endif
}

inline Bitboard queen_attacks(Square s, Bitboard occ) {
    const BothSliders a = slider_attacks(s, occ);
    return a.bishop | a.rook;
}

inline Bitboard attacks_bb(PieceType pt, Square s, Bitboard occ) {
    switch (pt) {
    case KNIGHT: return KnightAttacks[s];
    case BISHOP: return bishop_attacks(s, occ);
    case ROOK:   return rook_attacks(s, occ);
    case QUEEN:  return queen_attacks(s, occ);
    default:     return KingAttacks[s];
    }
}

namespace Bitboards {
void init();
}
