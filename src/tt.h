#pragma once

#include <cstddef>
#include <vector>

#include "nnue.h"
#include "types.h"

enum Bound : uint8_t { BOUND_NONE, BOUND_UPPER, BOUND_LOWER, BOUND_EXACT };

constexpr int NO_EVAL = -32768; // an entry's evaluation when the position was in check

struct TTEntry {
    uint64_t keyEval; // the key's low 48 bits, below the position's static evaluation before correction
    Move move;
    int16_t score;
    int8_t depth;
    uint8_t bound;
    uint8_t generation;
    uint8_t pv; // the position was searched with an open window, now or when an earlier entry said so

    bool holds(uint64_t key) const { return (keyEval ^ key) << 16 == 0 && bound != BOUND_NONE; }
    int eval() const { return int16_t(keyEval >> 48); }
};
static_assert(sizeof(TTEntry) == 16, "four entries fill one 64-byte bucket");

// Four entries share one 64-byte cache line, so a probe still reads a single line but a position
// can sit in any of four places instead of one.
struct alignas(64) TTBucket {
    TTEntry entries[4];
};

// A new result takes its position's entry in the bucket if it has one, else the least valuable:
// an empty entry, then one from an earlier search, then the shallowest. As with one entry per
// bucket, a deeper result for another position written during this search is not replaced.
// The position's own entry is overwritten, except by a depth 0 result or, when the caller asks,
// by one several plies shallower (see store).
class TranspositionTable {
public:
    void resize(size_t megabytes);
    void clear();
    void new_search() { ++generation; }

    // Returns the entry if it holds this key, else nullptr.
    const TTEntry* probe(uint64_t key) const;
    // Starts loading the bucket for `key` into cache, ahead of a probe.
    void prefetch(uint64_t key) const { __builtin_prefetch(table.data() + index(key)); }
    // Quiescence stores at depth 0. Such a result leaves this position's deeper one alone, and one from an earlier search
    // stays while it is more than eight plies deep for each search since.
    // With keep > 0, a result that is not exact and at least that many plies shallower than this position's entry
    // from the same search gives it only its best move. Entries from earlier searches are overwritten.
    void store(uint64_t key, Move move, int score, int depth, Bound bound, bool pv, int eval, int keep = 0);

private:
    size_t index(uint64_t key) const { return size_t((__uint128_t(key) * table.size()) >> 64); }
    NNUE::Vector<TTBucket> table;
    uint8_t generation = 0;
};

extern TranspositionTable TT;

// Mate scores are stored relative to the node, not the root.
inline int score_to_tt(int score, int ply) {
    return score >= VALUE_MATE_IN_MAX_PLY ? score + ply : score <= -VALUE_MATE_IN_MAX_PLY ? score - ply : score;
}
inline int score_from_tt(int score, int ply) {
    return score >= VALUE_MATE_IN_MAX_PLY ? score - ply : score <= -VALUE_MATE_IN_MAX_PLY ? score + ply : score;
}
