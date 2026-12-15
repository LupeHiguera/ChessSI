# Training recipe and training data: ChessSI against the engines that train on their own games

Claude Fable 5.2, 2026-12-09, from `main` `cc5b7ba`. A gap list with sizes, not a roadmap.

How to read it:

- **Code** means read from a source file at the cited path and line (ChessSI at `cc5b7ba`; other engines at the
  heads of the prepared clones: Viridithas `976673b`, Stormphrax `788fcf7`, PlentyChess `6e2cfc7`, Reckless
  `8d7d1dd`, Caissa `f5b4b27`, Clover `e647926`, Halogen `fe9b4da`, integral `f8ad0c41`, Berserk `4dc442f`,
  Alexandria `bae8079`, bullet `d8a6bee`, nnue-pytorch `4582ecc`).
- **Recorded** means a result the engine's own repository states (commit, or Viridithas's
  `notes/networkhistory.txt`, cited as `vh:<line>`).
- **Measured here** means run for this note on the 4-core cloud Xeon with a binary built from `cc5b7ba` with
  `ARCH=alderlake` (bench 41553, the baseline's). Counts are exact; they are small samples.
- **Estimate** is mine and is marked.
- Result-share notation: bullet and Viridithas write "WDL 0.4" for 40% game result and 60% search score.
  ChessSI's `--lambda 0.75` is 75% score, so it is **WDL 0.25**. This note uses "result share".
- Units: 337 raw = 100 centipawns. 300 cp = 1,011 raw; 500 cp = 1,685; 1,000 cp = 3,370; 2,500 cp = 8,425.
- Could not be read: pull-request descriptions (the GitHub API is not enabled for other repositories in this
  session). Stormphrax and PlentyChess put no Elo in their commit messages, so their figures here are only those
  ChessSI's own reports already quote.

## 0. The short version

1. **ChessSI's recipe is close to common practice in length, batch, learning rate and clipping.** 99 billion
   position visits, batch 32,768, cosine from 0.0014: bullet's standard example is 80 billion, batch 16,384, cosine
   from 0.001. Training length is not a gap.
2. **Four things differ from every strong self-trained engine and have measured value elsewhere:** labels are
   shallow (5,000 nodes against 20,000 to 40,000), the optimizer has no weight decay, the result share is the
   lowest of any engine read (0.25 against 0.4 to 1.0), and old generations are never purged or rescaled.
3. **The hard node limit wastes about 13%, not 37%** (measured here). The unfinished iteration fills the
   transposition table for the next search, so a soft limit at equal cost gains only 0.22 ply of label depth. It
   is not worth a GPU kernel change.
4. **Always 8 random plies only decides which colour wins** (measured here: White 43%, Black 19%; with 8 or 9
   plies 29% and 31%). The network sees positions from the side to move, so this by itself costs nothing. What
   costs data is that 29% of games start more than a pawn from equal and are 81 to 90% decisive.
5. **The untrained king-threat rows change an in-check evaluation by 12.6 raw units RMS (3.7 cp)** and nothing
   else (measured here). Zero them at export; worth about nothing in Elo.
6. **The second training stage takes about half an hour of the RTX 5080** (estimate: 3.7 billion visits). Any
   change that can be expressed as a different second stage from net41's saved first-stage checkpoint costs half a
   GPU-hour and one SPRT. Deep labels, result share and new generations can all be probed that way; weight decay
   and the auxiliary head cannot.
7. **Volume is no longer the lever.** ChessSI's own curve gives 14 to 21 self-play Elo per doubling at 1 to 3
   billion positions, and the GPUs can make several billion 5,000-node positions a week (estimate). Peers at 3600
   to 3790 hold 15 to 20 billion positions, but at 20,000 to 25,000 nodes each: 15 to 20 times ChessSI's total
   search effort. The plan below spends GPU time on label depth and teacher strength, not on count.

Ranked list (expected gain is under CCRL-style conditions; see section 5 for the reasoning):

| Rank | Change | CCRL-style Elo, low to high | GPU cost of the first experiment | Tests |
| --- | --- | --- | --- | --- |
| 1 | Deep labels (20,000 nodes) as the final training stage | +4 to +12 | 0.5 h for the probe on data that exists; then 2 to 4 GPU-days | 1 + 1 |
| 2 | A fresh generation labelled by net41 and `main`'s search, old generations dropped from the last stage | +3 to +8 | 1 to 3 GPU-days (0.7 h if generations 25 and 26 qualify) | 1 |
| 3 | Decoupled weight decay (AdamW) | +1 to +5 | 3.5 h for a three-network proxy round | 2 |
| 4 | Result share above 0.25, constant or rising | 0 to +4 | 1 h (two second stages) | 2 |
| 5 | Opening hygiene for the next generation: 8 or 9 plies, reject starts beyond 1,685 raw, keep the ply column | 0 to +3 | none extra | none of its own |
| 6 | The auxiliary head against a no-head control at full scale | −1 to +3 | inside the proxy round of rank 3 | 1 |
| 7 | Per-generation score calibration; re-measure `NormalizeScore` | 0 to +3 | none (a CPU script) | 0, then 1 |
| 8 | Drop generation 10 (net14's labels) from the first stage | −2 to +4 | 10 h (one full retrain) | 1 |
| 9 | Output-layer quantisation: measure, then quantisation-aware second stage | 0 to +2 | 0.5 h | 1 |
| 10 | Zero the king-threat rows at export | 0 to +1 | none | none of its own |
| 11 | Validation rows sampled from every generation | 0 (enables the others) | none | none |

Considered and rejected: a soft node limit, relabelling old generations, distilling from a larger own network,
more epochs, a larger batch, a multi-head win/draw/loss output. Section 7.

## 1. The recipe, side by side

| Item | ChessSI (map: chesssi_nnue.md 3.1) | bullet's examples | Viridithas | Caissa (own CUDA trainer, own data) | Others |
| --- | --- | --- | --- | --- | --- |
| Optimizer | Adam, no weight decay (`nnue/train.py:1007`) | AdamW, decay 0.01, betas 0.9/0.999 (`crates/trainer/src/optimiser/adam.rs:29`; `examples/progression/4_multi_layer.rs:44`) | AdamW since viri56 (vh:172) | AdamW, decay 0.0025 on first-layer weights only (`src/utils/CudaNetworkTrainer.cpp:161-164`) | |
| Batch | 32,768 | 16,384 (`4_multi_layer.rs:98`); 131,072 in the advanced example (`examples/advanced/main.rs:170`) | 16,384; doubling it was −2.73 ± 4.75 (vh:178) | 32,768 (`:154`) | |
| Length | 24 + 3 epochs = 99 billion visits | 800 superbatches = 80 billion (`4_multi_layer.rs:25, 99`) | 800 superbatches (vh:1049-1052) | 100 to 250 billion per session (commits `6443f60`, `d8e94e1`); schedule length 150 billion (`:124-125`) | Stormphrax `182d75d` "make net training take really long" |
| Learning rate | 0.0014 → 6e-6, cosine, stepped once an epoch, no warm-up | 0.001 → 0.001 × 0.3^5 = 2.4e-6, cosine (`4_multi_layer.rs:23-24, 104`) | 0.001 → 0.001 × 0.3^3, cosine (vh:1049) | 1e-4 → 2.5e-6, cosine (`:121-122`) | advanced example: a warm-up stage 1e-4 → 5e-3 → 1e-4 (`advanced/main.rs:198-201`) |
| Result share | 0.25 constant | 0.75 constant (`4_multi_layer.rs:26`); advanced: 0.2, then 0.2 → 0.5 linear, then 1.0 (`advanced/main.rs:204, 211, 218`) | 0.4 constant; 0.4 → 1.0 with score rescaling passed (vh:1604) | 1.0 (pure result) by default, 0.95 in the recorded fine-tune (`:150-151`; commit `590bb44`), blended further toward the result with move count (`:572`) | Clover 0.4 then 0.5 (`2a25920`, `4040886`); Alexandria "linear WDL" (`e7e7874`) |
| Loss | MSE on sigmoid(out), scale 400, plus 1.0 × an auxiliary future-outcome head | MSE on sigmoid, scale 400 (`4_multi_layer.rs:65, 96`); advanced adds 0.005 × mean first-layer activation (`advanced/main.rs` loss line) | the same; L1 penalty on activations since `sibilant` (vh:1844) | RMSE against the blended target | nnue-pytorch: exponent 2.43, separate input and output score scales (`model/config.py:97-110`) |
| Clipping | ±1.98 on the folded first layer, threat and output weights | ±1.98 default, ±0.99 on factoriser and bucket weights (`4_multi_layer.rs:90-92`) | "new clipping" tried (vh:1469, lost) | per-layer ranges from the integer grid (`:425-439`) | |
| Quantisation-aware | no; rounds once at export | no | no | **yes**, every layer fake-quantised on read (`src/utils/cudaTrainer/README.md:71`; commit `d4579a7`) | Stormphrax `f7be1ab` "improve net quantisation precision" |
| Factoriser | shared 768 × H table plus per-bucket residual, folded at export | the same (`4_multi_layer.rs:67-70, 48-54`) | the same; "full network factorisation" +7.81 fixed nodes, +2.06 at 40+0.4 (vh:935); fine-tunes on a folded file lost 15 to 49 (vh:1013 and above) | the same (commit `b35477d`: validation RMSE 0.173 against 0.185 from scratch, no difference when fine-tuning) | |
| EMA | second stage only, 0.999 | none | none | none | |
| Choosing a network | validation loss picks EMA or raw; then SPRT | SPRT | fixed-node match, then 8+0.08, then 40+0.4 | fixed-node, 10+0.1, 60+0.6 | Reckless: fixed nodes 25,000, 8+0.08, 40+0.4 on every network |

Reading: optimizer, result share and the auxiliary head are where ChessSI stands alone. The first-stage schedule
is ordinary. ChessSI's hand-made second stage (three epochs on recent generations at 0.0002) is the same device
as Viridithas's and Clover's "more superbatches at a lower rate" fine-tunes (vh:694 `temperance` +6.44 fixed
nodes, +4.99 at 40+0.4; Clover `e95687e`).

## 2. Data generation, side by side

| Item | ChessSI (`src/datagen.cpp`, ported to `gpu/datagen.cu`) | Viridithas | Stormphrax | Caissa | Others |
| --- | --- | --- | --- | --- | --- |
| Nodes a move | 5,000, **hard** (`src/datagen.cpp:63-67`, `src/search.cpp:233-244`) | 25,000 soft, 8 × that hard (`src/datagen.rs:121, 471-474`) | 24,000 soft, 1,000,000 hard (`src/datagen/datagen.cpp:79-80`) | 21,000 soft, doubled in the first 10 plies, 5 × hard (`src/utils/SelfPlay.cpp:26-27, 330-332`) | Clover 20,000 soft (`src/datagen/generate.h:33-34`); Halogen 40,000 (`src/datagen/datagen.cpp:104`); integral 20,000 soft (README) |
| Random opening plies | always 8, uniform over legal moves (`:47-54`) | 8 or 9, moves that lose material by exchange avoided (`:54-59, 162-185, 201`; "Reintroduce odd-even openings", `8735c38`) | 8 or 9 (`:153`) | 8 to 10 (`:31-32, 282`) | PlentyChess 8 or 9 weighted by piece type, or a book plus 3 or 4 (`src/datagen.cpp:49-51, 121-126`); Berserk 8 or 9 (`src/datagen.c:147`); Clover 8 or 9 (`generate.h:98-101`); integral UHO book plus 3 or 4 (README); Halogen 10 (`:157`) |
| Opening check | none | optional (`max_opening_eval`) | a depth-10 search; start rejected above 500 cp (`:76-82, 181-190`) | first search; rejected above 500 cp (`:30, 342`) | PlentyChess depth 10, 1,000 cp (`:31-41`); integral depth 10, 300 cp (`src/data_gen/data_gen.cc:221, 244-246`); Clover 400 (`generate.h:35, 156`); Halogen 500 (`:189`) |
| Win adjudication | 2,500 raw (742 cp) for 6 plies (`:16-17`) | 2,500 for 4 (`:580-591`) | 1,250 cp for 5 (`:84, 89`) | yes, from half-move 40 (`:36-37`) | Clover 2,000 for 4; Halogen 750 for 6, on 65% of games (`:202-206`); integral 2,500 for 5 |
| Draw adjudication | none; fifty-move rule, first repetition, 400 plies | \|score\| ≤ 4 for 12 plies (`:583, 598`) | \|score\| < 10 cp for 10 plies after ply 70 (`:85-90`) | yes | Clover ≤ 10 for 10; Halogen < 10 for 12; integral ≤ 2 for 8 |
| Positions skipped | in check, best move a capture or promotion, mate scores (`:37-39, 69-70`) | the same, plus **ply < 16**, fewer than 4 pieces (`src/datagen/dataformat.rs:43-55`) | in check or noisy best move (`:255`) | loader skip curves by piece count and half-move clock (`cudaTrainer/README.md:29-31`) | bullet's advanced filter: ply < 16, castling moves, score against result beyond 2,500, 15% random skip, piece-count rebalancing (`examples/advanced/filter.rs:9-66`) |
| Search state | one table shared by both sides, cleared per game | separate per side (`3a073ab`) | per game | per game | Clover "Independent players in datagen" (`0a879ec`) |
| Old data | kept: generations 10 to 22 all train net41; each in its teacher's scale | old data cleaned out and deep data repeated four times: +8.44 and +13.86 at 40+0.4 (vh:774, 891) | stage 1 then stage 2 (`d1468d9` "include the stage1 data in stage2") | "older games are purged, so networks are trained only on data from the latest engine versions" (README:112) | integral: "All early-network data has been thrown out" (README) |
| Total volume | 3.97 billion at 5,000 nodes | 5 to 8 billion in mid-2024 (vh:514-540), more since | not stated | 20.5 billion (README:13) | PlentyChess 15+ billion, "self-distillation techniques for part of the training" (README:5) |

## 3. Measured here

All from the work copy `work/gap-training` in the session scratchpad: `cc5b7ba` plus a `softNodes` limit in
`Search::think` (stop after the first finished iteration that has used at least S nodes) and counters in
`src/datagen.cpp`. Same bench as the baseline (41553). One pinned core per run; another agent's job shared the
machine, which changes times but no count.

### 3.1 The hard node limit costs about 13%, not 37%

| Rule | Games | Mean nodes a search | Share of them behind the label | Mean label depth | Depth ≤ 6 / 7 / 8 / 9 / 10+ (%) |
| --- | --- | --- | --- | --- | --- |
| Hard 5,000 (today), 8 plies | 300 | 5,119 | 62.7% | 8.08 | 6.4 / 21.6 / 45.8 / 20.4 / 5.8 |
| Hard 5,000, 8 or 9 plies | 300 | 5,119 | 62.9% | 8.14 | 5.0 / 20.9 / 46.2 / 20.9 / 6.9 |
| Hard 5,000, 8 or 9 plies, start check | 286 | 5,118 | 62.4% | 8.18 | 5.9 / 21.2 / 44.3 / 20.9 / 7.7 |
| Soft 2,000 (hard cap 16,000) | 300 | 3,671 | 98.2% | 7.81 | 11.4 / 30.7 / 34.0 / 18.7 / 5.1 |
| Soft 2,500 | 150 | 4,722 | 98.4% | 8.32 | 5.4 / 20.2 / 37.2 / 28.7 / 8.3 |
| Soft 2,660 | 300 | 5,224 | 97.2% | 8.34 | 6.0 / 17.7 / 35.1 / 31.3 / 9.8 |
| Soft 3,000 | 150 | 5,957 | 97.6% | 8.55 | 3.5 / 13.2 / 32.7 / 37.7 / 12.9 |
| Soft 3,500 | 150 | 6,944 | 97.7% | 8.85 | 2.3 / 7.6 / 28.0 / 43.4 / 18.6 |

- The map's figure is confirmed: with the hard limit the label comes from the first 63% of the nodes.
- But the rest is not lost. The soft arms gain 1.13 plies of label depth per doubling of nodes (7.81 at 3,671 to
  8.85 at 6,944). On that line a soft limit costing 5,119 nodes a search reaches depth 8.35, against 8.13 for the
  hard limit (mean of the three hard arms). **+0.22 ply at equal cost, which is 14% more nodes' worth; or the
  same depth for 13% fewer nodes.** The unfinished iteration of one search fills the table that the next search
  of the same game starts from.
- A soft limit also makes searches ragged: the 95th percentile is 2.1 times the mean (11,088 against 5,224 at
  S = 2,660), and one search in each arm hit the 8 × S cap. The GPU kernel plays one ply of every game per launch
  (chesssi_nnue.md 5.1), so ragged searches cost it idle lanes.
- Verdict: leave the hard limit. The 13% is smaller than the gain from any item ranked above.

### 3.2 What "always 8 random plies" does

| Arm | Games | White wins | Draws | Black wins | Starts beyond 337 / 1,000 / 1,685 raw |
| --- | --- | --- | --- | --- | --- |
| Always 8 plies (six arms pooled: the hard arm and the five soft arms of 3.1) | 1,350 | 579 (42.9%) | 511 (37.9%) | 260 (19.3%) | 29.0% / 9.7% / 4.0% in the 300-game hard arm |
| 8 or 9 plies, even chance | 300 | 86 (28.7%) | 118 (39.3%) | 96 (32.0%) | 32.7% / 14.3% / 7.3% |
| 8 or 9 plies, start rejected above 1,685 raw (500 cp) at the first 5,000-node search | 286 kept, 14 rejected (4.7%) | 86 (30.1%) | 113 (39.5%) | 87 (30.4%) | 29.4% / 5.6% / 0% |

How decisive a game is, by its first search score (the three 5,000-node arms):

| First \|score\| | Share of games | Decisive |
| --- | --- | --- |
| under 337 raw (1 pawn) | 67 to 71% | 47 to 53% |
| 337 to 1,000 | 18 to 24% | 81 to 90% |
| above 1,000 (3 pawns) | 6 to 14% | 100% (88 of 88 games) |

- The colour imbalance is a parity effect and disappears with 8 or 9 plies. The side that moves first after the
  random plies punishes the other's last random move.
- For the network this imbalance is harmless: it sees every position from the side to move, and that side
  alternates through a game. I count it as 0 Elo.
- The real cost is the share of games decided at the start. A start check at 1,685 raw removes 4 to 7% of games;
  integral's 300 cp (1,011 raw) would remove 10 to 14%.

### 3.3 The untrained king-threat rows

`out/net41-kingrows-zero.nnue` is net41 with the 512 threat rows whose attacked piece is a king set to zero
(rows `r` with `(r / 64) % 6 == 5`; they hold |w| ≤ 13, mean 6.4, the initial random values).

| Positions | Count | Evaluations changed | Mean \|change\| | RMS | Largest | Changed by 10 raw or more |
| --- | --- | --- | --- | --- | --- | --- |
| Self-play positions, not in check | 3,686 | 0 | 0 | 0 | 0 | 0% |
| The same after each legal checking move (side to move in check) | 3,828 | 3,423 | 7.7 raw | 12.6 raw (3.7 cp) | 85 raw (25 cp) | 26.2% |

So the random rows add noise of 3.7 cp RMS to the 1.15% of evaluations made in check (chesssi_nnue.md 7.9), and
nothing anywhere else. Zeroing is exact for every position the network was trained on.

## 4. The gaps, one by one

Each has: what strong engines do; what ChessSI does; measured evidence; expected gain under CCRL-style
conditions; size and dependencies; the first experiment; the main risk.

Expected gains use the measured carry-over of 0.36 to 0.46 from 10+0.1 self-play to the gauntlet
(chesssi_history.md fact 5), except for deeper labels, where peers measure more at long time controls than at
short ones and CCRL-style games are about twelve times longer than 10+0.1.

### Gap 1. Deep labels as the final training stage

1. **Peers.** Every self-trained engine read labels at 20,000 to 40,000 soft nodes (section 2). Viridithas
   repeats its 25,000-node data four times and drops the oldest data in fine-tunes. Stormphrax trains in two
   stages (`d1468d9`, "include the stage1 data in stage2").
2. **ChessSI.** 5,000 hard nodes everywhere (`src/datagen.cpp:63-67`). One 20,000-node set of 96.9 million
   positions exists (`g172s`, probably; chesssi_nnue.md 4.1) and sits inside both stages at 2.4% and 7.9%.
3. **Evidence.**
   - ChessSI, recorded: replacing 5,000-node data by a quarter as much 20,000-node data lost 71 to 84 Elo at
     100 to 400 million positions (label-depth report). That is replacement at equal compute, not a final stage.
   - Stormphrax, as quoted by ChessSI's label-depth report from PRs 311 and 314 (net072, net073; not re-read
     here): 24,000-node data lost 28 Elo as a replacement and gained about 25 as a final stage.
   - Viridithas `falke` (vh:891): fine-tune "with old data cleaned out and 25knode data upsampled", +4.54 ± 2.96
     at 25,000 fixed nodes, **+13.86 ± 5.07 at 40+0.4**. `perseverance` (vh:774): 200 superbatches "filtering data
     before 2023-04-01, and upsampling data generated by colossus by 4x", +7.24 ± 3.94 fixed nodes, +8.44 ± 3.90
     at 40+0.4. Both bundle better labels with purging.
   - Against: `spigot` (vh:1031), the same idea on another base, −18.62 ± 6.63 at fixed nodes; `umwelt`
     (vh:864), "some more 25knodes data" in a from-scratch run, −4.54 ± 3.27 at 40+0.4.
4. **Expected.** +4 to +12 CCRL-style with about a billion deep positions from net41. Peers' passes are +8 to
   +25 and grow with time control; ChessSI's base data is shallower than theirs was, which argues for the upper
   half; two Viridithas failures argue for the lower.
5. **Size.** No code for the probe. The generation is 2 to 4 GPU-days for one billion positions at 20,000 nodes
   (estimate: the label-depth run made 105 million on the 5080 from 2.1 × 10^12 nodes).
6. **First experiment.** Section 6, experiment A.
7. **Risk.** The probe's deep set is small (97 million) and labelled by net27, about 40 Elo of network behind
   net41, so a true +3 can look like zero. A failed probe should not cancel the generation; it lowers its
   priority below gap 2.

### Gap 2. A fresh generation from the current network and search; purge the oldest

1. **Peers.** Each release trains on data from the latest version. Caissa purges older games (README:112);
   integral threw out early data (README). Reckless ships a network every two weeks or so, each measured: of the
   20 with a long-time-control result between v35 and v60, the gains run +0.08 to +8.75 and sum to about +66
   (commits `339ecea` to `bb161f0`), 3.3 a release.
2. **ChessSI.** Net41 trains on generations 10 to 22. Generations 11 to at least 17 were labelled by the search
   of 2026-11-01, seven accepted changes behind (chesssi_nnue.md 5.2). The kernel on `main` still lacks pin-aware
   SEE and differs from the engine in the LMR history lookup. Generations 25 and 26 exist and are in no recorded
   recipe; who labelled them is not recorded.
3. **Evidence.**
   - ChessSI, recorded: net12 +32.1 ± 10.8 from a fresh generation at 81% of the volume; net24 +10.5 ± 5.7,
     net27 +11.9 ± 6.1, net28 +6.6 ± 5.2 for each added generation; net21 −41 when old generations were mixed in
     without a final stage.
   - Viridithas `sol-new` against `sol-old` (vh:1336): equal small volumes of only-new and only-old data,
     **+19.59 ± 2.89 at 40+0.4** for new. But `haruspex` (vh:1421): adding all the old data back to a small
     network, +20.05 ± 2.68. Old data helps as volume and hurts as the last thing the network sees.
   - Viridithas increments: +497 million positions +4.27 ± 3.04 (vh:391); one billion more, with a wider
     network, +5.93 ± 3.53 at fixed nodes (vh:568); "extra fens" +8.73 ± 4.00 at 40+0.4 (vh:640).
4. **Expected.** +3 to +8 CCRL-style for one generation of 1.2 billion or more used in the second stage.
5. **Size.** Kernel work to bring `gpu/datagen.cu` level with `main` (pin-aware SEE; the owner asked for parity
   on 11-26). Otherwise none.
6. **First experiment.** Section 6, experiment B.
7. **Risk.** If the kernel is not brought level, the labels come from a search 6 Elo weaker than the engine's
   and with a known divergence. That is small against the gain from the newer network.

### Gap 3. Decoupled weight decay

1. **Peers.** bullet's default optimizer is AdamW with decay 0.01
   (`crates/trainer/src/optimiser/adam.rs:29`), used by Viridithas, Stormphrax, PlentyChess, Reckless, Clover,
   Berserk, Alexandria. Caissa's own trainer: AdamW, 0.0025 on first-layer weights
   (`src/utils/CudaNetworkTrainer.cpp:161-164`).
2. **ChessSI.** `torch.optim.Adam(net.parameters(), lr=args.lr, fused=...)` (`nnue/train.py:1007`).
3. **Evidence.** Viridithas viri56 (vh:172): "viri53 using AdamW instead of Adam", **+10.16 ± 6.37**, 5,816
   games, SPRT [0, 5] at 8+0.08, on 1.35 billion positions and a 768-unit network, an engine several hundred
   Elo weaker than ChessSI is now. A Ranger run scored −9.87 ± 4.67 at 40+0.4 where its AdamW twin scored −4.92 ± 3.35, both against the same base (vh:1067, vh:1049). No other engine
   records an isolated test.
4. **Expected.** +1 to +5 CCRL-style. One old measurement at a weaker level, halved for age and halved again
   for carry-over.
5. **Size.** One line and a flag. PyTorch's `AdamW(weight_decay=0.01)` shrinks a weight by `lr × 0.01` a step,
   the same rule as bullet's. Over net41's first stage the learning rates sum to about 2,040, so an unused
   weight shrinks by e^−20: rows that never fire end at zero, as bullet's do.
6. **First experiment.** Section 6, experiment C. It cannot be a second-stage probe: the second stage's
   learning rates sum to about 15, so decay barely acts there.
7. **Risk.** Decay interacts with the ±1.98 clip and the factoriser (it pulls the shared table and the residuals
   separately). bullet does the same, so the risk is a bug, not the idea.

### Gap 4. Result share

1. **Peers.** 0.4 to 0.5 constant (Viridithas, Clover), 0.75 (bullet's multi-layer example), rising schedules
   that end at 1.0 (bullet's advanced example, Viridithas `eleison`), pure result (Caissa). Section 1.
2. **ChessSI.** 0.25 constant (`nnue/train.py:1043`, `--lambda 0.75`), plus the auxiliary head, whose target is
   the score four plies later or the result.
3. **Evidence.**
   - ChessSI, recorded, at 256 units and tens of millions of positions: share 0.4 level, share 0 lost 80.4 ±
     18.7 (docs/IDEAS.md:40, 43).
   - Viridithas, early: 0.1 → 0.25 +16.1 ± 7.6 (vh:58); 0.25 → 0.4 +8.0 ± 6.6 (vh:69); 0.1 → 0.4 +16.2 ± 7.6 on
     another setup (vh:98); 0.3 in place of 0.4 +8.7 ± 5.3 against the previous network (vh:128); 0.9 lost 75;
     1.0 lost 35 (vh:309).
   - Viridithas, 2025, 200-superbatch fine-tunes of one base at 40+0.4 (vh:1103-1193), relative to the 0.4
     fine-tune: 0.5 +1.4, 0.6 +3.3, 0.7 +3.0, 0.8 −1.9, 0.9 −14.0. Flat from 0.4 to 0.7.
   - Schedules: `eleison`, "0.4 -> 1.0 WDL & eval rescaling", **+9.27 ± 4.03 at 120+1.2** (vh:1604);
     `noumena`, a 400-superbatch fine-tune at 1.0, +2.38 ± 1.74 at 40+0.4 (vh:1765); Alexandria "New net (linear
     WDL)", +5.58 ± 3.11 at 8+0.08 and **+8.02 ± 3.77 at 40+0.4** (`e7e7874`; Lc0 data, a 3700-class engine).
     Against: `division`, 0.4 → 0.65, −3.63 ± 2.92 at 120+1.2 (vh:1211); `everedge`, warm-up to 0.5, −5.78 ± 4.10
     (vh:559); `vestal`, a 1.0 fine-tune of a small network, −57 (vh:1429).
4. **Expected.** 0 to +4 CCRL-style. The curve is flat near the optimum, ChessSI sits just below the range peers
   use, and its auxiliary head already carries some result signal.
5. **Size.** None for a constant; a `--lambda-end` flag for a schedule (ten lines).
6. **First experiment.** Section 6, experiment D.
7. **Risk.** ChessSI's results are noisier labels than peers': games are played at 5,000 nodes and 29% start
   lopsided, so the result carries less information per position than in a 24,000-node game from a checked
   start. The optimum may really be lower here.

### Gap 5. Opening hygiene for the next generation

1. **Peers.** 8 or 9 plies (Viridithas `src/datagen.rs:201`, Stormphrax `src/datagen/datagen.cpp:153`, and four
   more in section 2); a start check that rejects 300 to 1,000 cp (Stormphrax `:181-190`, Caissa
   `SelfPlay.cpp:342`, and four more); positions before ply 16 skipped (Viridithas `dataformat.rs:46`, bullet
   `examples/advanced/filter.rs:48`).
2. **ChessSI.** Always 8, no check, no ply filter; the scattered shards have lost the ply column
   (`nnue/shards.py`, chesssi_nnue.md 4.5).
3. **Evidence.** Section 3.2 (measured here). No engine records an isolated Elo for any of the three. Viridithas
   `requiem` (vh:819) lost 10.62 ± 4.92 at 8+0.08 with "less early-ply filtering" among other changes; its author
   blamed the filtering. Caissa's three extra loader filters together lost about 11 (commit `71f4344`), so more
   filtering is not always better.
4. **Expected.** 0 to +3 CCRL-style, from 5 to 12% of each generation no longer spent on decided games and from
   being able to drop the first searched plies.
5. **Size.** Three small changes in `src/datagen.cpp` and the same in `gpu/datagen.cu`; one line in
   `shards.py scatter` to keep `.ply`.
6. **First experiment.** No test of its own: the changes do not alter any label, only which games are played and
   which columns are kept. Use them for the generation of experiment B and record the rejection rate. Constants:
   `randomPlies + (rng() & 1)`; reject the game when the first search's |score| > 1,685 raw; keep `.ply`. A
   ply-16 filter is then a trainer flag to test as a second-stage probe once two generations carry the column.
7. **Risk.** Nearly none. The start check costs one search per rejected game (under 0.1% of nodes).

### Gap 6. The auxiliary head at full scale

1. **Peers.** None trains an auxiliary future-outcome head. The nearest experiments are Viridithas's multi-head
   networks, all negative at long time control: `synthesis` (value plus win, draw, loss heads), −14.70 ± 6.23
   fixed nodes and −33.72 ± 4.80 at 40+0.4 (vh:909); `anaphora` −18.49 ± 6.03 (vh:1613); `hyperphor` −8.86 ± 4.16
   (vh:1783); `goibniu` +4.13 fixed nodes but −4.78 ± 3.28 at 40+0.4 (vh:1791).
2. **ChessSI.** `--aux-weight 1.0 --future-plies 4` in every recipe since net7. Measured +53.2 ± 15.6 and +34.6
   ± 12.2 against no-head controls, on 256-unit networks with 38 to 47 million positions (docs/IDEAS.md:36-37).
   Never retested (chesssi_nnue.md 3.1).
3. **Evidence.** As above: large and positive when data was scarce, where an extra target acts as a
   regulariser; no evidence at 4 billion positions; peers' heads that differ in kind lost.
4. **Expected.** −1 to +3 CCRL-style for removing it. If level, it goes by the simplicity rule and the trainer
   gets faster.
5. **Size.** A flag that exists. `--init-pt` loads with a strict `load_state_dict` (`nnue/train.py:1028-1031`),
   so a second stage cannot drop the head from a checkpoint that has one: this needs a from-scratch arm.
6. **First experiment.** Section 6, experiment C (third arm).
7. **Risk.** The proxy is smaller than the real run (1.2 billion positions against 4), and the head's value
   falls with data, so the proxy is biased in the head's favour. A level proxy result is therefore evidence
   against the head at full scale.

### Gap 7. Per-generation score calibration and `NormalizeScore`

1. **Peers.** Viridithas added a rescaler and clamping (`3cc7f70`, `ea9b833`) and bundles "eval rescaling" in
   `eleison` (+9.27 at 120+1.2, with the result-share schedule). Rescaling alone: `noösphere`, "binpacks scaled
   s.t. eval is normalised", −8.63 ± 4.53 fixed nodes and −13.00 ± 5.16 at 40+0.4 against a base that the same
   retrain without rescaling also failed to reach (`oculist`, −10.79 ± 4.64; vh:1309 and the entry before it).
   So about zero by itself there. nnue-pytorch fits separate score scales for the teacher and the output
   (`model/config.py:97-104`).
2. **ChessSI.** Scores are stored in each teacher's own scale and never rescaled; a quarter of net41's
   positions carry net14's labels. Recorded once: one network's large evaluations were 85% of another's
   (docs/IDEAS.md:85). `NormalizeScore = 337` was measured with net27 (`src/types.h:47-50`).
3. **Evidence.** Thin, as above. The case for ChessSI is that its teachers span 256 to 1,536 units and three
   architectures, a wider range than one Viridithas dataset.
4. **Expected.** 0 to +3 CCRL-style for rescaling in training. Re-measuring `NormalizeScore` changes only the
   UCI score, but the same number tells the search team how far the raw-unit margins have drifted.
5. **Size.** A 30-line script, then a per-directory scale flag.
6. **First experiment.** No GPU. For each generation directory read one scattered shard's `.scores`,
   `.results` and `.white`; fit the single factor `k` that minimises mean (sigmoid(k × score / 400) − result)²
   over rows with |score| < 2,000; print `k` per generation and the score at which the side ahead wins half its
   games. If the newest and oldest generations differ by more than 8% in `k`, multiply each directory's scores by
   `k / k_newest` in the next full retrain (one variable, with the unscaled retrain as control). If not, close
   the item.
7. **Risk.** The fit mixes the teacher's scale with its strength (a stronger teacher's scores predict results
   better at the same scale), so `k` is not a pure scale. An 8% threshold is above that effect in my judgement,
   not by measurement.

### Gap 8. Net14's labels in the first stage

1. **Peers.** Purge (Caissa README:112, integral README, Viridithas vh:774 and vh:891), with the two-sided
   Viridithas evidence under gap 2.
2. **ChessSI.** Generation 10 (977 million, net14, 256 units) is a quarter of stage 1; half of stage 1 is from
   networks of 768 units or fewer. Stage 2 already trains only on generation 17 and later.
3. **Evidence.** ChessSI: net21 −41 (old mixed in, no final stage), net24 to net28 positive with old data kept.
   Viridithas: `haruspex` +20 for adding old data to a small network; `sol-new` +20 for new over old at equal
   size.
4. **Expected.** −2 to +4 CCRL-style for dropping generation 10 from stage 1. Dropping a quarter of the data
   costs about 6 self-play Elo on ChessSI's volume curve; removing the weakest teacher gains an unknown amount;
   the second stage already hides most of the difference.
5. **Size.** None.
6. **First experiment.** Not a test of its own. At the next full retrain that already has a new generation, let
   the new generation replace generation 10 (keep the volume near 4 billion). Then every later retrain drops the
   oldest generation.
7. **Risk.** Low, because volume is held.

### Gap 9. Output-layer quantisation

1. **Peers.** Caissa trains every layer on the integer grid and found the float weights drift from it in
   fine-tuning (validation 0.1288 → 0.1444 for the float reference while the packed net held; commit `d4579a7`).
   Stormphrax `f7be1ab`, "improve net quantisation precision". Viridithas `qa-181`, a re-quantisation, +16.76 ±
   6.68 (vh:432; the gain was speed).
2. **ChessSI.** Output weights are rounded to 1/64 once at export (`nnue/train.py:873-898`); 1,152 of them feed
   each evaluation. `check_inference.py` compares the engine with an integer reference, not with the float
   network.
3. **Evidence.** None for ChessSI. Estimate: with rounding error uniform in ±1/128 and products of mean square
   0.01 to 0.05, the evaluation error is 6 to 14 raw units RMS (2 to 4 cp). That is the size of the king-row
   noise of section 3.3, but on every evaluation.
4. **Expected.** 0 to +2 CCRL-style.
5. **Size.** A measurement script; then five lines (round the output weights in the forward pass, pass the
   gradient straight through) for the second stage.
6. **First experiment.** Measure first, on the owner's machine: evaluate 100,000 held positions with the float
   checkpoint `base.nnue.pt` and with the exported file; report the RMS difference in raw units. Below 3 raw
   units, close the item. Above, rerun net41's second stage with the fake-quantised output layer and SPRT it
   against net41 at [0, 10].
7. **Risk.** The estimate may be several times too high; that is why the measurement comes first.

### Gap 10. King-threat rows

1. **Peers.** They do not have the feature: Reckless removed piece-attacks-king inputs as a simplification
   (`332fb01`, v53: +2.63 ± 1.98 at 4+0.04, +0.14 ± 1.25 at 8+0.08, +0.08 ± 1.24 at 40+0.4, "saving 6.4 MB");
   Caissa's threats are between non-king pieces only (README, "Threat Inputs").
2. **ChessSI.** 512 rows hold random initial values and fire only in check (chesssi_nnue.md 1.1, 7.9).
3. **Evidence.** Section 3.3: 12.6 raw units RMS on in-check evaluations, zero elsewhere.
4. **Expected.** 0 to +1.
5. **Size.** Three lines in `export()`.
6. **First experiment.** No test of its own: zero the rows in the next network's export. The change is exact for
   every position not in check (0 of 3,686 evaluations changed).
7. **Risk.** None.

### Gap 11. Validation rows

1. **Peers.** Caissa builds its validation set deterministically from the whole data and reports float and
   packed error separately (commit `b35477d`, `cudaTrainer/README.md:61-62`).
2. **ChessSI.** The first 20 million held rows in manifest order: generation 10 in stage 1, the first listed
   directory in stage 2 (`nnue/train.py:983-990`). Stage 2's choice between EMA and raw weights is made on it.
3. **Expected.** No Elo by itself. It is what lets a second-stage probe be dropped on loss alone, which saves
   tests.
4. **Size.** Ten lines: take `val_max / len(dirs)` held rows from each directory and print the loss per
   directory.
5. **First experiment.** None; do it before experiments A, B and D.

## 5. Volume plan

Rates (recorded for small networks only; the rest is estimate):

| Quantity | Value | Source |
| --- | --- | --- |
| RTX 5080, net10 (256 units), October search, 5,000 nodes | about 13,000 positions/s, 91M nodes/s | gpu/README.md:61-69 |
| RTX 5060 Ti, net19b (512 units), 5,000 nodes | 6,970 positions/s, 47.8M nodes/s | the same |
| Either GPU with a 1,024-unit, 12-bucket, threat network | **not recorded** | chesssi_nnue.md 5.3 |
| Estimate for net41: both GPUs together | 11,000 to 15,000 positions/s at 5,000 nodes | 0.6 to 0.8 of the small-network rates: no refresh cache on the GPU, a wider layer, the threat stream |
| Per day, both GPUs, all day | 1.0 to 1.3 billion at 5,000 nodes; 0.25 to 0.33 billion at 20,000 | estimate |
| Per week at half duty (training, matches, the owner's hours) | 3.5 to 4.5 billion at 5,000 nodes, or 0.9 to 1.1 billion at 20,000 | estimate |

The first thing to do is measure the net41 kernel's rate for half an hour on each GPU and write it in
gpu/README.md; every number below scales with it.

What peers hold:

| Engine | Level | Positions | Nodes a position | Search effort |
| --- | --- | --- | --- | --- |
| ChessSI net41 | 3582 CCRL-style | 3.97 billion | 5,000 (3,200 behind the label) | 2 × 10^13 nodes |
| Caissa | "3600+", top 20 (README:13) | 20.5 billion | 21,000 soft | about 4 × 10^14 |
| PlentyChess | top 3 on the lists its README cites | 15+ billion | not in the repository | at 20,000: 3 × 10^14 |
| Viridithas, mid-2024 | — | 5 to 8 billion (vh:514-540) | 25,000 default | 1 to 2 × 10^14 |
| integral | — | "hundreds of millions of self-play games" (README) | 20,000 soft | — |

No engine publishes rating against volume. The usable proxies for "what 50 Elo costs" above 3600:

- Reckless: about +66 at 40+0.4 over twenty network releases in ten months (v35 on 2025-07-04 to v60 on
  2026-05-10; one of the twenty was measured at 120+1.2, one is a simplification and one adds a sparsity
  penalty), 3.3 a release. Fifty Elo of data-and-retrain gain took it about eight months.
- Viridithas: +4 to +9 for each 0.5 to 1 billion deep positions added (gap 2).
- ChessSI's own curve: 14 to 21 self-play Elo per doubling at 1 to 3 billion; 50 self-play Elo is 2.5 to 3.5
  doublings, 23 to 45 billion positions at 5,000 nodes, and about 20 on the gauntlet at the measured carry-over.

So count alone will not do it: ChessSI could match peers' position counts in a month and still have labels a
fifth as deep. The plan that fits the hardware:

| Week | GPU generation | Training | Tests |
| --- | --- | --- | --- |
| 1 | Measure the kernel rate. One 5,000-node generation with net41, opening hygiene on (gap 5): 1.2 to 1.5 billion, 1 to 1.5 days. Then 20,000-node generation with net41: 0.5 billion in the rest of the week | Second-stage probes A, D and B (half an hour each); the proxy round C (3.5 h) | 5 to 6 SPRTs |
| 2 | 20,000-node generation continues to 1 billion | Full retrain with whatever passed in C; stage 2 on the new 5,000-node generation; stage 3 on the deep set | 2 SPRTs, one at 60+0.6 |
| 3 onward | Alternate: one 5,000-node generation from each new default network, then deep data from it | Each new network: stage 2 and 3 from the last full checkpoint (1 to 2 h); a full retrain only for a new architecture or every third generation | 1 to 2 a network |

Mix to train on (a proposal, each step tested as it is introduced):

- **Stage 1** (24 epochs): the newest 4 billion 5,000-node positions; the oldest generation leaves when a new
  one arrives.
- **Stage 2** (3 epochs, 0.0002): the newest 1.2 to 2.5 billion 5,000-node positions from the last two or three
  teachers.
- **Stage 3** (2 epochs, 0.0001, EMA): the 20,000-node set mixed one to one with the newest 5,000-node
  generation, so the deep set is not seen alone (Stormphrax's `d1468d9` keeps stage-1 data in stage 2 for the
  same reason).

## 6. The first experiments, exactly

Common to all: `arch`, `shared`, `generations`, `base` and `SHARD_ROOT` as in nets/README.md:20-29. The control
for A, B and D is net41 itself, which is the same second stage without the change, so no control has to be
trained. Each SPRT is `scripts/nnue-sprt.sh <new> nets/net41-csnt-k12-h1024-ht128-ep24-cur.nnue` with `ELO0=0
ELO1=10` at 10+0.1; for A a result that is inconclusive, or fails with a positive estimate, may be rerun at
`TC=60+0.6` under the rule of 11-25, because label depth matters more in longer searches. Before the first of
them, fix the validation rows (gap 11) so the EMA choice is made on all generations. Time for one second stage:
3.7 billion visits, about half an hour on the 5080 at the 2.0 to 2.8 million positions a second the trainer
records (estimate; net41's own epoch time is not recorded).

### A. Deep-label probe (gap 1)

```bash
ls -l "$SHARD_ROOT"/g172s/*.white | awk '{s+=$5} END {print s}'   # 96,887,626 rows: the 20,000-node set; 371,556,289: the 5,000-node one
recent=(); for name in "${generations[@]:7}"; do recent+=(--shards "$SHARD_ROOT/$name"); done
deep=(--shards "$SHARD_ROOT/g172s" --shards "$SHARD_ROOT/g172s" --shards "$SHARD_ROOT/g172s")   # three more copies
python nnue/train.py "${recent[@]}" "${deep[@]}" net41-deep4.nnue "${arch[@]}" "${shared[@]}" \
       --epochs 3 --lr 0.0002 --ema 0.999 --init-pt "$base.pt"
```

- `shard_items` reads the directories in the order given and does not remove repeats
  (`nnue/train.py:929-938`), so the deep set is seen four times an epoch: 388 million of 1,518 million rows,
  25.5% against today's 7.9%.
- If `g172s` turns out to be the 5,000-node arm, use the other experiment set (`g171s`) in its place.
- Judge: SPRT against net41. Pass, or a positive estimate above +3: generate one billion positions at 20,000
  nodes with net41 (the label-depth report's arm-B settings, the current kernel) and train stage 3 of section 5.
  A clear fail: keep the generation, but after experiment B.

### B. Fresh generation (gap 2)

- If generations 25 and 26 were labelled by net36 or later, they are the experiment and cost no generation:
  ```bash
  python nnue/train.py "${recent[@]}" --shards "$SHARD_ROOT/g25s" --shards "$SHARD_ROOT/g26s" net41-g26.nnue \
         "${arch[@]}" "${shared[@]}" --epochs 3 --lr 0.0002 --ema 0.999 --init-pt "$base.pt"
  ```
  Record in nets/README.md which network and kernel labelled them.
- Otherwise generate 1.2 billion positions at 5,000 nodes with net41, the kernel brought level with `main`
  (pin-aware SEE), and gap 5's three changes; shard with `.ply` kept; run the command above with the new
  directory.
- Judge: SPRT against net41 at [0, 10]. ChessSI's last five network steps were +6.4 to +16.2 at 10+0.1.

### C. Proxy round for weight decay and the auxiliary head (gaps 3 and 6)

Three 1,024-unit CSNT networks from scratch on the second-stage list only (1,227,535,584 positions), 8 epochs,
`--lr 0.0014`, `--seed 41`, the same `arch`:

| Arm | Change | Command difference |
| --- | --- | --- |
| C0 | none (control) | `"${shared[@]}"` |
| C1 | weight decay | new flag `--weight-decay 0.01`: `torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=args.weight_decay, fused=...)` at `nnue/train.py:1007` |
| C2 | no auxiliary head | `--aux-weight 0` in place of `--aux-weight 1.0` |

- 9.8 billion visits each, about 1.0 to 1.3 h on the 5080 (estimate). Over 8 epochs the learning rates sum to
  about 210, so with decay 0.01 an unused weight shrinks to e^−2.1 = 12%: enough for the effect to show.
- Judge: C1 against C0 and C2 against C0, each by SPRT at [0, 10] and 10+0.1 (the networks are the same size, so
  a 300,000-node GPU match of 4,096 games can screen first). C1 passing: use AdamW in the next full retrain. C2
  passing or level: drop the head in the next full retrain. Both decisions are then confirmed by that retrain's
  own SPRT against the default, which also carries new data; if C1's estimate is above +5, spend one more full
  run on a decay-only control to log a clean number.
- Keep the three `.pt` files: they are reusable controls for later one-variable trainer tests (learning-rate
  warm-up, loss exponent, a ply filter).

### D. Result share (gap 4)

```bash
for lam in 0.6 0.4; do
  python nnue/train.py "${recent[@]}" net41-lam$lam.nnue "${arch[@]}" "${shared[@]}" --lambda $lam \
         --epochs 3 --lr 0.0002 --ema 0.999 --init-pt "$base.pt"
done
```

- Result shares 0.4 and 0.6 for the last 3.7 billion visits, on a base trained at 0.25. This is the bullet
  advanced example's shape (low share first, higher at the end) at no extra training cost.
- Judge: each against net41 by SPRT at [0, 10]. If one passes, the next full retrain uses a linear schedule
  from 0.25 to that share (`--lambda-end`, ten lines), which is what Alexandria's `e7e7874` and Viridithas's
  `eleison` measured at +8 and +9 at long time controls.

### E. Opening hygiene (gap 5)

Code, not a test: in `src/datagen.cpp` and `gpu/datagen.cu`, `randomPlies + (rng() & 1)`; after the first search
of a game, discard the game if |score| > 1,685 raw; in `nnue/shards.py scatter`, copy `.ply`. Confirm on 300 CPU
games that White and Black wins are within noise of each other and that 4 to 7% of starts are rejected (section
3.2).

## 7. Considered and rejected

| Idea | Why not |
| --- | --- |
| Soft node limit | Measured here: +0.22 ply at equal cost, 13 to 14% in nodes, and ragged searches that the GPU kernel's one-ply-per-launch design pays for. Revisit only if the kernel is restructured |
| Relabel old generations with net41 (`gpu/datagen.py rescore`) | Costs a cold search per position, as much as a new position with a new game result from a stronger player. Viridithas: +50, +25, +24 while bootstrapping (vh:21, 27, 39), then −3.0 ± 6.6 for the same step a few networks later (viri31; an earlier repeat, viri23, lost 23.5 ± 9.9 on data that had first been rescored by the hand-written evaluation). ChessSI is past the bootstrap |
| Replace search scores by a larger own network's evaluation; distil from a wide teacher | Viridithas: −2.72 ± 2.78 at fixed nodes and −3.12 ± 2.73 at 40+0.4 (vh:1702); −2.44 ± 2.88 and −3.19 ± 2.85 at 8+0.08 with a 4,096-unit teacher (vh:1729); −12.69 ± 5.77 and −25.95 ± 7.62 at 8+0.08 for a full distillation from an 8,192-unit network (vh:846). PlentyChess's README says it uses self-distillation for part of its training, with no figure. Not before the items above |
| More epochs, or three times the training | ChessSI is at 99 billion visits. Viridithas: three times the time +1.90 ± 2.58 (vh:1485). Too short does cost (60 superbatches −107, 160 −8.5; vh:514-540), but ChessSI is not short |
| A larger batch | Viridithas doubled: −2.73 ± 4.75 (vh:178) |
| Win/draw/loss output heads | Viridithas: −33.7, −18.5, −4.8 at 40+0.4 (vh:909, 1613, 1791) |
| Rebalancing by piece count, extra decisive-score filters | ChessSI's bucket shares (12.6% with 2 to 5 pieces, 15.3% with 6 to 9) already sit close to the distribution bullet's advanced filter aims at (10.2% and 12.6%, `examples/advanced/filter.rs:11-23`). Caissa's three extra filters lost about 11 (`71f4344`) |
| Draw adjudication | It changes the mix of positions, not the rate, and the mix is already near peers' target. Halogen found adjudicating part of the games best (`src/datagen/datagen.cpp:199-206`); no figure. Low value |
| L1 penalty on first-layer activations | Reckless v52 +3.92 ± 2.48 at 40+0.4 (`b932aec`), Viridithas +5.90 ± 3.11 (vh:1844). The gain is inference speed through a sparse second layer, which ChessSI's default network does not have. It belongs with the multi-layer head |
| Separate search state per side in data generation | Viridithas `3a073ab`, Clover `0a879ec`; no figure. The shared table is part of why ChessSI's hard limit wastes little (section 3.1) |

## 8. What ChessSI does that no strong engine read here does

| Practice | Assessment |
| --- | --- |
| A hard node limit | A 13% inefficiency, not a defect (3.1) |
| Always the same number of random plies, no start check | Cosmetic for colour; 5 to 12% of games wasted on decided starts (3.2, gap 5) |
| Plain Adam | Gap 3 |
| Result share 0.25 | Gap 4 |
| An auxiliary future-outcome head at weight 1.0 | Unverified since 47 million positions; gap 6 |
| Teachers from 256 to 1,536 units in one training set, unscaled, never purged | Gaps 7 and 8; softened already by the second stage |
| Threat features for attacked kings | Untrained and harmless once zeroed; gap 10 |
| Validation on the oldest generation | Gap 11 |
| Labels at 5,000 nodes | The largest difference; gap 1 |
| EMA in the last stage | Harmless; the selection by validation loss needs gap 11 |
| Games drawn at the first repetition | The search itself scores a repetition as a draw, so the stronger side avoids it; minor |
| Text output at 71 bytes a position | Disk only (peers' binpacks are a few bytes) |

## 9. Earlier near-zero or negative results that deserve another form

| Earlier test | Result | Why it may have misled | Retry |
| --- | --- | --- | --- |
| Labels at 20,000 nodes (11-25) | −71 to −84 as a replacement at equal compute | 100 to 400 million positions, where volume is worth five times what it is at 4 billion; a replacement, not a last stage. Stormphrax saw the same sign for replacement and the opposite for a final stage | Experiment A, then stage 3 |
| Result share 0.4 (October) | level | 256 units, tens of millions of positions, lopsided 5,000-node games | Experiment D |
| Auxiliary head (October) | +53 and +35 | Passed as a regulariser on tiny data; never checked since | Experiment C, arm C2 |
| All generations together (net21) | −41 | No final stage on the newest teacher; the staged recipe since net34 already answers it | None needed; keep the staging |
| A newer teacher with less than half the data (net23) | −19 | Volume-starved at 417 million | Covered by experiment B, where the new generation is added, not substituted |

The twelve search techniques that tested near zero are outside this note. One link to them: their margins are in
raw network units, and gap 7's script gives the drift of that unit from net14 to net41 for free.

## 10. How the measurements here were made

| Measurement | Method |
| --- | --- |
| Soft against hard node limit | `softNodes` added to `SearchLimits`; `Search::think` breaks after a finished iteration with `nodes >= softNodes`; `chesssi datagen` with the hard limit set to 8 × S. Seeds 9001 to 9202, 150 or 300 games an arm, net41, one pinned core each |
| Depth and nodes behind the label | `SearchResult` extended with the depth and node count at the last finished iteration |
| Random-ply parity and start check | `randomPlies += rng() & 1`; game discarded when the first search's \|score\| > 1,685 |
| King-threat rows | The 512 rows zeroed in a copy of the file; a driver evaluates 3,686 self-play positions and the 3,828 in-check positions reached from them by a legal checking move, with each file |
| Peer facts | `git show`, `git log --grep` and `grep -n` in the prepared clones; no pull-request text |
