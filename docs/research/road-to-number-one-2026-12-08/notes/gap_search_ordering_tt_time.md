# Around the pruning: ordering, histories, TT, quiescence, draws, eval scaling, time, SMP

Claude Fable 5.2, 2026-12-09; measurements completed and the text checked against them on 2026-12-14
(section 11; twenty of the cited commits and ten of the cited source lines were re-read that day and all
matched). ChessSI at `main` `cc5b7ba`; reference engines at their December 2026 heads in
the prepared clones (Stockfish `feb944e2`, PlentyChess `6e2cfc7`, Obsidian `720614a`, Stormphrax `788fcf7`,
Reckless `8d7d1dd`, Alexandria `bae8079`, Berserk `4dc442f`, Viridithas `976673b`). Companion to
`chesssi_search.md` ("search map"), `chesssi_profile.md` ("profile map") and `chesssi_history.md` ("history
map"). Pruning, reductions and extensions proper are another note's subject; they appear here only where they
depend on something in this one.

How to read it:

- **Code**: read from a source file at the cited line (reference engines: path inside the clone).
- **Recorded**: an SPRT result quoted from that engine's commit message: Elo, time control, bounds, games.
  "STC" is 8+0.08 or 10+0.1, "LTC" 40+0.4 or 60+0.6, as the commit says.
- **Measured here**: run for this note on the 4-core cloud Xeon, `-march=alderlake`, pinned to one core.
- **Estimate**: my judgement, marked as such.
- **Gain figures.** "Self-play" is what I expect an SPRT at 10+0.1 to show. "CCRL" is that figure times the
  measured carry-over from self-play to the CCRL-style gauntlet (0.36 to 0.46 since 11-01, history map 3.3);
  I use 0.5 for search changes and 0.6 to 0.7 for time management, which recorded equal or larger gains at long
  time controls in every engine that tested both. The structured output carries the CCRL figures.
- **Units.** 337 raw = 100 centipawns in ChessSI. PlentyChess: 224 = 100 cp (`evaluation.cpp:67`), so times
  1.50. Obsidian: 240 = 100 cp (`uci.cpp:291`), times 1.40. Stockfish: about 377 at middlegame material, times
  0.9. SEE thresholds are converted by pawn value (ChessSI 100, Obsidian 100, Stockfish 208).

Not reachable: pull-request texts (the GitHub API is not enabled for these repositories in this session).
PlentyChess and Stormphrax keep their results only there, so for those two this note has code, not figures.

## 0. The short version

1. **This area holds about +30 CCRL Elo (range +15 to +50), not the +170 to +200 still missing.** Nothing
   here is worth more than about +8 on the gauntlet by itself. Its second value is as a foundation: capture
   history, a ttPv bit, a TT move in quiescence and histories that carry information are what the pruning and
   reduction rules of the strong engines are built on, and three of ChessSI's "near zero" pruning tests
   depended on tables that were close to empty.
2. **The 79 points between 10+0.1 and CCRL-style are not a time-control weakness.** The history map already
   shows it is mostly the pool (against the one opponent of equal strength the performance moved by -4;
   against Stash 36 it moved by -52, so a real effect of up to a few tens of points is not excluded by two
   opponents). Measured here: the hash table is not under pressure in either setup, and (section 11.2)
   ChessSI's clock use wastes little at the long control. No search feature in this note explains a deficit at long time control. What long games do show is
   the missing *upside*: peers gain 4 to 7 Elo at 40+0.4 from each of three time-management steps ChessSI
   has not taken.
3. **Largest single items, both retries of tests that were stopped before they could say anything**: node-based
   time management (two runs stopped at 2,420 and 1,700 games; Obsidian +10.3, Reckless +17.6, Alexandria
   +19.8 on first introduction) and the TT in quiescence with the static eval stored (15,000 games under the
   faulty resign rule on a one-entry table; the bucket is already prefetched for every quiescence move today
   and never read).
4. **Quiescence is where ChessSI is furthest from every peer**: no TT, stand pat while in check, no evasions,
   no mate score, no futility, bishop-takes-defended-knight never searched. All five engines read do all six.
   The check extension at every node, which no peer has any more, is what hides the missing evasions.
5. **Keeping the butterfly history between moves is not an ordering gain; it is an LMR change.** Measured here
   on 1,500 game positions at depth 13: keeping the table cuts nodes by 5.5% (± 1.0), but with the history term
   taken out of LMR the same change is +0.2% (± 1.4), nothing. Keeping it halved, the form of two of the three
   failed tries, is also nothing (+0.7% ± 1.3). The three tries (all before the LMR term existed) were testing
   an effect of zero. It should be retested, as a reduction change, after the LMR lookup bug is fixed.
6. **Killers and counter moves**: Stockfish, Reckless and Stormphrax removed killers as non-regressions;
   PlentyChess, Obsidian and Alexandria keep one killer and a counter move. Nobody keeps two killers.
   Measured here: ChessSI's trees are no larger with one killer (-1.5% ± 1.1) or with none (-0.9% ± 1.2), so
   "one killer" is a ready `[-5, 0]` simplification test today.
6b. **Tree size is a weak instrument for the rest.** On the same 1,500 positions a minimal capture history
   (-1.1% ± 1.3) and continuation history at ply 4 (+0.3% ± 1.2) did not move the node count; a 300-position
   run had suggested -4.5% and -3.2%, which was noise. Their case rests on the peers' game results, not on
   anything measured here.
7. **Histories are thin compared with every peer**: one butterfly table and two continuation plies, bonus equal
   to malus, updates only when a quiet move cuts. Peers add capture history, pawn history, threat-indexed
   butterfly, continuation plies 4 and 6, updates from the static-eval difference, after LMR re-searches and
   on fail lows. Each recorded +2 to +5 at STC and +1 to +5 at LTC; they are small tests individually and are
   the natural work for the GPU's fixed-node matches, which agreed with CPU results for ordering changes.
8. **Three cheap evaluation post-processing steps are absent and universal**: material scaling (Alexandria
   +11.5 at STC in 2023), fifty-move scaling (+2.6), upcoming-repetition detection (+2.8).
9. **Lazy SMP changes are worth nothing for the goal** (CCRL Blitz is one thread) and are listed only for
   completeness.

## 1. Ranked list

Ranked by expected Elo per unit of test compute. A test's cost falls with the square of the effect, so a +8
idea costs about a tenth of a +2.5 idea; items are therefore ordered mostly by expected size, then by code
size. "Tests" counts SPRTs at `[0, 10]`, 10+0.1.

| # | Change | Self-play (est.) | CCRL (est.) | Code | Tests | Section |
| ---: | --- | --- | --- | --- | ---: | --- |
| 1 | Node-fraction time management (retry) | +5 to +12 | +3 to +8 | 25 lines | 1 | 9.1 |
| 2 | Static eval in the TT, then TT probe and store in quiescence (retry) | +5 to +12 | +2 to +6 | 120 lines | 2 | 5.1, 6.1 |
| 3 | Material scaling of the evaluation | +2 to +8 | +1 to +4 | 8 lines | 1 | 8.1 |
| 4 | Quiescence in check: no stand pat, evasions, mate score; then remove the check extension | +3 to +8 | +1 to +4 | 40 lines | 2 | 6.2 |
| 5 | Capture history in the form the peers use (retry) | +2 to +7 | +1 to +3 | 40 lines | 1 | 3.2 |
| 6 | Quiescence futility in the SEE form (retry), SEE margin -30, good-capture threshold | +2 to +6 | +1 to +3 | 15 lines | 2 | 6.3, 3.6 |
| 7 | Hard limit as a share of the clock, calmer stability and score factors, partial iteration kept | +2 to +6 | +1 to +4 | 30 lines | 2 | 9.2 |
| 8 | Staged move picker with quiets skipped once late-move pruning starts | +4 to +8 | +1 to +3 | 200 lines | 1 | 3.1 |
| 9 | History set: continuation plies 4 and 6, pawn history, threat-indexed butterfly, eval-difference update, update after LMR re-search, fail-low bonus, separate malus | +8 to +20 in all | +4 to +10 | 15 to 40 lines each | 7 | 3.3-3.5 |
| 10 | Upcoming-repetition detection (cuckoo tables) | +1 to +4 | +1 to +3 | 70 lines | 1 | 7.1 |
| 11 | TT rules: cutoff depth for fail highs, fifty-move guard, keep a deeper same-key entry, ttPv bit | +1 to +4 | +0.5 to +2 | 30 lines | 2-3 | 5.2 |
| 12 | Fifty-move scaling of the evaluation | +1 to +3 | +0.5 to +1.5 | 2 lines | 1 | 8.2 |
| 13 | Continuation correction history in the Stockfish form (retry); correction size in margins | +1 to +4 | +0.5 to +2 | 40 lines | 1-2 | 4 |
| 14 | Butterfly history kept between moves (retry, as an LMR change) | -3 to +5 | -1 to +2 | 6 lines | 1 | 3.7 |
| 15 | Mate distance pruning, insufficient material, draw test before quiescence | 0 to +1 | 0 to +0.5 | 15 lines | 0-1 | 7.2 |
| 16 | One killer instead of two (simplification, `[-5, 0]`) | -1 to +3 | 0 to +1 | 1 line | 1 | 3.8 |
| 17 | Lazy SMP: shared correction and continuation history, thread voting, helper depth offsets | 0 at one thread | 0 | 80 lines | n/a | 10 |

Sum of the midpoints, items 1 to 15: about +60 self-play, about +30 CCRL. Items 9, 11, 12, 13 and 15 are each
under the owner's 3 Elo line and belong on the GPU fixed-node queue or behind larger work.

## 2. What ChessSI does that the strong engines do not

Each is either a possible mistake or a simplification the peers measured.

| ChessSI today (search map) | Peers | Recorded evidence |
| --- | --- | --- |
| +1 ply for every node in check, at node entry (1.9) | None of the five has an unconditional check extension. Stockfish removed it in `96837bc4` (2024-02-07); no `givesCheck` extension in `PlentyChess/src/search.cpp` or `Obsidian/src/search.cpp`; Stormphrax uses the check only in LMR (`search.cpp:1172`) | Obsidian `f1c97ab` "Do less check extension" +7.33 ± 4.79 (10+0.1, 9,718 games); Alexandria `5024957` "Yeet check extension" +4.03 ± 4.60 (8+0.08, `[-3, 1]`, 10,596); Reckless `87abfeb` removed it at -0.26 ± 1.49 (`[-4, 0]`, 58,032); Stormphrax `423fff1` |
| Stand pat in quiescence while in check (1.11) | No stand pat, all evasions, mate score: `PlentyChess/src/search.cpp:479-486, 590`; `Stockfish/src/search.cpp:1783`; `Obsidian/src/search.cpp:535` | Alexandria `191f9f5` +3.07 ± 2.37 (8+0.08, 39,872) |
| Butterfly history and killers zeroed at every `go`; continuation history halved at every `go` (1.5) | All tables last the game, no decay: `Stockfish/src/search.cpp:742-762` (cleared only in `Worker::clear`), `PlentyChess/src/thread.cpp:70-71`, `Obsidian/src/search.cpp:138-154`, `Stormphrax/src/search.cpp:67-78`, `Alexandria/src/history.cpp:242-251` | None recorded for the choice itself; see 3.7 for what it does in ChessSI |
| Two killers (1.4) | One killer plus a counter move (PlentyChess `search.cpp:1239-1244`, Obsidian `search.cpp:1190-1194`, Alexandria `ce99c6b`) or none (Stockfish, Reckless, Stormphrax) | Stockfish `2343f71f`, `985b9fd7`, `a45c2bc3` (2024-07, STC and LTC non-regression `<-1.75, 0.25>`); Reckless `342880a` +0.50 ± 1.61 (`[-3, 0]`, 47,676); Obsidian `b6592ae` "Use only one killer" +3.05 ± 2.99; Stormphrax `5d88480` (2026-05) |
| History bonus = malus, one formula for all tables, only when a quiet move cuts (1.5) | Separate bonus and malus per table; captures updated on every cutoff; fail lows reward the previous move | 3.2 to 3.5 |
| SEE threshold 0 with knight 320, bishop 330: bishop takes defended knight is a losing capture (4.3) | Negative thresholds: quiescence -74 at pawn 208 (`Stockfish/src/search.cpp:1882`), -62 (PlentyChess `search.cpp:59`), -32 (Obsidian `search.cpp:60`); ordering `see_ge(m, -score/18)` (`Stockfish/src/movepick.cpp:305`), `-score/32` (`Obsidian/src/movepick.cpp:158`) | Alexandria `6f389ec` "Add a fixed component to the SEE threshold" +2.89 ± 2.02 (40+0.4, 26,960); Obsidian `32af574` +3.91 ± 4.53 |
| Soft limit doubles on a 30 cp drop between two iterations and halves on a 30 cp rise; 2.5 times after any best-move change (1.14) | Factors between about 0.7 and 1.7 each: Obsidian score factor clamped to 0.81-1.50, stability 1.07-1.71 (`search.cpp:1459-1470`, `:1265-1276`); Reckless score 0.72-1.40, PV stability 0.72-1.29 (`search.rs:245-262`) | Berserk `411e4b8` removed the effect of rising scores at -0.16 ± 1.62 (10+0.1) and -0.17 ± 2.49 (60+0.6) |
| Hard limit = 3 times the base soft limit, about 14% of the clock at move 1 (1.14) | 73 to 81% of the remaining clock: `Obsidian/src/timeman.cpp:33` (0.8), `Reckless/src/time.rs:31-33` (0.7281), `Stockfish/src/timeman.cpp:160-162` (0.8097, or 3.1 to 6.9 times the optimum), `Stormphrax/src/limit.cpp:42` | Alexandria `fcbc8c9` "use maxtime bound as the hardtime bound" +4.26 ± 2.62 (8+0.08), +5.84 ± 3.06 (40+0.4) |
| A stopped iteration is discarded even when a new best root move was completed in it (1.2) | The best fully searched root move of the stopped iteration is played (Stockfish root-move list) | none found; measured here (11.2) it concerns 1 to 2.5% of the time, so it is worth under 1 Elo |
| Drops into quiescence before the draw test; quiescence detects no draws (1.11, 1.12) | Draw and upcoming-repetition tests in quiescence too: `Obsidian/src/search.cpp:487`, `Stockfish/src/search.cpp:1730` | Obsidian `60f24b8` "Use cuckoo in qsearch" +1.90 ± 2.41 |
| A same-key TT store always overwrites (1.3) | Keeps the deeper entry unless the new one is exact, 4 plies shallower at most, or the old one is aged: `Stockfish/src/tt.cpp:127-128`; PlentyChess `tt.cpp:5-6` offsets | Obsidian `a134514` "Improve TT strategy" +8.93 ± 7.51 (2023, weak engine) |
| Helper threads have no continuation history; nothing but the TT is shared (1.15) | Section 10 | Section 10 |
| Reverse futility runs `has_legal_move()` on every cutoff (1.7) | Nobody tests for stalemate there | not in scope; noted for the pruning note |

Things ChessSI does that are standard and should stay: no TT cutoffs at PV nodes, 4-entry buckets, TT score as
eval for pruning, five correction tables (Reckless later removed minor and major as non-regressions at LTC,
`b0ceb62` +0.05 ± 1.10 and `0a79b82` +0.44 ± 1.45, so these two are optional, not missing).

## 3. Move ordering and histories

### 3.1 Staged move picking

- **Peers (code).** TT move first without generating anything, then captures, then quiets, then bad captures:
  `Stockfish/src/movepick.cpp:303-348`; `Stormphrax/src/movepick.h:31-50` (separate stage lists for
  quiescence, evasions and ProbCut); `PlentyChess/src/move.cpp:230-400`. PlentyChess tells the picker to stop
  producing quiets the moment late-move or futility pruning triggers (`search.cpp:966`, `:979`
  `movegen.skipQuietMoves()`).
- **ChessSI.** Everything generated and scored up front (search map 1.4, 4.9). Profile map: generation, scoring
  and picking are 15.5% of the time plus 2% SEE inside scoring; 8.1 moves scored and 3.45 picked per node for
  0.8 searched; 45% of generating nodes cut on the first move; `quiet_gives_check` runs 2.2 times a node as the
  last test before a quiet is skipped (4.75% of the time).
- **Recorded.** Obsidian `0d344ec` staged generation +4.50 ± 3.80 (8+0.08, 16,124), `e4ca4b5` fully staged
  +2.81 ± 4.23, `d5cd2e2` staged in quiescence +4.80 ± 5.00 (`[-3, 1]`). Alexandria `1f29648` TT-move stage
  +2.53 ± 2.04 (53,344), `b0e3396` fully staged +7.69 ± 4.90 (9,132). All at STC; it is a speed gain.
- **Expected.** 6 to 10% faster (profile map section 8, estimate): +4 to +8 self-play, +1 to +3 CCRL (speed
  carries worst).
- **Size, dependencies.** About 200 lines: a picker object, a quiet-only generator, a pseudo-legality test for
  the TT move (needed anyway once TT keys shrink, 5.1). Do it after capture history so the capture stage is
  written once.
- **First experiment.** Stages TT move, captures with SEE at pick time (not at scoring time), killers, quiets,
  bad captures; `skipQuiets` set when LMP triggers, with checking quiets still exempt (they passed their own
  test at +7.4). Two tests if split: TT-move stage alone (30 lines, exact search, bench unchanged, accept on
  speed), then the rest.
- **Risk.** Not exact: quiet scores are computed after the captures' subtrees have changed the history tables.
  A picker bug is silent; perft does not cover it. Compare fixed-depth node counts against a reference
  implementation that scores at the same moment.

### 3.2 Capture history (retry)

- **Peers (code).** `[piece][to][captured type]`, limit 10,692: `Stockfish/src/history.h:133-136`; ordering
  score `capture history + 7 * PieceValue[captured]` (`movepick.cpp:223`); updated on every beta cutoff, bonus
  for a capture that cut, malus for every capture tried before the best move whether the best move was a
  capture or a quiet (`search.cpp:2055` on). PlentyChess `[side][piece][to][captured]`
  (`history.h:58`, `history.cpp:295-327`, bonus `min(21 + 112 * depth, 1422)`, malus
  `min(86 + 262 * depth, 1598)`, each times the number of times the move was searched). Berserk and Stormphrax
  add a "target square defended" dimension. Its users beyond ordering: the good-capture SEE threshold, LMR for
  captures, SEE-pruning margins, capture futility.
- **ChessSI.** None; MVV-LVA only (search map 1.4). Two tries: a tiebreak-only version with a promotion bug
  (-2.2 ± 4.8, 6,000 games) and a quarter-weight version stopped at 3,598 games (-0.48 ± 5.99); both under the
  faulty resign rule (history map 2.2).
- **Recorded.** Obsidian `d4e359e` +3.07 ± 3.07 (8+0.08, 23,680), `398ab41` captured-piece dimension
  +6.64 ± 4.95; Alexandria `b83a0eb` +8.71 ± 4.67 (8+0.08, 10,208), `9a63eeb` in LMR +2.80 ± 2.22; Reckless
  `39f824f` "Replace LVA with noisy history" +5.97 ± 4.29; Berserk `f6b2606` +6.66 ± 4.99 STC and
  +2.48 ± 2.42 at 40+0.4; `2a59dac` defended dimension +3.72 ± 2.73 STC and +2.15 ± 1.73 at 30+0.3 (70,920).
- **Measured here.** A minimal version (table `[piece][to][captured]`, same bonus formula as quiets, score
  `MVV-LVA * 10 + entry / 8`, kept for the game) changed nodes to depth 13 on 1,500 game positions by
  -1.1% ± 1.3 (section 11): no measurable effect on tree size. (A first run on 300 positions showed -4.5% ± 3.4,
  which the larger run did not confirm.) With an entry capped at 16,384 / 8 = 2,048 against victim steps of
  1,000 to 4,000 this version, like the two tested in games, can barely reorder; that is the argument for the
  larger weight below, not evidence that it works.
- **Expected.** +2 to +7 self-play, +1 to +3 CCRL for ordering alone. It also unlocks capture LMR and the
  capture-history SEE margins, which belong to the pruning note.
- **Size.** 40 lines.
- **First experiment.** `int16 capHist[12][64][6]`, cleared on `ucinewgame` only; ordering
  `7 * SeeValue[captured] + capHist` for good captures (so the table can reorder knight against bishop and
  pawn against minor, which a quarter weight could not); gravity limit 10,692; bonus `min(110 * depth, 1400)`,
  malus `min(260 * depth, 1600)` applied to all captures tried when any move cuts; promotions and en passant
  indexed as pawn captures (PlentyChess `history.cpp:295-306`).
- **Risk.** Two prior inconclusive tests; the difference this time is the weight, the malus on quiet cutoffs
  and the test setup. If it is +3 it needs about 10,000 games.

### 3.3 Continuation history at plies 4 and 6, pawn history, threat-indexed butterfly

| Table | Peers (code) | Recorded | ChessSI |
| --- | --- | --- | --- |
| Continuation plies 4 and 6 (and 3 at quarter weight) | Stockfish reads 1, 2, 3, 4, 6 (`movepick.cpp:201-205`); PlentyChess reads 1, 2, 4, 6 at half (`history.cpp:250-270`) and writes 1, 2, 3 at a quarter, 4, 6 at half (`:272-287`) | Alexandria `77ef3ad` 4 plies +2.81 ± 2.23 (8+0.08); `73ed7b3` 6 plies +1.16 ± 0.90 (40+0.4, 132,050); Obsidian `7b084c5` ss-4 +4.12 ± 3.69, `1ccf067` 6 plies +1.93 ± 2.75 | plies 1 and 2 (1.5) |
| Pawn history `[pawn key][piece][to]` | Stockfish 8,192 entries (`history.h:38`, `:154`); PlentyChess 8,192 (`history.h:15`, `:59`); Reckless 512 (`history.rs:108-117`) | Alexandria `09e38cc` +3.50 ± 2.35 STC, +1.86 ± 1.76 LTC (35,314); Reckless `901ad7a` +4.43 ± 2.75 STC, +2.13 ± 1.65 LTC; Obsidian `06d7965` +3.69 ± 2.06 (10+0.1) | absent |
| Butterfly indexed by "from attacked" and "to attacked" | PlentyChess `quietHistory[2][64][2][64][2]` (`history.h:66`, `history.cpp:230-233`); Reckless `[2][2][2]` by 64 by 64 (`history.rs:82-84`); Stormphrax `02a0d29`; Viridithas `c8a3abc` | Berserk `6df0179` +8.82 ± 5.94 STC, +4.72 ± 3.44 at 40+0.4 (16,784), `716b009` +3.34 STC, +2.62 ± 2.11 LTC (46,216); Reckless `065f473` +2.99 ± 3.76 STC, +8.81 ± 5.60 at 20+0.2 | `[side][from][to]` |

- **Measured here.** Adding ply 4 at full weight to ordering and updates changed nodes to depth 13 by
  +0.3% ± 1.2 on 1,500 game positions (section 11): nothing. (The first 300-position run showed -3.2% ± 3.7.)
  Peers read plies 4 and 6 at half weight and write them at half; a full-weight term may simply add as much
  noise as signal.
- **Expected.** Each +1.5 to +4 self-play. Threat indexing needs the enemy attack map once per node; ChessSI
  already computes threats for its network at each evaluation, but not as a bitboard the search can read
  (about 1 to 2% of time to build one; `quiet_gives_check` from per-node data, profile map E2, pays for it).
- **First experiments (one test each, GPU fixed-node if the port has the table).** (a) `ContBacks = {1, 2, 4}`
  for ordering and updates, LMR term unchanged. (b) `int16 pawnHist[8192][12][64]` keyed by the pawn hash the
  correction history already computes, same bonus, added to the quiet score. (c)
  `history[2][2][2][64][64]` with the two bits from an "attacked by the enemy" bitboard.
- **Risk.** Each is near the 3 Elo line; at `[0, 10]` they will often end inconclusive. The quiet score's band
  (below killers at 70,000) must be widened as terms are added.

### 3.4 History bonus and malus formulas

- **Peers (code).** Stockfish: bonus `min(133 * depth - 85, 1379) + 378 * (best == ttMove)`, malus
  `min(968 * depth - 235, 2244)` (`search.cpp:2032-2034`), then a different fraction per table (903/1024
  butterfly, 795/1024 continuation, 1423/1024 capture). PlentyChess: six separately tuned pairs
  (`history.cpp:12-41`): quiet bonus `min(139 + 269 d, 2083)`, quiet malus `min(108 + 209 d, 1627)`,
  continuation bonus `min(-87 + 134 d, 1868)`, continuation malus `min(109 + 259 d, 860)`, pawn and capture
  pairs; all multiplied by how many times the move was searched at this node, and the depth is raised by one
  when the node's eval was at or below alpha and again when the score beat beta by a margin
  (`search.cpp:1236`). The continuation update uses one shared base, the sum of the plies, for gravity
  (`history.cpp:274`), limit 32,000.
- **ChessSI.** `min(300 * depth - 250, 1600)` for bonus and malus alike, limit 16,384 for every table (1.5).
  Ten maximum updates saturate an entry.
- **Recorded.** Stormphrax `06d5691`, `8ef84e6` (no figures); Alexandria `5cacfb2` "Scale conthist penalty with
  depth" +2.19 ± 1.70 STC, +3.09 ± 2.12 LTC; Reckless `8e2354c`, `30fad89` +1.62 ± 1.27.
- **Expected.** +1 to +4 self-play from separate constants, by tuning rather than by hand.
- **First experiment.** Make bonus and malus separate PARAMs per table (six numbers), add them to the next
  SPSA run. No hand test.

### 3.5 Updates that ChessSI never makes

| Update | Peers (code) | Recorded | First experiment for ChessSI |
| --- | --- | --- | --- |
| Butterfly entry of the *previous* move from the change in static eval | PlentyChess `search.cpp:773-777`: `bonus = clamp(-242 * (eval + prevEval) / 10, -428, 6393) + 163`; Stockfish `search.cpp:1036-1039` (`evalDiff * 10`, also into pawn history) | Obsidian `d5f3e45` +2.96 ± 1.80, `10fb2d5` +4.17 ± 2.79 (10+0.1); Reckless `16e90b6` +3.64 ± 2.66, `618deb7` +1.85 ± 1.48 | After the static eval, if the previous move was quiet and neither node is in check: `bonus = clamp(-16 * (staticEval + evalStack[ply-1]), -430, 6400) + 160` into the previous move's butterfly entry (PlentyChess's -24.2 per unit divided by 1.5 for the unit change) |
| Continuation history after an LMR re-search | Stockfish `search.cpp:1461-1462`; Alexandria; Obsidian | Alexandria `8894e74` +5.49 ± 3.54 (8+0.08, 17,344); Obsidian `52b7a82` +1.84 ± 1.90 | When the full-depth re-search after LMR comes back, `bonus` to the move's continuation entries if `score > alpha`, malus otherwise, size `min(300 * depth - 250, 1600)` |
| Bonus for the previous quiet move when this node fails low | Stockfish `search.cpp:1647-1668` (scaled by depth, the previous move's number, both evals) | Reckless `51b7617` +3.87 ± 2.80, `84ca304` +1.73 STC, +5.22 ± 2.94 LTC (12,774); Stormphrax `5b6c6d7` | At a fail low with no best move, if the previous move was quiet: `update_history` for it at `ply - 1` with `min(150 * depth - 80, 1200)` scaled up when it was a late move (`moveNumber > 8`) |
| Quiet-history bonus for the TT move on a TT cutoff | Stockfish `search.cpp:934` (`142 * depth`) | Reckless `c5af2ce` +2.28 ± 1.75, later removed at +0.80 ± 1.68 (`38e4a95`) | low priority |
| Direct-check bonus in quiet ordering | Stockfish `movepick.cpp:247-248`: +16,384 when the target is a checking square and `see_ge(m, -75)`; Reckless caches checking squares | Reckless `350fc25` +3.13 ± 2.15 STC, +5.09 ± 2.84 LTC (13,042) | With per-node checking squares (profile map E2, an exact 3% speedup on its own): +16,384 to a quiet that gives a direct check and passes `see_ge(m, -40)` |
| Threat bonus: moving an attacked piece away, not moving into an attack by a lesser piece | Stockfish `movepick.cpp:183-241`; Obsidian `movepick.cpp:77-91` (32,768 for a queen from a rook's attack, 16,384 for rook from minor and minor from pawn) | Reckless `e034a35` +1.97 STC, +2.10 LTC; `fd0a3d1` +2.45, +3.66 LTC | needs the attack bitboards of 3.3 (c); test with it |

Each is +1.5 to +4 self-play (estimate), about 15 lines, one test; the check bonus and the fail-low bonus have
the best long-time-control records.

### 3.6 Good and bad captures; quiet checks

ChessSI calls a capture bad when `see_ge(m, 0)` fails, with knight 320 and bishop 330, so bishop takes defended
knight goes after every quiet move and is never searched in quiescence: 6.3% of all quiescence SEE skips
(search map 3). Peers accept it everywhere (section 2 table).

- **Measured here.** Setting the SEE value of a knight to 330 (so the exchange is even) changed nodes to depth
  13 by +2.6% ± 1.5 on 1,500 game positions (and -2.2% ± 2.5 on the first 300, +6.3% on `bench 13`). The tree
  grows a little, as it must when quiescence searches more captures; whether the extra captures pay is a
  question only games answer. The measurement neither supports nor contradicts a gain.
- **First experiment.** `see_ge(m, -30)` in quiescence (so bishop for knight is searched and a lost pawn is
  not); in ordering `see_ge(m, -30)` as the good-capture test; later, with capture history,
  `see_ge(m, -score / 18)`. Expected +0 to +4 self-play. Tiny; run it together with nothing else, as a
  `[0, 10]` test capped at 8,000 games, or on the GPU.

### 3.7 History kept between moves (retry, but as a reduction change)

- **Peers.** All keep every table for the whole game and never decay it (section 2 table). Stockfish even
  starts the tables at tuned non-zero values (`search.cpp:743-762`: butterfly -5, capture -731, continuation
  -553) and resets only the five-ply low-ply table at each move (`:336`).
- **ChessSI.** Butterfly zeroed, continuation halved, at every `go`. Kept-table tests: -9.9 ± 18.5 (600 games),
  +0.7 ± 2.7 (19,978, at a time when the bonus was near zero), -3.27 ± 5.85 (3,616, stopped). All three ran
  before 2026-11-30, when LMR had no history term.
- **Measured here** (section 11; consecutive game positions, TT kept as in a game; the second pair of columns
  is the larger and decisive run, with the standard error over its 50 games):

  | Build (all with the LMR lookup read before the move) | 300 positions, depth 14 | vs its reference | 1,500 positions, depth 13 | vs its reference |
  | --- | ---: | ---: | ---: | ---: |
  | Reference | 59,996,837 | | 174,034,493 | |
  | Butterfly kept | 55,607,368 | -7.3% | 164,470,229 | -5.5% ± 1.0 |
  | Butterfly kept and halved | 58,325,926 | -2.8% | 175,193,037 | +0.7% ± 1.3 |
  | Reference without the history term in LMR | 58,592,466 | | 175,317,235 | |
  | Butterfly kept, without the history term in LMR | 58,133,671 | -0.8% | 175,681,208 | +0.2% ± 1.4 |

  So as *ordering*, a kept table does not change the tree at this depth, which is why three tests found
  nothing: the search refills a 16 KB table within the first few thousand nodes. All of the 5.5% comes
  through `r -= qh / 8192`: with a warm table the term acts from the first iteration, and (search map 4.2) 96%
  of its non-zero cases raise the reduction. A halved table loses the effect because the term needs a combined
  8,192 and a halved entry starts at 8,192 at most.
- **What follows.** Keeping the table is today a way of reducing more, with the sign of the Elo unknown. It
  should not be retested before the out-of-bounds LMR lookup is fixed, and then as "kept table and LMR divisor
  retuned together" in an SPSA run, not as an ordering patch. Expected -3 to +5 self-play.
- **Why peers gain from it and ChessSI did not**: their pruning reads the tables (history pruning, history in
  futility and LMP margins, capture-history margins), so a cold table costs them pruning for the first
  iterations of every move. ChessSI's only reader was ordering.

### 3.8 Killers and counter moves

Evidence is in the section 2 table. The engines that removed killers did so after their history stack had
pawn history, four to five continuation plies and threat indexing; the removals were non-regressions, not
gains. PlentyChess, the strongest of the non-Stockfish engines here, still has one killer and a counter move
(`search.cpp:1239-1244`, `move.cpp:230-231`).

**Measured here** (section 11, 1,500 game positions, depth 13): with only the first killer kept the tree is
-1.5% ± 1.1 the size, with no killers at all -0.9% ± 1.2. Killers passed at +43.5 on 2026-10-21, before any
history table existed; today the continuation history does their work. Tree size is not Elo, but nothing
here says the second killer earns its place. For ChessSI: test "one killer" now as a `[-5, 0]` simplification
(a one-line change; Obsidian gained +3.05 ± 2.99 from it), "no killers" after the history set of 3.3 to 3.5
is in, and a counter move only if someone wants a cheap try (Obsidian +11.63 ± 9.51 in 2023, Alexandria
`9f9fa6f` +3.71 ± 2.74; both on much weaker engines).

## 4. Correction history

| Engine | Tables | Entries each | Limit, bonus | Weights and extras | Where |
| --- | --- | --- | --- | --- | --- |
| ChessSI | pawn, non-pawn white and black, minor, major | 16,384 x 2 sides | limit 1,024; `clamp(diff * depth / 4, -256, 256)` | 1, 1/2, 1/2, 1/2, 1/2 over 16 | search map 1.6 |
| Stockfish | pawn (split by queens on board), minor, non-pawn white and black, continuation at plies 2, 4, 6 | 131,072 shared across threads | limit 1,024; `clamp(diff * depth * (12 or 19) / 128, -256, 256)`, the 19 for fail lows without a best move; per-table fractions 128/128, 144/128, 179/128, 124-32/128 | 14,120, 9,650, 12,401 x 2, 8,335, 8,337, 6,237 over 131,072 | `history.h:38-41`, `search.cpp:95-140`, `:1697-1705` |
| PlentyChess | pawn, non-pawn x 2, minor, major, continuation at plies 1, 2, 4 indexed also by threats | 16,384, shared, atomic | limit 1,024; `clamp(diff * depth * 118 / 1024, -256, 256)`; 177 after multi-cut | 6,252, 5,916, 4,109, 2,627, 6,019 over 65,536 | `history.h:16-24`, `history.cpp:44-48`, `:152-227`, `search.cpp:1284-1285` |
| Stormphrax | pawn, non-pawn x 2, major, continuation | 16,384 | limit 1,024, max bonus 256 | | `correction.h:45-73` |
| Reckless | pawn, non-pawn x 2, continuation; minor and major removed in 2026 | 65,536, shared, bucketed by half-move clock | limit 14,605 | size of the correction used in RFP, futility and LMR | `history.rs:159-217`, `search.rs:556`, `:810`, `:865`, `:943` |
| Viridithas | pawn, non-pawn, minor, major, continuation | 16,384 | limit 1,024 | | `historytable.rs:27-28`, `:279` |

ChessSI's set is complete apart from the continuation table, and its rules match (same update condition as
`PlentyChess/src/search.cpp:1284`). What differs:

1. **Continuation correction history.** Failed here once in one form, -1.78 ± 5.37 after 4,294 games, an
   interval that still reaches +3.6. Recorded: Obsidian `a5219f6` +2.82 ± 1.77 (10+0.1, 38,474); Alexandria
   `6d072d4` +2.58 ± 1.92 STC and +5.46 ± 3.02 at 40+0.4, `9689a64` four plies +2.72 ± 1.96; Berserk `bf918b5`
   +2.44 ± 1.63 STC, +0.90 ± 0.76 at 60+0.6 (192,424); Reckless `be94e64` +6.90 ± 4.47. Retry form
   (Stockfish, `search.cpp:104-108`, `:134-139`): table `[piece][to]` of the move two plies back, indexed by
   `[piece][to]` of the last move, read with weight about 0.6 of the pawn table's, updated with 124/128 of the
   bonus; skip after a null move. Expected +1 to +4 self-play; needs about 10,000 games.
2. **The correction's size as a signal.** Reckless adds `|correction|` to RFP and futility margins and takes it
   off reductions; Obsidian `e144325` "Use complexity in LMR" +2.51 ± 1.94; Alexandria `7de97e7` +2.14 ± 1.67
   STC, +2.63 ± 1.92 LTC. Pruning note's subject; ChessSI has the value at hand.
3. **Weights.** Only `CorrMinor` and `CorrMajor` are PARAMs. Add the pawn and non-pawn weights and the bonus
   divisor to the SPSA set. Stockfish's asymmetric bonus (`7a7c033a`, 2025-10) is a tuning-level change.
4. **Cost.** 5.0% of time goes to recomputing five hashes per evaluation (profile map 7.3); keys kept
   incrementally are an exact 2 to 3% speedup and are in the profile map's list.

## 5. Transposition table

### 5.1 Static eval in the entry (and the layout that makes room)

- **Peers (code).** Every engine stores the raw static eval and a ttPv bit. Entry layouts: Stockfish 10 bytes,
  3 per 32-byte cluster, 21-bit keys packed in a cluster word (`tt.cpp:62-108`); Stormphrax 10 bytes, 3 per 32
  (`ttable.h:83-136`, 16-bit key); PlentyChess 12 bytes, 5 per 64 (`tt.h:32-58`, 16-bit key, plus a fifty-move
  byte); Obsidian 16-bit key (`tt.h:25-27`). On a miss they store an eval-only entry at once
  (`PlentyChess/src/search.cpp:757-760`, `:497-499`; Obsidian `997246d`), and they store the *uncorrected* eval and
  re-apply correction history on a hit (`Stockfish/src/search.cpp:902`, `:1695`).
- **ChessSI.** 16 bytes, 8 of them the key, no eval, no ttPv bit (search map 1.3). 0.90 to 0.94 network
  evaluations per node; 26 to 30% of them repeat a position seen within reach of a 2^20-entry cache (profile
  map section 3). The threat stream and output layer, which a stored eval saves, are 21% of the time; the
  accumulator update is not saved without lazy updates.
- **Recorded.** Alexandria `aef4819` "Store static eval in the TT" +3.92 ± 3.16 (8+0.08, 22,872), `f653f03`
  "Save static eval for non TT hits in qsearch" +1.90 ± 1.50 (54,578); Obsidian `997246d` "Quickly save
  evaluation in TT" +3.28 ± 3.02 (8+0.08) and +3.86 ± 3.34 (2 threads).
- **Is the hash table too small to matter?** Estimate from the profile's counts: at CCRL-style conditions
  (about 3.7 s a move, 1.1M nodes/s, 0.2 stores per node) a move writes about 0.8M entries into 8.4M (Hash
  128); in SPRTs about 0.09M into 1.05M (Hash 16). The search map measured 0.9% of stores dropped at 4M nodes
  with Hash 16. Neither setup is under pressure, so shrinking the entry to fit six per bucket is worth little
  at blitz (estimate 0 to +2) and should not be the reason for the change. Room for the eval is.
- **Expected.** +2 to +5 self-play for the eval alone (2 to 4% faster in the main search, more once quiescence
  probes); it is the prerequisite of 6.1.
- **First experiment.** Keep 16-byte entries and four per bucket. Replace the 64-bit key by the *low* 32 bits
  (the bucket index already uses the high bits, `tt.h:42`), add `int16 eval` and one byte holding generation,
  bound and a ttPv bit. Store the uncorrected network output; on a hit with an eval, skip `NNUE::evaluate` and
  apply correction history as now; on a miss store an eval-only entry (depth -1, bound none) unless the bucket
  has no replaceable slot. Test as one `[0, 10]` SPRT; bench changes (eval-only stores change replacement).
- **Risk.** With 32-bit keys a wrong TT move becomes possible about once in 10^9 probes per bucket slot;
  `do_move` already rejects illegal moves, but a pseudo-illegal move (no piece on the from-square) must be
  screened before `do_move`. The earlier evaluation-cache test was slower because it added a second table and a
  second cache miss; this adds neither.

### 5.2 Rules around the probe and the store

| Rule | Peers (code) | Recorded | ChessSI | First experiment |
| --- | --- | --- | --- | --- |
| Cutoff depth | Stockfish `search.cpp:923`: `ttDepth > depth - (ttValue <= beta)`, one ply more for fail highs; PlentyChess `search.cpp:679`: `ttDepth >= depth - 0.44 + 1.22 * (ttValue >= beta)` | Alexandria `aa6cab1` +2.30 ± 1.75 STC, +1.81 ± 1.44 LTC (52,818); Obsidian `56b56fd` +1.04 ± 1.19 | `ttDepth >= depth` for both | require `ttDepth > depth` when the cutoff is a fail high |
| Fifty-move guard | Stockfish `search.cpp:943` (`rule50 < 96`), Obsidian `search.cpp:749` (`< 90`); PlentyChess mixes a fifty-move bucket into the TT key (`search.cpp:657`, `5c8c8c7`) | none with figures | none; queue item 22 never tested | no cutoff when `rule50 >= 90`; `[-5, 0]`. Matters more without tablebases: long won endgames are where a stale TT score hides the fifty-move draw |
| Same-key replacement | Stockfish `tt.cpp:127-128` | Obsidian `a134514` +8.93 ± 7.51 (2023) | always overwrite; 8% of same-key stores replace a deeper entry (search map 3) | overwrite only if exact, or `depth + 4 > old depth`, or old generation |
| ttPv bit | `Stockfish/src/tt.cpp:72`, `Stormphrax/src/ttable.h:112`, `PlentyChess/src/tt.h:47` | Alexandria `25ad50e` "TTpv" +1.96 ± 1.56 (91,776); Stockfish's own comment values the LMR term at about 7 | absent | store it with 5.1; its users are in the pruning note |
| TT move kept when the new result has none | all | | done (`tt.cpp:25-29`) | |
| History for the TT move on a cutoff | Stockfish `search.cpp:934` | 3.5 | absent | low priority |
| Large pages | Obsidian `0fb4cb1` +26.39 ± 8.72 at Hash 1024 | | profile map E1: 3 to 21% faster with tables aligned on huge pages | exact; in the profile map's list |

Each rule is +0.5 to +2 self-play (estimate). The fifty-move guard is the one to do regardless.

## 6. Quiescence

Code read: `PlentyChess/src/search.cpp:430-600` in full; `Stockfish/src/search.cpp:1721-1941`;
`Obsidian/src/search.cpp:480-600`; `Stormphrax/src/movepick.h:38-45`.

| Feature | PlentyChess | Stockfish | Obsidian | ChessSI |
| --- | --- | --- | --- | --- |
| TT probe, cutoff at non-PV nodes on any matching bound | `:460-471` | `:1766` on | `:504-530` | none |
| Stand pat from the TT's eval, tightened by the TT score when its bound allows | `:487-494` | `:1786-1808` | `:538-545` | network every time |
| Eval-only store on a miss; bound store at the end with depth 0 | `:497-499`, `:598-599` | `:1819`, `:1941` | yes | none |
| In check: no stand pat, all evasions, mate score when none | `:479-486`, `:590` | `:1783` | `:535` | stands pat; captures only |
| Quiet evasions limited once one has been searched | `:528` | | `19554e1` | n/a |
| Futility: stand pat + margin <= alpha and the capture does not win material | `:501`, `:532`: margin 80 (= 120 raw), test `!SEE(move, 1)` | `:1826`, `:1870`: margin 316 (= about 285 raw), `see_ge(move, alpha - futilityBase)` | `:545`, `:585`: margin 156 (= 219 raw), `!seeGe(move, 1)` | none |
| SEE margin | `:537`: -62, and `break` since moves are sorted | `:1882`: -74 at pawn 208 | `:590`: -32 | 0 |
| Late-move cut: after two moves only promotions | `:540` | `:1856` | `e0c2b3a` | none |
| Stand-pat and fail-high return blended toward beta | `:504-506`, `:593-594` | `:1815`, `:1935` | `8078bb0` | fail-soft |
| Mate distance pruning | `:515-517` | `:844-845` (main search) | | none |
| Upcoming repetition, draws | `:619` (main search) | `:1730` | `:487` | none |

### 6.1 TT in quiescence (retry)

- **ChessSI's history.** Probe only: -19.7 ± 19.3 (600). Probe and store, first version: stopped as flawed (26%
  slower, deep entries overwritten). 2026-10-29: +0.7 ± 3.2 after 15,000 games, old setup, one-entry table, a
  trainer sharing the cores; it stood at +3.4 ± 3.8 after 10,840.
- **What has changed.** Four-entry buckets since 11-03; and the profile shows `do_move` prefetches the child's
  bucket for every quiescence move although nothing reads it, with the prefetch stall at 7.5% of all time, so
  the probe's memory cost is already being paid. A probe also removes repeated evaluations (37% of nodes are
  quiescence nodes and each evaluates).
- **Recorded.** Alexandria `f33becd` "Adjust Qsearch eval based on TT score" +5.50 ± 3.53 (8+0.08, 18,016);
  Stash +35.7 and +28.5 (history map, a much weaker engine); Obsidian `d6e8ce8` +0.81 ± 0.87 for one detail.
  No engine in the set has a recorded test of removing it; none is without it.
- **Expected.** +3 to +8 self-play on top of 5.1.
- **First experiment.** Probe at entry (after the node count). Non-PV: return the TT score when the bound
  matches (any depth). Stand pat = stored eval if present, else the network, corrected; if the TT score's bound
  allows, use it instead of the stand pat. TT move, if a capture or queen promotion, first. At the end store
  depth 0 with LOWER if `best >= beta` else UPPER, never overwriting a main-search entry of the current
  generation with depth >= 1 for another key unless it is the least valuable slot (the existing `worth` rule
  does this), and never downgrading a same-key entry with depth >= 1 (the rule of 5.2).
- **Risk.** The first attempt's flaw, shallow stores evicting deep entries, returns if the same-key rule is not
  in place; hashfull rises (about 0.5 to 0.6 stores per node instead of 0.2), still far from full at Hash 16
  and 10+0.1 (estimate 0.25M stores a move into 1.05M entries), but closer at 60+0.6 with Hash 16: run the
  long-time-control retest with Hash 64.

### 6.2 In check: evasions, mate score; then the check extension

- **ChessSI.** Stands pat in check in 1.9 to 3.2% of quiescence nodes (search map 3). Its only evasion test
  (-11.83 ± 8.36) ran on the PeSTO engine the day before the first network; the retest on PC2 was never
  logged.
- **Recorded.** Alexandria `191f9f5` "Don't do stand pat when in check, generate quiet check evasions in
  qsearch" +3.07 ± 2.37 (8+0.08, 39,872); Obsidian `19554e1` "After avoiding checkmate, visit at most one quiet
  in qsearch" +1.55 ± 1.66; PlentyChess `acadd21` (same rule, no figure).
- **First experiment (test A).** In quiescence, when in check: `best = -VALUE_INF`, generate all moves, captures
  first then quiets by history; once one quiet evasion has been searched and `best` is above the mated range,
  skip further quiets; no legal move returns `-VALUE_MATE + ply`. `in_check()` is recomputed from scratch in
  ChessSI, 0.3 extra attack tests per node, under 1% of time.
- **Then (test B, `[-5, 0]`).** Remove the unconditional `++depth` in check (`search.cpp:513-515`); at
  `depth <= 0` in check quiescence now handles it. Evidence in the section 2 table (four removals, +7.3 for
  "less" in Obsidian). A singular TT move that gives check currently gets its own +1 or +2 and the child's +1.
- **Expected.** A: +2 to +5 self-play. B: -2 to +7; together +3 to +8.
- **Risk.** B changes every depth-dependent constant's meaning slightly (nodes in check lose a ply); it may
  need the retune to show its value. A without B is safe.

### 6.3 Futility and the SEE margin (retry)

- **Why the 2026-12-07 test lost 47 Elo.** It added a piece value to the stand pat; the piece values are on
  the SEE scale and the eval on the raw scale, where a knight is about 1,100 (search map 4.5). The peers'
  form has no piece value in it: "stand pat plus a margin is still at or below alpha, and the capture does not
  win material by SEE".
- **Recorded.** Obsidian `84aa16d` +4.62 ± 4.90 (8+0.08, 9,020); Alexandria `9677940` +1.98 ± 1.59 (88,256);
  qsearch late-move cut Obsidian `e0c2b3a` +1.56 ± 1.24.
- **First experiment.** Not in check: `futility = standPat + 200` (raw; the peers' margins convert to 120, 219
  and 285); for each capture, `if (futility <= alpha && !see_ge(m, 1)) { best = max(best, futility); continue; }`;
  SEE skip threshold -30 instead of 0. One test for futility, one for the threshold.
- **Expected.** +2 to +6 self-play for both.

## 7. Draw handling

### 7.1 Upcoming repetition

- **Peers (code).** At every node, if `alpha < 0` and the side to move can reach an earlier position of the
  line in one move, `alpha` becomes the draw score and the node may cut: `Stockfish/src/search.cpp:785-790`,
  `PlentyChess/src/search.cpp:619-623`, `Obsidian/src/search.cpp:419`, `:487`, `:687`,
  `Stormphrax/src/cuckoo.cpp`. The test is a cuckoo-hash lookup of key differences (Stockfish
  `position.cpp`, `upcoming_repetition`).
- **ChessSI.** Absent (search map 1.12).
- **Recorded.** Alexandria `f8bb75d` +2.76 ± 2.61 (8+0.08, `[0, 3]`, 30,738); Obsidian `60f24b8` in quiescence
  +1.90 ± 2.41; Stormphrax `8e19e2d`, `1aa5e85` are fixes.
- **Expected.** +1 to +4 self-play. Carry-over should be at least 1: against the three opponents ChessSI
  loses to two to one, seeing a drawing repetition a ply earlier is worth more than in self-play (estimate).
- **Size.** 70 lines: two 8,192-entry tables built at start from the Zobrist keys, one function.
- **Risk.** Subtle; Obsidian and PlentyChess each shipped and reverted an "improved" version (`51b01b8`
  -0.59 ± 2.14; `7635821`). Port Stockfish's exactly.

### 7.2 Small draw and mate items

- Mate distance pruning: `Stockfish/src/search.cpp:844-847`, `PlentyChess/src/search.cpp:639-642`. No Elo;
  it shortens mate searches. Three lines.
- Insufficient material (K v K, K+minor v K): no Elo recorded anywhere; the network scores these near zero.
  Do it with the fifty-move guard, untested.
- Draw test before the drop into quiescence (`search.cpp:516` before `:527`): measured 0.05% of drops.
  Fix when quiescence gets its own draw test (6.1).
- Draw score randomization (`value_draw`, `Stockfish/src/search.cpp:143`; PlentyChess `drawEval`): Alexandria
  `d22f597` -1.11 ± 2.17 STC, +2.05 ± 1.59 at 40+0.4 (41,666); Obsidian removed it (`2ad8ace`). Under 2 Elo
  and only at long time control; not now.

## 8. Evaluation post-processing

### 8.1 Material scaling

- **Peers (code).** Stockfish `evaluate.cpp:42-44`: `material = 521 * pawns + non-pawn material;
  v += material * v / 90649`, a factor of 1.00 with bare kings and about 1.27 with everything on the board.
  PlentyChess `evaluation.cpp:11-46`: `eval * (32318 + material) / divisor` with pawn 94, knight 305, bishop
  330, rook 477, queen 1,074, ratio full to bare 1.25. Stormphrax `7ad2679`, Alexandria `b194560`, `a138bcf`.
- **ChessSI.** The network output is used as is (search map 1.13).
- **Recorded.** Alexandria `b194560` +11.52 ± 5.45 (8+0.08, 7,664, June 2023, already NNUE); Obsidian
  `e11fbdc` adding pawns to it -2.10 ± 2.12 at 10+0.1 and +2.04 ± 2.37 at 30+0.3; PlentyChess `2314b8c`,
  `471570d` and Stormphrax `7ad2679` without figures. Every engine in the set has it.
- **Expected.** +2 to +8 self-play, +1 to +4 CCRL. It makes the side that is ahead keep material, which
  matters more for an engine without tablebases.
- **First experiment.** `mat = 100 P + 320 N + 330 B + 500 R + 900 Q` over both sides (8,000 at the start);
  `eval = eval * (28700 + mat) / 32768`: 1.12 with all pieces, 1.00 at half material, 0.88 with bare kings,
  the same 1.28 ratio as the peers, and neutral at half material so the pruning margins keep their meaning.
  Apply before correction history. 8 lines.
- **Risk.** Self-play labels are search scores, so the next generation of data carries the scaling and the
  next network learns it; then the scaling applies twice. Either store the unscaled root eval for training or
  accept it as the peers do. Decide before the first datagen run with it.

### 8.2 Fifty-move scaling

- **Peers (code).** Stockfish `evaluate.cpp:47`: `v -= v * rule50 / 189`; PlentyChess `history.cpp:173`:
  `eval * (293 - rule50) / 293`.
- **Recorded.** Alexandria `cc48ec4` +2.61 ± 2.09 (8+0.08, 50,336); Obsidian `4e23d86` +4.50 ± 11.03.
- **First experiment.** `eval = eval * (200 - rule50) / 200` before correction. +1 to +3 self-play. Under the
  3 Elo line: GPU queue, or together with nothing on a quiet day.

### 8.3 Optimism

PlentyChess `7df1597` (2026-03) and Stormphrax `d72d1dc` (2026-03) added Stockfish-style optimism (the root
score's sign shifts the eval for the side to move, scaled by material; `PlentyChess/src/evaluation.cpp:17`,
`:46`, `search.cpp:1425-1459`). No figures reachable. It is tuned against a material-scaled eval and against
contempt-like effects in self-play; do not try it before 8.1, and expect under +3.

## 9. Time management

### 9.1 Node-fraction scaling (retry)

- **Peers (code).** After each iteration the soft limit is multiplied by a factor that falls as the best move's
  share of all root nodes rises: Obsidian `search.cpp:1459-1460`, `0.63 + 2.00 * (1 - share)`; Reckless
  `search.rs:246-249`, `max(3.1838 - 2.6554 * share, 0.546)`; Stormphrax `limit.cpp:76`; PlentyChess
  `search.cpp:1534`; Stockfish `search.cpp:601`, `:627-628`.
- **ChessSI.** None; two tests stopped at 2,420 games (+2.30 ± 7.56) and 1,700 games (-2.45 ± 9.06) to free
  cores (history map). Neither interval excludes +10.
- **Recorded.** Obsidian `7172cb5` +10.33 ± 6.20 (8+0.08, 6,056); Reckless `07fdc3c` +17.59 ± 7.50 (8+0.08,
  2,352), `6c0422a` skipping it at low depth +5.09 ± 3.49, `b6c14b9` rescaled +4.52 ± 2.71 STC and
  +4.51 ± 2.66 at 40+0.4; Alexandria +19.84 ± 7.39 on introduction (history map) and `f217e88` improved scaling
  +4.62 ± 3.16 at 40+0.4 (21,304).
- **Expected.** +5 to +12 self-play. ChessSI already has stability and score-trend factors, which overlap
  with it, so less than the peers' first-introduction figures. CCRL +3 to +8.
- **Size.** 25 lines: at `ply == 0` add the nodes spent under each root move to `rootNodes[from][to]`
  (zeroed per `go`, summed over iterations), read the best move's share after each iteration.
- **First experiment.** From depth 5: `scale *= 0.63 + 2.0 * (1 - share)` (Obsidian's constants: 0.73 at a
  95% share, 1.03 at 80%, 1.63 at 50%), with the existing cap at the hard limit. Let it run to a decision;
  budget 8,000 games. If it passes, retest at 60+0.6.
- **Risk.** It lengthens the average move a little (the factor averages above 1 in sharp positions); if the
  flag-fall margin shrinks at 10+0.1 the test will show it as losses on time, so read the time-forfeit count.

### 9.2 How the limits are set, and what is measured about ChessSI's clock use

Base allocation, first move, no `movestogo`:

| Engine | Soft (optimum) | Hard | Source |
| --- | --- | --- | --- |
| ChessSI | `time / 25 + 0.75 inc` | 3 x soft | search map 1.14 |
| Obsidian | `0.025 * (time + 49 inc - 52 overhead)`, at most 21.4% of time | `0.8 time - overhead` | `timeman.cpp:20-33` |
| Reckless | `(0.0594 - 0.0492 exp(-0.0386 move)) * time + 0.75 inc`: 1.2% of the clock at move 1, 3.7% at move 20, 4.9% at move 40 | `0.7281 time + 0.75 inc` | `time.rs:30-34` |
| Stockfish | `optScale * (time + 49 inc - ...)`, growing with the game ply and with log(time) | `min(0.8097 time - overhead, maxScale * optimum)`, `maxScale` 3.1 to 6.9 | `timeman.cpp:105-162` |
| Stormphrax | `(time / movesToGo + inc * k) * softScale` | `time * hardScale` | `limit.cpp:40-43` |

For 120+1 at move 1: ChessSI 5.5 s soft and 16.6 s hard; Obsidian 4.2 s and 96 s; Reckless 2.2 s and 88 s.
ChessSI spends more early (4% of the clock from move 1 where Reckless starts at 1.2%) and can never spend
more than three base allocations on one move, where the peers' product of factors reaches 6 to 8.

Multipliers on the soft limit:

| Factor | ChessSI | Obsidian (`search.cpp:1453-1470`) | Reckless (`search.rs:245-262`) |
| --- | --- | --- | --- |
| Best-move stability | 2.50, 1.20, 0.90, 0.80, 0.75 | `1.71 - 0.08 * stability` (0 to 8): 1.71 to 1.07 | `max(1.288 - 0.044 n, 0.716)`, and `1.15 + ln(1 + 0.2526 * changes)` |
| Score trend | `2 ^ (drop / 100 raw)`: 0.5 to 2.0, last two iterations only | `clamp(0.86 + 0.010 * (prev iteration - score) + 0.025 * (prev search - score), 0.81, 1.50)` | `clamp(0.7426 + 0.048 * (prev - score), 0.72, 1.40)` |
| Node share | none | 0.63 to 2.63 | 0.546 to 3.18 |
| Eval stability | none | | `max(1.266 - 0.042 n, 0.864)` |

Recorded for the pieces: Alexandria `a6fedca` best-move stability +3.25 ± 3.02 STC, +3.30 ± 3.12 LTC;
`8e3fc66` eval stability +1.42 ± 1.15, +1.71 ± 1.37 LTC; `49391d7` score stability +4.24 ± 2.63, +4.00 ± 2.49
LTC; `807a16c` "SF lite TM" +2.60 ± 1.90, +4.73 ± 2.73 LTC; `fcbc8c9` hard bound +4.26 ± 2.62, +5.84 ± 3.06
LTC; `49bd790` SPSA of TM +4.93 ± 3.89, +6.82 ± 4.81 LTC; Obsidian `93c6e3c` previous search score
+2.17 ± 2.82; Reckless `781078d` best-move instability +4.00 ± 2.68 at 40+0.4, `246a521` eval stability
+6.15 ± 4.12, `f07b341` PV stability +3.75 ± 2.93. In Alexandria's and Reckless's records the long-time-control
figure is equal to or larger than the short one in seven of eight pairs.

**Measured here: how ChessSI uses its clock** (table and method in section 11.2). In short: the hard limit
stops 1 to 2% of moves and 1 to 2.5% of all time is spent on an iteration that is discarded, so neither is a
real loss; what stands out is how narrow the spread is, 80% of moves between 0.77 and about 2 times the base
and none below half of it.

- **Expected.** +2 to +6 self-play, +1 to +4 CCRL, over two tests; by the measurement the gain is in (b) and
  in the wider range that (a) allows, not in the partial iteration.
- **First experiments.** (a) `hard = min(0.5 * available, 6 * baseSoft)`, soft cap `4 * baseSoft`; when the
  hard limit stops an iteration in which a root move other than the first has been fully searched above alpha,
  play that move. (b) Stability scale `{1.70, 1.40, 1.15, 1.00, 0.90}` and score factor
  `clamp(1 + (prevScore - score) / 340, 0.75, 1.50)` (a 100 cp drop gives 1.3, as in Reckless), using also the
  previous search's score. Both only at real time controls; the GPU's fixed-node games cannot test them.
- **Overhead.** A constant 50 ms with no option. CCRL games run through a GUI with its own lag; a `Move
  Overhead` option (every peer has one) costs nothing and removes a way to lose on time. No Elo claimed.

### 9.3 Is the search weaker at long time controls?

The record does not show it (history map 3.4: performance against Stash 37 moved by -4 between 10+0.1 and
CCRL-style; net19b against net14 kept 87% of its gain at 60+0.6). What was checked here:

| Suspect | Finding |
| --- | --- |
| Hash 16 in tests, 128 in the gauntlet | Not under pressure in either (5.1, estimate from measured counts). Not a cause |
| Hard limit and discarded iterations | Measured (11.2): 0.8% of moves hard-stopped and 1.2% of time discarded at 60+0.673; 2.3% and 2.5% at 8+0.1. Not a cause |
| Histories zeroed every move | Costs relatively more at short time controls (the table refills within a search), so it cannot explain a long-time-control deficit |
| Constants tuned at 50,000 nodes a move in October | Plausible but unmeasured: CCRL-style moves are about 4M nodes, 80 times deeper trees than the tune. Obsidian `f6d73f0` "Tune at LTC with 40K games" +7.54 ± 3.43; Alexandria `df3c6c8` LTC-tuned TM +2.97, +1.72. A retune belongs to the pruning note; the point here is that it should be run at 300,000 nodes or more, the node count at which the GPU agreed with the CPU |
| Time management tuned for 10+0.1 only | True by construction: no time-management test has run at another time control. The three largest peer gains at 40+0.4 (hard bound +5.8, SPSA +6.8, node scaling +4.5 to +4.6) are all untested here |

## 10. Lazy SMP (no value for the CCRL single-thread goal)

| Item | Peers | Recorded | ChessSI |
| --- | --- | --- | --- |
| Shared between threads | TT; correction histories (Stockfish `1a67ccc7` 2025-12, PlentyChess `history.h:16-24`, Reckless, Berserk); pawn history (Stockfish `969285fa`); continuation history (Stockfish `f9b002cf`, 2026-06) | Reckless `d5c8486` +8.56 ± 4.41 (8 threads, 5+0.05) and +6.07 ± 3.87 (20+0.2); Berserk `03cebd6` +4.18 ± 2.21 (8 threads); Reckless `6fda542` +1.24 ± 1.25 | TT only; helpers have no continuation history and fresh correction tables each move |
| Best thread | Voting by score and depth: `Stockfish/src/thread.cpp:339-370`; `Obsidian/src/search.cpp:1487-1521` (`(score - min + 9) * depth`); PlentyChess `search.cpp:1362`, `:1579` | | main thread's result only |
| Helper variation | Stockfish varies the aspiration delta by thread index (`search.cpp:386`) and one reduction term (`:1074`); no depth skipping any more | | identical schedule |

If multi-thread strength ever matters: give helpers continuation history first (a defect), then share the
correction tables, then vote.

## 11. Measurements made for this note

All on the 4-core cloud Xeon, `g++ -O3 -march=alderlake`, net41, one pinned core. Work directory
`scratchpad/work/ordering` (patch `patch.py`, driver `drive.py`, results `ntd_*.json`, `tm_*.json`).
The unpatched build reproduces `bench 13` = 1,971,785; with the LMR lookup read before the move 1,934,158,
as the search map found.

### 11.1 Nodes to depth on game positions

Method: 10 openings drawn from `UHO_Lichess_4852_v1.epd` (seed 7), each played 30 plies by the reference build
at depth 10. Every variant then replays the same 300 positions in order, `ucinewgame` before each game and
`go depth 14` at each ply, Hash 16, so the TT and any kept tables behave as in a game. The figure is the sum of
nodes. Node counts are deterministic; they measure tree size, not strength, and reductions that depend on
history change the tree as well as the ordering.

Two runs. Run A: the 10 x 30 positions at depth 14. Run B: 50 openings x 30 plies = 1,500 positions at depth
13 (`lines_50x30.json`), which is the one to read. "± " is the standard error of the mean log ratio over the
games (10 or 50). "Same move" counts positions where the build chose the reference's move.

Noise floor: the reference build itself with a different hash size (so only replacement changes).

| Reference build with | Run A, vs Hash 16 | Run B, vs Hash 16 |
| --- | ---: | ---: |
| Hash 15 MB | -1.9% ± 3.3 | +0.2% ± 1.0 |
| Hash 17 MB | +0.0% ± 3.3 | +1.6% ± 0.8 |
| Hash 20 MB (B), 64 MB (A) | +1.7% ± 2.7 | +0.3% ± 0.9 |

So in run B a difference under about 2% is not a finding, and in run A under about 5%.

| Build (all contain the LMR lookup fix; reference = fix only) | Run A nodes | Run A | Run B nodes | Run B | Same move (B) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Reference | 59,996,837 | | 174,034,493 | | |
| Butterfly history kept between moves | 55,607,368 | -7.3% ± 4.8 | 164,470,229 | -5.5% ± 1.0 | 1,128 |
| Kept and halved at each `go` | 58,325,926 | -2.8% ± 3.7 | 175,193,037 | +0.7% ± 1.3 | 1,154 |
| No history term in LMR | 58,592,466 | -2.3% ± 3.8 | 175,317,235 | +0.7% ± 1.2 | 1,134 |
| Kept, no history term in LMR (against the row above) | 58,133,671 | -0.8% ± 2.9 | 175,681,208 | +0.2% ± 1.4 | 1,155 |
| Capture history, `entry / 8` added to MVV-LVA | 57,272,662 | -4.5% ± 3.4 | 172,096,310 | -1.1% ± 1.3 | 1,139 |
| Continuation history at ply 4, full weight | 58,085,012 | -3.2% ± 3.7 | 174,543,302 | +0.3% ± 1.2 | 1,141 |
| Knight = 330 in SEE (bishop takes knight is even) | 58,682,181 | -2.2% ± 2.5 | 178,560,938 | +2.6% ± 1.5 | 1,121 |
| All four (kept, capture history, ply 4, knight 330) | 55,531,842 | -7.4% ± 4.3 | 162,673,420 | -6.5% ± 1.2 | 1,163 |
| One killer | | | 171,401,783 | -1.5% ± 1.1 | 1,129 |
| No killers | | | 172,413,283 | -0.9% ± 1.2 | 1,126 |

What the table supports: (1) keeping the butterfly table shrinks the tree by about 5%, and only through the
LMR history term; (2) removing the LMR history term altogether does not change the tree at this depth, in
line with the search map's finding that it is nearly inert in short searches; (3) killers do not shrink the
tree; (4) nothing else in the table is distinguishable from noise. Run A alone would have misled on capture
history and ply 4. None of this is a strength measurement.

About 1,100 to 1,160 of 1,500 best moves agree between any two builds, the reference with another hash size
included (1,275 to 1,300), so move choice at depth 13 is sensitive to any change in the tree.

### 11.2 How ChessSI spends its clock

Method: the unpatched build replays game positions (the first 30 plies after the opening of 10 or 4 of the
lines above, `ucinewgame` per game) with `go wtime T btime T winc I binc I`, the full clock at every move, so
every move is allocated like a first move. Wall time is taken by the driver; "last iteration" is the `time`
of the last info line. A move counts as hard-stopped when its wall time is within 15 ms of the hard limit.
One pinned core that no other process used; rerun on 2026-12-14 with more positions than the first run
(60 each), which it agrees with.

| Quantity | 8+0.1, Hash 16 (300 moves) | 60+0.673, Hash 128 (120 moves) |
| --- | ---: | ---: |
| Base soft / hard limit | 393 ms / 1,179 ms | 2,903 ms / 8,708 ms |
| Mean time used | 495 ms = 1.26 x base | 3,288 ms = 1.13 x base |
| Median / 10th / 90th percentile, in units of base | 1.10 / 0.77 / 2.11 | 1.05 / 0.77 / 1.63 |
| Moves using under 0.5 / 0.5-1 / 1-2 / over 2 x base | 0% / 41% / 48% / 11% | 0% / 45% / 52% / 3% |
| Moves stopped by the hard limit | 7 (2.3%) | 1 (0.8%) |
| Time spent after the last completed iteration (discarded) | 2.5% of all time | 1.2% of all time |
| Mean depth, mean nodes (this machine) | 15.5, 388,000 | 20.3, 2,618,000 |

Reading:

- **Discarded work is small**: 2.5% of the time at the short control and 1.2% at the long one, nearly all of
  it in the few hard-stopped moves. The estimate "the hard limit throws away iterations" is not where Elo is
  lost; keeping a partial iteration can gain at most about what 1 to 2% more time gains (under 1 Elo), plus
  the rare case where the unfinished iteration had already found a better move.
- **The spread is narrow.** 80% of moves use between 0.77 and 1.6 to 2.1 times the base, and no move ever uses
  less than half. The stability scale's 0.75 floor and the 3 x cap bound it. Peers' factors multiply to a range
  of roughly 0.3 to 6 (9.2). Whatever node-fraction scaling gains, it gains by widening this spread: little
  time on forced moves, much on unclear ones. That is the measured gap in ChessSI's time management.
- **The mean is above the base** (1.13 to 1.26), so over a game ChessSI spends its clock faster than
  `time / 25` suggests. Not a defect, but any new factor must be centred so that the mean does not rise
  further.
- **Nothing differs between the two controls** except that the long one is calmer (fewer best-move changes
  at depth 20), so its mean is lower. No sign of a long-time-control defect in the clock use.

Limits of this measurement: openings and early middlegames only; a fixed full clock at every move rather than
a running one; 0.8M nodes/s here against 1.1M on the 265K; it measures how the clock is spent, not strength.

## 12. The "tested near zero" techniques in this area: retry or not

| Technique | Retry? | Form | Why the first try said nothing |
| --- | --- | --- | --- |
| Node-fraction time management | Yes, first | 9.1 | Stopped at 2,420 and 1,700 games, intervals ± 7.6 and ± 9.1 |
| TT in quiescence | Yes, with the static eval stored | 5.1, 6.1 | Old setup; one-entry table; no same-key depth rule; trainer on the same cores |
| Capture history | Yes | 3.2 | One version had a bug and was a tiebreak; the other was stopped at 3,598 games; MVV-LVA dominated both |
| Check evasions in quiescence | Yes | 6.2 | PeSTO evaluation, a day before the first network; the retest was never logged |
| Quiescence futility | Yes | 6.3 | Piece values and margin on different scales |
| Butterfly history kept between moves | Later, as a reduction change | 3.7 | Measured here: no effect on the tree as ordering (+0.2% ± 1.4), and none when halved; the three tests predate the LMR term that now reads the table |
| Continuation correction history | Once more, Stockfish's form, 10,000 games | 4 | 4,294 games, interval reaching +3.6; one form |
| Deeper/shallower re-search, LMR at cut nodes, ProbCut, history pruning, futility on reduced depth | Pruning note | | History pruning and the LMR history term read tables that were nearly empty (search map 4.2: the term was non-zero in 1.5% of reductions at bench depth); retry them after 3.2 to 3.5 |

## 13. Order of work suggested by the dependencies

1. Fix the LMR lookup (known defect) so later node counts are stable.
2. TT entry with static eval and ttPv bit (5.1), then quiescence TT (6.1), then evasions (6.2 A), futility and
   SEE margin (6.3), then the check-extension removal (6.2 B).
3. In parallel on the CPU, because only real clocks can test it: node-fraction time management (9.1), then
   the limits (9.2).
4. Material scaling (8.1), decided together with what the datagen stores.
5. Capture history (3.2), then the staged picker (3.1).
6. On the GPU's fixed-node queue: the history set (3.3 to 3.5), fifty-move scaling, SEE thresholds, TT rules.
7. Cuckoo (7.1) when a quiet slot appears.
8. One SPSA run at 300,000 nodes or more over the constants this note adds (history bonuses and maluses,
   correction weights, quiescence margins) together with the pruning note's.
