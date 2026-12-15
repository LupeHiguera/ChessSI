# ChessSI experiment history: what was tried, what worked, where the wall is

Claude Fable 5.2, 2026-12-09, from `main` `cc5b7ba`. A digest of the record, not a plan.

Read for this: `docs/IDEAS.md` (all 682 lines), `README.md`, `docs/PLAN.md`, `docs/SETUP.md`, `nets/README.md`,
`docs/results/`, every report under `docs/research/`, `gpu/README.md`, the git history (391 commits, 176
remote branches), the two coordination issues (#21, #31) and the open pull requests (#63, #118, #119, #125).

How to read it:

- **Measured** means a number copied from the log, a commit, a pull request or a command run here; the source
  is named. **Computed** means arithmetic on measured numbers (sums, ratios, performance ratings). **Estimate**
  is marked as one.
- Every table of tests in sections 1, 2, 4 and 7 is generated from one transcription of the 124 rows of the
  benchmark log (`docs/IDEAS.md:14-137`), so the subtotals add up to the rows shown.
- **Elo scale.** Unless marked, Elo is fastchess's logistic Elo with its 95% interval, from self-play at
  10+0.1, Threads 1, Hash 16, UHO openings. The SPRT *bounds* have always been in normalized Elo (fastchess's
  default): one normalized Elo was about 0.52 Elo on 2026-11-24 (`AGENTS.md`), so `[0, 5]` asked for about
  2.6 Elo and `[0, 10]` asks for about 5.2. Three of Gemini's commits printed normalized Elo under the label
  Elo; the log converts them at 0.55 and this file uses the converted values (they are marked).
- **Three test setups.** `pesto`: 2026-10-21/22, before the first network. `old`: 2026-10-23 to 11-24; the
  engine printed raw network units as centipawns, so the resign rule meant as 4 pawns fired at about 1.2 pawns
  (it decided 52.5% of the games of one measured run, at a median of 63 plies), and gainer bounds were
  `[0, 5]` normalized. `new`: from 2026-11-25 (PR #109), centipawn output and `[0, 10]` normalized
  (`docs/IDEAS.md:146-157`).

## The record in twenty facts

1. 124 log rows, 453,503 CPU test games: 56 accepted passes, 20 fails, 27 inconclusive or stopped, 7
   replications, 14 rows without CPU games (computed from the log).
2. The 56 accepted passes sum to **+1,871 self-play Elo**; 47% came from networks (+882) and 53% from search,
   speed and tuning (+989). 74% of the total (+1,389) was earned in the first seven days.
3. Self-play Elo accepted per week: +1,389, +354, +14, 0, +12, +87, +15. Games spent per accepted Elo rose
   from 121 in week 1 to about 1,850 in week 7.
4. Rating: 2440 (10-22), 3150 and 3176 (10-23), 3284 (10-24), 3452 (10-30), 3499 (10-31) at 10+0.1 against
   Stash; then CCRL-style 3420 (11-01), 3482 (11-03), 3550 (11-26), **3582 ± 20 (12-07)**.
5. The four CCRL-style gauntlets gained +162 in 36 days while the accepted self-play passes between them
   summed to +349: a carry-over of **0.46** (0.38, 0.71 and 0.36 for the three intervals).
6. The last interval is the weakest: nine passes summing +89 gave +51 ± 17 in one direct match against the
   old `main` and +32 on the gauntlet.
7. The same engine rated 3499 at 10+0.1 against Stash 30-37 and 3420 CCRL-style, a gap of 79. Against the
   two opponents both pools share, the performance moved by −52 (Stash 36) and −4 (Stash 37), so most of the
   gap is the pool, not the time control (computed).
8. Per-opponent scores exist only for the 11-01 CCRL-style gauntlet. Then and on 11-03 ChessSI won **none**
   of 540 games against Koivisto 9, Stormphrax 6 and Halogen 16 (scores 18.3%, 14.4%, 16.1% on 11-01).
9. Median accepted pass: +52.5 (10-21 to 10-24), +22.5, +12.8, +6.6, +8.5 (11-29 to 12-07). Median games
   per pass: 1,000 then, 3,000 to 5,000 now.
10. Network gain per doubling of data: 86 to 139 Elo below 120M positions, 59 and 42 for the next two steps
    at 256 units, then 14 to 21 at 768 to 1536 units and 1 to 2.7B positions.
11. Width steps at equal data: 256 to 512 +56.6, 512 to 768 +19.1, 768 to 1024 +7.7; 1536 lost to 1024 by
    5.6 once king buckets and pairwise activation were in.
12. Architecture is the newest lever: king buckets + pairwise + output buckets about +15, the leaf threat
    stream +8.5. A multi-layer tail has a loader in `main` and a draft PR (#118) but no logged test.
13. 37 of the 56 passes (+1,241) were measured under the old setup. One of them was re-measured on the
    current engine: RFP's improving term, +8.6 ± 5.0 in November, is worth +2.4 ± 3.5 now (PR #125).
14. Twelve standard search techniques ended within a few Elo of zero, ten of them only under the old setup
    and most stopped early: capture history, persistent history, history pruning, ProbCut, qs-TT, node time
    management, cut-node LMR, futility at reduced depth among them.
15. The search constants are those of the GPU tune of 2026-10-25 on net10 (a 256-unit network); the only
    CPU retune was tuned on games with the faulty resign rule and failed. Margins are in raw network units,
    and the default network has changed sixteen times since.
16. At least ten results never reached the log (section 2.1): two CPU SPRTs of 10-31 (retuned constants −0.3,
    negative extension +3.2), the qs-evasions retest and two net26 lanes on PC2, six 256-unit networks, the
    king-bucket net13, net29/net29m, and the 11-26 gauntlet, which is only in the README.
17. No test logged between 2026-11-05 and 11-22 (18 days), and none on PC2 after 11-04.
18. The owner's rules: own data and own trainer only, no tablebases (10-31); largest expected gain first and
    ideas under 3 Elo wait, `[0, 10]` bounds, optional 60+0.6 retest (11-25). The 60+0.6 retest has never
    been used.
19. GPU fixed-node matches were stopped for search changes on 10-31 and re-calibrated on 12-06/07: at 300,000
    nodes nine of ten signs match the CPU, and the one disagreement was the stale CPU reference.
20. By author: Claude Opus 5.5 42 passes (+1,707), Gemini 4 Neon 8 (+83), GPT-6 Codex/Astra 2 (+38), Grok 4.7
    2 (+31), Claude Fable 5.2 2 (+13). One Novel idea passed (GPU SPSA, +40.4).

## 1. Every passed change

"Accepted pass" means the change passed its SPRT and became part of the engine. Seven further passes are
replications or measurements and are listed at the end of section 2, not here: the two superseded RFP runs,
the two auxiliary-head controls (their gain is inside net6), net19b at 60+0.6, Lazy SMP at 4 threads, and the
check of the net41 release line.

Every accepted pass was measured at 10+0.1; no accepted change rests on another time control. Every Elo
below is logistic. The three Gemini rows marked "converted" were published on the normalized scale and are
shown converted at 0.55; where the log also gives the normalized value it is in the Note column.

Additivity: these are gains over the engine of the day. The log itself warns that self-play numbers do not
add into a rating; section 3 measures how much of them carried over.

### 1.1 Accepted passes by area

`Setup`: **pesto** = before the first network (2026-10-21/22; adjudication read real centipawns); **old** = 2026-10-23 to 11-24 (resign rule fired at about 1.2 pawns, bounds `[0, 5]` normalized); **new** = from 2026-11-25. All at 10+0.1, Threads 1, Hash 16, UHO openings.

**Network size and architecture**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-23 | Opus 5.5 | net4: NNUE (768->256)x2 replaces PeSTO, 17.5M positions | +203.3 ± 33.2 | 416 | old |  |
| 11-01 | Opus 5.5 | net19b: 512 units on 520.9M (gen 10) | +56.6 ± 14.1 | 824 | old | 15% slower |
| 11-02 | Opus 5.5 | net20: 768 units, same data | +19.1 ± 8.2 | 2,362 | old | 11% slower |
| 11-04 | Opus 5.5 | net25: 1024 units, same data as net24 | +7.70 ± 4.78 | 6,360 | old | 4.8% slower |
| 11-23 | Opus 5.5; run by Fable 5.2 | net27: 1536 units on generations 10-14 (2.0B) | +11.87 ± 6.10 | 3,718 | old | width and data changed together |
| 11-29 | Gemini 4 | net31k12p-ob8-h1536: 12 king buckets, pairwise, 8 output buckets | +15.3 ± 9.4 | 1,586 | new | converted from normalized +27.8 +/- 17.1 |
| 11-29 | Gemini 4 | net31k12p-ob8-h1024 vs the 1536-unit version | +5.6 ± 4.6 | 6,768 | new | converted from normalized +10.3 +/- 8.3 |
| 12-02 | Gemini 4; run by GPT-6 Codex | net41: separate 128-unit leaf threat stream (CSNT v1) | +8.46 ± 6.28 | 3,244 | new | normalized +16.12 +/- 11.96 |
| | | **Subtotal: 8 passes** | **+327.93** | **25,278** | | 77 games per Elo |

**Network data (more or newer self-play data on a fixed architecture)**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-23 | Opus 5.5 | net6: 38.5M positions (2.2x) + auxiliary head | +138.6 ± 24.7 | 496 | old | data and head together |
| 10-23 | Opus 5.5 | net7: 64.6M (1.7x), head at 4 plies | +103.7 ± 21.8 | 628 | old |  |
| 10-23 | Opus 5.5 | net8: 91.3M (1.4x) | +43.1 ± 13.2 | 1,208 | old |  |
| 10-23 | Opus 5.5 | net9: 119.8M (1.3x) | +48.4 ± 14.3 | 1,062 | old |  |
| 10-24 | Opus 5.5 | net10: 233.7M (1.95x) | +56.8 ± 14.5 | 840 | old |  |
| 10-26 | Opus 5.5 | net11: 537.6M (2.3x) | +50.7 ± 13.2 | 924 | old |  |
| 10-27 | Opus 5.5 | net12: generation 8 only, 436.4M, newer teacher | +32.1 ± 10.8 | 1,420 | old |  |
| 10-29 | Grok 4.7 | net14: net12 warm-started on generation 9 (402.3M) | +14.0 ± 6.9 | 3,376 | old |  |
| 11-02 | Opus 5.5 | net22-h768: 977.1M (1.9x) | +16.8 ± 7.5 | 2,602 | old |  |
| 11-03 | Opus 5.5 | net24-h768: generations 10+11, 1.39B (1.43x) | +10.5 ± 5.7 | 4,422 | old |  |
| 11-25 | Fable 5.2; run by Opus 5.5 | net28-h1536: generations 10-16 (2.75B, 1.37x) | +6.56 ± 5.17 | 4,870 | new |  |
| 11-30 | Gemini 4 | net34-csno-k12-h1024-ep16 (recipe not recorded) | +10.2 ± 7.4 | 2,714 | new | normalized +18.2 +/- 13.1 |
| 11-30 | Gemini 4 | net36-csno-k12-h1024-ep24 (recipe not recorded) | +16.2 ± 9.7 | 1,458 | new | normalized +29.8 +/- 17.8 |
| 12-01 | Gemini 4 | net40-csno-k12-h1024-ep24 (recipe not recorded) | +6.4 ± 5.1 | 5,466 | new | normalized +11.6 +/- 9.2 |
| | | **Subtotal: 14 passes** | **+554.06** | **31,486** | | 57 games per Elo |

**Search pruning**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-22 | Opus 5.5 | Null-move pruning, R = 3 + d/6 | +157.1 ± 27.0 | 472 | pesto |  |
| 10-22 | Opus 5.5 | Late move pruning, retest on top of history | +52.5 ± 14.9 | 1,000 | pesto |  |
| 10-22 | Opus 5.5 | Futility pruning | +43.3 ± 13.4 | 1,210 | pesto |  |
| 10-22 | GPT-6 Codex; run by Opus 5.5 | Reverse futility pruning, retest on futility (accepted form) | +31.4 ± 11.6 | 1,730 | pesto | run by Claude Code in a cloud container; nElo +44.6 +/- 16.4 |
| 10-26 | Opus 5.5 | SEE pruning in the main search | +24.2 ± 9.3 | 1,856 | old |  |
| 10-31 | Opus 5.5 | Null-move R grows with eval - beta | +7.9 ± 4.8 | 5,800 | old |  |
| 11-02 | Opus 5.5 | Improving flag in reverse futility pruning | +8.6 ± 5.0 | 5,312 | old | fresh retest of removing it on 12-08: -2.36 +/- 3.54 (PR #125) |
| 11-02 | Opus 5.5 | Improving flag in late move pruning | +8.4 ± 5.0 | 5,746 | old |  |
| 11-03 | Opus 5.5 | LMP and futility keep quiet checking moves | +7.4 ± 4.6 | 6,342 | old | tested alone on LMP improving (914ca75, parent f64db09) |
| 11-04 | Opus 5.5 | TT score as eval for RFP and null move | +6.49 ± 4.23 | 7,496 | old | logged 11-23 |
| 12-03 | GPT-6 Codex | Pin-aware SEE | +6.38 ± 4.14 | 7,404 | new | bounds [0,5] normalized, not [0,10]; commit author is Gemini 4 Neon |
| | | **Subtotal: 11 passes** | **+353.67** | **44,368** | | 125 games per Elo |

**Quiescence**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-23 | Opus 5.5 | SEE pruning in quiescence, retest on net6 | +22.2 ± 9.1 | 2,212 | old |  |
| | | **Subtotal: 1 passes** | **+22.20** | **2,212** | | 100 games per Elo |

**Reductions (LMR, IIR)**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-22 | Opus 5.5 | Late move reductions (log table) | +83.7 ± 19.4 | 732 | pesto |  |
| 10-30 | Opus 5.5; run by Grok 4.7 | Internal iterative reductions | +15.6 ± 7.1 | 2,770 | old | fastchess final lines lost; recomputed |
| 11-30 | Gemini 4 | LMR divisor 2.25 + not improving + history (three changes) | +16.0 ± 9.5 | 1,432 | new | normalized +30.3 +/- 18.0 |
| | | **Subtotal: 3 passes** | **+115.30** | **4,934** | | 43 games per Elo |

**Extensions**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-29 | Opus 5.5; run by Grok 4.7 | Singular extensions with multi-cut | +56.0 ± 13.2 | 777 | old | Elo recomputed from the PGN |
| 11-03 | Opus 5.5 | Double singular extensions | +16.1 ± 7.2 | 2,652 | old |  |
| 11-29 | Gemini 4 | Negative singular extension | +4.5 ± 3.5 | 11,354 | new | converted from normalized +8.2 +/- 6.4 |
| | | **Subtotal: 3 passes** | **+76.60** | **14,783** | | 193 games per Elo |

**Move ordering and histories**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-21 | Opus 5.5 | Killer moves | +43.5 ± 14.2 | 1,332 | pesto | no adjudication, 18 concurrent |
| 10-22 | Opus 5.5 | History heuristic, retest on top of LMR | +60.4 ± 16.1 | 930 | pesto |  |
| 10-26 | Opus 5.5 | Losing captures after quiets | +30.4 ± 10.4 | 1,488 | old |  |
| 10-31 | Opus 5.5 | Continuation history, kept and halved | +22.5 ± 8.7 | 1,882 | old | Grok ported it |
| 11-01 | Opus 5.5 | History bonus linear in depth, [-5,0] | +21.2 ± 9.0 | 1,776 | old | tested as a non-regression |
| | | **Subtotal: 5 passes** | **+178.00** | **7,408** | | 42 games per Elo |

**Correction history**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-26 | Opus 5.5 | Pawn correction history | +18.5 ± 7.9 | 2,394 | old | a first run of 1,118 games (+20.9 +/- 11.6) was stopped and is not counted |
| 10-30 | Grok 4.7 | Non-pawn correction history | +16.7 ± 7.3 | 2,514 | old |  |
| 11-25 | Fable 5.2; run by Opus 5.5 | Minor and major correction history | +6.14 ± 4.87 | 5,150 | new |  |
| | | **Subtotal: 3 passes** | **+41.34** | **10,058** | | 243 games per Elo |

**Transposition table**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-26 | Opus 5.5 | TT replacement by depth and age | +5.0 ± 3.6 | 11,304 | old | third attempt |
| 11-03 | Opus 5.5 | Four-entry TT buckets | +15.18 ± 6.82 | 2,680 | old | PC2 E-cores |
| | | **Subtotal: 2 passes** | **+20.18** | **13,984** | | 693 games per Elo |

**Time management**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-24 | Opus 5.5 | Time management: best-move stability and score trend | +15.1 ± 7.3 | 3,150 | old |  |
| | | **Subtotal: 1 passes** | **+15.10** | **3,150** | | 209 games per Elo |

**Speed (identical search)**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-24 | Opus 5.5 | Speed series 1: accumulator buffer, AVX2/VNNI output layer, cheap RFP legality (+21% nps) | +28.4 ± 10.2 | 1,618 | old |  |
| 11-02 | Opus 5.5 | Speed series 2: int16 histories, four-chain output layer, AVX2 move picking (+27-29% nps) | +36.7 ± 10.8 | 1,074 | old |  |
| 11-02 | Opus 5.5 | Skip the NNUE update for rejected moves (+4.6% nps) | +4.8 ± 3.4 | 10,542 | old | from Astra's audit |
| | | **Subtotal: 3 passes** | **+69.90** | **13,234** | | 189 games per Elo |

**Tuning**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-25 | Opus 5.5 | GPU SPSA of 17 search constants (spsa1) | +40.4 ± 11.7 | 1,046 | old | Novel (method) |
| | | **Subtotal: 1 passes** | **+40.40** | **1,046** | | 26 games per Elo |

**Other search (aspiration windows, SMP)**

| Date | Model | Change | Elo (logistic) | Games | Setup | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-22 | Opus 5.5 | Aspiration windows | +56.1 ± 15.0 | 944 | pesto |  |
| | | **Subtotal: 1 passes** | **+56.10** | **944** | | 17 games per Elo |

### 1.2 Subtotals per area

| Area | Passes | Sum of self-play Elo | Share | Games on passes | Largest | Smallest |
| --- | --- | --- | --- | --- | --- | --- |
| Network size and architecture | 8 | +327.9 | 17.5% | 25,278 | +203.3 | +5.6 |
| Network data (more or newer self-play data on a fixed architecture) | 14 | +554.1 | 29.6% | 31,486 | +138.6 | +6.4 |
| Network training method | 0 | 0 | 0% | 0 | | |
| Search pruning | 11 | +353.7 | 18.9% | 44,368 | +157.1 | +6.4 |
| Quiescence | 1 | +22.2 | 1.2% | 2,212 | +22.2 | +22.2 |
| Reductions (LMR, IIR) | 3 | +115.3 | 6.2% | 4,934 | +83.7 | +15.6 |
| Extensions | 3 | +76.6 | 4.1% | 14,783 | +56.0 | +4.5 |
| Move ordering and histories | 5 | +178.0 | 9.5% | 7,408 | +60.4 | +21.2 |
| Correction history | 3 | +41.3 | 2.2% | 10,058 | +18.5 | +6.1 |
| Transposition table | 2 | +20.2 | 1.1% | 13,984 | +15.2 | +5.0 |
| Time management | 1 | +15.1 | 0.8% | 3,150 | +15.1 | +15.1 |
| Speed (identical search) | 3 | +69.9 | 3.7% | 13,234 | +36.7 | +4.8 |
| Tuning | 1 | +40.4 | 2.2% | 1,046 | +40.4 | +40.4 |
| Other search (aspiration windows, SMP) | 1 | +56.1 | 3.0% | 944 | +56.1 | +56.1 |
| Tools, methods and measurements | 0 | 0 | 0% | 0 | | |
| **All** | **56** | **+1870.8** | 100% | **172,885** | | |

Network rows together: +882.0 (47%); everything else: +988.8 (53%).

### 1.3 Subtotals per week

| Week | Dates | Passes | Sum Elo | of which network | of which search/speed/other | Median pass | Smallest pass | Median games per pass |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 10-21 to 10-27 | 24 | +1388.9 | +676.7 | +712.2 | +43.4 | +5.0 | 1,135 |
| 2 | 10-28 to 11-03 | 18 | +354.1 | +117.0 | +237.1 | +15.9 | +4.8 | 2,666 |
| 3 | 11-04 to 11-10 | 2 | +14.2 | +7.7 | +6.5 | +7.1 | +6.5 | 6,928 |
| 4 | 11-11 to 11-17 | 0 | 0 | 0 | 0 | | | |
| 5 | 11-18 to 11-24 | 1 | +11.9 | +11.9 | +0.0 | +11.9 | +11.9 | 3,718 |
| 6 | 11-25 to 12-01 | 9 | +86.9 | +60.3 | +26.6 | +6.6 | +4.5 | 4,870 |
| 7 | 12-02 to 12-08 | 2 | +14.8 | +8.5 | +6.4 | +7.4 | +6.4 | 5,324 |

Notes on these totals:

- Under the three setups: `pesto` 8 passes, +528.0; `old` 37 passes, +1,241.0; `new` 11 passes, +101.7
  (computed).
- The double singular extension (+16.1) and "keep checking moves" (+7.4) were each tested alone against the
  same base, `f64db09`, and then stacked without a test of the stack (`git log`: `914ca75` and `2f0178f` both
  have parent `f64db09`). The note at `docs/IDEAS.md:144` says the +7.4 "includes both"; the tested commit
  does not contain the double extension (see section 8).
- Gemini's LMR pass is three changes in one test (divisor 1.72 to 2.25, +1 ply when not improving, a
  history term), each of which had been inconclusive alone. `chesssi_search.md` section 4.1 in this folder
  shows its history term reads continuation history after the move is made (an out-of-bounds read).
- net6's +138.6 includes the auxiliary head, measured alone at +53.2 ± 15.6 and replicated at +34.6 ± 12.2.
- net27's +11.87 changes width (1024 to 1536) and data (1.39B to 2.0B) together; net26 (1024 units, 1.77B)
  stood at +5.79 ± 6.22 against the same base when it was stopped.

## 2. Every failed or inconclusive test

`Flag` legend: **OLD** = measured only under the old setup (2026-10-23 to 11-24: resign at about 1.2 pawns, `[0, 5]` normalized bounds), so the size is not comparable and a retest is justified; **RETRY** = strong engines use the technique successfully and the form or baseline tested here was questionable.

**Network size and architecture**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10-22 | Opus 5.5 | net1 (2.5M positions) vs PeSTO | Inconclusive | +47.8 ± 29.3 | 380 | pesto | stopped for net4 | Resolved: net4 passed |
| 10-23 | Opus 5.5 | Eight material output buckets at 64.6M (net7 data) | Inconclusive | -0.7 ± 14.7 | 1,002 | old | stopped | Superseded: 8 output buckets are inside Gemini's net31k12p bundle |
| 10-24 | Opus 5.5 | h512 on net10's data (233.7M) | Inconclusive | +3.4 ± 4.8 | 8,116 | old | about 40% slower at the time | Resolved: 512 units passed at 520.9M after the speed work |
| 10-26 | Opus 5.5 | Eight material output buckets at 537.6M (net11 data) | Failed | -0.5 ± 2.8 | 21,824 | old | retired | Superseded: as above (never isolated on the new architecture) |
| | | **Subtotal** | 1 failed, 3 inconclusive, 0 without CPU games | | **31,322** | | | |

**Network data (more or newer self-play data on a fixed architecture)**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 11-01 | Opus 5.5 | net21-h512: all of generations 8-10, 4.06B positions | No CPU games | n/a | 0 | old | GPU screens -41.4, -44.0, -30.3: older teachers' labels hurt | Closed as run; relabelling the old generations is untested |
| 11-02 | Opus 5.5 | net22-h512: all of gen 10 (977.1M) | No CPU games | n/a | 0 | old | GPU +7.8, +8.0, +13.6 vs net19b; superseded by net22-h768 | Superseded by net22-h768 |
| 11-02 | Opus 5.5 | net23-h768: generation 11 alone (417M, newer teacher) | No CPU games | n/a | 0 | old | GPU -18.7, -15.1, -5.6 vs net22-h768 | Closed: volume beat the newer teacher |
| 11-23 | Opus 5.5; run by Fable 5.2 | net26-h1024: generations 10-13 (1.77B, 1.27x) | Inconclusive | +5.79 ± 6.22 | 3,722 | old | stopped at LLR 1.22 when net27 passed | Superseded by net27 |
| 11-24 | Fable 5.2 | net28-h1536, first run under the old setup | Inconclusive | +4.15 ± 5.64 | 4,520 | old | stopped; rerun passed | Resolved: passed 11-25 |
| | | **Subtotal** | 0 failed, 2 inconclusive, 3 without CPU games | | **8,242** | | | |

**Network training method**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10-23 | Opus 5.5 | lambda 1.0 (no game result) | Failed | -80.4 ± 18.7 | 642 | old |  | Closed at 64.6M / 256 units; never rechecked at billions of positions |
| 10-23 | Opus 5.5 | Policy auxiliary head | No CPU games | n/a | 0 | old | failed on validation loss at every weight | Closed at 256 units |
| 10-23 | Opus 5.5 | lambda 0.6 | Inconclusive | +1.8 ± 13.4 | 1,160 | old | stopped | OLD: unresolved (± 13); a cheap retest at today's scale |
| 10-24 | Opus 5.5 | Mirror castling-free positions (augmentation) | Failed | -18.2 ± 9.2 | 2,370 | old |  | Closed (mirrored inputs later came in as architecture) |
| 10-24 | Opus 5.5 | Result gradient routed away from first layer (B = 0.5) | Failed | -34.5 ± 12.4 | 1,312 | old |  | Closed |
| 10-24 | Opus 5.5 | HL-Gauss histogram head, weight 0.01 | Failed | -49.3 ± 14.9 | 1,014 | old | head dominated the loss; 0.0005 never tried | Weight 0.0005 never tried |
| 10-25 | GPT-6 Codex | Repeated-position label aggregation, offline gate | No CPU games | n/a | 0 | old | coverage: 1 eligible identity in 2M rows | Closed (coverage) |
| | | **Subtotal** | 4 failed, 1 inconclusive, 2 without CPU games | | **6,498** | | | |

**Search pruning**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10-22 | Opus 5.5 | Late move pruning, first test (before history) | Failed | -140.0 ± 39.8 | 238 | pesto | pre-screen only; quiets were in generation order | Resolved: passed 10-22 on top of history |
| 10-22 | GPT-6 Codex | Reverse futility pruning at 60+0.6 | Inconclusive | n/a | 146 | pesto | deadline | Resolved by the removal test |
| 10-23 | GPT-6 Codex | RFP removal at 60+0.6, [-5,0] | Failed | -37.00 ± 12.28 | 1,376 | pesto | H0: removal rejected, so RFP confirmed at LTC | Closed: confirms RFP |
| 11-01 | Opus 5.5 | History pruning (depth <= 4, -3000 x depth) | Failed | +0.2 ± 3.8 | 9,378 | old | stopped at LLR -0.84; logged as failed | OLD + RETRY: standard in strong engines; stopped at LLR -0.84 |
| 11-03 | Opus 5.5 | ProbCut | Inconclusive | -0.88 ± 2.93 | 15,000 | old | cap, LLR -2.59 | OLD + RETRY: standard in strong engines; its beta + 200 margin was in raw units (about 59 cp) |
| 11-04 | Opus 5.5 | Futility pruning by the LMR-reduced depth | Inconclusive | +0.86 ± 2.94 | 15,000 | old | cap | OLD + RETRY: standard form in Stockfish |
| | | **Subtotal** | 3 failed, 3 inconclusive, 0 without CPU games | | **41,138** | | | |

**Quiescence**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10-22 | GPT-6 Codex | Check evasions in quiescence | Failed | -11.83 ± 8.36 | 4,026 | pesto | PeSTO engine; measured runtime cost | RETRY: PeSTO-era test; searching evasions in quiescence is universal (general knowledge); a retest (`claude/qs-evasions2`) ran on PC2 on 11-03/04 and was never logged |
| 10-22 | Opus 5.5 | SEE pruning in quiescence, PeSTO engine | Inconclusive | +6.0 ± 4.7 | 9,398 | pesto | stopped at LLR 2.48 of 2.94 | Resolved: passed 10-23 on net6 |
| 12-07 | Fable 5.2 | Futility (delta) pruning in quiescence, margin 500 | Failed | -47.06 ± 17.89 | 416 | new | margin in internal units, piece values probably on another scale | RETRY: standard in Stockfish; margin and piece values were probably on different scales |
| | | **Subtotal** | 2 failed, 1 inconclusive, 0 without CPU games | | **13,840** | | | |

**Reductions (LMR, IIR)**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10-23 | Opus 5.5 | Improving flag in LMR | Inconclusive | +6.7 ± 13.9 | 940 | old | stopped to free cores | Superseded: entered main inside Gemini's three-in-one LMR commit (11-30) |
| 10-23 | GPT-6 Codex; run by Opus 5.5 | TT instability flag (Astra's idea) | No CPU games | n/a | 0 | old | failed Astra's frequency gate: 0.3% of reductions changed | Closed at its gate |
| 10-27 | Opus 5.5 | LMR by butterfly history | Inconclusive | +0.4 ± 2.3 | 28,070 | old | stopped at LLR -2.06; history bonus was near zero then | Superseded: a history term entered main inside the three-in-one LMR commit (with a bug, section 8 item 16) |
| 10-31 | Grok 4.7; run by Opus 5.5 | LMR rework: six changes in one patch | Failed | -13.9 ± 7.4 | 2,628 | old | cut node +2, ttPv -1, TT-move capture +1, checks reduced, deeper/shallower | RETRY piecewise: ttPv, TT-move-capture and check terms never tested alone |
| 11-02 | Opus 5.5 | History and continuation history in LMR (/10,000) | Inconclusive | +0.46 ± 3.01 | 15,000 | old | cap | Superseded: as above |
| 11-03 | Opus 5.5 | LMR for SEE-losing captures | Failed | -32.9 ± 11.3 | 1,220 | old |  | OLD: the usual form reduces captures by capture history, not by SEE sign (general knowledge) |
| 11-03 | Opus 5.5 | LMR: one more ply when not improving | Inconclusive | +2.11 ± 3.65 | 10,064 | old | stopped at LLR 0.59 | Superseded: as above |
| 11-24 | Fable 5.2 | LMR: one more ply at cut nodes | Inconclusive | -0.65 ± 3.27 | 11,720 | old | stopped at LLR -1.82 | OLD + RETRY: five engines measured +5 to +7; base reduction has since changed (divisor 1.72 -> 2.25) |
| 12-06 | Gemini 4; run by Fable 5.2 | Deeper/shallower re-search after LMR, run 1 | Inconclusive | -0.60 ± 10.25 | 1,162 | new | stopped | Corrected setup; pooled with run 2 |
| 12-07 | Gemini 4; run by Fable 5.2 | Deeper/shallower re-search after LMR, run 2 | Inconclusive | +2.78 ± 3.87 | 8,000 | new | 8,000-game cap; both runs 9,162 games | Candidate for the 60+0.6 retest rule (positive, inconclusive, depth-dependent) |
| | | **Subtotal** | 2 failed, 7 inconclusive, 1 without CPU games | | **78,804** | | | |

**Move ordering and histories**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10-21 | Opus 5.5 | History heuristic, first test on the bare baseline | Failed | -2.7 ± 4.7 | 11,690 | pesto | same code passed a day later on top of LMR | Resolved: passed 10-22 on top of LMR |
| 10-23 | Opus 5.5 | Continuation history, table cleared on every go | Failed | -2.9 ± 18.1 | 600 | old | pre-screen only | Resolved: passed 10-31 with a kept, halved table |
| 10-23 | Opus 5.5 | History kept between moves, no decay | Failed | -9.9 ± 18.5 | 600 | old | pre-screen only | OLD + RETRY (see persistent history) |
| 10-27 | Opus 5.5 | History decay (kept and halved between searches) | Inconclusive | +0.7 ± 2.7 | 19,978 | old | stopped at LLR -1.08; history bonus was near zero then | OLD + RETRY: run while the history bonus was near zero (fixed 11-01) |
| 10-30 | Grok 4.7 | Capture history as MVV-LVA tiebreak | Inconclusive | -2.2 ± 4.8 | 6,000 | old | 6,000-game cap; review found promotions rewarded in the wrong entry | OLD + RETRY: every strong engine has capture history; this version had a bug |
| 11-23 | Fable 5.2 | Capture history (quarter weight on MVV-LVA) | Inconclusive | -0.48 ± 5.99 | 3,598 | old | stopped | OLD + RETRY: stopped at 3,598 games, interval ± 6 |
| 11-23 | Fable 5.2 | Persistent butterfly history (halved) | Inconclusive | -3.27 ± 5.85 | 3,616 | old | stopped | OLD + RETRY: stopped at 3,616 games |
| | | **Subtotal** | 3 failed, 4 inconclusive, 0 without CPU games | | **46,082** | | | |

**Correction history**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10-24 | Opus 5.5 | Correction history keyed by accumulator sign bits | No CPU games | n/a | 0 | old | failed offline R^2 gate | Closed at its gate |
| 11-26 | Opus 5.5 | Continuation correction history | Failed | -1.78 ± 5.37 | 4,294 | new |  | RETRY in another form: Stockfish has it (general knowledge); failed here under the corrected setup, in one form |
| 11-26 | Opus 5.5 | Non-pawn correction key folded, [-5,0] | Failed | -6.46 ± 4.16 | 7,156 | new | a better hash lost | Odd: a better-distributed key lost 6 Elo (section 8 item 10) |
| | | **Subtotal** | 2 failed, 0 inconclusive, 1 without CPU games | | **11,450** | | | |

**Transposition table**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10-23 | Opus 5.5 | TT probe in quiescence, no stores | Failed | -19.7 ± 19.3 | 600 | old | pre-screen only | Superseded by qs-TT |
| 10-23 | Opus 5.5 | TT probe and store in quiescence, first version | Inconclusive | -18.3 ± 26.1 | 380 | old | stopped as flawed (-26% nps, deep entries overwritten) | Superseded by qs-TT |
| 10-23 | Opus 5.5 | TT replacement by depth and age, PeSTO engine | Inconclusive | +10.4 ± 8.9 | 2,998 | pesto | cloud containers | Resolved: passed 10-26 |
| 10-23 | Opus 5.5 | TT replacement by depth and age, net4 engine | Inconclusive | +4.4 ± 7.9 | 3,660 | old | cloud container stopped | Resolved: passed 10-26 |
| 10-29 | Opus 5.5; run by Grok 4.7 | Quiescence probes and stores the TT (qs-TT) | Inconclusive | +0.7 ± 3.2 | 15,000 | old | cap; stood at +3.4 +/- 3.8 after 10,840 games | OLD + RETRY: universal in strong engines (Stash +35.7); never retested with 4-entry buckets |
| | | **Subtotal** | 1 failed, 4 inconclusive, 0 without CPU games | | **22,638** | | | |

**Time management**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 11-02 | Opus 5.5 | Node-fraction time management | Inconclusive | +2.30 ± 7.56 | 2,420 | old | stopped for a network test | OLD + RETRY: stopped at 2,420 games; Alexandria +19.8, standard everywhere |
| 11-02 | Opus 5.5 | Node-fraction time management, retest | Inconclusive | -2.45 ± 9.06 | 1,700 | old | stopped for a network test | OLD + RETRY: stopped at 1,700 games |
| 12-07 | Gemini 4; run by Fable 5.2 | Time management score drop in centipawns | Failed | -0.15 ± 4.10 | 6,822 | new |  | Closed (corrected setup) |
| | | **Subtotal** | 1 failed, 2 inconclusive, 0 without CPU games | | **10,942** | | | |

**Speed (identical search)**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10-25 | GPT-6 Codex | Rejected-move NNUE update audit | No CPU games | n/a | 0 | old | 23% of updates are for rejected moves; led to the 11-02 pass | Resolved: led to the 11-02 pass |
| 11-24 | Fable 5.2 | PGO + LTO build | Speed only | n/a | 0 | old | 1.00-1.03x, within noise | RETRY: measured with a game running (noise 7-20%); a routine few percent elsewhere (general knowledge) |
| 12-06 | Fable 5.2 | Evaluation cache | Speed only | n/a | 0 | new | 14% hits; 0.90-0.95x speed | Closed for now |
| 12-06 | Fable 5.2 | Incremental threat stream | Speed only | n/a | 0 | new | 0.89-0.94x speed | Closed for now |
| | | **Subtotal** | 0 failed, 0 inconclusive, 4 without CPU games | | **0** | | | |

**Tuning**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 11-25 | Fable 5.2 | CPU SPSA retune of 24 constants (tuned at 5+0.05 under the old setup) | Failed | -3.45 ± 6.30 | 3,022 | new | plus 284 old-setup games | RETRY: the tuning games themselves used the faulty resign rule; constants still date from the 10-25 GPU tune on net10 |
| | | **Subtotal** | 1 failed, 0 inconclusive, 0 without CPU games | | **3,022** | | | |

**Tools, methods and measurements**

| Date | Model | Idea | Result | Elo | Games | Setup | Why / note | Flag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 11-25 | Fable 5.2; run by Opus 5.5 | Label depth vs volume at equal compute (experiment) | No CPU games | n/a | 0 | new | 20k-node labels lost 71-84 Elo to 4x as many 5k-node labels | Deep labels as a final training stage untested |
| 12-05 | GPT-6.2 | Discard stale accumulators after an EvalFile reload (bug fix) | No CPU games | n/a | 0 | new | no games; strength test pending | Merged without a strength test |
| 12-07 | Fable 5.2 | GPU fixed-node games vs CPU games (calibration) | No CPU games | n/a | 0 | new | 300k nodes: 9 of 10 signs agree | Method result |
| | | **Subtotal** | 0 failed, 0 inconclusive, 3 without CPU games | | **0** | | | |

**Passed, but a replication or measurement rather than an engine step (not added to any total)**

| Date | Model | What | Elo | Games | TC | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 10-22 | GPT-6 Codex | Reverse futility pruning, original baseline | +39.39 ± 13.98 | 1,568 | 10+0.1 | Astra's branch; never reached an accepted engine in this form |
| 10-22 | GPT-6 Codex | Reverse futility pruning, updated main | +68.00 ± 16.54 | 802 | 10+0.1 | superseded by the retest on futility |
| 10-23 | Opus 5.5 | Auxiliary head alone (net6 vs no-head control) | +53.2 ± 15.6 | 1,066 | 10+0.1 | already inside net6's +138.6 |
| 10-23 | Opus 5.5 | Auxiliary head, replication at 47.4M | +34.6 ± 12.2 | 1,502 | 10+0.1 | replication |
| 10-24 | Opus 5.5 | Lazy SMP, 4 threads vs 1 | +129.0 ± 20.6 | 400 | 10+0.1 | fixed 400-game match, not single-thread strength |
| 11-01 | Opus 5.5 | net19b vs net14 at 60+0.6 | +49.4 ± 13.0 | 906 | 60+0.6 | long-TC confirmation |
| 12-06 | Fable 5.2 | net41 release line vs the main it replaced | +51.26 ± 17.32 | 396 | 10+0.1 | sum of its steps was +88 |

### 2.1 Results that are not in the log

Found in commits, `gpu/README.md`, the coordination issue and open pull requests. None has a row in
`docs/IDEAS.md` on `main`.

| Date | Model | Idea | Result | Source |
| --- | --- | --- | --- | --- |
| 10-24 | GPT-6 Codex | Block-sparse accumulator updates, runtime gate (`astra/sparse-update-gate-20261024`) | Failed its gate: 1.59 and 1.47 times slower than the dense update at 50% row occupancy; no games | Unmerged branch; its log row never reached `main` |
| 10-25 | GPT-6 Codex proposed, Opus 5.5 wrote and ran | Adaptive LMR from reduced-versus-full disagreement (`claude/astra-lmr-disagreement`) | +0.45 ± 5.83 after 4,644 games, LLR −0.33, lost when WSL ran out of memory; "rerun from scratch" never happened | Issue #21, comment of 2026-10-26 |
| 10-26 | Opus 5.5 | Losing captures last, first run | +14.5 ± 11.6 after 1,340 games, killed by a memory kill (the rerun passed) | `docs/IDEAS.md:224` |
| 10-29 | Grok 4.7 | net13: 8 and 16 king buckets on 256 units, warm-started from net12 (PR #71) | Validation 0.00691 against net12's 0.00678 (k8, epoch 20); k16 stopped at epoch 3; no SPRT | Issue #21, 2026-10-29 |
| 10-30/31 | Grok 4.7, Opus 5.5 | net15, net16, net17, net17b, net17c, net18: 256 units on generation 10 | GPU screens against net14: −12.9, −15.8, +6.6, +6.1, −11.7 (± 11); net18 −4.1 ± 15.5 and +13.2 ± 15.8. "256 units have stalled" | Issue #21, 2026-10-31; one clause in the net19b row |
| 10-31 | Opus 5.5 | spsa2: GPU SPSA of all 24 constants on the search with singular extensions, 30,000 pairs at 50,000 nodes | GPU +15.1 ± 10.0 and +16.5 ± 10.1; **CPU SPRT −0.3** (games not recorded) | `gpu/README.md:184`; issue #21; branches `claude/spsa2-*` |
| 10-31 | Opus 5.5 | Negative singular extension (`claude/sing-negext2`) | GPU +7.8 ± 9.9 and +13.1 ± 9.3 at 50,000 nodes, −7.0 at the calibration; **CPU +3.2** (games and verdict not recorded). Gemini's version passed on 11-29 at about +4.5 ± 3.5 | `gpu/README.md:183`; issue #21 |
| 10-31 | Opus 5.5 | First GPU-versus-CPU calibration (50,000 and 200,000 nodes) | Agreed for ordering and eval (continuation history +30.1 vs +22.5, IIR +13.9 vs +15.6, singular +47.1 vs +56.0), not for pruning and extensions | `gpu/README.md:180-185` |
| 10-31 | Opus 5.5 | Delta pruning in quiescence (`claude/qs-delta`, `qs-delta2`), ProbCut on the GPU, `claude/hist-mul` (bonus 16 × depth²) | Branches exist; no result recorded anywhere | `git branch -r` |
| 11-03/04 | Opus 5.5 | Check evasions in quiescence, retest (`claude/qs-evasions2`, `1cd526a` vs `014dd979`) | Running on PC2 E-cores 14-19 at the takeover; result never logged | `docs/research/takeover-2026-11-03/HANDOFF.md` |
| 11-04 | GPT-6 Codex ran, network by Opus 5.5 | net26 vs net22 and net26 vs net25 on PC2, 15,000-game caps | Never logged; the queue still says "Running on PC2" (`docs/IDEAS.md:271`). The 11-23 net26 row is a later run on PC1 | `docs/research/pc2-net26-20261104/HANDOFF.md` |
| 11-26 | Opus 5.5 | net29 and mirrored net29m (PR #116), 10-epoch mirrored pairwise network (PR #118) | Announced as the Elo test of mirroring and of the pairwise tail; no result recorded | PR #116, PR #118 |
| 11-29 | Gemini 4 | CSNL multi-layer network loader and inference (`d3dd6b3`, `dae6445`) | Code in `main`; no network result recorded. Networks 29, 30, 32, 33, 35, 37, 38, 39 have no record at all | `git log` |
| 12-08 | Fable 5.2 | Reverse futility pruning without its improving term, `[−5, 0]` | **−2.36 ± 3.54, 10,000 games, inconclusive** (LLR −0.85); the term stays | PR #125 (open), branch `claude/log-1208` |

### 2.2 Failed here, used successfully by strong engines (candidates for a better retry)

Ordered by how questionable the test was, not by expected gain.

| Idea | What was wrong with the test | Elsewhere (as quoted in the log or reports) |
| --- | --- | --- |
| Quiescence futility (12-07, −47) | Margin 500 in raw network units added to piece values that are probably the SEE table's (100/320/330/500/900), while a knight is worth about 1,100 raw (`chesssi_search.md` 4.5) | Stockfish's qsearch futility |
| CPU SPSA retune (11-25, −3.5) | Tuned for 12,000 pairs at 5+0.05 on games with the faulty resign rule, then tested under the corrected one | SPSA is how every top engine sets its constants; ChessSI's date from net10 |
| ProbCut (11-03, −0.9 over 15,000) | Margin beta + 200 raw is about 59 cp at net27's scale of 3.37 raw units per centipawn (net22's factor is not recorded); old setup | Alexandria +6.26 ± 4.42; in every top engine |
| Check evasions in quiescence (10-22, −11.8) | PeSTO engine, the day before the first network; the retest was never logged | Universal |
| qs-TT (10-29, +0.7 over 15,000) | Old setup, on a one-entry table; stood at +3.4 ± 3.8 after 10,840 games while a trainer shared its cores | Stash +35.7 and +28.5 |
| Capture history (10-30, 11-23) | First version rewarded capture-promotions in the wrong entry (`CHANGES_REVIEW_2026-10-30.md` P2); second stopped at 3,598 games; both old setup | Alexandria +8.71 ± 4.67 |
| Butterfly history kept between moves (10-23, 10-27, 11-23) | The 19,978-game run had a history bonus near zero (fixed 11-01); the 11-23 run stopped at 3,616 games | Universal |
| History pruning (11-01, +0.2) | Stopped at LLR −0.84; old setup | Stockfish's continuation-history pruning |
| Node-fraction time management (11-02, two runs) | Stopped at 2,420 and 1,700 games to free cores | Alexandria +19.84 ± 7.39 |
| LMR at cut nodes (11-24, −0.65) | Old setup; base reductions were far larger then (divisor 1.72) | Five engines +5 to +7 |
| LMR rework (10-31, −13.9) | Six changes at once; ttPv, TT-move-capture and check terms never tested alone | Stockfish comments: ttPv about 7, cut node about 4, ttCapture about 3 |
| Futility on the reduced depth (11-04, +0.86 over 15,000) | Old setup | Stockfish's form |
| Continuation correction history (11-26, −1.8) | Corrected setup; one form only | Stockfish has it (general knowledge; the log quotes no figure) |
| LMR for SEE-losing captures (11-03, −32.9) | Reduced by SEE sign, not by capture history | Reducing captures by capture history is common practice (general knowledge; no figure in the log) |
| PGO/LTO (11-24) | Speed measured with a game running, noise 7 to 20% | A routine few percent elsewhere (general knowledge; no figure in the log) |

### 2.3 Tested only under the old setup and never retested

Capture history (two forms), persistent butterfly history, history decay, history pruning, ProbCut, qs-TT,
futility on the reduced depth, node-fraction time management (two runs), LMR at cut nodes, LMR for losing
captures, `lambda 0.6`, eight output buckets alone, the eval-scaled null move's size, and every pass of that
period as to its *size*. `chesssi_search.md` section 4.15 lists the same set from the search side.

## 3. The rating record

### 3.1 Every gauntlet

All figures are estimates on the CCRL Blitz scale from `scripts/gauntlet_rating.py` (one maximum-likelihood
rating against the opponents' CCRL ratings; time forfeits excluded; the ± is statistical only). Sources:
`docs/IDEAS.md:612-680`, `README.md:13-22`, `CHANGES_EVIDENCE_2026-10-30.md`.

| Date | Commit (bench) | Engine | Conditions | Opponents (CCRL Blitz) | Games | Rating |
| --- | --- | --- | --- | --- | --- | --- |
| 10-22 | `74412b7` (864538) | PeSTO; killers, null move, LMR | 10+0.1, 8moves_v3, 13 concurrent | Stash 12, 13, 14, 15.3, 17, 19 (1883-2474) | 2,400 | **2440 ± 19** (log: true figure likely nearer 2460) |
| 10-23 | `cdfc298` (264979) | net7, full pruning set | 10+0.1, 4 concurrent | Stash 19-36 (2474-3375); 359 games vs 19-27, then 600 vs 27-36 | 959 | **3150 ± 26** (27-36 pool alone: 3140 ± 30) |
| 10-23 | `d2b1e25` (137954) | net8, SEE pruning in quiescence | 10+0.1, 4 concurrent | Stash 27-36 (3049-3375) | 600 | 3176 ± 29 |
| 10-24 | `7af0aae` (158506) | net10, speed series 1 | 10+0.1, 12 concurrent | Stash 27-36 | 1,200 | **3284 ± 21** |
| 10-30 | `c727e67` | net14, singular extensions, IIR | 10+0.1, run by Grok | Stash 27-36 | 1,200 | 3452 ± 24 (README only, not in the Measurements table) |
| 10-31 | `da0d59c` (64462) | + non-pawn correction, continuation history, eval-scaled null move | 10+0.1, 8 concurrent, PC in use | Stash 30-37 (3153-3417) | 1,200 | **3499 ± 23** |
| 11-01 | `8912405` (64462), the same engine | | **CCRL-style**: 80.71+0.673, Hash 128, 12 concurrent on PC1 cores 8-19 | Stash 36, 37, Stockfish 10, Viridithas 10.0.0, Koivisto 9.0, Stormphrax 6.0.0, Halogen 16.0.0 (3375-3720, list of 10-31) | 1,260 | **3420 ± 21** |
| 11-03 | `014dd979` (50868) | net22-h768, linear history bonus, RFP improving, speed series 2 | CCRL-style: 80.65+0.672, 12 concurrent on PC2 E-cores 8-19 | the same seven | 1,260 | **3482 ± 21** |
| 11-26 | `06c5d46` | net28-h1536, minor/major correction history, centipawn output | CCRL-style, PC1 cores 1-4 and 12-18 | the same seven | 1,260 | **3550 ± 20** (README only, not in the Measurements table) |
| 12-07 | `870318d6` (41553) | net41, looser LMR, negative extension, pin-aware SEE | CCRL-style: 80.71+0.673, 17 concurrent on PC1 cores 0-17 (P and E mixed) | the same seven | 1,260 | **3582 ± 20** |

"CCRL-style" (from 11-01): CCRL's 2'+1" scaled by a Stockfish 10 bench (2,054 ms on CCRL's i7-4770k, a
median 1,381 ms here, factor 0.6726), Hash 128, Threads 1, `8moves_v3` book, no pondering, no tablebases for
anyone. CCRL itself gives 4-6 piece tablebases to engines that use them, so the real list would treat ChessSI
a little worse. Opponent ratings are frozen at the 2026-10-31 list. `scripts/ccrl-gauntlet.sh` reproduces it.

### 3.2 Scores against each opponent

At 10+0.1 against Stash (measured, ChessSI's score):

| Opponent (rating) | 10-23 net7 | 10-23 net8 | 10-24 | 10-30 | 10-31 |
| --- | --- | --- | --- | --- | --- |
| Stash 27 (3049) | perf 3200 | | 80% | 91.2% (172-21-7) | dropped |
| Stash 30 (3153) | 49% | 62% | 65% | 86.0% | 89% |
| Stash 31 (3208) | | | 66% | 81.0% | 89% |
| Stash 33 (3273) | 30% | 36% | 52% | 75.5% | 82% |
| Stash 34 (3315) | | | 48% | 68.8% | 79% |
| Stash 36 (3375) | 18% | 22% | 31% | 57.0% | 64% |
| Stash 37 (3417) | | | | | 52% |

Under CCRL-style conditions (180 games against each opponent):

| Opponent | 11-01 (3420) | 11-03 (3482) | 11-26 (3550) | 12-07 (3582) |
| --- | --- | --- | --- | --- |
| Stash 36 (3375) | 56.9% | not recorded | not recorded | not recorded |
| Stash 37 (3417) | 51.1% | not recorded | not recorded | not recorded |
| Stockfish 10 | 34.4% | not recorded | not recorded | not recorded |
| Viridithas 10.0.0 | 40.8% | not recorded | not recorded | not recorded |
| Koivisto 9.0 | 18.3%, no wins | no wins | not recorded | not recorded |
| Stormphrax 6.0.0 | 14.4%, no wins | no wins | not recorded | not recorded |
| Halogen 16.0.0 | 16.1%, no wins | no wins | not recorded | not recorded |

**The per-opponent scores of the last three CCRL-style gauntlets are not in the repository, its pull
requests or its issues.** They are in `rating.txt` on the PCs (`~/gauntlet/ccrl/run-main-<commit>/` on PC1
and PC2). How the score against each of the seven moved cannot be shown from here; someone with the PCs
should copy those four tables into the log. What is recorded: on 11-01 and again on 11-03 ChessSI won none
of 540 games against Koivisto, Stormphrax and Halogen (about 30% draws on 11-01).

What the 11-01 scores imply (computed, 400·log10(s/(1−s))): −112 Elo to Stockfish 10, −65 to Viridithas 10,
−260 to Koivisto 9, −310 to Stormphrax 6, −287 to Halogen 16. Since the pool's ceiling is 3720, those three
sit near 3680 to 3720 (estimate; the exact ratings are in `~/gauntlet/ccrl/pool/ratings.txt` on the PCs).
An engine at 3582 expects about 36% against 3680 and 31% against 3720 (computed), so even without the
tables ChessSI should still lose to those three by roughly two to one.

### 3.3 Carry-over: self-play Elo accumulated between gauntlets versus the gauntlet gain

Which passes sit between two gauntlet commits was checked with `git merge-base --is-ancestor`.

| From → to | Accepted passes between them | Sum of self-play Elo | Gauntlet gain | Ratio |
| --- | --- | --- | --- | --- |
| 10-22 (2440) → 10-23 net7 (3150) | aspiration, history, LMP, futility, RFP, net4, net6, net7 | +689.3 | +710 (different Stash pools) | 1.03 |
| 10-23 net7 (3140 on Stash 27-36) → net8 (3176) | net8, SEE in quiescence | +65.3 | +36 | 0.55 |
| 10-23 (3176) → 10-24 (3284) | net9, speed series 1, net10 | +133.6 | +108 | 0.81 |
| 10-24 (3284) → 10-30 (3452) | time management, GPU SPSA, SEE pruning, pawn correction, net11, TT replacement, losing captures last, net12, net14, singular, IIR | +302.0 | +168 | 0.56 |
| 10-30 (3452) → 10-31 (3499) | non-pawn correction, continuation history, eval-scaled null move | +47.1 | +47 (pool changed: Stash 27 out, 37 in) | 1.00 |
| **11-01 (3420) → 11-03 (3482)**, CCRL-style | net19b, linear history bonus, net20, net22-h768, speed series 2, skip rejected updates, RFP improving | +163.8 | +62 | **0.38** |
| **11-03 (3482) → 11-26 (3550)** | LMP improving, double extension, keep checking moves, TT buckets, net24, net25, TT eval, net27, minor/major correction, net28 | +96.3 | +68 | **0.71** |
| **11-26 (3550) → 12-07 (3582)** | net31k12p (1536, then 1024), negative extension, LMR three-in-one, net34, net36, net40, net41, pin-aware SEE | +89.0 | +32 | **0.36** |
| **All CCRL-style: 11-01 → 12-07** | 26 passes | **+349.2** | **+162** | **0.46** |

Readings:

- At 10+0.1 against Stash the ratio was 0.55 to 1.0; under CCRL-style conditions it is 0.36 to 0.71, and
  0.46 overall. Every gauntlet has ± 20, so one interval's ratio is uncertain by ± 0.2 to 0.3 and the overall
  0.46 by about ± 0.08 (computed from ± 20 and ± 21 on the two ends).
- The last interval has a second measurement: the whole release line against the `main` it replaced scored
  **+51.26 ± 17.32** in one 10+0.1 match of 396 games (log, 12-06). So the nine steps that summed to +89
  were worth about 58% of their sum in self-play, and the gauntlet kept about 62% of *that*.
- The 11-01 → 11-03 interval has the most speed in it (+36.7 and +4.8 from identical-search speedups, and
  three wider networks whose cost is speed). Speed gains are worth less at 8 times the thinking time; that
  fits its low ratio, though the record cannot prove it.

### 3.4 The gap between 10+0.1 results and CCRL-style results

- **Same engine, two gauntlets:** 3499 ± 23 at 10+0.1 against Stash 30-37 (10-31) and 3420 ± 21 CCRL-style
  (11-01): **−79**.
- **Against the opponents both pools share** (computed from the logged scores): Stash 36, 64% → 56.9%,
  performance 3475 → 3423 (−52); Stash 37, 52% → 51.1%, performance 3429 → 3425 (−4). The 10+0.1 gauntlet's
  performance against the four weaker Stash versions was 3507 to 3571, which is what lifted it to 3499. So the
  79 is mostly rating compression against a weak pool; against the one opponent of ChessSI's own strength the
  longer time control changed nothing measurable.
- **Self-play at two time controls:** net19b against net14 was +56.6 ± 14.1 at 10+0.1 and +49.4 ± 13.0 at
  60+0.6 (87%). This is the only 60+0.6 result since the first week.
- **Self-play to gauntlet:** the carry-over ratios above. The working figure for planning is that one
  self-play Elo at 10+0.1 has bought 0.36 to 0.46 CCRL-style Elo since 11-01.

## 4. The wall, quantified

### 4.1 Gauntlet Elo gained

| Interval | Days | Gain | Rate per week | Note |
| --- | --- | --- | --- | --- |
| 10-22 → 10-24 (2440 → 3284, 10+0.1) | 2 | +844 | | first networks and the classical pruning set |
| 10-24 → 10-31 (3284 → 3499, 10+0.1) | 7 | +215 | 215 | |
| 11-01 → 11-03 (3420 → 3482, CCRL-style) | 2 | +62 | (217 if sustained) | |
| 11-03 → 11-26 (3482 → 3550) | 23 | +68 | 20.7 | tests ran on about five of the 23 days (11-03/04, 11-23 to 11-25) |
| 11-26 → 12-07 (3550 → 3582) | 11 | +32 | 20.4 | |
| 11-03 → 12-07 | 34 | +100 | 20.6 | |

By calendar week, with the 10+0.1 gauntlets moved onto the CCRL-style scale by the −79 measured on
10-31/11-01 (an estimate; section 3.4 says the offset depends on the pool): week 1 (10-21 to 10-27) at least
+844; week 2 (10-28 to 11-03) about +277; weeks 3 to 5 (11-04 to 11-24) most of the +68; weeks 6 and 7
(11-25 to 12-08) +32 plus the rest of the +68. Since 11-03 the rate is about 20 a week.

The distance left: the goal is first place, around 3750 to 3790 for single-CPU engines (task brief), against
3582 ± 20: **170 to 210**. The owner's first milestone, the top 30, stood at 3716 on 10-31 (issue #21):
134 away.

### 4.2 Self-play Elo passed, and games spent, per week

| Week | Dates | Log rows | Games on accepted passes | Games on fails | Games on inconclusive/stopped | Games on replications | All CPU games | Share spent on passes | Self-play Elo accepted | Games per accepted Elo |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 10-21 to 10-27 | 58 | 40,412 | 46,292 | 76,228 | 5,338 | 168,270 | 24% | +1388.9 | 121 |
| 2 | 10-28 to 11-03 | 32 | 63,453 | 13,226 | 65,184 | 906 | 142,769 | 44% | +354.1 | 403 |
| 3 | 11-04 to 11-10 | 3 | 13,856 | 0 | 15,000 | 0 | 28,856 | 48% | +14.2 | 2,034 |
| 4 | 11-11 to 11-17 | 0 | 0 | 0 | 0 | 0 | 0 | | 0 | |
| 5 | 11-18 to 11-24 | 7 | 3,718 | 0 | 27,176 | 0 | 30,894 | 12% | +11.9 | 2,603 |
| 6 | 11-25 to 12-01 | 13 | 40,798 | 14,472 | 0 | 0 | 55,270 | 74% | +86.9 | 636 |
| 7 | 12-02 to 12-08 | 11 | 10,648 | 7,238 | 9,162 | 396 | 27,444 | 39% | +14.8 | 1,849 |
| **All** | | 124 | **172,885** | **81,228** | **192,750** | **6,640** | **453,503** | 38% | **+1870.8** | 242 |

| Period | Accepted passes | Median Elo | Mean Elo | Smallest | Median games per pass |
| --- | --- | --- | --- | --- | --- |
| 10-21 to 10-24 (PeSTO search, first networks) | 17 | +52.5 | +69.9 | +15.1 | 1,000 |
| 10-25 to 10-31 | 13 | +22.5 | +25.7 | +5.0 | 1,882 |
| 11-01 to 11-04 | 14 | +12.8 | +16.8 | +4.8 | 3,551 |
| 11-23 to 11-26 | 3 | +6.6 | +8.2 | +6.1 | 4,870 |
| 11-29 to 12-07 (Gemini and Astra) | 9 | +8.5 | +9.9 | +4.5 | 3,244 |

Readings (computed):

- Self-play Elo accepted per week fell from +1,389 to +354 to about +15, with one +87 week when a new
  architecture arrived (Gemini's networks, 11-29 to 12-01).
- The cost of one accepted Elo rose from 121 games to 400, then to 1,850 to 2,600 in the weeks without an
  architecture step.
- 60% of all games (273,978 of 453,503) went to tests that did not pass; 192,750 of them to tests that ended
  without a verdict. Seven tests ran to 15,000 games or more for nothing (output buckets 21,824; history decay
  19,978; LMR history 28,070; qs-TT, LMR history 3, ProbCut and futility at reduced depth 15,000 each):
  129,872 games, 29% of everything played.
- **Utilisation, not only idea size.** One PC at 2,500 games an hour could play about 420,000 games in a
  week. The log holds 168,270 and 142,769 games for weeks 1 and 2, then 28,856, 0, 30,894, 55,270 and 27,444:
  in the last two weeks, 13% and 7% of one PC's capacity, and 3 to 7% of two. (Gauntlets, data generation and
  unlogged tests are not in these counts; Gemini's rows record no failures, so week 6 is undercounted.) PC2
  appears in no row after 11-04.

### 4.3 How the size of a typical pass has shrunk

Read from the second table above: the median accepted pass went +52.5 → +22.5 → +12.8 → +6.6 → +8.5, and the
games it took 1,000 → 1,882 → 3,551 → 4,870 → 3,244. The smallest passes in each period were +15.1, +5.0,
+4.8, +6.1 and +4.5.

What the test can see: `[0, 10]` normalized is about `[0, 5.2]` Elo, so a change truly worth 2.6 Elo passes
half the time and one worth 1 to 2 Elo usually fails; by the owner's rule ideas expected under 3 Elo wait.
Under the earlier `[0, 5]` a test needed about 25,600 games when the truth sat at a bound (`AGENTS.md`), and
14 of the 38 CPU tests from 10-28 to 11-24 ended undecided (verified against the rows: 13 inconclusive plus
history pruning). Since 11-25: 11 passes, 5 fails, 2 inconclusive, and no pass smaller than +4.5.

Search passes since 11-04, in date order: TT eval +6.49, minor/major correction +6.14, negative extension
about +4.5, LMR three-in-one +16.0, pin-aware SEE +6.38. Five accepted search changes in five weeks, +39.5
in sum. In the same five weeks: 5 search fails and 6 inconclusive.

### 4.4 How the network gains have shrunk

Per doubling of data (computed as Elo ÷ log2 of the position ratio; positions are unique training
positions from `nets/README.md`):

| Step | Units | Positions | × data | Elo | Elo per doubling | Confounded with |
| --- | --- | --- | --- | --- | --- | --- |
| net4 → net6 | 256 | 17.5M → 38.5M | 2.20 | +138.6 ± 24.7 | 122 | the auxiliary head (+53.2 alone) |
| net6 → net7 | 256 | 38.5M → 64.6M | 1.68 | +103.7 ± 21.8 | 139 | head horizon 8 → 4 plies |
| net7 → net8 | 256 | 64.6M → 91.3M | 1.41 | +43.1 ± 13.2 | 86 | |
| net8 → net9 | 256 | 91.3M → 119.8M | 1.31 | +48.4 ± 14.3 | 124 | dedup and validation fixes |
| net9 → net10 | 256 | 119.8M → 233.7M | 1.95 | +56.8 ± 14.5 | 59 | |
| net10 → net11 | 256 | 233.7M → 537.6M | 2.30 | +50.7 ± 13.2 | 42 | |
| net11 → net12 | 256 | 537.6M → 436.4M, all new | 0.81 | +32.1 ± 10.8 | (newer teacher, less data) | |
| net12 → net14 | 256 | 436.4M → 402.3M, all new, warm start | 0.92 | +14.0 ± 6.9 | (newer teacher) | |
| net15 to net18 | 256 | generation 10, up to 599M lines | | −15.8 to +13.2 on GPU screens | 0: the 256-unit ceiling | |
| net20 → net22 | 768 | 520.9M → 977.1M | 1.88 | +16.8 ± 7.5 | 18.5 | |
| net22 → net24 | 768 | 977.1M → 1.394B | 1.43 | +10.5 ± 5.7 | 20.5 | adds a newer teacher's generation |
| net25 → net26 | 1024 | 1.394B → 1.772B | 1.27 | +5.79 ± 6.22 (inconclusive) | 16.7 | |
| net27 → net28 | 1536 | 1.999B → 2.747B | 1.37 | +6.56 ± 5.17 | 14.3 | |
| net36 → net40 and earlier Gemini steps | 1024, k12 | not recorded | | +10.2, +16.2, +6.4 | unknown | data and epochs not recorded |

A doubling was worth 86 to 139 Elo up to 120M positions, 59 and then 42 on the way to 538M, and 14 to 21
since. net41's first stage trained on 3.97B positions. The next doubling needs about 4B more positions for
something like 15 Elo of self-play, which at the measured carry-over is 5 to 7 on the gauntlet (estimate).

Two results bound the data lever further: all of generations 8 to 10 together (4.06B, three teachers) was
**worse** than one generation (net21: −41.4, −44.0 and −30.3 on GPU screens), and a newer teacher with less
than half the data lost to the older one (net23: −18.7, −15.1, −5.6). Labels four times deeper lost 71 to 84
Elo to four times as many positions at equal compute (11-25).

Per width step:

| Step | Data | Elo | Speed cost | Note |
| --- | --- | --- | --- | --- |
| 256 → 512 | 233.7M (net10's) | +3.4 ± 4.8, stopped at 8,116 games | about 40% slower | too little data, and before the speed work |
| 256 → 512 | 520.9M (net19b vs net14) | +56.6 ± 14.1; +49.4 ± 13.0 at 60+0.6 | 15% | net18 (256 units, the same data) screened level with net14 |
| 512 → 768 | the same 520.9M | +19.1 ± 8.2 | 11% | "about a third of what 512 gained" (`nets/README.md`) |
| 768 → 1024 | the same 1.394B | +7.70 ± 4.78 | 4.8% | |
| 1024 → 1536 | 1.394B → 1.999B | +11.87 ± 6.10 | not recorded | width and data together; 1024 units on 1.77B stood at +5.79 ± 6.22 |
| 1536 → 1024 | new architecture (k12, pairwise, 8 output buckets) | about +5.6 ± 4.6 for the *narrower* one | | width now costs more than it gives |

Each width step gave about a third to a half of the one before, and the last one reversed.

Architecture steps (all Gemini 4 Neon, 11-29 to 12-02): 12 king buckets + pairwise activation + 8 output
buckets about +15.3 ± 9.4 (one bundle, against net28-h1536), then about +5.6 for 1024 units, then the leaf
threat stream +8.46 ± 6.28. With the three unexplained network steps between (+10.2, +16.2, +6.4) the line
sums to +62 from networks, and the whole line with its two search changes and pin-aware SEE measured +51 ± 17
directly.

### 4.5 The wall in one paragraph

Measured: since 11-03 the gauntlet has risen about 20 Elo a week, and 170 to 210 remain. Each gauntlet Elo
has cost about 2.2 to 2.8 self-play Elo (carry-over 0.36 to 0.46). A self-play Elo now costs 640 to 2,600
test games. Data doublings are down to about 15 self-play Elo each, width is exhausted, and the search
passes that remain are 4 to 6 Elo each, at the edge of what the test can accept. Against that: the PCs
played 7 to 13% of one PC's weekly capacity in the last two weeks, a dozen standard search techniques were
measured only under a faulty setup and mostly stopped early, the search constants have not been retuned
since net10, and the newest lever (architecture) has given +15 and +8 with at least one large step (a
multi-layer tail) coded but unmeasured.

## 5. The owner's decisions, in date order

| Date | Decision | Source |
| --- | --- | --- |
| 10-21 | The plan: AI does most of the development; the engine is a benchmark of AI research; Stockfish is the bar; every claim needs hundreds to thousands of games; SPRT at 10+0.1, winners confirmed at 60+0.6; OpenBench once more than one machine tests | `docs/PLAN.md` |
| 10-21 | Agents share the PC by rule: own folder and branch each, cores split (Claude 0-13, Astra 14-19), one idea per agent, a shared log with honest model names | `AGENTS.md`, commit `24e50ae` |
| 10-22 | One session per branch; cloud sessions push only to their own branch | commit `5a90457` |
| 10-23 | Games against other engines may be used as training data, **ChessSI's own side only**, labelled with its own search score and the game result; the opponent's evaluations never. Kept to one labelled experiment off the main line | `AGENTS.md:96-99`, `docs/IDEAS.md:314` |
| 10-23 | Astra's two search ideas are to be tested by Claude on the second PC, credited to both models | `docs/IDEAS.md:395-412`, commit `15c5766` |
| 10-24 | Lazy SMP for more than one thread; single-thread strength and SPRTs unchanged | `AGENTS.md:92-94` |
| 10-24 | Data generation on all of Claude's cores overnight (generation 6); the test queue waits | issue #21 (opening post) |
| 10-25 | The Kind column gets "Partially known"; the auxiliary head is relabelled from Novel | `docs/IDEAS.md:36`, commit `7aba5f5` |
| 10-26 | Token budgets differ (Cursor most, then Astra, Claude least): Claude runs tests and writes short results; research passes go to the others | issue #21, 2026-10-26 (Cursor's note of the owner's ask) |
| 10-27 | Full SPRTs are capped at 15,000 games, after two near-zero ideas held the cores for a day each | PR #55, issue #21 |
| 10-27/28 | Heat pause: all tests, data generation and training stopped because the PC ran hot | issue #21, 2026-10-28 |
| 10-28 | Research while the PC is off: "the next Elo ideas", a +200 Elo in four days target, a merge "czar" (Cursor/Grok) orders the queue: qs-TT, singular, IIR, capture history, plumbing | issue #21, 2026-10-28/29 |
| 10-31 | **Goal: first place on the CCRL Blitz list**; the top 30 (3716 that day) is the first milestone | issue #21, handoff of 2026-11-01 |
| 10-31 | **Own data and own code only**: networks trained only on ChessSI's own games with its own trainer (no bullet); **no tablebases**; other engines only as gauntlet opponents and as the Stockfish 10 speed reference | the same handoff; `takeover-2026-11-03/HANDOFF.md` |
| 10-31 | **GPU testing of search changes ended; GPU SPSA paused**, after a calibration disagreed with the CPU for pruning, extensions and GPU-tuned constants. GPU matches between networks of one size stay | the same handoff; `gpu/README.md:180-190` |
| 10-31 | Hardware: the RTX 5080 is on loan until Monday 11-02 about 19:00; PC2 (CPU only) comes online Monday night. WSL's disk moves to E: ("If needed move to E drive for everything") | issue #21, 2026-10-31 |
| 11-03 | Codex takes over from Claude, whose session hit its weekly usage limit; weekday 16:00-19:00 Arizona pause for all jobs; the 5080 is lent until Wednesday 11-04 night; each merge still needs the owner's approval | `takeover-2026-11-03/HANDOFF.md` |
| 11-04 | Ready changes may be merged (PRs #100 to #105, net25); idle PC2 cores go to net26 | `merge-2026-11-04/VALIDATION.md`, `pc2-net26-20261104/HANDOFF.md` |
| 11-23 | Tests stop when the owner needs the PC ("stopped to give the PC to the owner"; two more tests were stopped with it) | `docs/IDEAS.md:110-112` |
| 11-25 | **Priorities:** the idea with the largest expected gain first; network and architecture steps before small search changes; an idea expected under 3 Elo waits | `AGENTS.md:51-56` |
| 11-25 | **Bounds:** gainers at `[0, 10]` normalized Elo (about 5 Elo); simplifications and repairs at `[−5, 0]` | `AGENTS.md:60-64` |
| 11-25 | **Long-time-control retest:** a depth-dependent change that is inconclusive or fails with a positive estimate at 10+0.1 may be retested at 60+0.6 with the same bounds; a pass there accepts it | `AGENTS.md:64-67` |
| 11-25 | **One exception to one-idea-per-test:** threat inputs and the narrower first layer they need are one step, with a width-only control trained and screened beside it | `AGENTS.md:47-50` |
| 11-26 | The largest architecture steps first: mirroring, then the pairwise tail | PR #116, PR #118 |
| 11-26 | Bring the GPU search up to date with `main` before the next data generation, ahead of small search ideas | issue #21, 2026-11-26 |
| 11-26, 12-06 | CPU time is rationed: a test "paused overnight for the owner's gaming", another "stopped at the end of the owner's CPU hour" | `docs/IDEAS.md:119`, `:133` |
| 12-06 | The owner asks whether the GPUs can stand in for the CPU when testing search changes; the calibration is rerun | `gpu-calibration-2026-12-06/README.md` |
| 12-08 | Progress has hit a wall; the project will always have less compute than its rivals, so the plan must make the most of little compute | this task's brief |

Not decisions, but standing facts: the README still says GPU search testing is paused "after calibration
disagreed", although the 12-06/07 calibration found agreement at 300,000 nodes for effects above about 10
Elo; no decision reversing the 10-31 stop is recorded. OpenBench, the MacBook and "confirm winners at
60+0.6" from the original plan were never taken up.

## 6. Proposed but never tested

"Never tested" means no game result and no offline gate result anywhere in the log, the commits, the issues
or the pull requests. Claimed gains are the proposers' priors or other engines' measurements, quoted, not
ChessSI results. **Bold** rows look strongest to me, for the reason given; that is a judgment, not a
measurement.

### 6.1 Left in the queue (`docs/IDEAS.md:192-322`)

| Idea | Where | Claimed gain | Status |
| --- | --- | --- | --- |
| **Static eval stored in the TT entry** | Queue 10; cloud report rank 2 | Alexandria +3.92 ± 3.16 | Measured only as "could skip 6.1% of bench evaluations" (11-02); never played. It is also what qs-TT and a 16-bit-key entry would build on |
| Mate distance pruning; insufficient-material draws | Queue 12; hundred-ideas 46 | none given | Never tested; absent from the source |
| Hard time limit capped below the remaining clock | Queue 21 | part of Stash's +30.96 for time management | Never tested |
| Rule50 guard on TT cutoffs; checkmate before the fifty-move draw | Queue 22; hundred-ideas 63 | "expect a small gain" | Never tested. Astra's probe showed a +562 score from clock 0 reused at clock 98 |
| **abs(correction) in pruning margins and LMR** | Queue 23; cloud rank 3; hundred-ideas 45 | part of "+10 to +15" for the correction family | Never tested; four correction tables now exist to feed it |
| Count all moves, not just quiets, for LMP | Queue 17 | none | Never tested |
| Capture history, then history kept between moves | Queue 18, 19 | Alexandria +8.71 ± 4.67 | Tested only under the old setup (section 2.2) |
| **SPSA of the search constants under the corrected setup** | Queue 25; elo-sprint row 12 (+10, 0 to +25) | +40.4 the first time (GPU, 10-25) | `scripts/spsa.py` and `make TUNE=1` exist; the only CPU tune ran on faulty games. The GPU now tracks the CPU at 300,000 nodes |
| Hidden size at equal training time; filter early plies and score/result contradictions | NNUE track | none | The filter was never tested |
| Game-result weight 0.25 → 0.4 | NNUE track | none | `--lambda 0.6` stopped at +1.8 ± 13.4 on 10-23; never resolved |
| Games against other engines as data (own side only) | NNUE track, the owner's one labelled experiment | none | 42,000 games against Stash were played (48.7%); the with/without network test was never run |
| OpenBench across the PCs; the MacBook as a tester | `docs/PLAN.md` | pooling of machines | Never set up |

### 6.2 From the "Novel ideas" section (`docs/IDEAS.md:323-522`)

| Idea | Claimed gain | Status |
| --- | --- | --- |
| Factorial testing of several changes at once | 2 to 2.5 times the decisions per CPU hour (cloud report, simulation) | Never tried, not even the positive control |
| **Opening book from the eval band where ChessSI's own eval is 0.7 to 1.0 pawns** | 1.29 to 1.46 times the signal per pair (measured on 5,072 old pairs, ± 0.2) | Book never built; the measurement predates the network |
| SPRT with beta 0.2, or stopping on expected loss | 1.6 to 2.7 times Elo per CPU hour (simulation) | Needed the owner's approval; never decided |
| Uncertainty-aware evaluation (a head that predicts its own error) | 0 to +10 over abs(correction) | Never tested |
| Self-distillation head (`--teacher`) | validation 0.00671 against 0.00674 | "Both variants need SPRTs" (`:568`); never played |
| Result-gradient routing, B = 0.5 without a head | −10 to +15 | "trained and queued" (`:475`); never reported |
| HL-Gauss head at weight 0.0005 | 0 to +15 | Only 0.01 was played (−49.3) |
| Playout-cap randomization in datagen | none | Never tested |
| Weight training positions by eval error; RHO-LOSS selection | +1 to +3 | Never tested |
| History prior learned offline | 0 to +8, 0 to +3 once history persists | Never tested; history still restarts every move |
| Branched ("vine") self-play | +8 (0 to +25), the cloud report's top novel bet | The 2,000-position disagreement gate was never run |
| Randomised pruning audits, then log-calibrated margins | +5 to +20 against untuned margins, 0 to +5 against SPSA-tuned | Never run |
| Material-keyed correction table | none | Not built; pawn, non-pawn, minor and major keys passed instead |
| Adaptive LMR from disagreement (Astra) | none | A run was lost at +0.45 ± 5.83 after 4,644 games; never rerun |
| GPU teacher: relabel stored positions with a larger own network | none | Never tested as training data; a GPU rescoring tool exists (`668ba2a`) |

### 6.3 From the research reports

Search:

| Idea | Report | Claimed gain | Status |
| --- | --- | --- | --- |
| **Threat-aware quiet ordering, then threat-indexed history** | ten-ideas 1; hundred-ideas 15; elo-sprint row 9 | +7 (0 to +15), "unverified prior" | Never tested. Stockfish orders and indexes history by threats |
| Quiet defenses selected by an exchange witness | ten-ideas 5; hundred-ideas 94 | none; the report's best "research" bet | Implemented in PR #63 (open since 10-29, bench 70142 then), never played |
| Softer reverse-futility return, beta + (eval − beta)/2 | research-sprint 10-26 #1; hundred-ideas 25 | none | Never tested; one line |
| Check-evasion sieve in the main search | research-sprint 10-26 #3 | speed only | Never tested |
| Selective depth for LMR confirmation; history updates after reduced probes | research-sprint 10-26 #7; hundred-ideas 43 | none | Never tested |
| Retry after a repeated sibling refutation fails | search-refutation report; hundred-ideas 95 | none | Its coverage audit was never run |
| Countermove ordering | hundred-ideas 76; cloud rank 5 | Stash +6.07 ± 4.51 | Never tested |
| Pawn-conditioned quiet history | hundred-ideas 39 | none | Never tested |
| Static-eval history updates | hundred-ideas 51 | none | Never tested |
| Score-responsive aspiration width; forecast of iteration completion | hundred-ideas 66, 73 | none | Never tested |
| Null-move verification | hundred-ideas 70 | none | Never tested |
| Quiet checks in quiescence | hundred-ideas 92 | none | Never tested |
| Capture ordering by cutoff probability per cost | ten-ideas 6; hundred-ideas 83 | none | Never tested |
| Upcoming-repetition detection | ten-ideas 9; hundred-ideas 90 | none | Never tested |
| One pruning margin calibrated from shadow searches | hundred-ideas 81 | none | Never tested |
| Learned stop rule; Bradley-Terry move prior; reliability-gated history; probability-driven reduction table; policy head for ordering at depth ≥ 6 | cloud report, search table | 0 to +8, 0 to +8, 0 to +5, 0 to +10, −5 to +15 | Never tested |
| ttPv, TT-move-capture and check terms of LMR, one at a time | elo-sprint section 8 (Stockfish comments: about 7, 3) | +22 for the whole rework as a prior | Only inside the failed six-change patch |
| Helper-thread result selection, helper depth variation, seeded helper correction history | ten-ideas 3; hundred-ideas 53, 87, 88, 91 | none | Never tested (SMP only) |
| LTC test of the whole accepted stack | elo-sprint row 13 | confirmation | Never run |

Network, training and data:

| Idea | Report | Claimed gain | Status |
| --- | --- | --- | --- |
| **Multi-layer tail on the pairwise output (1536 → 16 → 32 → 1)** | PR #118 (11-26); novel-elo rank 2 (three layers, +15, −20 to +40); hundred-ideas 27 | "five engines measured +8 to +23 in four of five" | PR #118 is a draft: 0.65 to 0.76 times net28's speed, 92% of groups live. Gemini's CSNL loader is in `main`. No network result recorded |
| **Deep labels as a final training stage on top of the 5,000-node set** | label-depth report (limits); Stormphrax PRs 311 and 314 | Stormphrax: about +25 | Never tested; 105M positions at 20,000 nodes already exist |
| Mirrored inputs alone (net29m against net29) | PR #116 | other engines +4 to +11 | Announced; result never recorded. Horizontal mirroring now ships inside the king-bucket format |
| Threat inputs in the accumulator, and the 6,144-feature threat vocabulary (CSNT v2) | owner's rule of 11-25; `nets/README.md` | none | net41 is the leaf-only v1 form; no v2 or accumulator result recorded |
| Width or king-bucket count retested on the new architecture | — | — | Only 1536 against 1024 at 12 buckets is recorded |
| Output-head refit and quantization-aware finishing | research-sprint 10-25 #2; hundred-ideas 8, 17 | none | Never tested |
| Distilling a larger own network, or an ensemble of four, into the deployed one | cloud rank 4 (+5); hundred-ideas 23, 61; revisiting-failures 4 | +5 | Never tested |
| EMA export; folded feature factorisation | cloud step 8; research-sprint 10-26 #2; hundred-ideas 7, 22 | none | Both entered inside Gemini's bundles (factoriser in `train.py:751`, `--ema 0.999` in net41's second stage); never isolated |
| Relabel old generations with the current search and network | revisiting-failures 5 | none | Never tested; generations 8 and 9 (about 3.1B unique positions by net21's shares) have been unused since net21 failed |
| Teacher-cohort score calibration | research-sprint 10-25 #4; hundred-ideas 33 | none | Never tested |
| 1 MB against 16 MB hash for the data-generating search | rejected-nnue `NEXT_STUDY.md` | none | Never run; GPU datagen uses 1 MB per game |
| Soft node limit in datagen; UHO openings or an eval band for datagen starts; adjudication thresholds | research-sprint 10-26 #4; elo-sprint section 4 | none | Never tested; datagen is 8 random plies at a fixed 5,000 nodes since generation 1 |
| Result weight by plies to game end; λ-return targets | cloud rank 6 (+3); hundred-ideas 69, 71 | +3 | Never tested |
| Deblundered exploration, prioritised start states, sampling non-PV positions, phase- and game-balanced weights, masking the 400-ply draws | cloud ranks 7, 12; hundred-ideas 36, 37, 54, 64, 67 | +2 to +4 | Never tested |
| Disagreement mining between two own networks; residual head (deep minus shallow) | novel-elo ranks 6, 7; hundred-ideas 47, 48, 79 | +12 (−40 to +70); +8 (−30 to +50) | Never tested |
| Nested width: a narrow network in quiescence, a wide one above | novel-elo rank 8; cloud table; hundred-ideas 93 | +8 (−25 to +40) | Never tested |
| Castling-right inputs; halfmove-clock input | ten-ideas 7; hundred-ideas 44, 75 | none | Never tested |
| Product residual on the output; decorrelation of hidden units; recycling dormant units | ten-ideas 8, 10; hundred-ideas 42 | none | Never tested (pairwise activation covers part of the first) |
| Cached pawn-king subnetwork; FiLM per bucket; phase-interpolated outputs; low-rank king-bucket residuals | cloud architecture table | +3 to +15; 0 to +8; 0 to +8; +3 to +10 | Never tested |
| Block-sparse first layer | cloud architecture table | −5 to +10 | Astra's runtime gate failed on 10-24 (1.47 to 1.59 times slower at 50% occupancy); on an unmerged branch only |
| Sibling-ranking loss, one-sided bound supervision, same-game covariance loss, SAM, early-learning regularisation | hundred-ideas 60, 82, 85, 80, 97; research-sprint 10-25 | −3 to +6 | Never tested |
| Policy head on a wide first layer | `docs/IDEAS.md:560` ("a wider first layer might change that") | none | Only tried at 256 units |

Speed and method:

| Idea | Report | Claimed gain | Status |
| --- | --- | --- | --- |
| **GPU SPRTs at 300,000 nodes for search changes above about 10 Elo** | gpu-calibration report | 39 games a minute on the 5080 against 29 on 17 cores | Calibrated 12-07; not yet used for a decision, and the 10-31 stop stands |
| **The 60+0.6 retest for depth-dependent near misses** | owner's rule of 11-25 | — | Never used. Deeper/shallower re-search (+2.78 ± 3.87) qualifies |
| Deferred (lazy) accumulator updates | hundred-ideas 26; `docs/IDEAS.md:289` "the remaining NNUE lever" | none | Never tested; absent from the source |
| PGO and LTO, measured on a quiet machine | hundred-ideas 13, 40 | 1.02 to 1.03 measured inside 7 to 20% noise | No SPRT |
| Huge pages for the TT | hundred-ideas 72 | +2.7% nps under WSL2 (measured 11-02) | Not pursued |
| BMI2 PEXT attacks; aligned buffers; prefetch only legal children | hundred-ideas 55, 68, 84 | none | Never tested |
| Atomic TT access (a prerequisite for SMP tests) | hundred-ideas 65 | none | Never done |
| Pre-screen calibration; opening-set information study | hundred-ideas 99, 100 | none | The 2+0.02 pre-screen was dropped after 10-27 (one use since, for pin-aware SEE) without a verdict on its usefulness |

### 6.4 The 100-card list of 2026-10-29, card by card

Status of every card in `docs/research/hundred-ideas-2026-10-29/REPORT.md`: **P** passed, **T** tested without
a pass (see section 2), **B** entered only inside a bundle, **M** measured without games, **N** never tested.

| # | Card | | # | Card | | # | Card | |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Quiescence TT | T | 35 | Improving-sensitive LMP | P | 69 | Result weight by distance to end | N |
| 2 | Singular extensions | P | 36 | Phase-balanced sampling | N | 70 | Verify selected null cutoffs | N |
| 3 | Capture history | T | 37 | Sample non-PV positions | N | 71 | λ-return targets | N |
| 4 | IIR | P | 38 | ProbCut | T | 72 | Huge-page TT | M |
| 5 | Uniform deeper labels | T (GPU: lost) | 39 | Pawn-conditioned quiet history | N | 73 | Forecast iteration completion | N |
| 6 | Skip updates for illegal moves | P | 40 | PGO | M | 74 | Deployment-density weighting | N |
| 7 | Folded feature factorisation | B | 41 | Surprise vs agreement weighting | N | 75 | Halfmove-clock input | N |
| 8 | Refit the quantized output head | N | 42 | Recycle dormant units | N | 76 | Countermove ordering | N |
| 9 | Persistent continuation history | P | 43 | History updates after reduced probes | N | 77 | Protect deep entries from qsearch stores | N (needs qs-TT) |
| 10 | Null reduction from eval margin | P | 44 | Castling-right inputs | N | 78 | Bounded double extension | P |
| 11 | Non-pawn correction | P | 45 | Correction-sensitive margins | N | 79 | Residual auxiliary head | N |
| 12 | Specialised H256 inference | N (moot) | 46 | Mate-distance pruning | N | 80 | Early-learning regularisation | N |
| 13 | LTO | M | 47 | Instability-driven deep labels | N | 81 | Margin from shadow searches | N |
| 14 | Recent data plus replay | T (net24 P, net21 lost) | 48 | Own-network disagreement mining | N | 82 | One-sided bound supervision | N |
| 15 | Threat-aware quiet ordering | N | 49 | Independent dot-product sums | P | 83 | Capture cutoff probability per cost | N |
| 16 | Warm-start H256 | P (net14, no control) | 50 | Qsearch delta pruning | T | 84 | Prefetch only legal children | N |
| 17 | Quantization-aware finishing | N | 51 | Static-eval history updates | N | 85 | Sharpness-aware finishing | N |
| 18 | King-bucket first layer | B (net13 worse on validation) | 52 | Playout caps | N | 86 | Check-aware qsearch, modern baseline | T (ran, never logged) |
| 19 | Material-count correction | N | 53 | Completed helper results | N | 87 | Persistent helper threads | N |
| 20 | Raw-eval cache | M (slower) | 54 | Own-game start replay | N | 88 | Diversified helper depths | N |
| 21 | Node-fraction time | T | 55 | PEXT attacks | N | 89 | Reducible-loss selection | N |
| 22 | Average late weights (EMA) | B | 56 | Attacked-piece features | P (net41) | 90 | Upcoming repetition | N |
| 23 | Distil a larger teacher | N | 57 | Cross-perspective products | B (pairwise) | 91 | Seed helper correction history | N |
| 24 | Cut-node reductions | T | 58 | Late capture reductions | T | 92 | Quiet checks in qsearch | N |
| 25 | Softer RFP return | N | 59 | History-based quiet pruning | T | 93 | Nested-width evaluation | N |
| 26 | Deferred accumulators | N | 60 | Sibling ranking loss | N | 94 | Exchange-witness defenses | N (coded, PR #63) |
| 27 | Small residual hidden layer | N (loader exists) | 61 | Teacher ensemble | N | 95 | Sibling-refutation retry | N |
| 28 | Clustered TT buckets | P | 62 | Capture futility | T (qsearch form) | 96 | Branched self-play | N |
| 29 | Continuation-informed reductions | B | 63 | Draw-clock-safe TT cutoffs | N | 97 | Same-game covariance loss | N |
| 30 | Continuation correction | T | 64 | Mask censored outcomes | N | 98 | Own side against stronger opponents | N (data exists) |
| 31 | Refresh the CUDA teacher | done, no Elo test | 65 | Atomic TT access | N | 99 | Pre-screen calibration | N |
| 32 | Pin-aware SEE | P | 66 | Score-responsive aspiration | N | 100 | Opening-set information | N |
| 33 | Teacher-cohort calibration | N | 67 | Game-balanced weights | N | | | |
| 34 | Protect checking quiets | P | 68 | Aligned NNUE buffers | N | | | |

Counts: 14 passed, 13 tested without a pass, 5 only inside a bundle, 4 measured without games, 63 never
tested, 1 done as engineering.

## 7. The agents and models

The log's Model column names who proposed and wrote the change; several rows name a second model that ran
the match. The first table credits the author, the second the runner.

| Model (author of the change) | Log rows | Accepted passes | Sum of accepted Elo | Failed | Inconclusive | Replications | No-game rows | CPU games on its ideas | Pass rate of its CPU tests | Games per accepted Elo |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Claude Opus 5.5 | 84 | 42 | +1706.9 | 14 | 19 | 4 | 5 | 334,619 | 56% | 196 |
| Claude Fable 5.2 | 14 | 2 | +12.7 | 2 | 4 | 1 | 5 | 37,308 | 25% | 2938 |
| GPT-6 (Codex/Astra) | 10 | 2 | +37.8 | 2 | 1 | 2 | 3 | 17,052 | 40% | 451 |
| GPT-6.2 Astra | 1 | 0 | +0.0 | 0 | 0 | 0 | 1 | 0 | n/a | n/a |
| Grok 4.7 (Cursor) | 4 | 2 | +30.7 | 1 | 1 | 0 | 0 | 14,518 | 50% | 473 |
| Gemini 4 Neon | 11 | 8 | +82.7 | 1 | 2 | 0 | 0 | 50,006 | 72% | 605 |

| Model (ran the match) | Rows run | Passes | Fails | Inconclusive | Other | CPU games run |
| --- | --- | --- | --- | --- | --- | --- |
| Claude Opus 5.5 | 85 | 42 | 15 | 17 | 11 | 323,010 |
| Claude Fable 5.2 | 16 | 1 | 3 | 7 | 5 | 50,712 |
| GPT-6 (Codex/Astra) | 9 | 2 | 2 | 1 | 4 | 18,566 |
| GPT-6.2 Astra | 1 | 0 | 0 | 0 | 1 | 0 |
| Grok 4.7 (Cursor) | 6 | 4 | 0 | 2 | 0 | 30,437 |
| Gemini 4 Neon | 7 | 7 | 0 | 0 | 0 | 30,778 |

| Model | Passes by area (count, Elo) |
| --- | --- |
| Claude Opus 5.5 | net-arch 5 (+298.6); net-data 9 (+500.7); pruning 9 (+315.9); quiescence 1 (+22.2); reductions 2 (+99.3); extensions 2 (+72.1); ordering 5 (+178.0); corrhist 1 (+18.5); tt 2 (+20.2); time 1 (+15.1); speed 3 (+69.9); tuning 1 (+40.4); search-other 1 (+56.1) |
| Claude Fable 5.2 | net-data 1 (+6.6); corrhist 1 (+6.1) |
| GPT-6 (Codex/Astra) | pruning 2 (+37.8) |
| Grok 4.7 (Cursor) | net-data 1 (+14.0); corrhist 1 (+16.7) |
| Gemini 4 Neon | net-arch 3 (+29.4); net-data 3 (+32.8); reductions 1 (+16.0); extensions 1 (+4.5) |
What each contributed:

- **Claude Opus 5.5** (Claude Code; 10-21 to 11-04, again on 11-25/26 and for the log repair of 12-08). The
  engine itself, the whole classical search, the NNUE and its trainer, networks 1 to 27, the auxiliary head,
  the CUDA port of the search (data generation, matches, SPSA), the streaming trainer, both speed series, the
  CCRL-style gauntlet; in November the tests of Fable's net28 and correction tables, the end of the
  label-depth experiment, the 11-26 gauntlet, and mirrored inputs and the pairwise tail (PRs #116 and #118,
  both without an Elo result).
  42 of the 56 passes and 91% of the summed Elo, most of it in the first two weeks when everything was
  missing. Also 19 of the 27 inconclusive rows: 15 of them were stopped by hand before a verdict or a cap,
  usually to free cores for a network test.
- **Claude Fable 5.2** (Claude Code; 11-23 to 11-25 and from 12-06). Found and fixed the two defects of
  the old test setup (PR #109), wrote `scripts/spsa.py` and the tunable-constant build, the faster trainer
  (PR #108), net28, minor/major correction history, the label-depth experiment's design, the tests of net27
  and net26, the release-line check, the second GPU calibration, the 12-07 gauntlet and the RFP re-measurement.
  2 passes (+12.7: net28 and minor/major correction history); its other eight search and speed ideas did
  not pass (three inconclusive under the old setup, the SPSA retune and quiescence futility failed, three
  speed measurements came out level or slower).
- **GPT-6 (Codex) / Astra** (10-22 to 12-06). Reverse futility pruning (its accepted form was rerun by
  Claude), the RFP removal test at 60+0.6, the rejected-move update audit that led to a +4.8 pass, the
  takeover of 11-03 with recovered results and merges, pin-aware SEE (+6.38), the match and independent
  recount for net41, and seven research reports with more than 120 proposal cards, of which it has itself
  tested one (pin-aware SEE). **GPT-6.2 Astra** has one row: the stale-accumulator fix of 12-05, no games.
- **Grok 4.7** (Cursor; 10-28 to 10-31). Ran the PC for four days: net14's warm start (+14.0), non-pawn
  correction history (+16.7), the ports and runs of Claude's singular extensions and IIR, capture history
  (inconclusive), the six-change LMR rework (failed), the king-bucket net13 (not tested in games), two
  research notes, the merge-order "czar" role and the rating bulletin page.
- **Gemini 4 Neon** (11-28 to 12-06). The current network architecture: 12 king buckets with a factoriser,
  pairwise activation, 8 output buckets, then the leaf threat stream of net41; a CUDA sparse trainer; the
  multi-layer loader (no result); negative singular extension and the three-in-one LMR change. 8 passes,
  about +83. Its rows were reconstructed from commits on 12-08: no failures, concurrency, data or training
  commands are recorded, so its 8-for-11 rate counts only what it promoted plus three patches others ran.

Novel ideas (the benchmark's own measure): one pass, GPU SPSA (+40.4 ± 11.7, Novel as a method). The
auxiliary head passed (+53.2, +34.6) and was relabelled Partially known. Failed or stopped at a gate: the
policy head, result-gradient routing, the HL-Gauss head, castling-free mirroring, the accumulator-keyed
correction history, the TT instability flag. The label-depth experiment is logged as a Novel experiment with
a negative answer. No Novel idea has been tested since 2026-10-25, apart from that experiment.

## 8. Things that look odd

Gaps and missing rows:

1. **Eighteen days without a logged test** (2026-11-05 to 11-22). Claude's session ended at its weekly limit
   on 11-03, Codex took over, PRs #100 to #105 waited until 11-23/24 to merge, and no row or commit records
   what the PCs did in between. PC2 appears in no row after 11-04.
2. **Results without rows** (details in section 2.1): the spsa2 retune (CPU −0.3) and Claude's negative
   extension (CPU +3.2) of 10-31; the first GPU calibration; the lost adaptive-LMR run; net13 (king buckets);
   net15 to net18; the qs-evasions retest and both net26 lanes on PC2; net29 and net29m; every network
   between net28 and net41 that was not promoted (29, 30, 32, 33, 35, 37, 38, 39); the multi-layer loader's
   networks; Astra's block-sparsity gate; RFP without improving (in open PR #125).
3. **Two gauntlets are missing from the Measurements table** of `docs/IDEAS.md`: 3452 (10-30) and 3550
   (11-26) are only in `README.md`. The README's own table stops at 11-26 and lacks 3582.
4. **Per-opponent gauntlet scores were recorded once** (11-01). For the three later CCRL-style gauntlets
   only the fitted rating was copied out.
5. **`nets/README.md` has no entry for net31k12p (either width), net34, net36 or net40**, though the rules
   require data, training command and result for every network and the file's first line says "every network
   ChessSI has used as its default". The files of net31k12p, net34 and net36 are not in `nets/`. What changed
   between net34, net36 and net40 (16 against 24 epochs, which generations) is recorded nowhere.
6. **Gemini's seven rows were written from commit messages on 12-08**: no concurrency, cores, pentanomial
   counts or pre-screens, and no failed tests at all between 11-28 and 12-01. Either nothing failed in four
   days of seven passes, or failures went unrecorded. Three of its commits printed normalized Elo as Elo. Its
   commit dates are out of order (`7d9b487` dated 11-28 00:58 sits after commits dated 11-29; three commits
   share 11-28 00:57), so the dates in the log are approximate.

Inconsistent numbers:

7. **The note at `docs/IDEAS.md:144` is wrong.** It says the +7.4 for "keep checking moves" (#103) "includes
   both double singular extensions and keeping checking moves". The tested commit `914ca75` has parent
   `f64db09` (LMP improving) and its diff adds only `quiet_gives_check`; the double extension (`2f0178f`) was
   tested separately on the same parent. The commit message of `753c1ce` says the same ("Tested on top of LMP
   improving (#100)"). What is true is that the stack of the two was never tested. `chesssi_search.md` 1.19
   repeats the note.
8. **A sum of +88 measured +51 and then +32.** The net41 line's nine steps, its direct match against the old
   `main`, and the gauntlet (section 3.3).
9. **RFP's improving term:** +8.6 ± 5.0 over 5,312 games in November (old setup), −7.1 ± 7.9 on the GPU at
   300,000 nodes in December, and worth +2.4 ± 3.5 over 10,000 CPU games on 12-08. Either the old setup
   inflated it or later changes (the TT score in RFP, a wider margin interaction) absorbed it. It is the only
   old-setup pass that has been re-measured.
10. **A better hash lost 6 Elo.** Folding the non-pawn correction key so Black's keys spread properly failed
    its non-regression test at −6.46 ± 4.16 over 7,156 games. No explanation is recorded.
11. **Quiescence futility lost 47 Elo** with a margin most engines would call generous; the likely cause is
    two value scales (section 2.2). ProbCut's "beta + 200" has the same question mark.
12. **Pin-aware SEE** was tested at `[0, 5]` normalized on 12-03, eight days after the rules moved gainers to
    `[0, 10]`; the log credits GPT-6 (Codex) while the commit's author is Gemini 4 Neon; its row is dated
    12-03 and sits first in a table that is otherwise oldest-first under a header that says "newest first".
13. **The first net28 run** is 4,520 games in its row and 4,458 in the note about the old setup
    (`docs/IDEAS.md:113`, `:155`).
14. **Where the 11-03 gauntlet ran:** PC2 E-cores according to `docs/IDEAS.md:620` and the handoff; "both
    runs were on PC1" according to PR #117.
15. **Gauntlet conditions drift.** The four CCRL-style runs used 12 E-cores of PC1, 12 E-cores of PC2, 4 P-
    plus 7 E-cores, and 17 mixed cores. The time control is scaled by the median Stockfish 10 bench across
    the cores used, so on mixed cores some games run on cores much faster or slower than the scaling
    assumes. The ± 20 does not include this.

Process:

16. **Batched tests.** The six-change LMR rework (10-31) and the three-change LMR commit (11-30) both broke
    the one-idea rule; the second passed, so three changes that were each inconclusive alone are in `main`
    as one +16.0. Its history term reads continuation history after the move is made, past the end of a
    table row (`chesssi_search.md` 4.1, verified there with a sanitizer build). net31k12p bundled king
    buckets, pairwise activation and output buckets; output buckets alone had failed over 21,824 games.
17. **The bench signature does not see depth 8.** `bench` runs at depth 7 (`src/uci.cpp:24`) and singular
    extensions start at depth 8, so the double extension ("Bench unchanged") and the negative extension
    (bench 49977 before and after) left the signature untouched. A binary with a broken extension would still
    match its commit's `Bench:` line.
18. **The CPU SPSA was tuned on faulty games and judged on correct ones**, then logged as a failure of the
    retune. The tool has not been run since.
19. **The 60+0.6 retest rule has never been used**, though two results since it was made qualify (the
    deeper/shallower re-search at +2.78 ± 3.87; RFP's improving term).
20. **No simplification has ever passed.** Three `[−5, 0]` tests exist besides the history-bonus change: RFP
    removal at 60+0.6 (failed), the folded key (failed), RFP without improving (inconclusive).
21. **The GPU generated data with an outdated search from generation 13** until at least 11-26 (PR #116's
    caveat; the kernel matched `005fc57` while `main` had gained seven play-affecting changes). net27 and
    net28 were trained partly on that data (generations 13 to 16). Earlier, generation 10's seed 1001 was restarted and replayed 95.9M
    duplicate lines, and a cache keyed by file name made net17b train on net17's lines.
22. **Stale claims in the queue.** Items 11, 13, 15, 17, 20 and 21 still read "ready on" a branch or "untried"
    for changes that passed or were tested weeks ago, and the net26 entry still says "Running on PC2"
    (`docs/IDEAS.md:198-262`, `:271`).
23. **The stale-accumulator fix** (12-05) is in `main` with "Strength test pending" in its commit and row.
24. **README against the record:** it says GPU search testing is paused because calibration disagreed, while
    the newest calibration agrees at 300,000 nodes; it lists phase 5 as "not started" and the plan table
    stops at 11-03.
25. **Unfinished by design:** tests stopped to free cores account for 15 of Opus's 19 inconclusive rows.
    Node-fraction time management was stopped twice inside 2,500 games for network tests; history pruning was
    stopped at LLR −0.84 and logged as failed.

## 9. Sources and reproduction

- Log rows: `docs/IDEAS.md:14-137`; notes under the table `:139-190`; queue `:192-322`; novel ideas `:323-522`;
  training measurements `:524-579`; findings from old games `:581-599`; measurements `:601-680`.
- Networks: `nets/README.md` (net4 to net28 and net41).
- Reports: `docs/research/*/` (19 folders), `docs/results/` (net41 and pin-aware SEE match records with a
  verifier; RFP removal at 60+0.6).
- GPU tools and the 10-31 calibration: `gpu/README.md:150-200`.
- Outside the tree: issue #21 (78 comments, 2026-10-24 to 11-26), issue #31, PRs #63, #116, #117, #118, #125,
  read with `gh api`; `git log` and `git for-each-ref refs/remotes`.
- Ancestry checks for section 3.3: `git merge-base --is-ancestor <pass commit> <gauntlet commit>`.
- Every count and sum in sections 1, 2, 4 and 7 comes from one table of the 124 rows (date, author, runner,
  area, result, Elo, interval, games, setup). Authors are credited as the log's Model column credits them; a
  row with two models counts for the one that wrote the change.
- The sibling notes in this folder, `chesssi_search.md` (the search as it is now, with a present/absent
  checklist of 88 techniques) and `chesssi_nnue.md`, describe the code; this file describes the record.
