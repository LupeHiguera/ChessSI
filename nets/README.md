# Networks

Every network ChessSI has used as its default, newest first. All are trained only on ChessSI's own
games and searches (see the rules in `AGENTS.md`). The default is the Makefile's `EVALFILE`. The engine reads the
formats CSNF and CSNR (the two files of net47, net49 and net50), also with `setoption name EvalFile value <path>`. An older file needs an engine
of its time: check out the commit that added it.

CSNP and CSNQ are the same two files for a network trained with `--output-form parts16`. After the output biases they hold a small hidden
layer that reads the output's own part sums: weights int16[16 units][16 parts] in steps of 1/1024 (at most 2), offsets int32[16] and
int32[12 material facts][16] in steps of 1/1040400 (at most 4), and output weights int16[output buckets][16] in steps of 1/1024. The engine
refuses numbers outside these limits.

The earlier networks listed below net41 used this architecture: (768 → H) × 2 perspectives → SCReLU → 1, quantised with QA = 255, QB = 64, eval
scale 400 (format in `nnue/train.py`).

## net52-csnq-k12-h1024-t256.nnue

Net50 with a small hidden layer in the output. This is the form the search reads (CSNQ), made with `./chesssi savenet` from
`net52-csnp-k12-h1024-t256.nnue`, the trainer's export (CSNP). The GPU kernel does not read these two formats yet: self-play and
screens on the graphics cards stay with net50 or net49.
SHA-256 `cee8854eb0a77092812b6276cccc32e0a8caf2d35b00a2b855671decb323d86b` (CSNQ) and `272d8b9a7433ba3e480d301b55796e69f0a02a9805af90fce5062a2477ab14a1` (CSNP).

**Change against net50.** The main output adds up 1,024 products, 512 for each side. The vector code already holds that sum in 16 parts, eight
for each side. The 16 parts and 12 facts about the material feed 16 hidden units, whose output is added to the linear one. The design
is our own; hidden layers behind the first one are known from other engines, and prior art for this form was not searched. Before the
training the products of the start network are put in a new order (`nnue/orders/net49.npy`), so that a part holds products that want the
same correction. The order changes no value.

**Recipe.** Net50's: from net49's wide stage, the same 19 shard folders, seed, steps, rates and win curve, with `--output-form parts16`, and
in the first of the two stages `--pair-order nnue/orders/net49.npy`. The trainer is the one of commit `929ae29e`. The file is the raw
export of the last epoch (`.e01`). About 70 minutes on an RTX 5080 that also played games for part of the time. Validation loss 0.05462, net50 0.05478.

**Speed.** The layer costs 0.62 ± 0.36%. The engine that reads it is as fast with net52 as `main` was with net50 (-0.02 ± 0.36%).

**Result.** +8.45 ± 6.11 against net50 in `main` `f007ba85`, 2,920 games at 10+0.1, SPRT [0, 10] nElo passed (LLR 2.99), no game lost on time.

**Not taken: net51.** Net50's recipe with 849 million more positions of our self-play lost to net50, -7.50 ± 8.04 in 1,808 games. Its
validation loss was no better beyond the noise of a seed (0.05474).

## net50-csnr-k12-h1024-t256.nnue

Net49 with its last two training stages run again. This is the form the search reads (CSNR), made with `./chesssi savenet` from
`net50-csnf-k12-h1024-t256.nnue`, the trainer's export, which the GPU kernel and the trainer read.
SHA-256 `bda9d38c738ffd7da933e309343e4f7ac274e9fe72efeb6e3f4b4cd03f8308bb` (CSNR) and `a9d7df556cb07c4118710098a7afcec46641723da0f938cf0b39dc8437fe807f` (CSNF).

**Change against net49.** The last two stages learn from game results only. In them the main output's value v used to be turned into expected
points by sigmoid(v / 400). Net50 uses a curve with a flatter, drawish middle: 0.5 · [sigmoid((v − o) / S) + sigmoid((v + o) / S)], with one pair
S, o for each output bucket: 272, 544 / 211, 466 / 237, 447 / 265, 429 / 298, 399 / 320, 369 / 333, 331 / 378, 170. The pairs were fitted to
the output of two of our own earlier networks and the results of our own games. The form is known: nnue-pytorch, Stockfish's trainer, uses the same one with one
pair for all positions; no code or constant was taken from it.

**Recipe.** Starts from net49's wide stage. The last two stages have net49's data, seed, steps and rates. The file is the raw export of the last
epoch (`.e01`). About 45 minutes on an RTX 5080. The trainer is net49's plus the
option `--output-curve`: commit `a6597099`, branch `claude/win-curve-trainer-1225`, with the pairs in `nnue/curves/net47.json`. Net49's 19 shard
folders, then:

- `train.py <shards> c49.nnue <common> --epochs 3 --lr 0.0002 --init-pt net49-wide.nnue.pt`
- `train.py <shards> c49tail.nnue <common> --epochs 1 --lr 0.00001 --init-pt c49.nnue.pt`
- common: `--hidden 1024 --king-buckets 12 --pairwise --out-buckets 8 --threat-inputs 256 --batch 32768 --seed 45 --aux-weight 1.0 --future-plies 4
  --group 6 --ema 0.999 --lambda 0.00 --export-ema --output-curve nnue/curves/net47.json`

`main`'s trainer has `--output-curve` too since then, and agrees with that commit within the card's rounding on a test shard. It does not
know `--export-ema`, which only writes one more file: leave it out.

**Result.** +6.51 ± 5.05 against net49 in the same engine (`main` `9f234c6b`), 4,272 games at 10+0.1, SPRT [0, 10] nElo passed (LLR 2.98), no
game lost on time. In endings with 2 to 5 pieces its values are about 1.4 times net49's; elsewhere the size is the same.

## net49-csnr-k12-h1024-t256.nnue

Net49 has net47's architecture. This is the form the search reads (CSNR), made with `./chesssi savenet` from
`net49-csnf-k12-h1024-t256.nnue`, the trainer's export, which the GPU kernel and the trainer read.
SHA-256 `fdcaa441902acba22319594530a4b953ef0ece040f6706bdb5ae57988907d50b` (CSNR) and `59cd974c1ff6bc7b14cce4edd297b01a0856eb5401966a58fc0d5c0de950bdfb` (CSNF).

**Changes against net47.** Two, tested together:
- New games join every stage (shards `g31s`, 807.6 million training positions, self-play at 5,000 nodes a move): generation 31, played by
  net45l20 (files `gpu0-6101`, `6102`, `gpu1-6001` to `6003`), and six files of generation 32, played by net45t (`gpu0-7101`, `7103`,
  `7104`, `gpu1-7001`, `7004`, `7005`). The wide stage used 8,145,235,445 training positions in place of 7,337,591,923, and the later
  stages 5,397,953,154 in place of 4,590,309,632.
- The first layer's piece weights have a decoupled weight decay of 0.01 in the wide stage (`--ft-decay 0.01`).
  Net49 was trained with `nnue/fast_streaming/train.py` of commit `e12f92a8`, branch `claude/net49-trainer-1225`. `main`'s trainer
  has taken the option over since; on a test shard the two agree within the card's rounding.

**Recipe.** Net47's otherwise: seed 45, 24 epochs at 0.0014, then 3 on game results only at 0.0002, then one at 0.00001. The file is the raw
export of the last epoch (`.e01`). About 6.2 hours on an RTX 5080.

**Result.** +11.39 ± 7.68 against net47 in the same engine (`main` `9f234c6b`), 2,106 games at 10+0.1, SPRT [0, 10] nElo passed (LLR 2.95), no
game lost on time. How much each of the two changes gives is not known.

## net47-csnr-k12-h1024-t256.nnue

Net47 in the form the search reads (format CSNR, described in `src/nnue.cpp`), made from the file below with
`./chesssi savenet nets/net47-csnf-k12-h1024-t256.nnue nets/net47-csnr-k12-h1024-t256.nnue`.

The board's rows go from int16 to int8, in steps of 4/255 in place of 1/255, and the threats' rows stand in the engine's
order. The engine reads all tables where they lie in its own program file, so any number of running engines share one copy
in memory. SHA-256 `b788831211020469e9a288c0cf0a8f6f86e3e1d9d14ee550c2cf8bed500918c7`.

**Result.** +7.18 ± 5.49 against net47 with 16-bit rows, 3,726 games at 10+0.1, SPRT [0, 10] nElo passed, no game lost on time.

## net47-csnf-k12-h1024-t256.nnue

Net47 replaces net45t's 128 leaf threats with full threat inputs in the first layer (format CSNF).

**Architecture.** There are 60,144 threat inputs, one for each attacker, its square, the attacked piece and its square. Kings are left out. Their int8 rows feed 256 of the first layer's 1,024 units, and are added to the piece sums before the clamp. The 12 king buckets, the pairwise layer and the 8 output buckets are net45t's.

**Data.** Net45t's shards plus g30bs, a second batch of generation 30. The wide stage used 7,337,591,923 training positions and the later stages, from g17s on, 4,590,309,632.

**Recipe.** Net45t's, with seed 45: 24 epochs at a learning rate of 0.0014 (`--lambda` at its default 0.75), then 3 epochs on game results only at 0.0002, then one at 0.00001. The file is the raw export of the last epoch (`.e01`).

| Network | Against | Elo | Games | Verdict | Games lost on time |
| --- | --- | --- | --- | --- | --- |
| Short run of 8 epochs, full threat inputs | Short run of 8 epochs, leaf threats | +6.64 ± 5.23 | 4,864 | H1 | 6 |
| **Net47 (this file)** | **net45t, the default it replaces** | **+10.13 ± 7.11** | **2,538** | **H1** | **0** |
| Release build: net47, engine changes and huge pages | `main` `43bf6c68` with net45t | +24.04 ± 12.25 | 912 | H1 | 0 |

All ran at 10+0.1, Threads 1, Hash 16, SPRT with normalized bounds [0, 10], and both engines of the first two matches had the same source. The second match changes the architecture and adds g30bs, so its gain belongs to the two together.

Commands, with net45's shard lists and g30bs appended to both:

```
python nnue/fast_streaming/train.py <wide shards> net47-wide.nnue --hidden 1024 --king-buckets 12 --pairwise --out-buckets 8 \
  --threat-inputs 256 --batch 32768 --seed 45 --aux-weight 1.0 --future-plies 4 --group 6 --epochs 24 --lr 0.0014 --stop-after 16
python nnue/fast_streaming/train.py <the same, with --group 7 and --resume in place of --stop-after 16>
python nnue/fast_streaming/train.py <final shards> net47l00.nnue <architecture and options as above, --group 6> \
  --epochs 3 --lr 0.0002 --ema 0.999 --init-pt net47-wide.nnue.pt --lambda 0.00
python nnue/fast_streaming/train.py <final shards> net47l00tail.nnue <architecture and options as above, --group 6> \
  --epochs 1 --lr 0.00001 --ema 0.999 --init-pt net47l00.nnue.pt --lambda 0.00
```

The trainer is this repository's at `f053c1be`. The file's SHA-256 is `03e504cddcc49db826b1ccd2a1934c48ba1c3a880f6572a68ed83e7dce325494`.

## net45t-csnt-k12-h1024-ht128.nnue

Net45t has net45's architecture, data and wide stage. Only the final stage changes, in two steps.

**Result weight 100%.** The final stage trains on game results only (`--lambda 0.00` for net45's 0.20). Everything else is net45's final stage: 3 epochs at a learning rate of 0.0002 with EMA 0.999 from net45's wide-stage checkpoint, the same shards and seed.

**One more epoch.** Then one more epoch at a learning rate of 0.00001, still on results only, from that network's checkpoint. The file is the raw export of that epoch (`.e01`), not the EMA copy.

Each step was tested on its own, then the whole network against the default it replaces:

| Network | Against | Engine code | Elo | Games | Verdict | Games lost on time |
| --- | --- | --- | --- | --- | --- | --- |
| 100% result weight | net45 (80%) | before the material scale (`b32c8cb4`) | +7.35 ± 5.67 | 3,922 | H1 | 0 |
| 100% result weight | net45 (80%) | main (`8f37ab44`) | +2.52 ± 3.90 | 8,000 | none at the cap | 0 |
| 100% + one more epoch | 100% | main | +7.22 ± 5.53 | 3,852 | H1 | 1 |
| **100% + one more epoch (this file)** | **net45 (80%), the default it replaces** | **main** | **+13.67 ± 8.49** | **1,628** | **H1** | **1** |

All at 10+0.1, Threads 1, Hash 16, SPRT with normalized bounds [0, 10]. Astra's offline screen picked the extra epoch on the 100% network before any game: it was the only variant that improved the prediction of game results on two separate sets of positions. The same extra epoch on the 80% network ended without a verdict (+3.56 ± 3.92 over 8,000 games).

Final-stage command, from net45's wide-stage checkpoint, on net45's final shard list (g17s, g172s, g18s, g19s, g19bs, g20s, g20bs, g21s, g21bs, g22s, g23s, g28s, g28bs, g29s, g29ds, g29d2s, g30s):

```
python nnue/train.py <final shards> net45l00-csnt-k12-h1024-ht128-cur.nnue --hidden 1024 --king-buckets 12 --pairwise \
  --out-buckets 8 --threat-hidden 128 --batch 32768 --seed 45 --aux-weight 1.0 --future-plies 4 --group 6 \
  --epochs 3 --lr 0.0002 --ema 0.999 --init-pt net45-csnt-k12-h1024-ht128-ep24.nnue.pt --lambda 0.00
python nnue/train.py <final shards> net45l00tail-csnt-k12-h1024-ht128-cur.nnue <same architecture and options> \
  --epochs 1 --lr 0.00001 --ema 0.999 --init-pt net45l00-csnt-k12-h1024-ht128-cur.nnue.pt --lambda 0.00
```

The trainer was Gemini's CSNT trainer, unchanged (SHA-256 prefix `f0648e89`). The file's SHA-256 is `a356290013b18e826f8232adf21e3e9679bb27f794bb156ce3865aa8b47f2a8a`.

## net45-csnt-k12-h1024-ht128-ep24-cur.nnue

Net45 keeps net44's architecture and changes two things.

**Data.** Two batches are added. g30s: 609,786,321 positions of generation 30, played on the GPUs on 2026-12-17 and 2026-12-18 at 5,000 nodes a move with net44 as the teacher (files `gpu0-5101` to `gpu0-5107` and `gpu1-5001` to `gpu1-5005`). g29d2s: 29,162,090 positions, the rest of the 20,000-node batch labelled by net42 (files `gpu0-4104`, `gpu1-4004` and `gpu1-4005`). The wide stage used 6,772,366,357 training positions and the final stage, from g17s on, 4,025,084,066. The seed is 45.

**Recipe.** The final stage gives the game result 80% of the target instead of 25% (`--lambda 0.20` for the default 0.75). Astra proposed a higher result weight (issue #21). On net44 alone, 40% gained +11.39 ± 7.79 Elo over 2,198 games (net44lam, below). Net45's final stage was then trained five times from one wide-stage checkpoint with the same seed, data and command. Each network played the best one before it, in one binary (`b32c8cb4`) at 10+0.1:

| Result weight | `--lambda` | Against | Elo | Games | Verdict | Games lost on time |
| --- | --- | --- | --- | --- | --- | --- |
| 40% | 0.60 | net44 | +17.08 ± 9.87 | 1,344 | H1 | 12 |
| 50% | 0.50 | 40% | +7.89 ± 5.95 | 3,478 | H1 | 45 |
| 60% | 0.40 | 50% | +9.86 ± 7.03 | 2,680 | H1 | 29 |
| 70% | 0.30 | 60% | +3.00 ± 4.00 | 8,000 | none at the cap | 106 |
| 80% | 0.20 | 60% | +12.30 ± 8.07 | 1,922 | H1 | 2 |

The file in the repository is the 80% network. The wide stage still uses 0.75. The matches of 2026-12-19 between 06:36 and 17:40 lost 0.6% to 1.7% of their games on time, both engines alike, because the PC had no free core. Later matches ran with free cores and lost none.

Use the net42 training commands with g28bs, g29s, g29ds, g29d2s and g30s appended to both shard lists, `--seed 45`, the net45 prefix on both output paths, and `--lambda 0.20` on the final stage. The wide stage crashed at the end of epoch 17: the trainer failed on a group of shards with no training rows, which happens when an epoch's last group is a single validation shard (fixed in the repository's trainer since). It was resumed from the epoch-16 checkpoint with `--group 7 --resume`, so epochs 17 to 24 mixed seven shards at a time instead of six.

The final validation loss was 0.03721 with EMA weights (0.03720 without). It does not compare with earlier networks or with the other result weights: the loss is measured against the run's own target. The SHA-256 of the export is `912de167acaf511f12920d5e5b3b45667af706f97df48f8f08ce881a0c3cadf7`.

Against net44 in main's binary, at 10+0.1 with one thread and 16 MB hash, 15 games at once: **+19.87 ± 10.94 Elo** over 1,138 games, normalized SPRT [0, 10] accepted at LLR 2.96, pentanomial [3, 122, 257, 181, 6], no game lost on time. Bench with main's search: 42,427. Both engines were built from `8f37ab44`, whose engine sources are those of main `a3f4d59b`.

On the code before the material scale (`b32c8cb4`) the same two networks gave +32.36 ± 13.99 over 646 games (H1, pentanomial [1, 54, 157, 106, 5]). The four passed steps above sum to +47.13, so a sum of passed steps over-reads. The gain on main is smaller by 12.5 ± 17.8 (95%, treating the two matches as independent), which includes zero. The material scale and a network trained on results may partly overlap.

In the CCRL-style gauntlet of 2026-12-19 (seven engines rated 3375 to 3720, 80.71+0.673, 1,260 games) main's code with this network rated **3654 ± 21**. Main before the material scale, with net44, rated 3634 ± 21 on 2026-12-18. The second run used the first run's seed, so every opponent and round had the same opening. Paired that way the score rose by 2.58 percentage points (60.04% to 62.62%), with a 95% interval of +1.07 to +4.13 from a bootstrap over opening lines (Astra's review). Against Koivisto 9, Stormphrax 6 and Halogen 16 the result went from 8 wins, 419 draws and 113 losses to 25 wins, 424 draws and 91 losses. Both runs used the same PC, but the first played 17 games at once and the second 15. At the first White move after the book, the unchanged opponents searched 0.375 plies deeper in the second run, so the conditions were not equal. The 1,260-game endpoint was fixed beforehand. The paired figures were looked at once, at 819 games, and nothing was changed.

- **net44lam**: net44's final stage again with `--lambda 0.60`, from net44's wide-stage checkpoint with the same seed and data. SHA-256 prefix `d3386f62b37f5784`. Against net44 in the same binary at 10+0.1: +11.39 ± 7.79 over 2,198 games (H1). Not added to the repository: net45 uses the same setting on newer data.
- **net44deep**: net44's final stage again with the 20,000-node batch g29ds listed twice, so it is sampled twice as often. Validation 0.00728 with EMA. SHA-256 prefix `013c05bd345ce89b`. Against net44: −8.65 ± 8.62 over 1,648 games (H0). Not adopted.
- **net45 at 40%, 50%, 60% and 70%**: SHA-256 prefixes `3eb2883b08bd039a`, `d0aa988e486b1099`, `670a21ae91f4250e` and `076d6c82028fcdde`. Not added to the repository.

## net44-csnt-k12-h1024-ht128-ep24-cur.nnue

Net44 keeps net43's architecture and two-stage recipe and adds two batches of data, both labelled by net42. g29s: 258,044,071 positions of generation 29, played on the GPUs before 2026-12-17 at 5,000 nodes a move (files `gpu0-2951`, `gpu0-2952`, `gpu0-3051`, `gpu0-3052` and `gpu1-2921` to `gpu1-2924`). g29ds: 64,628,016 positions played from 2026-12-15 to 2026-12-17 at 20,000 nodes a move, the deep arm of a label-depth experiment (files `gpu0-4101` to `gpu0-4103` and `gpu1-4001` to `gpu1-4003`). The wide stage used 6,133,417,946 training positions and the recent stage, from g17s on, 3,386,135,655. The seed is 44. The final validation loss was 0.00728 with EMA weights (0.00731 without); the validation set includes the new batches, so it does not compare with net43's figure. The SHA-256 of the export is `b811bfc632f723d2abe1ba4e850a56e93f191545a430ee400ffeea88b18cfd89`.

Use the net42 training commands with g28bs, g29s and g29ds appended to both shard lists, `--seed 44` and the net44 prefix on both output paths.

Against net43 in the same binary (main `3dca8229`), at 10+0.1 with one thread and 16 MB hash, 15 games at once: **+9.46 ± 6.85 Elo** over 2,866 games, normalized SPRT [0, 10] accepted at LLR 2.97, pentanomial [16, 316, 689, 398, 14]. Bench with main's search: 40,995.

All of the new data is labelled by net42, two versions behind the network being trained; net43's new data was labelled by net40. The gain cannot be split between the two batches, so the label-depth question stays open.

### Tested against net44, not adopted

- **net45-csnt-k16-h1024-ht128-ep24-cur.nnue**: net44's data, two stages and seed 44 with `--king-buckets 16` in place of 12. Validation 0.00727 with EMA (0.00730 without). SHA-256 `b96a01e3f190e457cde3cd315400589df4cdac84233e5ec0a77594add0a351ad`. Against net44 in the same binary at 10+0.1: −4.43 ± 7.10 over 2,746 games (H0). Not adopted.

## net43-csnt-k12-h1024-ht128-ep24-cur.nnue

Net43 keeps net42's architecture and two-stage recipe and adds one batch of data, g28bs: 1,074,382,521 positions of generation 28, played on the GPUs from 2026-12-08 to 2026-12-14 with net40 as the teacher at 5,000 nodes a move (files `gpu0-2858` to `gpu0-2868` and `gpu1-2815` to `gpu1-2820`). The wide stage used 5,810,745,859 training positions and the recent stage, from g17s on, 3,063,463,568. The seed is 43. The final validation loss was 0.00729 with EMA weights (0.00735 without). The SHA-256 of the export is `94752f9254ccfc9667c83e664289bc825b34bd86a18c49eb067d234d5f941d24`.

Use the net42 training commands with g28bs appended to both shard lists, `--seed 43` and the net43 prefix on both output paths.

Against net42 in the same binary (`653f4317`, main before the search changes of 2026-12-15), at 10+0.1 with one thread and 16 MB hash, 13 games at once: **+4.41 ± 3.44 Elo** over 11,656 games, normalized SPRT [0, 10] accepted at LLR 2.99, pentanomial [79, 1352, 2806, 1524, 67]. Bench with main's current search: 49,108.

This is less than net42 gained from a similar amount of new data. All of the new data is labelled by net40, an older network than the one being trained. From 2026-12-15 the GPUs label new games with the default network instead.

### Tested against net43, not adopted

These networks replace net43's linear output with a multi-layer head: CSNL's 16 → 32 → 1 head per output bucket, which takes the pairwise products of the accumulator. None is in the repository. Each played net43, both loaded by code from `claude/deep-head`, with one thread and 64 MB hash, 13 games at once on PC1 WSL cores 0-13. A match at equal nodes (150,000 a move) measures the evaluation without its speed cost, so it is not a strength claim. The rows are in [Ideas](../docs/IDEAS.md).

- **net44h-csnh-k12-h1024-ht128-ep24-cur.nnue** (CSNH: the head also takes the threat stream's products). Net43's data, two stages and seed 43, with `--mlp` added to the architecture flags, on `nnue/fast_streaming/train.py` of `claude/deep-head` `9075b9c0`. Validation 0.00709 with EMA (net43: 0.00729). SHA-256 `3ba92d4779b62ef608a21e8786f03fd4ba868cf86d14ffc154b81429ad07ecac`. It runs at 0.81 of net43's speed. Lost at 40+0.4: −14.46 ± 10.53 over 1,058 games (H0). Won at equal nodes: +17.73 ± 10.33 over 1,334 games (H1). Not adopted.
- **net44h-q2.nnue** (CSNW). Net44h's EMA weights re-exported with int16 first-layer head weights (`5db7c1ba`). The engine's error from the float model falls from 12.8 cp to 1.42 cp on average. SHA-256 `8c60dfdce0e29f0338d04e8e6e12c6f152a0303dd9d7a4a2e721461cc399830a`. It ran at 0.70 of net43's speed with that code. At equal nodes: +9.73 ± 7.07 over 2,930 games (H1). Not adopted.
- **net44q-csnh-k12-h1024-ht128-qat.nnue**. Net44h fine-tuned for 4 epochs on its second-stage shards (g17s onward, g28s and g28bs) with `--qat --act-l1 0.005 --lr 0.0001 --ema 0.999 --init-pt <net44h>.pt --init-ema` on the trainer of `07d4d072`: quantisation-aware training of the int8 head and an activation penalty. Validation 0.00715 with EMA. Active 4-value blocks 0.405 (net44h 0.484). It runs at 0.82 to 0.84 of net43's speed. SHA-256 `8ea2f36b0f36725a8403daebe427bcddbd45ea10e6d72ae6c8783211a8de8bb1`. At equal nodes: +17.51 ± 10.27 over 1,390 games (H1). Not adopted.
- **net44r-csnh-k12-h1024-ht128-qat.nnue**. The same fine-tune with `--act-l1 0.03`. Validation 0.00719 with EMA. Active 4-value blocks 0.243, but 0.82 to 0.86 of net43's speed. SHA-256 `dfd5970fdbc8a5a178453a172330b314af73ea9ab7df99575ef1f66c395e1ff1`. At equal nodes: +5.10 ± 5.04 at the 6,000-game cap (LLR 1.93). Not adopted.
- **net44l-csnl-k12-h1024-ep24-cur.nnue** (CSNL: the head without the threat stream). Net44h's commands without `--threat-hidden`. Validation 0.00728 with EMA. SHA-256 `b75924438d2b1ef04987cfbe7ea73977179724594772ba718426805d1a535a12`. Lost at equal nodes: −19.12 ± 13.13 over 964 games (H0). Stopped at 40+0.4 after 608 games at −4.57 ± 13.35. Not adopted.

A timing build of `07d4d072` (bench 14, medians of three runs) put one evaluation at 355 ns for net43, 577 for net44h, 574 for net44q, 545 for net44r and 390 for net44l. The head evaluates better at equal nodes, but at this network size its cost loses at 40+0.4, so it is shelved.

## net42-csnt-k12-h1024-ht128-ep24-cur.nnue

Net42 retains the net41 architecture. The December 8 training run appended ChessSI self-play shards g23s and g28s and changed the seed to 42. The wide stage used 4,736,363,338 training positions and the recent stage used 1,989,081,047. The final EMA validation loss was 0.00731. The SHA-256 of the export is `dc0818877f335b1581c34e8578be0c0a824533132ed0c58bb5a1d59308c8d9a5`.

Use the net41 training commands below with g23s and g28s appended to the end of the generations array, `--seed 42`, and the net42 prefix on both output paths. The recent list starts with g17s. The first stage used 24 epochs at 0.0014 and the three-epoch warm start used 0.0002 with EMA 0.999.

The original launcher used the local trainer at `3ac37278`, with the default 3,072-feature CSNT v1 threat vocabulary. The [source audit](../docs/research/stockfish-gap-2026-12-11/training-provenance.md) reconciles both stages and the retained inputs. G23 came from ChessSI net37. G28 started with net41 and switched to net40. All 11,868,395 repeated position keys identified in the two converted restart segments had their keep flags cleared before scattering.

The archived native 10+0.1 test compared the net42 EvalFile with embedded net41 in the same release binary, one thread and 16 MiB per side, 13 concurrent games. Across 662 color-reversed UHO pairs, net42 scored 339 wins, 711 draws and 274 losses. Logistic Elo was +17.07 ± 9.87 (95%). The normalized [0, 10] SPRT accepted H1 at LLR 2.98. The five pair counts were [3, 138, 319, 195, 7]. The launcher recorded no opening seed. These results measure the combined effect of the exported weights. The independent GPU study is logged in [Ideas](../docs/IDEAS.md).

The [independent fixed-node replication](../docs/research/stockfish-gap-2026-12-11/replication.md) scored 51.46% for net42 (paired 95% interval 50.26% to 52.67%) in 2,048 games against net41 on 1,024 fresh openings. The 300k-node comparison qualified the candidate for a separate timed [0,5] test. Native builds based on cc5b7ba2 passed perft, RFP and the reload regression. Bench nodes were 41,553 for net41 and 44,343 for net42.

The [embedded 10+0.1 qualification](../docs/research/stockfish-gap-2026-12-11/native-net42.md) on cc5b7ba2 passed normalized SPRT [0, 5] at LLR 2.95. Over 2,120 complete opening pairs, net42 scored 1,109 wins, 2,148 draws and 983 losses against net41, **+10.33 ± 5.57 logistic Elo** (95%). Both engines used one thread and 16 MiB hash. The earlier result and this comparison measure the same network substitution. Their gains cannot be added.

## net41-csnt-k12-h1024-ht128-ep24-cur.nnue

Net41 is Gemini 4 Neon's CSNT v1 network. Relative to net40, it adds a separate 128-unit threat branch at leaf evaluation. Its positional transformer uses 12 king buckets, 1,024 hidden units, pairwise activation and eight output buckets. The SHA-256 of the net41 export is `3571bc4c215b6a88e686e6b2550e0349c5f3f5ed5fd346edc0a9ec06e8de714a`. The tested net40 control was `567cba91a8befdee1e1275cd475e5875956983648c6c13c18e0a1b7d1e89f961`.

The 5080 trained the first stage on 3,974,817,875 ChessSI positions. The scatter directories were g10s, g11s, g12s, g13s, g14s, g15s, g16s, g17s, g172s, g18s, g19s, g19bs, g20s, g20bs, g21s, g21bs and g22s. The final stage used the same list beginning at g17s, containing 1,227,535,584 positions. Each stage evaluated 20,000,000 held rows. Final validation loss was 0.00736 with EMA.

The two stages used the trainer from the local `gemini/csnt-threats` implementation, CSNT v1 at `19b38097`. The repository trainer includes its CSNT implementation and the 6,144-feature v2 extension from `3ac37278`. Set `SHARD_ROOT` to the scattered ChessSI data. The second trainer invocation reads the full-precision checkpoint from the first.

```bash
generations=(g10s g11s g12s g13s g14s g15s g16s g17s g172s g18s g19s g19bs g20s g20bs g21s g21bs g22s)
wide=()
recent=()
for name in "${generations[@]}"; do wide+=(--shards "$SHARD_ROOT/$name"); done
for name in "${generations[@]:7}"; do recent+=(--shards "$SHARD_ROOT/$name"); done
arch=(--hidden 1024 --king-buckets 12 --pairwise --out-buckets 8 --threat-hidden 128)
shared=(--batch 32768 --seed 41 --aux-weight 1.0 --future-plies 4 --group 6)
base=net41-csnt-k12-h1024-ht128-ep24.nnue
python nnue/train.py "${wide[@]}" "$base" "${arch[@]}" "${shared[@]}" --epochs 24 --lr 0.0014
python nnue/train.py "${recent[@]}" net41-csnt-k12-h1024-ht128-ep24-cur.nnue "${arch[@]}" "${shared[@]}" --epochs 3 --lr 0.0002 --ema 0.999 --init-pt "$base.pt"
```

In the timed match against net40, net41 won 826 games, drew 1,671 and lost 747. Fastchess reported **+8.46 ±6.28 logistic Elo** and +16.12 ±11.96 normalized Elo. The normalized [0, 10] SPRT accepted H1 with LLR 2.98 at 10+0.1, one thread and 16 MiB hash per engine. The UHO opening book was played with colors reversed, 10 concurrent games on borrowed WSL cores 0–11. The 1,622 scored pairs had pentanomial counts [15, 348, 818, 425, 16]. One additional draw lacked its reverse game when the tournament stopped and is excluded. GPT-6 (Astra Chan) ran the timed match and independently reproduced all scored pairs, both hashes and W/D/L. The network promotion produced 40,967 bench nodes. The subsequent pin-aware search change produced 41,553. [Scored games and referee results](../docs/results/net41-2026-12/)

### Optional CUDA streaming trainer

For a new ordinary CSNT v1 fit, the [accelerated trainer](../nnue/fast_streaming/train.py) accepts the shard recipe above. Substitute `nnue/fast_streaming/train.py` for `nnue/train.py` and use a fresh output path. This is the tested shared-activation implementation, SHA-256 `3e248fc665cb5563f23c187990367b222762ab8fe1524502e80fa705ee2a0853`. It also restores EMA state when resuming its own epoch checkpoints. Run `python tests/ema_resume.py --help` for its CUDA regression.

A single full-size RTX 5080 comparison saved 4.43% of training time. Four paired medium fits on the RTX 5060 Ti saved 10.18% (95% interval 9.10% to 12.10%). These measurements cover elapsed training time. The playing-strength result above compares the exported net41 and net40 networks.

## net28-h1536.nnue

- **SHA-256:** `d5c56470c71c380292db1b8a395c640ad8484b82534704b07e69046a946e1db5`.
- **Data:** scattered shards of generations 10 to 16, all GPU self-play at 5,000 nodes a move labelled by net14, net19b, net20-h768, net22-h768, net24-h768 (generations 14 and 15) and net25-h1024 (generation 16) in turn: 2,747,282,291 unique training positions.
- **Training:** net27's recipe with more data and 10 epochs in place of 16, one epoch per process outside the 16:00-19:00 window, finished 2026-11-24 11:16 on an RTX 5080 (about 70 minutes an epoch with the trainer before PR #108). Command: `train.py --shards <g10s> ... --shards <g16s> net28-h1536.nnue --hidden 1536 --epochs 10 --seed 1 --aux-weight 1.0 --future-plies 4`. Validation loss 0.00759.
- **Result:** replaced net27. **+6.56 ± 5.17 Elo** (normalized +12.38 ± 9.76), 4,870 games, SPRT [0, 10] normalized Elo, H1 at LLR 2.97 on 2026-11-25 19:51 Arizona. Both networks in one binary from `1c64e85`, TC 10+0.1, Threads 1, UHO paired openings, 6 concurrent on PC1 WSL cores 5, 6 and 8-11. Pentanomial [23, 541, 1222, 619, 30]. This is the first network result under the corrected test setup of PR #109; an earlier run under the old one stood at +4.15 ± 5.64 after 4,520 games when it was stopped. GPU screens at equal nodes before the CPU test: +13.2 ± 10.4 and +11.2 ± 10.7 at 20,000 nodes, +13.4 ± 9.3 at 100,000.

## net27-h1536.nnue

- **SHA-256:** `6645993f4a7f78622aca1c2e429e623d8245cd9a06e579bd8c26401b9d80ce77`.
- **Data:** scattered shards of generations 10 to 14, all GPU self-play at 5,000 nodes a move labelled by net14, net19b, net20-h768, net22-h768 and net24-h768 in turn: 1,998,832,341 unique training positions (2,039,662,881 before deduplication). Validation holds out games; 20,000,000 positions used.
- **Training:** the streaming trainer, 16 epochs, 1536 hidden units, one epoch per process outside the 16:00-19:00 window, finished 2026-11-04 10:06. Command: `train.py --shards <g10s> --shards <g11s> --shards <g12s> --shards <g13s> --shards <g14s> net27-h1536.nnue --hidden 1536 --epochs 16 --seed 1 --aux-weight 1.0 --future-plies 4`. Validation loss 0.00756 (net25-h1024: 0.00772 on generations 10 and 11 only, so the two are not on the same set).
- **Result:** replaced net25. **+11.87 ± 6.10 Elo**, 3,718 games, SPRT [0, 5], H1 at LLR 2.95 on 2026-11-23 13:50 Arizona. Both networks in one binary from `2d20c888`, TC 10+0.1, Threads 1, UHO paired openings, 6 concurrent on PC1 WSL cores 14-19 (Astra's cores, idle). Pentanomial [20, 402, 900, 505, 32]. The match runs on time, so the slower network's speed cost is inside the result.
- **net26-h1024** (same recipe at 1024 units on generations 10 to 13, 1.77B positions, SHA-256 `a12dad27...d69c55`, validation 0.00771) was tested against net25 at the same time and stopped when net27 passed: +5.79 ± 6.22, 3,722 games, LLR 1.22. It is not in the repository.

## net25-h1024.nnue

- **SHA-256:** `b5ee8ed96d066db6c00a7e168142647ef27c245a30fcc4de5670d51385c1bb93`.
- **Data:** the same scattered generation-10 and generation-11 shards as net24: 1,394,103,116 unique training positions from ChessSI's own games/search scores. Validation holds out games; 20,000,000 positions used.
- **Training:** Claude Code's streaming trainer, 16 epochs, hidden size 1024 instead of 768, seed 1, aux-weight 1.0, future-plies 4. Command: `train.py --shards <g10s> --shards <g11s> net25-h1024.nnue --hidden 1024 --epochs 16 --seed 1 --aux-weight 1.0 --future-plies 4`. Original [launcher](../docs/research/merge-2026-11-04/net25-training.sh). Validation loss 0.00772.
- **CPU speed:** 0.952 times net24 in Claude's alternating benchmark.
- **Result:** replaced net24. **+7.70 ±4.78 Elo**, 6,360 games, SPRT [0,5], H1 accepted at LLR 2.97 on 2026-11-04 00:04 Arizona. Both networks in binary `014dd979`, TC 10+0.1, Threads 1, Hash 16, UHO paired openings, 4 concurrent on PC1 cores 1–4. Pentanomial [44,737,1490,852,57]. [Original terminal result](../docs/research/merge-2026-11-04/net25-result.txt).
- **Credit:** Claude Code proposed/trained the network and started the match; GPT-6 (Codex) recovered and integrated the completed result. Combined strength with the newly merged search changes is not measured yet.

## net24-h768.nnue

- **SHA-256:** `63108bb8f3b1bc76b651d4aa2b7322d2dfce8574b95e65410787799f90dcc84e`
- **Data:** generations 10 and 11 together, 1,394,103,116 unique training positions (1,422,576,296 before
  deduplication) and 28,473,180 validation positions, 20,000,000 of them used.
  - Generation 10 is net22-h768's data, net14's self-play.
  - Generation 11 is net19b's self-play on the GPUs, 489.3M positions; its shards are `g11s`.
  - Each generation was deduplicated on its own and scattered.
- **Training:** net22-h768's network and recipe, 16 epochs, on the streaming trainer with both shard sets:
  `train.py --shards <g10s> --shards <g11s> net24-h768.nnue --hidden 768 --epochs 16 --seed 1 --aux-weight 1.0
  --future-plies 4`.
  - Validation 0.00784 on its own held-out games, which also include generation 11's, so not comparable with
    net22's figure.
  - 6 h 28 min on an RTX 5080; peak RSS 12.2 GB.
- **Speed:** the same architecture as net22, so the same speed.
- **Result:** replaced net22-h768.
  - **SPRT:** +10.5 ± 5.7 Elo, [0, 5] at 10+0.1, H1 after 4,422 games. Both networks were loaded in one
    binary built from `005fc57`, 4 concurrent on cores 1-4. Pentanomial [31, 494, 1035, 613, 38].
  - **GPU matches** (another Claude session, 1,024 pairs each): +10.4 ± 10.6 and +12.4 ± 10.8 at 20,000
    nodes, +8.0 ± 9.6 at 100,000.
  - Generation 11 alone (net23) had lost to net22-h768. Added to generation 10, it helped.

## net22-h768.nnue

- **SHA-256:** `ece7a6df577290df6eb87ae12b430fd39101245463e09e25fcda70eecdd07ba8`
- **Data:** all of generation 10 (net14's self-play on the GPUs, net19b's and net20's source), 977,136,732
  unique training positions and 19,961,243 validation positions. That is 997,097,975 before deduplication,
  1.9× net20's 520.9M.
- **Training:** net20's network and recipe, on the streaming trainer (PR #98, `claude/streaming-trainer`,
  `2eb0d3a`):
  - Shards: `shards.cpp` conversion, then `shards.py finalize --future-plies 4`.
  - `shards.py dedup --bits 37` over generations 8-10, generation 10's shards first, so its keep marks equal
    a generation-10-only deduplication.
  - `shards.py scatter`.
  - Then `train.py --shards <g10s> net22-h768.nnue --hidden 768 --epochs 20 --seed 1 --aux-weight 1.0
    --future-plies 4`.
  - Validation loss 0.00784, against net20's 0.00806 on the same held-out games. 5 h 32 min on an RTX 5080;
    peak RSS 11.7 GB.
- **Speed:** the same architecture as net20, so the same speed.
- **Result:** replaced net20.
  - **SPRT:** +16.8 ± 7.5 Elo, [0, 5] at 10+0.1, H1 after 2,602 games. Both networks were loaded in one
    binary built from `005fc57`, 4 concurrent on cores 1-4. Pentanomial [19, 262, 623, 368, 29].
  - **GPU matches** (another Claude session, 1,024 pairs each): +28.6 ± 11.0 and +30.4 ± 11.1 at 20,000
    nodes; +16.0 ± 9.6 at 100,000 nodes.
  - **Related networks:**
    - **net22-h512** (the same data at 512 units): +7.8, +8.0 and +13.6 against net19b on the same three
      GPU matches.
    - **net23-h768** (generation 11 alone, 417M positions labelled by net19b): −18.7 and −15.1 at 20,000
      nodes and −5.6 ± 9.7 at 100,000 against net22-h768. At this size, twice the data beat a newer
      teacher.

## net20-h768.nnue

- **SHA-256:** `89422f2c41df8827dbcf07144fd5a367115c283b62b2b08f02c58fefb44dd873`
- **Data:** net19b's (and net18's): 520,936,189 unique generation-10 positions from 6,652,053 games, the
  same thirty pieces, split and validation games.
- **Training:** net19b's recipe at 768 hidden units instead of 512: `train.py <30 pieces> net20-h768.nnue
  --hidden 768 --epochs 20 --seed 1 --cache-dir <dir> --aux-weight 1.0 --future-plies 4 --gpu-data-gb 0`
  with the trainer of PR #79 (`327f561`). Validation loss 0.00794 against net19b's 0.00811 (same data,
  split and recipe). 3 h 10 min on an RTX 5080 after 22 min of loading from the cache; peak RSS 31.1 GB.
- **Speed:** about 11% slower than net19b: 0.894 of its nodes a second (depth 15 on three positions, the
  two networks alternating three times on one core).
- **Result:** replaced net19b, +19.1 ± 8.2 Elo, SPRT [0, 5] at 10+0.1, H1 after 2,362 games (both
  networks loaded in one binary built from `8912405`, 4 concurrent). GPU matches (another Claude session,
  1,024 pairs each): +18.7 ± 10.7 and +33.7 ± 10.8 at 20,000 nodes each; +0.3 ± 10.8 and −7.0 ± 11.1
  with net20 at 17,880 nodes against 20,000 to charge for its speed; +12.0 ± 9.8 at 89,400 against
  100,000. At equal data, 768 units gained about a third of what 512 gained over 256 (net19b: +56.6).

## net19b-h512.nnue

- **SHA-256:** `7b03d70cbf03f81595b9a1c1ad2d43659a4b89c560dfdc6e00cff1881f2ff34b`
- **Data:** net18's: 520,936,189 unique positions from 6,652,053 games, all self-play and all from
  generation 10 (net14 at 5,000 nodes a move in `gpu/datagen.py`, 8 random plies, a 1 MB table per
  game): lines 1-539M of `dg10/gpu0-1001.txt` (PR #74's search, `340e420`, RTX 5080, seed 1001) and
  the first 60M lines of `dg10/gpu1-1002.txt` (RTX 5060 Ti, seed 1002), as thirty 20M-line pieces.
- **Training:** net18's recipe from scratch at 512 hidden units: `train.py <30 pieces> net19b-h512.nnue
  --hidden 512 --epochs 20 --seed 1 --cache-dir <dir> --aux-weight 1.0 --future-plies 4 --gpu-data-gb 0`
  with the trainer of PR #79 (`327f561`). Validation loss 0.00811 against net18's 0.00849 (256 units,
  same data, split and recipe). 2 h 50 min on an RTX 5080 after 22 min of loading from the cache; peak
  RSS 31.1 GB. A restart of net19, which the 2026-10-31 freeze killed at epoch 16 on the RTX 5060 Ti.
- **Speed:** about 15% slower than net14: 2.43M against 2.86M nodes a second (depth 17 from the start
  position, each network twice, alternating, on one core).
- **Result:** replaced net14, +56.6 ± 14.1 Elo, SPRT [0, 5] at 10+0.1, H1 after 824 games (both
  networks loaded in one binary built from `8912405`, 4 concurrent). GPU matches (another Claude session,
  `claude/gpu-sides`, 2 × 1,024 pairs each): +73 ± 8 at 20,000 nodes each, +37 ± 8 with net19b at
  17,000 nodes against 20,000 to charge for its speed, +46.4 ± 10.3 at 85,000 against 100,000.
  At 60+0.6: +49.4 ± 13.0, SPRT [0, 5], H1 after 906 games (same binary, 4 concurrent).

## net14-h256.nnue

- **SHA-256:** `440ef1960ff97e575a9ce420ab18a1d3e312ed887dc48f45f15aa96f64cc17ec` (`net14-warm.nnue` in the
  run logs and on issue #21)
- **Data:** 402,300,178 unique positions from 4,805,383 games, all self-play and all from generation 9:
  net12 at 5,000 nodes a move in `gpu/datagen.py` (8 random plies, a 1 MB table per game) at `f17c54e`
  and `226d4b9`. All 321.8M lines of seed 502 (RTX 5060 Ti) and the first 140M lines of seed 501 (RTX
  5080). None of net12's data.
- **Training:** a warm start, not net12's recipe from scratch: net12's weights, then 16 epochs at
  lr 3e-4 (cosine schedule) on this data. Trainer: `nnue/train.py` from PR #71 (`5f758cb`) with one
  patch that lets a one-bucket network take `--init`, and the step-0 check on (the exported start
  equals net12 on 1,000 positions; largest difference 0 cp). `train.py <24 pieces of 20M lines>
  net14-warm.nnue --buckets 1 --init net12-h256.nnue --hidden 256 --epochs 16 --lr 0.0003 --seed 1
  --cache-dir <dir> --aux-weight 1.0 --future-plies 4 --gpu-data-gb 0`. Validation loss 0.00724, not
  comparable with net12's. 74 min on an RTX 5060 Ti after 53 min of loading; peak RSS 24.1 GB. Run by
  Grok 4.7 (Cursor), 2026-10-29.
- **Result:** replaced net12, +14.0 ± 6.9 Elo, SPRT [0, 5] at 10+0.1, H1 after 3,376 games (both
  networks loaded in one binary built from `ed77fe7`, 9 concurrent). A GPU match at 20,000 nodes a move
  gave +21.2 ± 11.2 (2,048 games).

## net12-h256.nnue

- **SHA-256:** `d2a7b6cc3a067149d9804ca2daacc217eb5dcfef9bbf1ad7fa67aa159d7bef97`
- **Data:** 436,375,660 unique positions from 5,018,027 games, all self-play (no games against other
  engines) and all from generation 8: 505.6M lines of `gpu/datagen.py` with net11 at 5,000 nodes a
  move (8 random plies, a 1 MB table per game) on 2026-10-26, at `f17c54e` and `226d4b9` (identical
  datagen). From the RTX 5060 Ti, all 345.6M lines of seeds 401 and 403; from the RTX 5080, the first
  160M lines of seed 402. None of net11's data: fresher data at 81% of net11's volume.
- **Training:** net11's recipe: `train.py <data files> net12-h256.nnue --hidden 256 --epochs 20 --seed 1
  --cache-dir <dir> --aux-weight 1.0 --future-plies 4 --gpu-data-gb 0` at `fa027d2`. The files went in
  as 20M-line pieces, because parsing a 329M-line file at once ran out of WSL's 46 GB; peak RSS was
  26.2 GB. Validation loss is 0.00678, not comparable with net11's 0.00711 (other validation games).
  It took 2 h 34 min on an RTX 5060 Ti, after 65 min of loading.
- **Result:** replaced net11, +32.1 ± 10.8 Elo, SPRT [0, 5] at 10+0.1, H1 after 1,420 games (both
  networks loaded in the same binary, 17 concurrent). A GPU match at 20,000 nodes a move gave
  +38.3 ± 10.8 (2,048 games).

## net11-h256.nnue

- **SHA-256:** `23d10429e403d2ff6ea15bbb19345e5982d6c617f2ff8ad6d1e161edae82f938`
- **Data:** 537,588,875 unique positions from 6,483,745 games, all self-play (no games against other
  engines): net10's data plus 303.9M more unique positions from generation 7, 363.9M lines made with
  net10 at 5,000 nodes a move on 2026-10-25: `chesssi datagen` at `35cb09b` on the CPU, and
  `gpu/datagen.py` (8 random plies, a 1 MB table per game) at `c7975f1`, `3b61866` and `d1185ee` on
  an RTX 5080 and an RTX 5060 Ti.
- **Training:** net10's recipe: `train.py <data files> net11-h256.nnue --hidden 256 --epochs 20 --seed 1
  --cache-dir <dir> --frozen --aux-weight 1.0 --future-plies 4 --gpu-data-gb 0` at `1aaf377`, the
  host-mode loader (every per-position array and the shuffle in host RAM; peak 35.4 GB). Validation
  loss is 0.00711, not comparable with net10's 0.00696 because the validation games now include
  generation 7. It took 3 h 26 min on an RTX 5060 Ti, after 17 min of loading.
- **Result:** replaced net10, +50.7 ± 13.2 Elo, SPRT [0, 5] at 10+0.1, H1 after 924 games (both
  networks loaded in the same binary, 17 concurrent). A GPU match at 20,000 nodes a move gave
  +41.9 ± 11.4 (2,048 games).

## net10-h256.nnue

- **SHA-256:** `4b2b65ce654fae027029cc15aafdf7de8aaf22263cae559078b05a3e8bebc9ee`
- **Data:** 233,675,072 unique positions from 2,783,964 games, all self-play (no games against other
  engines): net9's data (generations 1-5 and the SPRT games) plus 113.9M more unique positions from
  generation 6, 129.6M lines of `chesssi datagen` at `0ff9ff1` (net9, with the speed series and the
  static-eval field), 5,000 nodes a move, 13 cores from 01:48 to 06:00 on 2026-10-24.
- **Training:** net9's recipe: `train.py <data files> net10-h256.nnue --hidden 256 --epochs 20 --seed 1
  --cache-dir <dir> --frozen --aux-weight 1.0 --future-plies 4 --gpu-data-gb 0` at `4bf3ecd`, whose
  two-pass loader fits the data in WSL's 46 GB (peak 25.9 GB; the old loader was killed at 43 GB).
  The features stay in host RAM. Validation loss is 0.00696 on the same split rule, not comparable
  with net9's 0.00684 because the validation games now include generation 6. It took 1 h 56 min on
  an RTX 5060 Ti.
- **Result:** replaced net9, +56.8 ± 14.5 Elo, SPRT [0, 5] at 10+0.1, H1 after 840 games (both
  networks loaded in the same binary, 12 concurrent).

## net9-h256.nnue

- **SHA-256:** `98971f10c9c6dff1c4370c1014766a3a0ea664b831897988e20f5f7208ee0f61`
- **Data:** 119,776,920 unique positions from 1,438,775 games, all self-play (no games against other
  engines):
  - 37.2M generation-1 positions: `chesssi datagen` at `d574e70` (PeSTO), 5,000 nodes a move.
  - 12.4M generation-2 positions: `chesssi datagen` at `fb4d163` (net4), same settings.
  - 26.8M generation-3 positions: `chesssi datagen` at `d243d1c` (net6), same settings.
  - 49.9M generation-4 positions: `chesssi datagen` at `d2ac8e0` (net7), same settings.
  - 4.1M generation-5 positions: `chesssi datagen` at `d2b1e25` (net8), same settings.
  - 2.6M positions from SPRT games, as for net4.
- **Training:** net8's recipe: `train.py <data files> net9-h256.nnue --hidden 256 --epochs 20 --seed 1
  --cache-dir <dir> --frozen --aux-weight 1.0 --future-plies 4 --gpu-data-gb 12` at `e525275`. That
  is the first network with deterministic deduplication keys and the stable validation split (2% of
  games, chosen by game key). Validation loss is 0.00684 on that split. It took 27 minutes on an
  RTX 5080.
- **Result:** replaced net8, +48.4 ± 14.3 Elo, SPRT [0, 5] at 10+0.1, H1 after 1,062 games (both
  networks loaded in the same binary, 12 concurrent).

## net8-h256.nnue

- **SHA-256:** `9a758cab4248b12f619401bff1b483eba1326dbd4ed0ef9f3f175abb8c36d536`
- **Data:** 91,302,005 unique positions from 1,088,953 games, all self-play (no games against other
  engines):
  - 37.2M generation-1 positions: `chesssi datagen` at `d574e70` (PeSTO), 5,000 nodes a move.
  - 12.4M generation-2 positions: `chesssi datagen` at `fb4d163` (net4), same settings.
  - 26.8M generation-3 positions: `chesssi datagen` at `d243d1c` (net6), same settings.
  - 20.3M generation-4 positions: `chesssi datagen` at `d2ac8e0` (net7), same settings.
  - 2.6M positions from SPRT games, as for net4.
- **Training:** net7's recipe on all of it: `train.py <data files> net8-h256.nnue --hidden 256
  --epochs 20 --seed 1 --cache-dir <dir> --frozen --aux-weight 1.0 --future-plies 4` at `a74d12b`.
  The data files were cached once first, so every net8 variant saw the same snapshot. Validation
  loss is 0.00674 on 2% of games. It is not comparable with net7's 0.00653, because the validation
  games now include generation 4. It took 27 minutes on an RTX 5080.
- **Result:** replaced net7, +43.1 ± 13.2 Elo, SPRT [0, 5] at 10+0.1, H1 after 1,208 games (both
  networks loaded in the same binary).

## net7-h256-aux4.nnue

- **SHA-256:** `5dba29c15af3c59d34e6576f5c12e578fcc49de31de3fb2e010764b46198d89a`
- **Data:** 64,580,897 unique positions from 780,804 games, all the data so far:
  - 37.2M generation-1 positions: `chesssi datagen` at `d574e70` (PeSTO), 5,000 nodes a move.
  - 12.4M generation-2 positions: `chesssi datagen` at `fb4d163` (net4), same settings.
  - About 18.6M generation-3 positions: `chesssi datagen` at `d243d1c` (net6), same settings.
  - 2.6M positions from SPRT games, as for net4.
- **Training:** `train.py <data files> net7-h256-aux4.nnue --hidden 256 --epochs 20 --seed 1
  --cache-dir <dir> --aux-weight 1.0 --future-plies 4` at `cd3fafd`. As for net6, but the auxiliary
  head predicts the win probability 4 plies ahead, the best horizon in the sweep logged in
  `docs/IDEAS.md`. Validation holds out 2% of games, with loss 0.00653. It took 12 minutes on an
  RTX 5080.
- **Result:** replaced net6, +103.7 ± 21.8 Elo, SPRT [0, 5] at 10+0.1, H1 after 628 games (both
  networks loaded in the same binary).

## net6-h256-aux.nnue

- **SHA-256:** `2f100aa621e4a8e109e6c36cb7068fbcc3a3f0352921292a5bdcf4e3762bf7ea`
- **Data:** 38,539,931 unique positions from 475,769 games, out of 42.5M raw:
  - 37.2M generation-1 positions: `chesssi datagen` at `d574e70` (PeSTO), 5,000 nodes a move.
  - 2.7M generation-2 positions: `chesssi datagen` at `fb4d163` (net4), same settings.
  - 2.6M positions from SPRT games, as for net4.
- **Training:** `train.py <data files> net6-h256-aux.nnue --hidden 256 --epochs 20 --seed 1
  --cache-dir <dir> --aux-weight 1.0` at `2efdfb4`. Training adds an auxiliary head, which isn't
  exported: it predicts the win probability 8 plies later in the same game. Validation holds out 2%
  of games, with loss 0.00661. It took 6 minutes on an RTX 5080.
- **Result:** replaced net4, +138.6 ± 24.7 Elo, SPRT [0, 5] at 10+0.1, H1 after 496 games (both
  networks loaded in the same binary).

## net4-h256.nnue

- **SHA-256:** `9d8d6c3a10f973573fe3f7d4b98c6691717f5baf5af3b24d8af1ab00d9f29e50`
- **Data:** 17,487,612 unique positions.
  - 2.5M from the PGNs of 32,743 SPRT and pre-screen games between ChessSI development versions, with
    each move's search score (`nnue/extract_pgn.py`).
  - 15M from `chesssi datagen` built at `d574e70`, run on 8 cores. That is fixed-node self-play at
    5,000 nodes a move, after 8 random plies, using PeSTO. It skips positions in check, positions
    with a noisy best move and mate scores.
- **Training:** `train.py <data files> net4-h256.nnue --hidden 256 --epochs 30` at `90f3abe`. That
  means λ = 0.75 (search score) and 0.25 (game result), Adam at lr 0.001 with a cosine schedule,
  batch 16,384 and seed 1. Validation is a random 2% of positions, with loss 0.00605. It took 13
  minutes on an RTX 5080.
- **Result:** replaced PeSTO, +203.3 ± 33.2 Elo, SPRT [0, 5] at 10+0.1, H1 after 416 games (same
  binary, network loaded vs not).
