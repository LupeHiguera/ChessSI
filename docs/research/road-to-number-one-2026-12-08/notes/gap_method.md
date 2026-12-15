# Method and feasibility: how to tune and test on two PCs, and what #1 would take

Claude Fable 5.2, 2026-12-14, from `main` `cc5b7ba`. Companion to `chesssi_history.md` (the record) and the
other `gap_*.md` files (what to change in the search and the network). This file is about *how to spend
games*, and about what is reachable.

How to read it:

- **Measured** = copied from a commit message, a source file or a command run here; the source is named.
  **Computed** = arithmetic or simulation on measured numbers (scripts in section 9). **Estimate** = my
  judgment, marked.
- Reference engines are the clones under the session scratchpad `repos/`. Their commit messages carry
  OpenBench or fishtest results; pull-request bodies could not be read from this session (GitHub API access
  is limited to this repository), so PlentyChess, Stormphrax, Viridithas and Integral, which keep results in
  pull requests, contribute dates and iteration counts only.
- Peers' Elo is logistic Elo from self-play at their own time controls. ChessSI's SPRT bounds are in
  normalized Elo; 1 nElo was about 0.52 Elo on 2026-11-24 (`AGENTS.md`).
- No games were played on this machine (4 shared cloud cores cannot measure Elo). Everything "first
  experiment" below is for the PCs.

## 0. Main conclusions

1. **ChessSI's test cannot see most of what strong engines merge.** Measured from commit messages: the
   median gaining commit is +2.25 Elo in Reckless (154 gainers, 12 months), +2.49 in Alexandria (69), +2.68
   in Obsidian (62); 56 to 64% of their gainers are under 3 Elo. Computed for ChessSI's `[0, 10]` nElo test:
   a change truly worth +2 Elo passes 33% of the time and one worth +1 passes 13% (section 4.2). The "wall"
   is partly this: the gains left in a mature search are smaller than the test's resolution.
2. **Peers collect those small gains with SPSA at long time control, not with one test per idea.**
   Measured: Halogen's first long-time-control tune after exposing its constants was **+20.0 ± 6.1 at
   40+0.4 and +4.4 ± 2.7 at 8+0.08** (`42bdc52`), and Halogen rose from 3629 to 3684 on CCRL Blitz in the 34
   days that contained eight such tunes. Berserk: −14.1 at 10+0.1, +8.7 at 60+0.6 for one tune (`e4a2148`).
   Mature engines get +3 to +5 at long time control from each 40,000 to 200,000-game tune (section 1.1).
3. **ChessSI's constants were tuned for searches about 60 times shorter than the games it is rated on**
   (computed: 50,000 nodes a move on 2026-10-25, against roughly 3 million a move at the CCRL-style
   80.7+0.67), with a 256-unit network sixteen networks ago, in raw units whose scale has since moved. A
   tune at 40+0.4 on PC2 is the best-supported single step in this file: **+5 to +12 CCRL-style** (estimate).
4. **The machines are nearly idle.** Measured in `chesssi_history.md` 4.2: 7 to 13% of one PC's weekly
   capacity in the last two weeks, and PC2 in no log row since 11-04. Two PCs at full use play about 44
   million 10+0.1 games a year; Obsidian's and Alexandria's *passing* tests used 2.9 and 5.2 million
   10+0.1-equivalents a year, Reckless's 52 million (computed, section 2.3). Test compute is not what
   separates ChessSI from Obsidian or Alexandria; unused hours and data are.
5. **Split the PCs by job.** PC1: short tests at 10+0.1 with `BETA=0.2` (computed: +44 to +59% Elo per game
   against today's setting, section 4.2). PC2: SPSA at 40+0.4, the weekly long-time-control check, the
   gauntlet. GPUs: data first; fixed-node games only for network-against-network and for changes expected
   above 10 Elo.
6. **Feasibility.** Stormphrax, the closest analogue (one developer, own data, shared test farm) took 15.5
   months and 236 commits from 3581 to 3719 on CCRL Blitz, and 12 more months and 200 commits to 3747
   (README table and tags, measured). Places 2 to 8 of the single-CPU list sit within 20 Elo (Reckless 3767
   at #2, Stormphrax 3747 at #8, both READMEs). My estimate for ChessSI under the owner's rules: about 3630
   to 3660 in a month, 3680 to 3720 in three months (top 30 at the edge), 3730 to 3765 in a year (the
   top-10 pack). First place means passing Stockfish; no source read here shows any engine doing that, and
   nothing in this plan gets there.
7. **The resource that matters most is machine hours, not hardware.** PC2 dedicated and queued around the
   clock is worth more than any purchase; after that, more test cores (a shared OpenBench instance is how
   every peer read here does it).

## 1. Part 1: how the strong engines tune

### 1.1 Every tune commit with a recorded result

Measured from `git log --grep` on the clones. "Games" in the first column is the size of the tune as the
commit states it; where only iterations are given, OpenBench's default is 8 pairs an iteration
(`OpenBench/Templates/OpenBench/create_workload.html:181`), so 7,500 iterations is about 120,000 games if the
default was kept (estimate).

| Engine, commit, date | Tune | Short TC result | Long TC result |
| --- | --- | --- | --- |
| Halogen `42bdc52` 2025-07-04 | first "SPSA LTC tune" after `d9224b6` moved the constants into a tunable file | +4.43 ± 2.74, 8+0.08, 17,340 games | **+20.00 ± 6.09, 40+0.4, 3,096 games** |
| Halogen, 2025-07-04 to 07-26 | eight "SPSA LTC tune" commits in 22 days (`42bdc52` … `7a3ea0a`), 99 tunables today (`src/spsa/tuneable.h`) | not in the commits | release 13 → 14: CCRL Blitz 3629 → 3684 (README table) |
| Obsidian `b85c513` 2023-11-04 | "Tune at 6K iterations" (early engine) | +11.55 ± 7.44, 8+0.08, 4,032 | — |
| Obsidian `993b0f8` 2024-01-16 | "Tune at LTC" | — | +3.09 ± 3.55, 20+0.2, 16,754 (LLR 1.95) |
| Obsidian `dbfc53f` 2024-05-06 | "LTC with 40k games" | +3.72 ± 3.05, 8+0.08, 23,738 | +3.53 ± 3.04, 30+0.3, 23,218 |
| Obsidian `f6d73f0` 2024-09-16 | "LTC with 40K games" | +7.54 ± 3.43, 6+0.06, 10,456 | not run |
| Obsidian `ee12233` 2024-12-03 | "90K LTC games" | — | +4.12 ± 2.93, 60+0.6, 12,230 (LLR 1.55) |
| Obsidian `9f8aec0` 2024-12-27 | "Tune again" | — | +4.72 ± 3.43, 60+0.6, 8,900 (LLR 1.32) |
| Obsidian `ee7cd83` 2025-05-09 | tune | +3.53 ± 2.01, 10+0.1, 29,160 | +4.32 ± 2.21, 40+0.4, 21,860 |
| Alexandria `9f81a27` 2022-08-22 | first tune of the search constants | +21.14 ± 9.13, 10+0.1 | — |
| Alexandria `49bd790` 2024-02-06 | time management by SPSA | +4.93 ± 3.89, 8+0.08, 14,586 | +6.82 ± 4.81, 40+0.4, 8,972 |
| Alexandria `86ceb98` 2025-01-26 | LTC tune, 88,000 games | +7.41 ± 3.70, 9,236 | +6.81 ± 3.45, 40+0.4, 9,486 |
| Alexandria `7d2c73a` 2025-02-04 | history constants, 85,000 LTC games | +9.72 ± 4.32, 7,006 | +7.48 ± 3.60, 8,504 |
| Alexandria `0dcdc1d` 2025-02-05 | LTC tune, 188,000 games | +3.93 ± 2.51, 20,358 | +3.54 ± 2.33, 20,236 |
| Alexandria `df3c6c8` 2025-02-09 | time management, 32,000 LTC games | +2.97 ± 2.11, 27,588 | +1.72 ± 1.38, 57,580 |
| Alexandria `cc82698` 2026-02-16 | LTC tune, 42K iterations | +3.14 ± 2.17, 24,988 | +3.33 ± 2.24, 21,834 |
| Alexandria `a4ff995` 2026-09-06 | partial tune, 25k iterations | +1.70 ± 1.34, 66,804 | +4.86 ± 2.80, 13,656 |
| Reckless `bf5cf66` 2025-08-20 | "spsa-7-28k" | — | +4.32 ± 2.63, 40+0.4, 15,920 |
| Reckless `353bdb5` 2025-09-17 | "SPSA 8 37k" | — | +3.72 ± 2.40, 60+0.6, 18,756 |
| Reckless `967b6cd` 2025-11-21 | LTC session, 197k games | — | +3.99 ± 2.51, 40+0.4, 17,244 |
| Reckless `5396028` 2026-05-01 | LTC session, 160k games | +3.33 ± 2.22, 23,770 | +4.32 ± 2.57, 40+0.4, 15,112 |
| Reckless `0c92821` 2026-01-11 | SMP session at 40+0.4 with 8 threads, 56k games | **−6.87 ± 4.40** at 8+0.08, 1 thread; −3.30 ± 3.12 at 40+0.4, 1 thread | +2.87 ± 2.18 at 40+0.4, 8 threads |
| Reckless `0f12e6c` 2026-04-06 | SMP session, 108k games | −6.52 ± 4.34 at 8+0.08, 1 thread | +10.02 ± 4.69 at 25+0.25, 8 threads |
| Berserk `48d42e4` 2023-08-16 | 12k iterations at 60+0.6 | — | +8.62 ± 4.56, 40+0.4, 10,160 |
| Berserk `e4a2148` 2023-10-21 | LTC tune | **−14.12 ± 6.72**, 10+0.1, 4,950 | **+8.74 ± 4.43**, 60+0.6, 10,380 |
| Berserk `787b2e1` 2024-03-29 | 7,016 iterations | — | +5.07 ± 4.13, 60+0.6, 12,480 |
| Berserk `64f258b` 2025-05-25 | tune | +2.19 ± 2.51, 20,032 | +9.97 ± 3.88, 60+0.6, 7,288 |
| Berserk `64dba9f` 2026-12-06 | LTC tune with LMR moved to 1/1024 plies | — | +4.24 ± 2.42, 60+0.6, 18,750 |
| Stockfish `d9fd5165` 2025-11-22 | tune after a new network architecture | **failed** STC `<0, 2>` after 108,320 games | passed LTC `<0.5, 2.5>` 43,272; passed 180+1.8 |
| Stockfish `a12dc6cc` 2026-05-10 | tune at 60+0.6 with 8 threads ("VVLTC") | −1.50 ± 1.5 at STC, 55,742 | passed both VVLTC tests |
| PlentyChess (about 19 tunes, 2024-01 to 2026-04) | 4k to 25.7k iterations; most called LTC or VLTC; the last three with 4 threads | in pull requests, not readable here | the same |
| Stormphrax `60db210`, `8b5dc66`, `f744d7c`, `4377227` | "shortish 20+0.2 spsa"; "LTC SPSA 3103 iters"; "6384 iters"; "6k iters + fractional LMR" | in pull requests | the same |

Readings:

- **A tune is specific to the conditions it ran under.** Five rows show a tune gaining at its own time
  control or thread count while losing at a shorter one (Berserk, Reckless twice, Stockfish twice).
  Stockfish wrote the rule into its source: "All tuned parameters at time controls shorter than optimized
  for require verifications at longer time controls" (`adfddd2c`, `src/search.cpp`), after four tunes that
  passed short and long tests were reverted for losing at very long ones.
- **Size.** First tune of an untuned engine: +11.6, +20.0, +21.1. A routine retune of a mature engine:
  +3 to +5 at long time control. After a block of new features or a new network: +5 to +10.
- **Budget.** 40,000 to 200,000 games a tune, nearly always at 40+0.4 or 60+0.6, verified with an SPRT of
  9,000 to 20,000 games at the same time control.
- **How many parameters.** Stormphrax 188 (`src/tunable.h`), PlentyChess about 180 (`TUNE_INT`/`TUNE_FLOAT`
  in `search.cpp`, `history.cpp`, `time.cpp`…), Halogen 99, Integral about 130, Alexandria 74 (`src/tune.h`),
  Viridithas 68 (`src/search/parameters.rs`), Obsidian 55 (`src/search.cpp:19-80`). ChessSI: 26.
- **Share of all gains.** Commits classed as tunes are 15% of Alexandria's recorded Elo since 2025-01, 19%
  of Obsidian's since 2024-06, 32% of Berserk's, and 2.4% of Reckless's (section 4.1; Reckless merges far
  more individually tested changes).

### 1.2 The schedule OpenBench and fishtest use

Measured from `OpenBench/OpenBench/spsa_utils.py`, `OpenBench/Client/worker.py:381` and
`fishtest/server/fishtest/spsa_handler.py`, `spsa_workflow.py:14-16, 431, 499`. They are the same algorithm.

| Item | OpenBench | fishtest | ChessSI `scripts/spsa.py` |
| --- | --- | --- | --- |
| Per-parameter input | `name, type, start, min, max, c_end, r_end` | the same | `c_end = max(0.5, (max − min) / 20)`, `r_end = 0.002` for all (`:43-44`) |
| Perturbation at iteration k | `c_k = c_end · N^γ / k^γ`, floor 0.5 for integers | the same | the same (`:81`) |
| Learning rate | `a_k = r_end · c_end² · (A + N)^α / (A + k)^α`; `R_k = a_k / c_k²` | the same | the same (`:82-83`) |
| Constants | α 0.602, γ 0.101, A = 0.1 · N (form defaults) | the same (`spsa_workflow.py:14-16`) | the same (`:17`) |
| Update | `θ += R · c · (wins − losses) · flip` per batch | the same per task | the same per pair (`:118`) |
| Games per iteration | 8 pairs (default), one flip vector per worker socket | one flip vector per task batch | 1 pair |
| Integer rounding of the two engines | **random**: `floor(x + U(0,1))` (`spsa_utils.py`) | random | **deterministic** `round()` (`:92`) |
| Default length | 25,000 iterations × 8 pairs = 400,000 games (form default) | set by the user | 20,000 pairs default; 12,000 used on 11-25 |

How the peers set `c_end`: about a tenth of the value, not a twentieth of the allowed range. Obsidian's
macro takes a step and derives the range as value ± 10 steps (`src/tuning.h`: `LmrBase 99, step 10`;
`LmrDiv 314, 29`; `QsFpMargin 156, 14`). Stormphrax gives a step per parameter (`rfpLinearMargin 85, step 5`;
`razoringMargin 347, step 40`; `probcutMargin 307, step 40`). Alexandria gives `c_end` and `r_end = 0.002`
per parameter (`rfpDepthMargin 73, c_end 10`). Stockfish's default range is `[0, 2v]` (`src/tune.h:38`).

### 1.3 What is wrong with ChessSI's tuning setup (measured in the source)

| # | Fact | Where | Consequence |
| --- | --- | --- | --- |
| 1 | The only CPU tune ran 12,000 pairs at 5+0.05 on games resigned at about 1.2 pawns, then was tested at 10+0.1 under the corrected rule | `chesssi_history.md` 2.2 | The objective was "reach +1.2 pawns first", which rewards short-horizon gains. Not evidence about tuning |
| 2 | The values in `main` come from 50,000-node GPU games with net10 | `chesssi_search.md` 1.18 | 50,000 nodes is about 45 ms at 1.1M nodes/s. A CCRL-style game gives about 2.7 s a move (80.7 s + 0.67 s × 60 over 60 moves, estimate): **about 60 times longer** |
| 3 | Eleven of the 26 PARAMs are small integers (`RfpDepth 5`, `NmpBase 3`, `NmpDepthDiv 4`, `NmpEvalMax 3`, `IirDepth 4`, `LmpBase 6`, `LmpDepth 7`, `FutDepth 6`, `SeeDepth 6`, `SingDepth 8`, `LmrMoves 4`) | `src/search.cpp:80-105` | The smallest step is 12 to 33% of the value; with `round()` both engines always sit at θ ± 1. Stormphrax has no depth gate among its 188 (everything is in 1/1024 units: `nmpBetaMarginDepthScale 1281`, `lmrDepthTtpvScale 726`); Berserk moved LMR to 1/1024 plies before its latest tune (`ad9cc18`); PlentyChess and Stormphrax each introduced fractional LMR *through* a tune (`2d39a3f`, `4377227`) |
| 4 | `c_end` comes from the range, so it is 5% of the value for `LmrDiv` (11 on 225) and 19% for `SingMargin` (3 on 16) | `scripts/spsa.py:43`, ranges in `search.cpp` | Uneven sensitivity; peers use about 10% of the value |
| 5 | Rounding is deterministic | `scripts/spsa.py:92` | With θ = 3.3 and c = 0.5 the engines play 4 and 3, centred on 3.5, not 3.3. Peers round at random so the expectation is exact |
| 6 | The margins are in raw network units, and the unit has moved with the networks | `chesssi_search.md` 4.5; `gap_training.md` gap 7 | Every new network silently detunes RFP, futility, null move, singular and aspiration margins |
| 7 | At least 25 search constants and all of time management are not PARAMs | `chesssi_search.md:331-337` | Listed in 1.5 |

Simulation (computed, `spsa_sim.py`; a quadratic loss around an optimum, 26 or 50 parameters, the fishtest
schedule, pair noise as measured in games). Elo recovered out of the Elo available:

| Elo available | 12,000 pairs | 30,000 | 60,000 | 120,000 |
| --- | --- | --- | --- | --- |
| 8 | +3.5 | +4.7 | +5.6 | +6.2 |
| 15 | +7.5 | +10.3 | +12.1 | +12.9 |
| 30 | +14.5 | +21.7 | +25.5 | +27.1 |

The parameter count (26 or 50) changed these by 1 Elo or less (the table averages the two). `r_end` 0.002 was the best of 0.001 to 0.008
at 60,000 pairs. Two readings: a tune gets about half of what is there in 12,000 pairs and about 80% in
60,000, so 30,000 to 60,000 pairs is the efficient size; and the 11-25 failure (−3.45 ± 6.30) is not explained
by its length alone. It says that little was available *at 5+0.05 with early resignation*, which is not
the question.

### 1.4 The campaign

**Where.** PC2, all cores, nothing else on it. It has no GPU, no logged test since 11-04, and a tune is the
one job that survives being paused and resumed (`spsa.py` rewrites its state after every pair).

**Before the first tune (one or two days of code, no games):**

1. `spsa.py`: random rounding (`floor(x + random())`); `c_end` per parameter, default `max(0.5, |value| / 10)`,
   with an override column; 8 pairs a flip vector so fastchess starts once per 16 games.
2. Change the unit of every eval margin to "centipawns × the network's scale" so a tune outlives the network
   (multiply by the one constant `uci.cpp` already uses to print centipawns; bench unchanged at today's
   network). This is `gap_training.md` gap 7 seen from the search side.
3. Replace small integers by fine-grained forms where the formula allows it, and take pure depth gates out
   of the tune:

| Today | Tunable form | In ChessSI's units |
| --- | --- | --- |
| `NmpBase 3 + depth / NmpDepthDiv 4` | `(NmpBase1024 + depth × NmpDepth1024) / 1024` | 3072 and 256, `c_end` 300 and 25 |
| `min(NmpEvalMax 3, (eval − beta) / NmpEvalDiv 200)` | keep `NmpEvalDiv` (raw 200 = 59 cp at 337 raw per 100 cp); `NmpEvalMax` out | `c_end` 20 |
| `LmpBase 6 + depth²`, halved when not improving | `(LmpBase1024 + LmpMul1024 × depth²) / 1024`, and a separate pair for not improving | 6144, 1024; 3072, 512 |
| LMR table `LmrBase/100 + ln d · ln m / (LmrDiv/100)`; integer adjustments (+1 not improving, history / 8192) | reductions in 1/1024 ply; each adjustment its own PARAM | `LmrNotImproving 1024`, `LmrHistDiv 8192`, `c_end` 100 and 800 |
| `RfpDepth`, `FutDepth`, `SeeDepth`, `LmpDepth`, `SingDepth`, `IirDepth`, `LmrMoves` | not tuned by SPSA; each gets one SPRT of "gate + 2" after the tune (the pruning file argues the gates are far below the peers') | — |

**1.5 What to expose** (hard-coded today, from `chesssi_search.md:331-337`):

| Group | Constants | Count |
| --- | --- | --- |
| Already PARAMs, kept | RfpMargin, NmpEvalDiv, FutMargin, SeeQuiet, SeeCapture, SingMargin, DextMargin, HistMul, HistOff, HistMax, LmrBase, LmrDiv, AspDelta, CorrMinor, CorrMajor | 15 |
| Re-expressed (table above) | null-move base and slope, LMP base and slope × 2, LMR not-improving | 7 |
| Correction history | pawn weight, non-pawn weight (1/2), update gain (`diff × depth / 4`), bonus clamp 256 | 4 |
| History | history limit 16,384 (as a gravity divisor), malus scale separate from bonus, continuation-history weights at plies 1 and 2 in ordering, LMR history divisor 8,192 | 5 |
| Singular | depth reduction `(depth − 1) / 2` as 1/1024, TT depth slack 3, double-extension cap 10, negative-extension size | 4 |
| Improving terms | RFP improving margin, LMP not-improving factor | 2 |
| Aspiration | growth factor 2 (as 1/1024), start depth | 2 |
| SEE values | pawn, knight, bishop, rook, queen as used in SEE pruning | 5 |
| **Search tune total** | | **44** |
| Time management (separate tune) | overhead 50, moves-to-go 25, increment share 3/4, hard = 3 × soft, five stability scales, score-drop scale 100 | 10 |

Forty-four is under a quarter of what Stormphrax or PlentyChess tune and about what Obsidian does.

**The runs.**

| Step | What | Conditions | Games | PC2 time | Verify |
| --- | --- | --- | --- | --- | --- |
| T1 | Search tune, 44 parameters | 40+0.4, Hash 64, UHO book, resign and draw rules as `sprt.sh`, 30,000 pairs | 60,000 | about 4 days (625 games an hour at 40+0.4, estimate from 2,500 at 10+0.1) | SPRT `[0, 10]` at 40+0.4 (about 3,000 to 8,000 games, 5 to 13 hours); then a `[−5, 0]` non-regression at 10+0.1 on PC1. Snapshot test at 12,000 pairs: if it already passes, merge it and keep tuning |
| T2 | Time-management tune, 10 parameters | 40+0.4 *and* a second pass at 10+0.1: time rules must not lose at either | 20,000 pairs | 2.7 days | SPRT at 40+0.4 and at 10+0.1, both must not fail |
| T3 | Depth gates one at a time (`RfpDepth 5 → 7`, `FutDepth 6 → 8`, `SeeDepth 6 → 8`, `LmpDepth 7 → 9`, `SingDepth 8 → 6`) | ordinary SPRTs on PC1; each followed by a margin-only mini-tune if it passes | 5 tests | PC1 | `[0, 10]` at 10+0.1, with the 60+0.6 retest rule for a positive miss |
| T4 | Retune after every network change and after every five accepted search changes | as T1, 20,000 pairs | 40,000 | 2.7 days | as T1 |

**Expected gain** (estimate). T1: +8 to +20 in self-play at 40+0.4, by Halogen's +20, Berserk's +8.7 and
+10.0, Obsidian's and Alexandria's first tunes of +11.6 and +21, set against the mature engines' +3 to +5;
ChessSI is nearer the first group because its values were never tuned at depth, on this network, or in these
units. On the gauntlet, which is played at twice T1's time control against other engines: **+5 to +12**.
T2: +2 to +5 on the gauntlet (Alexandria +6.8 and +1.7 at 40+0.4 for its two time tunes). T4: +2 to +4 each.
Three months of T1 to T4: **+12 to +25 CCRL-style**.

**Can the GPUs carry part of it?** Partly, and only where the GPU is not making data.

- Measured (`gpu-calibration-2026-12-06/README.md`): the RTX 5080 plays 300,000-node games at 39 a minute,
  2,340 an hour, which is one PC's worth of 10+0.1 games; at 300,000 nodes it had the CPU's sign in nine of
  ten features. 300,000 nodes is 10+0.1's depth, so a GPU tune there is a *short* tune and carries the
  anti-scaling risk of section 1.1. At a million nodes a move (40+0.4's depth) the same card would play about
  700 games an hour (estimate, linear in nodes), the same as PC2 at 40+0.4.
- The 10-31 record is the warning: a 30,000-pair GPU tune at 50,000 nodes read +15.1 and +16.5 on the GPU and
  −0.3 on the CPU.
- Fixed nodes cannot tune time management, and cannot charge a parameter for making nodes slower.
- Each GPU-day at 5,000 nodes is about half a billion training positions (`gap_training.md` section 5), and
  the network is the larger lever.

So: the first tune on PC2's CPU, where nothing is being displaced. Use the RTX 5060 Ti at a million nodes for
T4-style retunes only when PC2 is busy with a long test and the card is not generating, and always verify on
the CPU at 40+0.4. If one GPU tune and one CPU tune from the same start agree in direction on most
parameters, the GPU can take over routine retunes; that comparison is itself a cheap experiment
(correlation of the two parameter-change vectors, no SPRT needed).

## 2. Part 2: how the strong engines test

### 2.1 Bounds, time controls, error rates (measured from commit messages)

| Engine | Short test | Long test | LLR limits | Share of tested commits with a long test |
| --- | --- | --- | --- | --- |
| Stockfish | 10+0.1, `<0, 2>` Elo; non-regression `<−1.75, 0.25>` | 60+0.6, `<0.5, 2.5>`; very long 180+1.8 and 60+0.6 with 8 threads for tunes | ±2.94 | every functional change |
| Reckless (12 months, 317 commits with results) | 8+0.08, `[0, 3]`; non-regression `[−2.75, 0.25]` | 40+0.4, `[0, 3]`; SMP tests at 5+0.05 and 25+0.25 with 8 threads `[0, 4]` | −2.25, +2.89 | 183 of 317 (58%) |
| Alexandria (2025-01 on, 94) | 8+0.08, `[0, 3]`; non-regression `[−3, 1]` | 40+0.4, `[0, 3]` | −2.25, +2.89 | 54 of 94 (57%) |
| Obsidian (2024-06 on, 65) | 10+0.1 `[0, 2]`, earlier 8+0.08 `[0, 2.5]` | 40+0.4 or 60+0.6, `[0, 2]` | −2.25, +2.89 | 14 of 65 (22%) |
| Berserk (2025-06 on, 13) | 10+0.1 `[0, 2]` | 60+0.6 `[0, 2.5]` | | 9 of 13 |
| ChessSI | 10+0.1, `[0, 10]` nElo ≈ `[0, 5.2]` Elo | 60+0.6 allowed since 11-25, never used | ±2.94 | 0 of 56 accepted changes |

- The limits −2.25 and +2.89 are α = 0.05, β = 0.10: OpenBench's users already run the "beta above 0.05"
  that the 2026-10-24 study proposed for ChessSI and that was never decided.
- Hash is 16 MB at the short control and 64 MB at 40+0.4 everywhere; ChessSI uses 16 at every control.
- Books: the OpenBench instances' configuration is not in these clones; ChessSI already uses the UHO book
  that Integral's README names. Not checked further.
- Long tests are how these engines treat scaling: a change must pass at 40+0.4 or 60+0.6 to be kept, and in
  Alexandria's commits that have both, the mean was +2.99 at 8+0.08 and +4.23 at 40+0.4 (44 commits);
  Reckless +2.16 and +2.15 (168); Obsidian +1.84 and +4.66 (8). Their accepted changes are selected to hold
  or grow with time. ChessSI's are selected at 10+0.1 only.

### 2.2 Where their gains came from

Computed by `mine.py` from every commit with an OpenBench result block; the long-test Elo is used where
there is one. Classes are by keywords in the subject line, so "other" is large; treat shares as rough.

| Class | Reckless, 12 months (317 commits, +610 summed) | Alexandria, 23 months (94, +290) | Obsidian, 16 months (65, +223) |
| --- | --- | --- | --- |
| Network (new nets, architecture, inference) | 18% (36 commits, mean +3.1) | 41% (20, +5.9) | 46% (16, +6.5) |
| Tunes | 2% (12, +1.2) | 15% (13, +3.4) | 19% (15, +2.9) |
| History and move ordering | 10% (24, +2.5) | 6% (9, +1.9) | 19% (12, +3.5) |
| Pruning | 13% (33, +2.5) | 5% (7, +2.2) | 5% (6, +1.8) |
| Reductions and extensions | 8% (29, +1.7) | 5% (8, +1.7) | 4% (6, +1.6) |
| Simplifications (tested not to lose) | 25% of the sum, 108 commits, mean +1.4 | 6% (8) | 0 |
| Time, SMP, TT, speed, other | 24% | 22% | 7% |

- Sums of self-play Elo overstate rating gains for them as for ChessSI: Reckless summed +610 in the twelve
  months to 2026-12, and its listed CCRL Blitz rating moved from 3765 (v0.8.0, 2025-08) to 3767 (v0.9.0,
  2026-03; README). The periods overlap only in part, but the size of the mismatch is the point: at the top
  of the list ratings compress.
- For the two single-author engines the network is 41 to 46% of recorded gains and tunes 15 to 19%: together
  about 60%. ChessSI's own record is 47% network, 2% tuning.
- A third of Reckless's commits are simplifications. ChessSI has run one.

### 2.3 Games spent

Computed from the same blocks, in 10+0.1-equivalents (games × base time / 10 × threads), **passing tests
only**; failed tests are not in commit messages.

| Engine | Period | Games in passing tests | 10+0.1-equivalents | Per year |
| --- | --- | --- | --- | --- |
| Reckless | 12 months | 23.7 million | 52.0 million | 52 million |
| Alexandria | 23 months | 5.0 million | 10.0 million | 5.2 million |
| Obsidian | 16 months | 2.9 million | 3.9 million | 2.9 million |
| ChessSI, as logged | 7 weeks | 0.17 million in passes, 0.45 million in all | | 3.4 million if the last seven weeks' pace held |
| ChessSI, two PCs at full use | | | 5,000 an hour | **43.8 million** |

If passes are a third of all games (ChessSI's own share is 38%), Reckless spends three to four times what
two 265Ks can do, and Alexandria and Obsidian a fifth to a third of it. Hardware named in the READMEs: Obsidian,
one donor's 128-thread machine plus a shared OpenBench instance; PlentyChess, a shared instance plus six
named hardware donors; Reckless, its own instance with listed hardware contributors; Stormphrax and
Viridithas, shared instances. None states core counts.

## 3. Part 2, continued: a testing policy for 5,000 games an hour

### 3.1 What ChessSI's test does to ideas of each size

Computed (`sprt_sim.py`, Brownian approximation of the pentanomial test, 4,000 runs a cell, 1 nElo = 0.52
Elo). Each cell: chance of passing / mean games.

| True Elo | `[0, 10]`, β 0.05 (today) | `[0, 10]`, β 0.2 | `[0, 5]` (until 11-24) | `[−2, 8]` |
| --- | --- | --- | --- | --- |
| −1 | 1% / 5,300 | 2% / 2,900 | 0% / 16,100 | 5% / 6,900 |
| 0 | 5% / 6,800 | 4% / 3,700 | 5% / 26,800 | 14% / 9,300 |
| +1 | 13% / 9,300 | 11% / 4,800 | 33% / 42,800 | 34% / 11,300 |
| +2 | 33% / 11,100 | 25% / 5,700 | 84% / 37,100 | 63% / 11,400 |
| +3 | 63% / 11,300 | 45% / 6,400 | 98% / 21,900 | 85% / 9,500 |
| +4 | 85% / 9,600 | 66% / 6,000 | 100% / 14,200 | 95% / 7,200 |
| +5 | 95% / 7,200 | 81% / 5,300 | 100% / 10,200 | 99% / 5,600 |
| +7 | 100% / 4,400 | 94% / 3,800 | 100% / 6,700 | 100% / 3,600 |
| +10 | 100% / 2,700 | 99% / 2,500 | 100% / 4,400 | 100% / 2,300 |

Elo accepted per 100,000 games, for three assumptions about what the queue holds:

| Queue | `[0, 10]` β 0.05 | `[0, 10]` β 0.2 | `[0, 5]` | `[−2, 8]` | `[0, 10]` capped at 8,000 games |
| --- | --- | --- | --- | --- | --- |
| Mature search ideas, true value N(0.5, 2²) Elo | 7.0 | **10.1** | 3.4 | 8.7 | 5.4 |
| Ports of standard techniques, N(1, 3²) | 16.8 | **25.3** | 7.4 | 18.9 | 16.3 |
| 85% of the first kind, 15% network or architecture steps N(6, 4²) | 17.7 | **28.2** | 6.9 | 18.5 | 19.3 |

- `BETA=0.2` gives 44 to 59% more accepted Elo per game than today's setting, with harmful accepts unchanged
  at about 0.1 Elo per 100,000 games (β only changes how often a good idea is dropped). `sprt.sh` reads `BETA`
  from the environment. The 10-24 study reached the same answer under the old bounds; this is the same
  conclusion re-derived for `[0, 10]`, and it matches what OpenBench's users do (β 0.10).
- The move to `[0, 10]` on 11-25 doubled Elo per game against `[0, 5]`. Keep it.
- A hard cap *lowers* the yield when the queue is mostly small ideas (5.4 against 7.0): a cap stops the tests
  that were about to pass. Raise β instead of capping.
- These figures assume there is always another idea waiting. When the queue is short, a dropped +2 idea is a
  real loss, and the right response is section 3.3, not a tighter test.

### 3.2 The split

5,000 games an hour is 120,000 10+0.1-equivalents a day.

| Machine | Job | Share of the two PCs | What it buys |
| --- | --- | --- | --- |
| PC1, test cores | Short SPRTs: `[0, 10]`, `BETA=0.2`, 10+0.1, through `idea-queue.sh` so the cores never wait for a person | 45% (about 54,000 games a day: 10 to 13 decisions at 4,200 a test) | The stream of single ideas and networks |
| PC1, remaining | Builds, the owner's hours, training-side CPU work | 5% | |
| PC2 | SPSA at 40+0.4 (T1, T2, T4) | 25% averaged over a month (about two weeks in four) | Section 1.4 |
| PC2 | Long tests at 40+0.4, Hash 64: the weekly stack check (3.4), the 60+0.6-rule retests, verification of tunes | 15% (about 4,500 long games a day when running) | Scaling |
| PC2 | Gauntlets: the CCRL-style one weekly (1,260 games, about 8 hours), plus the paired short gauntlet (3.4) | 7% | The only numbers on the target scale |
| PC2 | Time-odds scaling measurements (3.4), once a month | 3% | |
| RTX 5080 | Data generation and training | | The largest lever (`gap_training.md`) |
| RTX 5060 Ti | Network-against-network screens at 300,000 nodes; search screens only for changes expected above 10 Elo; data otherwise | | Keeps weak networks off the CPU |

The proposal is 45% short tests, 15% long tests, 25% tuning, 10% gauntlets and scaling, 5% slack. Today it
is about 95% short tests, 5% gauntlets, on a tenth of the hours.

### 3.3 How to stop spending most games on ideas near zero

Measured in `chesssi_history.md` 4.2: 60% of all games went to tests that did not pass, 29% to seven tests
that ran 15,000 games or more.

1. **β = 0.2** (above): a zero-Elo idea costs 3,700 games instead of 6,800.
2. **Do not send a 1 to 3 Elo idea to an SPRT alone.** At +2 it passes one time in three for 11,000 games.
   Give it a weight parameter that starts at "off" and put it in the next tune; the tune moves the weight if
   the idea helps. This is how the peers take such terms in: Alexandria `6f8c6b9` ("Useless at LTC but
   prayge a tune works that out"), `2607430` ("In Tune We Trust"), Reckless `08a4711` ("Add log terms and
   tune LMR"), PlentyChess `62246ad` ("Tune 8k iterations, while removing the worsening heuristic"). The
   tuned bundle then takes one SPRT. *This needs the owner's decision*: `AGENTS.md` says one idea per test,
   with one stated exception. The log can still give each term its own row, with the bundle's result and the
   weight the tune chose.
3. **Order the queue by expected Elo per game, not by ease.** By the table in 3.1 a +7 idea costs 3,800
   games and a +2 idea 5,700 for a quarter of the chance. The owner's 11-25 rule already says this; the log
   since then still holds search tests of terms the peers measure at 2 to 4 (negative extension, the
   improving terms, deeper and shallower re-search).
4. **Use the long retest that already exists.** A depth-dependent idea that ends positive and undecided
   goes to PC2 at 40+0.4 with the same bounds. I suggest 40+0.4 in place of the rule's 60+0.6: it is what
   Reckless, Alexandria, Obsidian and Halogen use, and it costs two thirds as much.
5. **Simplification tests.** After each tune, test removal of any term whose weight the tune drove toward
   zero, at `[−5, 0]`. Reckless merged 108 simplifications beside 154 gainers in twelve months.
6. **No pre-screens at 2+0.02** (the 10-24 study measured 24 Elo of disagreement with 10+0.1), and nothing
   below 300,000 nodes on the GPU (three wrong signs in ten at 20,000 nodes).

### 3.4 Carry-over and scaling: how to measure them, and what to change

What is known (measured, `chesssi_history.md` 3.3, 3.4): summed self-play passes of +349 became +162 on the
gauntlet (0.46). For the last release the chain is +89 summed → +51 ± 17 in one direct match → +32 on the
gauntlet. The brief says ChessSI scales worse with time than its rivals; the record's only direct evidence
is Stash 36 (64% at 10+0.1, 56.9% CCRL-style) against Stash 37 (52%, 51.1%), which is weak.

Three separate losses hide in 0.46, and each has its own measurement:

| Loss | Measurement | Cost | When |
| --- | --- | --- | --- |
| A. Passes do not add (selection bias and overlap): 89 → 51 | Direct match, new release against the last, at 10+0.1: 4,000 games (± 5) | 1.6 PC-hours | Every release |
| B. Gains shrink with time | The same match at 40+0.4, Hash 64: 2,000 games (± 7). The ratio B/A is the stack's scaling | 3.2 PC-hours | Every release |
| C. Gains against itself are not gains against others | The paired gauntlet: the same seven opponents at 10+0.1 (1,260 games, half an hour) beside every CCRL-style gauntlet, and for *both* the new and the previous release in the same session | 1 PC-hour extra | Every gauntlet |
| D. ChessSI's own time scaling against rivals' | Time odds: ChessSI at 20+0.2 against ChessSI at 10+0.1, and at 80+0.8 against 40+0.4, 2,000 games each; the same two matches for Stormphrax 6 and Viridithas 10 from the pool. If ChessSI gains fewer Elo per doubling than they do at the long pair, the deficit is in the search, and it is the tune's and the depth gates' to fix | about 30 PC-hours | Once now, again after T1 |
| E. Per-opponent scores | Copy `rating.txt` of every gauntlet into the log; three of four are missing | none | Now |

Corrections that follow from the peers' practice:

1. **Tune at long time control** (section 1). It is the one change selected directly for the gauntlet's
   conditions.
2. **A weekly stack check.** Everything accepted in the week, against the previous week's `main`, at
   40+0.4, as a `[−5, 0]` non-regression. A stack that passed short tests and fails this is bisected. This
   is Stockfish's rule in the smallest form two PCs can afford.
3. **Classes that must pass long.** Pruning margins, reductions, extensions and time management change
   value with depth (Berserk −14 → +8.7; Halogen +4 → +20). Accept them on the 40+0.4 result when the two
   disagree. Networks, move ordering and correctness fixes have carried over at both controls (net19b: +56.6
   and +49.4).
4. **Plan with the measured ratio.** One self-play Elo at 10+0.1 has bought 0.36 to 0.46 CCRL-style Elo.
   Until C and D say otherwise, every estimate in these notes should be read through it.
5. **Do not rate against Stash at 10+0.1 any more.** The 79-point gap between the two gauntlets was the
   pool.

### 3.5 What ChessSI does that the strong engines do not (method)

| ChessSI | Peers | Verdict |
| --- | --- | --- |
| One time control for every accepted change | Short and long; tunes at long | The main methodological gap |
| Bounds of about `[0, 5.2]` Elo | `[0, 2]` to `[0, 3]` Elo | Right for two PCs (3.1). The cost is that small ideas need another route (3.3 item 2) |
| α = β = 0.05 | α 0.05, β 0.10 (OpenBench); 0.05 and 0.05 (fishtest) | Raise β |
| Small-integer depth gates in the tune | Fractional units | Fix before tuning |
| Margins in raw network units | Network output on a fixed scale | Fix before tuning |
| Hash 16 at every control | 16 short, 64 long | Use 64 at 40+0.4 |
| Tests on mixed P and E cores | Not visible in the sources | Keep one test on one core type, as `AGENTS.md` says; the 12-07 gauntlet mixed them |
| Self-play sums quoted as progress | The same habit, with the same inflation (2.2) | Report the gauntlet and the direct match |
| Ten or more results missing from the log | Results in every commit or pull request | The queue script should write the row |

### 3.6 The twelve "tested near zero" techniques, from the method side

The other gap files say in what form each should return. What the method adds:

- Ten of the twelve ran under `[0, 5]` with resignation at 1.2 pawns; five were stopped under 4,000 games
  with intervals of ± 6. None of those is a measurement of a 2 to 4 Elo effect.
- The peers' own figures for these techniques are mostly +2 to +7 (history file 2.2). At +3 a fresh `[0, 10]`
  test passes 63% of the time; at +2, 33%. Retesting all twelve one by one would cost about 110,000 games
  and accept perhaps six.
- So: retest alone only those with a peer figure of +5 or more or a known defect in the first try (static
  eval in the TT with quiescence TT, capture history, node-based time management, check evasions in
  quiescence, ProbCut with the margin in the right unit). Put the rest (history pruning, futility on the
  reduced depth, cut-node LMR term, continuation correction history, deeper and shallower re-search) in as
  weight-zero parameters for T1 and T4, and let the long tune and one long SPRT of the bundle decide.
- Persistent history belongs with the tune as well: its value depends on the history scale constants, and
  it was first tested while the bonus was near zero.

## 4. Part 3: feasibility

### 4.1 How long it took others (measured: README rating tables, tags, `git rev-list --count`)

| Engine | Data | From → to (CCRL Blitz, single CPU) | Time | Commits | Notes |
| --- | --- | --- | --- | --- | --- |
| Stormphrax | own, from random weights (README:14-16); bullet | 3581 (4.1.0, 2024-03) → 3619 (5.0.0, 2024-06) | 3.5 months | 50 | one author: 425 of 435 commits |
| | | 3619 → 3674 (6.0.0, 2024-10) | 4 months | 63 | |
| | | 3674 → 3719 (7.0.0, 2025-06) | 8 months | 123 | |
| | | 3719 → 3747, 8th (8.0.0, 2026-06) | 12 months | 200 | |
| Halogen | own | 3530 (12, 2024-08) → 3629 (13, 2025-06) | 10.5 months | 88 | |
| | | 3629 → 3684 (14, 2025-07) | 34 days | 37 | eight LTC tunes, four networks, six search features |
| | | 3684 → 3695 (15, 2025-09) | 5 weeks | 40 | |
| Reckless | not stated in the repository (datagen code existed 2024-02 to 2025-05) | 3500, #68 (0.7.0, 2024-08) → 3765, #2 (0.8.0, 2025-08) | 12 months | 540 | three main authors and a hardware donor in the log |
| | | 3765 → 3767 (0.9.0, 2026-03) | 6 months | 294 | its commits sum to +610 self-play Elo over the 12 months to 2026-12 |
| ChessSI | own | 3420 (11-01) → 3582 (12-07) | 5 weeks | 26 passes | 20 a week since 11-03 on about a tenth of one PC |

- From ChessSI's level to 3700, an own-data engine with one author needed 8 to 15 months and 110 to 240
  merged changes. ChessSI's advantages: agents write code faster than one person, the GPUs make data faster
  than CPU farms, and the list of known techniques is long (62 of 89 absent). Its disadvantages: about a
  fortieth of a big instance's test games, and a test that resolves 5 Elo where theirs resolve 2.
- Above 3740 the price changes: Stormphrax paid 200 commits for 28, Reckless 294 for 2 (within its ± 13).

Training data (READMEs; details in `gap_training.md` section 5): PlentyChess 15+ billion own positions,
Caissa 20.5+ billion, Viridithas 5 to 8 billion by mid-2024, Integral "hundreds of millions of self-play
games"; Obsidian and Alexandria train on Lc0 data. ChessSI: 3.97 billion at 5,000 nodes.

### 4.2 The top of the list, as far as these sources show it

| Fact | Source |
| --- | --- |
| Reckless 0.9.0: 3767 ± 13, #2 single-CPU on CCRL Blitz | Reckless README |
| Stormphrax 8.0.0: 3747, 8th | Stormphrax README |
| So places 2 to 8 lie within about 20 Elo | computed |
| Top 30 began at 3716 on 2026-10-31 | issue #21, via `chesssi_history.md` |
| Halogen 15: 3695. Berserk: 3667 (1 CPU). Caissa: 3745 with 8 CPUs, #13 of the all-entries ranking | READMEs |
| Reckless 0.7.0 at 3500 was #68 | Reckless README |
| First place, single CPU: about 3790 | the task brief; not visible in any clone. That it is Stockfish is general knowledge, not read here |

ChessSI's 3582 is a single-thread figure and belongs on the single-CPU list: by the rows above, somewhere
between #40 and #55 (estimate). CCRL also lists multi-CPU entries (Caissa's 3745 is one); ChessSI has Lazy SMP
(+129 for 4 threads against 1 at 10+0.1, measured 10-24), untested since and with helper threads that lack
continuation history, so a multi-CPU entry would rate higher than 3582 but its place cannot be estimated from
here. CCRL gives tablebases to engines that support them.

### 4.3 A staged plan (estimates throughout)

Distances from 3582 ± 20: top 30, +134; the top-10 pack, +165 to +185; first, about +210.

| Horizon | Realistic CCRL-style rating | Where it comes from | Milestone |
| --- | --- | --- | --- |
| One month | **3630 to 3660** (+50 to +80) | T1 and T2 (+7 to +17); the defects and standard structure in the two search files, taken biggest-first through a full queue (+20 to +35 after carry-over); one network step from `gap_network.md` or `gap_training.md` (+10 to +25). This assumes both PCs run around the clock; at November's hours, halve it | Top 50 likely already held; nothing new |
| Three months | **3680 to 3720** (+100 to +140) | Two or three network generations on fresh and deeper data, the multi-layer head if it tests well, the remaining standard search features, two retunes. The rate falls from about 20 a week to under 10 as the known list empties | **Top 30 (3716): at the upper end, about one chance in three** |
| One year | **3730 to 3765** (+150 to +185) | 15 to 20 billion positions at deeper labels (what PlentyChess and Caissa hold), a threat-input network in the accumulator, routine long tunes, and a search that by then has what the peers have. From 3720 on, expect the peers' price: 10 to 20 Elo a quarter | **Top 10 (about 3745): about even. Places 2 to 5: possible, not likely** |
| #1 | Not within this plan | First place is one engine with a distributed test farm thousands of cores wide and networks distilled from Lc0 data. Reckless, with a team and a farm, has stood about 25 below it for more than a year | Not reachable by this route in a year. A goal that can be measured and met: best engine trained only on its own data (today that is the Stormphrax, PlentyChess, Viridithas group at 3745 to 3790-odd) |

What would falsify the optimistic end early: T1 passing under +5 at 40+0.4; the first deep-label generation
gaining under +5; the direct-match-to-gauntlet ratio staying under 0.5 after long-time-control selection.
Any one of these moves the three-month figure to the low end.

### 4.4 What each rule costs (estimates)

| Rule | Cost | Evidence |
| --- | --- | --- |
| Own data only | No ceiling below the top 10: Stormphrax (3747), PlentyChess (2nd on CCRL 40/15 by its README), Viridithas, Caissa and Halogen all use only their own data. The cost is compute and calendar time: peers hold four to five times ChessSI's positions at four times the nodes each. Against Obsidian or Alexandria, which download Lc0 data, it is perhaps six months | READMEs; `gap_training.md` |
| Own trainer, no bullet | No Elo ceiling. It costs engineering time for each feature bullet already has, and the risk of silent trainer defects (the notes list several in the data path). ChessSI's trainer speed, 2.0 to 2.8 million positions a second, is not the limit | `gap_training.md` |
| No tablebases | 0 to 5 Elo on the real list, where opponents that support tablebases get 4 to 6-piece sets; nothing in the project's own gauntlet, which gives them to nobody. The smallest of the three | `chesssi_history.md` 3.1; size is general knowledge, not measured |
| One idea per test | Not one of the three named rules, but it is the one that binds the method: it forces every 2-Elo term through a test that passes it one time in three | Section 3.1 |

### 4.5 The single change in resources that would matter most

**Hours, before hardware.** PC2 dedicated to testing and tuning with a queue that never waits is a five- to
tenfold increase in games over the last month, at no cost. Everything in sections 1 and 3 assumes it.

If something is to be bought or joined after that: **test cores**. A third machine of the same kind adds
50%; a place on a shared OpenBench instance, which is how every peer read here tests, could add several
times that. Whether a shared farm is compatible with the project's purpose as a benchmark of what AI can do
on its own is the owner's call. More GPU is third: by `gap_training.md` the two cards already make a billion
positions a day, and data is limited by generations and labels, not by card hours.

## 5. The method changes as a ranked list

Ranked by expected CCRL-style Elo over three months per unit of test compute. Elo figures are estimates.

| # | Change | Expected, CCRL-style | Size and cost | First experiment | Main risk |
| --- | --- | --- | --- | --- | --- |
| 1 | Keep both PCs busy: `idea-queue.sh` on PC1, PC2 for tuning and long tests | multiplies everything; +15 to +40 in three months against November's hours | no engine code; a queue file and a habit | A week with the queue never empty; count games in the log against 840,000 | The owner's use of PC1; nothing to test if ideas are not prepared ahead |
| 2 | T1: SPSA of 44 search constants at 40+0.4 on PC2 | +5 to +12 | 1 to 2 days of code (section 1.4), 60,000 games, 4 days of PC2, then one long SPRT | Section 1.4, T1 | The tune finds a local gain at 40+0.4 that is flat at 80+0.67; or the fractional rewrite changes the search before the tune (bench must match first) |
| 3 | `BETA=0.2` on short tests | +44 to +59% Elo per test game; +5 to +15 in three months | none: an environment variable; needs the owner's yes | Replay the saved SPRT game files of the 18 new-setup tests through both rules; then switch | Good small ideas dropped more often (a +3 idea passes 45% instead of 63%) |
| 4 | Small terms enter through the tune, tested as one bundle | +5 to +15 | each term a weight PARAM; one long SPRT per bundle; needs the owner's decision on the one-idea rule | Five terms from 3.6 at weight zero in T1 | A bundle hides a harmful term; the simplification tests are the guard |
| 5 | Margins in network-independent units | 0 to +4 now; stops every new network from detuning the search | half a day; bench unchanged | Refactor, `make test`, bench equal | A network whose scale constant is wrong shifts every margin at once |
| 6 | T2: time-management tune | +2 to +5 | 10 PARAMs, 40,000 games, 2.7 days | Section 1.4, T2 | Gains at 40+0.4 that lose at 10+0.1 or under CCRL's increment-heavy control |
| 7 | T4: retune after each network and each five search changes | +2 to +4 each, +6 to +12 in three months | 40,000 games each | After the next network | Diminishing; stop when two in a row fail |
| 8 | Weekly stack check and long retests at 40+0.4 | +3 to +8 by removing short-only gains and rescuing depth-dependent ones | 4,000 to 8,000 long games a week | This week's accepted set against last week's `main` | Costs 15% of the games for a result that is usually "fine" |
| 9 | Measurements A to E of section 3.4 | 0 directly; decides where the other 0.54 went | about 36 PC-hours once, 6 a release | Time-odds matches D | The answer may be "pool compression", which nothing fixes |
| 10 | GPU retunes at a million nodes on the 5060 Ti | 0 to +5; frees PC2 | the kernel must expose the 44 parameters | One GPU tune and one CPU tune from the same start; compare the direction of change per parameter | The 10-31 result repeats: GPU gains that the CPU does not see |

## 6. Considered and rejected

- **Tuning at 10+0.1 because it is four times cheaper.** Five measured cases of tunes that gain at their own
  control and lose at another; ChessSI is rated at eight times 10+0.1.
- **A GPU tune at 300,000 nodes as the main tune.** Same depth as 10+0.1, same objection; and it takes the
  5080 from data.
- **Tightening the bounds to the peers' `[0, 2]` or `[0, 3]`.** Computed: `[0, 5]` nElo yields half the Elo
  per game of `[0, 10]`. Their bounds fit farms forty times larger.
- **A hard game cap on SPRTs.** Lowers the yield on small ideas (3.1).
- **Tuning all 188-odd parameters a peer has.** ChessSI does not have the features those parameters belong
  to; expose constants as features arrive.
- **Bayesian or model-based tuners in place of SPSA.** No engine read here uses one for search constants;
  no evidence to weigh.
- **Renting cloud cores for tests.** This session's own 4-core machine shows the problem: shared cores with
  another tenant, unusable for Elo. Not ruled out for dedicated instances, but that is a purchase decision.
- **Rating at 10+0.1 against Stash to save gauntlet time.** The pool explains the 79-point gap.

## 7. Not done, and limits of this note

- No games were played; every Elo figure for ChessSI is an estimate from other engines' measurements and
  two simulations.
- Pull-request bodies of PlentyChess, Stormphrax, Viridithas and Integral were not readable, so their tune
  results are missing from 1.1 and those engines are missing from 2.2.
- Failed tests leave no trace in commit messages: the peers' total game counts and pass rates are unknown.
- The CCRL list itself could not be fetched; section 4.2 rests on four READMEs, the owner's note of 10-31
  and the brief.
- The SPSA simulation assumes a smooth quadratic loss; real parameters are lumpy and interact. Its use is
  the shape (half by 12,000 pairs, four fifths by 60,000), not the Elo.
- The classification in 2.2 is by subject-line keywords.

## 8. Things to hand the owner as decisions

1. β = 0.2 on short tests (proposed 10-24, never decided).
2. Small terms through the tune as a bundle, each with its own log row (an exception to one idea per test).
3. 40+0.4 in place of 60+0.6 as the long control.
4. PC2 dedicated to tuning, long tests and gauntlets.
5. Whether the stated goal becomes "best own-data engine" with first place as the direction, not the target.

## 9. Reproduction

Scripts are in the session scratchpad, `work/method/` (not in the repository):

| Script | What it computes |
| --- | --- |
| `mine.py` | Parses every OpenBench result block in the reference clones' commit messages; classes by subject; tables 2.1 and 2.2 |
| `equiv.py` | Games and 10+0.1-equivalents in passing tests; gainer size distribution (section 0 item 1, 2.3) |
| `sprt_sim.py` | Pass probability, mean games and Elo per 100,000 games for six SPRT settings (3.1) |
| `spsa_sim.py` | Elo recovered by the fishtest schedule against pairs played (1.3) |

Commands for the tune commits: `git -C <engine> log -i --grep=spsa --grep=tune --format='%h %ad %s%n%b'`.
