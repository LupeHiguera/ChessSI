# ChessSI search: an exact map of `main` (cc5b7ba, read 2026-12-08)

Scope: `src/search.cpp` (968 lines), `src/search.h`, `src/tt.*`, `src/movegen.*`, `src/position.*`,
`src/uci.cpp`, `src/eval.cpp`, and the entry of `NNUE::evaluate` in `src/nnue.cpp`. Every line was read.
This file maps what is there; it proposes nothing.

How to read it:

- **Measured** means a file:line, a commit hash, or the output of a command given in section 5.
  **Estimate** is marked as such.
- Line numbers are for commit `cc5b7ba`. `search.cpp:540` means `src/search.cpp` line 540.
- **Units.** Every eval margin is in the network's raw units. 337 raw = 100 "normalized" centipawns
  (`types.h:50`, the score at which the side ahead wins half its games). UCI output divides by 3.37
  (`search.cpp:794`). So `RfpMargin 77` is about 23 cp, `FutMargin 127` about 38 cp, `AspDelta 22` about 6.5 cp.
- **A second scale lives beside it.** SEE and MVV use classical piece values 100/320/330/500/900
  (`search.cpp:56`, `search.cpp:382`). The network's own material scale is about three times larger
  (measured, section 4.5: removing a knight moves the raw eval by about 1,100, a bishop 950-1,210, a rook
  1,230-1,490, a queen 2,690-3,000, a pawn 100-360).
  Today no formula mixes the two scales, but anything ported from another engine that adds a piece
  value to an eval (quiescence futility, delta pruning, ProbCut's SEE threshold) would.

## 1. Inventory

### 1.1 Order of operations

`think()` (`search.cpp:879-968`) -> `search_root()` (`:758-777`) -> `search()` (`:511-753`) -> `qsearch()` (`:468-509`).

Inside `search(alpha, beta, depth, ply)` the steps run in this order:

| # | Step | Lines |
| --- | --- | --- |
| 1 | `pvLength[ply] = 0`; in check: `++depth` (check extension) | 512-515 |
| 2 | `depth <= 0`: return `qsearch` (before any draw test) | 516-517 |
| 3 | `++nodes`, `check_limits()`, return 0 if stopped | 519-522 |
| 4 | `pvNode = beta - alpha > 1`; non-root: draw -> 0; `ply >= 127` -> raw `evaluate` | 524-531 |
| 5 | TT probe (skipped when a move is excluded) and cutoff | 534-545 |
| 6 | static eval with correction history; `evalStack[ply]`; `improving` | 547-557 |
| 7 | `eval` = TT score when its bound allows | 562-566 |
| 8 | Reverse futility pruning | 571-578 |
| 9 | Null-move pruning | 584-597 |
| 10 | Internal iterative reduction | 603-604 |
| 11 | Generate all pseudo-legal moves, score all | 606-609 |
| 12 | Move loop: LMP, futility, SEE pruning, singular test, `do_move`, PVS + LMR | 618-736 |
| 13 | No legal move: mate / stalemate / `alpha` in a singular search | 738-739 |
| 14 | Correction-history update, TT store (both skipped with a move excluded) | 741-751 |

There is no `cutNode` parameter, no search-stack struct (parallel arrays `moveStack`, `pieceStack`,
`evalStack`, `excluded`, `doubleExt`, `killers` at `:196-210`), and the root runs through the same
function with `ply == 0` (no root move list).

### 1.2 Iterative deepening and aspiration windows

| Feature | Exact behaviour | Where |
| --- | --- | --- |
| Iterative deepening | depth 1 to `min(limits.depth, 127)`; no skipping | `search.cpp:891`, `:917` |
| Aspiration start | from depth 4; below that a full window | `:761` |
| Initial window | `prevScore +/- AspDelta` (22 raw, 6.5 cp) | `:759-763` |
| Fail low | `alpha = score - delta` (the fail-soft score, not the old alpha); beta unchanged | `:769-770` |
| Fail high | `beta = score + delta`; alpha unchanged; same depth again | `:771-772` |
| Growth | `delta *= 2` after every failure; never jumps to a full window, the clamp at +/-VALUE_INF is the only cap | `:775` |
| Result used | only a completed iteration updates `result.best` and `result.score`; a stopped iteration is discarded entirely, even if its first root moves finished | `:920-926` |
| Root move ordering | none of its own: TT move, then the ordinary ordering | `:609` |
| Info line | `depth score nodes nps time pv`, once per completed iteration; no seldepth, hashfull, bound flags, currmove | `:928-937` |

### 1.3 Transposition table

| Feature | Exact behaviour | Where |
| --- | --- | --- |
| Entry | 16 bytes: `uint64 key` (the full key), `Move move` (16 bits), `int16 score`, `int8 depth`, `uint8 bound`, `uint8 generation`, 1 byte padding | `tt.h:10-18` |
| Not stored | static eval, a ttPv flag | `tt.h:10-17` |
| Bucket | 4 entries, 64 bytes, `alignas(64)` | `tt.h:22-24` |
| Size | `MB * 2^20 / 64` buckets; default Hash 16 = 262,144 buckets = 1,048,576 entries; SPRTs run at Hash 16 (`scripts/sprt.sh`), the CCRL gauntlet at 128 | `tt.cpp:8`, `uci.cpp:22` |
| Index | high 64 bits of `key * buckets` | `tt.h:42` |
| Probe | first entry with the same 64-bit key and `bound != NONE` | `tt.cpp:15-20` |
| Store, same key | always overwritten, whatever the depths and bounds; the old move is kept if the new one is `MOVE_NONE` | `tt.cpp:25-29`, `:44-46` |
| Store, other key | victim = least `worth`: empty (-1000) < earlier search (`depth`) < this search (`256 + depth`). If the victim is from this search and deeper than the new result, **the new result is dropped** | `tt.cpp:32-41` |
| Aging | `generation` (uint8) incremented once per `think()`; only "equal or not" is tested | `tt.h:33`, `search.cpp:880` |
| Mate scores | stored relative to the node (`score_to_tt` / `score_from_tt`) | `tt.h:50-55` |
| Prefetch | in every `do_move` (before the legality test) and `do_null_move`, also for moves made in quiescence, where nothing is probed | `position.cpp:325`, `:379` |
| Allocation | `std::vector::assign`: no large pages, no `madvise`, single-threaded zeroing | `tt.cpp:7-13` |
| Cleared | `ucinewgame` and each bench position | `uci.cpp:204`, `:60` |
| SMP safety | none: entries are written non-atomically, with no checksum | `tt.cpp:46` |
| Cutoff condition | `tte && !pvNode && ttDepth >= depth` and (EXACT, or LOWER with `ttScore >= beta`, or UPPER with `ttScore <= alpha`); returns `ttScore` | `search.cpp:540-545` |
| Cutoff guards absent | no fifty-move guard, no history update on a TT cutoff, no cutoff at PV nodes at all | `:540` |
| With a move excluded | no probe and no store | `:535`, `:744` |
| Store at node end | `TT.store(key, bestMove, score_to_tt(best), depth, bound)`; `depth` is after the check extension and IIR; `bestMove` is `MOVE_NONE` on a fail low | `:741-750` |
| In quiescence | no probe, no store | `:468-509` |

### 1.4 Move generation, ordering and the picker

| Feature | Exact behaviour | Where |
| --- | --- | --- |
| Generation | all pseudo-legal moves at once (`ALL_MOVES`), or captures + en passant + queen promotions (`NOISY_MOVES`); not staged; the TT move is not tried before generating | `movegen.cpp:86-104`, `search.cpp:607`, `:481` |
| Legality | tested by `do_move` itself (make the move, then `attacked(king)`); no pinned or checkers bitboards are kept | `position.cpp:328` |
| `in_check()` | recomputed from scratch on each call: at node entry (`:513`), after each LMR candidate move (`:684`), and in castling generation | `position.h:43` |
| Scoring | every move scored up front in `score_moves` | `search.cpp:273-303` |
| TT move | 1,000,000 | `:276-277` |
| En passant | 101,000 (as pawn takes pawn; never SEE-tested) | `:278-279` |
| Captures | `PieceValue[victim] * 10 - type(attacker)` + 100,000 if `see_ge(m, 0)`, else -100,000 (after all quiets). In quiescence (`ply = -1`) no SEE at scoring time | `:280-286` |
| Capture history | none | |
| Queen promotion (push) | 90,000 | `:287-288` |
| Killers | 80,000 and 70,000; two per ply, set on a quiet beta cutoff, never cleared for the child ply, reset every `go` | `:289-292`, `:718-721`, `:196` |
| Quiet moves | `history[stm][from][to] + contHist(1 ply back) + contHist(2 plies back)`, range +/-49,152 | `:293-297` |
| Under-promotions (push) | fall into the quiet branch: the butterfly entry of the same from-to squares (written only by other pieces making that move) plus continuation entries for "pawn to the last rank", which are never written because `is_quiet` is false for promotions. In practice about 0 | `:293`, `:246-248` |
| Counter move | none | |
| Picker | selection sort, one scan of the remaining scores per pick; with AVX2 a vector max then first-equal search (8 `INT_MIN` pad entries past the list) | `:441-466`, `:301-306` |
| SEE | swap algorithm on classical values 100/320/330/500/900/20000; non-NORMAL moves (castling, en passant, every promotion) return `0 >= threshold`; pin-aware: an absolutely pinned piece may not recapture unless along the pin line | `:381-436`, `:364-376` |

### 1.5 History tables

| Table | Index and size | Lifetime | Update | Read |
| --- | --- | --- | --- | --- |
| Butterfly history | `int16 history[2][64][64]` = 16 KB, `[side][from][to]`, quiets only | member of `Searcher`, so **zeroed at every `go`** (`:197`, `:884`) | on a quiet beta cutoff: `+bonus` for the cutoff move, `-bonus` for every quiet searched before it (`:725-728`) | ordering (`:294`), LMR (`:690`) |
| Continuation history | `int16 mainContHist[768][768]` = 1.18 MB; one table for both distances, `[prev piece * 64 + prev to][piece * 64 + to]` | main thread: kept for the game, **halved at every `go`** (`:881-883`), zeroed on `ucinewgame` (`:869`); helper threads: none (`contHist == nullptr`) | same bonus and malus as above, for 1 and 2 plies back (`:330-335`); skipped at `ply < back` and when the move that many plies back was a null move (`:311`) | ordering (`:295-297`), LMR (`:691-693`, see 4.1) |
| Killers | `Move killers[129][2]` | zeroed at every `go` | quiet beta cutoff (`:718-721`) | ordering (`:289-292`) |

- Bonus: `min(HistMul * depth - HistOff, HistMax)` = `min(300 * depth - 250, 1600)`: 50, 350, 650, 950, 1250, 1550, then 1600 from depth 7 (`:725`). The malus is the same size.
- Gravity: `h += bonus - h * |bonus| / 16384` (`:320-323`); entries stay within +/-16,384.
- Updates happen only when a quiet move causes the cutoff. A capture cutoff changes no table. A fail low changes no table.
- Absent: capture history, pawn history, continuation history 4 and 6 plies back, counter moves, threat-indexed history, a static-eval-difference history update, a bonus for the previous move on a fail low.

### 1.6 Correction histories

Five tables, each `int16 [2 (side to move)][16384]`, entries within +/-1024 (`CorrHistLimit`), in 1/16 raw unit (`search.cpp:127-135`).

| Table | Key | Weight in the sum | Where |
| --- | --- | --- | --- |
| Pawn | hash of both sides' pawn bitboards | 1 | `:148-153`, `:345` |
| Non-pawn, White | hash of White's N, B, R, Q, K | 1/2 | `:155-163`, `:341-345` |
| Non-pawn, Black | hash of Black's N, B, R, Q, K | 1/2 | same |
| Minor | hash of both sides' N, B, K | `CorrMinor / 64` = 1/2 | `:167-176`, `:343` |
| Major | hash of both sides' R, Q, K | `CorrMajor / 64` = 1/2 | `:344` |

- Applied: `correction = (pawn + nonPawn / 2 + pieces / 64) / 16`, then `clamp(evaluate + correction, +/-(VALUE_MATE_IN_MAX_PLY - 1))` (`:339-347`). Largest possible correction: (1024 + 1024 + 1024) / 16 = 192 raw (57 cp).
- Used for: the static eval of every node not in check (`:547`) and the stand-pat score in quiescence (`:475`).
- Update (`:351-362`): `bonus = clamp(diff * depth / 4, -256, 256)`, `e += bonus - e * |bonus| / 1024`, the same bonus to all five tables, with `diff = best - staticEval` (the already corrected eval).
- Update condition (`:747-749`): no move excluded, not in check, best move is none or quiet, `|best|` below mate, and the bound does not contradict the direction (not LOWER with `best <= staticEval`, not UPPER with `best >= staticEval`).
- All five keys are recomputed from the bitboards on every call (25 multiplications, ten of them 128-bit); none is kept incrementally.
- Lifetime: main thread's tables last the game (`:129-135`, zeroed on `ucinewgame` `:870-872`); each helper has its own, zero at every `go` (`:198-203`).
- Absent: continuation correction history (tested 2026-11-26, failed, -1.78 +/- 5.37), any use of the correction's size in a margin or reduction.

### 1.7 Pruning

All conditions verbatim. "mate guard" = `best > -VALUE_MATE_IN_MAX_PLY`, which also means at least one move has been searched.

| Rule | Condition | Effect | Where |
| --- | --- | --- | --- |
| Reverse futility | `!root && !pvNode && !inCheck && !excluded && depth <= 5 && rule50 + depth < 100 && abs(beta) < mate && side has a piece other than pawns and king && abs(eval) < mate && eval - 77 * (depth - improving) >= beta` | return `eval` (not blended with beta), or 0 if `has_legal_move()` is false | `:571-578`, `:814-839` |
| Null move | `!pvNode && !inCheck && !root && !excluded && depth >= 3 && non-pawn material && previous move is not a null move && eval >= beta` | `R = 3 + depth / 4 + min((eval - beta) / 200, 3)`; search `depth - 1 - R` with window `(beta - 1, beta)`; on `score >= beta` return `score` (or `beta` if it is a mate score). No verification search, no minimum-ply lock, no `staticEval` condition beyond `eval >= beta` | `:584-597` |
| Late move pruning | `!pvNode && !inCheck && quiet && depth <= 7 && mate guard && quietCount >= (6 + depth^2) / (improving ? 1 : 2) && !quiet_gives_check(m)` | skip this move (the loop goes on, so each later quiet is still picked and tested one by one). Thresholds by depth 1-7: 7, 10, 15, 22, 31, 42, 55; halved when not improving: 3, 5, 7, 11, 15, 21, 27. `quietCount` counts quiets actually searched | `:628-630` |
| Futility | `!pvNode && !inCheck && quiet && depth <= 6 && mate guard && staticEval + 127 * depth <= alpha && !quiet_gives_check(m)` | skip this move. Uses `depth`, not the reduced depth; no history term | `:634-636` |
| SEE pruning | `!root && !inCheck && depth <= 6 && mate guard && !see_ge(m, quiet ? -60 * depth : -30 * depth^2)` | skip. Also at PV nodes. Captures: -30, -120, -270, -480, -750, -1080; quiets: -60 to -360. Castling, en passant and promotions always pass | `:640-642` |
| Multi-cut | inside the singular test: the excluded search reached `singularBeta` and `singularBeta >= beta` | return `singularBeta` | `:660-661` |
| Quiescence SEE | `!see_ge(m, 0)` | skip the capture | `:488-489` |
| Stand pat | `standPat >= beta` | return `standPat` | `:476-477` |
| Razoring | absent | | |
| ProbCut | absent (tested 2026-11-03: -0.88 +/- 2.93 after 15,000 games, inconclusive) | | |
| History pruning | absent | | |
| Mate distance pruning | absent | | |
| Futility / delta pruning in quiescence | absent (tested 2026-12-07: -47.06 +/- 17.89; see 4.5) | | |

`quiet_gives_check` (`:252-270`) detects direct and discovered checks of quiet moves; castling only through the rook's new square.

### 1.8 Late move reductions

| Item | Exact behaviour | Where |
| --- | --- | --- |
| Applies to | `depth >= 3 && legalMoves > 4 && quiet && !inCheck && !pos.in_check()` (the move does not give check). `legalMoves` counts every move searched so far, TT move and captures included. Captures and promotions are never reduced | `:684` |
| Base | `r = int(0.82 + ln(depth) * ln(moveNumber) / 2.25)`, both indices capped at 63 | `:108-116`, `:685` |
| PV node | `r -= 1` | `:686-687` |
| Not improving | `r += 1` | `:688-689` |
| History | `r -= qh / 8192` with `qh = butterfly + contHist(1) + contHist(2)` (C++ division, truncating toward zero), so -6 to +6. The two continuation terms are read from the wrong entries (4.1) | `:690-694` |
| Clamp | `r` in `[0, depth - 2]`, so a reduced search always has depth >= 1 | `:695` |
| Search | `(-alpha - 1, -alpha)` at `newDepth - r`; if `score > alpha && r > 0` again at `newDepth`; if `alpha < score < beta` again with the full window | `:697-701` |
| Absent | adjustments for cut node, ttPv, killer or counter move, TT move being a capture, TT depth, checking moves (they are simply exempt), a deeper or shallower re-search, any reduction of captures | |

Sample of the base table (measured from the formula):

| depth \ move | 5 | 8 | 12 | 16 | 24 | 32 | 48 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 3 | 1 | 1 | 2 | 2 | 2 | 2 | 2 |
| 6 | 2 | 2 | 2 | 3 | 3 | 3 | 3 |
| 10 | 2 | 2 | 3 | 3 | 4 | 4 | 4 |
| 16 | 2 | 3 | 3 | 4 | 4 | 5 | 5 |
| 24 | 3 | 3 | 4 | 4 | 5 | 5 | 6 |

### 1.9 Extensions

| Extension | Condition | Amount | Where |
| --- | --- | --- | --- |
| Check | the node is in check, unconditionally, applied at node entry before the depth test | +1 | `:513-515` |
| Singular | `!root && m == ttMove && depth >= 8 && ttDepth >= depth - 3 && ttBound != UPPER && abs(ttScore) < mate && ply < 2 * rootDepth`; `singularBeta = ttScore - depth * 16 / 16` (= `ttScore - depth`); excluded search at `(depth - 1) / 2`, window `(singularBeta - 1, singularBeta)`, same ply | +1 if the excluded search stays below `singularBeta` | `:648-659` |
| Double | as above, and `!pvNode && singularScore < singularBeta - 30 && doubleExt[ply] < 10` (at most ten on one line) | +2 | `:659`, `:676` |
| Negative | not singular, no multi-cut, `ttScore >= beta` | -1 | `:662-663` |
| Triple, recapture, passed-pawn, cut-node negative extension | absent | | |

A singular TT move that gives check gets its own +1 or +2 and the child's +1 on top.

### 1.10 Internal iterative reduction

`!root && !excluded && depth >= 4 && ttMove == MOVE_NONE` -> `--depth` (`search.cpp:603-604`). Applies at PV, cut and all nodes alike, in check too, also when the TT entry exists but holds no move. One ply only. The reduced depth is what the TT store records.

### 1.11 Quiescence (`search.cpp:468-509`)

| Item | Exact behaviour | Where |
| --- | --- | --- |
| Entered | from `search` when `depth <= 0`; never while in check at that point (the check extension runs first) | `:513-517` |
| Stand pat | `corrected_eval()`, always, **also when the side to move is in check** (after a capture that gives check) | `:475-478` |
| Moves | captures, en passant, queen promotions (push and capture). No quiet checks, no check evasions, no under-promotions | `:481`, `movegen.cpp:22`, `:89` |
| Ordering | MVV-LVA, en passant 101,000, queen promotion push 90,000; no TT move | `:483` |
| Pruning | `!see_ge(m, 0)` skips the move; nothing else | `:488` |
| TT | none | |
| Draws, mates | none detected: no repetition or fifty-move test, no mate or stalemate score | |
| Depth limit | only `ply >= 127` | `:476` |
| Return | fail-soft `best` | `:508` |

### 1.12 Draw handling

| Item | Exact behaviour | Where |
| --- | --- | --- |
| Where tested | non-root `search` nodes with `depth >= 1` after the extension; not at the horizon, not in quiescence | `search.cpp:526-528` |
| Repetition | any earlier occurrence of the key within `min(rule50, pliesFromNull)` plies, game history included: a single repetition is a draw wherever the first occurrence was | `position.cpp:392-395` |
| Fifty moves | `rule50 >= 100` is a draw, tested before mate (a mate delivered on the hundredth half-move is scored 0) | `position.cpp:389` |
| Insufficient material | not detected | |
| Upcoming repetition (cuckoo) | absent | |
| Draw score | exactly 0; no contempt, no randomisation | `search.cpp:528` |
| Other fifty-move code | only the RFP guard `rule50 + depth < 100` | `:572` |

### 1.13 Eval post-processing

`NNUE::evaluate` returns the network output times 400 (`nnue.cpp:402`, `:845`) and nothing scales it afterwards:
no fifty-move scaling, no material scaling, no optimism or contempt, no tempo. The only processing is
correction history and the clamp to +/-(VALUE_MATE_IN_MAX_PLY - 1) in `corrected_eval` (`search.cpp:346`).
There is no eval cache, and the static eval is not in the TT, so every non-check node that survives the TT
cutoff calls the network (measured: 0.93-0.94 evaluations per node, section 3). In check the static eval is
`-VALUE_INF` (`:547`). At `ply >= 127` `search` returns the uncorrected `evaluate` (`:530`).

`improving` (`:551-557`): not in check and `staticEval >` the eval two plies back, or four plies back when
that node was in check; true when neither is known. False whenever the node is in check.

`eval` (`:562-566`): the TT score replaces the static eval when not in check, the TT score is not a mate
score, and the bound is EXACT, or LOWER and above it, or UPPER and below it. Only RFP and null move use
`eval`; futility and `improving` use `staticEval`.

### 1.14 Time management

`set_time_limits` (`search.cpp:218-231`) and the loop in `think` (`:893-951`).

| Item | Exact behaviour |
| --- | --- |
| Overhead | constant 50 ms; no UCI option |
| `movetime` | soft = hard = `max(1, movetime - 50)`; no stability scaling (`baseSoft` stays 0) |
| Clock | `available = max(1, time - 50)`; `mtg = movestogo`, or 25 when absent; `baseSoft = max(1, min(available, available / mtg + inc * 3 / 4))`; `hard = min(available, 3 * baseSoft)` |
| Stability scale | `{2.50, 1.20, 0.90, 0.80, 0.75}` indexed by the number of consecutive iterations (0 to 4+) with the same best move |
| Score scale | from depth 2: `2 ^ (clamp(prevScore - score, -100, 100) / 100)` in raw units, so a 30 cp drop doubles and a 30 cp rise halves |
| Soft limit | `min(hard, baseSoft * stabilityScale * scoreScale)`, recomputed after every iteration; range 0.375 to 3 times `baseSoft` |
| Soft test | once, after each completed iteration: stop if `elapsed >= softLimit`. No estimate of whether the next iteration can finish |
| Hard test | inside the search, every 1,024 nodes |
| Node-based scaling | none |
| Ponder | not supported: `go ponder` and `ponderhit` are not parsed, no `Ponder` option |
| `go infinite` | searches to depth 127 or `stop`, then waits for `stop` before `bestmove` |
| `go nodes N` | main thread's own nodes only, tested every 1,024 nodes, so the search stops at the next multiple of 1,024 (5,000 -> 5,120) and returns the last completed iteration |
| `go depth N`, `go movestogo` | supported. `searchmoves`, `mate` are not parsed |

Worked first moves: 10+0.1 gives base soft 473 ms, hard 1,419 ms, 354 ms when stable; 60+0.6 gives 2,848 / 8,544 / 2,136; 120+1 gives 5,548 / 16,644 / 4,161.

### 1.15 Lazy SMP

| Item | Exact behaviour | Where |
| --- | --- | --- |
| Threads | `Threads - 1` helpers created and joined inside every `think()` | `search.cpp:904-909`, `:958-960` |
| Shared | the TT only (lock-free, unchecked) | |
| Per helper | a copy of the position, its own butterfly history and killers, its own zeroed correction tables, **no continuation history** | `:905-907`, `:198-203`, `:210` |
| Depth schedule | identical to the main thread: 1, 2, 3, ... with the same windows; no skipping scheme | `:781-790` |
| Result | the main thread's only; no voting | `:962-967` |
| Stop | an atomic flag read every 1,024 nodes | `:236-241` |
| Node counts | helpers publish theirs every 1,024 nodes for the info line | `:237`, `:910-915` |

### 1.16 Node counting and abort checks

- `nodes` is incremented once per `search` node with `depth >= 1` (`:519`) and once per `qsearch` node (`:470`).
- `check_limits` (`:233-244`) acts only when `(nodes & 1023) == 0`: `Search::stop`, the hard time limit, the node limit.
- When stopped, every level returns 0 and nothing is stored.
- Mate score: `-VALUE_MATE + ply` with `VALUE_MATE` 32,000 (`:739`, `types.h:44`); stalemate 0; printed as `mate N` (`:795-796`).
- PV: a triangular array `Move pv[129][129]`, copied on every alpha raise at any node, PV or not (`:194`, `:712-715`).
- PVS: the first move searched gets the full window; later moves a null window, then the full window if `alpha < score < beta` (`:678-701`).

### 1.17 UCI surface (`src/uci.cpp`)

Options: `Hash` (default 16, 1 to 65536), `Threads` (1 to 256), `EvalFile` (`:189-191`); with `make TUNE=1` each PARAM as a spin.
Commands: `uci`, `isready`, `ucinewgame`, `setoption`, `position`, `go`, `stop`, `quit`, `perft`, `bench`, `d`, `eval`.
Absent: `Move Overhead`, `Ponder`, `MultiPV`, `UCI_Chess960`, `SyzygyPath`, `UCI_ShowWDL`, `ponderhit`.
Castling is generated only for a king on e1/e8 with rooks on the a- and h-files (`movegen.cpp:63-82`).

### 1.18 Tunable PARAMs (`search.cpp:80-105`) and fixed constants

| PARAM | Value | Range | Meaning |
| --- | --- | --- | --- |
| RfpMargin | 77 | 30-200 | raw units per ply |
| RfpDepth | 5 | 2-10 | maximum depth |
| NmpBase | 3 | 1-6 | |
| NmpDepthDiv | 4 | 2-8 | |
| NmpEvalDiv | 200 | 50-600 | raw units per extra ply |
| NmpEvalMax | 3 | 0-6 | |
| IirDepth | 4 | 2-8 | minimum depth |
| LmpBase | 6 | 2-16 | |
| LmpDepth | 7 | 3-12 | maximum depth |
| FutMargin | 127 | 40-300 | raw units per ply |
| FutDepth | 6 | 2-12 | maximum depth |
| SeeQuiet | 60 | 10-150 | SEE units per ply |
| SeeCapture | 30 | 5-90 | SEE units per ply squared |
| SeeDepth | 6 | 2-12 | maximum depth |
| SingDepth | 8 | 4-12 | minimum depth |
| SingMargin | 16 | 4-64 | sixteenths of a raw unit per ply |
| DextMargin | 30 | 5-120 | raw units |
| HistMul | 300 | 100-600 | |
| HistOff | 250 | 0-600 | |
| HistMax | 1600 | 600-4000 | |
| LmrBase | 82 | 20-160 | hundredths |
| LmrDiv | 225 | 100-320 | hundredths |
| LmrMoves | 4 | 1-10 | moves searched before LMR starts |
| AspDelta | 22 | 8-60 | raw units |
| CorrMinor | 32 | 0-128 | sixty-fourths |
| CorrMajor | 32 | 0-128 | sixty-fourths |

26 PARAMs. History of the values: 17 constants were tuned by SPSA on the GPU on 2026-10-25 with net10 at
50,000 nodes a move (commit `1b708bb`, `docs/IDEAS.md:63`). A CPU retune of 24 constants at 5+0.05 with net27
failed its SPRT on 2026-11-25 (-3.45 +/- 6.30, `docs/IDEAS.md:115`). `LmrDiv` moved from 172 to 225 inside the
three-in-one commit `7d9b487`.

Constants that are not PARAMs: `PieceValue` and `SeeValue` tables; history limit 16,384; the LMR history
divisor 8,192; correction table size 16,384, limit 1,024, bonus clamp 256, `diff * depth / 4`; non-pawn
weight 1/2; double-extension cap 10; singular `ttDepth >= depth - 3`, search depth `(depth - 1) / 2`,
`ply < 2 * rootDepth`; minimum depths 3 for null move and LMR; aspiration from depth 4 with growth 2;
LMP halving when not improving; the ordering scores; time: overhead 50, 25 moves to go, 3/4 of the
increment, hard = 3 x soft, the five stability scales, the 100-unit score scale; 1,024-node check
interval; quiescence SEE threshold 0.

### 1.19 Where each feature came from

Elo figures are the logged SPRT estimates against the engine of that day (`docs/IDEAS.md`), not gains over today's engine.

| Feature | Commit | Log date (2026) | Logged Elo |
| --- | --- | --- | --- |
| Killers | `e0e3741` | 10-21 | +43.5 +/- 14.2 |
| Null move | `c2d6817` | 10-22 | +157.1 +/- 27.0 |
| LMR | `74412b7` | 10-22 | +83.7 +/- 19.4 |
| Aspiration windows | `c69a7db` | 10-22 | +56.1 +/- 15.0 |
| History heuristic | `78c74a8` | 10-22 | +60.4 +/- 16.1 |
| Late move pruning | `9ddfe74` | 10-22 | +52.5 +/- 14.9 |
| Futility pruning | `684badc` | 10-22 | +43.3 +/- 13.4 |
| Reverse futility | `0365ac8` | 10-22 | +31.4 +/- 11.6 |
| SEE pruning in quiescence | `753c0db` | 10-23 | +22.2 +/- 9.1 |
| Time management (stability, score trend) | `2d4f98f` | 10-24 | +15.1 +/- 7.3 |
| Lazy SMP | `8e952e8` | 10-24 | +129.0 +/- 20.6 (4 threads against 1) |
| GPU SPSA of 17 constants | `1b708bb` | 10-25 | +40.4 +/- 11.7 |
| SEE pruning in the main search | `3ed097e` | 10-26 | +24.2 +/- 9.3 |
| Pawn correction history | `8a16f88` | 10-26 | +18.5 +/- 7.9 |
| TT replacement by depth and age | `e75552b` | 10-26 | +5.0 +/- 3.6 |
| Losing captures after quiets | `580cfc0` | 10-26 | +30.4 +/- 10.4 |
| Singular extensions with multi-cut | `6337590` | 10-29 | +56.0 +/- 13.2 |
| IIR | `c727e67` | 10-30 | +15.6 +/- 7.1 |
| Non-pawn correction history | `d0b9e4c` | 10-30 | +16.7 +/- 7.3 |
| Continuation history (kept, halved) | `ad4b840` | 10-31 | +22.5 +/- 8.7 |
| Null-move R grows with eval - beta | `da0d59c` | 10-31 | +7.9 +/- 4.8 |
| History bonus linear in depth | `3ec5557` | 11-01 | +21.2 +/- 9.0 |
| Improving in RFP | `088d3a9` | 11-02 | +8.6 +/- 5.0 |
| Improving in LMP | `f64db09` | 11-02 | +8.4 +/- 5.0 |
| Four-entry TT buckets | `97672ae` | 11-03 | +15.18 +/- 6.82 |
| Double singular extension | `084a372` | 11-03 | +16.1 +/- 7.2 |
| LMP and futility keep checking moves | `753c1ce` | 11-03 | +7.4 +/- 4.6 (a test that also contained the double extension, see `IDEAS.md:144`) |
| TT score as eval for RFP and null move | `2d20c88` | 11-04 | +6.49 +/- 4.23 |
| Minor and major correction history | `76cc6f0` | 11-25 | +6.14 +/- 4.87 |
| Negative singular extension | `cd6ec96` | 11-29 | about +4.5 +/- 3.5 |
| LMR divisor 2.25 + not improving + history (one test) | `7d9b487` | 11-30 | +16.0 +/- 9.5 |
| Pin-aware SEE | `b985fc8` | 12-03 | +6.38 +/- 4.14 |

## 2. Looked for and not found: checklist

P = present, ~ = partly, A = absent. "Tested" rows cite `docs/IDEAS.md`.

| # | Feature | State | Where / note |
| --- | --- | --- | --- |
| 1 | Razoring | A | |
| 2 | ProbCut | A | tested 2026-11-03, inconclusive -0.88 +/- 2.93 over 15,000 games (`IDEAS.md:104`) |
| 3 | Multi-cut | P | `search.cpp:660-661`, inside the singular test |
| 4 | ttPv flag (in TT and in search) | A | `tt.h:10-17` |
| 5 | `cutNode` parameter in `search()` | A | signature `search(alpha, beta, depth, ply)`, `:511`; was written for two tests (rows 7 and 16b) and not merged |
| 6 | LMR: ttPv adjustment | A | |
| 7 | LMR: cut-node adjustment | A | tested alone 2026-11-24, inconclusive -0.65 +/- 3.27 (`IDEAS.md:112`) |
| 8 | LMR: improving | P | `:688-689` |
| 9 | LMR: killer or counter move reduced less | A | killers get the table value like any quiet |
| 10 | LMR: gives check | ~ | checking moves are not reduced at all, `:684` |
| 11 | LMR: history | ~ | `:690-694`; butterfly term correct, continuation terms read wrong entries (4.1). Alone it was inconclusive twice: +0.4 +/- 2.3 (`IDEAS.md:72`), +0.46 +/- 3.01 (`:95`) |
| 12 | LMR: TT move is a capture | A | |
| 13 | LMR: in check | ~ | no LMR at all when in check, `:684` |
| 14 | LMR: PV node | P | `:686-687` |
| 15 | LMR: depth of the TT entry | A | |
| 16 | LMR for captures | A | `quiet` required, `:684`; for SEE-losing captures tested 2026-11-03, failed -32.9 +/- 11.3 (`IDEAS.md:102`) |
| 16b | LMR rework in one patch (cut node, ttPv, TT-move capture, checks reduced, deeper/shallower) | A | tested 2026-10-31 as six changes at once, failed -13.9 +/- 7.4 (`IDEAS.md:79`) |
| 17 | LMR deeper / shallower re-search | A | tested 2026-12-06/07, inconclusive -0.60 +/- 10.25 then +2.78 +/- 3.87 (`IDEAS.md:133`, `:136`) |
| 18 | Capture history | A | tested twice, inconclusive: -2.2 +/- 4.8 (`IDEAS.md:77`), -0.48 +/- 5.99 (`:110`) |
| 19 | Pawn history | A | |
| 20 | Continuation history, 1 ply back | P | `:295`, `:330` |
| 21 | Continuation history, 2 plies back | P | same |
| 22 | Continuation history, 4 plies back | A | |
| 23 | Continuation history, 6 plies back | A | |
| 24 | Counter moves | A | |
| 25 | Killers | P | `:289-292`, `:718-721` |
| 26 | Threat-aware history (from / to attacked) | A | |
| 27 | Butterfly history kept between moves | A | zeroed every `go`; tested three times: -9.9 +/- 18.5 (pre-screen, no decay, `IDEAS.md:46`), +0.7 +/- 2.7 (`:70`) and -3.27 +/- 5.85 (`:111`) halved, none passed |
| 28 | Staged move generation | A | `:607` |
| 29 | Quiet checks in quiescence | A | |
| 30 | Check evasions in quiescence | A | tested 2026-10-22, failed -11.83 +/- 8.36 (`IDEAS.md:17`), the day before a network became the default |
| 31 | TT probe / store in quiescence | A | three tests: pre-screen fail (`IDEAS.md:33`), stopped as flawed (`:34`), inconclusive +0.7 +/- 3.2 over 15,000 games (`:73`) |
| 32 | Futility / delta pruning in quiescence | A | tested 2026-12-07, failed -47.06 +/- 17.89 (`IDEAS.md:135`; see 4.5) |
| 33 | Static eval stored in the TT | A | |
| 34 | Eval cache | A | tested 2026-12-06 as a speed change: 14% hits, 0.90-0.95 times the speed (`IDEAS.md:131`) |
| 35 | No TT cutoffs at PV nodes | P | `:540` |
| 36 | Fifty-move guard on TT cutoffs | A | queue item 22, never tested |
| 37 | History update on a TT cutoff | A | |
| 38 | Upcoming-repetition (cuckoo) detection | A | |
| 39 | Fifty-move scaling of eval | A | |
| 40 | Material scaling of eval | A | |
| 41 | Optimism / contempt | A | |
| 42 | History-based LMP threshold | A | |
| 43 | History-based futility margin | A | |
| 44 | History pruning (quiet or continuation) | A | tested 2026-11-01, +0.2 +/- 3.8 over 9,378 games, logged as failed (`IDEAS.md:86`) |
| 45 | SEE margins that depend on history | A | |
| 46 | Futility / SEE on the reduced (LMR) depth | A | both use `depth`; futility on the reduced depth tested 2026-11-04, inconclusive +0.86 +/- 2.94 (`IDEAS.md:107`) |
| 47 | Singular extension | P | `:648-659`, from depth 8 |
| 48 | Singular extension at low depth (5-6) | A | `SingDepth` 8 |
| 49 | Double extension with a limit | P | `:659`, limit 10 per line, non-PV only |
| 50 | Triple extension | A | |
| 51 | Negative extension | P | `:662-663` (TT score >= beta only) |
| 52 | Check extension | P | `:513-515`, every check |
| 53 | Hindsight reductions / extensions | A | |
| 54 | Aspiration windows | P | `:758-777` |
| 55 | Aspiration growth policy | ~ | doubling only, no full-window fallback |
| 56 | Depth reduction on fail high in aspiration | A | |
| 57 | Beta pulled toward alpha on fail low | A | |
| 58 | Null move with eval-based R | P | `:588` |
| 59 | Null-move verification at high depth | A | |
| 60 | IIR (no TT move) | P | `:603-604` |
| 61 | IIR variants (PV-only, cut-node, shallow TT entry) | A | |
| 62 | Improving | P | `:551-557` |
| 63 | Opponent worsening | A | |
| 64 | Bonus for the previous quiet move on a fail low | A | |
| 65 | TT score as eval for pruning | P | `:562-566` |
| 66 | TT aging | P | `tt.cpp:33`, `search.cpp:880` |
| 67 | TT prefetch | P | `position.cpp:325`, `:379` |
| 68 | Large pages for the TT | A | `tt.cpp:8` |
| 69 | Compact TT entry (16-bit key) | A | full 64-bit key, 4 entries per 64 bytes |
| 70 | Node-based time management | A | tested twice on 2026-11-02, both stopped inconclusive: +2.30 +/- 7.56, -2.45 +/- 9.06 (`IDEAS.md:96-97`) |
| 71 | Best-move stability | P | `:894`, `:942-944` |
| 72 | Score-drop time extension | P | `:945-946`, symmetric: a rise shortens |
| 73 | Easy-move logic | ~ | only through the stability scale |
| 74 | Use of an unfinished iteration | A | `:920-921` |
| 75 | Pondering | A | |
| 76 | Syzygy | A | by rule |
| 77 | Chess960 | A | `movegen.cpp:63-82` |
| 78 | MultiPV | A | |
| 79 | Mate distance pruning | A | queue item 12, never tested |
| 80 | Insufficient-material draws | A | queue item 12, never tested |
| 81 | Correction history: pawn, non-pawn, minor, major | P | `:339-362` |
| 82 | Continuation correction history | A | tested 2026-11-26, failed -1.78 +/- 5.37 (`IDEAS.md:119`) |
| 83 | Correction size used in margins / LMR | A | |
| 84 | Root move ordering by previous iteration (nodes or scores) | A | |
| 85 | Lazy SMP | P | `:898-909` |
| 86 | Helper depth variation, shared histories, thread voting | A | |
| 87 | Move Overhead option | A | constant 50 ms, `:219` |
| 88 | seldepth, hashfull, WDL output | A | |

## 3. Measured profile of the tree

Method in section 5. Counters were added to a scratch copy; its bench 13 is 1,971,785 nodes, identical to the baseline binary, so the counters do not change the search. Single thread, net41, `ARCH=alderlake`.

"Game-like" = ten middlegame and endgame positions searched one after another with `go nodes N`, Hash 16, no `ucinewgame` between them.

| Quantity | bench 13 (1.97M nodes) | 10 x 500k nodes | 10 x 4M nodes |
| --- | --- | --- | --- |
| Quiescence share of nodes | 32.5% | 37.3% | 36.0% |
| Quiescence nodes in check (stand pat allowed) | 3.2% of q-nodes | 1.9% | 2.3% |
| Main-search nodes ended by reverse futility | 53.2% | 51.0% | 50.5% |
| TT probes that hit / that cut off | 19.9% / 8.2% | 17.7% / 6.9% | 16.4% / 6.9% |
| Null move tried / succeeded | 112,664 / 43.9% | 375,578 / 56.8% | 3,199,673 / 60.8% |
| IIR, share of main nodes | 5.9% | 5.4% | 6.7% |
| Singular tests | 10,980 | 17,997 | 143,196 |
| - single / double / negative / multi-cut / nothing | 13% / 32% / 2% / 42% / 10% | 19% / 32% / 4% / 33% / 13% | 15% / 32% / 5% / 37% / 11% |
| LMR searches, mean reduction | 492,901, 2.54 | 1,170,436, 2.61 | 9,825,653, 3.01 |
| LMR searches that needed the full-depth re-search | 0.62% | 0.78% | 0.68% |
| LMR: history term lowered r / raised r | 0.8% / 0.7% | 0.3% / 7.3% | 0.8% / 28.7% |
| Moves pruned: LMP / futility / SEE (per move searched) | 0.99 / 1.68 / 0.27 | 1.27 / 1.52 / 0.29 | 1.07 / 1.71 / 0.27 |
| Beta cutoffs on the first move searched | 83.3% | 79.4% | 80.3% |
| Evaluations per node | - | 0.94 | 0.93 |
| TT stores dropped by the "deeper entry stays" rule | - | 2 of 1,079,718 | 78,348 of 8,724,361 (0.9%) |
| Same-key stores that replaced a deeper entry | - | 7.6% of same-key | 8.0% of same-key |

Further figures from the 10 x 500k run:

- 1,104,926 nodes generated moves (35% of main-search nodes). They generated 33.8 pseudo-legal moves each and searched 3.5; 45% of them cut off on the first move.
- 2,968,129 captures were SEE-scored at ordering time (2.7 per generating node).
- Quiescence skipped 1,176,043 captures by SEE and searched 747,294. 74,589 of the skipped ones (6.3%) had SEE between -10 and -1, which with these piece values means bishop takes defended knight.
- 583 of 1,121,848 drops into quiescence were positions that `is_draw()` already calls drawn (0.05%).
- With `go nodes N`, the last completed iteration ended at 83% (N = 5,000), 70% (20,000) and 75% (100,000) of the budget on average; the rest of the nodes went to an iteration whose result is discarded.

## 4. Things that look odd

### 4.1 LMR reads continuation history after the move is made (bug, verified)

`search.cpp:692` calls `cont_entry(ply, back, m)` after `pos.do_move(m)` at `:667`. `cont_entry` (`:310-315`)
indexes its second dimension with `pos.piece_on(from_sq(m)) * 64 + to_sq(m)`. After the move the from-square
is empty, so the piece is `NO_PIECE` = 12 and the index is `768 + to`, past the row of 768. The read lands in
the next row, `[prev index + 1][white pawn, to]`, and for the last row (black king to h8) past the end of
`mainContHist`. Introduced by commit `7d9b487` (2026-11-28), which changed three things in one test.

Evidence:

- Counter build, `bench 10`: 243,128 `cont_entry` lookups found the from-square empty (the counter build performs each LMR lookup twice, so about 121,600 real ones); 1,368 of them (684 real) had the last row and read past the table. A lookup made before the move cannot find the from-square empty, so all of these are the LMR ones.
- Sanitizer build with the network, `bench 8`: `src/search.cpp:314:66: runtime error: index 815 out of bounds for type 'short int [768]'`, then `AddressSanitizer: global-buffer-overflow ... src/search.cpp:693 in search ... located 30 bytes after global variable 'mainContHist'`.
- The repository's own `make debug` (PeSTO, no network): `./chesssi-debug bench` prints the same UBSan error and finishes; `bench 9` and deeper abort with the AddressSanitizer error.
- In the release binary `mainPieceCorrHist` starts exactly where `mainContHist` ends (`nm`: 0x13fb4a0 + 0x120000 = 0x151b4a0), so the overrun reads the first 64 entries of the minor-piece correction table.
- The continuation part of `qh` was non-zero in 1,868 of 66,288 LMR computations (2.8%) in `bench 10`.
- Reading the two entries before `do_move` instead leaves `bench` (depth 7) at 41,553 and changes `bench 13` from 1,971,785 to 1,934,158. No game test was run here.

Consequences: the continuation terms in LMR are close to noise, and the sanitizer build cannot run a deep bench. Ordering (`:296`) and the history update (`:331`) call `cont_entry` before the move or after `undo_move` and are correct. Helper threads get null from `cont_entry` and are unaffected.

### 4.2 The history term in LMR is nearly inert at short searches and one-sided at long ones

Measured (section 3): `qh / 8192` is non-zero in 1.5% of reductions at bench 13, 7.6% at 500k nodes and 29.5% at 4M nodes, and at the longer searches 96-97% of the non-zero cases raise the reduction. The butterfly table starts from zero at every `go` (1.5), its entries are capped at 16,384, and the divisor needs a combined 8,192.

### 4.3 Quiescence is minimal

- It stands pat while in check (`:475-478`): 1.9-3.2% of quiescence nodes.
- No TT, no evasions, no mate or draw detection, no futility. The log (`docs/IDEAS.md`) has: check evasions failed on 2026-10-22 (-11.83 +/- 8.36, line 17), one day before a network became the default evaluation (commit `dfe28ae`); a TT probe failed its pre-screen on 2026-10-23 (line 33), probe and store was stopped as flawed the same day (line 34) and was inconclusive on 2026-10-29 (+0.7 +/- 3.2 after 15,000 games, line 73); futility failed on 2026-12-07 (line 135, see 4.5).
- The SEE threshold is 0 with knight 320 and bishop 330, so bishop takes defended knight (SEE -10) is never searched in quiescence and is ordered after every quiet move in the main search (`:285`). Measured: 6.3% of quiescence SEE skips.
- `search` drops into quiescence before the draw test (`:516` before `:527`), so a repetition or fifty-move draw reached exactly at the horizon is scored by the network. Measured rate: 0.05% of drops.

### 4.4 Butterfly history and killers restart at every move

`history` and `killers` are members of `Searcher`, built inside `think()` (`:197`, `:196`, `:884`), while continuation history is kept and halved and correction history is kept untouched. Keeping the butterfly table was tested three times without a pass (checklist row 27), so this is a tested state, not an oversight; it is still unusual, and it is why 4.2 holds.

### 4.5 Two value scales, and one failed test that probably hit the gap

Change in the raw eval when one black piece is taken off the board (`eval` command, section 5):

| Removed | Start position (eval 62) | Kiwipete (eval -78) | SEE / MVV table |
| --- | --- | --- | --- |
| Pawn | +217 (a7), +356 (e7) | -8 (a7) | 100 |
| Knight | +1,104 | | 320 |
| Bishop | +1,213 | +951 | 330 |
| Rook | +1,488 | +1,227 | 500 |
| Queen | +3,001 | +2,687 | 900 |

(A pawn in a rook ending, 3 against 3 pawns: +106.)

The quiescence futility test of 2026-12-07 (`docs/IDEAS.md:135`) pruned when "the stand-pat score plus the
captured piece's value plus 500 is still at or below alpha" and lost 47 Elo. If the captured piece's value
came from the SEE table (the branch `claude/q-qsfut` is not in this repository, so this is an inference, not
a measurement), the bound for a knight capture was 820 raw against a real gain near 1,100, for a rook 1,000
against 1,230-1,490, and for a queen 1,400 against 2,690-3,000. The ProbCut test of 2026-11-03
(`docs/IDEAS.md:104`) used "beta + 200" and a "SEE-safe capture"; whether its SEE threshold mixed the scales
cannot be checked from the log either.

### 4.6 Transposition table

- The full 64-bit key takes half of each entry; the table holds 4 entries per 64 bytes.
- A same-key store always overwrites, so a shallow result can replace a deep one for the same position (measured: about 8% of same-key stores are shallower than what they replace).
- A new position is not stored when all four entries of its bucket are deeper and from this search (measured: 0.9% of stores at 4M nodes with Hash 16; essentially never at 500k nodes).
- `depth` is `int8`: a stored depth of 128 (root depth 127 plus a check extension) would wrap. Only reachable with `go depth 127` or `go infinite`.
- `do_move` prefetches the child's bucket for quiescence moves too, where nothing reads it (747,294 of about 4.6M moves made in the 10 x 500k run).

### 4.7 Double extensions outnumber single ones two to one

`DextMargin` is 30 raw (9 cp). Measured: 32% of singular tests end in +2, 13-19% in +1. Multi-cut returns in 33-42% of singular tests.

### 4.8 LMR re-searches are rare

0.6-0.8% of reduced searches come back above alpha (section 3). Stated as a measurement only.

### 4.9 Every move is generated and scored before the first is tried

45% of generating nodes cut off on their first move after generating and scoring 33.8 moves and running SEE on every capture. No TT-move-first shortcut exists.

### 4.10 Under-promotions are always searched at full depth

A non-capture under-promotion is not `quiet` (`:246-248`), so LMR, LMP and futility never apply to it, and `see_ge` returns true for every promotion (`:383-384`), so SEE pruning never does either. Its ordering score is about 0, in the middle of the quiets.

### 4.11 Time management details

- The score scale is in raw units while the comment says centipawns (`:945`). Converting it was tested on 2026-12-07 and failed (-0.15 +/- 4.10), so the current behaviour is the tested one.
- A rising score shortens the search by up to half (`:946`).
- The hard limit is three times the base soft limit and an iteration cut by it is thrown away (`:920-921`).
- `movestogo 1` sets soft = hard = the whole clock minus 50 ms.

### 4.12 Reverse futility

It ends half of all main-search nodes (section 3), is limited to depth 5, returns the unblended `eval`, and runs `has_legal_move()` on each cutoff to rule out stalemate (`:577`).

### 4.13 Null move

No verification search at any depth, no guard against a mate-valued `beta`, and the only eval condition is `eval >= beta`. Measured success rate 44-61%.

### 4.14 Helper threads

They have no continuation history at all (`:210`, `:885`), fresh correction tables every move, and the same depth schedule as the main thread.

### 4.15 Many standard techniques have a logged result near zero, most of them under the old test setup

From `docs/IDEAS.md`, each tested alone and ending within a few Elo of zero:

| Technique | Result | Date | Line |
| --- | --- | --- | --- |
| LMR history | +0.4 +/- 2.3, +0.46 +/- 3.01 | 10-27, 11-02 | 72, 95 |
| TT in quiescence | +0.7 +/- 3.2 | 10-29 | 73 |
| Capture history | -2.2 +/- 4.8, -0.48 +/- 5.99 | 10-30, 11-23 | 77, 110 |
| History pruning | +0.2 +/- 3.8 | 11-01 | 86 |
| Node-fraction time management | +2.30 +/- 7.56, -2.45 +/- 9.06 | 11-02 | 96, 97 |
| LMR not improving | +2.11 +/- 3.65 | 11-03 | 103 |
| ProbCut | -0.88 +/- 2.93 | 11-03 | 104 |
| Futility on the reduced depth | +0.86 +/- 2.94 | 11-04 | 107 |
| Persistent butterfly history | +0.7 +/- 2.7, -3.27 +/- 5.85 | 10-27, 11-23 | 70, 111 |
| LMR at cut nodes | -0.65 +/- 3.27 | 11-24 | 112 |
| Continuation correction history | -1.78 +/- 5.37 | 11-26 | 119 |
| Deeper / shallower LMR re-search | +2.78 +/- 3.87 | 12-07 | 136 |

All but the last two ran before 2026-11-25. The log's own note (`docs/IDEAS.md:146-157`) says of that period
that the resign rule read raw network scores as centipawns and fired at about 1.2 pawns, deciding 52.5% of
the games of one measured run at a median of 63 plies, and that the sizes of those results "are not
comparable with results under the corrected one". Apart from the two LMR terms, which entered through the three-in-one commit `7d9b487`, none of these techniques has been retested since.

### 4.16 Small things

- The header comment at `search.cpp:22-29` describes an older search ("Other pruning is left out on purpose") and omits RFP, IIR, singular extensions and correction history.
- `ply >= 127` returns the uncorrected eval in `search` (`:530`) and the corrected one in `qsearch` (`:476`).
- A mate on the hundredth half-move is scored as a draw (`position.cpp:389`).
- The 26 PARAM values date from a GPU tune with net10 on 2026-10-25, apart from `LmrDiv`; the later CPU retune failed.
- `go nodes` granularity is 1,024 nodes; the CPU datagen default of 5,000 (`uci.cpp:169`) is really 5,120.

## 5. Reproduction

All work was done in a scratch copy (`git archive HEAD`), built with `-O3 -march=alderlake -DNDEBUG` and the default network, pinned with `taskset` to one core of a 4-core cloud Xeon. Nothing in the repository was built or changed except this file.

| Check | Command | Output |
| --- | --- | --- |
| Baseline signature | `echo "bench 13" \| chesssi-main-alderlake` | `1971785 nodes` |
| Counter build is search-neutral | same with the counter build | `1971785 nodes` |
| 4.1, sanitizers | `g++ -std=c++20 -O1 -g -fsanitize=address,undefined -DEVALFILE=... src/*.cpp`, then `bench 8`; and `make debug`, then `./chesssi-debug bench` and `bench 9` | the errors quoted in 4.1 |
| 4.1, layout | `nm -C -n chesssi-main-alderlake \| grep -A2 mainContHist` | `13fb4a0 mainContHist`, `151b4a0 mainPieceCorrHist` |
| 4.1, counters | counters in `cont_entry` for `piece_on(from) == NO_PIECE` and row index 767; `bench 10` | `contCalls 3736303 emptyFrom 243128 oobRow 1368 lmrCalls 66288 lmrContNonzero 1868` |
| 4.1, effect on the tree | read `history + contHist` before `do_move`; `bench`, `bench 13` | `41553`, `1934158` |
| Section 3 | counters at each rule; `bench 13`; then `setoption name Hash value 16`, `ucinewgame`, ten `position fen ...` / `go nodes 500000` (and `4000000`) | the table in section 3 |
| 4.5 | `position fen <start position without one black piece>` then `eval` | the values in 4.5 |
| `go nodes` granularity | `position startpos`, `go nodes 5000` | last info line `depth 7 ... nodes 4365`, then `bestmove` |

The ten positions used for the game-like runs:

```
r1bq1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N2NP1/PP2PPBP/R1BQ1RK1 w - - 0 9
r2q1rk1/1b2bppp/p2ppn2/1p6/3NPP2/1BN1B3/PPP3PP/R2Q1RK1 w - - 0 13
2rq1rk1/pp1bppbp/2np1np1/8/3NP3/1BN1BP2/PPPQ2PP/2KR3R b - - 0 11
r1bqr1k1/pp1n1pbp/2pp1np1/4p3/2PPP3/2N2N1P/PP2BPP1/R1BQ1RK1 w - - 0 10
r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10
3r1rk1/1bq1bppp/p3pn2/1p6/3BP3/P1N2B2/1PP1Q1PP/3R1R1K b - - 0 18
2r2rk1/1p1q1ppp/p2bpn2/3p4/3P1B2/2P2Q1P/PP1N1PP1/R3R1K1 w - - 0 17
r3r1k1/pp3pp1/2p2n1p/3p1b2/3P4/2P1PN2/P4PPP/R1R2BK1 w - - 0 20
8/2p2kpp/1p1p4/p1nP1p2/2P2P2/1P2K1P1/P3N2P/8 w - - 0 30
4r1k1/1p3pp1/p1p4p/3n4/3P4/P4N1P/1P3PP1/2R3K1 w - - 0 28
```
