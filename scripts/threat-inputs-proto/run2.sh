cd /mnt/c/Users/Lupe/claude-work/wt-threatin/proto
b() { printf 'setoption name EvalFile value %s\nbench %s\nquit\n' "$3" "$2" | taskset -c 16 $1 2>&1; }
echo "check (random weights):"; timeout 40 bash -c "printf 'setoption name EvalFile value f512rand.nnue\nbench 8\nquit\n' | taskset -c 16 ./chk 2>&1" | tail -4
echo "timing, bench 12:"; for r in 1 2 3; do for n in ../nets/net45t-csnt-k12-h1024-ht128.nnue o768.nnue f768zero.nnue f512zero.nnue f768rand.nnue; do echo "$r $(basename $n) $(b ./eng 12 $n | tail -1)"; done; done
uptime
