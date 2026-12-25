// Exercise the private search boundaries without adding an engine API.
#include "../src/search.cpp"

#include <iostream>
#include <optional>

// Self-play's game loop too, from a position of our choice and with a scripted search.
namespace Search { SearchResult scripted(Position& pos, const SearchLimits&, bool); }
std::string playFrom;
#define think scripted
#define StartFEN playFrom
#include "../src/datagen.cpp"
#undef think
#undef StartFEN

void UCI::send(const std::string&) {}

namespace {
int passed = 0;
int failed = 0;
enum Expected { Cut, SearchTree, Draw, Mated, Stop };

void check(const char* name, const std::string& fen, int depth, int alpha, int beta,
           Expected expected, int ply = 1, bool requirePV = false,
           std::optional<int> expectedScore = std::nullopt) {
    Position pos;
    if (!pos.set(fen)) std::exit(2);
    const std::string originalFen = pos.fen();
    const uint64_t originalKey = pos.key();
    const bool originalDraw = pos.is_draw(INT_MAX);
    const int staticEval = evaluate(pos) * MatScale[popcount(pos.pieces())] / 1024; // as the search scales it
    Search::clear(); // all search state, so each probe starts fresh
    Search::stop = expected == Stop;
    SearchLimits limits;
    limits.nodes = 200000;
    Searcher s(pos, limits);
    if (expected == Stop) s.nodes = 1023;
    const int score = s.search(alpha, beta, depth, ply, false);
    bool ok = pos.fen() == originalFen && pos.key() == originalKey
           && pos.is_draw(INT_MAX) == originalDraw;
    if (expected == Cut) ok &= !s.stopped && s.nodes == 1 && score == staticEval;
    if (expected == SearchTree) ok &= !s.stopped && s.nodes > 1;
    if (expected == Draw) ok &= !s.stopped && score == 0;
    if (expected == Stop) ok &= s.stopped && s.nodes == 1024 && score == 0;
    if (expectedScore) ok &= score == *expectedScore;
    if (requirePV) {
        ok &= s.pvLength[ply] > 0;
        if (s.pvLength[ply] > 0) {
            const Move move = s.pv[ply][0];
            ok &= pos.do_move(move);
            pos.undo_move(move);
            ok &= pos.fen() == originalFen && pos.key() == originalKey;
        }
    }
    Search::stop = false;
    std::cout << (ok ? "PASS " : "FAIL ") << name << ": score " << score
              << ", nodes " << s.nodes << ", stopped " << s.stopped << '\n';
    ok ? ++passed : ++failed;
}

// The original 15 direct probes deliberately leave moveStack zero, isolating
// RFP from NMP at their entry. These two cases preserve actual prefix context.
void check_context(const char* name, bool throughNull) {
    Position pos;
    const std::string initial = throughNull
        ? "5k2/8/2K5/8/8/8/8/R7 w - - 0 1"
        : "5k2/8/2K5/8/8/8/8/R7 b - - 0 1";
    if (!pos.set(initial)) std::exit(2);
    const std::string initialFen = pos.fen();
    const uint64_t initialKey = pos.key();
    const bool initialDraw = pos.is_draw(INT_MAX);
    if (throughNull) pos.do_null_move();
    const Move predecessor = make_move(make_square(5, 7), make_square(4, 7));
    if (!pos.do_move(predecessor)) {
        pos.undo_move(predecessor);
        std::exit(2);
    }
    const std::string contextFen = pos.fen();
    const uint64_t contextKey = pos.key();
    const bool contextDraw = pos.is_draw(INT_MAX);
    const int staticEval = evaluate(pos) * MatScale[popcount(pos.pieces())] / 1024; // as the search scales it
    Search::clear(); // all search state, so each probe starts fresh
    Search::stop = false;
    SearchLimits limits;
    limits.nodes = 200000;
    Searcher s(pos, limits);
    const int ply = throughNull ? 2 : 1;
    if (throughNull) s.moveStack[0] = MOVE_NONE;
    s.moveStack[ply - 1] = predecessor;
    const int score = s.search(0, 1, 3, ply, false);
    bool ok = !s.stopped && s.nodes == 1 && score == staticEval
           && staticEval - RfpMargin * 3 >= 1 // eligible at this depth of 3 with the widest margin
           && pos.rule50() == (throughNull ? 2 : 1)
           && pos.fen() == contextFen && pos.key() == contextKey
           && pos.is_draw(INT_MAX) == contextDraw
           && s.moveStack[ply - 1] == predecessor;
    if (throughNull) ok &= s.moveStack[0] == MOVE_NONE;
    pos.undo_move(predecessor);
    if (throughNull) pos.undo_null_move();
    ok &= pos.fen() == initialFen && pos.key() == initialKey
       && pos.is_draw(INT_MAX) == initialDraw;
    std::cout << (ok ? "PASS " : "FAIL ") << name << ": score " << score
              << ", nodes " << s.nodes << ", stopped " << s.stopped << '\n';
    ok ? ++passed : ++failed;
}

} // namespace

// Plays moves from the start position; the last one must, or must not, complete a third occurrence.
void check_repetition(const char* name, const std::string& moves, bool expected) {
    Position pos;
    bool ok = pos.set("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");
    std::istringstream is(moves);
    for (std::string text; is >> text;) {
        const Move found = parse_uci_move(pos, text);
        ok &= found != MOVE_NONE && pos.do_move(found);
    }
    ok &= pos.is_draw(1) == expected;
    if (ok) ++passed;
    else {
        ++failed;
        std::cout << "FAIL " << name << '\n';
    }
}

// Every clock must leave a limit of at least 1 ms (0 means none) and keep a reserve: a quarter of what is left
// without moves to go, and with them half of it once the plan itself does not need more.
void check_clock() {
    int bad = 0, seen = 0;
    for (const char* fen : {"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "8/8/4k3/8/8/3K4/8/R7 w - - 0 120"}) {
        Position pos;
        if (!pos.set(fen)) std::exit(2);
        SearchLimits limits;
        for (int movestogo : {0, 1, 2, 40})
            for (int64_t inc : {0, 100, 1000})
                for (int64_t other : {0, 1, 1000, 200000})
                    for (int64_t time = 1; time < 200000; time += 1 + time / 16) {
                        limits.movestogo = movestogo;
                        limits.time[WHITE] = time;
                        limits.time[BLACK] = other;
                        limits.inc[WHITE] = limits.inc[BLACK] = inc;
                        Searcher s(pos, limits);
                        s.set_time_limits();
                        const int64_t left = std::max<int64_t>(1, time - 50);
                        const int64_t most = movestogo == 0 ? std::max<int64_t>(1, left * 3 / 4) : movestogo == 1 ? left : std::max(s.softLimit, left / 2);
                        bad += s.softLimit < 1 || s.softLimit > s.hardLimit || s.hardLimit > most;
                        ++seen;
                    }
    }
    std::cout << (bad ? "FAIL" : "PASS") << " time limits: " << bad << " of " << seen << " clocks wrong\n";
    bad ? ++failed : ++passed;
}

// The scripted search: always the same network value for White, scaled as the search scales it, and a quiet move.
int networkValue = 0, pliesPlayed = 0;
SearchResult Search::scripted(Position& pos, const SearchLimits&, bool) {
    ++pliesPlayed;
    SearchResult r;
    const int white = networkValue * MatScale[popcount(pos.pieces())] / 1024;
    r.score = pos.side_to_move() == WHITE ? white : -white;
    for (Move m : legal_moves(pos))
        if (r.best == MOVE_NONE || is_noisy(pos, r.best)) r.best = m;
    return r;
}

// Self-play calls a game won after six plies with a network value of 2,500 or more, whatever the number of pieces.
void check_win_line() {
    for (const char* fen : {"8/5B1K/8/1R6/5k2/8/8/8 w - - 1 99", // drawn at last in a game of generation 34
                            "4k3/pp6/8/8/8/8/6PP/R3K3 w - - 0 40", "r3k2r/pppp4/8/8/8/8/4PPPP/R3K2R w KQkq - 0 20",
                            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"})
        for (int value : {2510, -2510, 2490, -2490}) {
            playFrom = fen, networkValue = value, pliesPlayed = 0;
            std::mt19937_64 rng(1);
            std::vector<Sample> samples;
            const double result = play_game(rng, 0, 0, samples);
            const bool won = pliesPlayed == WinPlies && result == (value > 0 ? 1.0 : 0.0);
            const bool ok = std::abs(value) >= WinScore ? won : pliesPlayed > WinPlies;
            if (!ok)
                std::cout << "FAIL self-play win line: value " << value << ", result " << result << " after " << pliesPlayed
                          << " plies from " << fen << '\n';
            ok ? ++passed : ++failed;
        }
}

int main() {
    Bitboards::init();
    Position::init();
    Eval::init();
    TT.resize(16);
    const std::string rook = "4k3/8/2K5/8/8/8/8/R7 w - - 0 1";
    const std::string rookBlack = "r7/8/8/8/8/2k5/8/4K3 b - - 0 1";
    check("eligible depth one", rook, 1, 0, 1, Cut);
    check("eligible depth three", rook, 3, 0, 1, Cut);
    check("eligible black side", rookBlack, 3, 0, 1, Cut);
    check("root keeps a legal PV", rook, 1, 0, 1, SearchTree, 0, true);
    check("wide window searches", rook, 1, -1, 1, SearchTree);
    check("check searches evasions", "7k/8/5K2/8/8/8/r7/7R b - - 0 1",
          1, -2001, -2000, SearchTree);
    check("pawn-only ending searches", "4k3/P7/2K5/8/8/8/8/8 w - - 0 1",
          1, -2001, -2000, SearchTree);
    check("the deepest eligible depth", rook, RfpDepth, -2001, -2000, Cut);
    check("one ply deeper searches", rook, RfpDepth + 1, -2001, -2000, SearchTree);
    check("mate-band window searches", rook, 1, -VALUE_MATE_IN_MAX_PLY - 1,
          -VALUE_MATE_IN_MAX_PLY, SearchTree);
    check("insufficient static margin searches", rook, 1, 999, 1000, SearchTree);
    check("fifty-move horizon searches", "4k3/8/2K5/8/8/8/8/R7 w - - 98 1",
          3, 0, 1, SearchTree, 1, false, 0);
    check("stalemate overrides static advantage",
          "7k/4p3/4P3/p3P3/P3P3/P1b5/PRb5/K7 w - - 0 1", 1, 0, 1, Draw);
    check("mirrored stalemate overrides static advantage",
          "k7/prB5/p1B5/p3p3/P3p3/4p3/4P3/7K b - - 0 1", 1, 0, 1, Draw);
    check("the ply limit gives the scaled eval", rook, 3, -VALUE_INF, VALUE_INF, Cut, MAX_PLY - 1);
    check("draw exit precedes pruning", "4k3/8/2K5/8/8/8/8/R7 w - - 100 1",
          3, 0, 1, Draw);
    check("stop exit precedes pruning", rook, 3, 0, 1, Stop);
    check("mate on the hundredth half-move", "7k/6Q1/5K2/8/8/8/8/8 b - - 100 95",
          3, -VALUE_INF, VALUE_INF, Mated, 1, false, -VALUE_MATE + 1);
    check("a check with an escape there is a draw", "7k/8/5K2/8/8/8/r7/7R b - - 100 95",
          3, 0, 1, Draw);
    // The last two are from ChessSI's own games, drawn by the move played.
    for (const char* fen : {"7k/8/5KQ1/8/8/8/8/8 w - - 99 95", "6r1/k7/8/8/1R4P1/6K1/6R1/7r w - - 99 122",
                            "3k4/7R/3K4/8/8/1B6/8/1r6 w - - 99 148"})
        check("mate in one at 99 half-moves", fen, 4, -VALUE_INF, VALUE_INF, SearchTree, 0, true, VALUE_MATE - 1);
    check_context("real predecessor enables RFP before NMP", false);
    check_context("null descendant retains RFP eligibility", true);
    check_win_line();
    // The double step leaves an en passant capture on the board that a pin forbids (games found by Astra).
    check_repetition("third occurrence behind a pinned en passant pawn", "e2e4 e7e6 f2f4 d8e7 f4f5 e6f5 e4e5 d7d5 "
                     "g1f3 b8c6 f3g1 c6b8 b1c3 g8f6 c3b1 f6g8", true);
    check_repetition("a legal en passant capture makes another position", "e2e4 e7e6 f2f4 a7a6 f4f5 e6f5 e4e5 d7d5 "
                     "g1f3 b8c6 f3g1 c6b8 b1c3 g8f6 c3b1 f6g8", false);
    check_repetition("the same for Black's pawn", "h2h3 e7e5 e2e3 f7f5 d1e2 f5f4 e3f4 e5e4 d2d4 "
                     "g8f6 b1c3 f6g8 c3b1 b8c6 g1f3 c6b8 f3g1", true);
    check_clock();
    std::cout << passed << " passed, " << failed << " failed\n";
    return failed ? 1 : 0;
}
