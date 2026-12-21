# Builds the engine, a checking build and a list-only build, then checks and times them (free cores 2-9).
cd /mnt/c/Users/Lupe/claude-work/wt-threatin; O=$HOME/claude-scratch/d1221/ti; mkdir -p $O; net=$PWD/nets/net45t-csnt-k12-h1024-ht128.nnue
B=/mnt/c/Users/Lupe/claude-work/2026-12-21/ti-nets; mkdir -p $B
[ -f $B/f1024t512.nnue ] || ~/nnue/venv/bin/python scripts/threat-inputs-proto/mknet.py $net $B
F="-std=c++20 -O3 -march=native -DNDEBUG -Wall -Wextra"; N="-DEVALFILE=\"$net\""
taskset -c 2 g++ $F "$N" src/*.cpp -o $O/eng -pthread & taskset -c 4 g++ $F -DCHECK_ACC "$N" src/*.cpp -o $O/chk -pthread & taskset -c 6 g++ $F -DLIST_ONLY "$N" src/*.cpp -o $O/list -pthread & wait
b() { printf 'setoption name EvalFile value %s\nbench %s\nquit\n' "$3" "$2" | taskset -c 2 $O/$1 2>&1; }
for n in f768t256rand f1024t256rand; do b chk 8 $B/$n.nnue | tail -3 | head -2; done
echo "$(date +%T) busy: $(uptime | sed 's/.*load/load/')"
for r in 1 2 3; do for n in $net $B/{o768,f768t256,f768t512,f768t768,o1024,f1024t256,f1024t384,f1024t512}.nnue; do echo "$r eng $(basename $n .nnue) $(b eng 12 $n | tail -1)"; done
for n in f768t256 f768t768 f1024t256; do echo "$r list $n $(b list 12 $B/$n.nnue | tail -1)"; done; done > $O/t.txt
python3 - $O/t.txt <<'P'
import sys,collections,statistics as st
d=collections.defaultdict(list); nodes={}
for l in open(sys.argv[1]):
    f=l.split(); k=f[1]+' '+f[2][:14]; d[k].append(int(f[-2])); nodes[k]=f[3]
b=st.median(d['eng net45t-csnt-k12'[:4+14]])
for k,v in d.items(): print(f'{k:24} nodes {nodes[k]:>8}  median {st.median(v)/1e6:.3f}M  {st.median(v)/b:.2f}  range {min(v)/1e6:.2f}-{max(v)/1e6:.2f}  {1e9/st.median(v):.0f} ns')
P
