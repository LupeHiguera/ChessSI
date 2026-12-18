#include "search.h"

#include <algorithm>
#include <array>
#include <chrono>
#include <climits>
#include <cmath>
#include <memory>
#include <sstream>
#include <thread>
#include <vector>

#if defined(__AVX2__)
#include <immintrin.h>
#endif

#include "eval.h"
#include "movegen.h"
#include "tt.h"
#include "uci.h"

// Baseline search: iterative deepening, principal variation search, a
// transposition table, check extension, and captures-only quiescence search
// with MVV-LVA ordering, killer moves, a history heuristic with continuation
// history (one and two plies back), null-move pruning,
// late move reductions, late move pruning, futility pruning, SEE pruning in
// quiescence and aspiration windows. Other pruning is left out on purpose: each
// is a separate experiment for the ideas log. With more than one thread, helper
// threads search the same root and share only the transposition table (Lazy SMP).

std::atomic<bool> Search::stop{false};

namespace {

using Clock = std::chrono::steady_clock;


// Squares strictly past the potential blocker, seen from its king. An empty ray
// rules out an absolute pin without a sliding attack lookup.
constexpr auto BehindKingBlocker = [] {
    std::array<std::array<Bitboard, 64>, 64> rays{};
    for (Square king = 0; king < 64; ++king)
        for (Square from = 0; from < 64; ++from) {
            int df = file_of(from) - file_of(king), dr = rank_of(from) - rank_of(king);
            if (from == king || (df && dr && std::abs(df) != std::abs(dr)))
                continue;
            df = (df > 0) - (df < 0);
            dr = (dr > 0) - (dr < 0);
            for (int f = file_of(from) + df, r = rank_of(from) + dr;
                 unsigned(f) < 8 && unsigned(r) < 8; f += df, r += dr)
                rays[king][from] |= square_bb(make_square(f, r));
        }
    return rays;
}();

// For two squares on a common rank, file or diagonal: the squares strictly between them, and every
// square of that line. Both empty for any other pair.
struct LineTables {
    Bitboard between[64][64] = {};
    Bitboard line[64][64] = {};
};
constexpr LineTables Lines = [] {
    LineTables t{};
    for (Square a = 0; a < 64; ++a)
        for (Square b = 0; b < 64; ++b) {
            int df = file_of(b) - file_of(a), dr = rank_of(b) - rank_of(a);
            if (a == b || (df && dr && std::abs(df) != std::abs(dr)))
                continue;
            df = (df > 0) - (df < 0);
            dr = (dr > 0) - (dr < 0);
            for (int f = file_of(a) + df, r = rank_of(a) + dr; make_square(f, r) != b; f += df, r += dr)
                t.between[a][b] |= square_bb(make_square(f, r));
            for (int f = file_of(a), r = rank_of(a); unsigned(f) < 8 && unsigned(r) < 8; f += df, r += dr)
                t.line[a][b] |= square_bb(make_square(f, r));
            for (int f = file_of(a), r = rank_of(a); unsigned(f) < 8 && unsigned(r) < 8; f -= df, r -= dr)
                t.line[a][b] |= square_bb(make_square(f, r));
        }
    return t;
}();

constexpr int PieceValue[7] = {100, 320, 330, 500, 900, 0, 0};

// Search constants. A normal build compiles them in. `make TUNE=1` turns each into a UCI spin option
// (name, default, min, max) so scripts/spsa.py can tune them; the `tune` command lists them.
#ifdef TUNE
struct TuneParam {
    const char* name;
    int* value;
    int def, lo, hi;
};
std::vector<TuneParam>& tune_params() {
    static std::vector<TuneParam> params;
    return params;
}
struct TuneRegistration {
    TuneRegistration(const char* name, int* value, int lo, int hi) { tune_params().push_back({name, value, *value, lo, hi}); }
};
#define PARAM(name, def, lo, hi) \
    int name = def;              \
    const TuneRegistration tuneRegistration##name(#name, &name, lo, hi);
#else
#define PARAM(name, def, lo, hi) constexpr int name = def;
#endif

PARAM(RfpMargin, 77, 30, 200)
PARAM(RfpDepth, 5, 2, 10)
PARAM(NmpBase, 3, 1, 6)
PARAM(NmpDepthDiv, 3, 2, 8)
PARAM(NmpEvalDiv, 200, 50, 600)
PARAM(NmpEvalMax, 3, 0, 6)
PARAM(IirDepth, 4, 2, 8)
PARAM(LmpBase, 6, 2, 16)
PARAM(LmpDepth, 7, 3, 12)
PARAM(FutMargin, 127, 40, 300)
PARAM(FutDepth, 6, 2, 12)
PARAM(SeeQuiet, 60, 10, 150)
PARAM(SeeCapture, 30, 5, 90)
PARAM(SeeDepth, 6, 2, 12)
PARAM(SingDepth, 8, 4, 12)
PARAM(SingMargin, 16, 4, 64) // sixteenths of a point per ply of depth
PARAM(DextMargin, 30, 5, 120)
PARAM(HistMul, 300, 100, 600)
PARAM(HistOff, 250, 0, 600)
PARAM(HistMax, 1600, 600, 4000)
PARAM(LmrBase, 82, 20, 160) // hundredths
PARAM(LmrDiv, 225, 100, 320) // hundredths
PARAM(LmrMoves, 4, 1, 10)
PARAM(AspDelta, 22, 8, 60)
PARAM(CorrMinor, 32, 0, 128) // sixty-fourths of the pawn table's weight
PARAM(CorrMajor, 32, 0, 128)
constexpr int DeeperMargin = 45;
constexpr int ProbCutMargin = 280; // raw eval units above beta

// Candidate ideas, each behind a switch. A normal build compiles every one out. `make MUX=1` turns
// each into a UCI check option, off by default, so one test engine plays any combination; the
// `features` command lists them.
#ifdef MUX
struct Feature {
    const char* name;
    bool* value;
};
std::vector<Feature>& features() {
    static std::vector<Feature> list;
    return list;
}
struct FeatureRegistration {
    FeatureRegistration(const char* name, bool* value) { features().push_back({name, value}); }
};
#define FEATURE(name)  \
    bool name = false; \
    const FeatureRegistration featureRegistration##name(#name, &name);
#else
#define FEATURE(name) constexpr bool name = false;
#endif

FEATURE(FiftyScale) // the network's eval shrinks toward zero as the fifty-move counter runs
FEATURE(TtCutDepth) // a TT cutoff on a fail high needs an entry one ply deeper than the node
FEATURE(UpcomingRep) // a node that can repeat a position of its line in one move is worth at least a draw
FEATURE(CounterMove) // the quiet move that last refuted the previous move is ordered after the killers
FEATURE(ContHist4) // continuation history also follows our own move four plies back
FEATURE(QsFailFirm) // quiescence fail highs return the midpoint of their score and beta
FEATURE(CaptFutility) // futility pruning for captures: eval + victim + margin still at or below alpha
// Stockfish's piece values times 1.11 (its 304 units per 100 cp to ChessSI's 337), raw eval units.
constexpr int CaptFutValue[6] = {231, 867, 916, 1416, 2817, 0};
FEATURE(LmrCheck) // late quiet moves that give check are reduced too, a ply less than the others
FEATURE(FutLmrDepth) // quiet futility on the depth after the late move reduction, with a base margin
FEATURE(RfpCorr) // the reverse futility margin grows with the size of the eval's history correction
FEATURE(RefuteShift) // a late move that beat the reply refuting its siblings, only to lose to another, gets a ply more
FEATURE(TtEvalGap) // late quiets reduce a ply less where the TT's bound lies a pawn or more from the static eval

// Late move reduction in plies, by depth and move number (both capped at 63).
struct ReductionTable {
    int r[64][64] = {};
    ReductionTable() { fill(); }
    void fill() {
        for (int d = 1; d < 64; ++d)
            for (int n = 1; n < 64; ++n)
                r[d][n] = int(LmrBase / 100.0 + std::log(d) * std::log(n) / (LmrDiv / 100.0));
    }
};
#ifdef TUNE
ReductionTable Reductions;
#else
const ReductionTable Reductions;
#endif

// Correction history (Caissa 2023, then Alexandria and Stockfish): how far the static eval has
// been off from search results in positions with the same pawns and side to move. The main
// thread's table lasts the whole game; helper threads keep their own, fresh for each search.
// Entries are in 1/16 cp, so a correction never exceeds 64 cp.
constexpr int CorrHistSize = 16384;
constexpr int CorrHistLimit = 1024;
int16_t mainCorrHist[2][CorrHistSize];
// Non-pawn correction history (Alexandria, Stockfish): the same idea keyed by one side's
// non-pawn pieces (knights, bishops, rooks, queens and king), one table per keyed colour.
int16_t mainNonPawnCorrHist[2][2][CorrHistSize]; // [side to move][keyed colour][hash]
// Minor-piece and major-piece correction history (Stockfish, Reckless, PlentyChess): the same idea
// keyed by where both sides' knights, bishops and kings stand, and by their rooks, queens and kings.
int16_t mainPieceCorrHist[2][2][CorrHistSize]; // [side to move][minor, major][hash]

// Continuation history: how a quiet move fared immediately after the move one ply back and the move
// two plies back. Both distances share one table, indexed
// [earlier piece * 64 + its target][moved piece * 64 + its target]. The main thread keeps it for
// the game and halves it at each new search. Zeroing it on every `go` was the first try, and that
// pre-screen failed: the table never held more than one search. Helper threads leave it unused
// (about 1.2 MB each). Entries are int16_t: gravity keeps them within +/-16,384, and half the
// footprint of int leaves more of a core's L2 to the network and the TT.
constexpr int ContHistStride = 12 * 64;
static_assert(NO_PIECE == 12, "continuation history is indexed by piece 0..11");
int16_t mainContHist[ContHistStride][ContHistStride];

int pawn_index(const Position& pos) {
    uint64_t h = pos.pieces(WHITE, PAWN) * 0x9E3779B97F4A7C15ull ^ pos.pieces(BLACK, PAWN) * 0xC2B2AE3D27D4EB4Full;
    h ^= h >> 31;
    h *= 0xBF58476D1CE4E5B9ull;
    return int(h >> 50); // top 14 bits: 0 to CorrHistSize - 1
}

int nonpawn_index(const Position& pos, Color c) {
    uint64_t h = (pos.pieces(c) & ~pos.pieces(PAWN)) * 0x9E3779B97F4A7C15ull;
    h ^= pos.pieces(c, KNIGHT) * 0xD6E8FEB86659FD93ull ^ pos.pieces(c, BISHOP) * 0xC2B2AE3D27D4EB4Full
       ^ pos.pieces(c, ROOK) * 0x165667B19E3779F9ull ^ pos.pieces(c, QUEEN) * 0x27D4EB2F165667C5ull;
    h ^= h >> 31;
    h *= 0xBF58476D1CE4E5B9ull;
    h ^= h >> 29;
    return int(h >> 50);
}

// Both sides' pieces of types a and b and their kings. Each product is folded, high half onto
// low: the low half alone packs everything on the eighth rank into the hash's top byte.
int piece_index(const Position& pos, PieceType a, PieceType b) {
    auto fold = [](uint64_t x, uint64_t k) {
        unsigned __int128 p = static_cast<unsigned __int128>(x) * k;
        return uint64_t(p) ^ uint64_t(p >> 64);
    };
    Bitboard keyed = pos.pieces(a) | pos.pieces(b) | pos.pieces(KING);
    uint64_t h = fold(pos.pieces(a), 0x9E3779B97F4A7C15ull) ^ fold(pos.pieces(b), 0xC2B2AE3D27D4EB4Full)
               ^ fold(pos.pieces(KING), 0x165667B19E3779F9ull) ^ fold(pos.pieces(WHITE) & keyed, 0xD6E8FEB86659FD93ull);
    return int(fold(h, 0xBF58476D1CE4E5B9ull) >> 50);
}

int threadCount = 1; // the UCI Threads option

struct Searcher {
    Position& pos;
    SearchLimits limits;
    Clock::time_point start = Clock::now();
    int64_t softLimit = 0; // stop deepening after this many ms (0 = none)
    int64_t hardLimit = 0; // abort the search after this many ms (0 = none)
    int64_t baseSoft = 0;  // the soft limit before stability scaling (0 = no clock)
    uint64_t nodes = 0;
    bool stopped = false;
    // Helper threads only: set by the main thread to stop them, and their node
    // count so far, for the main thread's info lines.
    const std::atomic<bool>* abort = nullptr;
    std::atomic<uint64_t> sharedNodes{0};

    Move pv[MAX_PLY + 1][MAX_PLY + 1];
    int pvLength[MAX_PLY + 1];
    Move killers[MAX_PLY + 1][2] = {};
    Move counterMoves[12][64] = {}; // CounterMove: [piece][to] of the previous move -> the quiet that cut
    int16_t history[2][64][64] = {}; // [side to move][from][to], quiet moves only
    int16_t ownCorrHist[2][CorrHistSize] = {};
    int16_t (*corrHist)[CorrHistSize] = ownCorrHist; // the main thread's points to mainCorrHist
    int16_t ownNonPawnCorrHist[2][2][CorrHistSize] = {};
    int16_t (*nonPawnCorrHist)[2][CorrHistSize] = ownNonPawnCorrHist; // main thread: mainNonPawnCorrHist
    int16_t ownPieceCorrHist[2][2][CorrHistSize] = {};
    int16_t (*pieceCorrHist)[2][CorrHistSize] = ownPieceCorrHist; // main thread: mainPieceCorrHist
    Move moveStack[MAX_PLY + 1] = {}; // move played at each ply; MOVE_NONE = null move
    Move excluded[MAX_PLY + 1] = {};  // move a singular search leaves out at each ply
    int rootDepth = 0;
    int doubleExt[MAX_PLY + 2] = {};    // double extensions on the line to each ply
    Piece pieceStack[MAX_PLY + 1] = {}; // piece that played it
    int evalStack[MAX_PLY + 1] = {};    // static eval at each ply of the current line; -VALUE_INF in check
    int16_t (*contHist)[ContHistStride] = nullptr; // the main thread's points to mainContHist
    uint64_t rootNodes[64][64] = {}; // [from][to]: nodes spent under each root move, this whole search
    int lastCorrection = 0; // RfpCorr: the correction history's term in the last corrected_eval
    // RefuteShift, by ply: the move a node cut off with in its move loop (none if it returned any other
    // way), the reply its parent asks about, and whether that reply was searched at full depth and failed.
    Move refuter[MAX_PLY + 2] = {};
    Move probe[MAX_PLY + 2] = {};
    bool probeFailed[MAX_PLY + 2] = {};

    Searcher(Position& p, const SearchLimits& l) : pos(p), limits(l) {}

    int64_t elapsed() const {
        return std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now() - start).count();
    }

    void set_time_limits() {
        constexpr int64_t overhead = 50;
        Color us = pos.side_to_move();
        if (limits.movetime) {
            softLimit = hardLimit = std::max<int64_t>(1, limits.movetime - overhead);
        } else if (limits.time[us]) {
            int64_t available = std::max<int64_t>(1, limits.time[us] - overhead);
            int movesToGo = limits.movestogo ? limits.movestogo : 25;
            // At least 1 ms each: 0 means "no limit", which with a nearly empty clock and no
            // increment would search until told to stop.
            baseSoft = softLimit = std::max<int64_t>(1, std::min(available, available / movesToGo + limits.inc[us] * 3 / 4));
            hardLimit = std::min(available, softLimit * 3);
        }
    }

    void check_limits() {
        if ((nodes & 1023) != 0)
            return;
        if (abort) { // a helper: the main thread keeps the clock and the node limit
            sharedNodes.store(nodes, std::memory_order_relaxed);
            if (abort->load(std::memory_order_relaxed))
                stopped = true;
            return;
        }
        if (Search::stop || (hardLimit && elapsed() >= hardLimit) || (limits.nodes && nodes >= limits.nodes))
            stopped = true;
    }

    bool is_quiet(Move m) const {
        return pos.piece_on(to_sq(m)) == NO_PIECE && move_type(m) != EN_PASSANT && move_type(m) != PROMOTION;
    }

    // What quiet_gives_check needs of a position, the same for every move tried in it: the squares
    // from which each piece type attacks the enemy king, and the pieces that alone stand between
    // that king and one of our sliders. Filled at the first move asked about.
    struct CheckSquares {
        Bitboard direct[6]; // by piece type; none for a king
        Bitboard blockers;
        Square king = SQ_NONE;
    };

    void fill(CheckSquares& cs) const {
        Color us = pos.side_to_move();
        Square ksq = cs.king = pos.king_square(~us);
        Bitboard occ = pos.pieces();
        Bitboard bishops = pos.pieces(us, BISHOP) | pos.pieces(us, QUEEN), rooks = pos.pieces(us, ROOK) | pos.pieces(us, QUEEN);
        cs.direct[PAWN] = PawnAttacks[~us][ksq];
        cs.direct[KNIGHT] = KnightAttacks[ksq];
        cs.direct[BISHOP] = bishop_attacks(ksq, occ);
        cs.direct[ROOK] = rook_attacks(ksq, occ);
        cs.direct[QUEEN] = cs.direct[BISHOP] | cs.direct[ROOK];
        cs.direct[KING] = 0;
        cs.blockers = 0;
        for (Bitboard snipers = (bishop_attacks(ksq, 0) & bishops) | (rook_attacks(ksq, 0) & rooks); snipers;) {
            Bitboard between = Lines.between[ksq][pop_lsb(snipers)] & occ;
            if (between && !(between & (between - 1)))
                cs.blockers |= between;
        }
    }

    // Whether quiet move m gives check: directly from its new square, or by uncovering one of our
    // sliders on the enemy king. Castling checks only through the rook's new square.
    //
    // The enemy king is not in check now, so a slider reaches it from `to` exactly when `to` is one
    // of the squares a slider on the king's square would reach (the piece's own old square cannot
    // lie between: it would be giving check from there), and one of our other sliders reaches it
    // exactly when the moved piece was the only one in between and leaves that line.
    bool quiet_gives_check(Move m, CheckSquares& cs) const {
        Square from = from_sq(m), to = to_sq(m);
        if (move_type(m) == CASTLING) {
            Square ksq = pos.king_square(~pos.side_to_move());
            bool kingside = to > from;
            Square rookFrom = kingside ? from + 3 : from - 4, rookTo = kingside ? from + 1 : from - 1;
            Bitboard occ = (((pos.pieces() ^ square_bb(from)) | square_bb(to)) ^ square_bb(rookFrom)) | square_bb(rookTo);
            return rook_attacks(rookTo, occ) & square_bb(ksq);
        }
        if (cs.king == SQ_NONE)
            fill(cs);
        if (cs.direct[type_of(pos.piece_on(from))] & square_bb(to))
            return true;
        return (cs.blockers & square_bb(from)) && !(Lines.line[cs.king][from] & square_bb(to));
    }

    // Assigns each move an ordering score, best first.
    void score_moves(MoveList& list, int* scores, Move ttMove, int ply) {
        Move counter = CounterMove && ply >= 1 && moveStack[ply - 1] != MOVE_NONE
                           ? counterMoves[pieceStack[ply - 1]][to_sq(moveStack[ply - 1])] : MOVE_NONE;
        for (int i = 0; i < list.size; ++i) {
            Move m = list.moves[i];
            if (m == ttMove)
                scores[i] = 1'000'000;
            else if (move_type(m) == EN_PASSANT)
                scores[i] = 100'000 + PieceValue[PAWN] * 10 - PAWN;
            else if (pos.piece_on(to_sq(m)) != NO_PIECE) {
                // In the main search, captures that lose material by SEE go
                // after the quiet moves. Quiet scores are history plus two
                // continuation entries, each within +/-16,384, so above -49,152.
                int mvvLva = PieceValue[type_of(pos.piece_on(to_sq(m)))] * 10 - type_of(pos.piece_on(from_sq(m)));
                scores[i] = (ply >= 0 && !see_ge(m, 0) ? -100'000 : 100'000) + mvvLva;
            }
            else if (move_type(m) == PROMOTION && promotion_type(m) == QUEEN)
                scores[i] = 90'000;
            else if (ply >= 0 && m == killers[ply][0])
                scores[i] = 80'000;
            else if (ply >= 0 && m == killers[ply][1])
                scores[i] = 70'000;
            else if (CounterMove && m == counter) // above every quiet score (within +/-49,152)
                scores[i] = 60'000;
            else if (ply >= 0) {
                scores[i] = history[pos.side_to_move()][from_sq(m)][to_sq(m)];
                for (int back = 1; back <= 2; ++back)
                    if (const int16_t* c = cont_entry(ply, back, pos.piece_on(from_sq(m)), to_sq(m)))
                        scores[i] += *c;
                // Half weight keeps every quiet score within +/-57,344, below the 60,000 above it.
                if (ContHist4)
                    if (const int16_t* c = cont_entry(ply, 4, pos.piece_on(from_sq(m)), to_sq(m)))
                        scores[i] += *c / 2;
            } else
                scores[i] = 0;
        }
        for (int i = list.size; i < list.size + ScorePad; ++i) // pick_move reads eight at a time
            scores[i] = INT_MIN;
    }

    // score_moves fills this many INT_MIN scores past the list; score arrays hold MaxMoves + ScorePad.
    static constexpr int ScorePad = 8;

    // The continuation-history entry for a quiet move of piece pc to square to, after the move
    // `back` plies earlier, or null at the root, after a null move, or in a helper.
    int16_t* cont_entry(int ply, int back, Piece pc, Square to) {
        if (!contHist || ply < back || moveStack[ply - back] == MOVE_NONE)
            return nullptr;
        return &contHist[pieceStack[ply - back] * 64 + to_sq(moveStack[ply - back])][pc * 64 + to];
    }

    // Moves an entry toward +/-MaxHistory so the history and both continuation
    // entries together stay in the quiet band of the move ordering (below
    // killers at 70,000, and above losing captures).
    static void gravity(int& h, int bonus) {
        constexpr int MaxHistory = 16384;
        h += bonus - h * std::abs(bonus) / MaxHistory;
    }

    void update_history(int ply, Move m, int bonus) {
        int16_t& e = history[pos.side_to_move()][from_sq(m)][to_sq(m)];
        int h = e;
        gravity(h, bonus);
        e = int16_t(h);
        for (int back = 1; back <= 2; ++back)
            if (int16_t* c = cont_entry(ply, back, pos.piece_on(from_sq(m)), to_sq(m))) {
                int h = *c;
                gravity(h, bonus);
                *c = int16_t(h);
            }
        if (ContHist4)
            if (int16_t* c = cont_entry(ply, 4, pos.piece_on(from_sq(m)), to_sq(m))) {
                int h = *c;
                gravity(h, bonus);
                *c = int16_t(h);
            }
    }

    // The network's eval plus what correction history has learned for these pawns.
    int corrected_eval() {
        Color us = pos.side_to_move();
        // The five entries lie anywhere in 320 KB of tables and are seldom in the first-level
        // cache: start loading them, evaluate, then read them.
        const int16_t* pawn = &corrHist[us][pawn_index(pos)];
        const int16_t* nonPawnWhite = &nonPawnCorrHist[us][WHITE][nonpawn_index(pos, WHITE)];
        const int16_t* nonPawnBlack = &nonPawnCorrHist[us][BLACK][nonpawn_index(pos, BLACK)];
        const int16_t* minor = &pieceCorrHist[us][0][piece_index(pos, KNIGHT, BISHOP)];
        const int16_t* major = &pieceCorrHist[us][1][piece_index(pos, ROOK, QUEEN)];
        for (const int16_t* entry : {pawn, nonPawnWhite, nonPawnBlack, minor, major})
            __builtin_prefetch(entry);
        int raw = evaluate(pos);
        if (FiftyScale) // Obsidian's damping, before the correction as in Stockfish's evaluate()
            raw = raw * (200 - pos.rule50()) / 200;
        int nonPawn = *nonPawnWhite + *nonPawnBlack;
        int pieces = *minor * CorrMinor + *major * CorrMajor;
        int correction = (*pawn + nonPawn / 2 + pieces / 64) / 16;
        if (RfpCorr)
            lastCorrection = correction;
        return std::clamp(raw + correction, -VALUE_MATE_IN_MAX_PLY + 1, VALUE_MATE_IN_MAX_PLY - 1);
    }

    // Moves the entry toward the search result, more for deeper searches; the gravity term
    // keeps it within +/-CorrHistLimit.
    void update_corrhist(int diff, int depth) {
        int16_t& e = corrHist[pos.side_to_move()][pawn_index(pos)];
        int bonus = std::clamp(diff * depth / 4, -CorrHistLimit / 4, CorrHistLimit / 4);
        e = int16_t(e + bonus - e * std::abs(bonus) / CorrHistLimit);
        for (Color c : {WHITE, BLACK}) {
            int16_t& n = nonPawnCorrHist[pos.side_to_move()][c][nonpawn_index(pos, c)];
            n = int16_t(n + bonus - n * std::abs(bonus) / CorrHistLimit);
        }
        for (int16_t* p : {&pieceCorrHist[pos.side_to_move()][0][piece_index(pos, KNIGHT, BISHOP)],
                           &pieceCorrHist[pos.side_to_move()][1][piece_index(pos, ROOK, QUEEN)]})
            *p = int16_t(*p + bonus - *p * std::abs(bonus) / CorrHistLimit);
    }

    bool see_pinned(Color side, Square from, Square to, Bitboard occ, Bitboard bishops, Bitboard rooks) const {
        Square king = pos.king_square(side);
        Bitboard ray = BehindKingBlocker[king][from];
        Bitboard enemy = pos.pieces(~side) & occ & ray;
        if (!(enemy & (bishops | rooks)))
            return false;
        // The exchanged piece on 'to' is replaced by the recapturer. It blocks
        // an along-ray pin and cannot itself be the surviving pinner.
        Bitboard after = (occ & ~square_bb(from)) | square_bb(to);
        if (file_of(king) == file_of(from) || rank_of(king) == rank_of(from))
            return rook_attacks(king, after) & enemy & rooks & ~square_bb(to);
        return bishop_attacks(king, after) & enemy & bishops & ~square_bb(to);
    }

    // Static exchange evaluation: does capturing on the target square, with
    // both sides then recapturing with their least valuable attacker, gain at
    // least `threshold`? Castling, en passant and promotions count as even.
    bool see_ge(Move m, int threshold) const {
        static constexpr int SeeValue[6] = {100, 320, 330, 500, 900, 20000};
        if (move_type(m) != NORMAL)
            return 0 >= threshold;

        Square from = from_sq(m), to = to_sq(m);
        Piece victim = pos.piece_on(to);
        int swap = (victim == NO_PIECE ? 0 : SeeValue[type_of(victim)]) - threshold;
        if (swap < 0)
            return false;
        swap = SeeValue[type_of(pos.piece_on(from))] - swap;
        if (swap <= 0)
            return true;

        Bitboard occ = pos.pieces() ^ square_bb(from) ^ square_bb(to);
        Bitboard bishops = pos.pieces(BISHOP) | pos.pieces(QUEEN);
        Bitboard rooks = pos.pieces(ROOK) | pos.pieces(QUEEN);
        Bitboard attackers = (PawnAttacks[BLACK][to] & pos.pieces(WHITE, PAWN))
                           | (PawnAttacks[WHITE][to] & pos.pieces(BLACK, PAWN))
                           | (KnightAttacks[to] & pos.pieces(KNIGHT))
                           | (KingAttacks[to] & pos.pieces(KING))
                           | (bishop_attacks(to, occ) & bishops)
                           | (rook_attacks(to, occ) & rooks);
        Color stm = color_of(pos.piece_on(from));
        bool result = true;
        while (true) {
            stm = ~stm;
            attackers &= occ;
            Bitboard ours = attackers & pos.pieces(stm);
            if (!ours)
                break;
            PieceType pt = PAWN;
            Square fromAttacker;
            for (;;) {
                while (!(ours & pos.pieces(pt)))
                    pt = PieceType(pt + 1);
                fromAttacker = lsb(ours & pos.pieces(pt));
                if (pt == KING || !see_pinned(stm, fromAttacker, to, occ, bishops, rooks))
                    break;
                ours &= ~square_bb(fromAttacker);
                if (!ours)
                    return result;
            }
            result = !result;
            if (pt == KING) // the king may only recapture if nothing can take it back
                return (attackers & pos.pieces(~stm)) ? !result : result;
            if ((swap = SeeValue[pt] - swap) < int(result))
                break;
            occ ^= square_bb(fromAttacker);
            if (pt == PAWN || pt == BISHOP || pt == QUEEN)
                attackers |= bishop_attacks(to, occ) & bishops;
            if (pt == ROOK || pt == QUEEN)
                attackers |= rook_attacks(to, occ) & rooks;
        }
        return result;
    }

    // Selection sort step: brings the best remaining move to index i, the first of the highest scores
    // from i on. With AVX2: their maximum eight at a time, then the first index holding it (the
    // INT_MIN padding past the list never wins: every real score is far above it).
    static Move pick_move(MoveList& list, int* scores, int i) {
        int best = i;
#if defined(__AVX2__)
        __m256i top = _mm256_set1_epi32(INT_MIN);
        for (int j = i; j < list.size; j += 8)
            top = _mm256_max_epi32(top, _mm256_loadu_si256(reinterpret_cast<const __m256i*>(scores + j)));
        __m128i t = _mm_max_epi32(_mm256_castsi256_si128(top), _mm256_extracti128_si256(top, 1));
        t = _mm_max_epi32(t, _mm_shuffle_epi32(t, 0x4E));
        t = _mm_max_epi32(t, _mm_shuffle_epi32(t, 0xB1));
        top = _mm256_broadcastd_epi32(t);
        for (int j = i;; j += 8) {
            __m256i eq = _mm256_cmpeq_epi32(_mm256_loadu_si256(reinterpret_cast<const __m256i*>(scores + j)), top);
            if (int mask = _mm256_movemask_ps(_mm256_castsi256_ps(eq))) {
                best = j + __builtin_ctz(unsigned(mask));
                break;
            }
        }
#else
        for (int j = i + 1; j < list.size; ++j)
            if (scores[j] > scores[best])
                best = j;
#endif
        std::swap(list.moves[i], list.moves[best]);
        std::swap(scores[i], scores[best]);
        return list.moves[i];
    }

    int qsearch(int alpha, int beta, int ply) {
        pvLength[ply] = 0;
        ++nodes;
        check_limits();
        if (stopped)
            return 0;

        int standPat = corrected_eval();
        if (QsFailFirm && standPat >= beta && ply < MAX_PLY - 1 && std::abs(beta) < VALUE_MATE_IN_MAX_PLY)
            return (standPat + beta) / 2;
        if (ply >= MAX_PLY - 1 || standPat >= beta)
            return standPat;
        alpha = std::max(alpha, standPat);

        MoveList list;
        generate(pos, list, NOISY_MOVES);
        int scores[256 + ScorePad];
        score_moves(list, scores, MOVE_NONE, -1);

        int best = standPat;
        for (int i = 0; i < list.size; ++i) {
            Move m = pick_move(list, scores, i);
            if (!see_ge(m, 0)) // losing captures cannot raise the stand-pat score
                continue;
            if (!pos.do_move(m)) {
                pos.undo_move(m);
                continue;
            }
            int score = -qsearch(-beta, -alpha, ply + 1);
            pos.undo_move(m);
            if (stopped)
                return 0;

            if (score > best) {
                best = score;
                if (score > alpha) {
                    alpha = score;
                    if (score >= beta)
                        break;
                }
            }
        }
        if (QsFailFirm && best >= beta && std::abs(best) < VALUE_MATE_IN_MAX_PLY && std::abs(beta) < VALUE_MATE_IN_MAX_PLY)
            best = (best + beta) / 2;
        return best;
    }

    int search(int alpha, int beta, int depth, int ply) {
        pvLength[ply] = 0;
        if (RefuteShift && excluded[ply] == MOVE_NONE) { // a singular search shares the ply and leaves these alone
            refuter[ply] = MOVE_NONE;
            probeFailed[ply] = false;
        }
        bool inCheck = pos.in_check();
        if (inCheck && depth <= 0) // extend a check only at the horizon, where quiescence would stand pat in it
            depth = 1;
        if (depth <= 0)
            return qsearch(alpha, beta, ply);

        ++nodes;
        check_limits();
        if (stopped)
            return 0;

        bool root = ply == 0;
        bool pvNode = beta - alpha > 1;
        if (!root) {
            if (pos.is_draw())
                return 0;
            if (ply >= MAX_PLY - 1)
                return evaluate(pos);
            // UpcomingRep (Stockfish): one move repeats a position of this line, so the side to move
            // can hold a draw; raise alpha to it.
            if (UpcomingRep && alpha < 0 && pos.upcoming_repetition(ply)) {
                alpha = 0;
                if (alpha >= beta)
                    return alpha;
            }
        }

        // A singular search (one move excluded) neither reads nor writes this node's TT entry.
        Move excludedMove = excluded[ply];
        const TTEntry* tte = excludedMove ? nullptr : TT.probe(pos.key());
        Move ttMove = tte ? tte->move : MOVE_NONE;
        int ttScore = tte ? score_from_tt(tte->score, ply) : 0;
        int ttDepth = tte ? tte->depth : -1;
        Bound ttBound = tte ? Bound(tte->bound) : BOUND_NONE;
        if (tte && !pvNode && ttDepth >= depth + (TtCutDepth && ttScore >= beta)) {
            if (ttBound == BOUND_EXACT
                || (ttBound == BOUND_LOWER && ttScore >= beta)
                || (ttBound == BOUND_UPPER && ttScore <= alpha))
                return ttScore;
        }

        int staticEval = inCheck ? -VALUE_INF : corrected_eval();
        int rfpCorr = RfpCorr && !inCheck ? std::abs(lastCorrection) * 13 / 20 : 0; // Reckless: 0.65 x |correction|
        evalStack[ply] = staticEval;
        // Improving: the static eval is above the one at our previous move (two plies back, or four
        // when that node was in check; true when neither is known), as in Stockfish.
        bool improving = false;
        if (!inCheck) {
            int prev = ply >= 2 ? evalStack[ply - 2] : -VALUE_INF;
            if (prev == -VALUE_INF)
                prev = ply >= 4 ? evalStack[ply - 4] : -VALUE_INF;
            improving = prev == -VALUE_INF || staticEval > prev;
        }

        // Static eval difference (Stockfish): the opponent's quiet move that lowered our eval gains
        // butterfly history, one that raised it loses some.
        if (!inCheck && !root && !excludedMove && moveStack[ply - 1] != MOVE_NONE
            && evalStack[ply - 1] != -VALUE_INF && pos.captured_piece() == NO_PIECE
            && move_type(moveStack[ply - 1]) != PROMOTION) {
            Move prev = moveStack[ply - 1];
            int16_t& e = history[~pos.side_to_move()][from_sq(prev)][to_sq(prev)];
            int h = e;
            gravity(h, std::clamp(-23 * (evalStack[ply - 1] + staticEval), -4300, 3200) + 1400);
            e = int16_t(h);
        }

        // The TT score, where its bound allows, is a sharper estimate than the static eval: an exact
        // score, a lower bound above it or an upper bound below it replaces it for reverse futility and
        // null-move pruning (as in Stockfish and most engines). Improving still uses the static eval.
        int eval = staticEval;
        if (!inCheck && std::abs(ttScore) < VALUE_MATE_IN_MAX_PLY
            && (ttBound == BOUND_EXACT || (ttBound == BOUND_LOWER && ttScore > eval)
                || (ttBound == BOUND_UPPER && ttScore < eval)))
            eval = ttScore;

        // Reverse futility pruning: at shallow null-window nodes, a large
        // static advantage may make the remaining search unnecessary. The
        // margin is a ply smaller when the eval is improving.
        if (!root && !pvNode && !inCheck && !excludedMove && depth <= RfpDepth
            && pos.rule50() + depth < 100
            && std::abs(beta) < VALUE_MATE_IN_MAX_PLY
            && (pos.pieces(pos.side_to_move()) & ~(pos.pieces(PAWN) | pos.pieces(KING)))) {
            if (std::abs(eval) < VALUE_MATE_IN_MAX_PLY && eval - RfpMargin * (depth - improving) - rfpCorr >= beta)
                // A static advantage cannot override stalemate.
                return has_legal_move() ? eval : 0;
        }

        // Null-move pruning: if passing the turn still fails high, a real move
        // almost surely would too. Skipped in check, without pieces (zugzwang)
        // and right after another null move. The further the static eval is
        // above beta, the more the null-move search is reduced (up to 3 plies).
        Color us = pos.side_to_move();
        bool hasPieces = pos.pieces(us) & ~pos.pieces(PAWN) & ~pos.pieces(KING);
        if (!pvNode && !inCheck && !root && !excludedMove && depth >= 3 && hasPieces && moveStack[ply - 1] != MOVE_NONE
            && eval >= beta) {
            int R = NmpBase + depth / NmpDepthDiv + std::min((eval - beta) / NmpEvalDiv, NmpEvalMax);
            moveStack[ply] = MOVE_NONE;
            pos.do_null_move();
            int score = -search(-beta, -beta + 1, depth - 1 - R, ply + 1);
            pos.undo_null_move();
            if (stopped)
                return 0;
            if (score >= beta)
                return score >= VALUE_MATE_IN_MAX_PLY ? beta : score;
        }

        // Internal iterative reductions: with no TT move the ordering here is
        // poor, so search one ply shallower. Skipped in a singular search
        // (a move excluded): there the TT is not probed, so ttMove is always
        // none and the verification depth must stay as the caller set it.
        if (!root && !excludedMove && depth >= IirDepth && ttMove == MOVE_NONE)
            --depth;

        // ProbCut (Stockfish, Obsidian, PlentyChess, Stormphrax): a capture that wins enough by SEE and
        // holds a null-window search four plies shallower at beta + ProbCutMargin will almost surely
        // beat beta at full depth. Quiescence screens each capture first. Not tried when the TT
        // already says the score is below that bound.
        if (!pvNode && !inCheck && !excludedMove && depth >= 5 && std::abs(beta) < VALUE_MATE_IN_MAX_PLY
            && !(ttDepth >= depth - 3 && ttScore < beta + ProbCutMargin)) {
            int probcutBeta = beta + ProbCutMargin;
            int seeThreshold = (probcutBeta - staticEval) * 3 / 10; // raw eval units to SEE units (337 to 100)
            MoveList noisy;
            generate(pos, noisy, NOISY_MOVES);
            int noisyScores[256 + ScorePad];
            score_moves(noisy, noisyScores, MOVE_NONE, -1);
            for (int i = 0; i < noisy.size; ++i) {
                Move m = pick_move(noisy, noisyScores, i);
                if (!see_ge(m, seeThreshold))
                    continue;
                Piece moved = pos.piece_on(from_sq(m));
                if (!pos.do_move(m)) {
                    pos.undo_move(m);
                    continue;
                }
                moveStack[ply] = m;
                pieceStack[ply] = moved;
                doubleExt[ply + 1] = doubleExt[ply];
                int v = -qsearch(-probcutBeta, -probcutBeta + 1, ply + 1);
                if (v >= probcutBeta)
                    v = -search(-probcutBeta, -probcutBeta + 1, depth - 4, ply + 1);
                pos.undo_move(m);
                if (stopped)
                    return 0;
                if (v >= probcutBeta) {
                    TT.store(pos.key(), m, score_to_tt(v, ply), depth - 3, BOUND_LOWER);
                    return v;
                }
            }
        }

        MoveList list;
        generate(pos, list, ALL_MOVES);
        int scores[256 + ScorePad];
        score_moves(list, scores, ttMove, ply);

        int originalAlpha = alpha;
        int best = -VALUE_INF;
        Move bestMove = MOVE_NONE;
        int legalMoves = 0;
        Move quietsTried[256];
        int quietCount = 0;
        CheckSquares checkSquares;
        // RefuteShift: the reply that cut off the most recent siblings here and how many it cut
        // (once at two it stays until alpha rises), and whether this node has spent its one retry.
        Move threat = MOVE_NONE;
        int threatCount = 0;
        bool retried = false;

        for (int i = 0; i < list.size; ++i) {
            Move m = pick_move(list, scores, i);
            if (m == excludedMove)
                continue;
            bool quiet = is_quiet(m);

            // Late move pruning: near the leaves, quiet moves this far down
            // the ordering almost never matter, so skip them once a move has
            // kept us out of a mate score. Half as many when the eval is not improving.
            // Moves that give check are kept.
            if (!pvNode && !inCheck && quiet && depth <= LmpDepth && best > -VALUE_MATE_IN_MAX_PLY
                && quietCount >= (LmpBase + depth * depth) / (improving ? 1 : 2) && !quiet_gives_check(m, checkSquares))
                continue;

            // Futility pruning: if even a generous margin over the static
            // eval cannot reach alpha, a quiet move will not either, unless it gives check.
            int futDepth = depth, futLimit = FutDepth, futValue = staticEval + FutMargin * depth;
            if (FutLmrDepth && quiet && !inCheck) {
                // FutLmrDepth: the depth this move's LMR would leave (table and improving terms), with a
                // base margin (the peers' form).
                futDepth = std::max(depth - 1 - Reductions.r[std::min(depth, 63)][std::min(legalMoves + 1, 63)] - !improving, 0);
                futLimit = 8;
                futValue = staticEval + 230 + 110 * futDepth;
            }
            if (!pvNode && !inCheck && quiet && futDepth <= futLimit && best > -VALUE_MATE_IN_MAX_PLY
                && futValue <= alpha && !quiet_gives_check(m, checkSquares)) {
                // The pruned quiets could have reached the futility value, so the node's upper bound
                // is no lower than that (as Stockfish lifts bestValue to futilityValue).
                if (std::abs(futValue) < VALUE_MATE_IN_MAX_PLY)
                    best = std::max(best, futValue);
                continue;
            }

            // CaptFutility (Stockfish): even with the victim's value and a margin that grows with the
            // depth, the static eval stays at or below alpha. Captures that give check are kept.
            if (CaptFutility && !pvNode && !inCheck && !quiet && move_type(m) == NORMAL && depth <= 8
                && best > -VALUE_MATE_IN_MAX_PLY
                && staticEval + 260 + 264 * (depth - 1) + CaptFutValue[type_of(pos.piece_on(to_sq(m)))] <= alpha
                && !quiet_gives_check(m, checkSquares))
                continue;

            // SEE pruning: near the leaves, skip a move that loses more material in the exchange
            // on its target square than a depth-scaled margin (wider for captures).
            if (!root && !inCheck && depth <= SeeDepth && best > -VALUE_MATE_IN_MAX_PLY
                && !see_ge(m, quiet ? -SeeQuiet * depth : -SeeCapture * depth * depth))
                continue;

            // Singular extension: when a reduced search without the TT move cannot get near
            // its TT score, that move is the only good one here, so search it a ply deeper.
            // When even the reduced search beats beta, several moves do: cut (multi-cut).
            int extension = 0;
            if (!root && m == ttMove && depth >= SingDepth && ttDepth >= depth - 3 && ttBound != BOUND_UPPER
                && std::abs(ttScore) < VALUE_MATE_IN_MAX_PLY && ply < 2 * rootDepth) {
                int singularBeta = ttScore - depth * SingMargin / 16;
                excluded[ply] = m;
                int singularScore = search(singularBeta - 1, singularBeta, (depth - 1) / 2, ply);
                excluded[ply] = MOVE_NONE;
                if (stopped)
                    return 0;
                // Far below: the TT move is the only move by a wide margin, so two plies deeper,
                // at most 10 times on one line (as in Stockfish).
                if (singularScore < singularBeta)
                    extension = !pvNode && singularScore < singularBeta - DextMargin && doubleExt[ply] < 10 ? 2 : 1;
                else if (singularBeta >= beta)
                    return singularBeta;
                else if (ttScore >= beta)
                    extension = -1;
            }

            Piece moved = pos.piece_on(from_sq(m));
            if (!pos.do_move(m)) {
                pos.undo_move(m);
                continue;
            }
            ++legalMoves;
            moveStack[ply] = m;
            pieceStack[ply] = moved;
            uint64_t nodesBefore = nodes;

            int newDepth = depth - 1 + extension;
            doubleExt[ply + 1] = doubleExt[ply] + (extension == 2);
            int score;
            int lastDepth = newDepth; // RefuteShift: the depth of this move's last search
            if (legalMoves == 1)
                score = -search(-beta, -alpha, newDepth, ply + 1);
            else {
                // Late quiet moves are searched shallower first, and only
                // re-searched at full depth if they beat alpha.
                int r = 0;
                if (depth >= 3 && legalMoves > LmrMoves && quiet && !inCheck && (LmrCheck || !pos.in_check())) {
                    r = Reductions.r[std::min(depth, 63)][std::min(legalMoves, 63)];
                    if (pvNode)
                        --r;
                    if (!improving)
                        ++r;
                    if (LmrCheck && pos.in_check()) // the move gives check
                        --r;
                    // TtEvalGap: a TT bound has already moved this node's value a pawn or more away from
                    // its static eval (more than correction history ever adds, 192), so the eval misses
                    // something here: a ply less.
                    if (TtEvalGap && std::abs(eval - staticEval) >= NormalizeScore)
                        --r;
                    int qh = history[us][from_sq(m)][to_sq(m)];
                    for (int back : {1, 2})
                        if (const int16_t* c = cont_entry(ply, back, moved, to_sq(m)))
                            qh += *c;
                    r -= qh / 8192;
                    r = std::clamp(r, 0, depth - 2);
                }
                if (RefuteShift) // ask the child whether the reply that refuted two siblings fails here
                    probe[ply + 1] = threatCount >= 2 && !retried && !root && depth >= 5 && depth <= 9 && r >= 2
                                         ? threat : MOVE_NONE;
                lastDepth = newDepth - r;
                score = -search(-alpha - 1, -alpha, newDepth - r, ply + 1);
                // RefuteShift: the reduced search failed low, but not to the reply that refuted two
                // siblings: that reply was searched at full depth in the child and failed, and another cut.
                // The move parried the common threat, so look at it once more, a ply deeper.
                if (RefuteShift && score <= alpha && probe[ply + 1] != MOVE_NONE && probeFailed[ply + 1]
                    && refuter[ply + 1] != MOVE_NONE) {
                    retried = true;
                    lastDepth = newDepth - r + 1;
                    score = -search(-alpha - 1, -alpha, newDepth - r + 1, ply + 1);
                }
                // The reduced search beat alpha: re-search at full depth, a ply deeper when it beat the
                // best score by a wide margin, a ply shallower when it barely did (Stockfish).
                if (score > alpha && r > 0) {
                    int reDepth = newDepth + (score > best + DeeperMargin + 2 * newDepth) - (score < best + newDepth);
                    if (reDepth > newDepth - r) {
                        lastDepth = reDepth;
                        score = -search(-alpha - 1, -alpha, reDepth, ply + 1);
                    }
                }
                if (score > alpha && score < beta) {
                    lastDepth = newDepth;
                    score = -search(-beta, -alpha, newDepth, ply + 1);
                }
            }
            pos.undo_move(m);
            if (root)
                rootNodes[from_sq(m)][to_sq(m)] += nodes - nodesBefore;
            if (stopped)
                return 0;

            if (RefuteShift && !excludedMove) {
                // As the child: the parent's probe was searched at this node's full depth and did not cut.
                if (m == probe[ply] && lastDepth >= newDepth && score < beta)
                    probeFailed[ply] = true;
                // As the parent: a sibling that failed low to a cutoff in its child counts toward that reply.
                if (score <= alpha && refuter[ply + 1] != MOVE_NONE) {
                    if (refuter[ply + 1] == threat)
                        ++threatCount;
                    else if (threatCount < 2) {
                        threat = refuter[ply + 1];
                        threatCount = 1;
                    }
                }
            }

            if (score > best) {
                best = score;
                if (score > alpha) {
                    alpha = score;
                    bestMove = m;
                    if (RefuteShift) { // the evidence was gathered against a lower alpha
                        threat = MOVE_NONE;
                        threatCount = 0;
                    }
                    pv[ply][0] = m;
                    for (int j = 0; j < pvLength[ply + 1]; ++j)
                        pv[ply][j + 1] = pv[ply + 1][j];
                    pvLength[ply] = pvLength[ply + 1] + 1;
                    if (score >= beta) {
                        if (RefuteShift && !excludedMove)
                            refuter[ply] = m;
                        if (quiet) {
                            if (m != killers[ply][0]) {
                                killers[ply][1] = killers[ply][0];
                                killers[ply][0] = m;
                            }
                            if (CounterMove && !root && moveStack[ply - 1] != MOVE_NONE)
                                counterMoves[pieceStack[ply - 1]][to_sq(moveStack[ply - 1])] = m;
                            // Linear in depth and capped, as in Stockfish 15. The old depth² bonus
                            // (100 at depth 10 against the 16,384 limit) never let gravity act, and
                            // kept history too small for any threshold on it to matter.
                            int bonus = std::min(HistMul * depth - HistOff, HistMax);
                            update_history(ply, m, bonus);
                            for (int j = 0; j < quietCount; ++j)
                                update_history(ply, quietsTried[j], -bonus);
                        }
                        break;
                    }
                }
            }
            if (quiet)
                quietsTried[quietCount++] = m;
        }

        if (legalMoves == 0) // with a move excluded, the excluded move was the only legal one
            return excludedMove ? alpha : inCheck ? -VALUE_MATE + ply : 0;

        Bound bound = best >= beta ? BOUND_LOWER : alpha > originalAlpha ? BOUND_EXACT : BOUND_UPPER;
        // A search with a move excluded (the singular test) is not this position's result, so neither
        // the table nor the correction history learns from it.
        if (!excludedMove) {
            // Learn from the gap between search and static eval when it is trustworthy: not in
            // check, no capture as the best move, and a bound that points away from the eval.
            if (!inCheck && (bestMove == MOVE_NONE || is_quiet(bestMove)) && std::abs(best) < VALUE_MATE_IN_MAX_PLY
                && !(bound == BOUND_LOWER && best <= staticEval) && !(bound == BOUND_UPPER && best >= staticEval))
                update_corrhist(best - staticEval, depth);
            // Fail low: the opponent's quiet move into this node refuted every move here, so it gets
            // the bonus of a quiet beta cutoff (Stockfish, Obsidian).
            if (bound == BOUND_UPPER && !root && moveStack[ply - 1] != MOVE_NONE && pos.captured_piece() == NO_PIECE
                && move_type(moveStack[ply - 1]) != PROMOTION) {
                Move prev = moveStack[ply - 1];
                int bonus = std::min(HistMul * depth - HistOff, HistMax);
                int16_t* entries[3] = {&history[~us][from_sq(prev)][to_sq(prev)],
                                       cont_entry(ply - 1, 1, pieceStack[ply - 1], to_sq(prev)),
                                       cont_entry(ply - 1, 2, pieceStack[ply - 1], to_sq(prev))};
                for (int16_t* e : entries)
                    if (e) {
                        int h = *e;
                        gravity(h, bonus);
                        *e = int16_t(h);
                    }
            }
            TT.store(pos.key(), bestMove, score_to_tt(best, ply), depth, bound);
        }
        return best;
    }

    // One iteration from the root. Aspiration windows: search a narrow window
    // around the last score and widen whichever side fails until the score
    // lands inside it.
    int search_root(int depth, int prevScore) {
        int delta = AspDelta;
        int alpha = -VALUE_INF, beta = VALUE_INF;
        if (depth >= 4) {
            alpha = std::max(prevScore - delta, -VALUE_INF);
            beta = std::min(prevScore + delta, int(VALUE_INF));
        }
        while (true) {
            int score = search(alpha, beta, depth, 0);
            if (stopped)
                return score;
            if (score <= alpha)
                alpha = std::max(score - delta, -VALUE_INF);
            else if (score >= beta)
                beta = std::min(score + delta, int(VALUE_INF));
            else
                return score;
            delta *= 2;
        }
    }

    // A helper thread's search: the main thread's iterative deepening, with no
    // output and no clock. It helps only through what it leaves in the TT.
    void helper_search(int maxDepth) {
        int score = 0;
        for (int depth = 1; depth <= maxDepth; ++depth) {
            rootDepth = depth;
            int s = search_root(depth, score);
            if (stopped)
                return;
            score = s;
        }
    }

    std::string score_string(int score) const {
        if (std::abs(score) < VALUE_MATE_IN_MAX_PLY)
            return "cp " + std::to_string(score * 100 / NormalizeScore);
        int moves = score > 0 ? (VALUE_MATE - score + 1) / 2 : -(VALUE_MATE + score) / 2;
        return "mate " + std::to_string(moves);
    }

    Move first_legal_move() {
        MoveList list;
        generate(pos, list, ALL_MOVES);
        for (Move m : list) {
            bool legal = pos.do_move(m);
            pos.undo_move(m);
            if (legal)
                return m;
        }
        return MOVE_NONE;
    }

    // Whether the side to move, not in check, has a legal move. A piece on no line through its own
    // king cannot be pinned, so when not in check any move it has is legal; most positions have one,
    // which spares generating every move. Otherwise (and for en passant) try the moves.
    bool has_legal_move() {
        Color us = pos.side_to_move();
        Square k = pos.king_square(us);
        Bitboard own = pos.pieces(us), occ = pos.pieces();
        for (Bitboard b = own & ~pos.pieces(KING); b;) {
            Square s = pop_lsb(b);
            int df = file_of(s) - file_of(k), dr = rank_of(s) - rank_of(k);
            if (df == 0 || dr == 0 || df == dr || df == -dr)
                continue;
            Bitboard targets;
            switch (type_of(pos.piece_on(s))) {
            case PAWN: {
                Square push = us == WHITE ? s + 8 : s - 8; // pawns never stand on the last rank
                targets = (PawnAttacks[us][s] & pos.pieces(~us)) | (pos.piece_on(push) == NO_PIECE ? square_bb(push) : 0);
                break;
            }
            case KNIGHT: targets = KnightAttacks[s] & ~own; break;
            case BISHOP: targets = bishop_attacks(s, occ) & ~own; break;
            case ROOK: targets = rook_attacks(s, occ) & ~own; break;
            default: targets = queen_attacks(s, occ) & ~own; break;
            }
            if (targets)
                return true;
        }
        return first_legal_move() != MOVE_NONE;
    }
};

} // namespace

#ifdef MUX
std::string Search::feature_list(bool uci) {
    std::ostringstream out;
    for (const Feature& f : features())
        out << (uci ? "option name " : "") << f.name << (uci ? " type check default false" : "") << "\n";
    return out.str();
}

bool Search::feature_set(const std::string& name, bool value) {
    for (const Feature& f : features())
        if (name == f.name) {
            *f.value = value;
            return true;
        }
    return false;
}
#endif

#ifdef TUNE
std::string Search::tune_list(bool uci) {
    std::ostringstream out;
    for (const TuneParam& p : tune_params()) {
        if (uci)
            out << "option name " << p.name << " type spin default " << p.def << " min " << p.lo << " max " << p.hi << "\n";
        else
            out << p.name << ", int, " << p.def << ", " << p.lo << ", " << p.hi << "\n";
    }
    return out.str();
}

bool Search::tune_set(const std::string& name, int value) {
    for (const TuneParam& p : tune_params())
        if (name == p.name) {
            *p.value = std::clamp(value, p.lo, p.hi);
            Reductions.fill();
            return true;
        }
    return false;
}
#endif

void Search::clear() {
    TT.clear();
    std::fill(&mainContHist[0][0], &mainContHist[0][0] + ContHistStride * ContHistStride, 0);
    std::fill(&mainCorrHist[0][0], &mainCorrHist[0][0] + 2 * CorrHistSize, 0);
    std::fill(&mainNonPawnCorrHist[0][0][0], &mainNonPawnCorrHist[0][0][0] + 4 * CorrHistSize, 0);
    std::fill(&mainPieceCorrHist[0][0][0], &mainPieceCorrHist[0][0][0] + 4 * CorrHistSize, 0);
}

void Search::set_threads(int n) {
    threadCount = std::max(1, n);
}

SearchResult Search::think(Position& pos, const SearchLimits& limits, bool verbose) {
    TT.new_search();
    for (auto& prev : mainContHist)
        for (int16_t& h : prev)
            h /= 2;
    Searcher s(pos, limits);
    s.contHist = mainContHist;
    s.corrHist = mainCorrHist;
    s.nonPawnCorrHist = mainNonPawnCorrHist;
    s.pieceCorrHist = mainPieceCorrHist;
    s.set_time_limits();
    SearchResult result;
    int maxDepth = std::min(limits.depth, MAX_PLY - 1);

    // Soft-limit scale by how many iterations in a row the best move has held (after Stash).
    constexpr double StabilityScale[5] = {2.50, 1.20, 0.90, 0.80, 0.75};
    int stability = 0;
    Move prevBest = MOVE_NONE;

    // Helper threads, each with its own copy of the position and its own
    // history and killers, until the main thread stops them.
    std::atomic<bool> stopHelpers{false};
    std::vector<std::unique_ptr<Position>> helperPositions;
    std::vector<std::unique_ptr<Searcher>> helpers;
    std::vector<std::thread> helperThreads;
    for (int i = 1; i < threadCount; ++i) {
        helperPositions.push_back(std::make_unique<Position>(pos));
        helpers.push_back(std::make_unique<Searcher>(*helperPositions.back(), SearchLimits{}));
        helpers.back()->abort = &stopHelpers;
        helperThreads.emplace_back([h = helpers.back().get(), maxDepth] { h->helper_search(maxDepth); });
    }
    auto totalNodes = [&] {
        uint64_t n = s.nodes;
        for (const auto& h : helpers)
            n += h->sharedNodes.load(std::memory_order_relaxed);
        return n;
    };

    for (int depth = 1; depth <= maxDepth; ++depth) {
        s.rootDepth = depth;
        int score = s.search_root(depth, result.score);
        if (s.stopped)
            break;

        int prevScore = result.score;
        if (s.pvLength[0] > 0)
            result.best = s.pv[0][0];
        result.score = score;

        if (verbose) {
            int64_t ms = s.elapsed();
            std::ostringstream info;
            uint64_t nodes = totalNodes();
            info << "info depth " << depth << " score " << s.score_string(score) << " nodes " << nodes
                 << " nps " << nodes * 1000 / (ms + 1) << " time " << ms << " pv";
            for (int i = 0; i < s.pvLength[0]; ++i)
                info << " " << move_to_uci(s.pv[0][i]);
            UCI::send(info.str());
        }

        // Stop sooner when the best move keeps holding and the score is not falling; take
        // longer while either changes. The hard limit still caps the soft one.
        if (s.baseSoft) {
            stability = result.best == prevBest ? std::min(stability + 1, 4) : 0;
            prevBest = result.best;
            double scale = StabilityScale[stability];
            if (depth > 1) // a 100 cp drop doubles the time, a 100 cp rise halves it
                scale *= std::exp2(std::clamp(prevScore - score, -100, 100) / 100.0);
            // Node-based (after Alexandria and Ethereal): the share of this search's nodes spent under
            // the best move. A clear choice takes most of them and stops sooner, a close one takes
            // longer. 1.0 at a share of 0.7, so the average time stays about the same.
            if (depth > 7 && s.nodes && result.best != MOVE_NONE)
                scale *= (1.5 - double(s.rootNodes[from_sq(result.best)][to_sq(result.best)]) / double(s.nodes)) * 1.25;
            s.softLimit = std::max<int64_t>(1, std::min(s.hardLimit, int64_t(double(s.baseSoft) * scale)));
        }

        if (s.softLimit && s.elapsed() >= s.softLimit)
            break;
    }

    // "go infinite" must not report a move until told to stop.
    while (limits.infinite && !Search::stop)
        std::this_thread::sleep_for(std::chrono::milliseconds(1));

    stopHelpers = true;
    for (std::thread& t : helperThreads)
        t.join();

    if (result.best == MOVE_NONE)
        result.best = s.first_legal_move();
    result.nodes = s.nodes;
    for (const auto& h : helpers)
        result.nodes += h->nodes;
    return result;
}
