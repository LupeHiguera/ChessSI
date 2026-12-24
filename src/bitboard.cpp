#include "bitboard.h"

Bitboard PawnAttacks[2][64];
Bitboard KnightAttacks[64];
Bitboard KingAttacks[64];
SliderMasks LineMasks[64];
uint8_t RankAttacks[8][64];

namespace {

Bitboard leaper_attacks(Square s, const int (*deltas)[2], int count) {
    Bitboard attacks = 0;
    for (int i = 0; i < count; ++i) {
        int f = file_of(s) + deltas[i][0], r = rank_of(s) + deltas[i][1];
        if (f >= 0 && f < 8 && r >= 0 && r < 8)
            attacks |= square_bb(make_square(f, r));
    }
    return attacks;
}

// The squares from s along direction (df, dr) and its opposite, up to and including the first piece each way.
Bitboard walk_line(Square s, Bitboard occ, int df, int dr) {
    Bitboard attacks = 0;
    for (int sign = 1; sign >= -1; sign -= 2) {
        int f = file_of(s) + sign * df, r = rank_of(s) + sign * dr;
        while (f >= 0 && f < 8 && r >= 0 && r < 8) {
            Square t = make_square(f, r);
            attacks |= square_bb(t);
            if (occ & square_bb(t))
                break;
            f += sign * df;
            r += sign * dr;
        }
    }
    return attacks;
}

} // namespace

void Bitboards::init() {
    static constexpr int KnightDeltas[8][2] = {{1, 2}, {2, 1}, {2, -1}, {1, -2}, {-1, -2}, {-2, -1}, {-2, 1}, {-1, 2}};
    static constexpr int KingDeltas[8][2] = {{1, 0}, {1, 1}, {0, 1}, {-1, 1}, {-1, 0}, {-1, -1}, {0, -1}, {1, -1}};
    static constexpr int WhitePawnDeltas[2][2] = {{-1, 1}, {1, 1}};
    static constexpr int BlackPawnDeltas[2][2] = {{-1, -1}, {1, -1}};

    for (Square s = 0; s < 64; ++s) {
        KnightAttacks[s] = leaper_attacks(s, KnightDeltas, 8);
        KingAttacks[s] = leaper_attacks(s, KingDeltas, 8);
        PawnAttacks[WHITE][s] = leaper_attacks(s, WhitePawnDeltas, 2);
        PawnAttacks[BLACK][s] = leaper_attacks(s, BlackPawnDeltas, 2);
        LineMasks[s] = {walk_line(s, 0, 1, 1), walk_line(s, 0, 0, 1), walk_line(s, 0, 1, -1), 0};
    }
    for (int file = 0; file < 8; ++file)
        for (int inner = 0; inner < 64; ++inner)
            RankAttacks[file][inner] = uint8_t(walk_line(make_square(file, 0), Bitboard(inner) << 1, 1, 0));
}
