#include "../src/movegen.h"
#include "../src/tt.h"

#include <array>
#include <cstdlib>
#include <iostream>

namespace {
int activeGeneration = 1;
int currentCalls = 0;
int staleCalls = 0;

void require(bool condition, const char* message) {
    if (!condition) {
        std::cerr << "NNUE reload regression: " << message << '\n';
        std::exit(EXIT_FAILURE);
    }
}
} // namespace

// Mark each frame with its generation. A stale call is observable without
// reading or writing a vector using the newly loaded network's width.
namespace NNUE {
int generation() { return activeGeneration; }
int hidden() { return activeGeneration == 1 ? 2 : 4; }
void refresh(const Position&, int16_t* acc) { acc[0] = activeGeneration; }
void apply(const int16_t* prev, int16_t* acc, const Delta&, const Position&) {
    if (prev[0] != activeGeneration) {
        ++staleCalls;
        return;
    }
    ++currentCalls;
    acc[0] = prev[0];
}
} // namespace NNUE

int main() {
    Bitboards::init();
    Position::init();
    TT.resize(1);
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
    std::cout << "NNUE reload regression passed\n";
}
