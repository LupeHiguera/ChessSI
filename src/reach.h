#pragma once

// Attacks of whole sets of pieces at once. Read backwards they answer "from which squares would a piece of this type
// attack one of these?", since every attack but a pawn's goes both ways.

#include "bitboard.h"

#if defined(__AVX2__)
#include <immintrin.h>
#endif

constexpr Bitboard pawn_reach_west(Bitboard b, Color c) { return c == WHITE ? (b & ~FILE_A) << 7 : (b & ~FILE_A) >> 9; }
constexpr Bitboard pawn_reach_east(Bitboard b, Color c) { return c == WHITE ? (b & ~FILE_H) << 9 : (b & ~FILE_H) >> 7; }
constexpr Bitboard pawn_reach(Bitboard b, Color c) { return pawn_reach_west(b, c) | pawn_reach_east(b, c); }

constexpr Bitboard knight_reach(Bitboard b) {
    const Bitboard one = (b & ~FILE_H) << 1 | (b & ~FILE_A) >> 1;
    const Bitboard two = (b & ~(FILE_H | FILE_H >> 1)) << 2 | (b & ~(FILE_A | FILE_A << 1)) >> 2;
    return one << 16 | one >> 16 | two << 8 | two >> 8;
}

// With the squares of the kings themselves.
constexpr Bitboard king_reach(Bitboard b) {
    const Bitboard row = b | (b & ~FILE_H) << 1 | (b & ~FILE_A) >> 1;
    return row | row << 8 | row >> 8;
}

// What rooks on one set and bishops on another attack. A square counts as attacked twice if two of the eight directions
// reach it: along one direction only the nearest slider does.
struct SliderReach {
    Bitboard rook = 0, bishop = 0, twice = 0;

    SliderReach(Bitboard rooks, Bitboard bishops, Bitboard occ) {
#if defined(__AVX2__)
        // North, east, north-east and north-west in one register, their opposites in the other; three doublings carry
        // each ray over the free squares, and a last step takes it onto the first piece.
        const __m256i one = _mm256_setr_epi64x(8, 1, 9, 7), two = _mm256_setr_epi64x(16, 2, 18, 14), four = _mm256_setr_epi64x(32, 4, 36, 28);
        const __m256i upEdge = _mm256_setr_epi64x(-1, (long long)~FILE_A, (long long)~FILE_A, (long long)~FILE_H);
        const __m256i downEdge = _mm256_setr_epi64x(-1, (long long)~FILE_H, (long long)~FILE_H, (long long)~FILE_A);
        const __m256i free = _mm256_set1_epi64x((long long)~occ);
        __m256i up = _mm256_setr_epi64x((long long)rooks, (long long)rooks, (long long)bishops, (long long)bishops), down = up;
        __m256i p = _mm256_and_si256(free, upEdge), q = _mm256_and_si256(free, downEdge);
        up = _mm256_or_si256(up, _mm256_and_si256(p, _mm256_sllv_epi64(up, one)));
        down = _mm256_or_si256(down, _mm256_and_si256(q, _mm256_srlv_epi64(down, one)));
        p = _mm256_and_si256(p, _mm256_sllv_epi64(p, one));
        q = _mm256_and_si256(q, _mm256_srlv_epi64(q, one));
        up = _mm256_or_si256(up, _mm256_and_si256(p, _mm256_sllv_epi64(up, two)));
        down = _mm256_or_si256(down, _mm256_and_si256(q, _mm256_srlv_epi64(down, two)));
        p = _mm256_and_si256(p, _mm256_sllv_epi64(p, two));
        q = _mm256_and_si256(q, _mm256_srlv_epi64(q, two));
        up = _mm256_or_si256(up, _mm256_and_si256(p, _mm256_sllv_epi64(up, four)));
        down = _mm256_or_si256(down, _mm256_and_si256(q, _mm256_srlv_epi64(down, four)));
        up = _mm256_and_si256(_mm256_sllv_epi64(up, one), upEdge);
        down = _mm256_and_si256(_mm256_srlv_epi64(down, one), downEdge);
        const __m256i once = _mm256_or_si256(up, down), both = _mm256_and_si256(up, down);
        const __m128i o = _mm256_castsi256_si128(once), d = _mm256_extracti128_si256(once, 1);
        const __m128i t = _mm_or_si128(_mm_or_si128(_mm256_castsi256_si128(both), _mm256_extracti128_si256(both, 1)), _mm_and_si128(o, d));
        const Bitboard o0 = Bitboard(_mm_cvtsi128_si64(o)), o1 = Bitboard(_mm_extract_epi64(o, 1));
        const Bitboard d0 = Bitboard(_mm_cvtsi128_si64(d)), d1 = Bitboard(_mm_extract_epi64(d, 1));
        rook = o0 | o1;
        bishop = d0 | d1;
        twice = Bitboard(_mm_cvtsi128_si64(t)) | Bitboard(_mm_extract_epi64(t, 1)) | ((o0 | d0) & (o1 | d1));
#else
        auto add = [&](Bitboard a, Bitboard& own) {
            twice |= (rook | bishop) & a;
            own |= a;
        };
        for (Bitboard b = rooks; b;)
            add(rook_attacks(pop_lsb(b), occ), rook);
        for (Bitboard b = bishops; b;)
            add(bishop_attacks(pop_lsb(b), occ), bishop);
#endif
    }
};
