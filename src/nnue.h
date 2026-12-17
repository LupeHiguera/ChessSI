#pragma once

#include <cstddef>
#include <cstdint>
#include <new>
#include <string>
#include <vector>

#include "types.h"

#if defined(__linux__)
#include <sys/mman.h>
#endif

class Position;

// NNUE evaluation, trained by nnue/train.py: (768 -> H) x 2 perspectives -> SCReLU -> 1.
// Without a network (none compiled in, none loaded with the EvalFile option) evaluate() uses PeSTO.
//
// An accumulator holds the first layer for both perspectives: [0, H) from White's side, [H, 2H)
// from Black's. Position keeps one per ply and updates it as pieces move.
//
// A mirrored network (magic "CSNM" where a plain one has "CSNN") also flips a perspective's view left to
// right while that side's own king stands on files e-h, so each side sees its king on files a-d only.
// A king-bucketed mirrored network (magic "CSNK") further selects one of K feature-transformer tables by
// that side's mirrored king square (a 32-entry bucket map in the file header). A king move that crosses
// the d/e line or changes king bucket rebuilds that side's half from a per-(perspective, flip, bucket)
// Finny refresh cache instead of updating incrementally.
namespace NNUE {

// Network tables and accumulators start on a cache line, so no 32-byte load or store of them spans two lines.
// A table of 2 MB or more (the feature transformer's weights) starts on a 2 MB boundary instead and, on Linux,
// asks for transparent huge pages: one TLB entry then covers 2 MB of its rows instead of 4 KB.
template <typename T>
struct CacheLineAllocator {
    using value_type = T;
    static constexpr std::size_t HugePage = std::size_t(2) << 20;
    CacheLineAllocator() = default;
    template <typename U>
    CacheLineAllocator(const CacheLineAllocator<U>&) {}
    static std::align_val_t alignment(std::size_t bytes) {
#if defined(__linux__) && defined(MADV_HUGEPAGE)
        if (bytes >= HugePage)
            return std::align_val_t(HugePage);
#endif
        (void)bytes;
        return std::align_val_t(64);
    }
    T* allocate(std::size_t n) {
        const std::size_t bytes = n * sizeof(T);
        void* p = ::operator new(bytes, alignment(bytes));
#if defined(__linux__) && defined(MADV_HUGEPAGE)
        if (bytes >= HugePage)
            madvise(p, bytes, MADV_HUGEPAGE);
#endif
        return static_cast<T*>(p);
    }
    void deallocate(T* p, std::size_t n) { ::operator delete(p, alignment(n * sizeof(T))); }
    template <typename U>
    bool operator==(const CacheLineAllocator<U>&) const { return true; }
};
template <typename T>
using Vector = std::vector<T, CacheLineAllocator<T>>;

// Loads a network file; returns false and keeps the current evaluation if it is invalid.
bool load(const std::string& path);
// Loads the network compiled in with `make EVALFILE=...`; false if there is none.
bool load_embedded();
bool has_embedded();
bool loaded();

// Changes with every successful load, so a Position can tell its accumulators are stale.
// 0 means no network.
int generation();
int hidden();

// The pieces a move adds and removes: at most two of each (castling; a capture removes two).
struct Delta {
    int adds = 0, subs = 0;
    Piece addPiece[2], subPiece[2];
    Square addSq[2], subSq[2];
    void add(Piece p, Square s) { addPiece[adds] = p; addSq[adds++] = s; }
    void sub(Piece p, Square s) { subPiece[subs] = p; subSq[subs++] = s; }
};

void refresh(const Position& pos, int16_t* acc);
// acc = prev updated for the move d that led to pos.
void apply(const int16_t* prev, int16_t* acc, const Delta& d, const Position& pos);

// Centipawns from the side to move's point of view.
int evaluate(const Position& pos);

} // namespace NNUE
