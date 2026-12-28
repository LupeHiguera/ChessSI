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
#include "reach.h"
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
            if (from == king || (df && dr && df != dr && df != -dr))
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
            if (a == b || (df && dr && df != dr && df != -dr))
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
PARAM(RfpDepth, 6, 2, 10) // the deepest node reverse futility pruning ends
PARAM(RfpWorse, 30, -200, 400) // less margin when the opponent's last move lowered its eval
PARAM(NmpDepth, 4, 1, 8) // the least depth that tries a null move
PARAM(NmpBase, 3, 1, 6)
PARAM(NmpCut, 1, 0, 1) // 1: a null move only where a cutoff is expected; 0: at every null-window node
PARAM(NmpDepthDiv, 3, 2, 8)
PARAM(NmpEvalDiv, 200, 50, 600)
PARAM(NmpEvalMax, 3, 0, 6)
PARAM(NmpNear, 60, 0, 400) // a null search failing by less than this costs the node a ply
PARAM(IirDepth, 5, 2, 8) // the least depth that loses a ply without a TT move
PARAM(LmpBase, 8, 2, 16) // quiet moves tried at any depth before late move pruning
PARAM(LmpMul, 115, 32, 768) // and 256ths of depth squared more
PARAM(LmpNotImp, 384, 128, 1024) // 1024ths of that number when the eval is not improving
PARAM(LmpDepth, 9, 3, 12) // the deepest node with late move pruning
PARAM(FutBase, 170, -200, 600) // futility margin, in raw eval units
PARAM(FutMargin, 110, 40, 300) // and more per ply that the late move reduction would leave
PARAM(FutDepth, 10, 2, 12) // the most such plies with futility pruning
PARAM(SeeQuiet, 60, 10, 150)
PARAM(SeeCapture, 30, 5, 90)
PARAM(SeeDepth, 8, 2, 12) // the deepest node with SEE pruning
PARAM(SingDepth, 6, 4, 12) // the least depth that tests the TT move for a singular extension
PARAM(SingTtMargin, 4, 1, 8) // plies its TT entry may be shallower than the node
PARAM(SingMargin, 16, 4, 64) // sixteenths of a point per ply of depth
PARAM(DextMargin, 30, 5, 120)
PARAM(NegExtCut, 1, 0, 4) // plies less for a TT move that is not singular at an expected cut node
PARAM(HistMul, 300, 100, 600)
PARAM(HistOff, 250, 0, 600)
PARAM(HistMax, 1600, 600, 4000)
PARAM(TtCutBonus, 1024, 0, 3072) // 1024ths of a cutoff's history bonus for the quiet TT move of a TT cutoff
PARAM(EdMul, 31, 0, 100) // history for the opponent's quiet move per raw unit that it changed the static eval
PARAM(EdMax, 4200, 0, 12000) // the most it gains that way
PARAM(ContKeep, 712, 0, 1024) // 1024ths of the continuation history kept for the next search
PARAM(OrdMain, 640, 0, 3072) // 1024ths of quiet history's weight beside the continuation entries
PARAM(LmrBase, 82, 20, 160) // hundredths
PARAM(LmrDiv, 225, 100, 320) // hundredths
PARAM(LmrMoves, 3, 1, 10) // moves searched before the first reduction
// More or less reduction, in 1/1024 of a ply:
PARAM(LmrCut, 1536, -1024, 3072) // more at an expected cut node
PARAM(LmrTtPv, 512, -1024, 3072) // less at a node that is or was in a principal variation
PARAM(LmrCutoffs, 512, -1024, 3072) // more after more than LmrCutoffN beta cutoffs one ply on
PARAM(LmrCutoffN, 3, 0, 12) // see LmrCutoffs
PARAM(LmrAlpha, 640, -2048, 2048) // more per 512 raw units (at most) that the static eval lies below alpha
PARAM(NvPhaseLmr, 400, -1024, 1024) // more with over 16 pieces on the board, less with fewer
PARAM(NvTrust, 60, 1, 1000) // a reduced search that fails low is repeated deeper if the child's static eval is this much above alpha
PARAM(DeeperMargin, 65, 0, 200) // a re-search goes a ply deeper if the reduced one beat the best score by this and 2 a ply
PARAM(ShallowMul, 2, 0, 12) // and a ply shallower if by less than this a ply
PARAM(HindDown, 2, 1, 6) // a node entered with this reduction or more loses a ply if the move into it cost HindMargin
PARAM(HindMargin, 180, 1, 800) // raw eval units, by the static evals before and after it
PARAM(QsCount, 2, 0, 8) // captures quiescence searches before it goes on with recaptures and promotions only; 0: all
PARAM(Optimism, 60, 0, 200) // the root side's evaluations rise by up to this, the other side's fall, when the last iteration's score was good for it
PARAM(AspDelta, 22, 8, 60)
PARAM(AspSq, 26000, 5000, 200000) // the first window also grows by score squared over this
PARAM(AspReduce, 3, 0, 5) // plies a run of fail highs may take off the next tries
PARAM(CorrMinor, 32, 0, 128) // sixty-fourths of the pawn table's weight
PARAM(CorrMajor, 48, 0, 128) // the same
PARAM(CorrNonPawn, 44, 0, 128) // the same, for each side's table
PARAM(CorrGain, 346, 64, 512) // 1024ths of the eval's error per ply of depth that the tables learn
PARAM(EvalKeep, 1, 0, 1) // 1: a node that reverse futility ends stores its evaluation, as quiescence does, so that a second visit needs no network run
PARAM(TtKeep, 5, 0, 16) // plies deeper at which a table entry survives a new result for its position; 0 is off
PARAM(DrawLeaf, 1, 0, 1) // 1: a repetition or the fiftieth move at the horizon scores 0, not the eval
PARAM(FiftyCut, 90, 0, 100) // no table cutoffs from this many half-moves without progress on; 0: always allowed
// The clock without moves to go. Shares and factors are in 1/1024.
PARAM(TmMoves, 19, 8, 80) // a move's plan is this part of the clock ...
PARAM(TmInc, 1068, 0, 1536) // ... and this share of the increment
PARAM(TmHard, 4096, 1024, 10240) // the hard limit over the plan
PARAM(TmPhase, -200, -1024, 1024) // the plan changes by this with 32 pieces and by the opposite with none; negative: a shorter plan with many pieces
PARAM(TmPly, -100, -1024, 1024) // and by this at ply 0 and the opposite from ply 160 on; negative: a shorter plan early in the game
PARAM(TmLead, 768, -1024, 1024) // a longer plan with more time left than the opponent, by this when it has none
// The factors on any plan: by how many iterations the best move has held, and by the share s of the nodes it took.
PARAM(TmStab0, 2816, 512, 5120)
PARAM(TmStab1, 1269, 512, 2560)
PARAM(TmStab2, 922, 256, 2048)
PARAM(TmStab3, 789, 256, 2048)
PARAM(TmStab4, 720, 256, 2048)
PARAM(TmRise, 121, 20, 1000) // a score this much above the last iteration's halves the time, one 100 below doubles it, ...
PARAM(TmSwing, 824, 0, 2048) // ... within this many 1024ths of a doubling
PARAM(TmFall, 256, 0, 2048) // 1024ths of a doubling for each 100 that the score lies below that of this side's last move, up to 200 either way
PARAM(TmShareAt, 1522, 1025, 3072) // (TmShareAt - s) * TmShareMul
PARAM(TmShareMul, 1549, 0, 4096)
constexpr int ProbCutMargin = 280; // raw eval units above beta
PARAM(ProbCutDepth, 6, 5, 12) // the least depth with ProbCut
PARAM(ProbCutSee, 42, 0, 100) // SEE hundredths asked per raw unit between the static eval and the ProbCut bound
PARAM(CaptSplit, 1, 0, 1) // 1 = capture history moves the SEE line between good and losing captures
PARAM(UpRep, 2, 0, 2) // 1: one move from repeating the line, a node is worth at least a draw; 2: and correction history learns it
PARAM(ProbCutRet, 1024, 0, 1024) // 1024ths of ProbCutMargin taken off the score ProbCut returns

// The network's evaluation times MatScale[pieces on the board] / 1024. A given evaluation wins less often with
// fewer pieces: in 20 million self-play positions of generation 30 the scale S that best fits
// result = sigmoid(score / S) is 285 with 27 or more pieces, 305 at 19 to 22, 335 at 11 to 14, 380 at 7 to 10
// and 470 at 6 or fewer (generation 28: 285 up to 405). The table is 1 - 0.535 * exp(-pieces / 9.13), fitted to
// the mean of the two batches' 285 / S and set to 1024 at 32 pieces, so middlegame evaluations do not change.
constexpr int MatScale[33] = {
    484, 542, 593, 640, 681, 719, 752, 782, 809, 833, 855,
    874, 891, 907, 921, 933, 944, 954, 963, 971, 978, 985,
    991, 996, 1001, 1005, 1008, 1012, 1015, 1017, 1020, 1022, 1024};

// Late move reduction in 1/1024 of a ply, by depth and move number (both capped at 63).
struct ReductionTable {
    int r[64][64] = {};
    ReductionTable() { fill(); }
    void fill() {
        for (int d = 1; d < 64; ++d)
            for (int n = 1; n < 64; ++n)
                r[d][n] = int(1024 * (LmrBase / 100.0 + std::log(d) * std::log(n) / (LmrDiv / 100.0)));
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
// Entries are in 1/16 of an eval unit: the pawn table moves the eval by at most 64 units, all five tables by at most 232.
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
// the game and shrinks it at each new search (ContKeep). Zeroing it on every `go` was the first try, and that
// pre-screen failed: the table never held more than one search. Helper threads leave it unused
// (about 1.2 MB each). Entries are int16_t: gravity keeps them within +/-16,384, and half the
// footprint of int leaves more of a core's L2 to the network and the TT.
constexpr int ContHistStride = 12 * 64;
static_assert(NO_PIECE == 12, "continuation history is indexed by piece 0..11");
int16_t mainContHist[ContHistStride][ContHistStride];

// Capture history: how searched captures fared, by [moving piece][target][captured type]. The main
// thread's table lasts the whole game, as with correction history.
int16_t mainCaptHist[12][64][6];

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
    int16_t history[2][4][64][64] = {}; // [side to move][enemy attacks from * 2 + to][from][to], quiet moves only
    Bitboard threats[MAX_PLY + 1] = {}; // what the enemy attacks at each ply of the current line (see find_threats)
    int16_t ownCorrHist[2][CorrHistSize] = {};
    int16_t (*corrHist)[CorrHistSize] = ownCorrHist; // the main thread's points to mainCorrHist
    int16_t ownNonPawnCorrHist[2][2][CorrHistSize] = {};
    int16_t (*nonPawnCorrHist)[2][CorrHistSize] = ownNonPawnCorrHist; // main thread: mainNonPawnCorrHist
    int16_t ownPieceCorrHist[2][2][CorrHistSize] = {};
    int16_t (*pieceCorrHist)[2][CorrHistSize] = ownPieceCorrHist; // main thread: mainPieceCorrHist
    int16_t ownCaptHist[12][64][6] = {};
    int16_t (*captHist)[64][6] = ownCaptHist; // main thread: mainCaptHist
    Move moveStack[MAX_PLY + 1] = {}; // move played at each ply; MOVE_NONE = null move
    Move excluded[MAX_PLY + 1] = {};  // move a singular search leaves out at each ply
    int rootDepth = 0;
    int doubleExt[MAX_PLY + 2] = {};    // double extensions on the line to each ply
    Piece pieceStack[MAX_PLY + 1] = {}; // piece that played it
    int evalStack[MAX_PLY + 1] = {};    // static eval at each ply of the current line; -VALUE_INF in check
    int reduction[MAX_PLY + 2] = {};    // late move reduction, in plies, of the search that entered each ply
    int cutoffs[MAX_PLY + 3] = {};      // beta cutoffs at each ply since the node two plies up began its moves
    bool formerPv[MAX_PLY + 1] = {};    // whether the node at each ply is or was in a principal variation
    int16_t (*contHist)[ContHistStride] = nullptr; // the main thread's points to mainContHist
    uint64_t rootNodes[64][64] = {}; // [from][to]: nodes spent under each root move, this whole search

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
            // Limits are at least 1 ms: 0 means "no limit", which with a nearly empty clock and no
            // increment would search until told to stop.
            if (limits.movestogo) {
                baseSoft = softLimit = std::max<int64_t>(1, std::min(available, available / limits.movestogo + limits.inc[us] * 3 / 4));
                hardLimit = std::min(available, softLimit * 3);
                if (limits.movestogo > 1) // the moves still to come before the next time control need time too
                    hardLimit = std::min(hardLimit, std::max(softLimit, available / 2));
            } else {
                int64_t plan = available / TmMoves + limits.inc[us] * TmInc / 1024;
                plan += plan * (TmPhase * (popcount(pos.pieces()) - 16) / 16 + TmPly * (80 - std::min(pos.game_ply(), 160)) / 80) / 1024;
                if (const int64_t other = limits.time[~us]; other > 0)
                    plan += plan * TmLead / 1024 * ((limits.time[us] - other) * 1024 / (limits.time[us] + other)) / 1024;
                // A quarter of the clock always stays, so a pause of the machine at the hard limit does not lose the game.
                const int64_t most = std::max<int64_t>(1, available * 3 / 4);
                baseSoft = softLimit = std::clamp<int64_t>(plan, 1, most);
                hardLimit = std::min(most, softLimit * TmHard / 1024);
            }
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
        const BothSliders seen = slider_attacks(ksq, occ), empty = slider_attacks(ksq, 0);
        cs.direct[BISHOP] = seen.bishop;
        cs.direct[ROOK] = seen.rook;
        cs.direct[QUEEN] = seen.bishop | seen.rook;
        cs.direct[KING] = 0;
        cs.blockers = 0;
        for (Bitboard snipers = (empty.bishop & bishops) | (empty.rook & rooks); snipers;) {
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

    // The bands of the ordering scores. Quiet moves lie within +/-QuietBand; gpu/datagen.cu needs all within +/-2^21.
    static constexpr int TtScore = 2'000'000, CaptureScore = 1'500'000, PromotionScore = 1'400'000, KillerScore = 1'300'000;
    static constexpr int QuietBand = 1'000'000, Unscored = -QuietBand - 1;

    // What orders the quiet moves of a node beside their histories (see score_quiets). The sets by piece type hold the
    // squares from which our piece of that type would do what the name says.
    struct QuietNode {
        Bitboard safe[6];   // stand where nothing attacks it, or nothing worth less does and we support it
        Bitboard heavy[6];  // attack an enemy piece worth more
        Bitboard loose[6];  // guard one of our attacked pieces that nothing guards
        Bitboard weak[6];   // attack an enemy piece that nothing guards
        Bitboard chased;    // our pieces attacked by one worth less
        Bitboard guards;    // our pawns and knights that guard an attacked piece: any move of theirs gives that up
        // Our pieces that stand in their own line to such a square, or are the loose piece: asked move by move.
        Bitboard apart, heavier[6], loosePieces, weakPieces, watched;
    };

    void fill(QuietNode& q) const {
        const Color us = pos.side_to_move(), them = ~us;
        const Bitboard occ = pos.pieces(), pawns = pos.pieces(us, PAWN), knights = pos.pieces(us, KNIGHT), king = pos.pieces(us, KING);
        const Bitboard theirQueens = pos.pieces(them, QUEEN), theirRooks = pos.pieces(them, ROOK), theirKnights = pos.pieces(them, KNIGHT),
                       theirBishops = pos.pieces(them, BISHOP);

        // The enemy's attacks, from the cheapest attacker up.
        const SliderReach rb(theirRooks, theirBishops, occ);
        const Bitboard byPawn = pawn_reach(pos.pieces(them, PAWN), them), byMinor = byPawn | knight_reach(theirKnights) | rb.bishop, byRook = byMinor | rb.rook;
        Bitboard attacked = byRook | KingAttacks[pos.king_square(them)];
        if (theirQueens) {
            const SliderReach queen(theirQueens, theirQueens, occ);
            attacked |= queen.rook | queen.bishop;
        }

        // Ours: the squares we attack, and those we attack twice.
        const Bitboard queens = pos.pieces(us, QUEEN), rooks = pos.pieces(us, ROOK), bishops = pos.pieces(us, BISHOP);
        const SliderReach mine(rooks | queens, bishops | queens, occ);
        Bitboard once = mine.rook | mine.bishop, twice = mine.twice;
        auto add = [&](Bitboard a) {
            twice |= once & a;
            once |= a;
        };
        add(pawn_reach_west(pawns, us));
        add(pawn_reach_east(pawns, us));
        for (Bitboard b = knights; b;)
            add(KnightAttacks[pop_lsb(b)]);
        add(KingAttacks[pos.king_square(us)]);

        const Bitboard free = ~attacked, minorSafe = free | (~byPawn & twice);
        q.safe[PAWN] = free | once;
        q.safe[KNIGHT] = q.safe[BISHOP] = minorSafe;
        q.safe[ROOK] = free | (~byMinor & twice);
        q.safe[QUEEN] = free | (~byRook & twice);
        q.safe[KING] = free | twice;
        q.chased = ((knights | bishops) & byPawn) | (rooks & byMinor) | (queens & byRook);

        const Bitboard major = theirRooks | theirQueens, piece = major | theirKnights | theirBishops;
        const SliderReach heavy(theirQueens, major, occ);
        q.heavier[PAWN] = piece;
        q.heavier[KNIGHT] = q.heavier[BISHOP] = major;
        q.heavier[ROOK] = theirQueens;
        q.heavier[QUEEN] = q.heavier[KING] = 0;
        q.heavy[PAWN] = pawn_reach(piece, them);
        q.heavy[KNIGHT] = knight_reach(major);
        q.heavy[BISHOP] = heavy.bishop;
        q.heavy[ROOK] = heavy.rook;
        q.heavy[QUEEN] = q.heavy[KING] = 0;

        q.watched = pos.pieces(us) & attacked;
        q.loosePieces = q.watched & ~once;
        q.weakPieces = pos.pieces(them) & free & ~pos.pieces(them, KING);
        auto toward = [&](Bitboard targets, Bitboard* from) {
            if (!targets) {
                std::fill_n(from, 6, Bitboard(0));
                return;
            }
            const SliderReach r(targets, targets, occ);
            from[PAWN] = pawn_reach(targets, them);
            from[KNIGHT] = knight_reach(targets);
            from[BISHOP] = r.bishop;
            from[ROOK] = r.rook;
            from[QUEEN] = r.bishop | r.rook;
            from[KING] = king_reach(targets);
        };
        toward(q.loosePieces, q.loose);
        toward(q.weakPieces, q.weak);
        Bitboard guard[6];
        toward(q.watched, guard);
        q.guards = (pawns & guard[PAWN]) | (knights & guard[KNIGHT]);
        q.apart = (bishops & (guard[BISHOP] | q.weak[BISHOP] | q.heavy[BISHOP])) | (rooks & (guard[ROOK] | q.weak[ROOK] | q.heavy[ROOK]))
                | (queens & (guard[QUEEN] | q.weak[QUEEN])) | (king & (guard[KING] | q.weak[KING])) | (q.loosePieces & ~pawns);
    }

    // Assigns each move an ordering score, best first. With `later` the quiet moves stay Unscored: half of the nodes are
    // cut off before the first of them is due (score_quiets).
    void score_moves(MoveList& list, int* scores, Move ttMove, int ply, bool later = false) {
        for (int i = 0; i < list.size; ++i) {
            Move m = list.moves[i];
            if (m == ttMove)
                scores[i] = TtScore;
            else if (move_type(m) == EN_PASSANT)
                scores[i] = CaptureScore + PieceValue[PAWN] * 10 - PAWN;
            else if (pos.piece_on(to_sq(m)) != NO_PIECE) {
                // In the main search, captures that lose material by SEE go after the quiet moves.
                int mvvLva = PieceValue[type_of(pos.piece_on(to_sq(m)))] * 10 - type_of(pos.piece_on(from_sq(m)));
                // With CaptSplit a good record lowers the SEE a capture needs, a bad one raises it.
                int threshold = CaptSplit && ply >= 0 && move_type(m) == NORMAL ? -capt_entry(m) / 32 : 0;
                scores[i] = (ply >= 0 && !see_ge(m, threshold) ? -CaptureScore : CaptureScore) + mvvLva;
            }
            else if (move_type(m) == PROMOTION && promotion_type(m) == QUEEN)
                scores[i] = PromotionScore;
            else if (later)
                scores[i] = Unscored;
            else if (ply >= 0 && m == killers[ply][0])
                scores[i] = KillerScore;
            else if (ply >= 0 && m == killers[ply][1])
                scores[i] = KillerScore - 100'000;
            else if (ply >= 0)
                scores[i] = quiet_history(ply, pos.side_to_move(), m, pos.piece_on(from_sq(m)));
            else
                scores[i] = 0;
        }
        for (int i = list.size; i < list.size + ScorePad; ++i) // best_move reads eight at a time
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

    // Side c's history entry for quiet move m, played at `ply`. It goes also by whether the enemy
    // attacks the move's two squares: leaving an attacked square and entering one are different moves.
    int16_t& history_entry(int ply, Color c, Move m) {
        const int attacked = 2 * bool(threats[ply] & square_bb(from_sq(m))) + bool(threats[ply] & square_bb(to_sq(m)));
        return history[c][attacked][from_sq(m)][to_sq(m)];
    }

    // The history of quiet move m of piece pc: its own entry and the continuation entries one and two plies back.
    int quiet_history(int ply, Color c, Move m, Piece pc) {
        int h = history_entry(ply, c, m) * OrdMain / 1024;
        for (int back : {1, 2})
            if (const int16_t* e = cont_entry(ply, back, pc, to_sq(m)))
                h += *e;
        return h;
    }

    // Scores the quiet moves that score_moves left for later, from index i on: the log-odds that the move refutes this
    // node, one unit of them being 13,653, the scale on which the move's own history entry has weight one. Fitted
    // (listwise, on 16,000 nodes in which every quiet move was searched alone) to put a refuting move first.
    void score_quiets(const MoveList& list, int* scores, int i, int ply, CheckSquares& checks) {
        constexpr int Safe = 27580, Heavy[6] = {18022, 16110, 25941, 21299, 0, 0}, SafeCheck = 33450, Check = 20206, Chased = 39594,
                      Loose = 13790, Leaves = 6417, Weak = 9148, Killer[2] = {9011, 6007};
        QuietNode q;
        fill(q);
        const Color us = pos.side_to_move();
        const int16_t *last = cont_entry(ply, 1, Piece(0), 0), *before = cont_entry(ply, 2, Piece(0), 0);
        for (; i < list.size; ++i) {
            if (scores[i] != Unscored)
                continue;
            const Move m = list.moves[i];
            const Square from = from_sq(m), to = to_sq(m);
            const Piece pc = pos.piece_on(from);
            const PieceType pt = type_of(pc);
            const Bitboard at = square_bb(to), left = square_bb(from);
            if (move_type(m) == PROMOTION) {
                scores[i] = quiet_history(ply, us, m, pc);
                continue;
            }
            bool heavy = q.heavy[pt] & at, loose = q.loose[pt] & at, weak = q.weak[pt] & at, leaves = q.guards & left;
            if (q.apart & left) {
                const Bitboard now = attacks_bb(pt, from, pos.pieces()), then = attacks_bb(pt, to, pos.pieces() ^ left);
                heavy = then & q.heavier[pt];
                loose = then & q.loosePieces & ~left;
                weak = then & q.weakPieces & ~now;
                leaves = now & q.watched & ~then;
            }
            const bool safe = q.safe[pt] & at;
            int s = 0;
            if (safe)
                s += Safe + (heavy ? Heavy[pt] : 0);
            if (quiet_gives_check(m, checks))
                s += safe ? SafeCheck : Check;
            s += (q.chased & left ? Chased : 0) + (loose ? Loose : 0) + (weak ? Weak : 0) - (leaves ? Leaves : 0);
            s += m == killers[ply][0] ? Killer[0] : m == killers[ply][1] ? Killer[1] : 0;
            const int own = history_entry(ply, us, m), c1 = last ? last[pc * 64 + to] : 0, c2 = before ? before[pc * 64 + to] : 0;
            scores[i] = s + own + c1 * 2432 / 1024 + c2 * 1391 / 1024;
        }
    }

    // The next move of the main search. The quiet moves get their scores when the first of them is due.
    Move pick_move(MoveList& list, int* scores, int i, int ply, CheckSquares& checks) {
        int best = best_move(list, scores, i);
        if (scores[best] == Unscored) {
            score_quiets(list, scores, i, ply, checks);
            best = best_move(list, scores, i);
        }
        std::swap(list.moves[i], list.moves[best]);
        std::swap(scores[i], scores[best]);
        return list.moves[i];
    }

    // Notes every square the enemy attacks at this ply.
    void find_threats(int ply) {
        const Color them = ~pos.side_to_move();
        Bitboard all = 0;
        for (Bitboard b = pos.pieces(them); b;) {
            const Square s = pop_lsb(b);
            const PieceType pt = type_of(pos.piece_on(s));
            all |= pt == PAWN ? PawnAttacks[them][s] : attacks_bb(pt, s, pos.pieces());
        }
        threats[ply] = all;
    }

    // Moves an entry toward +/-MaxHistory, so the ordering scores made of the entries stay within QuietBand.
    static void gravity(int& h, int bonus) {
        constexpr int MaxHistory = 16384;
        h += bonus - h * std::abs(bonus) / MaxHistory;
    }

    // The capture-history entry of a normal capture that has not been made yet.
    int16_t& capt_entry(Move m) {
        return captHist[pos.piece_on(from_sq(m))][to_sq(m)][type_of(pos.piece_on(to_sq(m)))];
    }

    void update_capt_history(Move m, int bonus) {
        int16_t& e = capt_entry(m);
        int h = e;
        gravity(h, bonus);
        e = int16_t(h);
    }

    void update_history(int ply, Move m, int bonus) {
        int16_t& e = history_entry(ply, pos.side_to_move(), m);
        int h = e;
        gravity(h, bonus);
        e = int16_t(h);
        for (int back = 1; back <= 2; ++back)
            if (int16_t* c = cont_entry(ply, back, pos.piece_on(from_sq(m)), to_sq(m))) {
                int h = *c;
                gravity(h, bonus);
                *c = int16_t(h);
            }
    }

    // The network's eval plus what correction history has learned for these pawns.
    // raw is the evaluation before correction: the table's, or NO_EVAL to have it computed here.
    int optimism[2] = {}; // what each side's evaluations gain in this iteration (Optimism)

    int corrected_eval(int& raw) {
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
        if (raw == NO_EVAL)
            raw = std::clamp(evaluate(pos) * MatScale[popcount(pos.pieces())] / 1024, -VALUE_MATE_IN_MAX_PLY + 1, VALUE_MATE_IN_MAX_PLY - 1);
        int nonPawn = *nonPawnWhite + *nonPawnBlack;
        int pieces = *minor * CorrMinor + *major * CorrMajor;
        int correction = (*pawn + nonPawn * CorrNonPawn / 64 + pieces / 64) / 16;
        if (Optimism)
            correction += optimism[us] * popcount(pos.pieces()) / 32;
        return std::clamp(raw + correction, -VALUE_MATE_IN_MAX_PLY + 1, VALUE_MATE_IN_MAX_PLY - 1);
    }

    // Moves the entry toward the search result, more for deeper searches; the gravity term
    // keeps it within +/-CorrHistLimit.
    void update_corrhist(int diff, int depth) {
        int16_t& e = corrHist[pos.side_to_move()][pawn_index(pos)];
        // A gap of 4,096 reaches the cap at any depth, so clamping it first only prevents overflow.
        int bonus = std::clamp(std::clamp(diff, -4096, 4096) * depth * CorrGain / 1024, -CorrHistLimit / 4, CorrHistLimit / 4);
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
        const BothSliders seen = slider_attacks(to, occ);
        Bitboard attackers = (PawnAttacks[BLACK][to] & pos.pieces(WHITE, PAWN))
                           | (PawnAttacks[WHITE][to] & pos.pieces(BLACK, PAWN))
                           | (KnightAttacks[to] & pos.pieces(KNIGHT))
                           | (KingAttacks[to] & pos.pieces(KING))
                           | (seen.bishop & bishops)
                           | (seen.rook & rooks);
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

    // The index of the best remaining move, the first of the highest scores from i on. With AVX2:
    // their maximum eight at a time, then the first index holding it (the INT_MIN padding past the
    // list never wins: every real score is far above it).
    static int best_move(const MoveList& list, const int* scores, int i) {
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
        return best;
    }

    // Selection sort step: brings the best remaining move to index i.
    static Move pick_move(MoveList& list, int* scores, int i) {
        const int best = best_move(list, scores, i);
        std::swap(list.moves[i], list.moves[best]);
        std::swap(scores[i], scores[best]);
        return list.moves[i];
    }

    // Drops the quiet moves from `first` on that do not give check, once pruning will skip them all.
    // The rest must come out of pick_move in the same order as before: equal scores could change
    // places, so on a tie among them, or with more than eight, the list stays as it is.
    void trim_quiets(MoveList& list, int* scores, int first, Move excludedMove, CheckSquares& cs) const {
        Move keep[8];
        int keepScores[8];
        int n = 0;
        for (int j = first; j < list.size; ++j) {
            Move m = list.moves[j];
            if (m == excludedMove || (is_quiet(m) && !quiet_gives_check(m, cs)))
                continue;
            if (n == 8)
                return;
            for (int k = 0; k < n; ++k)
                if (keepScores[k] == scores[j])
                    return;
            keep[n] = m;
            keepScores[n++] = scores[j];
        }
        for (int k = 0; k < n; ++k) {
            list.moves[first + k] = keep[k];
            scores[first + k] = keepScores[k];
        }
        list.size = first + n;
        for (int j = list.size; j < list.size + ScorePad; ++j) // best_move reads eight at a time
            scores[j] = INT_MIN;
    }

    int qsearch(int alpha, int beta, int ply) {
        pvLength[ply] = 0;
        ++nodes;
        check_limits();
        if (stopped)
            return 0;

        const TTEntry* tte = TT.probe(pos.key()); // any entry is deep enough here
        const bool lateThreats = tte != nullptr;
        const Move ttMove = tte ? tte->move : MOVE_NONE;
        const int ttScore = tte ? score_from_tt(tte->score, ply) : 0;
        const Bound ttBound = tte ? Bound(tte->bound) : BOUND_NONE;
        const bool ttPv = tte && tte->pv;
        int raw = tte ? tte->eval() : NO_EVAL;
        if (beta - alpha == 1 && (!FiftyCut || pos.rule50() < FiftyCut)
            && (ttBound == BOUND_EXACT || (ttBound == BOUND_LOWER && ttScore >= beta) || (ttBound == BOUND_UPPER && ttScore <= alpha)))
            return ttScore;

        int best = corrected_eval(raw);
        if (std::abs(ttScore) < VALUE_MATE_IN_MAX_PLY
            && (ttBound == BOUND_EXACT || (ttBound == BOUND_LOWER && ttScore > best) || (ttBound == BOUND_UPPER && ttScore < best)))
            best = ttScore;
        if (ply >= MAX_PLY - 1 || best >= beta) {
            if (!tte)
                TT.store(pos.key(), MOVE_NONE, score_to_tt(best, ply), 0, BOUND_LOWER, false, raw);
            return best;
        }
        const int originalAlpha = alpha;
        alpha = std::max(alpha, best);

        MoveList list;
        generate(pos, list, NOISY_MOVES);
        int scores[256 + ScorePad];
        score_moves(list, scores, ttMove, -1);

        const Square lastTo = ply > 0 && moveStack[ply - 1] != MOVE_NONE ? to_sq(moveStack[ply - 1]) : SQ_NONE;
        Move bestMove = MOVE_NONE;
        int searched = 0;
        for (int i = 0; i < list.size; ++i) {
            Move m = pick_move(list, scores, i);
            if (QsCount && searched >= QsCount && move_type(m) != PROMOTION && to_sq(m) != lastTo)
                continue;
            if (!see_ge(m, 0)) // losing captures cannot raise the stand-pat score
                continue;
            pos.lateThreats = lateThreats; // before each move: the child sets its own
            if (!pos.do_move(m)) {
                pos.undo_move(m);
                continue;
            }
            ++searched;
            moveStack[ply] = m;
            int score = -qsearch(-beta, -alpha, ply + 1);
            pos.undo_move(m);
            if (stopped)
                return 0;

            if (score > best) {
                best = score;
                if (score > alpha) {
                    alpha = score;
                    bestMove = m;
                    if (score >= beta)
                        break;
                }
            }
        }
        const Bound bound = best >= beta ? BOUND_LOWER : best > originalAlpha ? BOUND_EXACT : BOUND_UPPER;
        TT.store(pos.key(), bestMove, score_to_tt(best, ply), 0, bound, ttPv, raw);
        return best;
    }

    // cutNode: a null-window node that is expected to fail high.
    int search(int alpha, int beta, int depth, int ply, bool cutNode) {
        pvLength[ply] = 0;
        bool inCheck = pos.in_check();
        if (inCheck && depth <= 0) // extend a check only at the horizon, where quiescence would stand pat in it
            depth = 1;
        if (depth <= 0) {
            if (DrawLeaf && pos.is_draw(ply)) { // a node in check has depth 1 by now, so this hides no mate
                ++nodes;
                check_limits();
                return 0;
            }
            return qsearch(alpha, beta, ply);
        }

        ++nodes;
        check_limits();
        if (stopped)
            return 0;

        bool root = ply == 0;
        bool pvNode = beta - alpha > 1;
        if (!root) {
            if (pos.is_draw(ply)) {
                // Checkmate on the hundredth half-move ends the game before the fifty-move rule does.
                if (inCheck && pos.rule50() >= 100 && first_legal_move() == MOVE_NONE)
                    return -VALUE_MATE + ply;
                return 0;
            }
            if (ply >= MAX_PLY - 1) {
                int raw = NO_EVAL;
                return corrected_eval(raw); // scaled and kept out of the mate range, as everywhere
            }
            // The side to move can close a cycle and hold a draw. The score depends on the path, so it
            // stays out of the table.
            if (UpRep && alpha < 0 && excluded[ply] == MOVE_NONE && pos.upcoming_repetition(ply)) {
                alpha = 0;
                if (alpha >= beta) {
                    // What the normal path below learns from a lower bound above the static eval.
                    if (UpRep == 2 && !inCheck) {
                        const TTEntry* entry = TT.probe(pos.key());
                        int raw = entry ? entry->eval() : NO_EVAL;
                        int staticEval = corrected_eval(raw);
                        if (staticEval < 0)
                            update_corrhist(-staticEval, depth);
                    }
                    return 0;
                }
            }
        }

        // A singular search (one move excluded) neither reads nor writes this node's TT entry.
        Move excludedMove = excluded[ply];
        const TTEntry* tte = excludedMove ? nullptr : TT.probe(pos.key());
        const bool lateThreats = excludedMove || tte != nullptr; // a singular search has no tte, but its node had an entry
        Move ttMove = tte ? tte->move : MOVE_NONE;
        int ttScore = tte ? score_from_tt(tte->score, ply) : 0;
        int ttDepth = tte ? tte->depth : -1;
        Bound ttBound = tte ? Bound(tte->bound) : BOUND_NONE;
        if (!excludedMove) // a singular search keeps its node's own flag
            formerPv[ply] = pvNode || (tte && tte->pv);
        const bool ttPv = formerPv[ply];
        // The table's key leaves out the fifty-move clock, so near the limit a stored score may be a win
        // that the clock no longer allows.
        if (tte && !pvNode && ttDepth >= depth && (!FiftyCut || pos.rule50() < FiftyCut)) {
            if (ttBound == BOUND_EXACT
                || (ttBound == BOUND_LOWER && ttScore >= beta)
                || (ttBound == BOUND_UPPER && ttScore <= alpha)) {
                if (ttScore >= beta && ttMove != MOVE_NONE && is_quiet(ttMove) && pos.piece_on(from_sq(ttMove)) != NO_PIECE) {
                    find_threats(ply);
                    update_history(ply, ttMove, std::min(HistMul * depth - HistOff, HistMax) * TtCutBonus / 1024);
                }
                return ttScore;
            }
        }

        int raw = tte ? tte->eval() : NO_EVAL;
        int staticEval = inCheck ? -VALUE_INF : corrected_eval(raw);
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
            int16_t& e = history_entry(ply - 1, ~pos.side_to_move(), prev);
            int h = e;
            gravity(h, std::clamp(-EdMul * (evalStack[ply - 1] + staticEval), -4300, EdMax) + 1400);
            e = int16_t(h);
        }

        // What the move into this node cost the side that played it, by both static evals.
        const int moveCost = !inCheck && !root && evalStack[ply - 1] != -VALUE_INF ? staticEval + evalStack[ply - 1] : 0;
        // Hindsight (Stockfish, Stormphrax, PlentyChess, Reckless): the parent reduced that move before either
        // eval was known. If the move cost a lot, one more ply goes.
        if (!excludedMove && reduction[ply] >= HindDown && depth >= 2 && moveCost >= HindMargin)
            --depth;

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
            const int margin = std::max(0, RfpMargin * (depth - improving) - RfpWorse * (moveCost > 0));
            if (std::abs(eval) < VALUE_MATE_IN_MAX_PLY && eval - margin >= beta) {
                // A static advantage cannot override stalemate.
                if (!has_legal_move())
                    return 0;
                if (EvalKeep && !tte)
                    TT.store(pos.key(), MOVE_NONE, score_to_tt(staticEval, ply), 0, BOUND_LOWER, ttPv, raw);
                return eval;
            }
        }

        // Null-move pruning: if passing the turn still fails high, a real move
        // almost surely would too. Skipped in check, without pieces (zugzwang)
        // and right after another null move. The further the static eval is
        // above beta, the more the null-move search is reduced (up to 3 plies).
        Color us = pos.side_to_move();
        bool hasPieces = pos.pieces(us) & ~pos.pieces(PAWN) & ~pos.pieces(KING);
        if (!pvNode && !inCheck && !root && !excludedMove && depth >= NmpDepth && hasPieces && moveStack[ply - 1] != MOVE_NONE
            && eval >= beta && (!NmpCut || cutNode)) {
            int R = NmpBase + depth / NmpDepthDiv + std::min((eval - beta) / NmpEvalDiv, NmpEvalMax);
            moveStack[ply] = MOVE_NONE;
            pos.do_null_move();
            reduction[ply + 1] = 0;
            int score = -search(-beta, -beta + 1, depth - 1 - R, ply + 1, !cutNode);
            pos.undo_null_move();
            if (stopped)
                return 0;
            if (score >= beta)
                return score >= VALUE_MATE_IN_MAX_PLY ? beta : score;
            if (score > beta - NmpNear)
                --depth;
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
        if (!pvNode && !inCheck && !excludedMove && depth >= ProbCutDepth && std::abs(beta) < VALUE_MATE_IN_MAX_PLY
            && !(ttDepth >= depth - 3 && ttScore < beta + ProbCutMargin)) {
            int probcutBeta = beta + ProbCutMargin;
            int seeThreshold = (probcutBeta - staticEval) * ProbCutSee / 100; // stricter than the plain conversion, 337 raw eval units to 100 SEE units
            MoveList noisy;
            generate(pos, noisy, NOISY_MOVES);
            int noisyScores[256 + ScorePad];
            score_moves(noisy, noisyScores, MOVE_NONE, -1);
            for (int i = 0; i < noisy.size; ++i) {
                Move m = pick_move(noisy, noisyScores, i);
                if (!see_ge(m, seeThreshold))
                    continue;
                Piece moved = pos.piece_on(from_sq(m));
                pos.lateThreats = lateThreats;
                if (!pos.do_move(m)) {
                    pos.undo_move(m);
                    continue;
                }
                moveStack[ply] = m;
                pieceStack[ply] = moved;
                doubleExt[ply + 1] = doubleExt[ply];
                reduction[ply + 1] = 0;
                int v = -qsearch(-probcutBeta, -probcutBeta + 1, ply + 1);
                if (v >= probcutBeta)
                    v = -search(-probcutBeta, -probcutBeta + 1, depth - 4, ply + 1, !cutNode);
                pos.undo_move(m);
                if (stopped)
                    return 0;
                if (v >= probcutBeta) {
                    TT.store(pos.key(), m, score_to_tt(v, ply), depth - 3, BOUND_LOWER, ttPv, raw, TtKeep);
                    return std::abs(v) < VALUE_MATE_IN_MAX_PLY ? v - ProbCutMargin * ProbCutRet / 1024 : v;
                }
            }
        }

        MoveList list;
        generate(pos, list, ALL_MOVES);
        int scores[256 + ScorePad];
        find_threats(ply);
        const bool fitted = !inCheck;
        CheckSquares checkSquares;
        score_moves(list, scores, ttMove, ply, fitted);
        cutoffs[ply + 2] = 0;

        int originalAlpha = alpha;
        int best = -VALUE_INF;
        Move bestMove = MOVE_NONE;
        int legalMoves = 0;
        Move quietsTried[256];
        int quietCount = 0;
        Move capturesTried[256]; // normal captures only
        int captureCount = 0;
        // Off the PV alpha stays the same until a cutoff, quietCount, legalMoves and best never fall, and
        // neither rule looks at the move's own history, so once late move or futility pruning skips a quiet
        // move it would skip every later one that does not give check: drop those together, once a node and
        // only when eight or more moves remain.
        int trimBefore = list.size - 8;

        for (int i = 0; i < list.size; ++i) {
            Move m = fitted ? pick_move(list, scores, i, ply, checkSquares) : pick_move(list, scores, i);
            if (m == excludedMove)
                continue;
            bool quiet = is_quiet(m);

            // Late move pruning: near the leaves, quiet moves this far down
            // the ordering almost never matter, so skip them once a move has
            // kept us out of a mate score. Fewer when the eval is not improving.
            // Moves that give check are kept.
            if (!pvNode && !inCheck && quiet && depth <= LmpDepth && best > -VALUE_MATE_IN_MAX_PLY
                && quietCount >= (LmpBase * 256 + LmpMul * depth * depth) * (improving ? 1024 : LmpNotImp) / (256 * 1024)
                && !quiet_gives_check(m, checkSquares)) {
                if (i < trimBefore) {
                    trimBefore = 0;
                    trim_quiets(list, scores, i + 1, excludedMove, checkSquares);
                }
                continue;
            }

            // Futility pruning: if even a generous margin over the static
            // eval cannot reach alpha, a quiet move will not either, unless it gives check.
            // The margin goes by the depth that this move's late move reduction would leave.
            const int lmrDepth = std::max(0, depth - 1 - ((Reductions.r[std::min(depth, 63)][std::min(legalMoves + 1, 63)] + 1024 * !improving) >> 10));
            const int futValue = staticEval + FutBase + FutMargin * lmrDepth;
            if (!pvNode && !inCheck && quiet && lmrDepth <= FutDepth && best > -VALUE_MATE_IN_MAX_PLY
                && futValue <= alpha && !quiet_gives_check(m, checkSquares)) {
                // The pruned quiets could have reached the futility value, so the node's upper bound
                // is no lower than that (as Stockfish lifts bestValue to futilityValue).
                if (std::abs(futValue) < VALUE_MATE_IN_MAX_PLY)
                    best = std::max(best, futValue);
                if (i < trimBefore) {
                    trimBefore = 0;
                    trim_quiets(list, scores, i + 1, excludedMove, checkSquares);
                }
                continue;
            }

            // SEE pruning: near the leaves, skip a move that loses more material in the exchange
            // on its target square than a depth-scaled margin (wider for captures).
            if (!root && !inCheck && depth <= SeeDepth && best > -VALUE_MATE_IN_MAX_PLY
                && !see_ge(m, quiet ? -SeeQuiet * depth : -SeeCapture * depth * depth))
                continue;

            // Singular extension: when a reduced search without the TT move cannot get near
            // its TT score, that move is the only good one here, so search it a ply deeper.
            // When even the reduced search beats beta, several moves do: cut (multi-cut).
            int extension = 0;
            if (!root && m == ttMove && depth >= SingDepth && ttDepth >= depth - SingTtMargin && ttBound != BOUND_UPPER
                && std::abs(ttScore) < VALUE_MATE_IN_MAX_PLY && ply < 2 * rootDepth) {
                int singularBeta = ttScore - depth * SingMargin / 16;
                excluded[ply] = m;
                int singularScore = search(singularBeta - 1, singularBeta, (depth - 1) / 2, ply, cutNode);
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
                else if (cutNode)
                    extension = -NegExtCut;
            }

            Piece moved = pos.piece_on(from_sq(m));
            pos.lateThreats = lateThreats; // before each move: the child sets its own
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
            reduction[ply + 1] = 0;
            int score;
            if (legalMoves == 1)
                score = -search(-beta, -alpha, newDepth, ply + 1, !pvNode && !cutNode);
            else {
                // Late quiet moves are searched shallower first, and only
                // re-searched at full depth if they beat alpha.
                int r = 0;
                if (depth >= 3 && legalMoves > LmrMoves && quiet && !inCheck && !pos.in_check()) {
                    r = Reductions.r[std::min(depth, 63)][std::min(legalMoves, 63)];
                    r += 1024 * !improving - 1024 * pvNode + LmrCut * cutNode - LmrTtPv * ttPv + LmrCutoffs * (cutoffs[ply + 1] > LmrCutoffN)
                       + LmrAlpha * std::clamp(alpha - staticEval, -512, 512) / 512 + NvPhaseLmr * (popcount(pos.pieces()) - 16) / 16;
                    r -= quiet_history(ply, us, m, moved) / 8192 * 1024;
                    r = std::clamp(r >> 10, 0, depth - 2); // from here on in plies
                }
                reduction[ply + 1] = r;
                evalStack[ply + 1] = -VALUE_INF; // so that afterwards it is this child's, if it got as far as an eval
                score = -search(-alpha - 1, -alpha, newDepth - r, ply + 1, true);
                // The move failed although its child's static eval says it is good: half the reduction and again.
                while (!stopped && score <= alpha && r >= 2 && evalStack[ply + 1] != -VALUE_INF && -evalStack[ply + 1] > alpha + NvTrust) {
                    r /= 2;
                    reduction[ply + 1] = r;
                    evalStack[ply + 1] = -VALUE_INF;
                    score = -search(-alpha - 1, -alpha, newDepth - r, ply + 1, true);
                }
                reduction[ply + 1] = 0;
                // The reduced search beat alpha: re-search at full depth, a ply deeper when it beat the
                // best score by a wide margin, a ply shallower when it barely did (Stockfish).
                if (score > alpha && r > 0) {
                    int reDepth = newDepth + (score > best + DeeperMargin + 2 * newDepth) - (score < best + ShallowMul * newDepth);
                    if (reDepth > newDepth - r)
                        score = -search(-alpha - 1, -alpha, reDepth, ply + 1, pvNode || !cutNode);
                }
                if (score > alpha && score < beta)
                    score = -search(-beta, -alpha, newDepth, ply + 1, false);
            }
            pos.undo_move(m);
            if (root)
                rootNodes[from_sq(m)][to_sq(m)] += nodes - nodesBefore;
            if (stopped)
                return 0;

            if (score > best) {
                best = score;
                if (score > alpha) {
                    alpha = score;
                    bestMove = m;
                    pv[ply][0] = m;
                    for (int j = 0; j < pvLength[ply + 1]; ++j)
                        pv[ply][j + 1] = pv[ply + 1][j];
                    pvLength[ply] = pvLength[ply + 1] + 1;
                    if (score >= beta) {
                        ++cutoffs[ply];
                        if (quiet) {
                            if (m != killers[ply][0]) {
                                killers[ply][1] = killers[ply][0];
                                killers[ply][0] = m;
                            }
                            // Linear in depth and capped, as in Stockfish 15. The old depth² bonus
                            // (100 at depth 10 against the 16,384 limit) never let gravity act, and
                            // kept history too small for any threshold on it to matter.
                            int bonus = std::min(HistMul * depth - HistOff, HistMax);
                            update_history(ply, m, bonus);
                            for (int j = 0; j < quietCount; ++j)
                                update_history(ply, quietsTried[j], -bonus);
                        }
                        if (CaptSplit) {
                            int bonus = std::min(HistMul * depth - HistOff, HistMax);
                            if (!quiet && move_type(m) == NORMAL)
                                update_capt_history(m, bonus);
                            for (int j = 0; j < captureCount; ++j)
                                update_capt_history(capturesTried[j], -bonus);
                        }
                        break;
                    }
                }
            }
            if (quiet)
                quietsTried[quietCount++] = m;
            else if (CaptSplit && move_type(m) == NORMAL)
                capturesTried[captureCount++] = m;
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
                int16_t* entries[3] = {&history_entry(ply - 1, ~us, prev),
                                       cont_entry(ply - 1, 1, pieceStack[ply - 1], to_sq(prev)),
                                       cont_entry(ply - 1, 2, pieceStack[ply - 1], to_sq(prev))};
                for (int16_t* e : entries)
                    if (e) {
                        int h = *e;
                        gravity(h, bonus);
                        *e = int16_t(h);
                    }
            }
            TT.store(pos.key(), bestMove, score_to_tt(best, ply), depth, bound, ttPv, raw, TtKeep);
        }
        return best;
    }

    // One iteration from the root. Aspiration windows: search a narrow window
    // around the last score and widen whichever side fails until the score
    // lands inside it.
    int search_root(int depth, int prevScore) {
        if (Optimism) {
            const int o = Optimism * prevScore / (std::abs(prevScore) + 91);
            optimism[pos.side_to_move()] = o;
            optimism[~pos.side_to_move()] = -o;
        }
        int delta = AspDelta + prevScore * prevScore / AspSq;
        int alpha = -VALUE_INF, beta = VALUE_INF;
        int failHighs = 0;
        if (depth >= 4) {
            alpha = std::max(prevScore - delta, -VALUE_INF);
            beta = std::min(prevScore + delta, int(VALUE_INF));
        }
        while (true) {
            int score = search(alpha, beta, std::max(1, depth - failHighs), 0, false);
            if (stopped)
                return score;
            if (score <= alpha) {
                beta = (alpha + beta) / 2;
                failHighs = 0;
                alpha = std::max(score - delta, -VALUE_INF);
            } else if (score >= beta) {
                beta = std::min(score + delta, int(VALUE_INF));
                failHighs = std::min(failHighs + 1, AspReduce);
            } else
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

int lastScore[2] = {VALUE_INF, VALUE_INF}; // each side's score at its last move of this game, VALUE_INF before the first

} // namespace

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

int Search::unscaled(int score, int pieces) {
    return score * 1024 / MatScale[pieces];
}

void Search::clear() {
    TT.clear();
    lastScore[WHITE] = lastScore[BLACK] = VALUE_INF;
    std::fill(&mainContHist[0][0], &mainContHist[0][0] + ContHistStride * ContHistStride, 0);
    std::fill(&mainCorrHist[0][0], &mainCorrHist[0][0] + 2 * CorrHistSize, 0);
    std::fill(&mainNonPawnCorrHist[0][0][0], &mainNonPawnCorrHist[0][0][0] + 4 * CorrHistSize, 0);
    std::fill(&mainPieceCorrHist[0][0][0], &mainPieceCorrHist[0][0][0] + 4 * CorrHistSize, 0);
    std::fill(&mainCaptHist[0][0][0], &mainCaptHist[0][0][0] + 12 * 64 * 6, 0);
}

void Search::set_threads(int n) {
    threadCount = std::max(1, n);
}

SearchResult Search::think(Position& pos, const SearchLimits& limits, bool verbose) {
    TT.new_search();
    for (auto& prev : mainContHist)
        for (int16_t& h : prev)
            h = h * ContKeep / 1024;
    Searcher s(pos, limits);
    s.contHist = mainContHist;
    s.corrHist = mainCorrHist;
    s.nonPawnCorrHist = mainNonPawnCorrHist;
    s.pieceCorrHist = mainPieceCorrHist;
    s.captHist = mainCaptHist;
    s.set_time_limits();
    SearchResult result;
    int maxDepth = std::min(limits.depth, MAX_PLY - 1);

    // Soft-limit scale by how many iterations in a row the best move has held (after Stash).
    const int StabilityScale[5] = {TmStab0, TmStab1, TmStab2, TmStab3, TmStab4};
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
            double scale = StabilityScale[stability] / 1024.0;
            double octaves = 0;
            if (depth > 1) {
                const int drop = prevScore - score;
                octaves = std::clamp(drop / double(drop > 0 ? 100 : TmRise), -TmSwing / 1024.0, TmSwing / 1024.0);
            }
            if (const int last = lastScore[pos.side_to_move()]; last != VALUE_INF)
                octaves += std::clamp(last - score, -200, 200) / 100.0 * TmFall / 1024.0;
            scale *= std::exp2(octaves);
            // Node-based (after Alexandria and Ethereal): the share of this search's nodes spent under
            // the best move. A clear choice takes most of them and stops sooner, a close one takes
            // longer. 1.0 at a share of 0.82.
            if (depth > 7 && s.nodes && result.best != MOVE_NONE)
                scale *= std::max(0.0, TmShareAt / 1024.0 - double(s.rootNodes[from_sq(result.best)][to_sq(result.best)]) / double(s.nodes)) * TmShareMul / 1024.0;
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
    lastScore[pos.side_to_move()] = result.score;
    result.nodes = s.nodes;
    for (const auto& h : helpers)
        result.nodes += h->nodes;
    return result;
}
