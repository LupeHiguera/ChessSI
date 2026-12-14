# Net42 beat net41 on fresh openings at equal work

On December 11 the RTX 5060 Ti completed 1,024 color-reversed opening pairs. Net42 scored **1,054/2,048 (51.46%)** against net41. Using openings as the independent units, the prespecified two-sided 95% interval was **50.26% to 52.67%**. This clears the fixed-node development screen. It does not establish a timed rating gain or a score against Stockfish.

| Result for net42 | Count |
| --- | ---: |
| Wins | 529 |
| Draws | 1,050 |
| Losses | 469 |

The pair counts at 0, ½, 1, 1½ and 2 points were 13, 232, 479, 282 and 18. Compute the score by dividing each pair's points by two and taking the mean. The margin is 1.96 times the sample standard deviation of those fractions divided by 32. There was no interim selection or early stopping.

## What changed

The pin-aware b985fc89 GPU search, 16 MiB table per side and nominal 300,000 nodes per decision were held constant. One network file changed. Net42's training run differed in both added ChessSI self-play and seed. The test cannot separate these causes. The 288-board run used one 5060 Ti. Four separate pilot openings first reproduced the exact trajectories under internal slot reversal.

UHO selection used seed 2026121142, distinct placement-and-mover families under horizontal reflection and color-swapped rank reflection. The earlier December 8 timed trial and its symmetries were excluded. The development source has a prior zero-overlap check against the reserved Stockfish endpoints. The transfer set remained closed.

Two independent replays validated all 245,489 search records and 243,926 played plies. The final search can end a game before the move is played. The saved traces contain 73,596,750,427 searched nodes. The [aggregate replay record](replication.json) identifies the immutable SQLite ledger and evaluator digests.

## Why this needs a clocked test

All 998 wins and losses ended when six successive scores favored one side by at least 1,348 raw units. Another 565 games drew on sixteen near-zero scores from move 40 onward. The remaining draws were 322 third occurrences, 72 fifty-move draws, 86 insufficient-material draws, three stalemates and two at the 600-ply limit. Sixty adverse half-point corrections would erase the lead. That is a sensitivity calculation. The replay validates the rules used and cannot tell us how many results would differ with continued play.

We also [replayed the complete set of recorded prefixes](counter-check.json) with the score counters from the installed fastchess f618e34, keeping the underlying search and other GPU rules fixed. These counters apply after the move and handle pawn moves, captures and resignations differently. For 1,409 games the rule resolved on the same search and for 57 it resolved earlier. All 1,466 retained the same result. The traces for 87 wins, 389 draws and 106 losses ended too soon to evaluate the new rule. Giving those 582 games every possible score bounds the result between 37.72% and 66.14%. This is a range of logically possible outcomes, not a confidence interval. The original GPU result stands under its own rules. The [fastchess manual](https://github.com/Disservin/fastchess/blob/master/man.md) describes the native referee options.

It is also impossible to split this edge into defense and conversion using the two games alone. Let a and b be White's score with net42 and net41 respectively. The advantage as White is a − b. The advantage as Black is (1 − b) − (1 − a), exactly the same number. A common opponent or controlled branch is required.

## Later checks on December 12

The 5060 Ti completed all 582 unresolved games with 4,142 additional searches under the registered counter rules. An independent legal replay found no result changes. Across all 2,048 games the score held at 51.46%. This is a sensitivity check on the original games.

The [timed comparison](native-net42.md) then passed the separate [0, 5] normalized SPRT. Three of its opening pairs shared a family with the fixed-node panel. The timed comparison supplies the promotion evidence. Both builds passed 35 perft cases, 17 search checks and the network reload regression.
