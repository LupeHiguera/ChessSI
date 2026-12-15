# Audit: defects in the engine as it plays (2026-12-14)

Study commit `cc5b7ba`. All work was done in a copy
(`/tmp/claude-0/-home-user-ChessSI/5a391c4c-6f31-51d1-9398-4410992b43ba/scratchpad/work/audit`); nothing in
the repository was changed except this file. Machine: a 4-core cloud Xeon shared with another agent's
matches (load average 3.6 to 4.5 throughout), so every time measurement here is noisy; builds used
`-march=alderlake`.

Defects already listed in the four maps (the LMR read after `do_move`, quiescence standing pat in check, the
hard node limit, lopsided self-play, untrained king threat rows, validation on old data, unaligned tables,
helpers without continuation history) are not repeated. The known LMR fix was applied in the copy first
(the two continuation entries are read before `do_move`), so it could not hide anything else.

"Measured" means a command was run and its output is quoted. "Estimate" means a judgement.

## 0. Summary

| # | Finding | Kind | Reproduced | Fix changes bench? | Effect (estimate) |
| --- | --- | --- | --- | --- | --- |
| 1 | One earlier occurrence of a position **in the game history** is scored as a draw, so the engine can walk into a lost position (here: mate in 1) expecting a draw. Against Obsidian it played such a move in 76 of 3,461 searches (2.2%) | bug | yes | no (41553; bench 13 the same) | 1 to 4 Elo against other engines (estimate); close to nothing in self-play, so test as a repair with `[-5, 0]` and look for it in the gauntlet |
| 2 | With little time and an increment, or near a `movestogo` control, one move may use the whole clock less 50 ms; there is no `Move Overhead` option. At 40 moves in 3 s every game reached moves 38 to 40 with 47 to 100 ms left | time-loss risk, and strength loss at `movestogo` controls | yes | no | no forfeit in 318 games here; a forfeit under an interface with more than about 40 ms of lag; 1 ms searches on the last moves before a control |
| 3 | `go` with `wtime 0`, with no limits at all, or with `mate N` searches until `stop` | bug | yes | no | a hang instead of a move in rare GUI states |
| 4 | An illegal position (side not to move in check) crashes the engine | bug | yes | no | robustness only |
| 5 | `setoption name Hash value abc` (or `Threads`) terminates the engine | bug | yes | no | robustness only |
| 6 | The transposition table is read through a pointer while helper threads write it (ThreadSanitizer: 1,084 reports, all on the table) | undefined behaviour, `Threads` > 1 only | yes | no | rare wrong cutoffs with several threads; none with one |
| 7 | `go movetime N` searches N - 50 ms, and 1 ms when N <= 51 | time use | yes | no | half the time lost at `movetime 100`; none on CCRL's clock |
| 8 | A forced mate or a single legal move is searched to the hard limit (7.2 s of a 60 s clock on a mate in 1) | time use | yes | no | about nothing in won games; a little clock in others |

Nothing else was found. The sanitizer builds, Valgrind, and the differential checks in section 2 are clean.

## 1. Findings

### 1.1 A single earlier occurrence in the game history is scored as a draw (bug)

`Position::is_draw` (`src/position.cpp:387-397`) returns true for any earlier position with the same key since
the last irreversible move, and `search` calls it at every node below the root (`src/search.cpp:527`). Inside
the search tree that is the usual rule. For a position that occurred **once before the root**, it is wrong:
the opponent is free to play something else the second time.

Reproduction (measured, baseline binary):

```
position fen 6k1/5ppp/8/n7/8/8/5PPP/1R4K1 w - - 0 1 moves g1h1 g8h8 h1g1
go movetime 1000
info depth 23 score cp 0 nodes 937 nps 156166 time 5 pv h8g8
bestmove h8g8
```

After `h8g8` White mates with `b1b8`. The position after `h8g8` occurred once (it is the FEN itself), so the
search scores it 0 at ply 1 and prefers it to the real defence. Without the history the same position gives
`score cp -288 ... bestmove g7g6`, and Obsidian with the history plays `g7g6` (`cp -399`).

Fix (measured: bench 41553, bench 13 1,934,158, both equal to the LMR-fixed build; the position above then
gives `bestmove g7g6`, `cp -263`): count a repetition at once only when the earlier occurrence is inside the
tree, otherwise ask for a second earlier occurrence. This is Stockfish's rule and Obsidian's
(`src/search.cpp:464-480`, `isRepetition`).

```diff
-bool Position::is_draw() const {
+bool Position::is_draw(int ply) const {
 ...
-    for (int i = 4; i <= lookback; i += 2)
-        if (states[states.size() - 1 - i].key == st.key)
-            return true;
+    int earlier = 0;
+    for (int i = 4; i <= lookback; i += 2)
+        if (states[states.size() - 1 - i].key == st.key && (i < ply || ++earlier == 2))
+            return true;
```

and `pos.is_draw(ply)` at `src/search.cpp:527`. `src/datagen.cpp:60` calls `is_draw()` with no ply, so with
this change self-play games end at a real threefold repetition, not at the first repetition; that changes
the data and should be said in the commit.

How often (measured): a build that plays exactly as the baseline but logs each search (`HISTREP_LOG`, bench
41553) played 40 games against Obsidian at 2+0.02. In 146 of 3,461 searches (4.2%) at least one root move
was scored 0 only because of one earlier occurrence in the game, and in 76 (2.2%) that move was the one
played, always with score 0. Of the first 66 such moves followed in the log, the next search scored a pawn
or more below zero in 38, stayed at 0 in 21, and was slightly negative in 7. Most of the 38 are lost endings
(`1K6/8/8/8/4k3/6p1/7p/8 w`: score before -10,800, "now 0", next -9,804), where nothing is lost; some are
not (`Q4bk1/2pr1q2/1p1nb2p/pP2B1pP/P4P2/4P3/5PB1/2R3K1 w - - 4 39`: -684 raw before, 0 when played, -789
after).

Side effects of the false 0 (by reading the code): the reported score jumps up, which shortens the search
by up to half (`src/search.cpp:946`), and a 0 can be stored in the table for the position before it.

Effect (estimate): 1 to 4 Elo against other engines. In self-play both sides treat one repetition as a draw,
so the side that is ahead never offers the chance and an SPRT will read close to zero; test it as a defect
repair with `[-5, 0]`. Kind: Known (Stockfish, Obsidian).

### 1.2 One move may use the whole clock less 50 ms (time-loss risk)

`set_time_limits` (`src/search.cpp:218-231`): `available = time - 50`, `soft = min(available, available /
movestogo + 3/4 inc)`, `hard = min(available, 3 * soft)`. When `soft` reaches `available`, so does `hard`. The
stability scale (2.5 when the best move has just changed) then lets the search run to it. There is no UCI
option for the 50 ms.

Measured: 24 opening positions each, time from sending `go` to reading `bestmove`, baseline binary:

| Clock sent | Used, median | Used, max | Least left | Searches leaving <= 60 ms |
| --- | --- | --- | --- | --- |
| 1,000 ms, `movestogo 1` | 956 ms | (first search includes start-up) | about 44 ms | 13 of 24 |
| 1,000 ms, `movestogo 2` | 489 ms | 957 ms | 43 ms | 2 of 24 |
| 1,000 ms, `movestogo 3` | 304 ms | 672 ms | 328 ms | 0 |
| 1,000 ms, `movestogo 5` | 217 ms | 378 ms | 622 ms | 0 |
| 1,050 ms + 1,000 ms a move | 798 ms | 1,014 ms | 36 ms | 6 of 24 |
| 3,000 ms + 1,000 ms a move | 911 ms | 2,123 ms | 877 ms | 0 |
| 10,000 ms + 1,000 ms a move | 1,235 ms | 2,509 ms | 7,491 ms | 0 |
| 1,000 ms, no increment | 58 ms | 121 ms | 879 ms | 0 |

Consequences:

- At 2'+1", once the clock is near one second the engine spends all of it on one move in a quarter of
  positions and is left with 36 to 60 ms. Any interface lag above that is a loss on time. With the base
  time at `clock / 25 + 750 ms` and a median use of about 1.08 times that (rows 6 and 7), the clock settles
  near 4 to 5 seconds, and single moves use up to 2.1 to 2.5 seconds, so a run of unstable positions gets
  there. (Estimate from the table; see 4 for what the games showed.)
- At `movestogo 2` it can leave 43 ms for the last move before the time control, which is then played on a
  1 ms search.

Measured in games (section 4): at 5 s + 1 s a move against Obsidian, ChessSI ended 15, 19 and 24 moves with
under 100 ms on the clock (before the increment) in 3 of 8 games, lowest 40 to 44 ms. Obsidian did the same
in three other games (lowest 45 to 49 ms), so the policy itself is not unusual; what ChessSI lacks is the
option to raise the margin. At 40 moves in 3 seconds, ChessSI against itself, all 16 games reached moves 38
to 40 with 47 to 123 ms left (for example 109, 98, 56 and 84 ms after moves 38 and 39 of the two sides), and
40 of 2,685 moves ended with under 60 ms: the last moves before every control are 1 ms searches.

Minimal fix (no bench change; needs an SPRT because it changes time use): cap `hard` at a fraction of the
clock when more moves are still to be made on it, for example `hard = min(hard, available * 6 / 10)` unless
`movestogo == 1`, and add `option name Move Overhead type spin default 50 min 0 max 5000`.
`docs/IDEAS.md:239` already lists "hard time limit capped below the remaining clock" as an idea.

### 1.3 `go` without a usable clock never stops (bug)

`set_time_limits` sets a limit only when `movetime` or `time[us]` is non-zero. Measured (4 s wait, then
`stop`):

```
'go wtime 0 btime 0'                   -> no bestmove after 4000 ms (depth 22); stop gave 'bestmove e2e4'
'go wtime 0 btime 0 winc 100 binc 100' -> no bestmove after 4000 ms
'go wtime 0 btime 5000' (White to move) -> no bestmove after 4000 ms
'go mate 2'                            -> no bestmove after 4000 ms
'go'                                   -> no bestmove after 4000 ms
'go wtime -20 btime -20'               -> bestmove after 2 ms
```

Fix: treat a `go` that carries `wtime`/`btime` as timed even when the value is 0 (parse into a "clock given"
flag and use `max(1, ...)` as now). No bench change. Effect: a hang where a 1 ms move was possible; rare.

### 1.4 An illegal position crashes the engine (bug)

```
position fen 8/8/8/8/8/5k2/8/5K1Q w - - 0 1     (Black is in check, White to move)
go movetime 2500
-> exit code 139 (SIGSEGV), no output
```

Sanitizer build: `src/nnue.cpp:289:27: runtime error: load of null pointer`, `SEGV ... in rebuild_half`,
called from `apply_both<true, 1, 2>`: the queen takes the king, `king_square` returns 64, and the king bucket
is read out of range. Fix: `Position::set` returns false when the side not to move is in check
(`attacked(king_square(~stm), stm)`). No bench change.

### 1.5 A non-numeric option value terminates the engine (bug)

```
setoption name Hash value abc
terminate called after throwing an instance of 'std::invalid_argument'   what():  stoi     (exit -6)
```

`src/uci.cpp:130`, `:137` (and `:140` in a TUNE build). Fix: catch the exception or parse with
`std::from_chars`. No bench change.

### 1.6 The transposition table is read while other threads write it (undefined behaviour, `Threads` > 1)

ThreadSanitizer build, `Threads 4`, three searches: 1,084 reports, every one on the table's heap block
(`TranspositionTable::store` at `src/tt.cpp:46` against `probe` at `:17`, `store` at `:26`/`:33`/`:45`, and the
field reads at `src/search.cpp:536-539`). No report anywhere else: no race on the history tables, the node
counters, the stop flags or the output.

`probe` returns a pointer into the table and `search` reads `move`, `score`, `depth` and `bound` from it one
by one after the key matched, so a helper's store in between gives fields of a different position. The move
is only ever compared with generated moves, so it cannot be played illegally; the score can produce a wrong
cutoff. Fix: return the 16-byte entry by value and compare the key on the copy (or store `key ^ data`). No
bench change at one thread. Effect: none on a single-CPU list.

### 1.7 `go movetime` loses 50 ms, and everything at or below 51 ms

`src/search.cpp:222`: `soft = hard = max(1, movetime - 50)`. Measured: `movetime 100` answers after 51 ms,
`movetime 60` after 10 ms, `movetime 49`, `10` and `1` after 2 to 4 ms (depth 4 to 6). Safe, but a tester that
runs fixed time a move gets half an engine at 100 ms. Fix: subtract a smaller overhead for `movetime` (most
engines use 5 to 10 ms there), or use the `Move Overhead` option of 1.2.

### 1.8 Forced positions are searched to the limit

Measured, `go wtime 60000 btime 60000`:

```
7k/8/5QK1/8/8/8/8/8 b  (one legal move, mated next move)  bestmove h8g8 after 7195 ms, last line depth 24 at 1472 ms
7k/5Q2/6K1/8/8/8/8/8 w (mate in 1)                        bestmove f7g7 after 7195 ms
6k1/8/6K1/8/8/8/8/R7 w (mate in 1)                        bestmove a1a8 after 2408 ms
```

7,195 ms is the hard limit (3 x 2,400 ms): the iteration after the soft limit never finishes and is thrown
away. Fix: stop when the root has one legal move, and when a mate score has held for a few iterations. No
bench change. Effect (estimate): close to zero Elo; it is clock handed back in games that go on.

### 1.9 Smaller things, each reproduced

| Item | Evidence |
| --- | --- |
| A mate delivered on the hundredth half-move is scored as a draw (already in `chesssi_search.md` 4.16) | `7k/5Q2/6K1/8/8/8/8/8 w - - 99 120`, `go depth 13`: `score cp 0 pv g6f6`, `bestmove g6f6` with `f7g7` mate on the board; `6k1/8/5K2/8/8/8/8/4Q3 w - - 97 100`: `cp 0` with a mate in 2 that ends on half-move 100 |
| `ucinewgame` clears the table on one thread | Hash 128: `setoption` 131 ms, `ucinewgame` 40 ms. Hash 1024: 973 ms and 386 ms. `ucinewgame` then `go wtime 1000` with no `isready` between: bestmove after 378 ms. Harmless when the GUI waits for `readyok`, as fastchess and cutechess do |
| `position` and `go` sent during a search wait for it to end without stopping it | `src/uci.cpp:208-213` call `wait_for_search()` only; `isready` during a search answers in 4 ms and `stop` in 2 to 8 ms, both correct |
| SEE does not see checks | 1,911 of 1,593,634 `see_ge` results differ from a legal-move exchange evaluator; in every one the line contains a check (mostly a discovered check by the first capture) or a promotion. None otherwise (section 2) |

## 2. Checked and found correct

| Check | How | Result |
| --- | --- | --- |
| AddressSanitizer + UBSan, network compiled in, LMR fix applied | `bench 7` to `bench 12` (41553; 71,650; 160,698; 294,373; 620,422; 1,039,096 nodes) and `go depth 13` on 21 positions (middlegames, endgames, promotions, en passant, stalemate, mate, fifty-move edge) plus a search after `ucinewgame` | no report |
| Same node counts in the `-O1` sanitizer build and the `-O3` build | `bench 8` to `12` | identical, so no layout dependence is left at these depths once the LMR read is fixed |
| Valgrind memcheck (`-march=x86-64-v3`), `Threads 2` | two searches to depth 6 and 5 | no uninitialised read, no invalid access |
| ThreadSanitizer, `Threads 4` | three searches including `stop` and `isready` during a search | races on the transposition table only (1.6) |
| Incremental accumulator against a full rebuild; Finny cache against a rebuild from scratch | `-DCHECK_ACC` build, random games from 10 start positions biased toward king moves: 200,113 moves played, every `do_move` in them checked | 6,132,527 updates and 699,210 cache rebuilds equal to `refresh_half` (91,909 king moves, 120 castlings, 2,754 promotions, 29 en passant in the played lines) |
| `do_move`/`undo_move` restore FEN, key and accumulator | every pseudo-legal move at sampled positions | 346,920 of 346,920 equal (and 261,529 in a second run) |
| Incremental key against a key computed from the FEN; accumulator against a fresh `set` | sampled positions | 12,615 of 12,615 equal |
| Engine evaluation against the numpy reference in `nnue/check_inference.py` (run without torch through a stub for `train`) | 6,000 positions from those games | 6,000 of 6,000 equal; 3 of them hit the 32-feature cap of the threat stream |
| Threat stream against the trainer's definition | `nnue/csnt.py:273-390` (`decode_threats_kernel`) read against `src/nnue.cpp:611-664`: same masks, same order, same cap of 32, same orientation; and the numpy check above | equal |
| `see_ge` against an exchange evaluator that plays legal captures on the square | 1,593,634 calls at 7 thresholds | no difference in lines without a check or promotion |
| `quiet_gives_check` against `do_move` + `in_check` | 205,764 quiet moves | 0 differences |
| `has_legal_move` (the stalemate guard of reverse futility) against generating all moves | 8,939 positions not in check | 0 differences |
| Mate scores | four mates in 2 to 5: found at depth 2, 3, 8 and 5 with the right distance, held to depth 25 to 43, never replaced by a centipawn score or a longer mate; KQK: mate 7 held; `1q1k4/2Rr4/8/2Q3K1/8/8/8/8 w` (zugzwang, null move): `g5h6` found | correct |
| Code review of the search with a trace for each | `score_to_tt`/`score_from_tt`; no table read or write in a singular search and no result stored from one; `legalMoves == 0` cannot follow a pruned move, since every pruning needs `best > -VALUE_MATE_IN_MAX_PLY`; LMR depth is at least 1; check extensions are bounded by `ply >= MAX_PLY - 1`; aspiration bounds stay inside +/-`VALUE_INF`; an aborted iteration returns before any store and keeps the previous best move; history is updated after `undo_move` with the right side and piece; `pick_move` reads at most 8 scores past the list and they are padded | correct |
| UCI | `isready` and `stop` during a search, `stop` straight after `go`, `go nodes 1`, `go depth 1`, negative clock, Hash 128 and 1024, Threads 4, stalemate and checkmate at the root (`bestmove 0000`) | correct, apart from 1.3, 1.5 and 1.7 |

## 3. Suspected, not confirmed

| Suspicion | What was tried |
| --- | --- |
| With 51 ms or less on the clock the hard limit is 1 ms; if depth 1 needs more than 1,023 nodes the search is aborted and `first_legal_move()` is played (`src/search.cpp:962-963`) | 1 of 1,000 random-game positions needs more than 1,023 nodes at depth 1 (1,159); 30 searches each with `wtime 30` on the three heaviest never fell back. A cheap guard: use `pv[0][0]` of the aborted depth-1 search when it exists |
| A wrong cutoff from a torn table entry with several threads | follows from 1.6; no wrong move was observed |
| En passant is hashed whenever an enemy pawn stands beside the pushed pawn, even when the capture is illegal, so a few true repetitions are missed | by reading `src/position.cpp:302-307`; no test position was built |
| `TTEntry::generation` is 8 bits and `worth()` treats an entry from 256 searches ago as current | by reading `src/tt.cpp:33`; a game rarely has 256 searches a side, and the entry is only kept longer |
| Stack depth on Windows | `-fstack-usage`: `Search::think` 381,888 bytes (the `Searcher` is a local), `search` 2,400 bytes a frame (6,720 in one clone), `NNUE::evaluate` 6,784. At 127 plies with a singular search at every ply that is about 1 MB, inside MinGW's 2 MB default and Linux's 8 MB, over a 1 MB default. Not tested on Windows |

## 4. Stress games

fastchess, UHO book, one game at a time, pinned to one core (three for the four-thread matches) of a machine
that another agent kept busy. `main` is the baseline binary, `fix` the same with the LMR read fixed.

| Match | Games | Time forfeits by ChessSI | Illegal moves, crashes, stalls | Result for the first engine |
| --- | --- | --- | --- | --- |
| `fix` against `main`, 1+0.01 | 100 | 0 | 0 | 31 wins, 32 losses, 37 draws |
| `main` against Obsidian, 2+0.02 | 80 | 0 | 0 | 6, 36, 38 |
| `main` against Berserk, 40 moves in 5 s | 34 (stopped early) | 0 | 0 | 2, 11, 7 after 20 |
| `main` against `fix`, 40 moves in 3 s | 16 (stopped early) | 0 | 0 | not recorded |
| `main` against `fix`, both `Threads 4`, 1+0.01 | 24 | 0 | 0 | 4, 8, 12 |
| `main` `Threads 4` Hash 128 against Obsidian, 2+0.02 | 16 | 0 | 0 | 1, 8, 7 |
| `main` against Obsidian, 5+1, clock logged | 8 | 0 | 0 | 0, 6, 2 |
| logging build against Obsidian, 2+0.02 | 40 | 0 (Obsidian lost 2 on time) | 0 | 2, 14, 24 |

318 games, no forfeit, illegal move, crash, hang or `bestmove 0000` by ChessSI. The two forfeits by Obsidian
came while two matches shared a core. The scores are not measurements of strength (short, few, loaded
machine).

Also clean under the sanitizers: a game history of 1,120 plies (`position startpos moves` with 280
repetitions of `g1f3 g8f6 f3g1 f6g8`) followed by a search, which makes the accumulator stack and the state
list grow past their first sizes (256 frames, 1,024 states).

## 5. Reproduction

Everything is under
`/tmp/claude-0/-home-user-ChessSI/5a391c4c-6f31-51d1-9398-4410992b43ba/scratchpad/work/audit` (scratch, not
kept across a reboot):

| File | What it is |
| --- | --- |
| `chesssi-fix`, `chesssi-asan`, `chesssi-tsan`, `chesssi-vg` | LMR-fixed builds: release, ASan + UBSan, TSan, and `-march=x86-64-v3` for Valgrind; all with net41 compiled in |
| `t/audit.cpp` | the differential harness (accumulators with `-DCHECK_ACC`, undo, keys, `see_ge`, `quiet_gives_check`, `has_legal_move`; needs the `Audit` hooks appended to `src/search.cpp` in the copy) |
| `t/evalref.py` | runs `nnue/check_inference.py`'s reference without torch on `t/evals.txt` |
| `t/uci.py` | the UCI edge cases of 1.2, 1.3, 1.5 and 1.7 |
| `rep/`, `chesssi-rep` | the repetition fix of 1.1 |
| `cnt/`, `chesssi-cnt` | the logging build of 1.1 |
| `stress/*.pgn`, `stress/*.log`, `stress/histrep.txt` | the matches of section 4 |
| `logs/` | sanitizer output |

Sanitizer build line: `g++ -std=c++20 -O1 -g -fsanitize=address,undefined -march=alderlake
-DEVALFILE='"<abs path>/nets/net41-csnt-k12-h1024-ht128-ep24-cur.nnue"' src/*.cpp -o chesssi-asan -pthread`.
