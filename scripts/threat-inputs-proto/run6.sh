# Speed with 12 engines at once on cores 0-11, as in a match: the sum of their speeds, against net45t, interleaved.
cd /mnt/c/Users/Lupe/claude-work/wt-threatin; O=$HOME/claude-scratch/d1221/ti; net=$PWD/nets/net45t-csnt-k12-h1024-ht128.nnue; B=/mnt/c/Users/Lupe/claude-work/2026-12-21/ti-nets
pgrep -xc fastchess | sed 's/^/fastchess running: /'
one() { for c in $(seq 0 11); do printf 'setoption name EvalFile value %s\nbench 12\nquit\n' "$2" | taskset -c $c $O/$1 2>&1 | tail -1 & done | awk -v n="$1 $(basename $2 .nnue)" '{s+=$3} END {print n, s, NR}'; }
for r in 1 2 3 4; do one eng $net; for n in o768 f768t256 f768t512 f768t768 o1024 f1024t256 f1024t512; do one eng $B/$n.nnue; done; done > $O/l.txt
python3 - $O/l.txt <<'P'
import sys,collections,statistics as st
d=collections.defaultdict(list)
for l in open(sys.argv[1]):
    e,n,s,c=l.split(); assert c=='12'; d[e+' '+n[:9]].append(float(s))
k0=next(iter(d)); base=d[k0]
for k,v in d.items():
    r=[a/b for a,b in zip(v,base)]; print(f'{k:22} mean per engine {st.median(v)/12e6:.3f}M  ratio {st.median(r):.3f}  range {min(r):.3f}-{max(r):.3f}')
P
