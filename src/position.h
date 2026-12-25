#pragma once

#include <climits>
#include <string>
#include <vector>

#include "bitboard.h"
#include "nnue.h"

inline const std::string StartFEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

// Everything do_move changes that undo_move cannot recompute.
struct StateInfo {
    uint64_t key;
    int castling;
    Square ep;
    int rule50;
    Piece captured;
    int pliesFromNull = 0; // repetitions cannot reach back past a null move
};

class Position {
public:
    static void init();

    // Returns false if the FEN cannot be parsed.
    bool set(const std::string& fen);
    std::string fen() const;
    std::string pretty() const;

    Bitboard pieces() const { return byColor[WHITE] | byColor[BLACK]; }
    Bitboard pieces(Color c) const { return byColor[c]; }
    Bitboard pieces(PieceType pt) const { return byType[pt]; }
    Bitboard pieces(Color c, PieceType pt) const { return byColor[c] & byType[pt]; }
    Piece piece_on(Square s) const { return board[s]; }
    Color side_to_move() const { return stm; }
    Square king_square(Color c) const { return lsb(pieces(c, KING)); }
    Square ep_square() const { return states.back().ep; }
    int castling_rights() const { return states.back().castling; }
    int rule50() const { return states.back().rule50; }
    int game_ply() const { return 2 * (fullmove - 1) + (stm == BLACK); }
    uint64_t key() const { return states.back().key; }
    Piece captured_piece() const { return states.back().captured; }

    bool attacked(Square s, Color by) const;
    bool can_take_en_passant(Color us, Square ep) const;
    bool in_check() const { return attacked(king_square(stm), ~stm); }

    // Plays a pseudo-legal move and returns whether it was legal (the mover's
    // king is not left in check). Always pair with undo_move, legal or not.
    bool do_move(Move m);
    void undo_move(Move m);

    // Passes the turn. Only for null-move pruning; never while in check.
    void do_null_move();
    void undo_null_move();

    // Fifty-move rule or any repetition since the last irreversible move.
    // ply: distance from the search root. 0 counts none inside the tree, the rule that ends a game:
    // the position's third occurrence.
    bool is_draw(int ply) const;

    // Whether one reversible move of a piece other than a pawn joins this position to an earlier one
    // of the search line. ply: distance from the search root; the root and the game before it do not count.
    bool upcoming_repetition(int ply) const;

    // The NNUE accumulator for this ply, or nullptr if none matches the loaded network.
    const int16_t* accumulator() const;

    // Whether the next moves may leave their threat updates waiting (resolve_threats). The search clears it below a position
    // without a table entry, whose children are nearly all evaluated. A hint about speed only: no value depends on it.
    bool lateThreats = true;

private:
    void put_piece(Piece p, Square s);
    void remove_piece(Square s);
    void move_piece(Square from, Square to);
    uint64_t compute_key() const;
    void push_accumulator(const NNUE::Delta& delta, bool apply = true);
    void resolve_threats() const;

    // One NNUE accumulator per ply, 2 * accHidden values each, for network accGeneration (0: none).
    // The first accTop values are in use. The buffer only grows, so moves never resize it (a resize
    // would zero-fill each new accumulator before the update overwrites it).
    // The top one's threats wait in threatDelta while threatsDue is set; every one below is complete.
    mutable NNUE::Vector<int16_t> accStack;
    mutable NNUE::Delta threatDelta;
    mutable bool threatsDue = false;
    size_t accTop = 0;
    int accGeneration = 0;
    int accHidden = 0;

    Bitboard byType[6] = {};
    Bitboard byColor[2] = {};
    Piece board[64];
    Color stm = WHITE;
    int fullmove = 1;
    std::vector<StateInfo> states;
};

std::string square_to_string(Square s);
std::string move_to_uci(Move m);
