# ChessSI on the GPU

Research into running ChessSI's CPU work on GPUs (issue #31). Everything here is CUDA C++ compiled
at run time with NVRTC through CuPy (`pip install cupy-cuda12x`), with Python as the host; no `nvcc`
is needed. The engine itself is unchanged.

| File | What it does |
| --- | --- |
| `chess.cu`, `perft.py` | Move generation and perft. Exact on `tests/perft.epd` to depth 5; Kiwipete depth 5 runs at 5.4 billion nodes per second on an RTX 5080 |
| `nnue.cu`, `nnue_check.py` | Historical CSNN evaluation benchmark, one warp per position. Bit-exact with the engine on 100,000 positions |
| `datagen.cu`, `datagen.py` | Fixed-node self-play using the CUDA search, native move ordering and the datagen game loop |
| `ref.cpp` | CPU reference: `Datagen::play_game` from given positions with a 1 MB TT, to check `datagen.py` line for line |
| `match.py` | Fixed-node matches between two networks, both sides on the GPU, of one size or two, with optional node odds |
| `sprt.py` | The same games as an SPRT: pairs streamed through the GPU until the LLR crosses a bound |
| `bench.py` | Deterministic search throughput (fixed positions, cold searches, GPU time); its score MD5 checks exactness |

## Data generation

```
python gpu/datagen.py run <net.nnue> <out.txt> <games> [nodes=5000] [capacity=1024] [seed=1] [random plies=8]
```

The same command loads the net41 default and the wider threat vocabulary. The CSNT
header selects 3,072 or 6,144 features with H1024, 12 king buckets, eight output buckets
and a 128-unit threat accumulator. For example, from the repository root:

```sh
python gpu/datagen.py run nets/net41-csnt-k12-h1024-ht128-ep24-cur.nnue games.txt 128 5000 128
```

`gpu/match.py` and `gpu/sprt.py` also accept two different network layouts. Each side uses its
own weights and search tables through the game. Fixed-node matches screen new networks.
Use native timed games to measure playing strength. The deeper parity reference uses the
moving piece saved before the move for continuation history when calculating late-move
reductions. The original net41 native release can diverge at that lookup.

It writes the same lines as `chesssi datagen`: `<fen> | <score> | <result> | <eval>`. The kernel is compiled for
the network's hidden size, any multiple of 256: with net19b-h512 and with seeded synthetic 768- and 1024-unit
networks it plays the same 200 games as `ref.cpp` built with each (`claude-work/2026-11-01/parity-h.sh`). A mirrored
network (`CSNM`, from `nnue/train.py --mirror`) gets a build with `-DMIRROR`, which rebuilds a perspective's half
when its king crosses the d/e line; the engine starts that rebuild from its refresh cache, with the same integers. Every game opens
with random legal plies, then plays at a fixed node count, and a finished game's slot is refilled at
once. From the same start positions it writes byte-identical lines to `ref.cpp`, so its data is as good
as the CPU's. The one difference is a 1 MB TT per game instead of 16 MB, which makes little difference at
5,000 nodes. Each game's pawn correction history (64 KB) sits beside its TT, and both are cleared at the
start of a game, as `Search::clear()` clears them in the engine.

Design: one game per warp. All 32 lanes run the same scalar search on one copy of the game in global
memory. Same-address reads are broadcast, and every shared update goes snapshot, `__syncwarp`, write,
since a warp's lanes are not guaranteed to stay in lockstep. Each lane owns 8 of the network's 256
hidden units. The search is not recursive: it runs from an explicit stack of frames, one per game,
because a recursive call saves every lane's registers at each level. A kernel launch plays one ply of
every game, which keeps kernels well under the Windows GPU watchdog. For longer searches, `GPU_BUDGET`
caps the nodes a search runs per launch: it then pauses, with its state in the game, and carries on
in the next launch, with the same result.

Throughput at 5,000 nodes a move with 8 random plies (`datagen.py run`, the rate after 8 minutes). The
first rows are net10 with the search before TT replacement, losing captures last, SEE pruning and correction
history reached the GPU:

| GPU | Games in flight | Positions per second | Nodes per second |
| --- | --- | --- | --- |
| RTX 5080 | 3,072 | about 13,000 | 91M |
| RTX 5060 Ti (first, recursive search) | 1,536 | about 3,400 | 24M |
| RTX 5060 Ti, 2026-11-01: main's search, net14 (256 units) | 3,456 (`auto`) | 6,450 | 44.5M |
| RTX 5060 Ti, 2026-11-01: main's search, net19b (512 units) | 3,456 (`auto`) | 5,630 | 38.6M |
| RTX 5060 Ti, generation 11: net19b with #88's history bonus | 3,456 (`auto`) | 5,708 | 39.1M |
| The same, with the attack tables, dp2a SCReLU, negated rows, in-place bitboards and 128 registers | 3,456 (`auto`) | **6,970** | **47.8M** |
| ChessSI on 13 CPU cores, for comparison | | about 8,300 | 39M |

How the 5080 got from about 5,900 to about 13,000 positions per second, each step byte-identical:

| Change | Positions per second | Measured as |
| --- | --- | --- |
| First version: a recursive search | 5,868 and 5,897 | 200 s runs |
| An explicit stack of frames instead of recursion | 7,743 | 200 s run |
| `do_move`'s board copy and NNUE delta in registers, 16-byte NNUE rows, 168 registers | 8,800 | 150 s run |
| Finished games written while the next ply runs | about 12,500 | an hour of datagen, part of it beside a match |
| Legality before the NNUE update, 16-bit move-ordering scores | 13,038 | half an hour of datagen; +4.5% in paired 150 s runs |

### Since then, on an RTX 5060 Ti

`bench.py` measures the kernel without the noise of a datagen run: 103,680 positions of generation 10, one
cold 5,000-node search each, timed on the GPU with CUDA events. Every row writes the same scores (MD5
`011afff14107`), and `datagen.py` plays the same 200 games as `ref.cpp` built from da0d59c. Two rounds in
opposite orders agree within 0.03 s.

```
head -n 4000000 dg10/gpu1-1002.txt | awk 'NR % 37 == 0' | head -103680 | cut -d'|' -f1 > bench-positions.txt
python gpu/bench.py gpu <net.nnue> bench-positions.txt auto 5000
```

| Change | 256 units (net14) | 512 (net19b) | 768 (net20) |
| --- | --- | --- | --- |
| da0d59c's search (singular extensions, IIR, continuation history, eval-scaled null move), 1,728 at once | 17.30 s | | |
| NNUE update one perspective at a time (spills 104 -> 16 bytes), 3,456 at once (capacity `auto`) | 16.46 s | | |
| Legality tested before `do_move`; a child's check status from its parent's move | 15.48 s | | |
| `generate` writes each bitboard of targets with every lane at once (`add_set`) | 13.51 s | | |
| Each piece's targets in its own lane; move picking and the eval sum as single warp reductions | 12.92 s | 14.71 s | 15.29 s |
| Single squares' attack sets and line masks from tables | 11.36 s | 12.84 s | 13.70 s |
| SCReLU two units at a time (`min.relu.s16x2`, `dp2a`); negated feature rows, so the NNUE update only adds | 11.27 s | 12.25 s | 13.15 s |
| `do_move` and `undo_move` edit the bitboards in place from one lane | 11.12 s | 11.99 s | 12.85 s |
| 128 registers: 16 warps an SM instead of 12 | **9.98 s** | **11.03 s** | **11.96 s** |

Each of the last four rows' changes was also timed alone against an opt-out define in the same tree
(`ATTACK_CALC`, `SCALAR_EVAL`, `NO_NEG_ROWS`, `BOARD_COPY`; the commit messages have the numbers), and each
plays the same games as `ref.cpp` at 256, 512, 768 and 1024 units. The 512- and 768-unit columns use net19b's and
net20's own scores (MD5 `eee9dfdd7980` and `39ad81be3739`). `claude-work/2026-11-01/sass.py` and `liveregs.py`
(SASS from NVRTC, and the source lines where the most registers are live) found the last four.

Tried and dropped, all exact: the network's weights through `__ldg` (0.5-0.8% slower), 128 registers before the
attack tables and the in-place board edits (3-7% slower: 348 bytes of spills), prefetching the child's TT entry and history rows (4-11% slower), a
16-byte-aligned frame (+3%), lane-parallel pawn captures (+2%), and several games per warp (`GPU_GS`, branch
`claude/gpu-multigame`: 10 to 21% fewer searches a second). Also dropped: computing quiescence's SEE test in
`score_moves`, one move per lane, and keeping it in a spare bit of the move's score, plus skipping SEE pruning's
second test for captures already scored good. It was exact only once the picker compared scores with that bit masked
off, since `pick_move` is an unstable selection sort and any change to which tied move comes first reorders the rest.
It saved 0.85% of the time, not worth the extra invariant. With 4, 8 and 12 warps per SM giving 14.1, 24.0 and 29.6M nodes a
second, the SMs are limited by the instructions they issue, not by memory latency: what helps is fewer
instructions per node, above all fewer serial loops that every lane runs together.

### Generation 35, 2026-12-28

Net49 (1,024 units, 256 threat units, 12 king buckets), 5,000 nodes a move: 1.254 times the games a second on the RTX
5080 (95% interval 1.251 to 1.256, paired runs), about 1.33 times on the RTX 5060 Ti (one run). The two cards together
write about 137 games a second. Every game is byte for byte the same as before, and so is every result of `match.py`.

- **Evaluation cache** (`EVC_BITS`, 15): each game keeps the raw network outputs by position key, 256 KB. A 5,000-node
  search comes back to most of its positions; with 2^13 entries 59% of the evaluations were already there. The
  output depends on the pieces and the side to move only, so a hit is exact. `clear_tables` empties it for a new game.
- **Late accumulators** (`LAZY_ACC`): `do_move` notes the network update in 8 bytes, and `acc_complete` computes it when
  an evaluation misses the cache. A king move that rebuilds a view is completed before the next move, while the
  board still belongs to it.
- **One game a block** (`GPU_BLOCK`, 32 threads): a warp starts its next game at once, not when four games are done.
- **Threat evaluation** splits the pairs without threats evenly over the lanes, and pawn captures look only at pawns
  that can capture (both by Astra / GPT-6).

`GPU_GEN="-DEVC_BITS=0" GPU_BLOCK=128` turns the first three off, to compare the games. Tried and dropped: two or four
plies a launch, and `do_move` outside the kernel's main function (both slower).

Short runs read lower than long ones, since all their games start together. A GPU node still costs
far more instructions than a CPU node: before the last row's changes, `-DPROFILE` timers put `do_move`
at about 40% of the time (the NNUE update 22%, the board 14%), `undo_move` at 12% and search control
at 20%.

### Main's search of 2026-12-23

The kernel had fallen ten changes behind `src/search.cpp`. It now has them all: ProbCut, the material scale, pins in
static exchange evaluation, the check extension only at the horizon, null-move reduction of depth/3, the futility
value as a node's bound, the fail-low bonus and the static-eval difference for the previous quiet move, deeper or
shallower re-searches, and repetitions before the root needing two occurrences. With net45t it plays the same 200 games
as `ref.cpp` at 5,000 nodes (23,626 lines).

A match with `ref.cpp` cannot show a mistake both share. The first version ended a game at a position's second
occurrence, in all three game loops, while the search needs the third: 25% of its games were drawn with one side
at 300 or more. After any change, also compare the draw rate, and the share of games drawn at such a score, with
the previous generation's.

Its first version took more time a node. `bench.py` on an idle 5060 Ti, 34,560 positions, 2,880 at once, net45t, each
timed twice in opposite orders:

| Kernel | GPU time | Searches per second |
| --- | --- | --- |
| Before (the search of early December) | 8.38 and 8.39 s | 4,120 |
| Main's search | 10.82 and 10.82 s | 3,195 |
| Main's search and the slider unions one direction a lane (Astra's) | 9.89 and 9.91 s | 3,490 |
| ProbCut's captures through the quiescence states (17,280 positions from here on) | 4.63 and 4.64 s | 3,730 |
| One `do_move` for the move loop and the singular search's return | 4.04 s | **4,280** |

The last two rows compute the same thing with less code. Each inlined copy of `do_move`, the generator or the move loop
in `search_run` takes registers from every node, whether it runs or not: with ProbCut switched off but still compiled in,
the search was as slow as with it on. Spills fell from 296 to 112 bytes. Making the copies functions of their own did not help.

The slider unions were also timed alone on the old search, by a rule fixed beforehand: 7.06% [6.85, 7.32] and 7.03%
[6.73, 7.39] of the time saved in two panels.

A node limit is tested once every 1,024 nodes, in the engine and in the kernel, so 5,000 nodes a move means 5,120.

### net47 on the GPU (2026-12-23)

The kernel also takes `CSNF` networks (full threat inputs, 60,144 int8 rows of 256, as net47). The CPU keeps the threat
sums from move to move. The kernel lists the threats again at every evaluation: each lane takes one attacking piece,
the lanes send their row numbers round, and each lane sums eight of the 256 units. With net47 it plays the same 200
games as `ref.cpp` at 5,000 nodes (25,032 lines).

`bench.py` on an idle 5060 Ti, 17,280 positions, 2,880 at once, 5,000 nodes, every version with the same scores:

| Threat sums | Searches per second |
| --- | --- |
| One row at a time, inlined | 3,297 |
| Not inlined, a lane's eight bytes together | 3,490 |
| Both views' row numbers in one word (Astra's design) | 3,606 |
| Two attacks in flight | **3,920** |
| net45t, for comparison: before, and with `threat_pairwise` not inlined | 4,281 and 4,454 |

Not inlining helps because the search keeps its registers. Three and four attacks in flight were slower (3,853 and
3,795).

At equal card time net47 is the better player, so it makes the training games from generation 34 on. With `sprt.py`,
bounds [0, 10]: the first version (10,240 nodes against net45t's 13,312) gave -0.2 ± 7.2 Elo over 2,081 pairs, and the
last (7,168 against 8,192) +16.3 ± 11.2 over 1,011 pairs, H1. In real generation at 5,000 nodes the 5060 Ti writes
3,221 positions a second with it, against 3,440 with net45t on the kernel before.

## Matches

```
python gpu/match.py <netA.nnue> <netB.nnue> <pairs> [nodes=20000 or <A>:<B>] [seed=1] [book]
```

All pairs play at once, so a 16 GB card holds about 1,024 pairs (two sets of tables per game); play more
as several seeds. Networks of different sizes play through `match_side`: one kernel build per hidden size,
each playing the plies its side is to move, on the same games (`GPU_MATCH_SPLIT=1` forces that path for one
size, and gives the same games as `match_step`, game by game). `nodes` as `<A>:<B>` gives node odds: a bigger
network searches fewer nodes in the same time, so giving it fewer here, in the ratio of the two networks' CPU
nodes per second, estimates a timed match. net19b-h512 against net14 (two seeds of 1,024 pairs each, about
3 minutes each on a 5060 Ti):

| Nodes (net19b : net14) | Seed 1 | Seed 2 |
| --- | --- | --- |
| 20,000 : 20,000 | +70.2 ± 11.4 | +76.4 ± 11.1 |
| 17,000 : 20,000 (CPU speed 2.43M : 2.86M nps) | +34.4 ± 11.3 | +39.9 ± 11.0 |
| 100,000 : 100,000 | +78.7 ± 9.8 | |
| 85,000 : 100,000 | +46.4 ± 10.3 | |

The CPU SPRT of the same pair at 10+0.1 passed at +56.6 ± 14.1 (824 games). Equal nodes overrate the bigger
network by 20-30 Elo; node odds come closer as the node count grows (+37 at 20,000, +46 at 100,000), within the
error at 100,000. So screen networks of different sizes with node odds from measured CPU speed, at about 100,000
nodes (1,024 pairs take about 16 minutes on a 5060 Ti).

It plays each UHO opening with both colors. Games end as in our fastchess SPRTs: mate, stalemate,
threefold repetition, fifty moves, insufficient material, or adjudication. It prints Elo from the game
pairs and the SPRT [0, 5] LLR. Fixed nodes leave speed out, so it compares networks of one size;
anything that changes speed still needs a time-based SPRT.

Validation against CPU SPRTs at 10+0.1, with 512 games at 20,000 nodes a move on an RTX 5060 Ti:

| Match | GPU | CPU SPRT |
| --- | --- | --- |
| net10 vs net10 | 0.500 exactly, every pair 1-1 | |
| net10 vs net9 | +58.9 ± 34.9 (256 games) | +56.8 ± 14.5 |
| mirror vs net9 | −22.4 ± 23.5 | −18.2 ± 9.2 |
| rg05 vs net9 | −45.7 ± 24.9 | −34.5 ± 12.4 |
| hl01 vs net9 | −58.9 ± 24.4 | −49.3 ± 14.9 |

A 512-game match takes about two minutes on a 5060 Ti that is also generating data.

```
python gpu/sprt.py <netA.nnue> <netB.nnue> [nodes=50000] [elo0=0] [elo1=5] [max pairs=20000] [games at once=2w] [seed=1] [book]
```

The same games as an SPRT (alpha = beta = 0.05, pentanomial): a finished game's slot takes the next one at
once, and only the unbroken prefix of pairs, in the order they started, counts, so an early stop sees
what a sequential test would. `GPU_PARAMS` and `GPU_PARAMS_B` give the two sides their constants. Check:
continuation history on against off passed H1 at +27.0 +/- 10.7 after 1,038 pairs at 20,000 nodes, in 4.5
minutes.

**Networks only, not search changes.** A calibration on the 5060 Ti (2,048 games each, at 50,000 and
200,000 nodes) against CPU SPRTs at 10+0.1 agreed for move ordering and evaluation (continuation history
+30.1 vs +22.5, IIR +13.9 vs +15.6, singular extensions +47.1 vs +56.0 at 200,000 nodes), but not for
pruning and extensions (eval-scaled null move +3.4 vs +7.9, negative extension -7.0 vs +3.2) nor for
constants tuned by `spsa.py` (+26.7 vs -0.3: a fixed-node GPU match is the very objective they were tuned
on). So, by the owner's decision of 2026-10-31, search changes are tested on the CPU only.

## Tuning the search's constants

Paused (owner's decision, 2026-10-31): values tuned here did not hold up in CPU SPRTs (see Matches).

```
python gpu/spsa.py <net.nnue> <pairs> [nodes=50000] [games at once=1000] [seed=1] [book]
```

The 20 constants that `src/search.cpp` writes inline are fields of `Params` in `datagen.cu`. They
cover the pruning margins and depths, the null-move reduction, the LMR table, the history bonus cap,
the aspiration windows, and the SEE thresholds in quiescence and in the main search. A match can give each side its own set, per
game. `spsa.py` runs fishtest's SPSA with them. Each game pair plays one opening twice, theta + c*delta
against theta - c*delta, and theta moves as each pair ends. A finished game's slot takes the next
game at once. On an RTX 5080, 800 games at once at 50,000 nodes play about 5.8 pairs a second.

At the end it prints the values the games used as JSON. `GPU_PARAMS` takes that JSON for `datagen.py`,
`match.py` and `spsa.py`. To move tuned values to the engine, write them into `src/search.cpp`, then
check parity: `ref.cpp` built from that source and `datagen.py` with the same `GPU_PARAMS` must write
identical lines. Then run the CPU SPRT.

Two settings keep kernel launches under the Windows GPU watchdog (2 s). Keep games at once within
what the GPU holds at a time (about 1,000 warps on a 5080). `GPU_BUDGET` caps the nodes a search runs
per launch: it pauses with its state in the game and goes on in the next launch, with the same
result, so any node count works.
