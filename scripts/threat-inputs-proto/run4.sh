cd /mnt/c/Users/Lupe/claude-work/wt-threatin
F="-std=c++20 -O3 -march=native -DNDEBUG"; N="-DEVALFILE=\"$PWD/nets/net45t-csnt-k12-h1024-ht128.nnue\""
mkdir -p proto/v/{pf,copyonly}; cp src/*.cpp src/*.h proto/v/copyonly/; cp proto/v/huge/* proto/v/pf/
python3 - <<'P'
p='proto/v/copyonly/nnue.cpp'; s=open(p).read()
a="void apply_threats(const int16_t* prev, int16_t* acc, const NNUE::Delta& d, const Position& pos) {\n    const int h = net.hidden;\n"
assert a in s; open(p,'w').write(s.replace(a,a+"    if (h) { std::copy(prev, prev + 2 * h, acc); return; }\n",1))
p='proto/v/pf/nnue.cpp'; s=open(p).read()
a="                        (added ? r.add[r.adds++] : r.sub[r.subs++]) = row;"
assert a in s; s=s.replace(a,a+"\n                        for (int l = 0; l < h; l += 64) __builtin_prefetch(row + l);",1); open(p,'w').write(s)
P
for v in pf copyonly; do nice taskset -c 16 g++ $F "$N" proto/v/$v/*.cpp -o proto/eng-$v -pthread || echo FAIL $v & done; wait
cd proto; b() { printf 'setoption name EvalFile value %s\nbench %s\nquit\n' "$3" "$2" | taskset -c 16 $1 2>&1; }
b ./eng-huge 13 f768zero.nnue >/dev/null & sleep 1.2; p=$(pgrep -n eng-huge); grep -E 'AnonHuge|Rss' /proc/$p/smaps_rollup; wait
for r in 1 2 3; do for e in eng eng-pf eng-copyonly; do echo "$r $e f768zero $(b ./$e 12 f768zero.nnue | tail -1)"; done; echo "$r pf f512zero $(b ./eng-pf 12 f512zero.nnue | tail -1)"; echo "$r net45t $(b ./eng 12 ../nets/net45t-csnt-k12-h1024-ht128.nnue | tail -1)"; done
grep -aE '^(Games|Elo|LLR)' ~/claude-scratch/d1213/lane/matscale3/log.txt | tail -3; grep -c 'loses on time' ~/claude-scratch/d1213/lane/matscale3/log.txt; df -h / | tail -1
