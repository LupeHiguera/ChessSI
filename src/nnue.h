#pragma once

#if defined(__linux__)
#include <sys/mman.h>
#endif

#include <cstddef>
#include <cstdint>
#include <new>
#include <string>
#include <vector>

#include "types.h"

class Position;

// NNUE evaluation, trained by nnue/train.py: the board and the threats between its pieces feed H units for each side,
// and products of pairs of units feed the output, in some networks also through a small hidden layer (src/nnue.cpp describes
// the layers and the file).
// Without a network (none compiled in, none loaded with the EvalFile option) evaluate() uses PeSTO.
//
// An accumulator holds the first layer: the board's part from White's side in [0, H) and from Black's in [H, 2H), then
// the threats' part from White's side and from Black's, T values each. Position keeps one per ply and updates it as
// pieces move. A king move that crosses the d/e line or changes king bucket rebuilds that side's half instead.
namespace NNUE {

// Network tables and accumulators start on a cache line, so no 32-byte load or store of them spans two lines.
template <typename T>
struct CacheLineAllocator {
    using value_type = T;
    CacheLineAllocator() = default;
    template <typename U>
    CacheLineAllocator(const CacheLineAllocator<U>&) {}
    T* allocate(std::size_t n) {
        void* p = ::operator new(bytes(n), alignment(n));
#if defined(__linux__)
        if (bytes(n) >= HugePage)
            madvise(p, bytes(n), MADV_HUGEPAGE); // only a request: without huge pages nothing changes
#endif
        return static_cast<T*>(p);
    }
    void deallocate(T* p, std::size_t n) { ::operator delete(p, alignment(n)); }
    // Tables of 2 MB and more fill whole huge pages: the search reads them at random, and with 4 KB pages most reads
    // miss the TLB.
    static constexpr std::size_t HugePage = std::size_t(2) << 20;
    static std::size_t bytes(std::size_t n) {
        const std::size_t b = n * sizeof(T);
        return b < HugePage ? b : (b + HugePage - 1) / HugePage * HugePage;
    }
    static std::align_val_t alignment(std::size_t n) { return std::align_val_t(n * sizeof(T) < HugePage ? 64 : HugePage); }
    template <typename U>
    bool operator==(const CacheLineAllocator<U>&) const { return true; }
};
template <typename T>
using Vector = std::vector<T, CacheLineAllocator<T>>;

// Loads a network, as nnue/train.py exports it or as save() writes it; returns false and keeps the current evaluation if
// the file is neither.
bool load(const std::string& path);
// Writes the network in use in the form the search reads. Compiled in like that, all running processes share it.
bool save(const std::string& path);
// Loads the network compiled in with `make EVALFILE=...`; false if there is none.
bool load_embedded();
bool has_embedded();
bool loaded();

// Changes with every successful load, so a Position can tell its accumulators are stale.
// 0 means no network.
int generation();
int hidden(); // half an accumulator's length: H + T

// The pieces a move adds and removes: at most two of each (castling; a capture removes two).
struct Delta {
    int adds = 0, subs = 0;
    Piece addPiece[2], subPiece[2];
    Square addSq[2], subSq[2];
    void add(Piece p, Square s) { addPiece[adds] = p; addSq[adds++] = s; }
    void sub(Piece p, Square s) { subPiece[subs] = p; subSq[subs++] = s; }
};

void refresh(const Position& pos, int16_t* acc);
// The board's part of acc = prev's updated for the move d that led to pos.
void apply(const int16_t* prev, int16_t* acc, const Delta& d, const Position& pos);
// The threats' part, which may wait until something reads acc. prev must be complete and pos still the position d led to.
void apply_threats(const int16_t* prev, int16_t* acc, const Delta& d, const Position& pos);

// Centipawns from the side to move's point of view.
int evaluate(const Position& pos);

} // namespace NNUE
