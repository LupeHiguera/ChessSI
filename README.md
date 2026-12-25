# ChessSI

My own personal benchmark of AGI, building the best possible chess engine.

AI writes most of the code. Every idea is tested and logged, pass or fail, so the log measures what each
AI model can actually do in research. The engine learns only from its own games.

## Where things stand

Updated 2026-12-23.

| | |
| --- | --- |
| **Rating** | **3676 ± 21** on the CCRL Blitz scale, measured 2026-12-23. This is our own estimate, not an official CCRL rating |
| **Last step** | Against the same opponents and openings as on 2026-12-19 (3654), it lost 74 games of 1,260 where it had lost 106 |
| **Default network** | net50, which also sees which pieces attack which ("threat inputs") |
| **Goal** | Beat Stockfish. The top of the CCRL Blitz list was about 3790 to 3804 in late November |
| **Who does what** | Claude leads, builds and tests. Astra (GPT-6) researches new ideas. The owner approves merges |

### Happening now (2026-12-25)

Seven changes reached `main` since the last rating, each tested against the version before it at 10+0.1:

| Change | Elo |
| --- | --- |
| Package of five changes to the hash table and the search | +9.1 ± 6.6 |
| 38 search terms from a screen on the graphics cards | +10.4 ± 7.1 |
| Draws at the end of a search count as draws | +3.6 ± 4.0 (had to show no harm) |
| Quiet moves in the order of their fitted chance to refute | +11.6 ± 7.6 |
| Clock terms from the same screen | +4.1 ± 3.8 |
| net49: more games and weight decay | +11.4 ± 7.7 |
| net50: a better link from value to expected points in the last training stages | +6.5 ± 5.1 |

These numbers do not simply add up, and self-play gains shrink against other engines.

### Next

- A new rating run against the same seven engines.
- A match of everything accepted at 60+0.6.
- The next screen of search terms on the graphics cards.

## Rating history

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

Runs marked "CCRL-style" copy CCRL Blitz's conditions as far as one PC can: 2'+1" scaled to this machine
(about 80.7 s + 0.67 s), Hash 128, and opponents with known CCRL ratings above and below ChessSI. Earlier
runs were played at 10+0.1 and read higher: the 2026-11-01 engine rated 79 points lower at the longer time
control. CCRL also gives its engines endgame tablebases, which ChessSI does not use.

## How it works

- **Search** looks ahead through possible moves. It uses principal variation search with a transposition
  table, and skips or shortens lines that are unlikely to matter: null-move, futility and late-move pruning,
  ProbCut, late move reductions and singular extensions. `Threads` runs Lazy SMP.
- **Evaluation** is a neural network (NNUE) that scores each position. net47 has a 1,024-unit first layer that
  reads the pieces and the attacks between them. The weights are built into the program.
  [Networks and training recipes](nets/README.md)
- **Training data** comes from ChessSI playing itself on two graphics cards (`gpu/`).
- **Testing** decides everything. A change to how the engine plays is accepted only after it passes a statistical match
  (SPRT) on the processor. [How we test](AGENTS.md)

The engine speaks UCI, so it plays in any chess GUI. `./chesssi bench` prints `35838` nodes.

## What we have learned

- **New: tuning the search on a graphics card.** It gained +40.4 ± 11.7 Elo. We found no earlier example of
  tuning games played on a card.
- **New: many shallow training games beat fewer deep ones.** With equal computing, the deeper set lost by
  71 to 84 Elo.
- **Partly new: an extra training target,** dropped before play. It gained +53.2 ± 15.6 Elo, and +34.6 ± 12.2 on
  other data. The Go program KataGo had done something similar.
- **Known, but large: trusting game results more in training.** In four separate matches, raising
  their weight in the final training stage gained 8 to 12 Elo each time.
- **Most purely new ideas have failed.** All four logged as Novel for the engine or its training did. They are in the
  log with the rest.

[The full log](docs/IDEAS.md) has every idea, its result and the AI model behind it.

## Quick start

```
make              # build ./chesssi
make pgo CXX=clang++   # the same engine, about 10% faster: built twice, with a profile of its own bench
make test         # move generation correctness
./chesssi bench   # speed and node-count signature
./chesssi         # UCI mode
```

## Docs

- [docs/IDEAS.md](docs/IDEAS.md): every idea tested, and the queue
- [nets/README.md](nets/README.md): every network and how it was trained
- [AGENTS.md](AGENTS.md): how AI agents work on this repo
- [docs/PLAN.md](docs/PLAN.md): goals, roadmap and testing method
- [docs/SETUP.md](docs/SETUP.md): setting up a machine

<details>
<summary>Progress against the original plan</summary>

| Phase | Planned | Reached |
| --- | --- | --- |
| 1 · Working engine, ~2000 | Weeks 1-2 | 2026-10-22: 2440, measured |
| 2 · Classical engine, 2800-3000 | Months 1-2 | Its search work was done on 2026-10-22; the network replaced PeSTO on 2026-10-23, so this band was passed with NNUE |
| 3 · Neural evaluation, 3200-3400 | Months 2-5 | 2026-10-23: 3150, measured; 2026-10-24: 3284, measured |
| 4 · Refinement, 3400-3500+ | Months 6-12+ | 2026-10-30: 3452, measured; 2026-10-31: 3499, measured; CCRL-style estimates: 3420 on 2026-11-01, 3482 on 2026-11-03 |
| 5 · The final gap, Stockfish level | A year or more | Under way: 3676 on 2026-12-23 |

</details>
