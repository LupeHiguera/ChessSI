# December 2026 ChessSI match evidence

Both tests used color-reversed pairs from the same opening FEN at 10 seconds plus 0.1 seconds per move. Each engine had one thread and 16 MiB of hash. The Elo estimates describe the candidate's score against the named ChessSI opponent.

| Candidate and opponent | Games | W / D / L | Pair counts¹ | Logistic Elo (95%) | Normalized SPRT | Final LLR |
| --- | ---: | --- | --- | ---: | --- | ---: |
| net41 CSNT vs net40 CSNO in the same executable | 3,244 | 826 / 1,671 / 747 | 15 / 348 / 818 / 425 / 16 | +8.46 ± 6.28 | [0, 10], H1 | 2.98 |
| Pin-aware static exchange evaluation vs its frozen net41 parent | 7,404 | 1,762 / 4,016 / 1,626 | 32 / 817 / 1,871 / 947 / 35 | +6.38 ± 4.14 | [0, 5], H1 | 2.97 |

¹ The five bins count pairs in which the candidate scored 0, ½, 1, 1½ or 2 points. The error bars use the variation between paired openings. The referee tested normalized Elo with α = β = 0.05 and acceptance boundaries of ±2.94.

## Recount the games

From the repository root, run the following with Python 3.8 or later.

```sh
python docs/results/net41-2026-12/verify.py
```

The verifier checks the public archive hashes, matches each PGN game to the referee's result for that game ID, and checks the movetext result, ply count, colors and starting FEN for each pair. It calculates W/D/L, the five pair counts and logistic Elo with its 95% error bar. It reads the terminal LLR and H1 decision from Fastchess's final report. Each `.pgn.gz` contains the original opening position and all played moves. Each `.referee.txt.gz` contains the corresponding original `Finished game` lines and the terminal result lines. Games are in referee ID order. The PGN export retains the original round numbers and omits engine-author tags, wall-clock times and per-move search commentary.

The manifest records SHA-256 digests of the public downloads, the source archives, the tested binaries, both network weights, the opening book and the referee. [Match manifest](manifest.json)

## Which games counted

**net41 vs net40, December 1–2.** Both sides used the executable recorded at source revision `bbfb82b3`. The only engine setting that differed was `EvalFile`. The opening seed was 2026120141, with 10 games at a time on CPUs 0–11. Fastchess recorded 3,245 finishes. Round 1,621 produced only game 3,242, a draw with net40 as White. The 1,622 scored pairs are rounds 1–1,620 and 1,622–1,623. A separate interrupted 14-game run contributed zero games. [net41 weights](../../../nets/net41-csnt-k12-h1024-ht128-ep24-cur.nnue) · [net40 weights](../../../nets/net40-csno-k12-h1024-ep24-cur.nnue)

**Pin-aware SEE, December 2–3.** Both engines used those same net41 weights. The parent was `573d82b9209abb834b386b8ef511216d54ca7ad8`. The candidate's sole engine source change was in `src/search.cpp`. The opening seed was 721401, with four games at a time on CPUs 0–3. Following an interruption, the referee retained 7,304 games in rounds 1–3,652. It resumed from that exact score and opening schedule. IDs 7,305–7,310 from the interrupted segment were quarantined and the continuation replayed those IDs. Rounds 3,653–3,702 added 100 scored games. The final single game 7,405 in round 3,703 finished before its partner and was excluded. The combined files contain each scored game once.

Both runs used Fastchess alpha 1.8.2 (build `20260726-f618e34`), random order from `UHO_Lichess_4852_v1.epd`, and a 15,000-game cap. Resign adjudication required both scores to reach 400 cp for three moves. Draw adjudication began at move 40 with an eight-move threshold of 10 cp. Each measured effect applies to the ChessSI baseline named in its row.
