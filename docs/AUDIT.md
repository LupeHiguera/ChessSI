# Every idea we tried

This page goes through every idea in our test log, from the first one on 21 October 2026 to 27 December 2026. The good
ones, the bad ones and the ones where we never got an answer. The work of the last days comes further down, because it
is not finished.

AI programs wrote most of ChessSI and came up with most of the ideas. A human owner sets the direction, makes the
rules and decides what goes in.

The short version:

- We logged **253 tests**. **119** worked, **76** failed, **40** gave no clear answer, and
  **18** only measured something.
- Our rating went from **2440** on 22 October to **3710 ± 23** on 25 December. Those are our own measurements, not
  official ones. First place on the list we aim for is at about 3790.
- **Most of what worked was already known.** Other chess programs had it first. We say which ones below.
- The AI had four completely new chess ideas. **All four failed.**
- Big groups of AI agents, including one of 1,000, found faults and useful checks. They did not find a big new idea.

## Contents

1. [How an idea is tested](#how-an-idea-is-tested)
2. [How to read the lists](#how-to-read-the-lists)
3. [The score](#the-score)
4. [What helped the most](#what-helped-the-most)
5. [All the ideas](#all-the-ideas)
6. [The big AI swarms](#the-big-ai-swarms)
7. [Being tested now](#being-tested-now)
8. [Which ideas were really ours](#which-ideas-were-really-ours)
9. [What we took from others](#what-we-took-from-others)
10. [Mistakes we made](#mistakes-we-made)
11. [What our numbers can't tell you](#what-our-numbers-cant-tell-you)
12. [Not tried yet](#not-tried-yet)
13. [Where the records are](#where-the-records-are)

## How an idea is tested

1. An AI writes the smallest version of the idea.
2. The new version plays the old one, usually with 10 seconds a side plus a tenth of a second a move. Every opening is
   played twice, once with each color.
3. The match stops when the result is clear enough, or when it reaches a limit that was set before the first game.
4. If the new version is better, it stays. If not, it goes. Either way it is written down.

Some ideas never got to a match. If a change is only about speed, we time it. If a cheap check on stored games already
says no, we stop there.

## How to read the lists

- **Elo** is a measure of playing strength. If one version is 10 Elo stronger, it scores about 51.4% against the other.
- **±** shows how sure we are. "+10 ± 6" means the true value is most likely somewhere between +4 and +16.
- **Worked** means it passed its test. A few of those were later replaced by something better.
- **Failed** means it lost, was too slow, or missed a mark that was set beforehand.
- **Unclear** means the match ended or was stopped before there was an answer.
- **Measured** means we only wanted to know something.
- An empty Elo cell means no match was played.
- **AI** says who had the idea, wrote it or tested it. Claude is made by Anthropic. GPT-6 (also called Astra) is made by
  OpenAI, Grok by xAI and Gemini by Google.

## The score

| Part | Ideas | Worked | Failed | Unclear | Only measured |
| --- | --- | --- | --- | --- | --- |
| Looking ahead | 58 | 30 | 14 | 14 | 0 |
| Move order and memory | 24 | 10 | 6 | 8 | 0 |
| Learning during the game | 10 | 3 | 7 | 0 | 0 |
| The clock | 10 | 3 | 5 | 2 | 0 |
| Neural networks | 65 | 38 | 16 | 7 | 4 |
| How the networks are taught | 29 | 10 | 13 | 6 | 0 |
| Practice games | 12 | 1 | 9 | 1 | 1 |
| Speed | 24 | 17 | 6 | 1 | 0 |
| Repairs | 8 | 7 | 0 | 1 | 0 |
| Tests of the tests | 13 | 0 | 0 | 0 | 13 |
| **All** | **253** | **119** | **76** | **40** | **18** |

Several AIs often worked on the same idea. Claude is named in 225 tests, GPT-6 in 61, Gemini in 20 and Grok in 8.

## What helped the most

| Idea | Elo in its own test |
| --- | --- |
| The first neural network in place of hand-made tables | +203 ± 33 |
| Null move: hand the opponent a free move and see if we still stand well | +157 ± 27 |
| Network 6, with twice the practice games and a helper used only in training | +139 ± 25 |
| Network 7, with more practice games | +104 ± 22 |
| Looking less deeply at moves far down the list | +84 ± 19 |
| Trying moves first that worked before | +60 ± 16 |
| Network 10, with twice the practice games again | +57 ± 15 |
| Network 19b, twice as wide | +57 ± 14 |
| Guessing the score first and searching around it | +56 ± 15 |
| Looking deeper when only one move is good | +56 ± 13 |

These numbers can't be added up. Each one was measured against the version of its day, and gains shrink as the program
gets stronger.

Using four processor cores instead of one gave +129 ± 21. That is a matter of hardware more than of a better idea.

## All the ideas

### Looking ahead

A chess program can't look at everything. These ideas decide which lines deserve a deeper look and which can be dropped.

| Date | Idea | Result | Elo | Games | AI |
| --- | --- | --- | --- | --- | --- |
| 22 Oct | In check, look at every way out even in the final capture search | Failed | −11.8 ± 8.4 | 4,026 | GPT-6 |
| 22 Oct | Null move: give the opponent a free move, and if we still stand well, stop looking here | Worked | +157.1 ± 27.0 | 472 | Claude |
| 22 Oct | Late move reductions: look less deeply at moves far down the list | Worked | +83.7 ± 19.4 | 732 | Claude |
| 22 Oct | Reverse futility: if we are far ahead near the end of a line, stop looking | Worked | +39.4 ± 14.0 | 1,568 | GPT-6 |
| 22 Oct | Aspiration windows: guess the score first and search only around it | Worked | +56.1 ± 15.0 | 944 | Claude |
| 22 Oct | Late move pruning: near the end of a line, skip moves far down the list. *Worked once history sorted the moves* | Failed | −140.0 ± 39.8 | 238 | Claude |
| 22 Oct | Reverse futility again, on the newer engine | Worked | +68.0 ± 16.5 | 802 | GPT-6 |
| 22 Oct | Late move pruning again, now that history sorts the moves | Worked | +52.5 ± 14.9 | 1,000 | Claude |
| 22 Oct | Reverse futility in longer games. *Ran out of time* | Unclear |  |  | GPT-6 |
| 22 Oct | Futility: near the end of a line, skip quiet moves when we are far behind | Worked | +43.3 ± 13.4 | 1,210 | Claude |
| 22 Oct | Reverse futility a third time, together with futility | Worked | +31.4 ± 11.6 | 1,730 | GPT-6 |
| 22 Oct | Skip losing captures in the final capture search. *Stopped early. Worked later with a network* | Unclear | +6.0 ± 4.7 | 9,398 | Claude |
| 23 Oct | Take reverse futility out again and see if anyone misses it. *We missed it, so it stayed* | Failed | −37.0 ± 12.3 | 1,376 | GPT-6 |
| 23 Oct | Skip losing captures in the final capture search, now with a network | Worked | +22.2 ± 9.1 | 2,212 | Claude |
| 23 Oct | Look even less deeply at late moves when our position is getting worse. *Stopped early* | Unclear | +6.7 ± 13.9 | 940 | Claude |
| 23 Oct | Mark positions whose score jumps around and look deeper there. *Happened far too rarely, so no games* | Failed |  |  | Claude, GPT-6 |
| 24 Oct | Use several processor cores at once: 4 against 1. *Fixed match, not a full test* | Worked | +129.0 ± 20.6 | 400 | Claude |
| 25 Oct | Let thousands of games on a graphics card set 17 numbers of the search | Worked | +40.4 ± 11.7 | 1,046 | Claude |
| 26 Oct | Skip losing moves in the main search as well | Worked | +24.2 ± 9.3 | 1,856 | Claude |
| 27 Oct | Let a move's history decide how deeply we look at it. *At most a tiny gain* | Unclear | +0.4 ± 2.3 | 28,070 | Claude |
| 29 Oct | Singular extensions: when one move is clearly the only good one, look deeper at it | Worked | +56.0 ± 13.2 | 777 | Claude, Grok |
| 30 Oct | With no remembered best move, look a little less deeply | Worked | +15.6 ± 7.1 | 2,770 | Claude, Grok |
| 31 Oct | Rebuild the rules for late moves in one go | Failed | −13.9 ± 7.4 | 2,628 | Claude, Grok |
| 31 Oct | A bigger null-move cut when we are further ahead | Worked | +7.9 ± 4.8 | 5,800 | Claude |
| 1 Nov | Skip quiet moves with a bad history. *Stopped early* | Failed | +0.2 ± 3.8 | 9,378 | Claude |
| 2 Nov | Reverse futility asks whether our position is improving | Worked | +8.6 ± 5.0 | 5,312 | Claude |
| 2 Nov | Late move pruning asks the same | Worked | +8.4 ± 5.0 | 5,746 | Claude |
| 2 Nov | History decides the depth of late moves, second try | Unclear | +0.5 ± 3.0 | 15,000 | Claude |
| 3 Nov | Look two steps deeper when a move is by far the only good one | Worked | +16.1 ± 7.2 | 2,652 | Claude |
| 3 Nov | Never skip a quiet move that gives check | Worked | +7.4 ± 4.6 | 6,342 | Claude |
| 3 Nov | Look less deeply at losing captures | Failed | −32.9 ± 11.3 | 1,220 | Claude |
| 3 Nov | Look less deeply at late moves when not improving, again. *Stopped early* | Unclear | +2.1 ± 3.6 | 10,064 | Claude |
| 3 Nov | ProbCut: stop early when a good capture already wins enough. *Passed in December in another form* | Unclear | −0.9 ± 2.9 | 15,000 | Claude |
| 4 Nov | Use the remembered score as a better judge before cutting a line | Worked | +6.5 ± 4.2 | 7,496 | Claude |
| 4 Nov | Futility by the depth really searched | Unclear | +0.9 ± 2.9 | 15,000 | Claude |
| 24 Nov | Look less deeply where the opponent should have a refutation. *Stopped early* | Unclear | −0.7 ± 3.3 | 11,720 | Claude |
| 25 Nov | Set 24 numbers of the search with games on the processor | Failed | −3.5 ± 6.3 | 3,022 | Claude |
| 29 Nov | Look less deeply when several moves are good | Worked | +4.5 ± 3.5 | 11,354 | Gemini |
| 30 Nov | Three changes to late moves, tested as one | Worked | +16.0 ± 9.5 | 1,432 | Gemini |
| 3 Dec | When counting out an exchange of pieces, know that a pinned piece cannot take back | Worked | +6.4 ± 4.1 | 7,404 | GPT-6 |
| 6 Dec | After a surprise, look a bit deeper or a bit less deeply. *Time ran out* | Unclear | −0.6 ± 10.2 | 1,162 | Claude, Gemini |
| 7 Dec | Skip captures that cannot help. *Our own mistake: two different units were mixed* | Failed | −47.1 ± 17.9 | 416 | Claude |
| 7 Dec | Deeper or less deeply after a surprise, second run | Unclear | +2.8 ± 3.9 | 8,000 | Claude, Gemini |
| 8 Dec | Make reverse futility simpler | Unclear | −2.4 ± 3.5 | 10,000 | Claude |
| 8 Dec | Deeper or less deeply after a surprise, 21,000 games in all. *Added later in a package* | Unclear | +3.4 ± 2.4 | 21,162 | Claude, Gemini |
| 14 Dec | The repair of a history table and two small rules, tested as one | Worked | +5.0 ± 4.0 | 7,412 | Claude |
| 15 Dec | Skip captures that cannot help, with the units put right. *Stopped early* | Unclear | +2.0 ± 3.8 | 8,600 | Claude |
| 16 Dec | Only look deeper in check at the very end of a line | Worked | +4.7 ± 3.7 | 9,184 | Claude |
| 16 Dec | A bigger null-move cut, and time by how clear the best move is | Worked | +10.9 ± 7.5 | 2,324 | Claude |
| 18 Dec | ProbCut in the form other strong engines use | Worked | +13.6 ± 8.5 | 1,658 | Claude |
| 23 Dec | Set the depth of late moves from measured tables. *Only moved work around* | Failed |  |  | Claude, GPT-6 |
| 23 Dec | Look again at moves that only just failed. *More mistakes than the plain way* | Failed |  |  | Claude |
| 24 Dec | Package A: five small search rules | Worked | +9.1 ± 6.6 | 2,750 | Claude, GPT-6 |
| 24 Dec | 38 search rules picked by a screen on the graphics cards | Worked | +10.4 ± 7.1 | 2,264 | Claude, GPT-6 |
| 25 Dec | Skip a move when we can foresee that its line ends at once. *Too rare* | Failed |  |  | Claude |
| 25 Dec | Package G: three search settings | Worked | +6.7 ± 5.2 | 4,126 | Claude |
| 27 Dec | 47 settings from a bigger screen | Failed | −18.1 ± 11.6 | 866 | Claude |
| 27 Dec | 37 of those settings, without the ones for the clock | Failed | +2.5 ± 3.9 | 8,000 | Claude |

### Move order and memory

The earlier the program tries the best move, the more it can skip. It also keeps a big table of positions it has seen.

| Date | Idea | Result | Elo | Games | AI |
| --- | --- | --- | --- | --- | --- |
| 21 Oct | Killer moves: a quiet move that refuted one line is tried early in the lines next to it | Worked | +43.5 ± 14.2 | 1,332 | Claude |
| 21 Oct | History: remember which quiet moves have worked before and try them first. *Worked on the second try, a day later* | Failed | −2.7 ± 4.7 | 11,690 | Claude |
| 22 Oct | History again, now that late moves are looked at less deeply | Worked | +60.4 ± 16.1 | 930 | Claude |
| 23 Oct | Read the memory table in the final capture search | Failed | −19.7 ± 19.3 | 600 | Claude |
| 23 Oct | Read and write the memory table there. *Had two faults* | Failed | −18.3 ± 26.1 | 380 | Claude |
| 23 Oct | Continuation history: which move works well after which move. *Worked eight days later, when the table was kept between moves* | Failed | −2.9 ± 18.1 | 600 | Claude |
| 23 Oct | Keep the history table from one move to the next | Failed | −9.9 ± 18.5 | 600 | Claude |
| 23 Oct | Better rule for what to throw out of the memory table. *Stopped early* | Unclear | +10.4 ± 8.9 | 2,998 | Claude |
| 23 Oct | The same rule with a network. *Stopped early* | Unclear | +4.4 ± 7.9 | 3,660 | Claude |
| 26 Oct | The better rule for the memory table, tested to the end this time | Worked | +5.0 ± 3.6 | 11,304 | Claude |
| 26 Oct | Try losing captures last | Worked | +30.4 ± 10.4 | 1,488 | Claude |
| 27 Oct | Keep half of the history table between moves. *At most a tiny gain* | Unclear | +0.7 ± 2.7 | 19,978 | Claude |
| 29 Oct | Read and write the memory table in the final capture search, third try. *Match ended without an answer* | Unclear | +0.7 ± 3.2 | 15,000 | Claude, Grok |
| 30 Oct | Learn which captures work | Unclear | −2.2 ± 4.8 | 6,000 | Grok |
| 31 Oct | Continuation history, kept between moves | Worked | +22.5 ± 8.7 | 1,882 | Claude, Grok |
| 1 Nov | Reward good moves in even steps, not with the square of the depth | Worked | +21.2 ± 9.0 | 1,776 | Claude |
| 3 Nov | Four slots in every row of the memory table | Worked | +15.2 ± 6.8 | 2,680 | Claude |
| 23 Nov | Learn which captures work, second try. *Stopped early* | Unclear | −0.5 ± 6.0 | 3,598 | Claude |
| 23 Nov | Keep the history table, third try. *Stopped early* | Unclear | −3.3 ± 5.8 | 3,616 | Claude |
| 17 Dec | Learn from how much a move changed the score, with the surprise rule | Worked | +7.0 ± 5.4 | 4,134 | Claude, Gemini |
| 18 Dec | Learn which captures work, third try | Unclear | +0.4 ± 4.5 | 6,000 | Claude |
| 23 Dec | Start every game with a learned move table instead of an empty one. *No gain on paper* | Failed |  |  | Claude, GPT-6 |
| 23 Dec | The memory table in the final capture search, fourth try, now it also keeps the network's score | Worked | +12.7 ± 8.1 | 1,720 | Claude |
| 24 Dec | Sort quiet moves by a fitted chance that they work | Worked | +11.6 ± 7.6 | 1,884 | Claude, GPT-6 |

### Learning during the game

The network makes the same kind of mistake again and again in one game. These ideas let the program notice and correct
for it while it plays.

| Date | Idea | Result | Elo | Games | AI |
| --- | --- | --- | --- | --- | --- |
| 24 Oct | Learn from the network's own inner signals where it is usually wrong. *No use in close positions, so no games* | Failed |  |  | Claude |
| 26 Oct | Pawn correction: learn during the game how wrong the network is for each pawn shape | Worked | +18.5 ± 7.9 | 2,394 | Claude |
| 30 Oct | Correction for all pieces that are not pawns | Worked | +16.7 ± 7.3 | 2,514 | Grok |
| 25 Nov | Correction for small pieces and for big pieces | Worked | +6.1 ± 4.9 | 5,150 | Claude |
| 26 Nov | Correction by the last two moves | Failed | −1.8 ± 5.4 | 4,294 | Claude |
| 26 Nov | A tidier key for the piece correction | Failed | −6.5 ± 4.2 | 7,156 | Claude |
| 23 Dec | One correction table for both sides. *More errors on paper* | Failed |  |  | Claude |
| 25 Dec | Trust the correction twice as much | Failed | 0.0 ± 2.7 | 16,000 | Claude |
| 25 Dec | Two more rules for memory and correction | Failed | −10.4 ± 8.9 | 1,372 | Claude |
| 27 Dec | Learn during the game from the network's output layer. *Missed its mark* | Failed |  |  | Claude |

### The clock

How long to think about each move.

| Date | Idea | Result | Elo | Games | AI |
| --- | --- | --- | --- | --- | --- |
| 24 Oct | Move sooner when the best move is settled, later when the score is falling | Worked | +15.1 ± 7.3 | 3,150 | Claude |
| 2 Nov | Spend less time when most of the search went into one move. *Stopped early* | Unclear | +2.3 ± 7.6 | 2,420 | Claude |
| 2 Nov | The same, second try. *Stopped early* | Unclear | −2.5 ± 9.1 | 1,700 | Claude |
| 7 Dec | Measure a falling score in the right unit | Failed | −0.1 ± 4.1 | 6,822 | Claude, Gemini |
| 23 Dec | Use a better move found in the moment the clock stops. *Gain not proven* | Failed |  |  | Claude, GPT-6 |
| 23 Dec | Allow more time in an emergency. *Missed its mark by a little* | Failed |  |  | Claude, GPT-6 |
| 24 Dec | A new clock with 12 settings. *Passed at the game limit, not outright* | Worked | +4.1 ± 3.8 | 8,000 | Claude, GPT-6 |
| 26 Dec | Spend more time early in long games | Failed | +0.5 ± 6.0 | 3,000 | Claude |
| 26 Dec | A second output that warns "look longer here". *Knew no more than the clock did* | Failed |  |  | Claude |
| 27 Dec | Ten clock settings from the bigger screen, at half strength | Worked | +9.1 ± 6.5 | 2,740 | Claude |

### Neural networks

The network looks at a position and says who is better. Networks have numbers, not names. We say how many practice
positions they learned from where that was the main change.

| Date | Idea | Result | Elo | Games | AI |
| --- | --- | --- | --- | --- | --- |
| 22 Oct | The first neural network, taught on 2.5 million positions. *Stopped for a better one* | Unclear | +47.8 ± 29.3 | 380 | Claude |
| 23 Oct | Network 4 replaces the hand-made tables. 17.5 million positions | Worked | +203.3 ± 33.2 | 416 | Claude |
| 23 Oct | Network 6: twice the data and a helper output used only in training | Worked | +138.6 ± 24.7 | 496 | Claude |
| 23 Oct | Network 7: 65 million positions | Worked | +103.7 ± 21.8 | 628 | Claude |
| 23 Oct | Eight outputs, one for each number of pieces. *Stopped early* | Unclear | −0.7 ± 14.7 | 1,002 | Claude |
| 23 Oct | Network 8: 91 million positions | Worked | +43.1 ± 13.2 | 1,208 | Claude |
| 23 Oct | Network 9: 120 million positions, duplicates removed properly | Worked | +48.4 ± 14.3 | 1,062 | Claude |
| 24 Oct | Network 10: 234 million positions | Worked | +56.8 ± 14.5 | 840 | Claude |
| 24 Oct | First layer twice as wide (512). *Small gain at most, slower* | Unclear | +3.4 ± 4.8 | 8,116 | Claude |
| 26 Oct | Network 11: 538 million positions | Worked | +50.7 ± 13.2 | 924 | Claude |
| 26 Oct | Eight outputs by number of pieces, with far more data. *Came in for good with network 31* | Failed | −0.5 ± 2.8 | 21,824 | Claude |
| 27 Oct | Network 12: only games of the newest network | Worked | +32.1 ± 10.8 | 1,420 | Claude |
| 29 Oct | Network 14: network 12 taught further on new games | Worked | +14.0 ± 6.9 | 3,376 | Grok |
| 1 Nov | Network 19b: first layer of 512 | Worked | +56.6 ± 14.1 | 824 | Claude |
| 1 Nov | Network 19b in longer games | Worked | +49.4 ± 13.0 | 906 | Claude |
| 1 Nov | Network 21: 4 billion positions from three generations. *Lost on the graphics card* | Failed |  | 6,144 | Claude |
| 2 Nov | Network 20: first layer of 768 | Worked | +19.1 ± 8.2 | 2,362 | Claude |
| 2 Nov | Network 22, small version. *The larger one was better* | Failed |  | 6,144 | Claude |
| 2 Nov | Network 22, large version: 977 million positions | Worked | +16.8 ± 7.5 | 2,602 | Claude |
| 2 Nov | Network 23: only the newest games. *Too few games. Lost on the graphics card* | Failed |  | 6,144 | Claude |
| 3 Nov | Network 24: 1.4 billion positions | Worked | +10.5 ± 5.7 | 4,422 | Claude |
| 4 Nov | Network 25: first layer of 1,024 | Worked | +7.7 ± 4.8 | 6,360 | Claude |
| 23 Nov | Network 27: first layer of 1,536 | Worked | +11.9 ± 6.1 | 3,718 | Claude |
| 23 Nov | Network 26: more data, same size. *Stopped, network 27 was better* | Unclear | +5.8 ± 6.2 | 3,722 | Claude |
| 24 Nov | Network 28 under the old test rules. *Stopped and run again, see below* | Unclear | +4.2 ± 5.6 | 4,520 | Claude |
| 25 Nov | Network 28: 2.7 billion positions | Worked | +6.6 ± 5.2 | 4,870 | Claude |
| 29 Nov | Network 31: 12 zones for the king and eight outputs | Worked | +15.3 ± 9.4 | 1,586 | Gemini |
| 29 Nov | Network 31 with a narrower first layer (1,024). *Faster and as good* | Worked | +5.6 ± 4.6 | 6,768 | Gemini |
| 30 Nov | Network 34: a new kind of output layer | Worked | +10.2 ± 7.4 | 2,714 | Gemini |
| 30 Nov | Network 36: trained longer | Worked | +16.2 ± 9.7 | 1,458 | Gemini |
| 1 Dec | Network 40: more games | Worked | +6.4 ± 5.1 | 5,466 | Gemini |
| 2 Dec | Network 41: a second small network for attacks between pieces | Worked | +8.5 ± 6.3 | 3,244 | GPT-6, Gemini |
| 8 Dec | Network 42: 4.7 billion positions | Worked | +17.1 ± 9.9 | 1,324 | Claude |
| 12 Dec | Put network 42 in place of network 41 | Worked | +10.3 ± 5.6 | 4,240 | GPT-6 |
| 15 Dec | Network 43: 5.8 billion positions | Worked | +4.4 ± 3.4 | 11,656 | Claude |
| 16 Dec | A deeper output part (network 44h). *Judges better but is too slow* | Failed | −14.5 ± 10.5 | 1,058 | Claude, Gemini |
| 16 Dec | The deeper output part again, speed left out. *Judges better, not used* | Measured | +17.7 ± 10.3 | 1,334 | Claude |
| 16 Dec | The same with finer numbers, speed left out. *Judges better, not used* | Measured | +9.7 ± 7.1 | 2,930 | Claude |
| 16 Dec | The same, trained for rough numbers, speed left out. *Judges better, not used* | Measured | +17.5 ± 10.3 | 1,390 | Claude |
| 17 Dec | Network 44: more games and 20,000-position searches | Worked | +9.5 ± 6.8 | 2,866 | Claude |
| 17 Dec | The deeper output part made lighter, speed left out. *Judges a little better, not enough for its price* | Failed | +5.1 ± 5.0 | 6,000 | Claude |
| 17 Dec | The deeper output part without the attack part. *Stopped early* | Unclear | −4.6 ± 13.3 | 608 | Gemini |
| 17 Dec | The deeper output part without the attack part, speed left out | Failed | −19.1 ± 13.1 | 964 | Gemini |
| 17 Dec | 16 king zones in place of 12 | Failed | −4.4 ± 7.1 | 2,746 | Claude |
| 19 Dec | Turn the score down when few pieces are left | Worked | +5.4 ± 4.3 | 6,106 | Claude |
| 19 Dec | Network 45: new games and 40% game result | Worked | +17.1 ± 9.9 | 1,344 | Claude, GPT-6 |
| 19 Dec | Network 45 again, together with the piece scale. *A check* | Worked | +17.4 ± 9.9 | 1,336 | Claude |
| 20 Dec | Network 45 as it went into the engine | Worked | +19.9 ± 10.9 | 1,138 | Claude, GPT-6 |
| 21 Dec | Network 45t: last lesson only from game results, plus one gentle extra round | Worked | +13.7 ± 8.5 | 1,628 | Claude |
| 21 Dec | Network 46: more games | Worked | +8.3 ± 6.1 | 3,228 | Claude |
| 21 Dec | Network 46 with the last lessons of network 45t | Failed | −1.3 ± 5.2 | 4,838 | Claude |
| 21 Dec | Fit the piece scale again | Failed | −9.7 ± 9.0 | 1,500 | Claude |
| 21 Dec | Feed every attack between pieces into the first layer: how slow is it? *Too slow at first* | Measured |  |  | Claude |
| 22 Dec | Attacks in the first layer, small trial networks | Worked | +6.6 ± 5.2 | 4,864 | Claude |
| 22 Dec | Network 47: attacks in the first layer, full training | Worked | +10.1 ± 7.1 | 2,538 | Claude |
| 23 Dec | Room for larger attack numbers. *Slightly worse on paper* | Failed |  |  | Claude, GPT-6 |
| 23 Dec | Extra inputs for pairs of pawns. *6.7% slower* | Failed |  |  | Claude, GPT-6 |
| 25 Dec | Network 49: 0.8 billion more positions | Worked | +11.4 ± 7.7 | 2,106 | Claude |
| 25 Dec | Network 50: network 49 with a better curve from score to winning chance | Worked | +6.5 ± 5.0 | 4,272 | Claude |
| 26 Dec | A narrower first layer (768) with attacks | Unclear | +3.8 ± 3.3 | 12,000 | Claude |
| 26 Dec | Change the piece scale, third try | Failed | −1.2 ± 5.0 | 4,766 | Claude |
| 26 Dec | Network 51: 0.85 billion more positions | Failed | −7.5 ± 8.0 | 1,808 | Claude |
| 27 Dec | Network 52: a small extra layer in the output | Worked | +8.4 ± 6.1 | 2,920 | Claude |
| 27 Dec | A wider output layer. *Missed its mark* | Failed |  |  | Claude |
| 27 Dec | Network 53: the extra layer from the start of training. *Stopped at its first check* | Failed |  |  | Claude |

Where a row says "speed left out", both sides looked at the same number of positions for each move. That shows how well
a network judges, not how strong the program is with it.

### How the networks are taught

Each practice position comes with two lessons: what our own search thought of it, and who won the game.

| Date | Idea | Result | Elo | Games | AI |
| --- | --- | --- | --- | --- | --- |
| 23 Oct | The helper output tested alone: the network also learns to guess the score a few moves later | Worked | +53.2 ± 15.6 | 1,066 | Claude |
| 23 Oct | The same helper test repeated on other data | Worked | +34.6 ± 12.2 | 1,502 | Claude |
| 23 Oct | Teach only from search scores and leave out who won the game | Failed | −80.4 ± 18.7 | 642 | Claude |
| 23 Oct | A second helper output that guesses the move played. *Learned worse, so no games* | Failed |  |  | Claude |
| 23 Oct | Give the game result 40% of the lesson, not 25%. *Stopped early* | Unclear | +1.8 ± 13.4 | 1,160 | Claude |
| 24 Oct | Flip positions left to right for free extra data | Failed | −18.2 ± 9.2 | 2,370 | Claude |
| 24 Oct | Let the game result teach the first layer only half as much | Failed | −34.5 ± 12.4 | 1,312 | Claude |
| 24 Oct | A helper output that guesses a whole spread of scores, not one | Failed | −49.3 ± 14.9 | 1,014 | Claude |
| 18 Dec | Give the game result 40% of the last lesson | Worked | +11.4 ± 7.8 | 2,198 | Claude, GPT-6 |
| 18 Dec | Use the careful games twice | Failed | −8.7 ± 8.6 | 1,648 | Claude, GPT-6 |
| 19 Dec | One more gentle round of training. *Learned no better, so no games* | Failed |  |  | Claude |
| 19 Dec | Game result 50% | Worked | +7.9 ± 6.0 | 3,478 | Claude, GPT-6 |
| 19 Dec | Game result 60% | Worked | +9.9 ± 7.0 | 2,680 | Claude, GPT-6 |
| 19 Dec | Game result 70% | Unclear | +3.0 ± 4.0 | 8,000 | Claude, GPT-6 |
| 19 Dec | Game result 80% | Worked | +12.3 ± 8.1 | 1,922 | Claude, GPT-6 |
| 20 Dec | The steps from 25% to 80% together. *A check* | Worked | +32.4 ± 14.0 | 646 | Claude |
| 20 Dec | Game result 100% in the last lesson | Worked | +7.3 ± 5.7 | 3,922 | Claude, GPT-6 |
| 20 Dec | 100% against 80% on the main version | Unclear | +2.5 ± 3.9 | 8,000 | Claude |
| 20 Dec | More game result in the long first lesson too | Failed | −7.3 ± 8.3 | 1,914 | Claude |
| 20 Dec | Is the gain just a change in the size of the score? *Given up after 55 games* | Unclear |  |  | Claude, GPT-6 |
| 20 Dec | Six more recipes for the last lesson. *None passed on paper* | Failed |  |  | Claude, GPT-6 |
| 20 Dec | One gentle extra round on the 80% network | Unclear | +3.6 ± 3.9 | 8,000 | Claude, GPT-6 |
| 21 Dec | One gentle extra round on the 100% network | Worked | +7.2 ± 5.5 | 3,852 | Claude, GPT-6 |
| 23 Dec | Average the numbers of several networks. *No gain on paper* | Failed |  |  | Claude, GPT-6 |
| 23 Dec | Three small changes to the last lessons. *No gain on paper* | Failed |  |  | Claude, GPT-6 |
| 25 Dec | A better curve from score to winning chance. *Trial on the graphics card* | Worked | +5.7 ± 4.2 | 8,000 | Claude |
| 26 Dec | Use the average of two networks as a teacher. *Tried later with four* | Unclear |  |  | Claude |
| 27 Dec | Network 54: half from results, half from four of our own networks. *Missed its mark* | Failed |  |  | Claude |
| 27 Dec | Network 55: half from results, half from search scores. *Stopped at its first check* | Failed |  |  | Claude |

### Practice games

The networks learn only from games that ChessSI played against itself. These ideas are about which games to play and
which positions to use.

| Date | Idea | Result | Elo | Games | AI |
| --- | --- | --- | --- | --- | --- |
| 25 Oct | Average the labels of positions that turn up many times. *Almost none did* | Unclear |  |  | GPT-6 |
| 25 Nov | Fewer careful practice games in place of many quick ones, for the same computer time. *Much worse, so we play many quick ones* | Measured | −83.7 ± 12.0 | 2,048 | Claude |
| 23 Dec | Pick positions where the search changes its mind twice. *No gain on paper* | Failed |  |  | GPT-6 |
| 23 Dec | Weaken the result of games that looked drawn. *No gain on paper* | Failed |  |  | GPT-6 |
| 23 Dec | Trust quiet moves whose score hardly changes. *No gain on paper* | Failed |  |  | GPT-6 |
| 23 Dec | Play the same start again with other limits. *No gain on paper* | Failed |  |  | GPT-6 |
| 23 Dec | Teach more on middlegames with queens. *No gain on paper* | Failed |  |  | Claude, GPT-6 |
| 23 Dec | Weigh positions by how often the search meets them. *No gain on paper* | Failed |  |  | Claude, GPT-6 |
| 23 Dec | The same with other weights. *No gain on paper* | Failed |  |  | Claude, GPT-6 |
| 23 Dec | A network trained with those weights. *No gain on paper* | Failed |  |  | Claude, GPT-6 |
| 23 Dec | Let network 47 play the training games. *Worked on the second try, after a speedup* | Worked | +16.3 ± 11.2 |  | Claude |
| 23 Dec | Throw out games that start badly. *Loses too many endgames* | Failed |  |  | Claude, GPT-6 |

### Speed

A faster program looks deeper in the same time.

| Date | Idea | Result | Elo | Games | AI |
| --- | --- | --- | --- | --- | --- |
| 24 Oct | Three speedups, 21% faster in all, same play | Worked | +28.4 ± 10.2 | 1,618 | Claude |
| 25 Oct | Count network updates wasted on illegal moves. *23% were wasted. Led to a speedup later* | Unclear |  |  | GPT-6 |
| 2 Nov | Three speedups: smaller tables and faster picking of the next move | Worked | +36.7 ± 10.8 | 1,074 | Claude |
| 2 Nov | Don't update the network for moves that turn out to be illegal | Worked | +4.8 ± 3.4 | 10,542 | Claude |
| 24 Nov | Build the program with a profile of itself. *No clear gain then. Worked a month later with another compiler* | Failed |  |  | Claude |
| 6 Dec | Remember the network's answers. *Slower* | Failed |  |  | Claude |
| 6 Dec | Update the attack part step by step. *Slower* | Failed |  |  | Claude |
| 15 Dec | Rebuild the first layer in small tiles | Worked | +4.5 ± 4.3 | 6,220 | Claude, GPT-6 |
| 17 Dec | Faster attack part, same play | Worked | +17.6 ± 9.7 | 1,188 | Claude |
| 17 Dec | Fetch tables from memory earlier | Worked | +8.1 ± 6.0 | 3,412 | Claude |
| 17 Dec | A faster path for older processors. *Helps old processors only* | Worked | +101.3 ± 22.4 | 282 | Claude |
| 21 Dec | Faster updates for attacks between pieces | Worked |  |  | Claude |
| 21 Dec | Three more tries at that | Failed |  |  | Claude |
| 21 Dec | Faster training steps on the graphics card | Worked |  |  | Claude |
| 22 Dec | Keep the attack sums inside the board sums | Failed |  |  | Claude, GPT-6 |
| 23 Dec | Faster attacks on the graphics card. *For self-play only* | Worked |  |  | Claude, GPT-6 |
| 23 Dec | Network 47 on the graphics card. *For self-play only* | Worked |  |  | Claude, GPT-6 |
| 23 Dec | Train networks with attacks 1.6 times as fast | Worked |  |  | Claude |
| 23 Dec | Two more speedups. *No faster* | Failed |  |  | Claude, GPT-6 |
| 23 Dec | One shared list of attacks for both sides. *4.3% faster* | Worked |  |  | Claude, GPT-6 |
| 23 Dec | Build with a profile and the clang compiler. *9.6% faster* | Worked |  |  | Claude, GPT-6 |
| 23 Dec | Smaller numbers in the first layer | Worked | +7.2 ± 5.5 | 3,726 | Claude |
| 24 Dec | Two speedups with the same play. *About 5.7% faster* | Worked |  |  | Claude, GPT-6 |
| 25 Dec | Update the attack part only when it is needed. *2.8% faster* | Worked |  |  | Claude |

### Repairs

These fix mistakes. They only have to show that they do no harm.

| Date | Idea | Result | Elo | Games | AI |
| --- | --- | --- | --- | --- | --- |
| 5 Dec | Loading another network left old numbers in memory | Worked |  |  | GPT-6 |
| 14 Dec | The search read a history table at the wrong place. *Went in later, in a package* | Unclear | −1.0 ± 3.3 | 11,002 | Claude |
| 20 Dec | The engine took a position seen once before for a draw | Worked | +3.7 ± 4.0 | 7,220 | Claude |
| 21 Dec | The same repair again, on the newer version | Worked | +4.7 ± 4.3 | 5,794 | Claude |
| 23 Dec | Mate on the last move before the 50-move draw counts as mate | Worked |  |  | Claude, GPT-6 |
| 24 Dec | A wrong en passant note could hide a draw by repetition | Worked |  |  | Claude, GPT-6 |
| 24 Dec | See a draw on the very last move of a line | Worked | +3.6 ± 4.0 | 7,358 | Claude, GPT-6 |
| 25 Dec | Eight small repairs with the same play | Worked |  |  | Claude |

### Tests of the tests

Checks of our own methods, and matches of many changes at once.

| Date | Idea | Result | Elo | Games | AI |
| --- | --- | --- | --- | --- | --- |
| 6 Dec | Everything new since network 28, tested as a whole | Measured | +51.3 ± 17.3 | 396 | Claude, GPT-6, Gemini |
| 7 Dec | Do games on a graphics card agree with real games? *Yes for big effects, not for small ones* | Measured |  |  | Claude |
| 14 Dec | Test ten ideas at once by switching them on and off at random. *Good for ranking, not for proof* | Measured |  | 7,098 | Claude, Gemini |
| 17 Dec | All waiting changes together against the main version | Measured | +22.5 ± 11.5 | 960 | Claude |
| 17 Dec | Second round of testing many ideas at once. *Even switches that do nothing read +2 to +3* | Measured |  | 8,138 | Claude, Gemini |
| 17 Dec | All waiting changes together, once more | Measured | +45.7 ± 17.2 | 482 | Claude |
| 17 Dec | The same in longer games | Measured | +28.3 ± 12.9 | 726 | Claude |
| 23 Dec | Everything new in the version with network 47, as a whole | Measured | +24.0 ± 12.2 | 912 | Claude |
| 23 Dec | Can we rank networks without games? *Roughly, for networks of the same kind* | Measured |  |  | Claude, GPT-6 |
| 23 Dec | Do we miss warnings before we start to lose? *No special fault found* | Measured |  |  | Claude, GPT-6 |
| 23 Dec | Is a fault hidden in our search? *None seen against seven other engines* | Measured |  |  | Claude |
| 23 Dec | Last reading of the tests with many ideas at once. *For ranking only* | Measured |  |  | Claude, Gemini |
| 26 Dec | Does the gain of one week hold in longer games? *It does* | Measured | +44.5 ± 8.4 | 1,500 | Claude |

## The big AI swarms

A swarm is a large group of AI agents that each get one small question. Most of them only read, count and argue. They
don't play matches. We ran swarms with Claude and with GPT-6 (Astra).

### Astra's swarms, 25 and 26 December

**The first one had 100 agents.** They reviewed the search, the training, the graphics card code and our match results.
What came out of it:

- A rare draw by repetition that the search missed. The first repair turned out not to be enough. In the games they
  checked it changed too little to be worth a match.
- The program under-reported how many positions it had looked at, by about 20% in a test of 14 positions. That matters
  when you compare it fairly with other programs.
- A warning about the lesson files for network 51, before it was trained.
- A second look at our recent matches. The results held. One of them, package G, would have fallen just short if games
  that ran over their time were left out.

**The second one had 1,000 agents.** Each got its own question, and 212 of them had to judge moves without knowing where
they came from. They recommended:

| Advice | Agents |
| --- | --- |
| Test it | 125 |
| Wait, not enough evidence | 636 |
| Drop it | 239 |

Astra then ran more than 80 follow-up checks, almost all on stored games and fixed positions. The main ones:

| Question | Answer |
| --- | --- |
| Do we fall behind other programs when both think longer? | Yes, against Halogen 16. We scored 57.4% at 25,000 positions a move, 53.6% at 100,000 and 48.2% at 400,000 |
| Is it our first move after the opening? | No. Both programs improved about equally there |
| Is it the size of the memory table? | No. 12 moves got better, 12 worse, 2 the same |
| Can the program tell which of its moves are mistakes? | A little. No rule beat the clock we already have |
| Is more time enough to fix a mistake? | Often not. With twice the search, only 7 of 31 mistakes were fixed |
| Can AI agents pick the better move by looking at it? | Not well enough to use |
| Should we clear what the program learned earlier in the game? | No |
| Should practice games go on after the winner is clear? | No. Only 4 of 1,024 early wins turned into draws, and it costs 23% more work |
| Are two networks better than one at guessing results? | Yes, a little, on most of the games we checked. We could not squeeze it into one network |
| Can we win a queen against a knight? | Not always. In very quick games it failed 98 times out of 512 |
| Can move finding be faster? | One small change skips 16 million useless steps and finds the same moves. Not timed yet |
| Can checks like these be cheaper? | Yes, about 20% cheaper for one kind of check |
| How do we do against Stockfish 19? | 107.5 points out of 400 games. It was not an even match, because each side had a fixed amount of work. We did worst with Black in openings that were already bad for us |

**So far no idea from the 1,000 has made the program stronger in a match.** What we got is a list of things that don't
work, and a better picture of where we lose games.

### Claude's swarms, 23 to 26 December

| Date | Agents | What they did | What came of it |
| --- | --- | --- | --- |
| 23 Dec | Several | Wrote and checked a list of 1,000 ideas | 402 known, 345 variations on known ideas, 253 that might be new. 918 of them had never been tested by us |
| 23 Dec | Two runs of up to 100 | Read about 40 other chess programs and our own records | Both were stopped early because they used too much. Five agents finished the work and chose rules for the next big test |
| 23 Dec | 25 | Looked for faults and speedups | A list of faults, among them practice positions with a wrong score scale |
| 23 to 24 Dec | 100 | Wrote and checked patches | Parts of package A (+9.1 ± 6.6) and a speedup of about 5.7% |
| 24 Dec | 40 | Read other programs and research papers | 31 claims checked, 12 held up. No big step |
| 24 Dec | 100 | Looked for a design of our own | 28 ideas, 25 dropped at once. None clearly good |
| 24 Dec | 100 | Turned five subjects into code and test plans | Better measuring tools, a new kind of network that later missed its mark, and training code |
| 24 to 25 Dec | 100 | Measured 16 ideas from the list of 1,000 | 11 ended there. Four changes to the search went on to a last count or a match, and all four failed. A repair for rounding is in use |
| 24 to 25 Dec | 60 | Looked for faults by running tests | Eight small faults repaired. None cost strength in normal games |
| 25 to 26 Dec | 20 | Asked why our network is weaker than PlentyChess's | It is weaker in general, not in one kind of position |

One of the best ideas from the evening swarm of 24 December was then tested by hand and worked. It is a better curve
from score to winning chance, and it gave us network 50 (+6.5 ± 5.1).

### Older idea lists

In October, GPT-6 and Grok wrote longer research lists, among them
[ten ideas](research/ten-ideas-2026-10-28/REPORT.md), [a hundred ideas](research/hundred-ideas-2026-10-29/REPORT.md) and
[a plan for four days](research/novel-elo-2026-10-28/REPORT.md). Claude wrote
[one about new ideas](research/novel-elo-ideas-2026-10-24/report.md). Many of the tests above started there.

## Being tested now

This is work from 28 and 29 December. **None of it is in the program yet**, and it is not in the main log yet either.
Some of it will fail.

**Still running or waiting**

| Idea | So far |
| --- | --- |
| A new set of search settings, found on the graphics cards | Passed its match, +24.3 ± 11.9 in 830 games |
| Network 62, taught with smoother lessons: the result counts most near the end of a game | Better in fixed-size searches, +13.3 (between +8.1 and +18.5). Its match on the clock is not finished |
| Better rounding when a network is saved | Less error on paper. No match of its own |
| A faster program with the same play | About 14% faster |
| All of these together | The match is running |
| Thirty small search rules, about a third of them our own designs | Being tried on the graphics cards. No answer yet |

**Tried in those two days and dropped**

| Idea | Why it was dropped |
| --- | --- |
| A bigger package of 37 search rules, tested twice more | +10.7 against an older version, then −4.9 ± 6.9 against the current one |
| Teach a network only from the average of four of our own networks | Looked good in quick searches, nothing left in deeper ones |
| Train two half networks and put them side by side | Each half was much too weak |
| Five times as many practice games with a fifth of the thinking | Hardly better for the same computer time |
| Put unused older games back in | Gain too small |
| More rounds of the first training stage | No better |
| Average several trainings of the same network | Just missed its mark |
| One more round of training on our own timed games | Lost 26 Elo in fixed-size searches |
| Teach from how games end that start inside a search | Lost 11 Elo in fixed-size searches |
| Mix in the values of earlier positions of the same line | Worse where it matters most |
| Different networks for different kinds of positions | A real gain, but only about 4 Elo |
| A second network that is only asked for close decisions | Better judgement, but too slow |
| A second network as a coach that is asked now and then | A real gain, but too small for its price |
| A small quick network for the clear cases | Lost 37 Elo in fixed-size searches |
| Let the network's doubt decide how much we skip | Made almost no difference |
| Guess beforehand that a line will end at once | Hardly better than a simpler rule that had brought nothing |
| Pass on what the search just learned to the next position | Made almost no difference |
| Breed one network out of two | Worse than its better parent |

## Which ideas were really ours

Before we call an idea new, we search for it in other programs, forums and papers. A search can miss things, so "new"
here only means that we didn't find it anywhere.

**New chess ideas, all failed**

1. A helper output that guesses the move played, used only in training.
2. Marking positions whose score jumps around, and looking deeper there. This one came from GPT-6.
3. Letting the game result teach the first layer only half as much.
4. Correcting the network by its own inner signals.

Two smaller changes to known ideas also had no clear match elsewhere. One correction table for both sides, and looking
again at moves that only just failed. Both failed on paper.

**New ways of working**

- Tuning the search with thousands of games at once on a graphics card. We found nobody who had done this before. The
  first set of numbers gave **+40 ± 12**.
- Comparing many quick practice games with fewer careful ones for the same computer time. Many quick ones won clearly.

**Partly ours**

- The helper output that guesses the score a few moves later. The idea comes from KataGo, a Go program. We did not find
  it used this way for a chess network like ours. It gave **+53 ± 16**, and +35 ± 12 on other data.
- The small extra layer in network 52. Extra layers are common. Building it on 16 part sums is our own
  design, but we did not search for earlier examples.
- Fitting a separate score curve for each number of pieces. Stockfish's trainer uses one curve for all positions.
- Two small search rules inside the package of 38. We don't know what they add on their own.

## What we took from others

We use ideas from other programs, and we try to say so in the code and the log. The rule is to take ideas and write our
own code. For this page we did not compare our code with theirs line by line.

| Source | What we learned from it |
| --- | --- |
| Stockfish | Many search rules, the shape of the history rewards, smaller numbers in the first layer, the form of the score curve |
| Stash | Clock rules, trying losing captures last, and a public list of what each step gained |
| Obsidian, Berserk, Alexandria, PlentyChess, Stormphrax | The size of the null-move cut, the rule about checks, ProbCut, learning which captures work |
| Caissa, Alexandria | Learning during the game where the network is wrong |
| Ethereal | Spending less time when one move takes most of the search |
| KataGo and Lc0 | Helper outputs in training |
| PeSTO, by Ronald Friederich | The number tables we used before we had a network. They are still there as a fallback |
| Marcel van Kervinck | A fast way to see a coming repetition |
| H. G. Muller | Testing many ideas at once by switching them on and off |
| fishtest, the Stockfish test site | The way we test and tune |
| Viridithas, Reckless, Integral, Sirius, Hobbes, Halogen, igel | Smaller details, named in the log or the code |

We also use fastchess to run the matches, and the UHO opening book by Stefan Pohl. Other programs are our opponents when we measure our
rating: Stash, Stockfish 10, Viridithas, Koivisto, Stormphrax and Halogen.

**Practice data.** The networks learn from ChessSI's own games and its own scores. We don't use other programs'
networks, scores or data sets. There was one experiment: 42,000 games of ChessSI against Stash, keeping only ChessSI's
side and its own scores. The log has no result for it, and no network on our list says it used those games.

## Mistakes we made

- **Games were called off too early.** From 23 October to 25 November the program printed its score in the wrong unit.
  The match tool read it and gave up games that were far from lost. Results from that time are real, but their sizes
  can't be compared with later ones.
- **We read our own test limits wrong.** In the same weeks we thought a test asked for 5 Elo. It asked for about 2.6.
- **We mixed two units** in one search rule. It lost 47 Elo. With the units fixed the rule was harmless and useless.
- **A history table was read in the wrong place.** Fixing it made no difference we could measure.
- **A position seen once before counted as a draw.** The program could walk into a bad position because it expected a
  repetition.
- **Rare draws and mates were missed**, for example mate on the last move before the 50-move draw, or a draw hidden by a
  wrong en passant note.
- **About 918,000 practice positions were counted twice**, because the check for duplicates gave different answers on
  different runs. Later a table that was too small threw away about 93 million good positions.
- **Our first check of how well a network had learned was too kind.** It used positions from games the network had
  already seen.
- **Three results went into the log on the wrong scale.** They were marked and converted on 8 December.
- **Our rating looked more exact than it was.** Until 25 December the error bars were too small. And ratings from quick
  games were too high: the same version rated 79 points lower in longer games.
- **With almost no time left and no extra time per move, the program forgot its clock** and lost on time.
- **A full disk and memory problems ended some matches.** In one case 427 games were lost.
- **We trusted small trials too much.** Packages that promised a lot on the graphics cards gave much less in real games,
  and some lost.

## What our numbers can't tell you

- **A few "worked" results are luck.** By our own calculation, a useless change passed our older tests 3 or 4 times in
  100. Since 23 December some matches have a limit of 8,000 games, and there it is about 10 in 100.
- **Some ideas got more than one try.** Late move pruning lost 140 Elo the first time and gained 52 the second time,
  because other parts had changed. Learning which captures work was tried several times before a form of it got in.
  Every try is in the lists.
- **More than 20 tests were stopped early**, often because the computer was needed for something else.
- **Elo against our own older version is not the same as rating.** Between 26 November and 25 December we gained about
  282 Elo against ourselves and 160 rating points.
- **The rating is ours.** As far as we know, nobody else has measured it yet.
- **Packages hide their parts.** When 38 rules pass together, we don't know which ones helped.

## Not tried yet

- Split a practice game in the middle, play both halves out, and use the average result.
- Now and then search a line that a rule wants to skip, to count how often the rule is wrong.
- Give most practice moves a very quick search and a few a careful one.
- The helper output that guesses a spread of scores, with a much smaller weight.
- An opening book picked by our own program's judgement, so that each test game tells us more.
- Endgame tables. Many programs can use them. ChessSI can't yet.
- Most of the list of 1,000 ideas.

The [queue](IDEAS.md#queue) and the [list of new ideas](IDEAS.md#novel-ideas) have the details.

## Where the records are

- [The full log](IDEAS.md), with dates, commits, exact settings and the full name of each AI model. It is written for
  developers. The dates, Elo numbers and game counts on this page were copied from it by a script. The descriptions were
  written by hand.
- [Every network](../nets/README.md) and how it was trained.
- [Every rating](RATINGS.md) we measured.
- [The rules the AIs work by](../AGENTS.md).
- [Older research reports](research/).

Astra's swarm notes and Claude's swarm notes are working files and are not in this repository. This page sums them up.

*Written by Claude on 29 December 2026.*
