# Gap analysis: pruning, reductions, extensions and the structure they need

Written 2026-12-09 by Claude Fable 5.2; match result and cross-references completed 2026-12-14. ChessSI at `cc5b7ba` against Stockfish (`feb944e2`), PlentyChess
(`6e2cfc7`), Obsidian (`720614a`), Stormphrax (`788fcf7`), Reckless (`8d7d1dd`), Berserk (`4dc442f`),
Alexandria (`bae8079`) and Viridithas (`976673b`). The first four were read line by line in the main search;
Reckless and Berserk in the pruning and reduction code; Alexandria and Viridithas through their commit
histories and a few constants.

How to read it:

- **Measured** = a file:line, a commit hash with the SPRT its author recorded, or a command run here
  (section 9). **Estimate** = my judgment; always marked.
- ChessSI line numbers are those of `chesssi_search.md` ("the map"). Peer line numbers are for the heads above.
- SPRT figures are quoted as the engines recorded them: Elo, 95% interval, time control. "STC" is 8+0.08 or
  10+0.1, "LTC" 40+0.4 or 60+0.6. Those engines were 3500 to 3800 CCRL when the commits were made unless
  noted; figures from engines far weaker than ChessSI are marked.
- "Self-play" gains are at 10+0.1 against the previous ChessSI. "CCRL-style" gains are what I expect on the
  gauntlet; I take 0.5 to 0.7 of the self-play figure (the history map measured a carry-over of 0.46 overall).

## 0. Main conclusions

1. **ChessSI extends every check by a full ply at node entry (`search.cpp:513-515`). None of the eight
   engines does.** Obsidian removed exactly this line for +7.33 ± 4.79 (`f1c97ab`, 10+0.1, 9,718 games);
   Berserk kept it only in front of quiescence for +2.84 ± 2.28 (`89a5766`); Alexandria, Stockfish,
   PlentyChess, Stormphrax, Reckless, Integral and Halogen all removed theirs. Measured here: keeping the
   extension only where the search would otherwise enter quiescence in check cuts `bench 13` from 1,971,785
   to 1,322,613 nodes (−33%) at the same nominal depth, and in a fixed-node match at 40,000 nodes a move
   the variant scored **+12.6 ± 8.3 Elo** over 2,400 games (section 9). That is a hint, not an SPRT.
2. **ChessSI's margins are not far out of line; its depth limits, return values and missing node types are.**
   Converted to raw units, `RfpMargin 77` sits inside the peers' range at depths 1 to 5, and `DextMargin 30`
   is *more* conservative than every peer (9 to 18 raw, or always-double in Stockfish and Reckless). Double
   extensions outnumbering single ones two to one is normal for this family. What differs: reverse futility
   stops at depth 5 (peers 11 to 19) and returns the raw eval (peers return a blend with beta; the average
   ChessSI cutoff returns 687 raw above beta, measured); singular extensions start at depth 8 (peers 5 or 6);
   the negative extension is −1 (peers −2 or −3); null move reduces by depth/4 (peers depth/3 or more).
3. **Three structural additions carry no gain themselves but unlock about half of the list**: a `cutNode`
   parameter, a ttPv bit in the TT's padding byte, and reductions in 1/1024 ply. All three can be merged
   with an identical bench and therefore cost no test games. The later terms (cut-node LMR, ttPv LMR,
   TT-move-capture, cut-node negative extension, TT-cutoff condition, hindsight reductions,
   correction-sized adjustments) are each worth 1 to 6 Elo in the peers' own tests, too small for ChessSI
   to resolve one by one at `[0, 10]`.
4. **So the long tail should be bought with one tune, not twenty tests.** Add each term as a PARAM at a
   neutral value, tune them together (GPU fixed-node SPSA at 300,000 nodes is calibrated; the first SPSA
   gained +40.4), then validate the tuned vector with one CPU SPRT. The 2026-10-31 six-change LMR rework
   failed (−13.9 ± 7.4) with whole-ply constants copied on top of a base table that already reduced far more
   than the peers', under the faulty resign rule; that is not evidence against the terms.
5. **Expected total from this area: +25 to +50 CCRL-style** (estimate; the items overlap). That is a quarter
   of the distance to the top of the list, bought almost entirely with one-line and ten-line changes. It
   does not replace the network work.

## 1. Units

Each engine's internal units per 100 normalized centipawns, and the factor that converts its margins to
ChessSI raw units (337 raw = 100 cp, `types.h:50`):

| Engine | Units per 100 cp | Source | Multiply its eval margins by |
| --- | --- | --- | --- |
| ChessSI | 337 | `src/types.h:50` | 1 |
| Stockfish | 304 (material 58) | `src/uci.cpp:541`, sum of `as[]` | 1.11 |
| PlentyChess | 224 | `src/evaluation.cpp:67` | 1.50 |
| Obsidian | 240 | `src/uci.cpp:289-291` | 1.40 |
| Stormphrax | 396 | `src/wdl.cpp:30` | 0.85 |
| Reckless | 367 (material 58) | `src/types/score.rs:67` | 0.92 |
| Alexandria | 250 | `src/io.cpp:188` | 1.35 |
| Berserk | 158 | `src/eval.h:28-30` | 2.13 |
| Viridithas | 101 | `src/uci/fmt.rs:123` | 3.34 |

SEE thresholds are not converted: every engine's SEE pawn is near 100 (ChessSI 100, Stormphrax 97, Reckless
109; Stockfish 208, halved below). ChessSI's own two scales differ by about 3.4 (a knight is 320 in SEE and
about 1,100 in raw eval, map section 4.5), so **any formula that mixes them must divide raw units by 3.4**.

## 2. Side by side

All eval margins below are already converted to ChessSI raw units. d = depth, ld = depth after the late
move reduction, Δ = eval − beta.

### 2.1 Structure

| Item | ChessSI | Stockfish | PlentyChess | Obsidian | Stormphrax | Reckless |
| --- | --- | --- | --- | --- | --- | --- |
| Search stack struct | no, parallel arrays (map 1.1) | yes | yes | yes | yes | yes |
| `cutNode` parameter | no (`search.cpp:511`) | `search.cpp:770` | `search.cpp:605` | `search.cpp:663` | `search.cpp:611` | `search.rs:301` |
| ttPv flag (TT + stack) | no (`tt.h:10-17`) | `:870` | `:664`, `:674` | `:719` | `:707` | yes |
| Reductions in fractions of a ply | no, whole plies | 1/1024 | 1/100 | whole plies | 1/1024 | 1/1024 |
| Improving | yes; true when unknown | `:911` | 2 or 4 plies back | same | same | a value, not a flag |
| Opponent worsening | no | `:912` | in hindsight rule | no | in hindsight rule | in hindsight rule |
| Mate distance pruning | no | `:839` | `:638` | `:702` | `:628` | `:351` |

### 2.2 Before the move loop

| Rule | ChessSI (map 1.7, 1.10) | Stockfish | PlentyChess | Obsidian | Stormphrax | Reckless |
| --- | --- | --- | --- | --- | --- | --- |
| Check extension at node entry | **+1 for every check** (`:513`) | none (removed `96837bc4`) | none (removed `5c4371c`) | none (removed `f1c97ab`) | none (removed `423fff1`) | none (removed `87abfeb`) |
| TT cutoff | `ttDepth >= d`, non-PV | `ttDepth > d − (score <= beta)`, `cutNode == (score >= beta)` or d > 4, rule50 < 96 (`:922-962`) | `ttDepth >= d − 0.44 + 1.22·(score >= beta)` (`:679`) | `ttDepth >= d + (score >= beta)`, `cutNode == (score >= beta)`, rule50 < 90 (`:746-749`) | only at cut nodes or score <= alpha (`:684`, commit `b0f749d`) | not read |
| Reverse futility: depth | d <= 5 | d < 19, not ttPv, no quiet TT move (`:1050`) | d <= 15, also in check (`:793`) | d <= 11 (`:865`) | d <= 12 (`:851`) | all depths, not ttPv (`:548`) |
| Reverse futility: margin at d = 1 / 3 / 5 / 8 | 77 / 231 / 385 / none | 54 / 190 / 361 / 684 (less 20·d without a TT hit) | 81 / 255 / 513 / 1064 | 122 / 366 / 610 / 976 | 78 / 270 / 510 / 961 | 11 / 117 / 289 / 668 |
| Reverse futility: improving | one ply of margin | 2.7 plies of margin | 1.1 plies, only if the opponent has no good capture | one ply | −64 | −0.11 × the eval change |
| Reverse futility: correction term | none | + abs(corr) / 187260 | none | none | + corr · 62 / 262144 | + 0.65 · abs(corr) |
| Reverse futility: returns | **eval** | (702·beta + 322·eval) / 1024 (`:1061`) | (eval + beta) / 2 (`:805`) | (eval + beta) / 2 (`:868`) | 0.31·eval + 0.69·beta | 0.31·eval + 0.69·beta |
| Razoring | none | all-nodes, eval < alpha − 376·d, return qsearch (`:1045`) | d <= 5, eval + 383·d < alpha (`:809`) | eval < alpha − 494·d (`:856`) | d <= 4, eval + 295·d <= alpha, no quiet TT move (`:858`) | eval < alpha − 218 − 234·d² (`:537`) |
| Null move: where | non-PV, d >= 3, eval >= beta | cut nodes; staticEval >= beta + 408 − 15.5·d − 51·improving (`:1065`) | non-PV, d >= 3.8, staticEval + 10.5·d − 255 >= beta (`:816`) | cut nodes; staticEval + 31·d − 292 >= beta (`:872-876`) | non-PV, d >= 4, staticEval >= beta + max(181 − 8.5·d − 35·improving, 0) | cut nodes; margin 309 − 8·d |
| Null move: searched at depth − X, X = | 4 + d/4 + min(Δ/200, 3) | 7 + d/3 + min(Δ/289, ply/2) | 3.5 + d/2.43 + min(Δ/317, 4) | 4 + d/3 + min(Δ/206, 4) + (TT move is a capture) | 6 + d/5 | 4.3 + 0.26·d + 0.9·improving + min(Δ/…, 4.3) |
| Null move: X at d = 8 / 16, Δ = 0 | 6 / 8 | 9 / 12 | 6.8 / 10.1 | 6 / 9 | 7 / 9 | 6.4 / 8.5 |
| Null move: verification | none | d >= 16 (`:1085-1106`) | d >= 15 (`:852`) | none | d > 14 (`:905`) | d >= 16 |
| IIR | d >= 4, no TT move, every node type, also in check | PV or cut, d >= 6, no TT move (`:1119`) | d >= 2.9, no TT hit or shallow entry; PV nodes once more (`:779`, `:915`) | PV or cut, d >= 2 (PV) or 4 (cut) (`:894`) | PV or cut, d >= 3, no TT move or entry 3 plies shallower (`:771`) | folded into LMR (`d1f3374`) |
| ProbCut | none | beta + 269 − 73·improving, d >= 3 (`:1125-1163`) | beta + 321, d > 6.1 (`:860`) | beta + 267, d >= 5 (`:898`) | beta + 261, d >= 7, not ttPv (`:922`) | beta + 234 − 78·improving, cut nodes (`:635`) |
| Small ProbCut on a TT lower bound | none | `ttDepth >= d − 4`, score >= beta + 448: return beta + 448 (`:1169-1172`) | none | none | none | none |
| Hindsight reduction | none | prior r >= 3 and opponent not worsening: +1; prior r >= 2 and eval sum > 184: −1 (`:915-918`) | prior r >= 2.2 and eval sum <= 0: +1.5 (`:783`) | none | +1 / −1, margin 172 (`:828-837`) | +1 / −1, margin 52 (`:505-516`) |

### 2.3 In the move loop

| Rule | ChessSI (map 1.7 to 1.9) | Stockfish | PlentyChess | Obsidian | Stormphrax | Reckless |
| --- | --- | --- | --- | --- | --- | --- |
| Late move pruning | d <= 7, quiets searched >= (6 + d²) / (1 or 2) | all moves >= (3 + d²) / (2 − improving), no depth cap (`:1233`) | 3.9 + 0.77·d² improving, 3.0 + 0.16·d² + 0.45·d not (`:957`) | (3 + d²) / (2 − improving) (`:1012`) | table, + history | 2.75 + 1.32·d² + improvement + history |
| Futility, quiets | d <= 6, staticEval + 127·d <= alpha, this move only | ld < 12, 169 + 124·ld (`:1278`) | ld < 12, 417 + 111·ld, + continuation history (`:971`) | ld <= 10, 223 + 215·ld (`:1020`) | ld <= 8, 233 + 58·d + history (`:1046`) | d < 14, 73·d − 117 + history + correction |
| Futility, captures | none | ld < 8, 260 + 264·ld + piece + capture history (`:1246`) | 575 + piece + 518·ld (`:995`) | none | none | bad captures: 77·d + 22 |
| History pruning | none | continuation history < −4346·d (`:1270`) | ld < 4.7, history < −6796·d (`:1004`) | history < −7471·d (`:1006`) | ld <= 5, −2242·d − 1315 (`:1040`) | d < 5, −948·d (`:836`) |
| SEE pruning, quiets | d <= 6, −60·d | −12·ld² in pawn-100 units (`:1293`) | −74·ld (`:1009`) | −21·ld² (`:1002`) | −20·ld² | −12·d² + 56·d − history |
| SEE pruning, captures | d <= 6, −30·d² | −83·d − capture history (`:1257`) | −22·d² | −96·d | −111·d − history / 65 (`:1057`) | −7·d² − 36·d − history |
| Singular: minimum depth | **8** | 6 + ttPv (`:1310`) | 6.2 (`:1020`) | 5 (`:1031`) | 6 + ttPv (`:1084`) | 5 + ttPv (`:519`) |
| Singular: beta | ttScore − 1.0·d | − 1.03·d, 2.1·d on former PV (`:1315`) | − 1.5·d, 3·d on former PV (`:1027`) | − 1.4·d (`:1038`) | − 0.95·d, 1.85·d on former PV | − 0.92·d, doubled on former PV |
| Double extension margin (non-PV) | 30, at most 10 per line | below zero for quiet TT moves: always | 9 | 18 | 11 | below zero for quiet TT moves: always |
| Triple extension | none | yes (`:1327`) | 62, fractional | 170, quiets (`:1047`) | 84 | 16 |
| Limits on extensions | 10 doubles per line, and `ply < 2 × rootDepth` | margins grow past `ply > rootDepth` (`:1326`) | `ply < 2 × rootDepth` (`:1017`) | `ply < 2 × rootDepth` (`:1030`) | none found | none found (Berserk and Viridithas count doubles per line, limit 12 in Viridithas `search.rs:1343`) |
| Negative extension, ttScore >= beta | −1 (also at PV nodes) | −3 (`:1366`) | −3 (`:1069`) | −3, −2 at PV (`:1055`) | −3 (`:1118`) | −3 (`:750`) |
| Negative extension at cut nodes | none | −3 | −2 (`:1072`) | −2 (`:1057`) | −2 (`:1120`) | −3 |
| Multi-cut | singularBeta >= beta: return singularBeta | value >= beta: return value (`:1342`) | as ChessSI, stores in TT (`:1061`) | as ChessSI | value >= beta, blended with beta | value >= beta, blended |
| LMR applies to | quiets, d >= 3, from move 5, not in check, **moves giving check exempt** | every move from move 2, d >= 2 | from move 3, d >= 3.2 | from move 2, d >= 2 (`:1069`) | from move 2 | from move 2, d >= 2 |
| LMR base, d = 10, move 12 | 3.36 | table | 3.1 quiet + 1.28 offset | 2.81 | 3.2 + 1.04 non-PV | 0.26·log2 terms + 2.4 quiet |
| LMR: cut node | none | +4.2 (+1.0 without TT move) (`:1394`) | +2.57 (`:1113`) | +2, +1 on former PV (`:1088`) | +1.9 (`:1173`) | +1.8 (+2.2 without TT move) (`:895`) |
| LMR: former PV (ttPv) | none | −2.2 net and more (+0.9 at `:1226`, −3.1 at `:1383`) | −1.7, +0.5 if TT score <= alpha (`:1119`) | −1 | −1.1 | −0.3 to −1.6 |
| LMR: TT move is a capture | none | +1.03 (`:1398`) | +0.8 | +1 | +1.05 | none |
| LMR: move gives check | exempt | none | −1.08 | −1 (`:1077`) | −0.83 (`:1172`) | −0.93 (`:899`) |
| LMR: TT depth >= depth | none | −0.8 on former PV | none | −1 | none | −0.67 on former PV |
| LMR: correction size | none | − abs(corr) / 25622 (`:1391`) | − abs(corr) / 142482 | − complexity / 168 raw | − complexity · 480 | − 3.3 · abs(corr) |
| LMR: captures | never reduced | by capture history and victim (`:1409`) | own table, capture history | by capture history | own table | own offset, history |
| Re-search: deeper / shallower | none (tested, +2.78 ± 3.87) | > best + 64 / < best + 9 (`:1453`) | > best + 60 + 3·d / < best + 1.5·d (`:1152`) | > best + 60 + 2.8·d / < best + 15 (`:1096`) | > best + 37 + 3.4·d | yes |
| Continuation history after the re-search | none | +1305 (`:1462`) | bonus (`:1162`) | bonus or malus (`:1104`) | both | yes |

### 2.4 Root

| Item | ChessSI (map 1.2) | PlentyChess | Obsidian | Stormphrax | Reckless |
| --- | --- | --- | --- | --- | --- |
| Initial window | 22 | 21, then 15 + mean²/… (`:1467`) | 8 + mean²/… (`:1379`) | 6 + score term (`:470`) | 15 to 21 + mean²/… (`search.rs:98`) |
| Growth per failure | × 2 | × 1.74 (`:1506`) | × 1.33 (`:1424`) | × 2.06 (`:526`) | × 1.2 low, × 1.47 high |
| Fail low | alpha = score − delta, beta kept | beta = (alpha + beta) / 2 (`:1487`) | beta = (alpha + beta) / 2 | beta = (alpha + beta) / 2 (`:518`) | beta pulled down |
| Fail high | same depth again | depth − 1 per failure, up to 3 | depth − failures (`:1414`) | depth − 1 per failure, up to 3 (`:522`) | depth reduction |

Stockfish does the same three things (`search.cpp:396-446`): depth minus the number of fail highs, beta set
to alpha on a fail low, growth × 1.38.

## 3. What ChessSI does that strong engines do not

| # | ChessSI behaviour | Peers | Verdict |
| --- | --- | --- | --- |
| 1 | `if (inCheck) ++depth` at node entry, before the depth test (`:513-515`). 6.2% of main-search nodes in `bench 13` are in check (measured, section 9), and each gets a ply | none of eight; four recorded a gain or a neutral simplification on removal | **Probably a mistake of size.** Gap 1 |
| 2 | The singular verification search re-enters `search()` at the same ply, so at a node in check it is extended a second time (`:652` then `:514`) | not applicable | Side effect of 1; goes away with it |
| 3 | A singular TT move that gives check gets +1 or +2 and the child's +1 on top (map 1.9) | not applicable | Side effect of 1 |
| 4 | Reverse futility returns `eval` itself. Measured: the mean return is 687 raw (204 cp) above beta | every peer returns a blend | Gap 2 |
| 5 | Moves that give check are exempt from LMR entirely (`:684`) | all reduce them, by about one ply less | Part of gap 5 |
| 6 | LMR starts at move 5 and never touches captures | move 2 or 3, captures included | Part of gaps 5 and 11; leave `LmrMoves` to the tune |
| 7 | Negative extension applies at PV nodes too (`:662`) | Obsidian exempts PV nodes (`−3 + IsPV`), Berserk too (`−2 + isPV`) | Part of gap 4 |
| 8 | IIR at all-nodes and in check | PV and cut nodes only in Stockfish, Obsidian, Stormphrax; Alexandria gained +1.51 ± 1.23 LTC for skipping it in check (`16095a8`) | Small; goes into the tune |
| 9 | No fifty-move guard on TT cutoffs, no mate distance pruning | all have both | Correctness; gaps 12 and 16 |
| 10 | `has_legal_move()` on every reverse-futility cutoff (`:577`) | none | Harmless: 0.4% of time (profile map line 101). Keep |
| 11 | After an aspiration fail high the same depth is searched again, and after a fail low beta stays where it was | all five read reduce the depth after a fail high and pull beta down after a fail low | Gap 9 |

## 4. Constants checked against the peers

| Constant | ChessSI | Peers, in raw units | Out of line? |
| --- | --- | --- | --- |
| `RfpMargin` 77 per ply | 77 / 231 / 385 at d 1 / 3 / 5 | 11-122 / 117-366 / 289-610 | No. Inside the range at every depth it covers |
| `RfpDepth` 5 | 5 | 11, 12, 15, 19, unlimited | **Yes, low.** Needs a margin that grows faster than linearly above 5 |
| `NmpDepthDiv` 4 | d/4 | d/3 (Stockfish, Obsidian, Alexandria), d/2.43 (PlentyChess), d/5 with base 6 (Stormphrax) | **Yes.** One to four plies less reduction than the peers at depth 16 |
| `NmpEvalDiv` 200, `NmpEvalMax` 3 | 200, 3 | 206-317, 4 | No |
| Null move at d >= 3 with eval >= beta only | | every peer adds a static-eval condition | **Yes**, see gap 3 for what it would remove |
| `FutMargin` 127 per ply, no base | 127·d | 58-73 per ply of depth plus a base of −117 to 233, or 111-215 per reduced ply plus 169-417 | Different shape; value in range |
| `FutDepth` 6, `LmpDepth` 7, `SeeDepth` 6 | | 8 to 14 on reduced depth; no cap for LMP and SEE | Low, but they use reduced depth |
| `LmpBase` 6 | (6 + d²), quiets only | (3 + d²), all moves | **Yes, loose**: ChessSI prunes about 3 quiets later, more at nodes with many captures |
| `SeeQuiet` 60, `SeeCapture` 30 | −60·d, −30·d² | PlentyChess −74·ld, −22·d²; others −12 to −21·ld² and −83 to −111·d | No. Same shape as PlentyChess |
| `SingDepth` 8 | 8 | 5, 5, 6, 6, 6 | **Yes, high** |
| `SingMargin` 16/16 | 1.0·d | 0.92 to 1.5·d | No |
| `DextMargin` 30 | 30 | 9, 11, 18; none in Stockfish and Reckless | Conservative, not aggressive. Leave to the tune |
| Negative extension −1 | −1 | −2, −3 | **Yes, weak** |
| `LmrBase` 0.82, `LmrDiv` 2.25 | 3.36 at d 10, move 12 | 2.8 to 4.4 before node-type terms | Base in range; the node-type terms are missing. Re-search rate 0.6-0.8% (map 3) says there is room (estimate) |
| LMR history divisor 8192 | one ply per 8,192 of ±49,152 | Obsidian 9,621; Stormphrax about 9,400; PlentyChess 28,812 on a larger sum | No, but in whole plies it is nearly inert (map 4.2) |
| `AspDelta` 22 | 22 | 6 to 21 | High end. Growth × 2 is matched only by Stormphrax (× 2.06); the others use × 1.2 to × 1.74 |
| `IirDepth` 4 | 4 | 2 to 6 | No |

## 5. Structure first: what unlocks what

| Structural addition | Size | Own gain | Test cost | Unlocks (gap numbers) |
| --- | --- | --- | --- | --- |
| S1. `cutNode` parameter in `search()`. Children: first move of a PV node false; null-window searches true; the full-depth re-search `!cutNode`; null move and ProbCut `!cutNode`; singular search unchanged | about 15 lines | 0 | none: bench identical | LMR cut-node term, cut-node negative extension, TT-cutoff condition, IIR and null-move gating, ProbCut gating (5, 4c, 12, 7) |
| S2. ttPv bit: one bit of the TT entry's padding byte (`tt.h:17`); `ttPv = pvNode or the entry's bit`; a singular search keeps its parent's value | about 12 lines | 0 | none: bench identical | LMR ttPv term, singular margin and depth on former PV nodes, reverse-futility and ProbCut exemptions (5, 4, 2, 7) |
| S3. Reductions in 1/1024 ply, with the present terms at exactly 1024 per ply and the history term keeping its truncation | about 20 lines | 0 | none: bench identical | every fractional term, and SPSA gets a gradient for them (5, 14) |
| S4. Search stack struct with per-ply static eval, move, piece, excluded move, reduction applied to reach the node, cutoff count | about 80 lines, mechanical | 0 | none: bench identical | hindsight reductions, cutoff-count LMR term, eval-difference history update, parent move-count terms (13, 5) |
| S5. Quiescence that does not stand pat in check and searches evasions (known defect) | about 40 lines | unknown; Alexandria +3.07 ± 2.37 (`191f9f5`) | one test | dropping the horizon check extension as well, quiescence TT, quiet checks |
| S6. Capture history (other notes) | about 60 lines | Alexandria +8.71 ± 4.67 (`b83a0eb`); ChessSI two inconclusive tries | one test | capture LMR, history in SEE margins, capture futility, ProbCut ordering (11, 7) |
| S7. Static eval in the TT entry (other notes; fits in 16 bytes if bound, ttPv and generation share a byte) | about 30 lines | Alexandria +3.92 ± 3.16 | one test | quiescence TT, razoring and ProbCut without re-evaluating |

Order: gaps 1 to 4 need nothing and go first. S1 to S4 can be written and merged while those tests run,
each checked by `bench` and `bench 13` being unchanged. Then gap 5 (one tune, one test). Gaps 6 to 10 are
independent of the structure and can interleave. Gaps 11 and 17 wait for capture history and persistent
history.

## 6. The gaps, ranked by expected Elo per unit of test compute

Each entry: (1) peers, (2) ChessSI today, (3) measured evidence, (4) expected gain, (5) size and
dependencies, (6) first experiment, (7) main risk.

### Gap 1. Check extension only in front of quiescence

1. Peers: no check extension anywhere in the main search of Stockfish, PlentyChess, Obsidian, Stormphrax,
   Reckless, Alexandria, Berserk, Viridithas (grep of each `search` file; removal commits below). Checking
   moves get about one ply less reduction in LMR instead (Obsidian `search.cpp:1077`, Stormphrax `:1172`,
   Reckless `search.rs:899`, PlentyChess `:1110`).
2. ChessSI: `if (inCheck) ++depth;` before the depth test (`search.cpp:513-515`).
3. Evidence:
   - Obsidian `f1c97ab` (2023-12-03): deleted `if (position.checkers) depth++;` at node entry, the same
     line. **+7.33 ± 4.79**, 10+0.1, `[0, 3]`, 9,718 games.
   - Berserk `89a5766`: extension kept only when `depth <= 0` and in check. +2.84 ± 2.28, 8+0.08, 41,784
     games (its previous extension was already limited to depth < 7).
   - Alexandria `5024957`: removed. +4.03 ± 4.60, 8+0.08, `[−3, 1]`, 10,596 games.
   - Stockfish `96837bc4`: removed the last form (checking moves at depth > 10). Passed simplification at
     STC (52,288 games) and LTC (44,958 games).
   - Reckless `bf3bfb0` added a narrow form (+2.33 ± 1.89) and `87abfeb` removed it a month later
     (−0.26 ± 1.49, 58,032 games). PlentyChess `5c4371c`, Stormphrax `423fff1`, Integral `d3189f19`,
     Halogen `8fd5973` removed theirs (no figures in the commit messages).
   - Here (section 9): `bench 13` 1,971,785 → 1,322,613 nodes; fixed-node match at 40,000 nodes a move,
     2,400 games: **+12.6 ± 8.3** for the variant.
4. Expected: self-play +4 to +14, **CCRL-style +2 to +9** (estimate). The Obsidian figure is for the same
   line in an engine then near 3400, and the match here agrees in sign and size but at about depth 11 only. ChessSI's quiescence cannot handle checks, which makes some of the
   extension's work real here; that is the reason for the wide range.
5. Size: one line. No dependencies.
6. First experiment: replace the two lines by `if (inCheck && depth <= 0) depth = 1;`. Bench becomes 37297
   (depth 7). SPRT `[0, 10]` at 10+0.1; if it ends positive but undecided, the 60+0.6 retest rule applies
   (extensions are depth-dependent).
7. Risk: tactical lines with checks get shallower; the gain depends on LMR reducing checking moves less,
   which ChessSI already does (they are exempt). If quiescence later learns evasions (S5), retest dropping
   the horizon rule too.

### Gap 2. Reverse futility returns a blend with beta; then extend its depth

1. Peers: (eval + beta) / 2 in PlentyChess (`search.cpp:805`), Obsidian (`:868`), Berserk
   (`search.c:651`); weighted toward beta in Stockfish (`:1061`), Stormphrax, Reckless. Depth limits 11 to
   19 with margins that grow quadratically (Stormphrax 72·d + 6·d², PlentyChess 27 + 44·d + 11·d²).
2. ChessSI: returns `eval`, depth <= 5, margin 77·(d − improving) (`search.cpp:571-578`). Measured: 53% of
   main-search nodes end here, and the mean returned value is 687 raw above beta (section 9).
3. Evidence: Berserk `cd20de8` `return eval` → `(eval + beta) / 2`: **+5.76 ± 3.43** at 10+0.1,
   **+3.90 ± 3.19** at 60+0.6. Obsidian `d6fab5f`, same line: +2.84 ± 3.66 at 8+0.08. Alexandria `7fb86aa`:
   +4.92 ± 2.91 STC, +1.17 ± 0.92 LTC. Depth: Obsidian `3360b64` (9 → 11, futility 8 → 10): +1.23 ± 1.69.
   Stockfish 16.1 rates the whole rule at about 40 Elo.
4. Expected: blend, self-play +1 to +5; depth extension +0 to +3. **CCRL-style +1 to +5** together
   (estimate).
5. Size: one line, then about five. No dependencies.
6. First experiment: `return has_legal_move() ? (eval + beta) / 2 : 0;`. Second, separate: `RfpDepth` 8
   with margin `77 * (depth - improving) + 6 * depth * depth` (510 at depth 5, 1,000 at depth 8; peers 668
   to 1,064 at depth 8). Both constants then join the tune.
7. Risk: the blended value feeds correction history and singular comparisons; a small shift in bench and in
   tuned constants. Low.

### Gap 3. Null move: reduce by depth/3, then a static-eval gate

1. Peers: Obsidian `R = 4 + d/3 + min(Δ/147, 4) + ttMoveNoisy`, searched at `depth − R`
   (`search.cpp:880-886`), gated by `staticEval + 22·d − 208 >= beta` (`:876`); Stockfish `7 + d/3 + …`
   (`:1073`) with a gate (`:1066`); Stormphrax and Reckless gate on static eval above beta by a margin that
   shrinks with depth.
2. ChessSI: `R = 3 + d/4 + min(Δ/200, 3)` searched at `depth − 1 − R` (`search.cpp:588-591`); the only
   condition is `eval >= beta` where `eval` may be a TT score.
3. Evidence: Obsidian `d89526f` `NmpDepthDiv` 4 → 3 (ChessSI's exact situation): **+3.02 ± 2.19**, 8+0.08.
   Alexandria `b63aa3a` base 3 → 4 in `R = … + d/3`: +3.09 ± 2.18 STC, **+7.55 ± 3.62 LTC**. Gate: Obsidian
   `e9ced10` +2.46 ± 2.13; Alexandria `50d550b` +2.37 ± 1.79 STC, +1.63 ± 1.31 LTC.
   Measured here (`bench 13`, section 9): 112,664 null-move tries. By `staticEval − beta`: below 0, 11,004
   tries, 6.0% succeed; 0 to 200, 53,368 tries, 25.5% succeed; 200 or more, 48,292 tries, 73.0% succeed.
   Null-move subtrees are 15.7% of all nodes; the failing low-margin tries are cheap (1.4 nodes each at
   depth 3 to 5, because they drop straight into quiescence).
4. Expected: divisor, self-play +2 to +6 (it grows with depth: more at CCRL time controls); gate +0 to +3.
   **CCRL-style +2 to +6** (estimate).
5. Size: one constant; one condition. No dependencies. `cutNode` (S1) allows the Stockfish and Obsidian
   restriction to cut nodes later.
6. First experiment: `NmpDepthDiv` 4 → 3. Second: add `&& staticEval >= beta - 40 * depth + 250` (Obsidian
   and Alexandria's gate in raw units). Candidates for the 60+0.6 retest.
7. Risk: zugzwang misses grow with R and ChessSI has no verification search; the peers that measured
   verification found nothing (section 8).

### Gap 4. Singular extensions: stronger negative extension, lower start depth, cut-node case

1. Peers: negative extension −3 (−2 at PV) when the TT score is at or above beta (Obsidian
   `search.cpp:1055`, PlentyChess `:1069`, Stormphrax `:1118`, Stockfish `:1366`); −2 at cut nodes otherwise
   (Obsidian `:1057`, PlentyChess `:1072`, Stormphrax `:1120`); minimum depth 5 or 6 (table 2.3).
2. ChessSI: −1 at every node type, no cut-node case, `SingDepth` 8 (`search.cpp:648-663`).
3. Evidence: Obsidian `fa3d2df` first negative extension (`−1 + PvNode`): +18.42 ± 9.67 (8+0.08, engine
   near 3300, ChessSI already has this step); `86723b4` −2 → −3: **+1.62 ± 1.21** (10+0.1, 81,954 games).
   Berserk `7e37e31` "almost always negative extension when SE fails": **+3.96 ± 2.83 STC, +4.64 ± 3.11
   LTC**. Cut-node case: Obsidian `889a759` +3.15 ± 2.88, `6d1a44e` (−1 → −2) +1.41 ± 2.05; Alexandria
   `4b9945a` +3.59 ± 2.66; Berserk `f7fd15a` +1.68 ± 1.66 STC, +1.60 ± 1.73 LTC. Depth: Obsidian `99137c9`
   6 → 5: +0.70 ± 1.26. Stockfish 16.1 comments: about 7 Elo for the TT-score case, about 1 for the
   cut-node case.
4. Expected: self-play +2 to +7 for the three together; **CCRL-style +1 to +5** (estimate).
5. Size: three lines. (a) and (b) need nothing; (c) needs S1.
6. First experiments, one at a time: (a) `extension = pvNode ? -1 : -2` when `ttScore >= beta`; (b)
   `SingDepth` 8 → 6; (c) after S1, `else if (cutNode) extension = -2`.
7. Risk: (b) triples the number of singular searches (0.36% of nodes today, map section 3); if it costs
   more than it finds, 7 is the fallback.

### Gap 5. Node-type terms in LMR and friends, bought with one tune

1. Peers: table 2.3. Cut node +1.8 to +2.6 plies (Stockfish +4.2); former PV −1 to −1.7; TT move is a
   capture +0.8 to +1.05; move gives check −0.8 to −1.1; TT depth −1; plus the TT-cutoff condition and IIR
   by node type in table 2.2.
2. ChessSI: PV −1, not improving +1, history / 8192 in whole plies, checks exempt (`search.cpp:684-695`).
3. Evidence, each term alone: cut node: Alexandria `04beb5b` +5.54 ± 3.54; Berserk `45d7df1` +7.18 ± 4.59
   STC and +3.06 ± 2.49 LTC, `a3b7f84` +5.75 ± 3.62 STC and +3.03 ± 2.32 LTC; Obsidian `98f7004`
   +11.63 ± 11.05; Reckless `ce57f1b` (cut node without TT move) +2.24 ± 1.73. ttPv: Alexandria `25ad50e`
   +1.96 ± 1.56 (91,776 games); Reckless `3a9da28` +2.09 ± 1.63; Stockfish 16.1 comment about 7 Elo. TT
   move capture: Obsidian `275d50a` +6.63 ± 5.29; Berserk `66d8b9a` +1.69 ± 1.62 STC, +1.11 ± 1.39 LTC.
   TT-cutoff condition: Alexandria `aa6cab1` +2.30 ± 1.75 STC, +1.81 ± 1.44 LTC; Obsidian `56b56fd`
   +1.04 ± 1.19. A joint tune: Berserk `64dba9f` "LTC SPSA tune of search constants, separate noisy LMR
   terms" +4.24 ± 2.42 at 60+0.6; ChessSI's own first SPSA +40.4 ± 11.7.
   ChessSI's two earlier tries: six changes at once −13.9 ± 7.4 (2026-10-31) and +1 ply at cut nodes
   −0.65 ± 3.27 (2026-11-24), both under the old setup, both on the old base table (divisor 1.72 against
   2.25 now).
4. Expected: self-play +8 to +20 for the tuned set; **CCRL-style +5 to +14** (estimate; the largest item
   in this file after gap 1).
5. Size: S1, S2, S3 (about 50 lines, bench identical), then one PARAM per term. Depends on the fix of the
   LMR continuation-history read (known defect) so the history term means something.
6. First experiment: add PARAMs `LmrCut`, `LmrTtPv`, `LmrTtCapture`, `LmrCheck` (replacing the exemption),
   `LmrTtDepth`, `NegExtCut`, with start values 2048, −1024, 1024, −1024, −1024 (in 1/1024 ply) and −2;
   include `LmrBase`, `LmrDiv`, `LmrMoves`, the history divisor and the deeper/shallower margins. Tune with
   the GPU fixed-node SPSA at 300,000 nodes, then one CPU SPRT of the tuned vector against `main`,
   `[0, 10]` at 10+0.1, with the 60+0.6 retest available. If the owner prefers one idea per test, the
   order is cut node (+2 plies, with −1 on former PV as in Obsidian), then ttPv, then checks.
7. Risk: the CUDA search must carry the same terms before the GPU can tune them; a CPU SPSA at 5+0.05
   needs about 24,000 games. A tune of many parameters can overfit the tuning condition: validate at
   10+0.1 and on the gauntlet.

### Gap 6. Razoring

1. Peers: table 2.2 (PlentyChess `search.cpp:809`, Obsidian `:856`, Stormphrax `:858`, Stockfish `:1045`,
   Reckless `search.rs:537`).
2. ChessSI: absent (map checklist row 1).
3. Evidence: Berserk `3a55e56` **+6.02 ± 4.18 STC, +7.17 ± 4.62 LTC**; Alexandria `1144217` +2.93 ± 2.29;
   Obsidian `a70bf70` +16.97 ± 13.61 (1,900 games, weak evidence); Reckless refinements `2b0812d`
   +3.64 ± 2.28 STC, +2.49 ± 1.83 LTC (no razoring with a quiet TT move). Stockfish 16.1 comment: about 1.
4. Expected: self-play +1 to +5; **CCRL-style +0 to +3** (estimate).
5. Size: five lines. No dependencies.
6. First experiment: `if (!pvNode && !inCheck && !excludedMove && depth <= 3 && eval + 380 * depth <= alpha
   && !(ttMove && is_quiet(ttMove))) { int v = qsearch(alpha, alpha + 1, ply); if (v <= alpha) return v; }`
   (380 is the peers' median: 295, 376, 383, 494).
7. Risk: ChessSI's quiescence is weaker than the peers' (no evasions, no TT), so start at depth <= 3.

### Gap 7. ProbCut, in the peers' form

1. Peers: Obsidian `search.cpp:896-927`, PlentyChess `:860-913`, Stormphrax `:922`, Stockfish
   `:1125-1163`, Reckless `search.rs:635`. Common form: non-PV, not in check, depth >= 5 to 7,
   `probcutBeta = beta + 234 to 321` raw, skipped when the TT says the score is below it, captures whose SEE
   reaches a threshold derived from `probcutBeta − staticEval`, a quiescence search first, then depth − 4,
   and the result stored in the TT as a lower bound.
2. ChessSI: absent. The 2026-11-03 test used beta + 200 raw (59 cp, below every peer), "SEE-safe" captures
   (threshold 0), no TT store, the old setup: −0.88 ± 2.93 over 15,000 games.
3. Evidence: Alexandria `9c45128` +6.26 ± 4.42; Berserk `db15c77` (reintroduced) −0.15 ± 4.40 STC,
   **+4.34 ± 3.00 LTC**, and `d4f70b7` (removal) had lost 4.87 ± 3.97 at STC; TT store: Obsidian `42392f5`
   +2.02 ± 2.36, Berserk `4dc442f` +3.00 ± 1.81 STC, +1.45 ± 1.16 LTC. Stockfish 16.1 comment: about 10.
4. Expected: self-play +2 to +6; **CCRL-style +1 to +5** (estimate; better at longer time controls).
5. Size: about 30 lines. Better with S1 (child is `!cutNode`), S7 and capture history, but none is required.
6. First experiment: non-PV, not in check, no excluded move, depth >= 5, `probcutBeta = beta + 280`, skip
   if `ttDepth >= depth - 3 && ttScore < probcutBeta`; captures and queen promotions with
   `see_ge(m, (probcutBeta - staticEval) * 3 / 10)` (raw to SEE units, map 4.5); `qsearch(-probcutBeta,
   -probcutBeta + 1)`, then `search(…, depth - 4)`; on success store a lower bound at depth − 3 and return.
7. Risk: the SEE threshold scale; this is where the first test probably lost its value.

### Gap 8. Continuation history after the LMR re-search; deeper and shallower

1. Peers: Stockfish `search.cpp:1453-1462`, Obsidian `:1096-1104`, PlentyChess `:1152-1162`, Stormphrax
   `:1191`.
2. ChessSI: neither. Deeper/shallower was tested on 2026-12-06/07 with margins 45 + 2·depth and depth:
   +2.78 ± 3.87 over 8,000 games, inconclusive.
3. Evidence: history update: Alexandria `8894e74` **+5.49 ± 3.54**; Berserk `4d94973` +1.40 ± 1.40 STC,
   +2.65 ± 2.36 LTC; Obsidian `52b7a82` +1.84 ± 1.90. Deeper: Alexandria `800e22d` **+8.68 ± 5.41 at
   40+0.4**; shallower: Alexandria `4cc00ba` +4.98 ± 3.92; Reckless `e8ee037` +1.08 ± 0.79 STC,
   +2.95 ± 2.06 LTC. Stockfish 16.1 comments: about 1, 2 and 1.
4. Expected: self-play +2 to +6 together; **CCRL-style +1 to +4** (estimate).
5. Size: about 10 lines; a continuation-only history update function.
6. First experiment: after the full-depth re-search, update the two continuation entries of the move with
   `+bonus(depth)` if `score >= beta`, `−bonus(depth)` if `score <= alpha` (Obsidian's form). The
   deeper/shallower branch qualifies for the 60+0.6 retest as it stands; cheaper is to put its two margins
   into the gap 5 tune (start: deeper above best + 60 + 3·depth, shallower below best + 12).
7. Risk: low.

### Gap 9. Aspiration windows

1. Peers: table 2.4 (Obsidian `search.cpp:1379-1424`, Stormphrax `:470-522`, PlentyChess `:1462-1506`,
   Reckless `search.rs:98-155`).
2. ChessSI: delta 22, doubling, same depth after a fail high, beta untouched on a fail low
   (`search.cpp:758-777`).
3. Evidence: Reckless `4192617` (smaller window when stable) +4.58 ± 2.78 STC, +2.08 ± 1.59 LTC; `8429ec9`
   +2.72 ± 2.58 STC; Obsidian `ede371a` +1.36 ± 1.94, `b617839` +1.24 ± 0.99; Berserk `5be570c`
   +1.82 ± 1.20; Alexandria `fcb779a` +1.71 ± 1.32.
4. Expected: self-play +1 to +4; **CCRL-style +1 to +3** (estimate).
5. Size: about 12 lines. No dependencies.
6. First experiment (one mechanism, Obsidian's loop): delta 12 + score² / 26,000 (raw); on a fail low
   `beta = (alpha + beta) / 2`, `alpha = score − delta`; on a fail high `beta = score + delta` and the next
   attempt at depth − 1 (down to depth − 3); `delta += delta / 2`.
7. Risk: a reduced-depth fail high can be accepted as the iteration's result only when it lands inside the
   window; copy Obsidian's handling exactly.

### Gap 10. Futility family on the reduced depth, with a base margin

1. Peers: futility on `lmrDepth` with base plus slope (Stockfish `:1278`, PlentyChess `:971`, Obsidian
   `:1020`); skip all remaining quiets, not one move; LMP counts every move with base 3.
2. ChessSI: `staticEval + 127·depth <= alpha`, depth <= 6, per move; LMP on quiets searched with base 6.
3. Evidence: Obsidian `cbffcd8` +2.97 ± 1.98 STC, +5.07 ± 4.40 at 30+0.3; `5dfee01` +1.72 ± 1.55 LTC;
   Alexandria `5a9f460` (depth cap) +2.91 ± 2.07 STC, +1.62 ± 1.31 LTC; Berserk `587fee4` (history in the
   margin) +4.34 ± 3.30. ChessSI's own reduced-depth test: +0.86 ± 2.94 (15,000 games, old setup, slope
   unchanged and no base).
4. Expected: self-play +1 to +5; **CCRL-style +0 to +4** (estimate).
5. Size: about 10 lines; uses the LMR table before the move is made.
6. First experiment: `lmrDepth = max(depth − r, 0)` with r from the table and the improving term;
   prune quiets when `lmrDepth <= 8 && staticEval + 230 + 110 * lmrDepth <= alpha`; `FutBase` and
   `FutMargin` into the tune. `LmpBase` 6 → 3 as a separate one-constant test.
7. Risk: interacts with gap 5 (the reduction feeds it); tune them together.

### Gap 11. LMR for captures and history in the SEE margins (after capture history)

1. Peers: Stockfish `:1409`, Obsidian `:1069-1071`, PlentyChess `:1126-1136`, Stormphrax `:1057`.
2. ChessSI: captures are never reduced; SEE margins ignore history. Reducing SEE-losing captures by SEE
   sign failed (−32.9 ± 11.3, 2026-11-03).
3. Evidence: Berserk `19c3c31` captures in LMR **+4.53 ± 3.09 STC, +2.79 ± 2.17 LTC**; Alexandria
   `f2a6205` +1.71 ± 1.38 STC, +3.97 ± 2.51 LTC, `9a63eeb` +2.80 ± 2.22; Reckless `d660304` (history in the
   quiescence SEE margin) +4.53 ± 2.72 STC, +3.61 ± 2.32 LTC.
4. Expected: self-play +2 to +6; **CCRL-style +1 to +4** (estimate).
5. Size: about 15 lines. Needs capture history (S6).
6. First experiment: a second table for captures, `−0.15 + ln(d)·ln(m) / 2.75` (peers −0.23 to −0.10 and
   2.5 to 3.0), minus capture history / 6,000, from move 2.
7. Risk: none beyond the dependency.

### Gap 12. TT cutoff conditions

1. Peers: one extra ply for fail-high cutoffs (Stockfish `:923`, Obsidian `:746`, PlentyChess `:679`);
   expected node type must match (Stockfish `:927`, Obsidian `:747`, Stormphrax `:684`); fifty-move
   guard (Stockfish `:943`, Obsidian `:749`).
2. ChessSI: `ttDepth >= depth`, non-PV (`search.cpp:540-545`).
3. Evidence: Alexandria `aa6cab1` +2.30 ± 1.75 STC, +1.81 ± 1.44 LTC; Obsidian `56b56fd` +1.04 ± 1.19.
4. Expected: self-play +1 to +3; **CCRL-style +0 to +2** (estimate).
5. Size: three conditions. The node-type one needs S1.
6. First experiment: `ttDepth >= depth + (ttScore >= beta)` and `pos.rule50() < 90`; after S1 add
   `cutNode == (ttScore >= beta)`.
7. Risk: fewer cutoffs at very short time controls.

### Gap 13. Hindsight reductions (after S4)

1. Peers: Stockfish `:915-918`, Stormphrax `:828-837`, PlentyChess `:783-791`, Reckless `search.rs:505-516`.
2. ChessSI: absent.
3. Evidence: Alexandria `915558d` +1.93 ± 1.54 STC, +1.36 ± 1.10 LTC; `bae8079` (the extension half)
   +1.42 ± 1.14 STC, +2.79 ± 1.96 LTC; Reckless `8671a99` +1.82 ± 1.47 STC, +3.22 ± 2.18 LTC.
4. Expected: self-play +1 to +4; **CCRL-style +1 to +3** (estimate).
5. Size: six lines after S4.
6. First experiment: not in check, no excluded move: `if (prior reduction >= 3 && staticEval +
   parentStaticEval <= 0) ++depth; if (prior reduction >= 2 && depth >= 2 && staticEval + parentStaticEval
   >= 180) --depth;` (peers 52, 172, 184).
7. Risk: low.

### Gap 14. Correction size in LMR and margins (after S3)

1. Peers: Stockfish `:1058`, `:1391`, `:1324`; Obsidian `:1076`; PlentyChess `:1108`; Stormphrax RFP and
   extension margins; Reckless in RFP, futility, LMR.
2. ChessSI: the correction is computed (up to 192 raw) and used only to shift the eval (map 1.6).
3. Evidence: Reckless `3edc87b` in LMR **+9.17 ± 5.31** (8+0.08, engine then weaker), `ad2a326` in RFP
   +2.56 ± 2.05, `6f3ca28` in futility +1.81 ± 1.46 STC, +3.77 ± 2.40 LTC; Alexandria `7de97e7` +2.14 ± 1.67
   STC, +2.63 ± 1.92 LTC; Obsidian `e144325` +2.51 ± 1.94.
4. Expected: self-play +2 to +6; **CCRL-style +1 to +4** (estimate).
5. Size: keep the correction beside the eval; one term in LMR. Needs S3 to have any effect, since the
   correction rarely reaches a whole ply's worth.
6. First experiment: `r -= 1024 * abs(correction) / 168` in 1/1024 ply (Obsidian's one ply per 120 units,
   converted), then the same quantity added to the reverse-futility margin at weight 1/2.
7. Risk: low.

### Gap 15. Fail-firm returns elsewhere

1. Peers: quiescence stand pat and cutoffs return a blend with beta (Obsidian qsearch, both returns;
   Stormphrax `standPatFailFirmT`); main-search fail highs (PlentyChess `search.cpp:1264`); multi-cut
   (Stormphrax, Reckless).
2. ChessSI: fail-soft everywhere.
3. Evidence: Reckless `614b666` stand pat +1.17 ± 0.90 STC, +1.71 ± 1.37 LTC; `0d9ac30` multi-cut
   **+4.29 ± 2.62 STC, +4.54 ± 3.23 LTC**; `c23dfb3` ProbCut +2.37 ± 1.76 STC, +3.35 ± 2.23 LTC.
4. Expected: self-play +1 to +4; **CCRL-style +0 to +3** (estimate).
5. Size: one line each. After gap 2 (same mechanism; do the largest first).
6. First experiment: quiescence `if (standPat >= beta) return (standPat + beta) / 2;` and the same blend on
   a beta cutoff there.
7. Risk: low.

### Gap 16. Mate distance pruning and small correctness guards

1. Peers: Stockfish `:839`, Obsidian `:702`, PlentyChess `:638`, Stormphrax `:628`, Reckless `:351`.
2. ChessSI: absent (checklist row 79).
3. Evidence: no engine records an Elo for it; it shortens mate searches.
4. Expected: **0 to +1**.
5. Size: three lines.
6. First experiment: non-root `alpha = max(alpha, -VALUE_MATE + ply); beta = min(beta, VALUE_MATE - ply -
   1); if (alpha >= beta) return alpha;` as a `[−5, 0]` test.
7. Risk: none.

### Gap 17. History pruning (retry after history persists)

1. Peers: table 2.3.
2. ChessSI: tested 2026-11-01 at depth <= 4 with −3000·depth: +0.2 ± 3.8, stopped at 9,378 games.
3. Evidence: Alexandria `fac0b7f` +3.23 ± 2.22 STC, +2.87 ± 2.04 LTC; Berserk `c8f04b7` +2.54 ± 3.17 STC,
   +2.47 ± 2.37 LTC; Obsidian `536db9e` +1.23 ± 1.42.
4. Expected: self-play +0 to +3; **CCRL-style 0 to +2**.
5. Size: two lines. Sensible only once butterfly history survives between moves (it restarts at zero on
   every `go`, map 4.4, so thresholds on it mean little in the first iterations).
6. First experiment: `lmrDepth <= 4 && history < -2500 * depth` on the three-table sum, skip the remaining
   quiets.
7. Risk: low value; last in line.

### Gap 18. Small ProbCut on a TT lower bound

1. Peers: Stockfish only (`search.cpp:1169-1172`).
2. ChessSI: absent.
3. Evidence: Stockfish 16.1 comment, about 4 Elo for the in-check form.
4. Expected: **0 to +2**.
5. Size: three lines.
6. First experiment: non-PV, `ttBound == LOWER && ttDepth >= depth - 4 && ttScore >= beta + 450`, both
   below mate: `return beta + 450`.
7. Risk: one engine's evidence only.

### Gap 19. Fifty-move damping of the eval

1. Peers: Obsidian `eval = eval * (200 - halfMoveClock) / 200` (`search.cpp:376`); PlentyChess
   `correctStaticEval(board->rule50_ply, …)` (`search.cpp:491`, and the same call in the main search);
   Stockfish in `evaluate.cpp`; Obsidian and
   PlentyChess also fold the clock into the TT key (Obsidian `:710`), which removes the need for the
   cutoff guard of gap 12.
2. ChessSI: no use of the clock except the reverse-futility guard (map 1.12, 1.13).
3. Evidence: Alexandria `cc48ec4` +2.61 ± 2.09 (8+0.08); Berserk `5c206a6` +1.98 ± 1.58 STC, +1.45 ± 1.05
   LTC; Obsidian `4e23d86` +4.50 ± 11.03 (weak).
4. Expected: self-play +1 to +3; **CCRL-style 0 to +2** (estimate; it mostly converts shuffled draws).
5. Size: one line in `corrected_eval`, applied after the correction and kept out of the correction update.
6. First experiment: `eval = eval * (200 - pos.rule50()) / 200`.
7. Risk: none; small.

## 7. The "tested near zero" techniques: which deserve a retry, and in what form

| Technique | First result | Why it may have failed | Retry? | Form |
| --- | --- | --- | --- | --- |
| LMR at cut nodes | −0.65 ± 3.27 (11-24) | old setup; base table then reduced far more (divisor 1.72); +1 ply, no ttPv offset | **Yes** | Gap 5: +2 plies, −1 on former PV, tuned with the base |
| LMR rework, six changes | −13.9 ± 7.4 (10-31) | whole-ply constants, six at once, checks suddenly reduced on the old base | **Yes, as a tune** | Gap 5 |
| ProbCut | −0.88 ± 2.93 (11-03) | margin 200 raw (peers 234 to 321), SEE threshold 0, no TT store, old setup | **Yes** | Gap 7 |
| Deeper/shallower re-search | +2.78 ± 3.87 (12-07) | corrected setup; simply underpowered | **Yes** | 60+0.6 retest, or margins in the gap 5 tune, with the history update of gap 8 |
| Futility on reduced depth | +0.86 ± 2.94 (11-04) | slope kept at 127 with no base, old setup | **Yes** | Gap 10 |
| History pruning | +0.2 ± 3.8 (11-01) | history restarts every move; stopped early; old setup | Later | Gap 17, after persistent history |
| LMR history | +0.4 ± 2.3, +0.46 ± 3.01 | whole-ply division makes it inert (map 4.2); now also reads the wrong entries | Fix, do not retest alone | S3 plus the known bug fix, then the tune |
| Quiescence TT | +0.7 ± 3.2 (10-29) | one-entry table, no static eval in the entry | Yes (other notes) | after S7 |
| Capture history | −2.2 ± 4.8, −0.48 ± 5.99 | a bug in the first, 3,598 games in the second | Yes (other notes) | prerequisite of gap 11 |
| Persistent butterfly history | three tries | bonus near zero in the long run; short runs | Yes (other notes) | prerequisite of gap 17 |
| Continuation correction history, node-based time management | | | other notes | |

## 8. Considered and not recommended now

- **Null-move verification search.** Berserk `accb7d6`: −0.68 ± 1.34 STC, −0.24 ± 2.57 LTC; Alexandria
  `8c25fb5`: −0.40 ± 2.29. It triggers from depth 15 or 16, rare at blitz.
- **Any limited check extension.** Reckless added one (+2.33 ± 1.89) and removed it (−0.26 ± 1.49);
  Stockfish removed its depth > 10 form at both time controls.
- **A smaller `DextMargin` or more double extensions.** ChessSI already doubles in two of three singular
  hits; the peers' margins are smaller but their gains for it are old and small (Berserk `af5ff5c`
  +0.74 ± 1.28 STC, +3.98 ± 2.79 LTC). Leave to the tune.
- **Triple extensions now.** Obsidian `14bfa92` +0.90 ± 2.20; Alexandria `315acb1` +1.92 ± 1.56; Berserk
  `0e42746` +6.73 ± 3.90 STC but +1.43 ± 1.58 LTC. Under 2 Elo at long time controls.
- **IIR variants as tests of their own.** Reckless `db0acdf` (cut nodes only) 0.04 ± 1.16 and 0.01 ± 1.17;
  `d1f3374` (folded into LMR) −0.32 ± 0.78. Node-type gating goes into the tune for free.
- **Reverse futility in check** (PlentyChess has it). Reckless `7369dde` removed it: −0.20 ± 0.94 STC,
  +0.62 ± 1.53 LTC.
- **Opponent-worsening terms** in reverse futility: Berserk `899c0be` +1.65 ± 1.24 STC, +1.11 ± 0.90 LTC.
  Real but about 1 Elo.
- **Removing `has_legal_move()` from reverse futility.** 0.4% of time; not worth a test.
- **Low-depth singular extensions without a search** (Stormphrax `search.cpp:1123`, Reckless): no recorded
  figure found in the commit messages.

## 9. Measurements made here

All on a 4-core cloud Xeon, builds with `make ARCH=alderlake`, scratch copies of `cc5b7ba`, default network.

| What | Command | Result |
| --- | --- | --- |
| Baseline signature | `bench`, `bench 13` on `chesssi-main-alderlake` | 41,553 and 1,971,785 nodes |
| Check extension only at the horizon (`if (inCheck && depth <= 0) depth = 1;`) | same on the variant | 37,297 and **1,322,613** nodes (−10%, **−33%**); speed unchanged (1.26M against 1.34M nodes/s in one run each) |
| Share of main-search nodes in check | counter build, `bench 13` (node count unchanged at 1,971,785) | 82,358 of 1,331,560 (6.2%) |
| Reverse-futility returns | same | 708,606 cutoffs (53% of main-search nodes); mean `eval − beta` 687 raw; 2.0% used a TT score as eval |
| Null move by `staticEval − beta` | same | below −200: 4,241 tries, 6.3% succeed; −200 to 0: 6,763, 5.8%; 0 to 200: 53,368, 25.5%; 200 and above: 48,292, 73.0%. Nodes inside null-move subtrees: 309,000 (15.7%) |
| Fixed-node match, variant against baseline | fastchess, 40,000 nodes a move, Hash 16, UHO_Lichess_4852_v1, pairs, 3 concurrent | variant **+12.6 ± 8.3 Elo** (normalized +21.1 ± 13.9), 2,400 games: 636 wins, 549 losses, 1,215 draws; pairs [26, 264, 552, 313, 45] from the baseline's side; likelihood of superiority 99.85%. No time losses or crashes. Run in two parts (1,000 games on 2026-12-09, interrupted by a machine restart, resumed from the saved state on 2026-12-14: +7.0 ± 13.0 at the break) |

The match is a hint, not a test: 40,000 nodes is about depth 11, far below a 10+0.1 game, and fixed nodes
cannot show time effects (the two binaries ran at the same nodes per second in `bench 13`, so none is
expected). Adjudication: resign at 700 cp of UCI output for 4 moves, draw at 8 cp for 8 moves after move
40. Logs: `scratchpad/work/pruning/match_v1.log` and `match_v1_resume.log`. The bench figures were re-run
on 2026-12-14 and came out the same (41,553 / 1,971,785 and 37,297 / 1,322,613).

## 10. Reproduction

- Variant: `git archive cc5b7ba`, replace `if (inCheck) ++depth;` and its condition by
  `if (inCheck && depth <= 0) depth = 1;` in `src/search.cpp`, `make ARCH=alderlake`.
- Counter build: counters at the top of `search()` (in-check nodes), in the reverse-futility return, and
  around the null-move search bucketed by `staticEval − beta` and depth; printed at exit.
- Peer evidence: `git -C <engine> show --no-patch <hash>` prints each SPRT quoted above; the "about N Elo"
  figures for Stockfish are the comments in `git show sf_16.1:src/search.cpp`.
- PlentyChess, Stormphrax and Viridithas record their SPRTs in pull requests, which could not be read from
  this session; for those engines only the code and the fact of each change are cited.
