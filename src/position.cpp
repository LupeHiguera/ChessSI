#include "position.h"

#include "nnue.h"
#include "tt.h"

#include <cstdlib>
#include <sstream>
#include <utility>

namespace {

namespace Zobrist {
uint64_t psq[12][64];
uint64_t castling[16];
uint64_t epFile[8];
uint64_t side;
} // namespace Zobrist

// Castling rights kept after a move touches a square.
int CastlingMask[64];

const std::string PieceChars = "PNBRQKpnbrqk";

// Every move of a knight, bishop, rook, queen or king between two squares, found by the change it
// makes to the position key (Marcel van Kervinck's method, as in Stockfish). Two-choice hashing:
// 3,668 moves in 8,192 slots, each in one of its two.
uint64_t Cuckoo[8192];
Move CuckooMove[8192];
int cuckoo_h1(uint64_t key) { return int(key & 0x1fff); }
int cuckoo_h2(uint64_t key) { return int((key >> 16) & 0x1fff); }

// The squares strictly between two squares on a common rank, file or diagonal; empty otherwise.
Bitboard between(Square a, Square b) {
    int df = file_of(b) - file_of(a), dr = rank_of(b) - rank_of(a);
    if (a == b || (df && dr && std::abs(df) != std::abs(dr)))
        return 0;
    df = (df > 0) - (df < 0);
    dr = (dr > 0) - (dr < 0);
    Bitboard squares = 0;
    for (int f = file_of(a) + df, r = rank_of(a) + dr; make_square(f, r) != b; f += df, r += dr)
        squares |= square_bb(make_square(f, r));
    return squares;
}

} // namespace

void Position::init() {
    uint64_t s = 1070372;
    auto rand64 = [&] {
        s ^= s >> 12;
        s ^= s << 25;
        s ^= s >> 27;
        return s * 2685821657736338717ULL;
    };
    for (auto& piece : Zobrist::psq)
        for (auto& key : piece)
            key = rand64();
    for (auto& key : Zobrist::castling)
        key = rand64();
    for (auto& key : Zobrist::epFile)
        key = rand64();
    Zobrist::side = rand64();

    for (int& mask : CastlingMask)
        mask = 15;
    CastlingMask[make_square(0, 0)] &= ~WHITE_OOO;
    CastlingMask[make_square(7, 0)] &= ~WHITE_OO;
    CastlingMask[make_square(4, 0)] &= ~(WHITE_OO | WHITE_OOO);
    CastlingMask[make_square(0, 7)] &= ~BLACK_OOO;
    CastlingMask[make_square(7, 7)] &= ~BLACK_OO;
    CastlingMask[make_square(4, 7)] &= ~(BLACK_OO | BLACK_OOO);

    for (Piece pc = 0; pc < NO_PIECE; ++pc) {
        if (type_of(pc) == PAWN)
            continue;
        for (Square s1 = 0; s1 < 64; ++s1)
            for (Square s2 = s1 + 1; s2 < 64; ++s2) {
                if (!(attacks_bb(type_of(pc), s1, 0) & square_bb(s2)))
                    continue;
                Move move = make_move(s1, s2);
                uint64_t key = Zobrist::psq[pc][s1] ^ Zobrist::psq[pc][s2] ^ Zobrist::side;
                int i = cuckoo_h1(key);
                while (true) { // an occupant moves to its other slot
                    std::swap(Cuckoo[i], key);
                    std::swap(CuckooMove[i], move);
                    if (move == MOVE_NONE)
                        break;
                    i = i == cuckoo_h1(key) ? cuckoo_h2(key) : cuckoo_h1(key);
                }
            }
    }
}

void Position::put_piece(Piece p, Square s) {
    board[s] = p;
    byType[type_of(p)] |= square_bb(s);
    byColor[color_of(p)] |= square_bb(s);
}

void Position::remove_piece(Square s) {
    Piece p = board[s];
    byType[type_of(p)] &= ~square_bb(s);
    byColor[color_of(p)] &= ~square_bb(s);
    board[s] = NO_PIECE;
}

void Position::move_piece(Square from, Square to) {
    Piece p = board[from];
    Bitboard fromTo = square_bb(from) | square_bb(to);
    byType[type_of(p)] ^= fromTo;
    byColor[color_of(p)] ^= fromTo;
    board[from] = NO_PIECE;
    board[to] = p;
}

uint64_t Position::compute_key() const {
    uint64_t k = 0;
    for (Square s = 0; s < 64; ++s)
        if (board[s] != NO_PIECE)
            k ^= Zobrist::psq[board[s]][s];
    k ^= Zobrist::castling[castling_rights()];
    if (ep_square() != SQ_NONE)
        k ^= Zobrist::epFile[file_of(ep_square())];
    if (stm == BLACK)
        k ^= Zobrist::side;
    return k;
}

bool Position::set(const std::string& fen) {
    std::istringstream is(fen);
    std::string placement, side, castle, ep;
    int rule50 = 0;
    fullmove = 1;
    if (!(is >> placement >> side >> castle >> ep))
        return false;
    is >> rule50 >> fullmove;

    threatsDue = false; // the board they were to be listed from goes now, even if the FEN turns out bad
    byType[0] = byType[1] = byType[2] = byType[3] = byType[4] = byType[5] = 0;
    byColor[WHITE] = byColor[BLACK] = 0;
    for (Piece& p : board)
        p = NO_PIECE;

    int file = 0, rank = 7;
    for (char c : placement) {
        if (c == '/') {
            file = 0;
            --rank;
        } else if (c >= '1' && c <= '8')
            file += c - '0';
        else {
            size_t idx = PieceChars.find(c);
            if (idx == std::string::npos || file > 7 || rank < 0)
                return false;
            put_piece(Piece(idx), make_square(file++, rank));
        }
    }
    if (popcount(pieces(WHITE, KING)) != 1 || popcount(pieces(BLACK, KING)) != 1)
        return false;

    stm = side == "b" ? BLACK : WHITE;

    StateInfo st{};
    for (char c : castle) {
        // Only keep rights whose king and rook are on their home squares.
        Square king = c == 'K' || c == 'Q' ? make_square(4, 0) : make_square(4, 7);
        Color owner = c == 'K' || c == 'Q' ? WHITE : BLACK;
        Square rook = make_square(c == 'K' || c == 'k' ? 7 : 0, rank_of(king));
        if (c != 'K' && c != 'Q' && c != 'k' && c != 'q')
            continue;
        if (board[king] != make_piece(owner, KING) || board[rook] != make_piece(owner, ROOK))
            continue;
        st.castling |= c == 'K' ? WHITE_OO : c == 'Q' ? WHITE_OOO : c == 'k' ? BLACK_OO : BLACK_OOO;
    }

    // An en passant square only counts if a pawn can actually capture there.
    st.ep = SQ_NONE;
    if (ep.size() == 2 && ep[0] >= 'a' && ep[0] <= 'h' && (ep[1] == '3' || ep[1] == '6')) {
        Square s = make_square(ep[0] - 'a', ep[1] - '1');
        if ((PawnAttacks[~stm][s] & pieces(stm, PAWN)) && can_take_en_passant(stm, s))
            st.ep = s;
    }
    st.rule50 = rule50;
    st.captured = NO_PIECE;

    states.clear();
    states.reserve(1024);
    states.push_back(st);
    states.back().key = compute_key();

    accGeneration = NNUE::generation();
    accHidden = NNUE::hidden();
    accTop = 0;
    if (accGeneration) {
        size_t n = 2 * size_t(accHidden);
        if (accStack.size() < 256 * n)
            accStack.resize(256 * n);
        accTop = n;
        NNUE::refresh(*this, accStack.data());
    }
    return true;
}

const int16_t* Position::accumulator() const {
    if (!accGeneration || accGeneration != NNUE::generation())
        return nullptr;
    resolve_threats();
    return accStack.data() + accTop - 2 * size_t(accHidden);
}

// Completes the top accumulator. One that is never read and has no child never gets its threats listed.
// The listing needs the board the move led to: call this before any piece moves.
void Position::resolve_threats() const {
    if (!threatsDue || accGeneration != NNUE::generation())
        return;
    const size_t n = 2 * size_t(accHidden);
    int16_t* acc = accStack.data() + accTop - n;
    NNUE::apply_threats(acc - n, acc, threatDelta, *this);
    threatsDue = false;
}

// Pushes the next ply's accumulator: the current one with the move's piece changes applied, its
// threats left to resolve_threats. Does nothing without accumulators (no network, or one loaded after
// set(): evaluate refreshes then).
// With apply false (a move do_move rejects) it only reserves the slot, which undo_move pops: the
// caller undoes such a move before anything reads its accumulator.
void Position::push_accumulator(const NNUE::Delta& delta, bool apply) {
    if (!accGeneration)
        return;
    if (accGeneration != NNUE::generation()) {
        // The loaded network may have a different width. Discard every stale
        // frame, including ancestors that later moves can undo back to.
        accGeneration = 0;
        accTop = 0;
        threatsDue = false;
        return;
    }
    size_t n = 2 * size_t(accHidden);
    if (accTop + n > accStack.size())
        accStack.resize(2 * accStack.size()); // deeper than ever before; rare
    int16_t* acc = accStack.data() + accTop;
    accTop += n;
    if (apply) {
        NNUE::apply(acc - n, acc, delta, *this);
        threatDelta = delta;
        threatsDue = true;
        if (!lateThreats)
            resolve_threats();
    }
}

std::string Position::fen() const {
    std::string out;
    for (int rank = 7; rank >= 0; --rank) {
        int empty = 0;
        for (int file = 0; file < 8; ++file) {
            Piece p = board[make_square(file, rank)];
            if (p == NO_PIECE)
                ++empty;
            else {
                if (empty)
                    out += char('0' + empty);
                empty = 0;
                out += PieceChars[p];
            }
        }
        if (empty)
            out += char('0' + empty);
        if (rank)
            out += '/';
    }
    out += stm == WHITE ? " w " : " b ";
    int cr = castling_rights();
    if (!cr)
        out += '-';
    if (cr & WHITE_OO) out += 'K';
    if (cr & WHITE_OOO) out += 'Q';
    if (cr & BLACK_OO) out += 'k';
    if (cr & BLACK_OOO) out += 'q';
    out += ' ';
    out += ep_square() == SQ_NONE ? "-" : square_to_string(ep_square());
    out += " " + std::to_string(rule50()) + " " + std::to_string(fullmove);
    return out;
}

std::string Position::pretty() const {
    std::string out = " +---+---+---+---+---+---+---+---+\n";
    for (int rank = 7; rank >= 0; --rank) {
        for (int file = 0; file < 8; ++file) {
            Piece p = board[make_square(file, rank)];
            out += " | ";
            out += p == NO_PIECE ? ' ' : PieceChars[p];
        }
        out += " | " + std::to_string(rank + 1) + "\n +---+---+---+---+---+---+---+---+\n";
    }
    out += "   a   b   c   d   e   f   g   h\n\nFen: " + fen() + "\n";
    return out;
}

bool Position::attacked(Square s, Color by) const {
    Bitboard occ = pieces();
    if ((PawnAttacks[~by][s] & pieces(by, PAWN))
        || (KnightAttacks[s] & pieces(by, KNIGHT))
        || (KingAttacks[s] & pieces(by, KING)))
        return true;
    const BothSliders seen = slider_attacks(s, occ);
    return (seen.bishop & (pieces(by, BISHOP) | pieces(by, QUEEN)))
        || (seen.rook & (pieces(by, ROOK) | pieces(by, QUEEN)));
}

// Whether a pawn of `us` may take en passant on `ep` without leaving its king in check. Only then is the square part of
// the position: two positions with the same legal moves must have the same key, or a repetition goes unseen.
bool Position::can_take_en_passant(Color us, Square ep) const {
    const Square king = lsb(pieces(us, KING)), taken = us == WHITE ? ep - 8 : ep + 8;
    const Bitboard bishops = pieces(~us, BISHOP) | pieces(~us, QUEEN), rooks = pieces(~us, ROOK) | pieces(~us, QUEEN);
    if (KnightAttacks[king] & pieces(~us, KNIGHT))
        return false;
    for (Bitboard b = PawnAttacks[~us][ep] & pieces(us, PAWN); b;) {
        const BothSliders seen = slider_attacks(king, (pieces() & ~square_bb(pop_lsb(b)) & ~square_bb(taken)) | square_bb(ep));
        if (!(seen.bishop & bishops) && !(seen.rook & rooks))
            return true;
    }
    return false;
}

bool Position::do_move(Move m) {
    resolve_threats();
    StateInfo prev = states.back();
    states.push_back(prev);
    StateInfo& st = states.back();
    st.captured = NO_PIECE;
    ++st.rule50;
    ++st.pliesFromNull;
    NNUE::Delta delta;

    Color us = stm, them = ~us;
    Square from = from_sq(m), to = to_sq(m);
    Piece pc = board[from];
    int type = move_type(m);

    if (st.ep != SQ_NONE) {
        st.key ^= Zobrist::epFile[file_of(st.ep)];
        st.ep = SQ_NONE;
    }

    if (type == CASTLING) {
        bool kingside = to > from;
        Square rookFrom = kingside ? from + 3 : from - 4;
        Square rookTo = kingside ? from + 1 : from - 1;
        Piece rook = board[rookFrom];
        move_piece(from, to);
        move_piece(rookFrom, rookTo);
        delta.sub(pc, from);
        delta.add(pc, to);
        delta.sub(rook, rookFrom);
        delta.add(rook, rookTo);
        st.key ^= Zobrist::psq[pc][from] ^ Zobrist::psq[pc][to];
        st.key ^= Zobrist::psq[rook][rookFrom] ^ Zobrist::psq[rook][rookTo];
    } else {
        Square capSq = type == EN_PASSANT ? (us == WHITE ? to - 8 : to + 8) : to;
        Piece captured = board[capSq];
        if (captured != NO_PIECE) {
            remove_piece(capSq);
            delta.sub(captured, capSq);
            st.key ^= Zobrist::psq[captured][capSq];
            st.captured = captured;
            st.rule50 = 0;
        }

        move_piece(from, to);
        delta.sub(pc, from);
        delta.add(pc, to);
        st.key ^= Zobrist::psq[pc][from] ^ Zobrist::psq[pc][to];

        if (type_of(pc) == PAWN) {
            st.rule50 = 0;
            if (type == PROMOTION) {
                Piece promo = make_piece(us, promotion_type(m));
                remove_piece(to);
                put_piece(promo, to);
                delta.addPiece[delta.adds - 1] = promo; // the pawn arrives as the new piece
                st.key ^= Zobrist::psq[pc][to] ^ Zobrist::psq[promo][to];
            } else if (to - from == 16 || from - to == 16) {
                Square ep = (from + to) / 2;
                if ((PawnAttacks[us][ep] & pieces(them, PAWN)) && can_take_en_passant(them, ep)) {
                    st.ep = ep;
                    st.key ^= Zobrist::epFile[file_of(ep)];
                }
            }
        }
    }

    int castling = st.castling & CastlingMask[from] & CastlingMask[to];
    if (castling != st.castling) {
        st.key ^= Zobrist::castling[st.castling] ^ Zobrist::castling[castling];
        st.castling = castling;
    }

    stm = them;
    st.key ^= Zobrist::side;
    if (us == BLACK)
        ++fullmove;

    // The search probes this position's TT entry next; start loading it while the accumulator
    // update runs.
    TT.prefetch(st.key);
    // Legality first: about 23% of updates were for moves rejected here, most of them while in
    // check (docs/research/rejected-nnue-2026-10-25).
    bool legal = !attacked(king_square(us), them);
    push_accumulator(delta, legal);
    return legal;
}

void Position::undo_move(Move m) {
    stm = ~stm;
    Color us = stm;
    if (us == BLACK)
        --fullmove;

    Square from = from_sq(m), to = to_sq(m);
    int type = move_type(m);
    const StateInfo& st = states.back();

    if (type == CASTLING) {
        bool kingside = to > from;
        Square rookFrom = kingside ? from + 3 : from - 4;
        Square rookTo = kingside ? from + 1 : from - 1;
        move_piece(to, from);
        move_piece(rookTo, rookFrom);
    } else {
        if (type == PROMOTION) {
            remove_piece(to);
            put_piece(make_piece(us, PAWN), to);
        }
        move_piece(to, from);
        if (st.captured != NO_PIECE) {
            Square capSq = type == EN_PASSANT ? (us == WHITE ? to - 8 : to + 8) : to;
            put_piece(st.captured, capSq);
        }
    }

    if (accGeneration)
        accTop -= 2 * size_t(accHidden);
    threatsDue = false; // the parent was completed before this move was made
    states.pop_back();
}

void Position::do_null_move() {
    StateInfo prev = states.back();
    states.push_back(prev);
    StateInfo& st = states.back();
    st.captured = NO_PIECE;
    ++st.rule50;
    st.pliesFromNull = 0;
    if (st.ep != SQ_NONE) {
        st.key ^= Zobrist::epFile[file_of(st.ep)];
        st.ep = SQ_NONE;
    }
    stm = ~stm;
    st.key ^= Zobrist::side;
    TT.prefetch(st.key);
}

void Position::undo_null_move() {
    stm = ~stm;
    states.pop_back();
}

bool Position::is_draw(int ply) const {
    const StateInfo& st = states.back();
    if (st.rule50 >= 100)
        return true;

    // One earlier occurrence is a draw only inside the search tree, where the side that repeats chose
    // to. Before the root the opponent may play something else the second time, so that needs two
    // (as in Stockfish).
    int lookback = std::min(std::min(st.rule50, st.pliesFromNull), int(states.size()) - 1);
    int earlier = 0;
    for (int i = 4; i <= lookback; i += 2)
        if (states[states.size() - 1 - i].key == st.key && (i < ply || ++earlier == 2))
            return true;
    return false;
}

// The position i plies back (i odd, so the other side to move) differs from this one by a single piece of
// the side to move on one of two squares, with nothing between them.
bool Position::upcoming_repetition(int ply) const {
    const StateInfo& st = states.back();
    int lookback = std::min(std::min(st.rule50, st.pliesFromNull), int(states.size()) - 1);
    for (int i = 3; i <= lookback && i < ply; i += 2) {
        uint64_t moveKey = st.key ^ states[states.size() - 1 - i].key;
        int slot = cuckoo_h1(moveKey);
        if (Cuckoo[slot] != moveKey) {
            slot = cuckoo_h2(moveKey);
            if (Cuckoo[slot] != moveKey)
                continue;
        }
        Move move = CuckooMove[slot];
        Piece moved = piece_on(from_sq(move));
        if (moved == NO_PIECE)
            moved = piece_on(to_sq(move));
        if (color_of(moved) == side_to_move() && !(between(from_sq(move), to_sq(move)) & pieces()))
            return true;
    }
    return false;
}

std::string square_to_string(Square s) {
    return {char('a' + file_of(s)), char('1' + rank_of(s))};
}

std::string move_to_uci(Move m) {
    if (m == MOVE_NONE)
        return "0000";
    std::string out = square_to_string(from_sq(m)) + square_to_string(to_sq(m));
    if (move_type(m) == PROMOTION)
        out += "nbrq"[promotion_type(m) - KNIGHT];
    return out;
}
