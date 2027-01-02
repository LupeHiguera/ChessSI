# Rating history

Every rating here is our own estimate from matches against engines with known ratings. None is an official CCRL rating.
`python docs/rating_chart.py` draws `docs/rating-light.svg` and `docs/rating-dark.svg` from the runs marked "CCRL-style"
in the table below. Run it again after you add a row.

## Measured ratings

All on the CCRL Blitz scale.

| Date | Engine | Rating | Games |
| --- | --- | --- | --- |
| 2026-10-22 | Classical search through late move reductions, PeSTO evaluation | 2440 ± 19 | 2,400 vs Stash 12-19 |
| 2026-10-23 | net7 and the full pruning set | 3150 ± 26 | 959 vs Stash 19-36 |
| 2026-10-23 | net8 and SEE pruning in quiescence | 3176 ± 29 | 600 vs Stash 27-36 |
| 2026-10-24 | net10 and a 21% faster search | 3284 ± 21 | 1,200 vs Stash 27-36 |
| 2026-10-30 | net14, singular extensions and internal iterative reductions | 3452 ± 24 | 1,200 vs Stash 27-36 |
| 2026-10-31 | Non-pawn correction history, continuation history, a null-move reduction that grows with eval − beta | 3499 ± 23 | 1,200 vs Stash 30-37 at 10+0.1 |
| 2026-11-01 | The same engine, under CCRL-style conditions | **3420 ± 21** | 1,260 vs seven engines rated 3375-3720 |
| 2026-11-03 | Main `014dd979`: net22-h768, RFP improving and speedups, under CCRL-style conditions | **3482 ± 21** | 1,260 against the same seven-engine pool, PC2 E-cores |
| 2026-11-26 | `06c5d46`: net28-h1536, minor/major correction history, the corrected adjudication and score scale, under CCRL-style conditions | **3550 ± 20** | 1,260 against the same seven-engine pool, PC1 P- and E-cores (1-4, 12-18) |
| 2026-12-07 | `870318d6`: net41, looser LMR, negative extension, pin-aware SEE, under CCRL-style conditions | **3582 ± 20** | 1,260 against the same seven-engine pool, PC1 P- and E-cores (0-17) |
| 2026-12-18 | `177930b1`: net44, ProbCut, null-move depth/3, node-based time management, eval-difference history, a faster threat stream and search, under CCRL-style conditions | **3634 ± 21** | 1,260 against the same seven-engine pool, PC1 P- and E-cores (0-15, 17, 18) |
| 2026-12-19 | Material scale and net45 trained mostly on game results, under CCRL-style conditions | **3654 ± 21** | 1,260 against the same seven-engine pool, PC1 P- and E-cores (0-15, 17, 18) |
| 2026-12-23 | `46e86512`: net47 (full threat inputs), under CCRL-style conditions | **3676 ± 21** | 1,260 against the same seven-engine pool, PC1 P- and E-cores (0-14, 17, 18) |
| 2026-12-25 | net50 in `9f234c6b`: package A, 38 search terms, the fitted quiet order, the new clock, under CCRL-style conditions | **3710 ± 23** | 1,260 against the same seven-engine pool, PC1 P- and E-cores (0-13, 17), 12 games at once |
| 2026-12-30 | Test version stk4, not in this repository yet: search settings tuned on the GPU, net62, faster code, under CCRL-style conditions | **3752 ± 23** | 1,260 against the same seven-engine pool, PC1 P- and E-cores, 12 games at once |
| 2026-12-31 | Test version stk11, not in this repository yet, under CCRL-style conditions | **3760 ± 23** | 1,260 against the same seven-engine pool, PC1 P- and E-cores, 12 games at once |
| 2027-01-01 | Test version stk12, not in this repository yet: two networks, one for positions with queens and one for positions without, under CCRL-style conditions | **3752 ± 23** | 1,260 against the same seven-engine pool and the same openings as stk4, PC1 P- and E-cores, 12 games at once |

Runs marked "CCRL-style" copy CCRL Blitz's conditions as far as one PC can: 2'+1" scaled to this machine
(about 80.7 s + 0.67 s), Hash 128, and opponents with known CCRL ratings above and below ChessSI. Earlier
runs were played at 10+0.1 and read higher: the 2026-11-01 engine rated 79 points lower at the longer time
control. CCRL also gives its engines endgame tablebases, which ChessSI does not use.

## Against Stockfish 19

The same conditions as the CCRL-style runs. These games are not part of the ratings above.

| Date | Engine | Wins | Draws | Losses | Score |
| --- | --- | --- | --- | --- | --- |
| 2026-12-30 | Test version stk4 | 1 | 132 | 47 | 37.2% |
| 2026-12-31 | Test version stk11 | 3 | 585 | 200 | 37.5% (45.4% with White, 29.6% with Black) |

## Progress against the original plan

| Phase | Planned | Reached |
| --- | --- | --- |
| 1 · Working engine, ~2000 | Weeks 1-2 | 2026-10-22: 2440, measured |
| 2 · Classical engine, 2800-3000 | Months 1-2 | Its search work was done on 2026-10-22; the network replaced PeSTO on 2026-10-23, so this band was passed with NNUE |
| 3 · Neural evaluation, 3200-3400 | Months 2-5 | 2026-10-23: 3150, measured; 2026-10-24: 3284, measured |
| 4 · Refinement, 3400-3500+ | Months 6-12+ | 2026-10-30: 3452, measured; 2026-10-31: 3499, measured; CCRL-style estimates: 3420 on 2026-11-01, 3482 on 2026-11-03 |
| 5 · The final gap, Stockfish level | A year or more | Under way: 3676 on 2026-12-23, 3710 on 2026-12-25, 3752 on 2026-12-30 with a test version |
