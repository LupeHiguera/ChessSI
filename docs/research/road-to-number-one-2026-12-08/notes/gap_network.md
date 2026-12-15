# Network architecture and inference: the gap to the strongest engines

Claude Fable 5.2, 2026-12-09. ChessSI at `main` `cc5b7ba`; reference engines at their December 2026 heads in the
prepared clones. Companion to `chesssi_nnue.md` and `chesssi_profile.md`, which this note cites as "nnue map" and
"profile map".

How to read it:

- **Code**: read from a source file at the cited line.
- **Recorded**: a test result quoted from a commit message or a notes file in that engine's repository.
- **Measured here**: run for this note on the 4-core cloud Xeon (2.1 GHz, `-march=alderlake`, one pinned core).
  Ratios should carry to the 265K roughly; absolute nanoseconds do not.
- **Estimate**: my own arithmetic or judgement, marked as such.

Not reachable: pull-request texts. The GitHub API is not enabled for these repositories in this session, so
results that PlentyChess, Stormphrax, Integral and Viridithas (for its threat-input step) keep only in pull
requests are missing. Stockfish, Reckless, Alexandria, Obsidian, Berserk and Viridithas' notes file carry their
results in the repository and are quoted below.

## 0. The short version

1. **Every engine studied has the same network shape today, and ChessSI has the 2024 shape.** Ten of twelve
   (all but Obsidian, last changed 2025-09, and Clover, 2025-09) feed about 60,000 "threat" inputs (which piece
   attacks which piece, from where) into the first layer, incrementally; seven of those also feed 4,560
   pawn-pair inputs. Eleven of twelve have a small multi-layer head after the pairwise activation (16 or 32,
   then 32 or 64, then 1). The threat-input engines' first layers are 512 to 1,024 wide. ChessSI has 1,024
   units, one linear output layer, and a separate 128-unit stream of 3,072 coarse threat features rebuilt at
   every evaluation.
2. **Spend the speed margin on inputs and on the head, not on width.** When threat inputs arrived, Stockfish
   went from 3,072 units to 1,024, Reckless from 1,024 to 384 (now 768), Alexandria from 1,536 to 512 (now 1,024),
   Berserk to 512. Widening past 1,536 to 2,048 measured zero or negative at long time controls in Viridithas
   three times. ChessSI's own 1,536 lost to 1,024 by 5.6 Elo.
3. **The first step is the multi-layer head, because all of its code already exists** (loader, trainer option,
   GPU kernel) and no network was ever tested. Four engines recorded +5.4 to +13.5 Elo for it at 40+0.4 or
   60+0.6 (five results). Measured here: it costs 67 ns more per evaluation than net41, about 6% of speed.
4. **The leaf threat stream should be replaced, not extended.** Measured here on 4,313 self-play positions: the
   full threat feature set has 16.5 active features per position and changes 5.5 of them per move. At a 768-wide
   first layer that is about the same work per node as today's 1,024 units plus the leaf stream (estimate:
   0.85 to 0.95 times today's speed). Until then keep it, feed it into the head, and zero its 512 untrained rows.
5. **The king-bucket layout is not the anomaly.** Nine of the twelve engines give every square of ranks 1 and 2
   its own bucket, exactly as ChessSI does (Halogen and Clover are coarser; Integral's map was not read); four
   use 16 buckets and three use 32. The only measured
   bucket-count step (Alexandria, 16 to 32) gained 10.6 Elo. Rebuilds are expensive here because of cache misses
   on an 18.9 MB table on small pages, which the aligned huge-page build already addresses.
6. **No inference trick the peers use is an exact speedup for today's network beyond the two the profile map
   found** (aligned huge-page tables; the threat-stream loop). Their other techniques (sparse second layer,
   int8 threat rows, lazy updates, neuron reordering) apply only after the head or the threat inputs exist.
7. **Free and absent:** every peer scales the network's output by the fifty-move counter and by material.
   ChessSI does neither. Recorded gains are +1.5 to +2.6 Elo.
8. Sum of the network steps, estimate: +15 to +45 Elo under CCRL-style conditions over several weeks. That is a
   real part of the 170 to 200 Elo to the top, and not most of it.

## 1. What the strongest engines' networks look like

All **Code**, from the cited files. "Pairwise" means the first layer's two halves are clamped and multiplied, as
in ChessSI. File sizes are computed from the constants (weights only), not measured.

| Engine (head) | Board inputs | Threat and pawn inputs | First layer | Head after pairwise | Output buckets | Quantisation | Size |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **ChessSI** `cc5b7ba` | 768 × 12 king buckets, mirrored | separate leaf stream: 3,072 → 128, from scratch at each evaluation | 1,024 | none: one linear layer over 1,152 products | 8 by piece count | int16 everywhere | 19.7 MB |
| Stockfish `feb944e2` | 704 × 32 king squares (mirrored) × 3 material blocks = 67,584 (`features/k32h3.h:73-103`) | 59,808 threats + 4,560 pawn pairs (`full_threats.h:43`, `pp_3wide.h:36-41`) | 1,024 (`nnue_architecture.h:40-50`) | 32 with squared and clipped copies → 32 the same → 1, plus a skip | 192 "layer stacks" (piece count, queen, pawn spread, officers) | int8 first layer, integer head | about 135 MB |
| PlentyChess `6e2cfc7` | 768 × 12, mirrored (`src/nnue.h:10-22`) | 59,808 + 4,560 (`src/threat-inputs.h:16-20`) | 1,024 | 16, dual activation → 32 → 1, skip from layer 2 (`src/nnue.h:23-27, 109-114`) | 8 | int16 board, int8 threats, int8 layer 2, float after | about 85 MB |
| Stormphrax `788fcf7` | 16 buckets, mirrored, king planes merged (`src/eval/arch.h`) | threats + pawn-pawn | 1,024 | 32, dual → 64 → 1, skip across layer 2 | 8 | 8-bit first-layer scale, 7-bit layer 2 | about 89 MB |
| Reckless `8d7d1dd` | 768 × 10, mirrored (`src/nnue.rs:84, 102-111`) | 66,864 threats, int8 (`src/nnue.rs:358`) | 768 (`:87`) | 16 → 32 → 1 (`:88-89`) | 8, uneven piece-count map (`:114-122`) | int16 board, int8 threats, int8 layer 2, float after | about 63 MB |
| Viridithas `976673b` | 704 × 16, mirrored, king planes merged (`src/nnue/network.rs:48-53, 105-114`) | 59,808 + 4,560 (`:55-59`) | 1,024 (`:61`) | 32 → 32 → 1 (`:64-67`) | 8 | int16 / int8 / float | about 89 MB |
| Alexandria `bae8079` | 768 × 32, mirrored (`src/nnue.h:18-19, 51-59`) | 59,808 + 4,560, int16 (`:20-24, 70`) | 1,024 (`:28`) | 16, dual → 32 → 1 (`:29-31`) | 8 | int16 first layer, int8 layer 2, float after | about 182 MB |
| Berserk `4dc442f` | 768 × 16, mirrored (`src/nn/defs.h:23-25`, `accumulator.c:27-34`) | 59,808 + pawn pairs, int8 (`defs.h:26-28`) | 512 (`defs.h:29`) | 16 → 32 → 1 (`defs.h:33-34`) | 8 | int16 / int8 | about 46 MB |
| Obsidian `720614a` (2025-09) | 768 × 13, mirrored (`src/nnue.h:25, 30-40`) | none | 1,536 (`:26`) | 16 → 32 → 1 (`:27-28`) | 8 | 255 / 128 | about 31 MB |
| Caissa `f5b4b27` | 768 × 32 (`src/backend/PackedNeuralNetwork.hpp:12-13`) | 60,144 threats (`:15`) | 768 (`:16`) | 16 → … → 1 | 16: piece count × any queen (`:19-20`) | int16 / int8 | about 84 MB |
| Integral `f8ad0c41` | 16 buckets (`shared/nnue/definitions.h:28`) | 59,808 + 4,560 (`:13-14`), plus fifty-move-counter input rows (`:21-27`) | 1,024 (`:17`) | 16 → 32 → 1 (`:18-19`) | 8 | 255 / 128 | not computed |
| Halogen `fe9b4da` | 768 × 8 king buckets (`src/network/inputs/king_bucket.h:10-19`) | threats (`src/network/inputs/threat.h:187-188`) | 768 (`src/network/arch.hpp:17`) | 16 → 32 → 1 (`:18-19`) | 8 | not read | not computed |
| Clover `e647926` (2025-09) | 768 × 7 (`src/net.h:98-99`) | none | 1,280 (`:100`) | none | not read | int16 | about 14 MB |

King-bucket layouts (own king's square after mirroring to files a-d; one row per rank from rank 1):

| Engine | Buckets | Rank 1 | Rank 2 | Rank 3 | Rank 4 | Ranks 5-8 |
| --- | ---: | --- | --- | --- | --- | --- |
| **ChessSI** | 12 | one per file | one per file | 8 8 9 9 | as rank 3 | 10 10 11 11 |
| PlentyChess | 12 | one per file | one per file | 8 8 9 9 | 10 | 11 |
| Reckless | 10 | one per file | one per file | 8 | 9 | 9 |
| Obsidian | 13 | one per file | one per file | 8 8 9 9 | 10 | 11 (5-6), 12 (7-8) |
| Stormphrax, Viridithas, Berserk | 16 | one per file | one per file | one per file | as rank 3 | 2 × 2 blocks |
| Stockfish, Alexandria, Caissa | 32 | one per file | one per file | one per file | one per file | one per file |
| Halogen | 8 | one per file | 4 4 5 5 | 6 | 6 | 7 |
| Clover | 7 | coarser (table not read) | | | | |
| Integral | 16 | not read | | | | |

Inference techniques, by engine (**Code**):

| Technique | Where peers do it | ChessSI |
| --- | --- | --- |
| Refresh cache per king bucket (Finny table) | PlentyChess `src/nnue.cpp:206-234`; Stockfish `nnue_accumulator.cpp:58, 122`; Alexandria `src/nnue.cpp:616-623`; Stormphrax `src/eval/nnue_state.h:111` | Yes (`src/nnue.cpp:255-294`) |
| Lazy updates: compute an accumulator only when it is evaluated, walking back to the last computed one | Stockfish `nnue_accumulator.cpp:94-155`; PlentyChess `src/nnue.cpp:169-170`; Reckless `src/nnue.rs` (`can_update_pst`, `can_update_threats`); Stormphrax `nnue_state.h:115` | No. Eager in `do_move`; 3.5 to 6.4% of updates are never read (profile map, section 3) |
| Second layer computed only over non-zero inputs (index list from byte masks, then `vpdpbusd`) | Stockfish `layers/affine_transform_sparse_input.h:63, 124-126`; PlentyChess `src/nnue.cpp:430-521`; Alexandria `src/nnue.cpp:752-768`; Stormphrax `src/eval/nnue/arch/multilayer.h:98-147`; Berserk `src/nn/evaluate.h:22` | Only in the unused CSNL path (`src/nnue.cpp:417-498`) |
| First-layer neurons reordered so non-zero outputs cluster; weights pre-permuted so `packus` needs no fix-up | PlentyChess `src/nnue.h:212-270`; Stockfish `nnue_feature_transformer.h:107, 166-177` | No. The CSNL path permutes at run time (`src/nnue.cpp:455`) |
| int8 rows for threat inputs, widened on the fly | PlentyChess `src/nnue.h:107`; Reckless `src/nnue.rs:358`; Stockfish `nnue_feature_transformer.h:101` | Not applicable yet |
| Aligned weights and accumulators | PlentyChess `src/nnue.h:36, 85, 99, 106`; Stockfish `nnue_architecture.h` (`alignas(CacheLineSize)`); Reckless `src/nnue.rs:429` | No (nnue map 2.5) |
| AVX-512, VNNI, VBMI2 and NEON paths | all of the first six | AVX2 and AVX-VNNI only, which is all the 265K has |
| Output scaled by material and by the fifty-move counter | Stockfish `src/evaluate.cpp:43-47`; Obsidian `src/search.cpp:376`; Reckless `src/evaluation.rs:4-8`; Stormphrax `src/eval/eval.cpp:50-54`; PlentyChess `src/evaluation.cpp:11-18` | No (nnue map 1.7) |

## 2. What each architecture step measured in other engines

All **Recorded**. Elo is logistic with the 95% interval as the engine reported it. "Fixed nodes" games ignore
speed, so they show the evaluation gain before its cost. These engines were between about 3600 and 3790 on the
CCRL scale when they ran the tests; draw rates there compress Elo, so the same step may be worth a little more
for ChessSI.

### 2.1 Multi-layer head

| Engine, commit | Change | Fixed nodes | Short time control | Long time control |
| --- | --- | --- | --- | --- |
| Reckless `7694b70` (2025-06-29) | `(768×4 → 1024)×2 → 1` to `→ 16 → 32 → 1` | +27.80 ± 7.15 (4,146 games, 25,000 nodes) | +8.45 ± 4.00 (7,980, 10+0.1) | **+13.52 ± 4.94** (4,448, 60+0.6) |
| Viridithas "hyperstition" (`notes/networkhistory.txt:604-613`) | 2,048 wide, pairwise → 16 → 32 → 1 against the same width with one layer | +42.88 ± 10.08 (2,036) | | **+9.44 ± 4.12** (7,028, 40+0.4) |
| Obsidian `d89064e` (2025-01-24) | "New NNUE architecture" (the 16 → 32 → 1 head) | | | **+7.73 ± 3.35** (9,482, 40+0.4) |
| Alexandria `39a847e` (2024-08-13) | `(768 → 1536)×2 → pairwise → 16 → 32 → 1` | | −8.48 ± 5.14 (5,488, 8+0.08) | +9.26 ± 4.11 (40+0.4); reverted two weeks later for stability (`e7dbe7f`) |
| Alexandria `c63acee` (2026-01-18) | the same idea again, kept | | | **+5.40 ± 3.05** (12,734, 40+0.4) |
| Stockfish `a6d055d7` (2026-02-13) | second layer 16 → 32 | | failed: 189,184 games, W 49,649 L 49,635 | passed `<0.5, 2.5>` in 37,902 games (60+0.6) |
| Alexandria `d046320` (2026-02-14) | dual activation on the second layer | | +1.89 ± 1.51 (55,118) | +2.24 ± 1.71 (38,084) |
| Viridithas "brackish" (`:1533-1539`) | dual activation on layers 2 and 3 | | −5.52 ± 2.61 (20+0.2); failed | |
| Viridithas "rubicon", "muscle" (`:1501-1525`) | skip connection; third layer 64 | | −10.23 ± 2.61; −9.36 ± 1.86 | |

### 2.2 Threat inputs, and the width that goes with them

| Engine, commit | Change | Fixed nodes | Short | Long |
| --- | --- | --- | --- | --- |
| Stockfish `8e5392d7` (2025-11-11) | threat inputs; first layer 3,072 → 1,024 | | passed `<0, 2>` in 63,424 games | passed `<0.5, 2.5>` in 27,876 (60+0.6) and in 12,458 at very long control; "LTC elo estimate on ARM: 13.9 ± 1.9" |
| Reckless `5bc41e8` (2025-12-03) | 79,856 threats; first layer 1,024 → 384 | **+53.39 ± 2.35** (40,174) | +4.23 ± 2.67 (18,460, 8+0.08) | +6.90 ± 3.45 (9,166, 40+0.4) |
| Reckless `4fc03f7` (2025-12-11) | 384 → 512 | +15.63 ± 2.22 | | +2.73 ± 2.10 (23,066, 120+1.2) |
| Reckless `d52b702` (2026-02-13) | 512 → 768 | +19.57 ± 2.08 | **−2.62 ± 2.46** (20,002) | +0.47 ± 1.35 (60,046, 40+0.4, not passed); +2.21 ± 1.77 with 8 threads |
| Reckless `332fb01` (2026-02-06) | piece → king threats removed (6.4 MB less) | | +2.63 ± 1.98 (4+0.04) | +0.08 ± 1.24 (non-regression) |
| Alexandria `8989ede` (2026-10-12) | threats; first layer 1,536 → 512 | | **+15.53 ± 5.50** (4,208) | **+13.43 ± 4.96** (4,478, 40+0.4) |
| Alexandria `c0b2795` (2026-10-14) | 512 → 768 | | +2.01 ± 1.59 (47,254) | +7.01 ± 3.48 (9,066) |
| Alexandria `63dc751` (2026-10-28) | 768 → 1,024 | | +4.89 ± 2.87 (14,218) | |
| Berserk `90e053b` (2026-10-31) | 16 buckets + 60,144 threats → 512, trained with bullet | | | +3.27 ± 2.10 (26,692, 60+0.6); later networks +4.03 ± 1.85 and +7.22 ± 3.35 |

### 2.3 Pawn-pair inputs

| Engine, commit | Short | Long | Speed |
| --- | --- | --- | --- |
| Stockfish `f4bcd404` (2026-07-20) | failed: 144,768 games, W 38,003 L 38,051 | passed `<0.5, 2.5>` in 189,888 games; passed at two longer controls | "3.5% slowdown overall" after optimisation, 10% before |
| Alexandria `e08aa6d` (2026-10-18) | +12.78 ± 4.87 (4,976) | **+13.50 ± 4.90** (4,378) | |
| Berserk `e0ba53c` (2026-11-01) | | +1.92 ± 1.69 (40,002, 60+0.6) | |

### 2.4 King buckets and width without threat inputs

| Engine, commit | Change | Result |
| --- | --- | --- |
| Alexandria `829daf4` (2026-11-02) | 16 → 32 king buckets | **+10.58 ± 4.33** (5,682, 40+0.4) |
| Reckless `9d8cff5` (2025-06-15) | king buckets introduced | fixed nodes +25.48 ± 8.34; +3.40 ± 2.53 at 8+0.08; +6.84 ± 3.92 at 40+0.4 |
| Stockfish `5c4cef0b` (2026-10-13) | 32 king squares × queen presence, 32 layer stacks, int8 first layer | passed short and long; "all three single addition ablations failed non-reg SPRT against branch" |
| Alexandria `073910a` (2024-12-15) | 2,048 → 1,536 with 16 buckets | **failed short** −1.27 ± 2.36 (23,332); **passed long** +12.89 ± 4.88 (4,800) |
| Alexandria `8bf2e69` (2024-10-11) | 1,536 → 2,048, one layer | +6.24 ± 3.30 (10,632, 40+0.4) |
| Viridithas "pendragon" v2 (`:568-590`) | 1,536 → 2,048, 16 buckets, more data | fixed nodes +31.64 ± 8.76; +0.51 ± 3.01 at 8+0.08; +4.83 ± 2.85 at 40+0.4 |
| Viridithas "hapax" (`:1541-1566`) | scaled up to 2,048 (with the head) | fixed nodes −2.31 ± 2.69; −1.65 ± 2.24 at 8+0.08; **−3.08 ± 2.69** at 40+0.4 |
| Viridithas "sentinel" (`:1648-1662`) | 2,048 → 2,560 | fixed nodes +19.04 ± 6.60; **−0.21 ± 1.33** at 80+0.8 (about 62,000 games) |
| Viridithas "sibilant" (`:1845-1847`) | L1 penalty on first-layer outputs, for sparsity | +5.90 ± 3.11 at 40+0.4 |
| Berserk `af49c08` (2026-08-22) | non-zero search in the first-layer output and packed magics, 5.7% faster | +8.40 ± 3.18 (11,046, 10+0.1) |
| Alexandria `1b699f2` (2026-02-07) | non-zero-only second layer | −0.04 ± 1.34 (57,820, 6+0.06) |

### 2.5 Output scaling

| Engine, commit | Change | Result |
| --- | --- | --- |
| Alexandria `cc48ec4` (2023-09-13) | evaluation damped as the fifty-move counter grows | +2.61 ± 2.09 (50,336, 8+0.08) |
| Berserk `5c206a6` (2023-03-21) | the same | +1.98 ± 1.58 (87,056, 8+0.08); +1.45 ± 1.05 (188,928, 40+0.4) |
| Obsidian `e11fbdc` (2025-04-05) | pawn count added to material scaling | −2.10 ± 2.12 short; +2.04 ± 2.37 at 30+0.3 |

### 2.6 What the table says

- The head is worth 5 to 13 Elo at long controls and little or nothing at short ones (Reckless +8.5, Alexandria
  −8.5 at 8+0.08 to 10+0.1). **ChessSI's 10+0.1 test will understate it.** AGENTS.md already allows the 60+0.6
  retest for exactly this case.
- Threat inputs are a very large evaluation gain (+53 at fixed nodes in Reckless) that the speed cost nearly
  cancels at short controls (+4) and partly at long ones (+7 to +14). Every engine narrowed the first layer to
  pay for them and then widened again in steps worth +0.5 to +7 each.
- Width alone stopped paying at 1,536 to 2,048 for one-layer and multi-layer networks without threat inputs.

## 3. Measured here

### 3.1 What a head and a wider first layer cost in ChessSI's own code

Method: a driver linked against ChessSI's sources sets each of 4,313 self-play positions (45 games,
`chesssi datagen`, seed 9091), times 32 `NNUE::evaluate` calls per position, then times `do_move` + `undo_move`
four times for every legal non-king move. Six alternating rounds per network, minimum reported. The synthetic
networks reuse net40's trained first layer (columns repeated to widen it, pairs kept together) with a random
head, so the non-zero pattern of the head's input is realistic and the scores are meaningless. Files:
`scratchpad/work/gap-network/exp/{mknets.py, drv.cpp, timing.txt}`.

| Network | `evaluate`, ns | `do_move` + `undo_move`, ns | Spread of `evaluate` over six rounds |
| --- | ---: | ---: | --- |
| no network | | 20.9 | |
| net40: 1,024, linear output (CSNO) | 72.3 | 126.0 | 72.3 to 79.1 |
| **net41: 1,024 + leaf threat stream (CSNT)** | **124.6** | 126.9 | 124.6 to 135.6 |
| 1,024 with the 16 → 32 → 1 head (CSNL) | 192.0 | 128.3 | 192.0 to 198.4 |
| 1,536, linear output | 107.1 | 170.4 | 107.1 to 111.6 |
| 1,536 with the head | 291.4 | 165.4 | 291.4 to 314.2 |
| 2,048, linear output | 138.3 | 210.8 | 138.3 to 145.3 |
| 2,048 with the head | 381.4 | 206.0 | 381.4 to 489.4 |

Also measured: with net40's first layer, **48.1% of the head's 4-byte input blocks are non-zero** (123 of 256 at
1,024 units; the same share at 1,536 and 2,048). That network was never trained to be sparse.

Predicted speed against net41 (**estimate**: the differences above times the profile map's counts of 0.92
evaluations, 0.93 updates and 0.07 to 0.10 rebuilds per node, on a 909 ns node; costs inside the search are
about 1.3 to 1.5 times the driver's because the caches are colder, so the true slowdowns are probably a little
larger):

| Change from net41 | Extra per node | Speed | Charge at 50 to 70 Elo per doubling |
| --- | ---: | ---: | ---: |
| Head, leaf stream dropped (1,024) | +62 ns | 0.94 | −5 to −7 |
| Head, leaf stream kept and fed into it (1,024) | about +125 ns | 0.88 | −9 to −13 |
| 1,536, linear output, leaf stream dropped | +48 ns | 0.95 | −4 to −5 |
| 1,536 with the head | +213 ns | 0.81 | −15 to −21 |
| 2,048 with the head | +358 ns | 0.72 | −24 to −33 |

For scale: the leaf threat stream is 12.2% of search time (profile map), which is 9 to 13 Elo of speed by the same
rule, so its +8.46 ± 6.28 net result means roughly +18 to +21 at equal nodes.

### 3.2 How many threat features a position has, and how many a move changes

Method: `exp/thr.cpp` builds Stockfish's feature set (attacker piece and square, attacked piece and square, with
the exclusions of `full_threats.h:46-53`, pawn-pawn kept) for the same 4,313 positions, and again after each of
117,794 legal moves.

| Quantity | Value |
| --- | ---: |
| Threat features active per position | **16.5** mean, 50 maximum (3.1 of them pawn attacks pawn) |
| ChessSI's leaf-stream features per evaluation, for comparison | 6.5 (nnue map 1.5) |
| Threat features changed by a non-king move (removed plus added) | **5.5** mean, 25 maximum; 72.5% of moves change fewer than 8, 99.2% fewer than 16 |
| Threat features changed by a king move | 0.3 |
| Pawns per position; pawn pairs on the same or adjacent files | 8.5; 13.9 |
| King moves among legal moves | 12.5% (14,745 of 117,794) |

These positions are spread evenly over the game (the output buckets are near-uniform, nnue map 1.6); the opening
has about 40 active threats.

**Estimate** of the speed of full threat inputs in ChessSI, in units of "one int16 row of 1,024": today an update
is about 2.4 rows per perspective. A 768-wide int8 threat row is about 0.4 to 0.5 of that unit, so 5.5 to 7
changed rows are 2.5 to 3.5 units, and the board rows at 768 are 1.8. The update goes from 2.4 to about 4.5 to 5
units, 20.5% of node time to about 40%. The leaf stream (12.2%) goes away, the output layer shrinks by a quarter
(−2%), and finding the changed threats costs a few percent. Net: **0.85 to 0.95 times today's speed at 768 units
with the linear output**, 0.8 to 0.9 with the head as well. The weights grow from 19.7 MB to about 60 MB, so the
huge-page build stops being optional.

## 4. The four questions

### 4.1 How to spend the 2.3 to 3.4 times speed margin

| Candidate | Gain, CCRL-style (estimate) | Speed on the 265K (ratio, from 3.1 and 3.2) | Training on one RTX 5080, own trainer (estimate) | Data |
| --- | --- | --- | --- | --- |
| Head on the 1,024 layer, leaf stream fed into it | +4 to +12 | 0.88 | as net41: about 9.5 h for stage 1 at the docstring's 2.8M positions/s (net41's own time is not recorded) | the present 4.0B is enough: the head adds about 136,000 weights |
| Full threat inputs at 768, replacing the leaf stream | +6 to +20 on top | 0.85 to 0.95 | about twice the first-layer work (18 board + 16.5 threat rows per position against 18 + 6.5 small ones): 16 to 20 h | 45.9M new weights; each threat row is seen about 1.1M times per epoch at 4.0B positions against 7.8M for a board row. Enough to start; more data helps more than before |
| Pawn-pair inputs (4,560) | +2 to +10 on top | 0.97 (Stockfish: 3.5%) | +14 rows per position: about +25% | no concern: 3.5M weights at 768 |
| 16 or 32 king buckets | +1 to +6 | 0.99 (rebuilds rise from 10.4% toward 12.5% of moves) | as now; the factoriser already exists | 32 buckets: each row seen 2.9M times per epoch against 7.8M now |
| Dual activation, wider second layer | 0 to +3 | 0.98 to 0.99 | as now | none |
| 1,536 or 2,048 with the head, no threat inputs | −5 to +6 | 0.81; 0.72 | 1.5 and 2 times net41's | wider layers want more data; Viridithas' wide networks used 5 billion and more (`networkhistory.txt:514`) |

So: head first (cheapest, code exists), then threat inputs with a narrower layer (largest), then pawn pairs,
then bucket count. Width is last, and only as the step-by-step regrowth the peers did after threat inputs.

### 4.2 The leaf threat stream: keep, fix or replace

Replace, in two moves.

- **Now (keep and fix):** it is worth its 12% of time (+8.46 ± 6.28 net). Zero its 512 king rows, which hold
  random initial values and fire in the 1.15% of evaluations made in check (nnue map 1.1, 7.9). When the head
  arrives, feed the stream's 128 products into it rather than dropping it: a plain CSNL network gives up the
  stream's +8.5 to buy the head's +5 to +13 and would probably test level against net41.
- **Do not extend it:** the 6,144-feature vocabulary and the incremental version (0.89 to 0.94 times the speed,
  IDEAS.md:132) are improvements to a design no strong engine uses.
- **Then replace it** with the standard threat inputs inside the first layer (gap 2). The stream identifies
  the attacked piece and the class of attacker; the standard set identifies attacker, target and both squares,
  costs 16.5 rows instead of 6.5 but is updated incrementally at 5.5 changes a move, and measured +53 Elo at
  fixed nodes in Reckless against the stream's roughly +20.

### 4.3 King buckets and the 10.4% rebuild rate

- **Peers pay the same rate or more.** PlentyChess's 12-bucket map is ChessSI's on ranks 1 and 2 and coarser
  above; Reckless (10), Obsidian (13), Stormphrax, Viridithas and Berserk (16) all give each square of the first
  two ranks its own bucket; Stockfish, Alexandria and Caissa (32) rebuild on every king move, which measured
  here would be 12.5% of legal moves.
- **The one recorded bucket-count test went the other way:** Alexandria 16 → 32, +10.58 ± 4.33 at 40+0.4.
- **So a coarser map is the wrong fix.** A rebuild costs 3.6 to 7 ordinary updates here (nnue map 2.3, profile
  map section 3) because it fetches about six 2 KB rows from an 18.9 MB table on 4 KB pages: rebuilds are 3.5% of
  instructions and 36% of last-level cache misses (profile map 2.2). The profile map's huge-page build is the
  fix. The peers' fused, tiled refresh loop (PlentyChess `src/nnue.cpp:332-355`) was tried there as E3 and gained
  nothing, for the same reason.
- **Suggestion:** keep 12 until the head and threat inputs are in; then train the 16-bucket map the trainer
  already has (`nnue/train.py:60-91`) and the 32-bucket map as two network tests.

### 4.4 Inference techniques that would be exact speedups here

| Technique | Exact for today's network? | Saving |
| --- | --- | --- |
| 64-byte-aligned weights and accumulators on huge pages (all peers align) | Yes; the profile map's E1 and E8 | measured there: 3 to 21%, median 11% |
| Threat stream: reuse the result when the same accumulator frame is evaluated twice (null-move child, singular re-search) | Yes: the stream depends on the board only, and 7.5% of evaluations read a frame already evaluated (nnue map 2.4) | about 0.9% (estimate: 7.5% of 12.2%) |
| Threat stream: list the rows, then add them | Yes; profile map 7.5 | 1 to 3% (estimate there) |
| Lazy accumulator updates | Yes | about 1%: only 3.5 to 6.4% of updates are never read |
| Non-zero-only second layer, neuron reordering, pre-permuted `packus`, `mulhi` pairwise (one clamp fewer) | Only for the CSNL head, where the first already exists; the others are exact additions to it | unmeasured; the head's input is 48% non-zero today |
| int8 threat rows, paired widening, fused board-and-threat tiles | Only after gap 2 | Berserk `a70679c`: about 2%; Stockfish pawn pairs: 10% slowdown cut to 3.5% by such work |

Nothing else in the peers' inference code applies to a one-layer int16 network. The exact speed left in today's
network is what the profile map already listed.

## 5. The gaps, ranked by expected Elo per unit of test compute

A network step costs one training run on a GPU plus one or two SPRTs; the GPUs are otherwise generating data, so
I count a training run as about two small CPU tests' worth of the project's scarce resource. Engineering is done
by agents and is not the scarce resource.

### Gap 1. Multi-layer head on the existing first layer

1. **Peers:** eleven of twelve. Stockfish `src/nnue/nnue_architecture.h:45-47, 52-63` (1,024 → 32 → 32 → 1);
   PlentyChess `src/nnue.h:23-27, 109-114` and `src/nnue.cpp:391-521`; Reckless `src/nnue.rs:87-89, 361-366`;
   Obsidian `src/nnue.h:26-28`; Alexandria `src/nnue.h:28-31`.
2. **ChessSI:** one linear layer over 1,152 products (`src/nnue.cpp:603-605, 756-845`). The CSNL loader and
   forward pass exist (`src/nnue.cpp:111-198, 417-596`), so does the trainer option
   (`nnue/fast_streaming/train.py:1728`) and the GPU kernel switch (`gpu/datagen.cu:408, 663`). No network was
   ever trained or tested (nnue map 1.8). `--mlp` and `--threat-hidden` exclude each other
   (`fast_streaming/train.py:1199`), and `check_inference.py` has no CSNL reference.
3. **Evidence:** section 2.1. Reckless +13.52 ± 4.94 at 60+0.6; Viridithas +9.44 ± 4.12 and Obsidian
   +7.73 ± 3.35 at 40+0.4; Alexandria +5.40 ± 3.05 and +9.26 ± 4.11 at 40+0.4 but −8.48 ± 5.14 at 8+0.08.
4. **Expected:** +4 to +12 under CCRL-style conditions with the leaf stream kept as an input to the head; 0 to +8
   at 10+0.1. Reasoning: the peers' figures are net of a slowdown like the one measured here (0.88), and CCRL's
   2'+1" is at least as long as their long control.
5. **Size:** step A needs no engine code. Step B (stream into the head) is about 150 to 250 lines across the
   loader, the forward pass, the trainer and the GPU kernel.
6. **First experiment:** (A) train `--mlp` at 1,024 units, 12 buckets, pairwise, 8 output buckets with net41's
   two-stage recipe and data, without `--threat-hidden`. Add CSNL to `check_inference.py` first. Run
   `scripts/nnue-sprt.sh` against **net40** (same first layer, no stream; this isolates the head), `[0, 10]` at
   10+0.1, and at `TC=60+0.6` if it ends undecided or fails with a positive estimate. (B) If A gains, add the
   stream's 128 products to the head's input and test against net41 the same way.
7. **Risk:** an inference path that has never produced a played move (quantisation of the int8 layer, the
   float layers on the GPU). A net-level result near zero at 10+0.1 that hides a gain at CCRL length.

### Gap 2. Threat inputs inside the first layer, with a narrower layer

1. **Peers:** ten of twelve. Stockfish `src/nnue/features/full_threats.h:43-58`, `nnue_accumulator.cpp:94-123`;
   PlentyChess `src/threat-inputs.h:16`, `src/nnue.h:107`, `src/nnue.cpp:169-234`; Reckless `src/nnue.rs:358`
   and `src/nnue/accumulator/threats.rs`; Alexandria `src/nnue.h:20-28`; Berserk `src/nn/defs.h:26-28`.
2. **ChessSI:** a separate 3,072 → 128 stream rebuilt at each evaluation (`src/nnue.cpp:607-754`), 6.5 features
   per evaluation, 12.2% of time, +8.46 ± 6.28. The owner's rule of 2026-11-25 already defines the test: threat
   inputs and the narrower layer as one step, with a width-only control.
3. **Evidence:** section 2.2. Reckless fixed nodes +53.39 ± 2.35, +6.90 ± 3.45 at 40+0.4 (1,024 → 384);
   Alexandria +13.43 ± 4.96 at 40+0.4 (1,536 → 512) and +7.01 ± 3.48 for 512 → 768; Stockfish passed three
   controls, ARM estimate 13.9 ± 1.9; Berserk +3.27 ± 2.10 at 60+0.6. Measured here: 16.5 features per position,
   5.5 changed per move.
4. **Expected:** +6 to +20 over the network of gap 1. The low end allows for the leaf stream already holding
   part of the gain and for a first implementation slower than the peers' third.
5. **Size:** the largest item here. The 59,808-feature index tables (port from Stockfish or PlentyChess, logged
   as Known), changed-threat generation in `do_move` including discovered slider lines, int8 rows, a refresh
   when the king crosses the d/e line, a CUDA feature kernel in the trainer, and the GPU data-generation kernel.
   PlentyChess's version is 312 lines of feature code plus the accumulator part of a 634-line file. Depends on
   the aligned huge-page build.
6. **First experiment:** train `(12 × 768 board + 59,808 threats → 768) × 2`, pairwise, **linear** output with 8
   buckets, threat weights int8 at scale 255 (clip ±0.498 in the trainer; board weights stay at ±1.98), on
   net41's data; control: the same 768-wide network without threats. Screen both against net41 on the GPU at
   300,000 nodes a move only if the kernel has the features; otherwise go straight to the CPU: `[0, 10]` at
   10+0.1, then 60+0.6. Add the head afterwards as its own test.
7. **Risk:** the GPU kernel. It rebuilds nothing incrementally except the board accumulator, and 16.5 rows of
   768 bytes from scratch per evaluation is about eight times the memory traffic of today's stream (6.5 rows of
   128 int16). If that halves data generation, the alternative is to label data with the previous network while the
   CPU engine plays the new one. Second risk: trainer throughput.

### Gap 3. Pawn-pair inputs

1. **Peers:** seven of twelve (Stockfish, PlentyChess, Stormphrax, Viridithas, Alexandria, Berserk, Integral).
   Stockfish `src/nnue/features/pp_3wide.h:36-41`; PlentyChess `src/threat-inputs.h:20-22`; Stormphrax
   `src/eval/nnue/features/threats.h:31-32, 83-84`; Viridithas `src/nnue/network.rs:55`; Alexandria
   `src/nnue.h:20`.
2. **ChessSI:** none.
3. **Evidence:** section 2.3. Alexandria +13.50 ± 4.90 at 40+0.4; Stockfish passed three long controls and
   failed the short one; Berserk +1.92 ± 1.69 at 60+0.6.
4. **Expected:** +2 to +10.
5. **Size:** small once gap 2's trainer kernel and int8 rows exist: one more index function and updates on pawn
   moves only. An idea to check for prior art before calling it new: the summed pawn-pair vector depends only on
   the pawns and the mirror, so it could be cached by pawn key and added once per evaluation, which would also
   let it be tested before gap 2 (the history map lists "cached pawn-king subnetwork" as never tested).
6. **First experiment:** the gap 2 network plus 4,560 pawn-pair rows (pairs on the same or adjacent files
   active, as Stockfish), against the gap 2 network, `[0, 10]` at 10+0.1 and 60+0.6.
7. **Risk:** a result at Berserk's end of the range, below what one SPRT can see.

### Gap 4. Scale the network's output by the fifty-move counter, then by material

1. **Peers:** Stockfish `src/evaluate.cpp:43-47` (`v += material * v / 90649; v -= v * rule50 / 189`);
   Obsidian `src/search.cpp:376` (`eval * (200 - halfMoveClock) / 200`); Reckless `src/evaluation.rs:4-8`;
   Stormphrax `src/eval/eval.cpp:50-54`.
2. **ChessSI:** neither (nnue map 1.7).
3. **Evidence:** section 2.5. +2.61 ± 2.09, +1.98 ± 1.58 and +1.45 ± 1.05 for the fifty-move part.
4. **Expected:** +1 to +4 for both together. Individually under the owner's 3 Elo line, so it waits for a free
   slot, but it needs no training.
5. **Size:** two lines in `src/eval.cpp` or where the search reads the evaluation.
6. **First experiment:** `eval = eval * (200 - halfmove_clock) / 200` on the raw network value, before
   correction history is added. No unit conversion: it is a ratio. Second test: material scaling with ChessSI's
   own piece values (100/320/330/500/900, 8,000 on a full board) as `eval * (29000 + material) / 33000`, which
   is 1.0 at half material and has Stockfish's 1.275 ratio between a full and an empty board.
7. **Risk:** positions that differ only in the counter share a TT entry; Obsidian later added the counter to
   its hash key (`455c812`). Material scaling also changes the scale of the search scores the next network is
   trained on (the fifty-move part barely does), so re-measure `NormalizeScore` and keep the training scale in
   step if it passes.

### Gap 5. King-bucket count: 16, then 32

1. **Peers:** section 1's layout table; Stormphrax `src/eval/arch.h`, Viridithas `src/nnue/network.rs:105-114`
   (16); Stockfish `features/k32h3.h:94-103`, Alexandria `src/nnue.h:51-59` (32).
2. **ChessSI:** 12 (`nnue/train.py:71-80`); 8- and 16-bucket maps exist; no test of either against 12 (nnue map
   1.3). net13's 8- and 16-bucket runs at 256 units were stopped on validation loss without a match.
3. **Evidence:** Alexandria `829daf4`, +10.58 ± 4.33 at 40+0.4, on a threat-input network.
4. **Expected:** +1 to +6.
5. **Size:** none for 16. For 32 the trainer's choice list and a map; `MaxKingBuckets` is already 32.
6. **First experiment:** net41's recipe with `--king-buckets 16`, against net41, `[0, 10]` at 10+0.1.
7. **Risk:** more rebuilds (toward 12.5% of moves) before the huge-page build lands; thinner data per row.

### Gap 6. A sparse, reordered head (after gap 1)

1. **Peers:** PlentyChess `src/nnue.h:212-270` (neurons sorted by how often they fire); Stockfish
   `src/nnue/nnue_feature_transformer.h:166-177`; Viridithas' L1 penalty.
2. **ChessSI:** the CSNL path lists non-zero blocks but its input is 48.1% non-zero (measured here) and it
   permutes at run time (`src/nnue.cpp:455`).
3. **Evidence:** Viridithas "sibilant" +5.90 ± 3.11 at 40+0.4; Berserk `af49c08` +8.40 ± 3.18 for a 5.7%
   speedup; Alexandria's non-zero second layer −0.04 ± 1.34.
4. **Expected:** +1 to +4. The head's sparse product is roughly 60 to 80 of its 192 ns.
5. **Size:** an L1 term on the pairwise outputs in the trainer; a reordering pass at export (exact).
6. **First experiment:** the gap 1 recipe with an L1 penalty tuned to reach about 30% non-zero blocks; compare
   speed with the driver of section 3.1, then SPRT.
7. **Risk:** the penalty costs evaluation quality; pick it by validation loss at equal sparsity.

### Gap 7. Zero the leaf stream's untrained king rows (while the stream exists)

1. **Peers:** Stockfish excludes the king as attacker and as target (`full_threats.h:46-53`, last row and
   column −1); Reckless removed piece → king features (`332fb01`: +2.63 ± 1.98 at 4+0.04, +0.08 ± 1.24 at 40+0.4).
2. **ChessSI:** 512 rows with random initial values, used in the 1.15% of evaluations made in check.
3. **Evidence:** the Reckless result above (a removal that cost nothing).
4. **Expected:** 0 to +2.
5. **Size:** a ten-line script that rewrites the `.nnue` file; no training.
6. **First experiment:** zero the 512 rows of net41 and run `scripts/nnue-sprt.sh` with `[-5, 0]`.
7. **Risk:** none beyond a test slot.

### Gap 8. Dual activation and a 32-wide second layer (after gap 1)

Stockfish `nnue_architecture.h:57-63`, Stormphrax `src/eval/arch.h` (`kDualActivation`, 32), Alexandria
`src/nnue.h:17, 30`. Evidence is mixed: Alexandria +1.89 ± 1.51 and +2.24 ± 1.71; Stockfish 16 → 32 passed long
only; Viridithas −5.52 ± 2.61. Expected 0 to +3. One training run each. Low priority.

### Gap 9. Output selection by more than piece count (after gap 1)

Stockfish selects among 192 heads by piece count, opposing queen, pawn spread and officers (`26647279`, passed
short and long); Caissa by piece count × any queen (`PackedNeuralNetwork.hpp:19-20`); Reckless uses an uneven
piece-count map (`src/nnue.rs:114-122`). ChessSI: `(pieces − 2) / 4`. Expected 0 to +3. One training run.

## 6. Things ChessSI does that the strong engines do not

| What | Why it may be a mistake or a simplification |
| --- | --- |
| A leaf-only threat stream with class-level features | Section 4.2 |
| A training-only auxiliary head predicting the score four plies later, weight 1.0 | Measured only on 256-unit networks with 38M to 47M positions (+53, +35; nnue map 3.1). No peer has it. One ablation run (`--aux-weight 0`) would say whether it still helps at 1,024 units and 4.0B positions |
| Accumulators updated eagerly in `do_move` | Harmless today (about 1%); with threat inputs each update costs twice as much and lazy evaluation starts to matter |
| The hidden size is a run-time value; weights and accumulators unaligned | Every peer fixes sizes at compile time and aligns to 64 bytes |
| No output scaling by the fifty-move counter or material | Gap 4 |
| Evaluation of positions in check through untrained rows | Gap 7 |
| int16 output weights and a linear output layer | Gap 1 |

## 7. "Tested near zero" results in this area that deserve another look

| Earlier result | Retry? | Form, and why the first try may have misled |
| --- | --- | --- |
| 1,536 lost to 1,024 by 5.6 ± 4.6 at 10+0.1 (`13cc7c2`) | **Later, at 60+0.6**, only after threat inputs, as a 768 → 1,024 regrowth step | Wider networks fail short controls and pass long ones (Alexandria `073910a`: −1.27 short, +12.89 long). Without threat inputs, peers' evidence says no |
| Multi-layer tail of PR #118 on net28-h1536: 0.65 to 0.76 times the speed, never match-tested | **Yes: gap 1** | At 1,024 with the non-zero list the cost is 0.94 (measured here), and no network was ever played |
| Incremental threat stream, 0.89 to 0.94 times the speed (IDEAS.md:132) | No | Six small rows are cheaper to rebuild than to track. The standard threat inputs are incremental by design |
| 8 and 16 king buckets at 256 units (net13), stopped on validation loss | **Yes: gap 5** | 256 units and 400M positions cannot fill 16 buckets; 1,024 units and 4.0B can |
| Output buckets alone, level twice at 256 units | Already in the network | |
| Evaluation cache | No | Profile map 7.6 |

## 8. Considered and not recommended

- **A first layer of 1,536 or 2,048 now.** 0.81 and 0.72 times the speed with a head (measured here); Viridithas
  2,048 and 2,560 at long controls −3.08 ± 2.69 and −0.21 ± 1.33; ChessSI's own −5.6.
- **A coarser king-bucket map to cut rebuilds.** Every peer is as fine or finer on ranks 1 and 2; the one test
  of more buckets gained 10.6.
- **The 6,144-feature leaf vocabulary.** It deepens a design that gap 2 removes.
- **AVX-512 paths.** The 265K has none.
- **Stockfish's three material blocks of board weights and 192 output heads.** Each passed by 1 to 2 Elo with
  tens of thousands of games on a training pipeline far larger than this project's.
- **A fused, tiled refresh loop.** Measured as nothing in the profile map (E3).

## 9. How the measurements were made

| Measurement | Command or file |
| --- | --- |
| Positions | `taskset -c 3 chesssi-main-alderlake datagen pos.txt 45 9091` (4,313 positions) |
| Synthetic networks | `exp/mknets.py`: net40's first layer, columns repeated in pairs to 1,536 and 2,048; CSNO output weights repeated the same way; CSNL head random (int8 in ±20, small floats) |
| Timing | `exp/drv.cpp`, built with `g++ -std=c++20 -O3 -march=alderlake -DNDEBUG` against `src/` without `main`, `uci`, `search`, `datagen`; `taskset -c 1`, six rounds alternating all eight configurations, five passes each, minimum reported; raw output in `exp/timing.txt` |
| Non-zero share | a counter after the non-zero loop of the CSNL path in a copy of `src/nnue.cpp` |
| Threat feature counts | `exp/thr.cpp`: sorted feature lists before and after each legal move, `std::set_symmetric_difference` |
| Other engines' results | `git log` of each clone; Viridithas `notes/networkhistory.txt` |

All under `/tmp/claude-0/-home-user-ChessSI/5a391c4c-6f31-51d1-9398-4410992b43ba/scratchpad/work/gap-network/`.
Nothing in `/home/user/ChessSI` was changed except this file.
