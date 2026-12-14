# Net42 passed the timed qualification against net41

**Net42 scored 2,183/4,240 (51.49%)** at 10+0.1, a logistic estimate of +10.33 ± 5.57 Elo (95%). The normalized SPRT [0, 5] reached H1 at LLR 2.95 with boundaries ±2.94 and alpha and beta both 0.05. The normalized estimate was +19.39 ± 10.46. These are two scales for one test. No external engine played in this match.

| Net42 seat | Wins | Draws | Losses | Points |
| --- | ---: | ---: | ---: | ---: |
| White | 667 | 1,051 | 402 | 1,192.5 |
| Black | 442 | 1,097 | 581 | 990.5 |
| Both | 1,109 | 2,148 | 983 | 2,183 |

## Paired evidence

The first decisive boundary included 2,120 color-reversed starts. From zero to two points in half-point steps, pair counts were 17, 471, 1,021, 591 and 20. The central bin contains 543 double draws and 478 split wins. The archived PGN includes 4,241 games. Round 2,120 has a single draw with net42 as White. Round 2,121 has both games. Grouping by round, checking a common FEN and reversing colors gives the official result exactly. Truncating the file to its first 4,240 games would mishandle the incomplete round.

An independent parser checked the complete pairs, all 552,707 played plies and result tags. There were 1,570 normal endings and 2,670 adjudications. First start at 23:06:03 MST on December 11, 2026. Final counted finish at 08:56:38 MST on December 12. The reported game intervals cover the entire period at one-second resolution. There was one match attempt and no imported result.

The UHO_Lichess_4852_v1.epd development book used seed 2075910121. Counting identical piece placement and side to move with horizontal reflection and reversed colors gives 2,119 distinct families. No counted pair shared a family with the earlier 662-pair timed study. Three overlapped the 1,024-opening [GPU panel](replication.md). The three studies should not be pooled as independent samples. The same weights were tested throughout.

## Controlled change

Parent cc5b7ba2384ce965c920e5bed5102f6e49952b15. Both executables used a single search thread and 16 MiB hash. Four games ran concurrently on WSL guest CPUs 6, 8, 12 and 13. The current and historical data checks are recorded in the [network log](../../../nets/README.md) and [training audit](training-provenance.md). The data mix and training seed both changed between networks. Only the embedded weights differed between playing arms. The earlier 1,324-game result used a different hypothesis and an external evaluation file.

| Build | Search and test sources | Perft | RFP checks | Network reload | Bench |
| --- | --- | ---: | ---: | --- | ---: |
| Parent net41 | 26 matching files | 35/35 | 17/17 | Pass | 41,553 |
| Candidate net42 | Same 26 files | 35/35 | 17/17 | Pass | 44,343 |

[Machine-readable results and SHA-256 digests](native-net42.json) include both executable and weight identities, the test and bench log digests, the recorded policy and result, and the separate recount. This qualifies the exact substitution. Only a separately held Stockfish match can measure transfer.
