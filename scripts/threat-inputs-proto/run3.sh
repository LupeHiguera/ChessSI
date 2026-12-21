cd /mnt/c/Users/Lupe/claude-work/wt-threatin; cat /sys/kernel/mm/transparent_hugepage/{enabled,defrag}; which perf gprof valgrind
F="-std=c++20 -O3 -march=native -DNDEBUG"; N="-DEVALFILE=\"$PWD/nets/net45t-csnt-k12-h1024-ht128.nnue\""
rm -rf proto/v; mkdir -p proto/v/{count,huge,noadd}; for v in count huge noadd; do cp src/*.cpp src/*.h proto/v/$v/; done
python3 - <<'P'
import re
def ed(v,pairs):
    p=f'proto/v/{v}/nnue.cpp'; s=open(p).read()
    for a,b in pairs:
        assert a in s,(v,a); s=s.replace(a,b,1)
    open(p,'w').write(s)
end="    for (Color c : {WHITE, BLACK}) {\n        if (fresh[c])\n            refresh_threats"
ed('count',[("void apply_threats(","struct Cnt { long n=0,r=0,a=0,s=0; ~Cnt(){ std::fprintf(stderr,\"updates %ld refreshed halves %ld rows added/half %.2f removed/half %.2f\\n\",n,r,a/double(2*n-r),s/double(2*n-r)); } } cnt;\nvoid apply_threats("),
 (end,"    ++cnt.n; for (Color c : {WHITE, BLACK}) { cnt.r+=fresh[c]; if(!fresh[c]) { cnt.a+=rows[c].adds; cnt.s+=rows[c].subs; } }\n"+end)])
# noadd: list the rows, then only copy the accumulator (valid only with zero weights): isolates listing cost
ed('noadd',[("            add_threat_rows(acc + c * h, prev + c * h, rows[c]);","            { asm volatile(\"\" : : \"r\"(&rows[c]) : \"memory\"); rows[c].adds = rows[c].subs = 0; add_threat_rows(acc + c * h, prev + c * h, rows[c]); }")])
p='proto/v/huge/nnue.h'; s=open(p).read()
a="T* allocate(std::size_t n) { return static_cast<T*>(::operator new(n * sizeof(T), std::align_val_t(64))); }"
assert a in s
s=s.replace(a,"T* allocate(std::size_t n) { std::size_t b = n * sizeof(T); bool big = b >= (1u << 21); void* p = ::operator new(b, std::align_val_t(big ? 1u << 21 : 64)); if (big) madvise(p, b, MADV_HUGEPAGE); return static_cast<T*>(p); }")
s=s.replace("::operator delete(p, std::align_val_t(64)); }","::operator delete(p, std::align_val_t(n * sizeof(T) >= (1u << 21) ? 1u << 21 : 64)); }").replace("void deallocate(T* p, std::size_t)","void deallocate(T* p, std::size_t n)")
s=s.replace("#include <cstddef>","#include <cstddef>\n#include <sys/mman.h>",1); open(p,'w').write(s)
P
for v in count huge noadd; do nice taskset -c 16,18 g++ $F "$N" proto/v/$v/*.cpp -o proto/eng-$v -pthread || echo FAIL $v & done; wait
cd proto; b() { printf 'setoption name EvalFile value %s\nbench %s\nquit\n' "$3" "$2" | taskset -c 16 $1 2>&1; }
b ./eng-count 10 f768zero.nnue | tail -2
for r in 1 2; do for e in eng eng-huge eng-noadd; do echo "$r $e f768zero $(b ./$e 12 f768zero.nnue | tail -1)"; done; echo "$r huge net45t $(b ./eng-huge 12 ../nets/net45t-csnt-k12-h1024-ht128.nnue | tail -1)"; echo "$r huge o768 $(b ./eng-huge 12 o768.nnue | tail -1)"; done
