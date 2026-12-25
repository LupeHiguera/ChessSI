#include "../src/movegen.h"
#include "../src/tt.h"

#include <array>
#include <cstdlib>
#include <iostream>
#include <string>
#include <vector>

namespace {
int activeGeneration = 1;
int currentCalls = 0;
int staleCalls = 0;
const char* section = "reload";

void require(bool condition, const char* message) {
    if (!condition) {
        std::cerr << "NNUE accumulator tests failed at " << section << ": " << message << '\n';
        std::exit(EXIT_FAILURE);
    }
}

// A frame of these stubs. The narrowest network has 4 values a frame, so nothing past MADE is touched.
enum { GENERATION, BOARD_PLY, THREAT_PLY, MADE };
constexpr int16_t Waiting = -1; // THREAT_PLY until the threats are applied

std::string placement(const Position& pos) {
    const std::string fen = pos.fen();
    return fen.substr(0, fen.find(' '));
}

struct ThreatCall {
    const int16_t *prev, *acc;
    std::string board;
};
std::vector<ThreatCall> threatCalls;
std::size_t allowedCalls = SIZE_MAX; // a call too many may come with frames outside the stack: count it, touch nothing
} // namespace

// Mark each frame with its generation. A stale call is observable without
// reading or writing a vector using the newly loaded network's width.
// The other marks: the frame's ply for the board and for the threats, and how often its threats were applied.
namespace NNUE {
int generation() { return activeGeneration; }
int hidden() { return activeGeneration == 1 ? 2 : 4; }
void refresh(const Position&, int16_t* acc) {
    acc[GENERATION] = int16_t(activeGeneration);
    acc[BOARD_PLY] = acc[THREAT_PLY] = acc[MADE] = 0;
}
void apply(const int16_t* prev, int16_t* acc, const Delta&, const Position&) {
    if (prev[0] != activeGeneration) {
        ++staleCalls;
        return;
    }
    ++currentCalls;
    acc[GENERATION] = prev[GENERATION];
    acc[BOARD_PLY] = int16_t(prev[BOARD_PLY] + 1);
    acc[THREAT_PLY] = Waiting;
    acc[MADE] = 0;
}
void apply_threats(const int16_t* prev, int16_t* acc, const Delta&, const Position& pos) {
    threatCalls.push_back({prev, acc, placement(pos)});
    if (threatCalls.size() > allowedCalls)
        return;
    require(acc == prev + 2 * hidden(), "threats applied between frames that are not neighbours");
    require(prev[GENERATION] == activeGeneration && acc[GENERATION] == activeGeneration, "threats of a stale frame");
    require(prev[THREAT_PLY] == prev[BOARD_PLY], "threats applied on an incomplete parent");
    require(acc[BOARD_PLY] == prev[BOARD_PLY] + 1 && acc[THREAT_PLY] == Waiting, "threats applied to a done frame");
    acc[THREAT_PLY] = int16_t(prev[THREAT_PLY] + 1);
    ++acc[MADE];
}
} // namespace NNUE

namespace {
// Built by hand: parse_uci_move tries its move, and that would complete a parent that has to be found waiting.
Move move(const char* text) {
    return make_move(make_square(text[0] - 'a', text[1] - '1'), make_square(text[2] - 'a', text[3] - '1'));
}
const Move E7E5 = move("e7e5"), G1F3 = move("g1f3");

// Starts a case: at most `calls` threat updates may follow.
void begin(const char* name, std::size_t calls) {
    section = name;
    threatCalls.clear();
    allowedCalls = calls;
}
void require_calls(std::size_t calls) { require(threatCalls.size() == calls, "wrong number of threat updates"); }

bool complete(const int16_t* acc, int ply) {
    return acc && acc[GENERATION] == activeGeneration && acc[BOARD_PLY] == ply && acc[THREAT_PLY] == ply
        && acc[MADE] == (ply ? 1 : 0);
}

// One move into the game with nothing waiting: a parent that has a frame below it.
const int16_t* start(Position& pos) {
    section = "setup";
    allowedCalls = SIZE_MAX;
    require(pos.set(StartFEN) && pos.do_move(move("e2e4")), "cannot set up");
    const int16_t* acc = pos.accumulator();
    require(complete(acc, 1), "first frame incomplete");
    return acc;
}


// The threats of an update wait until something reads the frame or a child is made. Every case counts the updates.
void test_waiting_threats() {
    Position pos;
    const int16_t* parent = start(pos);
    const std::string parentBoard = placement(pos);

    begin("case a (move, undo, read the parent)", 0);
    require(pos.do_move(E7E5), "illegal test move");
    pos.undo_move(E7E5);
    require(pos.accumulator() == parent, "parent frame moved");
    require_calls(0);
    require(complete(parent, 1), "parent frame changed");

    parent = start(pos);
    begin("case b (move, read twice)", 1);
    require(pos.do_move(E7E5), "illegal test move");
    require_calls(0);
    const std::string childBoard = placement(pos);
    const int16_t* child = pos.accumulator();
    require(pos.accumulator() == child, "second read gave another frame");
    require_calls(1);
    require(threatCalls[0].prev == parent && threatCalls[0].acc == child && threatCalls[0].board == childBoard,
            "wrong frames or board");
    require(complete(child, 2), "child frame incomplete");

    parent = start(pos);
    begin("case c (two moves, nothing read)", 1);
    require(pos.do_move(E7E5) && pos.do_move(G1F3), "illegal test move");
    require_calls(1);
    require(threatCalls[0].prev == parent && threatCalls[0].board == childBoard, "not listed before the second move");
    pos.undo_move(G1F3);
    require(complete(pos.accumulator(), 2), "first move's frame incomplete");
    require_calls(1);

    parent = start(pos);
    begin("case d (move, null move, read)", 1);
    require(pos.do_move(E7E5), "illegal test move");
    pos.do_null_move();
    require_calls(0);
    child = pos.accumulator();
    require_calls(1);
    require(threatCalls[0].prev == parent && threatCalls[0].board == childBoard, "wrong frame or board");
    require(complete(child, 2), "child frame incomplete");
    pos.undo_null_move();
    require(pos.accumulator() == child, "undoing the null move changed the frame");
    require_calls(1);

    parent = start(pos);
    begin("case e (move, null move, undo it, read)", 1);
    require(pos.do_move(E7E5), "illegal test move");
    pos.do_null_move();
    pos.undo_null_move();
    require_calls(0);
    child = pos.accumulator();
    require_calls(1);
    require(threatCalls[0].prev == parent && threatCalls[0].board == childBoard, "wrong frame or board");
    require(complete(child, 2), "child frame incomplete");

    // Black's pawn move, then the pinned knight's.
    begin("case f (illegal move on a waiting parent)", 1);
    const Move a7a6 = move("a7a6"), e2c3 = move("e2c3");
    require(pos.set("4r1k1/p7/8/8/8/8/4N3/4K3 b - - 0 1") && pos.do_move(a7a6), "illegal test move");
    const std::string pinnedBoard = placement(pos);
    require(!pos.do_move(e2c3), "a pinned piece moved");
    require_calls(1);
    require(threatCalls[0].board == pinnedBoard, "not listed on the parent's board");
    pos.undo_move(e2c3);
    require(complete(pos.accumulator(), 1), "parent frame incomplete");
    require_calls(1);

    parent = start(pos);
    begin("case g (copy of a waiting position)", 2);
    require(pos.do_move(E7E5), "illegal test move");
    Position copy = pos;
    require_calls(0);
    child = pos.accumulator();
    require_calls(1);
    const int16_t* copied = copy.accumulator();
    require_calls(2);
    require(child != copied && threatCalls[0].acc == child && threatCalls[1].acc == copied
            && threatCalls[1].board == childBoard, "not each into its own frame");
    require(complete(child, 2) && complete(copied, 2), "frame incomplete");

    start(pos);
    begin("case h (network changed while waiting)", 0);
    const int stale = staleCalls;
    require(pos.do_move(E7E5), "illegal test move");
    ++activeGeneration;
    require(!pos.accumulator() && pos.do_move(G1F3), "stale frame exposed");
    pos.undo_move(G1F3);
    require(!pos.accumulator() && staleCalls == stale, "stale frame used");
    require_calls(0);

    // Generation 0 is no network, and the generation of a position without frames.
    start(pos);
    const int loaded = activeGeneration;
    begin("case h0 (network gone while waiting)", 0);
    require(pos.do_move(E7E5), "illegal test move");
    activeGeneration = 0;
    require(pos.do_move(G1F3), "illegal test move");
    require(pos.do_move(move("b8c6")) && !pos.accumulator(), "stale frame exposed");
    activeGeneration = loaded;
    require_calls(0);

    start(pos);
    begin("case i (set while waiting)", 0);
    require(pos.do_move(E7E5) && pos.set(StartFEN), "cannot set starting position");
    require(complete(pos.accumulator(), 0), "root frame incomplete");
    require_calls(0);

    start(pos);
    begin("case i (bad FEN while waiting)", 0);
    require(pos.do_move(E7E5) && !pos.set("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQx w KQkq - 0 1"), "bad FEN accepted");
    require(pos.accumulator(), "no frame to read");
    require_calls(0);

    start(pos);
    begin("case i (FEN cut short while waiting: the board stays)", 1);
    require(pos.do_move(E7E5) && !pos.set("8/8"), "short FEN accepted");
    require(complete(pos.accumulator(), 2), "frame of the board that stayed is incomplete");
    require_calls(1);
    require(threatCalls[0].board == childBoard, "wrong board");

    // The stack starts with room for 256 frames.
    section = "setup";
    require(pos.set(StartFEN), "cannot set starting position");
    const std::array<Move, 4> cycle = {G1F3, move("g8f6"), move("f3g1"), move("f6g8")};
    constexpr int Plies = 600;
    begin("case j (stack grows while a parent waits)", Plies);
    const auto oldStack = reinterpret_cast<uintptr_t>(pos.accumulator());
    std::vector<std::string> boards;
    for (int ply = 0; ply < Plies; ++ply) {
        require(pos.do_move(cycle[std::size_t(ply % 4)]), "illegal test move");
        boards.push_back(placement(pos));
        require_calls(std::size_t(ply));
    }
    require(complete(pos.accumulator(), Plies), "last frame incomplete");
    require_calls(Plies);
    for (int ply = 0; ply < Plies; ++ply)
        require(threatCalls[std::size_t(ply)].board == boards[std::size_t(ply)], "wrong board");
    for (int ply = Plies; ply-- > 0;) {
        pos.undo_move(cycle[std::size_t(ply % 4)]);
        require(complete(pos.accumulator(), ply), "a mark was lost");
    }
    require_calls(Plies);
    require(reinterpret_cast<uintptr_t>(pos.accumulator()) != oldStack, "the stack never grew");
}
} // namespace

int main() {
    Bitboards::init();
    Position::init();
    TT.resize(1);
    test_waiting_threats();

    // From here a reload also changes the width.
    section = "reload";
    allowedCalls = SIZE_MAX;
    activeGeneration = 1;
    Position pos;
    require(pos.set(StartFEN), "cannot set starting position");
    const auto initialKey = pos.key();
    std::array<Move, 4> cycle;
    std::size_t ply = 0;
    for (const char* text : {"g1f3", "g8f6", "f3g1", "f6g8"}) {
        Move m = parse_uci_move(pos, text);
        require(m != MOVE_NONE && pos.do_move(m), "illegal setup move");
        cycle[ply++] = m;
    }
    require(pos.is_draw(INT_MAX) && pos.key() == initialKey, "setup did not repeat");
    const auto repeatedFen = pos.fen();

    ++activeGeneration;
    require(pos.accumulator() == nullptr, "stale accumulator exposed");
    require(pos.do_move(cycle.front()), "illegal post-reload move");
    pos.undo_move(cycle.front());
    require(staleCalls == 0, "old frame sent to the new delta updater");
    require(pos.fen() == repeatedFen && pos.key() == initialKey && pos.is_draw(INT_MAX),
            "post-reload undo lost board or repetition state");
    for (auto it = cycle.rbegin(); it != cycle.rend(); ++it)
        pos.undo_move(*it);
    require(pos.fen() == StartFEN && pos.key() == initialKey && !pos.is_draw(INT_MAX),
            "undo across reload did not restore the original position");

    require(pos.set(StartFEN), "cannot refresh the retained position");
    const int previousCalls = currentCalls;
    require(pos.do_move(cycle.front()), "illegal current-generation move");
    require(currentCalls == previousCalls + 1 && pos.accumulator() &&
            pos.accumulator()[0] == activeGeneration, "current frame did not receive its delta");
    std::cout << "NNUE reload regression passed, waiting threats too\n";
}
