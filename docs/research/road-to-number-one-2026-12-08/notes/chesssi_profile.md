# ChessSI: where the time goes

Claude Fable 5.2, 2026-12-09, from `main` `cc5b7ba` (bench 41553, `bench 13` 1,971,785). Measurements, not a
roadmap. Nothing in the repository was changed; every build and experiment was made in a copy.

How to read it:

- **Measured** means run for this note; the command or the tool is named.
- **Estimate** is marked as such.
- Machine: a 4-core cloud Xeon at 2.1 GHz nominal (KVM guest, AVX-512 host, 2 MB L2 per core, 260 MB shared L3,
  transparent huge pages in `madvise` mode, no hardware performance counters). Every ChessSI binary is built
  with `make ARCH=alderlake` (AVX2 + AVX-VNNI + BMI2, no AVX-512), GCC 13.3.
- The machine is noisy: the same binary on the same pinned core takes 1.46 to 2.34 s for `bench 13`. Shares of
  time are stable to a few tenths of a point between runs; speeds are not, so every speed below is a median of
  alternating runs with its range.

## 0. The short version

Where the time goes (middlegame positions, sampled; details in section 2):

| Share | What |
| ---: | --- |
| 20.5% | Incremental accumulator updates (`apply_rows`, `src/nnue.cpp:312-318`) |
| 12.2% | Threat stream, rebuilt from the board at every evaluation |
| 11.5% | Scoring every move (6.8%) and picking them one at a time (4.7%) |
| 8.7% | Output layer |
| 7.5% | A stall on the TT prefetch in `do_move` (3.6% at Hash 16) |
| 6.7% | Legality and check tests, of which `quiet_gives_check` alone is 4.75% |
| 6.0% | SEE |
| 5.4% | Accumulator rebuilds from the Finny cache |
| 5.0% | Correction-history hashes and lookups around each evaluation |
| 4.1% | Move generation |
| 3.8% | `do_move` and `undo_move` themselves |
| 1.3% | TT probe and store |
| 7.3% | Everything else |

- **Speed**: 1.10 million nodes per second on one thread (`bench 13`, median of 11 pinned runs, range 0.84 to
  1.35 million on this noisy host); 6,258 instructions per node; 2.08 times that with 2 threads and 4.36 times
  with 4.
- **Against peers on the same machine**: Obsidian 1.08 to 1.12 million, Berserk 0.86 to 0.92 million,
  Stormphrax 0.46 to 0.50 million, PlentyChess 0.32 to 0.35 million. ChessSI is as fast as the fastest of them
  and two to three times faster than the strongest. Raw speed is not the wall.
- **Per node**: 0.9 evaluations, 0.93 accumulator updates, 0.07 to 0.10 rebuilds, 0.63 to 0.68 TT probes, 7.8
  moves generated, 8.1 to 8.3 scored, 0.9 searched, 1.5 to 1.6 SEE calls, 2.2 `quiet_gives_check` calls.
- **Build flags**: LTO, PGO, both, `-fno-plt`, `-funroll-loops`, non-PIE and static are all inside the noise
  (0.95 to 1.04). clang is 3 to 11% faster than GCC in three batches, but `main` does not compile with it.
- **Exact speedups that measured positive**: aligned tables on huge pages, 3 to 21% (median 11%) in nine
  batches; `quiet_gives_check` from per-node check squares, 2 to 8% (median 3%). Together with two smaller
  experiments, 13 to 21%. Diffs in the appendices.
- **Two exact ideas that did not pay**: a fused cache rebuild (nothing) and an evaluation cache (11% fewer
  instructions, 0 to 6% faster here, slower in the project's own earlier test).
- **Worth knowing first**: the bench signature changes with the compiler and the link layout because of the
  out-of-bounds LMR lookup, and depth 7 does not show it (section 9).

## 1. How the profile was taken

| Tool | What it gives | Build |
| --- | --- | --- |
| Sampling profiler (an `LD_PRELOAD` library written for this note: a 4 kHz timer signal records the program counter and the frame-pointer chain; `addr2line -i` resolves each address to its chain of inlined functions) | Time shares, with inlined code attributed to the source function and line it came from | `-O3 -march=alderlake -g -fno-omit-frame-pointer` (bench 41553 and 1,971,785 verified) |
| `valgrind --tool=callgrind --dump-instr=yes` | Instruction counts, exact call counts; with `--cache-sim=yes --branch-sim=yes`, simulated cache misses and branch mispredictions | `-march=haswell -g`: valgrind 3.22 stops on AVX-VNNI (`vpdpwssd`, "Illegal opcode" in `NNUE::evaluate`). The haswell build searches the same tree |
| Counters added to a copy of the source | Events per node | `-march=alderlake`; node counts verified equal to the unmodified build |

Workloads: `bench 13` (the 14 bench positions, 1,971,785 nodes), `bench 16` (7,383,641 nodes), and ten
middlegame positions from Stockfish's bench list searched to 1,000,000 nodes each with Hash 128 from the main
thread (a `mg` command added to the copy's `uci.cpp`; the search code is untouched).

Start-up and bench set-up (magic search, network parse, table clears) are excluded from every share below.

## 2. Where the time goes (measured)

### 2.1 Time shares, by sampling

Share of search time, three workloads. A sample belongs to the innermost function on its inline chain and call
stack that the table names, so SEE called from `score_moves` counts as SEE, and the attack test inside
`do_move` counts as legality.

| Where | bench 13 | bench 16 | middlegames, 1M nodes each, Hash 128 |
| --- | ---: | ---: | ---: |
| **accumulator update** | **22.9%** | **22.8%** | **20.5%** |
| &nbsp;&nbsp;`apply_rows<1, 1>` | 12.02% | 11.99% | 9.40% |
| &nbsp;&nbsp;`apply_rows<1, 2>` | 8.85% | 8.54% | 9.24% |
| &nbsp;&nbsp;feature index, dispatch, push | 1.91% | 2.12% | 1.87% |
| &nbsp;&nbsp;`apply_rows<2, 2>` | 0.15% | 0.14% | 0.01% |
| **threat stream** | **11.8%** | **11.7%** | **12.2%** |
| &nbsp;&nbsp;row accumulation (nnue.cpp:667-714) | 8.72% | 8.73% | 9.28% |
| &nbsp;&nbsp;attack maps and masks (nnue.cpp:611-665) | 3.11% | 2.97% | 2.90% |
| **move picking and scoring** | **12.0%** | **11.9%** | **11.5%** |
| &nbsp;&nbsp;`score_moves` | 7.01% | 7.02% | 6.78% |
| &nbsp;&nbsp;`pick_move` | 4.97% | 4.90% | 4.70% |
| **do_move / undo_move** | **7.4%** | **7.4%** | **11.3%** |
| &nbsp;&nbsp;`do_move` | 6.02% | 5.85% | 9.65% |
| &nbsp;&nbsp;`undo_move` | 1.17% | 1.29% | 1.19% |
| &nbsp;&nbsp;null move | 0.17% | 0.25% | 0.48% |
| **output layer** | **8.5%** | **8.5%** | **8.7%** |
| &nbsp;&nbsp;board products (nnue.cpp:768-789, 844-845) | 7.46% | 7.58% | 7.76% |
| &nbsp;&nbsp;threat products (nnue.cpp:790-812) | 1.02% | 0.94% | 0.91% |
| **legality and check detection** | **7.0%** | **7.3%** | **6.7%** |
| &nbsp;&nbsp;`quiet_gives_check` | 4.63% | 4.94% | 4.75% |
| &nbsp;&nbsp;in_check at node entry (search.cpp:513) | 0.98% | 0.97% | 0.83% |
| &nbsp;&nbsp;legality test in do_move | 0.60% | 0.61% | 0.44% |
| &nbsp;&nbsp;`has_legal_move` | 0.40% | 0.45% | 0.42% |
| &nbsp;&nbsp;in_check after do_move for LMR (search.cpp:684) | 0.32% | 0.32% | 0.28% |
| **SEE** | **5.6%** | **5.5%** | **6.0%** |
| &nbsp;&nbsp;from search (pruning) | 2.48% | 2.57% | 2.55% |
| &nbsp;&nbsp;from score_moves (captures, main search) | 2.02% | 1.85% | 2.10% |
| &nbsp;&nbsp;from qsearch | 1.10% | 1.04% | 1.36% |
| **search body** | **6.7%** | **6.3%** | **5.8%** |
| &nbsp;&nbsp;search | 6.23% | 5.90% | 5.38% |
| &nbsp;&nbsp;qsearch | 0.45% | 0.45% | 0.47% |
| **accumulator refresh** | **5.9%** | **6.2%** | **5.4%** |
| &nbsp;&nbsp;`rebuild_half` | 5.95% | 6.15% | 5.35% |
| **correction history** | **5.2%** | **5.4%** | **5.0%** |
| &nbsp;&nbsp;corrected_eval: five hashes and lookups | 5.00% | 5.23% | 4.92% |
| &nbsp;&nbsp;`update_corrhist` | 0.20% | 0.13% | 0.12% |
| **move generation** | **4.4%** | **4.3%** | **4.1%** |
| &nbsp;&nbsp;`generate` | 3.17% | 3.06% | 3.11% |
| &nbsp;&nbsp;`generate_pawn_moves` | 0.92% | 0.99% | 0.82% |
| &nbsp;&nbsp;`generate_castling` | 0.08% | 0.08% | 0.07% |
| &nbsp;&nbsp;castling attack tests | 0.21% | 0.13% | 0.01% |
| **TT** | **1.1%** | **1.2%** | **1.3%** |
| &nbsp;&nbsp;probe | 0.74% | 0.83% | 0.93% |
| &nbsp;&nbsp;store | 0.36% | 0.38% | 0.35% |
| **evaluation glue** | **1.2%** | **1.3%** | **1.3%** |
| &nbsp;&nbsp;NNUE::evaluate entry/exit | 0.81% | 0.91% | 0.92% |
| &nbsp;&nbsp;`evaluate` | 0.13% | 0.08% | 0.11% |
| &nbsp;&nbsp;`Position::accumulator` | 0.12% | 0.15% | 0.11% |
| &nbsp;&nbsp;`NNUE::generation` | 0.09% | 0.08% | 0.09% |
| **history updates** | **0.1%** | **0.1%** | **0.1%** |
| **other** | **0.1%** | **0.1%** | **0.1%** |
| samples in search (all samples) | 23,014 (30,019) | 57,894 (62,309) | 77,500 (84,819) |

Grouped the way the question was asked (middlegame column; bench 16 in brackets):

| Group | Share |
| --- | ---: |
| Network, total | 48.0% (50.4%); 53.0% (55.8%) with the correction-history work around it |
| &nbsp;&nbsp;accumulator updates, incremental | 20.5% (22.8%) |
| &nbsp;&nbsp;accumulator rebuilds from the Finny cache | 5.4% (6.2%) |
| &nbsp;&nbsp;threat stream, rebuilt at every evaluation | 12.2% (11.7%) |
| &nbsp;&nbsp;output layer | 8.7% (8.5%) |
| &nbsp;&nbsp;correction-history hashes and lookups around the evaluation | 5.0% (5.4%) |
| &nbsp;&nbsp;glue | 1.3% (1.3%) |
| Move generation | 4.1% (4.3%) |
| Move picking and scoring | 11.5% (11.9%) |
| SEE | 6.0% (5.5%) |
| TT probe and store | 1.3% (1.2%), plus the stall on the TT prefetch in `do_move`: 7.5% with Hash 128 (3.6% with Hash 16), see 2.3 |
| do_move / undo_move without that prefetch stall | about 3.8% (3.8%) |
| Legality and check detection | 6.7% (7.3%), of which `quiet_gives_check` 4.75% (4.9%) |
| History updates | 0.1% (0.1%) |
| Everything else (search body, draw test) | 5.9% (6.5%) |

The evaluation note measured 53% for the network with gprof on bench 16 (`notes/chesssi_nnue.md`, section 2.6);
sampling, which does not slow the small functions the way gprof's call counting does, puts it at 50%.

### 2.2 Cross-check by instruction count and simulated caches (callgrind)

`bench 13` runs 12.34 billion instructions inside the search for 1,971,785 nodes: **6,258 instructions per
node**. (Start-up alone runs 4.2 billion, almost all in the magic search.) The second run is the middlegame
set at 150,000 nodes per position with a simulated 48 KB L1d and a 3 MB last-level cache standing in for one
P-core's L2; it counted 222 L1d read misses, 6.3 misses of the 3 MB cache and 34 mispredicted conditional
branches per node.

| Where | Instructions, bench 13 | Instructions, middlegames | L1d read misses | 3 MB-cache read misses | Mispredicted branches |
| --- | ---: | ---: | ---: | ---: | ---: |
| accumulator update | 19.0% | 19.2% | 59.9% | 39.1% | 10.9% |
| output layer | 15.8% | 16.2% | 3.7% | 0.2% | 8.3% |
| threat stream | 13.8% | 14.1% | 14.8% | 5.6% | 16.6% |
| move picking and scoring | 13.8% | 13.9% | 3.2% | 3.9% | 18.4% |
| search body | 7.1% | 6.9% | 1.2% | 0.2% | 10.4% |
| legality and check detection | 6.1% | 5.8% | 2.5% | 1.3% | 6.3% |
| SEE | 4.6% | 5.5% | 3.0% | 1.1% | 7.9% |
| do_move / undo_move | 5.5% | 5.4% | 1.2% | 0.0% | 4.0% |
| move generation | 3.6% | 3.6% | 0.5% | 0.0% | 12.5% |
| accumulator refresh | 4.7% | 3.5% | 7.4% | 35.8% | 3.0% |
| correction history | 2.8% | 2.9% | 2.1% | 4.8% | 0.0% |
| evaluation glue | 2.3% | 2.4% | 0.0% | 0.0% | 0.8% |
| TT | 0.4% | 0.4% | 0.4% | 8.0% | 0.7% |
| other | 0.3% | 0.2% | 0.0% | 0.0% | 0.2% |
| history updates | 0.1% | 0.1% | 0.1% | 0.0% | 0.0% |

The ranking matches the sampling profile. Where the two differ, the reason is memory or latency, not
instruction count:

- The output layer runs 16% of the instructions in 8.5% of the time: straight-line SIMD over data already in L1.
- Accumulator updates run 19% of the instructions in 21 to 23% of the time, and cause 60% of the L1d misses: every
  update streams two or three 2 KB rows out of the 18.9 MB feature table plus the previous accumulator.
- Rebuilds are 3.5 to 4.7% of the instructions, 5.4 to 6.2% of the time and 36% of the 3 MB-cache misses.
- The correction-history code is 2.9% of the instructions and 5.0 to 5.4% of the time (five multiply-and-fold
  hashes, two of them 128-bit, and five table reads per evaluation).
- `do_move` is 3.5% of the instructions and 5.9 to 9.7% of the time (the prefetch, below).
- 34 mispredictions per node at roughly 15 to 20 cycles each is on the order of a fifth of the node's time
  (estimate). They are spread out: move picking and scoring 18%, threat stream 17% (the bit loops over attacked
  pieces), move generation 12.5%, accumulator update 11%, search body 10%.

### 2.3 The hot loops, by source line

Shares of search time, middlegame set (bench 16 in brackets). "Inlined at" is where the code physically ends up.

| Share | Source | What it is |
| ---: | --- | --- |
| 18.6% (20.5%) | `src/nnue.cpp:312-318`, `apply_rows<1,1>` 9.4% (12.0%) and `apply_rows<1,2>` 9.2% (8.5%), inlined into `apply_mirrored` | `acc[i] = prev[i] + add[i] - sub[i] (- sub2[i])` over 1,024 values, per perspective |
| 9.3% (8.7%) | `src/nnue.cpp:675-702` | Threat rows: 16 `vpaddw` per attacked piece (5.7% is the adds, the rest the bit loops and index arithmetic) |
| 7.8% (7.6%) | `src/nnue.cpp:768-789` | Pairwise clamp, multiply and `vpdpwssd` over 2 x 512 board products |
| 7.5% (3.6%) | `src/position.cpp:328`, the instruction after `TT.prefetch(st.key)` at `:325` | The sample lands on the instruction that follows `prefetcht0`: the prefetch itself is slow to retire. It doubles when the hash grows from 16 MB (bench) to 128 MB (middlegames). With the TT on huge pages it is still 5.9%; without the prefetch the cost moves to `TT.probe` and grows to 13.3% (7.1) |
| 6.8% (7.0%) | `src/search.cpp:273-303`, `score_moves`, inlined at `:609` and `:483` | Line 297, the two continuation-history reads, is 2.5%; line 294, the history read, 1.0% |
| 4.7% (4.9%) | `src/search.cpp:441-466`, `pick_move`, inlined at `:619` and `:487` | Two AVX2 passes over the remaining scores per pick, then two swaps |
| 4.75% (4.9%) | `src/search.cpp:252-270`, `quiet_gives_check` | Line 263 (the mover's attacks from its new square) 2.0%; lines 266-267 (two slider lookups from the enemy king) 0.6% |
| 5.0% (5.4%) | `src/search.cpp:339-347` with `:148-176` | `corrected_eval`: line 170 (the 128-bit fold) 1.1 to 1.4%, line 161 0.8%, lines 342-345 (table reads, divides) 2.2% |
| 4.2% (4.4%) | `src/nnue.cpp:284` and `:289` | The two per-row loops of `rebuild_half`: one pass over the cached half per added or removed piece |
| 2.9% (3.0%) | `src/nnue.cpp:611-665` | Threat stream attack maps: a magic lookup per bishop, rook and queen of both sides |
| 6.0% (5.5%) | `src/search.cpp:381-436`, `see_ge` | Line 418 (`see_pinned`) 1.2%, 403 (rook lookup) 0.8%, 407 0.9% |
| 2.7% | `src/movegen.cpp:93-98` | Piece move loop; pawn moves (`:14-61`) another 0.9% |
| 1.4% | `src/position.cpp:237-244`, `Position::attacked` | All callers: node entry 0.83%, legality in `do_move` 0.44%, after `do_move` for LMR 0.28% |
| 1.2% | `src/search.cpp:622` | `is_quiet(m)` for every picked move |

## 3. Counts per node (measured)

Counters added to a copy of the source; the instrumented binary searches the same trees (41553; 1,971,785;
7,383,641; and 10,004,485 for the middlegame set). A node is what the engine counts: one main-search node or
one quiescence node.

| Per node | bench 13 | bench 16 | middlegames |
| --- | ---: | ---: | ---: |
| Nodes (search + quiescence, as the engine counts them) | 1,971,785 | 7,383,641 | 10,004,485 |
| Main-search nodes | 0.6753 | 0.6913 | 0.6298 |
| Quiescence nodes | 0.3247 | 0.3087 | 0.3702 |
| Main-search nodes in check | 0.0418 | 0.0471 | 0.0326 |
| Main-search nodes that generate moves | 0.2358 | 0.2341 | 0.2112 |
| Returns by reverse futility pruning (each calls `has_legal_move`) | 0.3594 | 0.3685 | 0.3455 |
| Null-move searches tried | 0.0571 | 0.0644 | 0.0701 |
| ... that cut | 0.0251 | 0.0326 | 0.0395 |
| Singular searches | 0.0056 | 0.0059 | 0.0041 |
| **TT probes** | 0.6693 | 0.6848 | 0.6254 |
| TT hits (same key) | 0.1331 | 0.1309 | 0.0895 |
| TT cutoffs | 0.0546 | 0.0556 | 0.0332 |
| Nodes with a TT move | 0.0515 | 0.0485 | 0.0362 |
| TT stores | 0.2275 | 0.2252 | 0.2047 |
| **Network evaluations** (each rebuilds the threat stream) | 0.9072 | 0.9019 | 0.9361 |
| ... from main search | 0.5825 | 0.5932 | 0.5659 |
| ... from quiescence | 0.3247 | 0.3087 | 0.3702 |
| Evaluations of a position already evaluated, found by a 2^16-entry cache | 0.2578 | 0.1913 | 0.1734 |
| ... 2^18 entries | 0.3035 | 0.2598 | 0.2318 |
| ... 2^20 entries | 0.3220 | 0.3008 | 0.2707 |
| ... 2^22 entries | 0.3278 | 0.3155 | 0.2847 |
| Threat features summed per evaluation (two 128-wide rows each) | 6.52 | 6.10 | 6.63 |
| Evaluations that hit the 32-feature cap | 11 in all | 57 in all | 0 |
| **do_move calls** | 1.2307 | 1.2309 | 1.2404 |
| ... rejected as illegal (no accumulator update) | 0.2941 | 0.2979 | 0.3164 |
| **Accumulator updates** (legal do_move) | 0.9365 | 0.9329 | 0.9239 |
| Perspective updates, 1 add + 1 sub | 1.0804 | 1.1084 | 0.9889 |
| Perspective updates, 1 add + 2 sub (captures) | 0.6822 | 0.6508 | 0.7849 |
| Perspective updates, castling | 0.0114 | 0.0098 | 0.0007 |
| **Perspective rebuilds from the Finny cache** | 0.0990 | 0.0970 | 0.0734 |
| Rows added or removed in those rebuilds | 0.5657 | 0.5632 | 0.4645 |
| Rows per rebuild | 5.71 | 5.81 | 6.33 |
| Full refreshes from scratch (`NNUE::refresh`) | one per `position` command | same | same |
| Accumulator updates never read (no evaluation at or below the node) | 0.0558 | 0.0595 | 0.0321 |
| ... the same if a 2^20-entry evaluation cache answered repeats | 0.2729 | 0.2593 | 0.2083 |
| **Move lists generated**, all moves | 0.2375 | 0.2393 | 0.2116 |
| Moves in them | 7.7627 | 7.7908 | 7.7963 |
| Moves per list | 32.68 | 32.56 | 36.84 |
| Move lists generated, captures only | 0.1344 | 0.1349 | 0.1829 |
| Moves in them | 0.3814 | 0.3627 | 0.5172 |
| **Moves scored** | 8.1141 | 8.0545 | 8.2997 |
| `pick_move` calls, main search | 3.4486 | 3.4355 | 3.4651 |
| `pick_move` calls, quiescence | 0.2907 | 0.2797 | 0.3975 |
| **Moves searched**, main search (legal do_move) | 0.7998 | 0.8000 | 0.7439 |
| ... quiet | 0.5856 | 0.5935 | 0.5265 |
| ... captures and promotions | 0.2142 | 0.2065 | 0.2174 |
| Moves searched, quiescence | 0.1350 | 0.1277 | 0.1797 |
| Moves skipped by late-move pruning | 0.7922 | 0.7658 | 0.7620 |
| Moves skipped by futility pruning | 1.3476 | 1.3630 | 1.4053 |
| Moves skipped by SEE pruning, main search | 0.2146 | 0.2072 | 0.2394 |
| Captures skipped by SEE, quiescence | 0.1487 | 0.1459 | 0.2106 |
| `quiet_gives_check` calls | 2.1732 | 2.1675 | 2.1999 |
| ... that found a check | 0.0334 | 0.0387 | 0.0326 |
| **SEE calls**: ordering captures (`score_moves`) | 0.6034 | 0.5676 | 0.6111 |
| SEE calls: pruning in main search | 0.6421 | 0.6109 | 0.6073 |
| SEE calls: quiescence | 0.2907 | 0.2797 | 0.3975 |
| SEE calls that get past the two early exits | 1.1553 | 1.1039 | 1.2504 |
| Attack tests: legality in `do_move` | 1.2307 | 1.2309 | 1.2404 |
| Attack tests: `in_check` at search entry | 0.8650 | 0.8723 | 0.8203 |
| Attack tests: `in_check` after `do_move` for LMR | 0.2548 | 0.2694 | 0.2536 |
| Attack tests: castling generation | 0.1297 | 0.1055 | 0.0071 |
| Beta cutoffs in main search | 0.1332 | 0.1314 | 0.1187 |
| ... on the first legal move | 0.1110 | 0.1094 | 0.0936 |
| ... by the TT move | 0.0309 | 0.0296 | 0.0197 |
| History updates (`update_history` calls) | 0.0876 | 0.0863 | 0.0736 |
| Correction-history updates | 0.0600 | 0.0585 | 0.0508 |
| `is_draw` calls | 0.6751 | 0.6913 | 0.6297 |
| Null moves made | 0.0571 | 0.0644 | 0.0701 |

What the counts say:

1. **The engine scores ten times more moves than it searches.** A node that generates moves generates 33 to 37,
   scores all of them (8.1 to 8.3 per node overall) and picks 15 or 16 of them one by one (3.45 per node), but only
   0.74 to 0.80 per node are searched; 2.4 per node are picked only to be skipped by late-move, futility or SEE
   pruning. Generation, scoring and picking together are 15.5% of the time.
2. **`quiet_gives_check` runs 2.2 times per node and answers "yes" 1.5% of the time.** It is the last test before
   a quiet move is skipped, so every skipped quiet pays two or three slider lookups.
3. **29% of evaluations (middlegames; 33 to 35% in bench) are of a position evaluated before** within reach of a
   2^20-entry cache; a 2^16-entry cache already finds 19 to 28%. The search has no static eval in its TT entry
   and quiescence does not probe the TT at all, so every re-search and every deeper iteration recomputes the
   threat stream and the output layer.
4. **The TT is hit on only 14 to 20% of probes** and only 6 to 8% of main-search nodes have a TT move: 53 to 55%
   of main-search nodes return by reverse futility pruning, which stores nothing.
5. **Almost every accumulator update is used**: only 3.5 to 6.4% are never read. Lazy updates alone would save
   about 1% of time. With an evaluation cache in front, 22 to 29% of updates would become unnecessary.
6. **A Finny-cache rebuild costs about seven incremental updates**: 5.7 to 6.3 rows per rebuild, each row a
   separate pass over the cached half, plus a copy. Rebuilds happen at 8 to 11% of accumulator updates because the 12-bucket map
   gives every square of the king's first two ranks its own bucket.
7. **A quarter of all `do_move` calls are illegal moves** (0.29 to 0.32 per node), nearly all of them at nodes in
   check, where every pseudo-legal move is made and unmade to find the few evasions.
8. 79 to 83% of beta cutoffs come on the first legal move, but only 17 to 23% of cutoffs are by a TT move.

## 4. Speed (measured)

### 4.1 One thread

`bench 13`, `make ARCH=alderlake`, pinned to one core, runs alternating with a second binary:

| Binary | Runs | Median | Fastest | Slowest |
| --- | ---: | ---: | ---: | ---: |
| Built here from `cc5b7ba` | 11 | 1,791 ms = **1,100,941 nps** | 1,684 ms = 1,170,894 nps | 2,342 ms = 841,924 nps |
| The prepared `chesssi-main-alderlake` (same source and flags) | 11 | 1,795 ms = 1,098,487 nps | 1,464 ms = 1,346,848 nps | 2,106 ms = 936,270 nps |

The same binary's median in two other batches of the day was 1,760 and 1,786 ms. So about **1.10 million
nodes per second, 910 ns and 6,258 instructions per node** on this machine, with single runs anywhere from
24% below to 22% above that. Nothing else of mine was running; the spread is the cloud host.

Two things inflate what `bench` itself prints:

- `bench` at its default depth 7 reports about 600,000 nps, not 1.1 million: `bench 1` (721 nodes) takes 45 ms,
  all of it clearing the 16 MB TT and the history tables 14 times, and the whole depth-7 bench takes 65 to 70 ms.
- Start-up takes 0.43 s and 4.2 billion instructions, nearly all of it the search for magic numbers
  (`init_magics`, `src/bitboard.cpp`).

### 4.2 Threads

Start position and two middlegames, `go movetime 5000`, Hash 128, all four cores free, two rounds. The figure
is the `nps` of the last completed iteration's info line.

| Threads | Start position | Middlegame A | Middlegame B | Mean | Times one thread |
| ---: | --- | --- | --- | ---: | ---: |
| 1 | 1.05M, 1.16M | 1.15M, 1.06M | 1.07M, 1.10M | 1.10M | 1.00 |
| 2 | 2.38M, 2.43M | 2.38M, 2.33M | 2.10M, 2.05M | 2.28M | 2.08 |
| 4 | 5.10M, 5.35M | 4.50M, 4.77M | 4.54M, 4.39M | 4.78M | 4.36 |

Middlegame A is `r1bq1rk1/ppp1nppp/4n3/3p3Q/3P4/1BP1B3/PP1N2PP/R4RK1 w - - 1 16`, B is
`r3k2r/3nnpbp/q2pp1p1/p7/Pp1PPPP1/4BNN1/1P5P/R2Q1RK1 w kq - 0 16`.

Nodes per second scale slightly better than linearly. That is not a sign of efficient parallel search: a helper
thread has no continuation history (`cont_entry` returns null for helpers, `src/search.cpp:310-312`), so it
skips two table reads for every quiet move it scores and its nodes are cheaper than the main thread's. A first
round taken while one of my builds was running gave 3.0 to 3.3 times at four threads; it is not in the table.

## 5. Speed next to other engines on this machine (measured)

One thread, Hash 128, `go movetime 5000` on the same three positions, pinned to one core; then each engine's
own `bench`. Nodes per second are only roughly comparable: engines count nodes differently.

| Engine, commit, build | Start position | Middlegame A | Middlegame B | Own bench |
| --- | ---: | ---: | ---: | ---: |
| **ChessSI** `cc5b7ba`, `g++ -O3 -march=alderlake` (four runs each) | 1.05M to 1.29M | 1.02M to 1.16M | 0.81M to 1.10M | 1.10M (`bench 13`) |
| Obsidian `720614a` (2025-09-27), its own recipe: GCC, LTO and PGO, `build=avx2-pext` | 1.12M | 1.08M | 1.12M | 1.16M |
| Berserk `4dc442f` (2026-12-07), `make pgo ARCH=avx2 CC=gcc` | 0.86M | 0.92M | 0.88M | 0.97M |
| Stormphrax `788fcf7` (8.0.5, 2026-12-08), `make avx2-bmi2`: clang, LTO | 0.46M | 0.49M | 0.50M | 0.55M |
| PlentyChess `6e2cfc7` (2026-12-04), `make all arch=bmi2`: clang, LTO, no PGO | 0.32M | 0.34M | 0.35M | 0.52M |

Depth reported after 5 s (not comparable between engines either): ChessSI 21, 21, 19 to 20; Obsidian 22, 21, 23;
Berserk 27, 26, 27; Stormphrax 24, 22, 22; PlentyChess 22, 21, 21.

Could not be built: Stockfish (its network download is refused by the proxy, from both
`tests.stockfishchess.org` and GitHub's raw files); Alexandria (the makefile wants `nn.net` and I did not find
its download in the time allowed); PlentyChess with PGO (clang's profiling runtime is not installed here, so
the table has its plain LTO build); the Rust engines were not tried. Networks from GitHub releases did download.

**What it shows.** ChessSI already searches as many nodes per second as Obsidian, about 25% more than Berserk
and 2.3 to 3.4 times as many as Stormphrax and PlentyChess, the two engines here that sit near the top of the
list. Those two spend two to three times ChessSI's time on every node and are far stronger. Raw speed is not
what separates ChessSI from them. Speed is still worth taking where it is free: the exact changes in section 7
measured +13% to +21% together here, which by the usual rule of 50 to 70 Elo per doubling is about +10 to
+17 Elo (estimate).

## 6. Build flags (measured)

All with `-std=c++20 -O3 -march=alderlake -DNDEBUG`, GCC 13.3 unless said, `bench 13`, one pinned core.
"Sequential" is 15 rounds in which every binary runs once per round in rotating order; "paired" is 8 rounds in
which the binary and the plain build run at the same moment on two cores and then swap cores. Each cell is the
speed relative to the plain build (above 1 is faster).

| Build | Bench 7 / 13 | Sequential: median ms (fastest to slowest) | Sequential, ratio of medians | Paired, geometric mean and 95% interval |
| --- | --- | --- | ---: | ---: |
| Plain (`make ARCH=alderlake`) | 41553 / 1,971,785 | 1,760 (1,493 to 2,201) | 1.000 | |
| **The same binary again (noise floor)** | same | 1,823 (1,631 to 2,381) | 0.965 | 1.001 ± 0.082 |
| `-flto` | same | 1,786 (1,560 to 2,111) | 0.985 | 0.997 ± 0.044 |
| PGO: `-fprofile-generate`, train on `bench 13`, `-fprofile-use` | same | 1,846 (1,458 to 2,348) | 0.953 | 0.996 ± 0.073 |
| `-flto` with PGO | same (the instrumented binary is not, see section 9) | 1,859 (1,619 to 2,235) | 0.947 | 0.960 ± 0.060 |
| `-fno-plt` | same | 1,838 (1,470 to 2,337) | 0.958 | |
| `-funroll-loops` | same | 1,843 (1,544 to 2,218) | 0.955 | |
| `-fno-pie -no-pie` | same | 1,772 (1,496 to 2,057) | 0.993 | 1.006 ± 0.038 |
| `-static` | same | 1,856 (1,451 to 2,131) | 0.948 | 1.035 ± 0.090 |

Two copies of the same binary differ by 3.5% in their medians over 15 rounds, and the paired method is no
tighter on this host. Inside that noise **no GCC flag changes the speed**: link-time optimisation, PGO, both
together, `-fno-plt`, `-funroll-loops`, non-PIE and static linking all land between 0.95 and 1.04. The log's
2026-11-24 row (PGO + LTO 1.00 to 1.01, PGO about 1.02, LTO about 1.03, noise 7 to 20%) stands: PGO on today's
code measured 0.95 sequential and 1.00 paired, which is no gain. The reason is the same as then: half the time
is hand-written SIMD loops and memory waits that a compiler cannot rearrange.

clang is the one build change that came out above the noise. `main` does not compile with clang++ 18 (section
9), and clang's layout changes the bench (section 9), so this comparison uses a copy with two changes that
make it possible: the `std::abs` in the `constexpr` lambda at `src/search.cpp:45` written out by hand, and the
LMR continuation-history lookup given the moved piece. With those, GCC and clang search the same tree
(`bench` 41553, `bench 13` 1,934,158).

| Build of that copy | Batch 1, sequential, 15 rounds | Batch 2, sequential, 10 rounds | Paired, 8 rounds |
| --- | ---: | ---: | ---: |
| `g++` | 1,803 ms, 1.000 | 1,928 ms, 1.000 | 1.000 |
| `g++ -flto` | 1,807 ms, 0.998 | | 0.993 ± 0.049 |
| `clang++` 18.1 | 1,745 ms, 1.033 | 1,744 ms, 1.106 | 1.059 ± 0.071 |
| `clang++ -flto` (lld) | 1,662 ms, 1.085 | 1,784 ms, 1.081 | |

clang is 3 to 11% faster than GCC 13 in three batches out of three (about 6% in the middle), with or without
LTO. That is worth confirming on the 265K with a longer run before the release build changes compiler. clang
with PGO could not be tried: its profiling runtime (`libclang_rt.profile`) is not installed on this machine.

## 7. Where an exact speedup looks possible, ranked

"Exact" means the search visits the same nodes: `bench` 41553 and `bench 13` 1,971,785 unchanged. Five of the
items were tried as quick experiments in copies of the tree (E1 to E4 and E8); every one of them reproduced
41553, 1,971,785, `bench 15` 5,407,142 and the middlegame set's node counts. Timing on this host cannot
separate effects of a few percent (two copies of one binary differ by up to 3.5% in a 15-round median), so each
experiment below lists every batch that was run, not one number.

| Rank | Change | Saving, share of total time | Basis |
| ---: | --- | --- | --- |
| 1 | **Large tables on 2 MB-aligned memory with transparent huge pages; accumulators and cache entries on 64-byte boundaries** (E1, E8) | **Measured: 3% to 21% faster in nine batches, median 11%** for E1; E8 adds 2 to 5% in two batches | Experiment, diff in appendix A |
| 2 | **`quiet_gives_check` from check squares worked out once per node** (E2) | 3.5 to 4% (estimate: 4.75% now, under 1% after). **Measured: 2% to 8% faster in five batches, median 3%**; 2.9% fewer instructions | Experiment, diff in appendix B |
| 3 | Correction-history indices kept per ply and recomputed only when the move changed the pieces they hash | 2 to 3% (estimate) of the 5.0 to 5.4% | Profile, 2.3 |
| 4 | Skip moves that cannot be legal at nodes in check before `do_move` | 1 to 2% (estimate) | Counts: 0.30 illegal `do_move` per node |
| 5 | Threat stream: list the feature rows first, then add them | 1 to 3% (estimate, unproven) | callgrind: 17% of mispredictions, 5.6 per node |
| 6 | Evaluation cache (E4) | Unclear. 11.4% fewer instructions, but **measured 0% to 6% faster in five batches, median 3%**, and the project's own test on the 265K on 2026-12-06 measured it 5 to 10% *slower* | Experiment; diff in appendix C |
| 7 | Lazy accumulator updates | 1% alone (estimate); up to 5 to 6% behind a working evaluation cache | Counts, section 3 |
| 8 | Reuse `in_check` between the LMR test and the child's entry; pinned-piece test instead of the attack test in `do_move` | 0.3% + 0.3% (estimate) | Profile and counts |
| 9 | `Piece` as a byte, piece type by table instead of `% 6` | under 1% (estimate) | `type_of` is 1.5% spread over all callers |
| - | Fused Finny-cache rebuild (E3) | **Measured: nothing** (-2.3%, +1.4%, -1.1% in three batches; 0.4% fewer instructions) | Experiment |
| - | Compiler: clang instead of GCC | 3 to 11% faster, section 6; needs the two source fixes | Measured |

### 7.1 Huge pages and alignment (E1, E8)

What is wrong today (measured with gdb on the unmodified build): `net.ftWeights.data()`, `threatWeights.data()`,
`outWeights.data()` and `Position::accStack.data()` all sit **16 bytes past a page boundary**, because each is
a `std::vector` that glibc serves with `mmap` plus its 16-byte header. Consequences:

- Every other 32-byte load or store on the accumulators, the feature rows, the threat rows and the output
  weights crosses a cache line.
- Every other 2 KB feature row crosses a 4 KB page.
- The 18.9 MB feature table lies on 4,614 small pages and the search touches four to six random rows of it
  per node; the TT lies on 4,096 small pages at Hash 16 and 32,768 at Hash 128.

E1 gives the feature weights, the threat weights and the TT a 2 MB-aligned allocation and asks for huge pages
with `madvise(MADV_HUGEPAGE)` (appendix A, 3 changed lines and one new 33-line header). `/proc/<pid>/smaps_rollup`
shows 151,552 kB of `AnonHugePages` for the E1 binary and 0 for `main`. E8 also puts the accumulator stack and
the Finny-cache halves on 64-byte boundaries.

| Batch | Workload | E1 | Others in the same batch |
| --- | --- | ---: | --- |
| sequential, 15 rounds | bench 13 | 1.111 | |
| paired, 8 rounds | bench 13 | 1.208 ± 0.055 | E1 + E2 + E3 + E4 together: 1.126 ± 0.050 |
| sequential, 12 rounds | bench 13 | 1.125 | TT only 1.015; weights only 0.995 |
| sequential, 12 rounds | bench 13 | 1.029 | aligned but no `madvise` 1.006; **E8 1.052** |
| sequential, 12 rounds | middlegames 200k, Hash 128 | 1.115 | |
| paired, 6 rounds | middlegames 500k, Hash 128 | 1.115 ± 0.078 | all four together 1.141 ± 0.067 |
| sequential, 7 rounds | middlegames 500k, Hash 128 | 1.107 | TT only 0.983; weights only 1.086 |
| sequential, 8 rounds | middlegames 300k, Hash 16 | 1.070 | all four together 1.155 |
| sequential, 8 rounds | middlegames 300k, Hash 16 | 1.030 | aligned but no `madvise` 1.032; **E8 1.083** |

E1 is faster in all nine batches. The split between TT and weights, and between alignment and huge pages, does
not come out of this noise; the weights look like the larger part at Hash 128. All four exact experiments plus
the continuation history and the evaluation cache on huge pages, on the copy with the LMR lookup fixed
(same nodes as that copy's plain build, 1,934,158): 1.216 ± 0.064 paired, 1.207 sequential.

How this fits the project's earlier result. `docs/IDEAS.md:303` records "the TT in transparent huge pages,
+2.7% nps under WSL2 (the host still maps the guest in small pages)", measured on 2026-11-02 and not pursued.
That test moved only the TT, and the feature table then was 1.2 MB (net22, 768 wide, no buckets); today it is
18.9 MB and is read far more often than the TT (four to six rows per node against 0.63 probes). The TT-only
variant here is also within noise of zero. So the old result does not say what the weights will give. This
machine is a virtual machine too, and the profile of the E1 build suggests its host also maps the guest in
small pages: the stall on the TT prefetch only fell from 7.5% to 5.9% (2.3). On hardware or a hypervisor that
honours large pages the gain should be larger than here; under WSL2 it has to be measured.

The stall behind `TT.prefetch` (`src/position.cpp:325`): with the prefetch removed in a copy, `TT.probe` takes
13.3% of the time at Hash 128 and `do_move` drops to 1.9%, so the prefetch does pay for itself (13.3% becomes
7.5% + 0.9%), but more than half of the TT miss is still paid, at the prefetch.

Caveats for whoever implements it: `std::aligned_alloc` does not exist in MinGW (use `_aligned_malloc` there);
Windows large pages need `VirtualAlloc(MEM_LARGE_PAGES)` and a privilege, as the log already says; on Linux
check `cat /sys/kernel/mm/transparent_hugepage/enabled` (this machine: `madvise`). Whether WSL2 on the 265K says
`always` or `madvise` decides how much of this `main` already gets by accident.

### 7.2 `quiet_gives_check` (E2)

It runs 2.2 times per node, 98.5% of the answers are "no", and each call does one to three slider lookups with a
changed occupancy (`src/search.cpp:252-270`). The enemy king, the occupancy and our sliders are the same for
every move of a node, so the node can work out once (and only when a first move asks): the squares from which
each piece type would check the king, and which of our pieces stand alone between that king and one of our
sliders. A move then checks if its target is a check square for its piece, or if it is such a blocker and
leaves the line through the king. Castling keeps the old code. The equivalence rests on the enemy king not
being in check before our move, which holds at every node the search reaches. Diff in appendix B.

Batches: bench 13 sequential 1.022; middlegames Hash 128 sequential 1.076; bench 13 paired 1.032 ± 0.043;
middlegames 500k paired 1.019 ± 0.050; middlegames Hash 16 sequential 1.048. callgrind: 16,273,573,557
instructions for `bench 13` against 16,626,376,327, which is 2.9% of the search's 12.34 billion.

### 7.3 Correction-history indices

`corrected_eval` (`src/search.cpp:339-347`) computes five hashes from bitboards at every evaluation: pawns,
each side's non-pawn pieces, minor pieces and kings, major pieces and kings (`:148-176`, two of them with
128-bit multiplies). After a typical quiet piece move two of the five change (the mover's non-pawn hash, and
the minor or the major hash); after a pawn push, one. Keeping the five indices in `StateInfo` and recomputing
only those whose inputs the move touched gives the same indices with about 40% of the hashing. Estimate: 2 to
3% of total time. Replacing the multiplicative hashes with incrementally updated Zobrist keys, as other
engines do, would save about 4%, but it changes which positions share an entry, so it is not exact and needs a
`[-5, 0]` test.

### 7.4 Illegal moves at nodes in check

0.29 to 0.32 `do_move`/`undo_move` pairs per node are for moves `do_move` then rejects, a quarter of all calls
(the accumulator update is already skipped for them). Nearly all come from nodes in check, where the search
makes every pseudo-legal move. A test before `do_move` that only skips moves that are certainly illegal (in
double check: not a king move; in single check: a non-king move that neither captures the checker nor lands
between it and the king) leaves the order and the scores of the legal moves untouched, so the search is the
same. Estimate: 1 to 2% (a `do_move` + `undo_move` pair costs about 3% of the time per 1.0 per node here, and
each of these also pays the prefetch stall).

### 7.5 Threat stream loop

The row accumulation (`src/nnue.cpp:675-702`) is 9% of the time for 6.5 features per evaluation, and the
threat stream as a whole causes 17% of all branch mispredictions, about 5.6 per node: eight short bit loops
(four channels, two colours), each ending in a branch that is hard to predict. Collecting the feature row
pointers first with a fixed two steps per mask (store always, advance only if a bit was there) and a rare loop
for the rest, then adding all rows in one loop, removes most of those exits and lets the rows be prefetched
while the board products run. The sums are integer, so the order does not matter; the 32-feature cap was hit
11 times in 1.79 million evaluations and needs the old order kept for that case. Estimate: 1 to 3%. Unproven.

### 7.6 Evaluation cache (E4) and lazy updates

The counts say 25 to 34% of evaluations repeat within reach of a 2^18-entry cache, and callgrind confirms the
work saved: 15,216,400,147 instructions against 16,626,376,327, 11.4% of the search. But the time barely moves:
bench 13 sequential 1.011, middlegames Hash 128 sequential 1.028, bench 13 paired 1.062 ± 0.067, middlegames
500k paired 1.004 ± 0.041, middlegames Hash 16 sequential 1.043. The lookup is one more random memory access
per evaluation into a 4 MB table on small pages, and it costs about what the skipped work saves. The log's row
of 2026-12-06 (`docs/IDEAS.md:131`) found the same idea 5 to 10% slower on the 265K with one-word entries and a
14% hit rate in a 2-second search. Treat it as not proven. If it is revisited: put the table on huge pages,
prefetch it in `do_move` (E4 does), and size it to L2. Lazy accumulator updates are only worth their complexity
if the cache works, because without it just 3.5 to 6.4% of updates are never read.

### 7.7 What did not work: fused rebuild (E3)

`rebuild_half` makes one pass over the cached half per changed piece (5.7 to 6.3 per rebuild) and then copies
it. E3 does up to four subtractions and four additions per pass and writes the caller's copy in the last pass.
Same nodes, 0.4% fewer instructions, and no speed: 0.977, 1.014, 0.989. The simulated 3 MB cache explains it:
rebuilds are 3.5% of the instructions but 36% of the cache misses. The cost is fetching about six 2 KB rows
of the 18.9 MB table, not the passes. Only fewer rebuilds (a king-bucket map with fewer buckets on the first
two ranks, which is a network decision) or cheaper row fetches (item 1) would help.

## 8. Speed that needs an SPRT (not exact)

These change the tree or the hash, so they are search changes with a speed motive.

| Change | Why it should be faster | Size (estimate) |
| --- | --- | --- |
| Staged move picker: TT move, then captures, then quiets, and no quiets at all once late-move or futility pruning would skip them | Generation, scoring and picking are 15.5% of the time plus 2% of SEE inside scoring, for 0.74 to 0.80 searched moves per node; 79 to 83% of cutoffs come on the first move; 2.4 moves per node are picked only to be skipped. Not exact: scores would be computed after the first move's subtree changed the history tables, and the tie order of the selection sort would change | 6 to 10% |
| Zobrist keys for the correction histories | 7.3 | 4% |
| Static eval in the TT entry and a TT probe in quiescence | Removes repeated evaluations without a second table; the log's 2026-10-23 attempt at a quiescence TT was stopped for an unrelated flaw | a few percent, plus whatever the cutoffs give |

## 9. Surprises

1. **The bench signature depends on the compiler and the link layout.** The LMR code calls `cont_entry` after
   `do_move` (`src/search.cpp:692`), when the from-square is empty, so it reads one row too far, and past the
   end of `mainContHist` for the last row. `notes/chesssi_search.md` (section 4.1) and `notes/chesssi_nnue.md`
   found the wrong read; what this note adds is its effect on reproducibility. Measured here: clang gives
   `bench 13` = 2,243,649 instead of 1,971,785; GCC with `-flto -fprofile-generate` gives 2,252,769 (and
   287,001 instead of 286,998 at depth 10); moving `mainContHist` to the heap gives 2,243,649. All of them give
   41553 at the default depth 7, so **the official signature cannot see it**. With the piece passed in, GCC,
   GCC LTO, clang and clang LTO all agree (41553; 1,934,158; `bench 15` 5,350,461). A sanitizer build with
   the network stops at once: `src/search.cpp:314:66: runtime error: index 815 out of bounds for type 'short
   int [768]'`. Until it is fixed, check exactness with `bench 13` or deeper and with the same compiler and
   flags, and do not move `mainContHist`.
2. **`main` does not compile with clang++ 18**: `std::abs` is not `constexpr` there, and `BehindKingBlocker`
   (`src/search.cpp:40-54`) calls it in a constant expression. The Makefile says OpenBench may pass `CXX`.
3. **`make debug` builds without the network** (the rule has no `$(NETFLAGS)`), so the sanitizer build runs
   PeSTO and never touches the NNUE code or, in effect, item 1.
4. **Every large array is 16 bytes off a page boundary** (7.1), so half of the vector loads and stores on the
   hottest data split a cache line.
5. **ChessSI is already as fast, in nodes per second, as any engine measured here**, and two to three times
   faster than the two strongest (section 5). The wall is not speed.
6. **Ten moves are scored for each one searched**, and `quiet_gives_check` runs 2.2 times per node (section 3).
7. **53 to 55% of main-search nodes leave by reverse futility pruning**, the TT is hit on 14 to 20% of probes, and
   only 6 to 8% of main-search nodes have a TT move.
8. **Helper threads are faster per node than the main thread** (4 threads search 4.36 times the nodes per
   second of one) because they have no continuation history.
9. **Start-up costs 0.43 s and 4.2 billion instructions** to find magic numbers that could be constants. It
   does not affect search speed; it does affect anything that starts the engine often.
10. **`bench` at depth 7 spends two thirds of its time clearing tables**, so its nps (about 600,000) is half
    the engine's real speed, and a per-search fixed cost of about 0.2 to 0.4 ms (`go depth 1` takes 0.39 ms
    here: halving 1.18 MB of continuation history, zeroing about 330 KB of a new `Searcher`, starting a
    thread) is 5 to 10% of a 5,000-node data-generation search.
11. **GCC's PGO training run is 40 times slower than the plain binary** (26,000 nps), probably because with
    `-pthread` GCC updates the profile counters atomically. `bench 13` takes 75 s to train on.
12. **The fused rebuild and the evaluation cache both cut instructions and gained little or nothing.** On this
    engine instruction counts do not predict time; memory does.

## Appendix A. E1 and E8: aligned tables and huge pages (exact; bench 41553, bench 13 1,971,785)

E1 is this diff without the `LineAlloc` parts (`src/position.h`, the two `CacheEntry` hunks). For MinGW replace
`std::aligned_alloc`/`std::free` with `_aligned_malloc`/`_aligned_free`.

```diff
--- src/hugealloc.h
+++ src/hugealloc.h
@@ -0,0 +1,51 @@
+#pragma once
+
+#include <cstddef>
+#include <cstdlib>
+#include <new>
+
+#ifdef __linux__
+#include <sys/mman.h>
+#endif
+
+// 64-byte (cache line) aligned blocks for the smaller tables: accumulators, refresh-cache entries.
+template <class T>
+struct LineAlloc {
+    using value_type = T;
+    LineAlloc() = default;
+    template <class U>
+    LineAlloc(const LineAlloc<U>&) {}
+    T* allocate(std::size_t n) {
+        void* p = std::aligned_alloc(64, (n * sizeof(T) + 63) & ~std::size_t(63));
+        if (!p)
+            throw std::bad_alloc();
+        return static_cast<T*>(p);
+    }
+    void deallocate(T* p, std::size_t) { std::free(p); }
+    template <class U>
+    bool operator==(const LineAlloc<U>&) const { return true; }
+};
+
+// Allocator for the large tables (transposition table, network weights): 2 MB-aligned blocks, and on Linux a
+// request for transparent huge pages, so a random access costs one TLB entry per 2 MB instead of per 4 KB.
+template <class T>
+struct HugeAlloc {
+    using value_type = T;
+    HugeAlloc() = default;
+    template <class U>
+    HugeAlloc(const HugeAlloc<U>&) {}
+    T* allocate(std::size_t n) {
+        constexpr std::size_t Page = std::size_t(2) << 20;
+        std::size_t bytes = (n * sizeof(T) + Page - 1) & ~(Page - 1);
+        void* p = std::aligned_alloc(Page, bytes);
+        if (!p)
+            throw std::bad_alloc();
+#ifdef __linux__
+        madvise(p, bytes, MADV_HUGEPAGE);
+#endif
+        return static_cast<T*>(p);
+    }
+    void deallocate(T* p, std::size_t) { std::free(p); }
+    template <class U>
+    bool operator==(const HugeAlloc<U>&) const { return true; }
+};
--- src/nnue.cpp
+++ src/nnue.cpp
@@ -10,6 +10,7 @@
 #include <iterator>
 #include <vector>
 
+#include "hugealloc.h"
 #include "position.h"
 
 #if defined(__AVX2__)
@@ -56,9 +57,9 @@
     int threatHidden = 0;             // 128 for CSNT (leaf-only decoupled threat stream)
     int threatVocab = 0;              // 3072 for CSNT
     uint8_t bucketMap[32] = {};       // mirrored king square (rank * 4 + file_0..3) -> bucket
-    std::vector<int16_t> ftWeights;   // [numBuckets * Inputs][hidden]
+    std::vector<int16_t, HugeAlloc<int16_t>> ftWeights;   // [numBuckets * Inputs][hidden]
     std::vector<int16_t> ftBias;      // [hidden]
-    std::vector<int16_t> threatWeights; // [threatVocab * threatHidden] (CSNT)
+    std::vector<int16_t, HugeAlloc<int16_t>> threatWeights; // [threatVocab * threatHidden] (CSNT)
     std::vector<int16_t> threatBias;    // [threatHidden] (CSNT)
     std::vector<int16_t> outWeights;  // [outBuckets * (pairwise ? hidden + threatHidden : 2 * hidden)] (non-MLP)
     std::vector<int32_t> outBias;     // [outBuckets] (non-MLP)
@@ -256,7 +257,7 @@
 // for it and the pieces it was built from. A rebuild diffs against that entry, usually a few pieces instead
 // of all 32. Integer sums come out the same in any order, so the result equals refresh_half's.
 struct CacheEntry {
-    std::vector<int16_t> half;
+    std::vector<int16_t, LineAlloc<int16_t>> half;
     Bitboard pieces[12] = {}; // by Piece
 };
 thread_local struct {
@@ -269,7 +270,7 @@
         for (int s = 0; s < 2; ++s)
             for (int f = 0; f < 2; ++f)
                 for (int b = 0; b < net.numBuckets; ++b)
-                    cache.entries[s][f][b] = {net.ftBias, {}};
+                    cache.entries[s][f][b] = {{net.ftBias.begin(), net.ftBias.end()}, {}};
         cache.generation = loadedGeneration;
     }
     const int h = net.hidden;
--- src/position.h
+++ src/position.h
@@ -4,6 +4,7 @@
 #include <vector>
 
 #include "bitboard.h"
+#include "hugealloc.h"
 #include "nnue.h"
 
 inline const std::string StartFEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
@@ -67,7 +68,7 @@
     // One NNUE accumulator per ply, 2 * accHidden values each, for network accGeneration (0: none).
     // The first accTop values are in use. The buffer only grows, so moves never resize it (a resize
     // would zero-fill each new accumulator before the update overwrites it).
-    std::vector<int16_t> accStack;
+    std::vector<int16_t, LineAlloc<int16_t>> accStack;
     size_t accTop = 0;
     int accGeneration = 0;
     int accHidden = 0;
--- src/tt.h
+++ src/tt.h
@@ -3,6 +3,7 @@
 #include <cstddef>
 #include <vector>
 
+#include "hugealloc.h"
 #include "types.h"
 
 enum Bound : uint8_t { BOUND_NONE, BOUND_UPPER, BOUND_LOWER, BOUND_EXACT };
@@ -40,7 +41,7 @@
 
 private:
     size_t index(uint64_t key) const { return size_t((__uint128_t(key) * table.size()) >> 64); }
-    std::vector<TTBucket> table;
+    std::vector<TTBucket, HugeAlloc<TTBucket>> table;
     uint8_t generation = 0;
 };
 
```

## Appendix B. E2: `quiet_gives_check` from per-node check squares (exact; same node counts)

```diff
--- src/search.cpp
+++ src/search.cpp
@@ -53,6 +53,33 @@
     return rays;
 }();
 
+// LineThrough[a][b]: every square of the rank, file or diagonal through a and b (empty if they share none).
+// Between[a][b]: the squares strictly between them on it.
+struct LineTables {
+    Bitboard through[64][64] = {}, between[64][64] = {};
+    constexpr LineTables() {
+        for (Square a = 0; a < 64; ++a)
+            for (int df = -1; df <= 1; ++df)
+                for (int dr = -1; dr <= 1; ++dr) {
+                    if (!df && !dr)
+                        continue;
+                    Bitboard line = square_bb(a);
+                    for (int f = file_of(a) + df, r = rank_of(a) + dr; unsigned(f) < 8 && unsigned(r) < 8; f += df, r += dr)
+                        line |= square_bb(make_square(f, r));
+                    for (int f = file_of(a) - df, r = rank_of(a) - dr; unsigned(f) < 8 && unsigned(r) < 8; f -= df, r -= dr)
+                        line |= square_bb(make_square(f, r));
+                    Bitboard seen = 0;
+                    for (int f = file_of(a) + df, r = rank_of(a) + dr; unsigned(f) < 8 && unsigned(r) < 8; f += df, r += dr) {
+                        Square b = make_square(f, r);
+                        through[a][b] = line;
+                        between[a][b] = seen;
+                        seen |= square_bb(b);
+                    }
+                }
+    }
+};
+constexpr LineTables Lines;
+
 constexpr int PieceValue[7] = {100, 320, 330, 500, 900, 0, 0};
 
 // Search constants. A normal build compiles them in. `make TUNE=1` turns each into a UCI spin option
@@ -247,26 +274,59 @@
         return pos.piece_on(to_sq(m)) == NO_PIECE && move_type(m) != EN_PASSANT && move_type(m) != PROMOTION;
     }
 
-    // Whether quiet move m gives check: directly from its new square, or by uncovering one of our
-    // sliders on the enemy king. Castling checks only through the rook's new square.
-    bool quiet_gives_check(Move m) const {
+    // What quiet_gives_check needs about a node, worked out once, at the first move that asks: the squares
+    // from which each piece type would attack the enemy king, and our pieces that stand alone between that
+    // king and one of our sliders (a move off that line uncovers a check).
+    struct CheckInfo {
+        bool ready = false;
+        Square ksq;
+        Bitboard checkSquares[6];
+        Bitboard uncoverers;
+    };
+
+    void init_check_info(CheckInfo& ci) const {
         Color us = pos.side_to_move();
-        Square ksq = pos.king_square(~us), from = from_sq(m), to = to_sq(m);
-        Bitboard occ = (pos.pieces() ^ square_bb(from)) | square_bb(to);
+        Square ksq = pos.king_square(~us);
+        Bitboard occ = pos.pieces();
+        Bitboard diag = bishop_attacks(ksq, occ), orth = rook_attacks(ksq, occ);
+        ci.ksq = ksq;
+        ci.checkSquares[PAWN] = PawnAttacks[~us][ksq];
+        ci.checkSquares[KNIGHT] = KnightAttacks[ksq];
+        ci.checkSquares[BISHOP] = diag;
+        ci.checkSquares[ROOK] = orth;
+        ci.checkSquares[QUEEN] = diag | orth;
+        ci.checkSquares[KING] = 0;
+        ci.uncoverers = 0;
+        Bitboard snipers = (bishop_attacks(ksq, 0) & (pos.pieces(us, BISHOP) | pos.pieces(us, QUEEN)))
+                         | (rook_attacks(ksq, 0) & (pos.pieces(us, ROOK) | pos.pieces(us, QUEEN)));
+        while (snipers) {
+            Bitboard blockers = Lines.between[ksq][pop_lsb(snipers)] & occ;
+            if (blockers && !(blockers & (blockers - 1)))
+                ci.uncoverers |= blockers & pos.pieces(us);
+        }
+        ci.ready = true;
+    }
+
+    // Whether quiet move m gives check: directly from its new square, or by uncovering one of our
+    // sliders on the enemy king. Castling checks only through the rook's new square. The enemy king is
+    // not in check before the move, so a slider reaches it from `to` exactly when the king's own ray
+    // reaches `to` on the board as it stands, and a slider is uncovered exactly when the mover was the
+    // only piece between it and the king and leaves that line.
+    bool quiet_gives_check(Move m, CheckInfo& ci) const {
+        Square from = from_sq(m), to = to_sq(m);
         if (move_type(m) == CASTLING) {
+            Square ksq = pos.king_square(~pos.side_to_move());
+            Bitboard occ = (pos.pieces() ^ square_bb(from)) | square_bb(to);
             bool kingside = to > from;
             Square rookFrom = kingside ? from + 3 : from - 4, rookTo = kingside ? from + 1 : from - 1;
             occ = (occ ^ square_bb(rookFrom)) | square_bb(rookTo);
             return rook_attacks(rookTo, occ) & square_bb(ksq);
         }
-        PieceType pt = type_of(pos.piece_on(from));
-        Bitboard direct = pt == PAWN ? PawnAttacks[us][to] : pt == KING ? 0 : attacks_bb(pt, to, occ);
-        if (direct & square_bb(ksq))
+        if (!ci.ready)
+            init_check_info(ci);
+        if (ci.checkSquares[type_of(pos.piece_on(from))] & square_bb(to))
             return true;
-        Bitboard sliders = ((bishop_attacks(ksq, occ) & (pos.pieces(us, BISHOP) | pos.pieces(us, QUEEN)))
-                            | (rook_attacks(ksq, occ) & (pos.pieces(us, ROOK) | pos.pieces(us, QUEEN))))
-                           & ~square_bb(from);
-        return sliders != 0;
+        return (ci.uncoverers & square_bb(from)) && !(Lines.through[ci.ksq][from] & square_bb(to));
     }
 
     // Assigns each move an ordering score, best first.
@@ -614,6 +674,7 @@
         int legalMoves = 0;
         Move quietsTried[256];
         int quietCount = 0;
+        CheckInfo checkInfo;
 
         for (int i = 0; i < list.size; ++i) {
             Move m = pick_move(list, scores, i);
@@ -626,13 +687,13 @@
             // kept us out of a mate score. Half as many when the eval is not improving.
             // Moves that give check are kept.
             if (!pvNode && !inCheck && quiet && depth <= LmpDepth && best > -VALUE_MATE_IN_MAX_PLY
-                && quietCount >= (LmpBase + depth * depth) / (improving ? 1 : 2) && !quiet_gives_check(m))
+                && quietCount >= (LmpBase + depth * depth) / (improving ? 1 : 2) && !quiet_gives_check(m, checkInfo))
                 continue;
 
             // Futility pruning: if even a generous margin over the static
             // eval cannot reach alpha, a quiet move will not either, unless it gives check.
             if (!pvNode && !inCheck && quiet && depth <= FutDepth && best > -VALUE_MATE_IN_MAX_PLY
-                && staticEval + FutMargin * depth <= alpha && !quiet_gives_check(m))
+                && staticEval + FutMargin * depth <= alpha && !quiet_gives_check(m, checkInfo))
                 continue;
 
             // SEE pruning: near the leaves, skip a move that loses more material in the exchange
```

## Appendix C. E4: evaluation cache (exact; not shown to be faster, see 7.6)

The table is `thread_local` only to keep the experiment short; a real version belongs in the searcher, on huge
pages, and must be cleared or tagged when a network is loaded (the generation field does that here).

```diff
--- src/nnue.cpp
+++ src/nnue.cpp
@@ -399,13 +399,48 @@
 #endif
 }
 
+namespace {
+
+// Evaluation cache, per thread: the network's output for a position, by its hash key. The output depends only
+// on the pieces and the side to move, both part of the key, so a hit returns exactly what the network would
+// compute. The search evaluates the same position again at every re-search and every deeper iteration.
+#ifndef EVAL_CACHE_BITS
+#define EVAL_CACHE_BITS 18
+#endif
+struct EvalCacheEntry {
+    uint64_t key;
+    int32_t value;
+    int32_t generation; // of the network that produced it; 0 = empty
+};
+thread_local EvalCacheEntry evalCache[size_t(1) << EVAL_CACHE_BITS];
+
+int evaluate_network(const Position& pos);
+
+} // namespace
+
+void NNUE::prefetch_eval(uint64_t key) {
+    __builtin_prefetch(&evalCache[key >> (64 - EVAL_CACHE_BITS)]);
+}
+
 int NNUE::evaluate(const Position& pos) {
+    const uint64_t key = pos.key();
+    EvalCacheEntry& e = evalCache[key >> (64 - EVAL_CACHE_BITS)];
+    if (e.key == key && e.generation == loadedGeneration)
+        return e.value;
+    const int value = evaluate_network(pos);
+    e = {key, value, loadedGeneration};
+    return value;
+}
+
+namespace {
+
+int evaluate_network(const Position& pos) {
     const int h = net.hidden;
     const int16_t* acc = pos.accumulator();
     std::vector<int16_t> fresh;
     if (!acc) {
         fresh.resize(2 * size_t(h));
-        refresh(pos, fresh.data());
+        NNUE::refresh(pos, fresh.data());
         acc = fresh.data();
     }
     const int16_t* halves[2] = {acc + (pos.side_to_move() == WHITE ? 0 : h), acc + (pos.side_to_move() == WHITE ? h : 0)};
@@ -901,3 +936,5 @@
     sum = sum / QA + net.outBias[0];
     return int(sum * Scale / (QA * QB));
 }
+
+} // namespace
--- src/nnue.h
+++ src/nnue.h
@@ -48,5 +48,7 @@
 
 // Centipawns from the side to move's point of view.
 int evaluate(const Position& pos);
+// Starts loading the evaluation-cache entry for a position's key.
+void prefetch_eval(uint64_t key);
 
 } // namespace NNUE
--- src/position.cpp
+++ src/position.cpp
@@ -323,6 +323,7 @@
     // The search probes this position's TT entry next; start loading it while the accumulator
     // update runs.
     TT.prefetch(st.key);
+    NNUE::prefetch_eval(st.key);
     // Legality first: about 23% of updates were for moves rejected here, most of them while in
     // check (docs/research/rejected-nnue-2026-10-25).
     bool legal = !attacked(king_square(us), them);
```

## Appendix D. Reproducing the measurements

- Profile build: `make ARCH=alderlake CXXFLAGS="-std=c++20 -O3 -march=alderlake -DNDEBUG -Wall -Wextra -g
  -fno-omit-frame-pointer"`. For callgrind use `-march=haswell` in both places.
- Sampling without `perf`: a preloaded library whose constructor starts a `CLOCK_MONOTONIC` timer
  (`timer_create` with `SIGEV_THREAD_ID`, 250 µs) and whose signal handler stores the interrupted `RIP`, the
  word at `RSP` (the caller, when the sample is in a frameless leaf such as `Position::attacked`) and the `RBP`
  chain; at exit it writes the samples and `/proc/self/maps`. `addr2line -e <binary> -f -i -C -a` on the
  addresses (return addresses minus one) gives each sample's chain of inlined functions, and the first function
  on the chain that belongs to a category decides the category. `bench` and the `mg` command search on the main
  thread, which is what the timer signals; a UCI `go` searches on another thread and would need the timer aimed
  there. On the 265K, `perf record -g` with `perf report --no-children` does the same job.
- callgrind: `valgrind --tool=callgrind --dump-instr=yes --compress-pos=no --compress-strings=no [--cache-sim=yes
  --branch-sim=yes --D1=49152,12,64 --LL=3145728,12,64] ./chesssi bench 13`; the per-instruction costs were
  classified with the same `addr2line` chains.
- Middlegame set (`mg <nodes> <hash MB>`): ten positions from Stockfish's `benchmark.cpp`, lines 39 and 42 to
  49 and 68 of its default list, each after `Search::clear()`, with `limits.nodes` set, run from `main`.
- Timing: every binary once per round on one pinned core in rotating order, the bench's own `Time:` line, the
  median over the rounds; or two binaries at once on two cores, then swapped.
- Counters: plain `uint64_t` globals incremented at the sites named in section 3, printed after the bench.
  "Never read" marks each accumulator slot when `NNUE::evaluate` uses it and carries the mark to the parent
  slot in `undo_move`; an update whose slot is popped unmarked was never needed.
