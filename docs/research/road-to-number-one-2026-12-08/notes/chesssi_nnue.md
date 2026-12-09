# ChessSI's evaluation network, inference, trainer and data: an exact map

Claude Fable 5.2, 2026-12-08, from `main` `cc5b7ba` (bench 41553). A map, not a roadmap.

How to read it:

- **Code** means read from the source at the cited file and line.
- **Recorded** means a number the repository states (file or commit cited).
- **Measured here** means run for this note on the 4-core cloud Xeon (2.1 GHz, AVX-512 host, built with
  `-march=alderlake`, one pinned core, other agents active on the machine, so timings carry several percent of
  noise). Counts are exact; timings are not the 265K's.
- **Estimate** is marked as such.

## 0. The short version

| Item | Value | Source |
| --- | --- | --- |
| Default network | `nets/net41-csnt-k12-h1024-ht128-ep24-cur.nnue`, format `CSNT`, 19,681,624 bytes | Makefile:24, file |
| Board inputs | 768 piece-square features × 12 king buckets, horizontally mirrored, per perspective | src/nnue.cpp:79-98 |
| First layer | 1,024 int16 units per perspective, updated incrementally in `do_move` | src/nnue.cpp:308-357, src/position.cpp:329 |
| Activation | Pairwise: `clamp(a[i],0,255) * clamp(a[i+512],0,255)`, 512 products per perspective | src/nnue.cpp:756-767 |
| Threat stream | 3,072 features → 128 int16 units per perspective → 64 pairwise products, rebuilt from the board at every evaluation | src/nnue.cpp:607-754 |
| Output | One linear layer over 2 × (512 + 64) = 1,152 products, 8 buckets by piece count | src/nnue.cpp:603-605, 844-845 |
| Training data | 3,974,817,875 positions (stage 1), 1,227,535,584 of them again (stage 2), all self-play at 5,000 nodes | nets/README.md:14 |
| Trainer | `nnue/train.py --shards`, Adam, cosine by epoch, 24 + 3 epochs, batch 32,768 | nets/README.md:18-29 |
| Result | +8.46 ± 6.28 Elo over net40 (3,244 games, 10+0.1) | nets/README.md:31 |
| Share of search time in the network | 53% (measured here, gprof, bench 16); 47% recorded on 2026-11-24 with net27/28 | section 2.6 |

## 1. The default network, exactly

### 1.1 File layout (`CSNT`, little-endian)

Written by `export()` in nnue/train.py:873-898, read by `parse()` in src/nnue.cpp:111-198. Checked here by parsing
the file: the sizes below sum to the file's 19,681,624 bytes and the SHA-256 is the README's `3571bc4c...de714a`.

| Field | Type and count | Bytes | net41's value |
| --- | --- | --- | --- |
| Magic | 4 chars | 4 | `CSNT` |
| hidden, kingBuckets, outBuckets, threatHidden, threatVocab | 5 × int32 | 20 | 1024, 12, 8, 128, 3072 |
| Bucket map | 32 × uint8 | 32 | see 1.3 |
| Feature weights | int16[12 × 768][1024] | 18,874,368 | range −505..505 |
| Feature biases | int16[1024] | 2,048 | range −1414..831 |
| Threat weights | int16[3072][128] | 786,432 | range −505..505 |
| Threat biases | int16[128] | 256 | range −337..563 |
| Output weights | int16[8][1152] | 18,432 | range −127..127 |
| Output biases | int32[8] | 32 | −53, 186, 629, 1436, 2642, 3377, 3757, 2401 |

Measured on the file: 0.22% of feature weights and 0.6% of output weights sit at the clip (±505 = 1.98 × 255, ±127 =
1.98 × 64). 784 of the 3,072 threat rows never left the initialisation range (|w| ≤ 13, random values, not zeros): the
272 rows for squares where the feature cannot occur (pawns on the first and last rank, pieces a pawn cannot
attack), and **all 512 rows whose attacked piece is a king**. A king is attacked only in check, and positions in
check are filtered out of the data (4.3), so those rows are never trained; the engine does evaluate positions in
check (7.9). The output biases, in raw score
units, are −1, +5, +15, +35, +65, +83, +92, +59 from the emptiest bucket to the fullest: a side-to-move bonus that
grows with material.

### 1.2 Board features

`feature()` at src/nnue.cpp:94-98: `bucket * 768 + (piece is the perspective's own ? 0 : 384) + pieceType * 64 +
(square ^ orientation)`.

- Two perspectives. The accumulator holds White's 1,024 units, then Black's (src/nnue.h:13-14).
- `orientation` (src/nnue.cpp:79-82) is 0 for White and 56 for Black (ranks flipped), XOR 7 (files flipped) while
  that perspective's own king stands on files e-h. So each side always sees its own king on files a-d.
- The king bucket is looked up from the perspective's own king square after both flips (src/nnue.cpp:84-92).
- No other inputs: no castling rights, no en-passant square, no fifty-move counter, no side-to-move input (the side
  to move decides which perspective goes first into the output layer).

### 1.3 King buckets (12)

`KING_BUCKET_MAPS[12]` in nnue/train.py:71-80, stored in the file header; verified equal in net40 and net41. Index is
`rank * 4 + file` of the mirrored king square (files a-d only).

| Own king's rank | a (or h) | b (or g) | c (or f) | d (or e) |
| --- | --- | --- | --- | --- |
| 1 | 0 | 1 | 2 | 3 |
| 2 | 4 | 5 | 6 | 7 |
| 3 and 4 | 8 | 8 | 9 | 9 |
| 5 to 8 | 10 | 10 | 11 | 11 |

Every square of ranks 1 and 2 has its own bucket, so every king move on its first two ranks changes the bucket (see
2.3). The trainer also has 8- and 16-bucket maps (nnue/train.py:60-91). No test of 8 or 16 against 12 is recorded.

### 1.4 Hidden layer and pairwise activation

- 1,024 units per perspective, int16, scale QA = 255 (src/nnue.cpp:44).
- Pairwise (src/nnue.cpp:756-767): unit `i` of the first 512 is clamped to [0, 255] and multiplied by the clamped
  unit `i + 512`. 512 products per perspective, side to move first.
- The products are not stored as bytes. The output layer multiplies them straight into an int32 sum:
  `(v0 * w)` as int16 (|w| ≤ 128 is checked at load, src/nnue.cpp:191-193), then `madd` with `v1`.

### 1.5 The threat stream

A second, separate feature transformer, computed only when the position is evaluated (the engine comment calls it
"leaf-only", src/nnue.cpp:607).

- **Vocabulary 3,072 = 4 threat types × 2 sides × 6 piece types × 64 squares.** Index
  (src/nnue.cpp:681-682, same formula in nnue/csnt.py:381-382):
  `((type * 2 + side) * 6 + pieceType) * 64 + (square ^ orientation)`.
  - `side` is 0 when the attacked piece belongs to the perspective, 1 when it is the opponent's.
  - `pieceType` is the type of the piece that is attacked (the king counts: a checked king is a feature).
  - `orientation` is the board stream's rank flip and file mirror. The threat stream has **no king buckets**.
- **The four types** (src/nnue.cpp:640-644). A feature is on for a piece standing on a square that is:

  | Type | Meaning |
  | --- | --- |
  | 0 | attacked by an enemy pawn |
  | 1 | attacked by an enemy knight or bishop |
  | 2 | attacked by an enemy rook or queen |
  | 3 | "hanging": attacked by any enemy piece (king included) and defended by none of its own |

  Attacks come from the magic-bitboard tables with the full occupancy: no x-rays, no pins. The feature does not say
  which piece attacks or from where.
- **At most 32 features** per position (`tCnt < 32`, src/nnue.cpp:675-678), taken in the order hanging, pawn, minor,
  major, White's pieces before Black's. The trainer truncates the same way (nnue/csnt.py:372-385). Measured here:
  6.5 active features per evaluation on bench 13, and the cap was hit in 5 of 1,788,777 evaluations. The repository
  records 7.4 per position (docs/IDEAS.md:132).
- **128 units per perspective**, int16, scale 255, bias plus the sum of the active rows, then the same pairwise
  activation: 64 products per perspective.
- **How it joins the output:** each perspective's 64 threat products are appended to its 512 board products. An
  output bucket's weight row is `[stm board 512 | stm threat 64 | other board 512 | other threat 64]`
  (`halfTotal = 576`, src/nnue.cpp:602).
- A second vocabulary, 6,144 features (v2: adds "attacked by a strictly lower-valued piece", passed pawn, contested,
  pawn-defended), is supported by the loader, the trainer and the GPU kernel (src/nnue.cpp:645-665). No match
  result for a v2 network is recorded.

### 1.6 Output buckets

`ob = clamp((popcount(all pieces) − 2) / 4, 0, 7)` (src/nnue.cpp:603-604; trainer: nnue/csnt.py:88-93).

| Bucket | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Pieces on the board (kings included) | 2-5 | 6-9 | 10-13 | 14-17 | 18-21 | 22-25 | 26-29 | 30-32 |
| Share of fresh self-play positions (measured here, 30,513 positions) | 12.6% | 15.3% | 11.5% | 11.1% | 10.7% | 10.5% | 13.1% | 15.2% |

### 1.7 Quantisation and the final score

| Quantity | Scale |
| --- | --- |
| Feature and threat weights and biases | × QA = 255, int16 |
| Output weights | × QB = 64, int16, must fit ±128 |
| Output bias | × QA × QB = 16,320, int32 |
| Sum of products | carries 255 × 255 × 64 |

`sum = sum / 255 + outBias[ob]; return sum * 400 / (255 * 64);` (src/nnue.cpp:844-845), with C++ truncating
division. The result is the internal score, in the units the search uses everywhere. It is **not** centipawns:
`NormalizeScore = 337` (src/types.h:47-50) is the internal score at which the side ahead won half its self-play
games, measured with net27-h1536 on generation 17. Only UCI output divides by it (`score * 100 / 337`,
src/search.cpp:794). The search adds correction history to the raw value (src/search.cpp:339-347). There is no
scaling by the fifty-move counter or by material, and no eval cache or TT-stored static eval.

The trainer's scale is `SCALE = 400` with a plain sigmoid: win probability = sigmoid(internal score / 400).

### 1.8 The formats the loader accepts

All in one `parse()` (src/nnue.cpp:111-198). Results are logistic Elo at 10+0.1 unless marked.

| Magic | What it adds | Default networks | Result recorded |
| --- | --- | --- | --- |
| `CSNN` | (768 → H) × 2 → SCReLU → 1 | net4 … net28 (H 256 → 1536) | net28-h1536: +6.56 ± 5.17 over net27 |
| `CSNM` | + horizontal mirroring | none | None. Engine, trainer and GPU support merged 2026-11-25/26 "Elo: untested" (aedeb2a, c79324b). An older, different idea (random a↔h flips of castling-free positions in training) failed at −18.2 ± 9.2 |
| `CSNK` | + king buckets (SCReLU, one output) | none | None recorded for king buckets alone |
| `CSNO` | + pairwise activation and output buckets | net31 (two), net34, net36, net40 | see below |
| `CSNL` | CSNO's first layer, then a head: pairwise products as uint8 (`>> 9`) → 16 (int8 weights × 64, sparse, `vpdpbusd`) → SCReLU on 15 + 1 linear skip → 32 (float) → SCReLU → 1 | none | **None.** The loader (d3dd6b3, dae6445) and `nnue/fast_streaming/train.py --mlp` exist; no network, match or log row. `check_inference.py` has no CSNL reference |
| `CSNT` | CSNO + the threat stream (v1 3,072 or v2 6,144 features) | net41 (v1) | +8.46 ± 6.28 over net40 |

The CSNO line, from the commits (the Elo is each network against the previous default):

| Date | Network | Result | Games | Commit |
| --- | --- | --- | --- | --- |
| 2026-11-29 | net31k12p-ob8-h1536-cur (12 buckets, pairwise, 8 output buckets, H 1536) vs net28 | ≈ +15.3 ± 9.4 (normalized +27.8 ± 17.1) | 1,586 | 8b89c11 |
| 2026-11-29 | net31k12p-ob8-h1024-cur (the same at H 1024) vs the 1536 one | ≈ +5.6 ± 4.6 (normalized +10.3 ± 8.3) | 6,768 | 13cc7c2 |
| 2026-11-30 | net34-csno-k12-h1024-ep16-cur | +10.2 ± 7.4 | 2,714 | 2bdf117 |
| 2026-11-30 | net36-csno-k12-h1024-ep24-cur | +16.2 ± 9.7 | 1,458 | 79e8eab |
| 2026-12-01 | net40-csno-k12-h1024-ep24-cur | +6.4 ± 5.1 | 5,466 | 661471d |
| 2026-12-02 | net41-csnt-k12-h1024-ht128-ep24-cur | +8.46 ± 6.28 | 3,244 | 573d82b |
| 2026-12-06 | The whole line (net41, looser LMR, negative singular extension, pin-aware SEE) vs the net28 `main` | +51.26 ± 17.32 | 396 | docs/IDEAS.md:130 |

Earlier facts that bear on the architecture: eight output buckets alone, on a 256-unit SCReLU network, were level
twice (−0.7 ± 14.7 at 64.6M positions, −0.5 ± 2.8 over 21,824 games at 537.6M; docs/IDEAS.md:44, 68). The 1,024-unit
pairwise network beat the 1,536-unit one in timed games.

## 2. The inference path

### 2.1 Accumulators per ply

- `Position` owns `accStack`, a `std::vector<int16_t>` of frames of 2 × H values (4,096 bytes at H = 1024), 256
  frames allocated at `set()` (1 MB per `Position`), doubled if a line goes deeper (src/position.h:67-73,
  src/position.cpp:147-156, 170-187).
- `set()` does a full refresh of both halves from the board (`refresh_half`, src/nnue.cpp:240-253), not through the
  cache.
- **Updates are eager, in `do_move`, for both perspectives** (src/position.cpp:329 → `push_accumulator` →
  `NNUE::apply`). `apply_rows<A,S>` writes `acc = prev + adds − subs` in one pass per perspective, with the add and
  sub counts known at compile time: (1,1) quiet move or promotion, (1,2) capture, (2,2) castling
  (src/nnue.cpp:308-357).
- `undo_move` pops the frame (src/position.cpp:361-362). `do_null_move` pushes nothing: the child shares its
  parent's frame (src/position.cpp:366-380).
- A stale-network guard: each `Position` remembers the network generation its frames belong to, and
  `accumulator()` returns null after an `EvalFile` reload, in which case `evaluate` refreshes into a temporary
  vector (src/position.cpp:160-164, src/nnue.cpp:404-410).

### 2.2 Rejected moves

`do_move` tests legality before the update (src/position.cpp:326-329). An illegal move only reserves its frame;
nothing is computed. Recorded: 23% of updates had been for rejected moves, and skipping them gave +4.85% and +4.35%
nps and +4.8 ± 3.4 Elo (docs/IDEAS.md:92). Measured here on bench 16: 9,088,486 `do_move` calls, 6,888,556
updates, so 24.2% rejected.

### 2.3 King moves: a Finny refresh cache exists

- `reoriented()` (src/nnue.cpp:296-306) is true for a perspective when its own king crossed the d/e line or changed
  king bucket. That perspective's half is then rebuilt by `rebuild_half`; the other perspective is updated
  incrementally as usual (src/nnue.cpp:325-330).
- `rebuild_half` (src/nnue.cpp:267-294) is a **Finny table**: per thread (`thread_local`), one entry per
  [perspective][file flip][king bucket] (2 × 2 × 12 = 48 entries of 1,024 int16 plus 12 piece bitboards). It diffs
  the entry's bitboards against the board, adds and removes only the rows that differ, then copies the entry out.
  Added in c02e3d4 (2026-11-25).
- Castling always rebuilds the castling side's half: queenside crosses the d/e line, kingside changes bucket
  (e1 is bucket 3, g1 is bucket 1).
- Recorded for a mirrored network without king buckets (c02e3d4): 1.6% of updates rebuilt a half, 6.2 rows per
  rebuild against about 30, rebuilds from scratch cost 4.6% of search time and the cache made it 1.022 times
  faster.
- **Measured here with net41 (12 buckets), bench 16:** 715,913 rebuilds in 6,888,556 updates, so **10.4% of legal
  moves rebuild one half**, 5.7 rows per rebuild. In the profile `rebuild_half` takes 7.4% of search time against
  19.8% for all ordinary updates: a rebuild costs roughly 3.6 times an ordinary two-perspective update (642 ns
  against 179 ns per call on this machine, by profile self-time).

### 2.4 Not lazy

There is no deferred update. Measured here (a flag per frame, bench 16): of 6,888,556 computed updates, 438,976
(**6.4%**) were never needed, neither evaluated nor an ancestor of an evaluated position. The search evaluates
0.90 positions per node, so a lazy scheme has little to skip in this search as it stands. 7.5% of evaluations
(498,115) read an accumulator that had already been evaluated: the child of a null move (same board, other side
to move) or a singular re-search of the same node.

### 2.5 SIMD and alignment

| Path | Where | Notes |
| --- | --- | --- |
| Accumulator update | `apply_rows`, src/nnue.cpp:310-320 | Plain C++ with compile-time add/sub counts; GCC auto-vectorizes it. The hidden size is a run-time value |
| Output layer, AVX2 | src/nnue.cpp:756-815 | `vpmullw` then `vpmaddwd`, four independent accumulators per 128-value block |
| Output layer, AVX-VNNI | the same, `#if defined(__AVXVNNI__)` | `vpdpwssd` replaces `vpmaddwd` + `vpaddd` (and `vpdpbusd` in the CSNL head) |
| Threat stream, AVX2 | src/nnue.cpp:666-716 | Special case for 128 units: eight ymm registers per perspective held across all rows |
| AVX-512 | **none** | No `__m512` or `__AVX512` anywhere in `src/`. Irrelevant on the 265K |
| Scalar fallback | every path | Used on non-AVX2 builds and ARM |

Alignment: the network's arrays and the accumulator stack are `std::vector<int16_t>` with the default allocator,
and every load is unaligned (`loadu`). The embedded network is placed with `.balign 64` (src/nnue.cpp:28) but is
then copied into vectors by `parse()`, so that alignment is lost. **Measured here:** `ftWeights.data() % 64 = 16`,
`threatWeights % 64 = 16`, `accStack % 64 = 16` in the search (glibc's large allocations start 16 bytes into a
page). Each 2,048-byte feature row and each accumulator half therefore starts 16 bytes into a cache line, and
every second 32-byte load or store straddles two lines. A throwaway build with a 64-byte-aligned allocator for the
weights, the accumulator stack and the refresh cache searched the same nodes (5,407,142 on bench 15) at a median
**1.038 times** the nps over 16 alternating pairs (range 0.996 to 1.171, 15 of 16 pairs above 1). That is this
Xeon, not the 265K.

### 2.6 What an evaluation costs

**The threat stream is rebuilt from scratch at every evaluation** (src/nnue.cpp:607-754): pawn attacks by shifts, a
magic lookup for every bishop, rook and queen of both sides, eight masks, then 2 × 128 int16 added per active
feature for each perspective, then 2 × 64 more pairwise products in the output layer. Nothing is cached between
evaluations and nothing is incremental.

Recorded in the repository:

| Fact | Value | Where |
| --- | --- | --- |
| Threat stream cost | "~35 ns, zero do_move overhead" | comment, src/nnue.cpp:607 |
| Network's share of bench time | about 47% (accumulator update and evaluation; net27/28, 1,536 units) | docs/IDEAS.md:114 |
| Evaluation cache (2^15 to 2^18 entries) | only 14% of evaluations hit; 0.90 to 0.95 times the speed | docs/IDEAS.md:131 |
| Incremental threat stream | exact, but 0.89 to 0.94 times the speed: 7.4 features per position, 42% of evaluations could reuse with 1.9 changed rows | docs/IDEAS.md:132 |
| Static eval stored in the TT | could skip only 6.1% of bench evaluations; quiescence makes half of them and never probes the TT | docs/IDEAS.md:303-305 |
| Hand-vectorized output layer | +18% nps (2026-10-24); four accumulators +9.0% and +5.2% (2026-11-02) | docs/IDEAS.md:52, 91 |
| Width against speed | net19b-h512 2.43M nps against net14-h256 2.86M (one 265K core, depth 17); net20-h768 0.894 of net19b; net25-h1024 0.952 of net24-h768 | nets/README.md |
| PGO and LTO | within noise | docs/IDEAS.md:114 |
| net41 against net40 in nodes per second | **not recorded** | |

Measured here (net41, `-march=alderlake`, one core):

| Measurement | Result |
| --- | --- |
| Speed of the baseline binary | bench 13: 1.08M nps (1,971,785 nodes); bench 15: 1.08M to 1.21M nps over 22 runs (5,407,142 nodes) |
| gprof, bench 16 (7,383,641 nodes), share of search time excluding start-up | `NNUE::evaluate` 26.0%, incremental updates 19.8%, `rebuild_half` 7.4%, `reoriented` 0.3%: **53.5% in the network** |
| Calls per node | 0.90 evaluations, 0.93 accumulator updates, 0.10 half rebuilds |
| `evaluate()` on 4,986 self-play positions, accumulator warm, best of 12 passes | net41 **110 ns**, net40 **67 ns**: the threat stream and its 128 extra output inputs are 43 ns, 39% of net41's evaluation |
| Evaluations of positions in check | 1.15% (56,040 of 4,887,460, bench 15); see 7.9 |

So on this machine the threat stream is roughly 10% of search time (39% of the 26%), the board output layer about
16%, and accumulator maintenance about 27%.

## 3. The trainer

### 3.1 The recipe that produced net41 (nets/README.md:10-31)

Two runs of `nnue/train.py --shards` on the RTX 5080. The file in `nets/` was produced by a local trainer
(`gemini/csnt-threats` at `19b38097`, not in the repository); `nnue/train.py` is a port of it (647c0c6) that was
checked to export byte-identical networks at initialisation, and the recorded recipe is written for the port:

```bash
arch=(--hidden 1024 --king-buckets 12 --pairwise --out-buckets 8 --threat-hidden 128)
shared=(--batch 32768 --seed 41 --aux-weight 1.0 --future-plies 4 --group 6)
python nnue/train.py <g10s … g22s, 17 directories> base.nnue  "${arch[@]}" "${shared[@]}" --epochs 24 --lr 0.0014
python nnue/train.py <g17s … g22s, 10 directories> final.nnue "${arch[@]}" "${shared[@]}" --epochs 3 --lr 0.0002 \
       --ema 0.999 --init-pt base.nnue.pt
```

| Setting | Stage 1 | Stage 2 ("cur") |
| --- | --- | --- |
| Data | 3,974,817,875 positions: g10s … g16s, g17s, g172s, g18s, g19s, g19bs, g20s, g20bs, g21s, g21bs, g22s | 1,227,535,584 positions: the same list from g17s on |
| Epochs | 24 | 3 |
| Batch | 32,768 (121,302 steps an epoch) | 32,768 (37,461 steps an epoch) |
| Optimizer | `torch.optim.Adam`, default betas and eps, no weight decay, fused (nnue/train.py:1007) | the same, **fresh** optimizer state: `--init-pt` loads only the weights (nnue/train.py:1028-1031) |
| Learning rate | 0.0014, `CosineAnnealingLR(T_max=24)` stepped **once per epoch** (nnue/train.py:1008, 1128): constant within an epoch, 0.0014 in epoch 1, 6.0e-6 in epoch 24. No warm-up | 0.0002, 0.00015, 0.00005 for the three epochs |
| EMA | off | 0.999 per step (a horizon of about 1,000 steps, 33M positions); the final export is the EMA or the raw weights, whichever has the lower validation loss (nnue/train.py:1142-1153) |
| Position visits | 95.4 billion | 3.7 billion |
| Validation | 20,000,000 held rows | 20,000,000 held rows; final loss 0.00736 "with EMA" |

Common to both stages:

- **Loss** (nnue/train.py:1044, 1058-1061, 1118): `MSE(sigmoid(out), target) + 1.0 × MSE(sigmoid(aux), future)`.
  - `target = 0.75 × sigmoid(score / 400) + 0.25 × result`, both from the side to move. λ = 0.75 is the default and
    is constant; there is no schedule. Recorded: λ = 1.0 lost 80.4 ± 18.7, λ = 0.6 was level (docs/IDEAS.md:40, 43).
  - `aux` is a training-only linear head on the same 1,152 products with its own 8 buckets (nnue/train.py:779). Its
    target `future` is the sigmoid of the search score of the first recorded position at least 4 plies later in the
    same game, or the game result if the game ends first (`per_file`, nnue/train.py:317-336). It is dropped at
    export. Recorded: against no-head controls the head was worth +53.2 ± 15.6 and +34.6 ± 12.2 on 256-unit
    networks with 38M to 47M positions (docs/IDEAS.md:36-37), and a head predicting the position's own score did
    as well as the 4-ply one in validation loss (docs/IDEAS.md:541-548). No test of the head on a network larger
    than 256 units or on more than 65M positions is recorded; every recipe since net7 uses weight 1.0 and 4 plies.
- **Factorised first layer** (nnue/train.py:751-758, 812): a shared 768 × 1024 table plus a zero-initialised
  12 × 768 × 1024 residual per bucket, summed before the transform and folded into one table at export. The threat
  table is not factorised.
- **Initialisation:** uniform ±0.05 for the shared board table and the threat table, zeros for the residuals and
  biases, PyTorch's default for the linear heads.
- **Clipping after every step** (`Net.clip`, nnue/train.py:850-871): the folded board weights, the threat weights
  and the output weights are clamped to ±1.98. That keeps 32 rows plus a bias inside int16 and the output weights
  inside ±128.
- **No quantisation-aware step.** Training is float32 (TF32 allowed, half-precision storage of pre-activations in
  the CUDA kernel); the export rounds once (nnue/train.py:873-898). `check_inference.py` compares the engine with
  an integer reference on real positions.
- **Custom CUDA kernels** (nnue/csnt.py): bitboard decode with mirroring, buckets and output bucket; the threat
  features; the sparse first layer with pairwise activation forward and backward; the factorised clip.
- **Shuffling:** each epoch a new random order of shards, `--group 6` shards at a time; each chunk of 256 batches
  (8.4M rows) takes the same fraction of each of the six shards and is permuted on the GPU
  (`training_blocks`, nnue/csnt.py:477-523). The shards themselves are uniform samples (`shards.py scatter`).
- **Validation** (nnue/train.py:960-990): game-level holdout, a game is held out when the key of its first recorded
  position is ≡ 0 mod 50 (2% of games, the same games from one network to the next). The trainer uses **the first
  20,000,000 held rows in manifest order**, which are the first listed directory's (see 7.4).
- After every epoch the network is exported as `<out>.eNN` and the state saved to `<out>.pt` for `--resume`.

### 3.2 What the streaming trainer and `nnue/fast_streaming` do

- `train.py` without `--shards` is the old in-memory trainer: text files parsed and cached as `.npz`, exact
  deduplication, positions kept in 24 bytes each. It also has the training-only policy head and teacher head.
  It cannot train CSNT.
- `train.py --shards` (72c303e, 2026-11-01) streams binary shards from disk, so the data can exceed RAM.
- `nnue/fast_streaming/train.py` (81e4b9a) is a second copy of the whole trainer, 1,889 lines against 1,343. The
  differences: one kernel writes the board and threat transforms straight into the head's input
  (`SharedPairwiseFT`), asynchronous host-to-GPU copies on their own CUDA stream, EMA saved in checkpoints, the
  `--mlp` head that exports CSNL, and two options that read a `.teacher` shard column (`--teacher-col-weight`,
  `--teacher-blend`). Nothing in the repository writes a `.teacher` column.

### 3.3 Training speed

| Fact | Value | Where |
| --- | --- | --- |
| net22-h768, 977M positions, 20 epochs | 5 h 32 min on the RTX 5080 (16.6 min an epoch, 0.98M positions/s) | nets/README.md:99 |
| net24-h768, 1.394B, 16 epochs | 6 h 28 min on the 5080 (24 min an epoch) | nets/README.md:76 |
| net28-h1536, 2.747B | about 70 minutes an epoch on the 5080, with the trainer before PR #108 | nets/README.md:43 |
| Dense first layer (PR #108), RTX 5060 Ti | 1.11M positions/s at 1536 units, 1.58M at 1024, 1.94M at 768 (2.5 to 2.7 times the old path) | commit 93a2f61 |
| Sparse CUDA first layer with king buckets | "~2.8M pos/s on RTX 5080" | docstring, nnue/train.py:560-561 |
| `fast_streaming` against `train.py` | 4.43% less time on the 5080 (one full-size run); 10.18% less on the 5060 Ti (four paired medium fits, 95% interval 9.10% to 12.10%) | nets/README.md:37 |
| net41's own time per epoch, on either GPU | **not recorded** | |

Estimate only: at 2.8M positions a second, a 3.97-billion-position epoch is about 24 minutes and stage 1 about 9.5
hours on the 5080; the threat stream and the larger batch move that either way.

## 4. Data

### 4.1 Generations

All self-play, one network against itself, 8 random opening plies, a fixed node count.

| Generation | Labelled by | Nodes a move | Made with | Unique training positions | Source |
| --- | --- | --- | --- | --- | --- |
| 1 to 6 | PeSTO, net4, net6, net7, net8, net9 | 5,000 | `chesssi datagen` on the CPU | 233.7M in all (with 2.6M from SPRT games) | nets/README.md, net10 |
| 7 | net10 (256) | 5,000 | CPU and both GPUs | 303.9M | net11 |
| 8 | net11 (256) | 5,000 | GPUs | 436.4M | net12 |
| 9 | net12 (256) | 5,000 | GPUs | 402.3M | net14 |
| **10** | net14 (256) | 5,000 | GPUs, PR #74's search (`340e420`) | 977,136,732 | net22 |
| **11** | net19b (512) | 5,000 | GPUs | 416,966,384 | net24 minus net22 |
| **12, 13, 14** | net20-h768, net22-h768, net24-h768 | 5,000 | GPUs | 604,729,225 together (12 and 13 about 0.38B) | net27 minus net24 |
| **15, 16** | net24-h768, net25-h1024 | 5,000 | GPUs | 748,449,950 together | net28 minus net27 |
| **17** | net27-h1536 | 5,000 | GPU port of `main` `005fc57` | not recorded alone (its first 421.7M lines gave 371.6M rows) | label-depth README |
| **172** | net27-h1536 | **20,000** (inferred: the README names the two experiment shard sets `g171s` and `g172s` without saying which arm is which; arm B, the second, is the 20,000-node one) | RTX 5080, same search | 96,887,626 if it is arm B (371,556,289 if arm A) | label-depth README |
| **18, 19, 19b, 20, 20b, 21, 21b, 22** | **not recorded** | not recorded (5,000 assumed) | not recorded | 17 through 22 together: 1,227,535,584 | nets/README.md:14 |
| 25, 26 | not recorded | | | exist on the owner's machine (647c0c6, tests/ema_resume.py) and are in no recorded recipe | |

Bold generations are net41's training set. Generations 1 to 9 are in no network since net21.

- The sum checks: 2,747,282,291 (generations 10 to 16, net28's set) + 1,227,535,584 = 3,974,817,875.
- **A quarter of net41's training positions (generation 10) carry labels from net14**, a 256-unit network, and
  half (generations 10 to 14, 1,998,832,341 positions) come from networks of 768 units or fewer; generation 15
  (net24-h768) adds to that. Net41 is the product of about +190 Elo of
  network steps beyond net14, plus the search changes since.
- Scores are stored in each generation's own network scale. Nothing rescales them (recorded: net21's large evals
  came out about 85% of net19b's, docs/IDEAS.md:85).

### 4.2 The game loop (src/datagen.cpp, ported line for line in gpu/datagen.cu)

| Item | Value | Code |
| --- | --- | --- |
| Opening | 8 uniformly random legal plies from the start position; no book, no eval filter on the result | src/datagen.cpp:47-54 |
| Search | `limits.nodes = 5000`, one thread, the engine's normal search | src/datagen.cpp:63-67 |
| Node limit | **hard**, tested every 1,024 nodes: the search stops at 5,120 nodes and the label is the last **completed** iteration's score and move | src/search.cpp:233-244, 916-925 |
| Hash | CPU: the default 16 MB, cleared per game with `Search::clear()`. GPU: 1 MB per game (`TT_BITS` 16) plus the correction and continuation tables, cleared per game | src/uci.cpp:22, gpu/datagen.cu:37-39 |
| Win adjudication | the score ≥ 2,500 internal units (742 centipawns after normalisation) for the same side on 6 plies in a row | src/datagen.cpp:16-17, 72-81 |
| Draws | fifty-move rule or **any** repetition since the last irreversible move (`is_draw`), stalemate, 400 plies. No draw adjudication by score, no insufficient-material rule | src/datagen.cpp:57-61, src/position.cpp:387-397 |
| Output | one text line per position: FEN, search score, game result and static eval, separated by vertical bars, all White-relative; 71 bytes a line (measured) | src/datagen.cpp:106 |

Measured here (356 games with net41 and `main`'s search, 30,513 positions; a small sample):

| Quantity | Value |
| --- | --- |
| Positions written per game | 85.7 (75% of the searched plies) |
| Nodes per search | 5,118 used; **3,224 (63%) when the last completed iteration ended**. 37% of the nodes go to an unfinished iteration whose result is discarded (it still fills the TT for the next move) |
| Depth of the label | 7: 21.5%, 8: 44.0%, 9: 21.3%, 10+: 6.4%, 6 or less: 6.6% |
| Results | White wins 149 (41.9%), draws 132 (37.1%), Black wins 75 (21.1%) |
| \|search score\| at a game's first recorded position | median 174; above 337 (one pawn): 29.2%; above 674: 15.7%; above 1,000: 11.5% |
| \|score\| over all positions | median 307; above 1,000: 22.1%; above 2,500: 3.1% |
| Target saturation | 10.2% of positions have sigmoid(score / 400) outside [0.01, 0.99] |
| \|search score − static eval\| | mean 153, median 73 |
| Speed | 191 positions a second on one core of this Xeon |

### 4.3 Filters

| Stage | Filter | Code |
| --- | --- | --- |
| Generation | a position is written only if the side to move is **not in check**, the **best move is not a capture, en-passant or promotion**, and the score is **not a mate score** | src/datagen.cpp:37-39, 69-70 |
| Shard conversion | malformed lines only | nnue/shards.cpp |
| Deduplication | the first occurrence of each position key (board, side, castling, en passant) is kept | nnue/shards.py:85-103 |
| Training | **none**: no filter on ply, score size, piece count, score-against-result disagreement or static-against-search disagreement | nnue/train.py:941-953 |

The static eval is recorded as a fourth field and is never read by the trainer (nnue/train.py:248).

### 4.4 Deduplication

- In-memory trainer: exact, over everything loaded (`first_occurrences`).
- Shards: `shards.py dedup --bits 36` marks keys in a 2^36-bit array, exact within a shard and with a small
  false-positive rate across shards (it drops a few unique positions). Recorded: net22 used `--bits 37` over
  generations 8 to 10.
- "Each generation was deduplicated on its own and scattered" (nets/README.md:70). So a position that occurs in two
  generations is kept in both, with each teacher's label.
- Recorded rates: generation 10, 997,097,975 → 977,136,732 training plus 19,961,243 validation rows (2.0% removed);
  generations 10 to 14, 2,039,662,881 → 1,998,832,341 (2.0%); generations 1 to 3, 10.2%.

### 4.5 The shard format (nnue/shards.py:1-23)

One headerless little-endian column file per field, 8,000,000 positions a shard by default, whole games per shard
before scattering, and a text manifest per data file.

| Column | Type | From | Kept by `scatter` |
| --- | --- | --- | --- |
| `.occ` | u64 occupancy | shards.cpp | yes |
| `.pcs` | 16 bytes, a 4-bit piece code per occupied square | shards.cpp | yes |
| `.white` | i8 side to move | shards.cpp | yes |
| `.scores`, `.results` | f32, White-relative | shards.cpp | yes |
| `.ply` | i16 | shards.cpp | **no** |
| `.keys` | i64 position key | shards.cpp | **no** |
| `.future` | f32, win probability 4 plies later | `shards.py finalize` | yes |
| `.isval` | u8, game held out | `shards.py finalize` | yes |
| `.keep` | u8, first occurrence | `shards.py dedup` | yes (all ones) |

A scattered row is 39 bytes; an unscattered one 49. The scattered shards (`g10s` and so on) have lost the ply,
the key and the game order, so they cannot be filtered by ply, deduplicated across generations or given another
`--future-plies` without going back to the unscattered shards or the text. Castling rights, the en-passant
square and the fifty-move counter are not stored in any shard (the network has no such inputs).

**On disk:** not recorded. Estimate: net41's set as scattered shards is 3.97B × 39 bytes ≈ 155 GB plus about 3 GB
of held rows; the same positions as text are about 290 GB at 71 bytes a line.

### 4.6 What the experiments on fresh-against-old data and label depth concluded

| Experiment | Result | Where |
| --- | --- | --- |
| net12: generation 8 only (436M, fresh) against net11 (538M, older) | +32.1 ± 10.8: fresh data from a better teacher won at 81% of the volume | docs/IDEAS.md:71 |
| net21-h512: generations 8 to 10 together (4.06B, 8 epochs) against net19b (generation 10 only, 521M) | **−41.4, −44.0 (20k nodes), −30.3 (100k)** on the GPU. "Older teachers' labels pulled the network away from the newest" | docs/IDEAS.md:85 |
| net23-h768: generation 11 alone (417M, newer teacher) against net22-h768 (generation 10, 977M) | −18.7, −15.1, −5.6 on the GPU: 2.3 times the data beat the newer teacher | docs/IDEAS.md:90 |
| net24: generations 10 + 11 against generation 10 | +10.5 ± 5.7 | docs/IDEAS.md:101 |
| net27, net28: more generations and a wider network each time | +11.9 ± 6.1, +6.6 ± 5.2 | nets/README.md |
| Stage 2 of net41: three more epochs on generations 17+ only, low learning rate | part of net34 onward ("-cur"); its own contribution is not recorded | nets/README.md |
| **Label depth** at equal generation compute: net27 labels 421.7M positions at 5,000 nodes or 105.4M at 20,000; a 768-unit network from each | the 20,000-node network lost by **71 to 84 Elo** with equal position-visits (38 epochs), by 88 to 112 with 10 epochs. "Volume wins: keep 5,000 nodes." GPU matches only, one teacher, one size, 100M to 400M positions. Untested: deep labels as a final stage on top of a large shallow set | docs/research/label-depth-2026-11-25 |
| Repeated-label aggregation | stopped: one eligible position in 2M rows | docs/research/repeated-labels-2026-10-25 |
| Relabelling stored positions with a newer network | `gpu/datagen.py rescore` and `gpu/ref.cpp score` exist (cold 20,000-node search per stored position). **No network trained on relabelled data is recorded** | gpu/datagen.py:474-513 |

Note that `g172s`, one of the label-depth experiment's two shard sets and by its number the 20,000-node one
(96.9M rows), is part of net41's training data in both stages. If it is the 20,000-node set, about 2.4% of stage 1
and 7.9% of stage 2 carry deeper labels than the rest; if it is the 5,000-node set, its 371.6M rows are the first
lines of generation 17 and overlap `g17s`.

## 5. The GPU side

### 5.1 What `gpu/datagen.cu` runs

- A line-for-line CUDA port of the search (`src/search.cpp`), the move generator, `do_move`/`undo_move` with the
  same Zobrist keys and the datagen game loop, compiled at run time with NVRTC through CuPy
  (gpu/datagen.cu:1-13, gpu/README.md).
- One game per warp. The 32 lanes run the same scalar search in lockstep; only the network work is spread across
  lanes (each lane owns H / 32 hidden units). The search is an explicit stack of frames, not recursion. One kernel
  launch plays one ply of every game; `GPU_BUDGET` lets a long search span launches.
- The kernel is compiled per network: hidden size, `KING_BUCKETS`, `PAIRWISE`, `OUT_BUCKETS`, `MIRROR`,
  `THREAT_HIDDEN`/`THREAT_VOCAB`, `MLP_HEAD` (gpu/datagen.cu:390-422, 561-566, 663).
- A king-bucket or mirror change rebuilds that half from the board (`refresh_half`, gpu/datagen.cu:444-456,
  996-998): no refresh cache on the GPU, same integers.
- The same tools play fixed-node matches (`match.py`), SPRTs (`sprt.py`), SPSA (`spsa.py`, paused by the owner on
  2026-10-31) and rescore stored positions.

### 5.2 Which search it matches

| Period | Kernel's search | Evidence |
| --- | --- | --- |
| 2026-11-01 to 2026-12-01 on `main` | `main` `005fc57` (2026-11-01). Never received PRs #99, #106, #109 and #112, whose search changes were RFP's improving term (088d3a9), LMP's improving term (f64db09), the two-ply singular extension (084a372), checking quiets kept from pruning (753c1ce), the TT score as eval (2d20c88), four-entry TT buckets, and minor/major correction history (76cc6f0) | commit be14a0c; label-depth README; `git log` of each PR |
| From 2026-12-02 (2f46f0e, 09723c2), `main` today | The net41 release's search: minor/major correction history, TT score as eval, LMR divisor 2.25 with improving and history, negative singular extension | gpu/datagen.cu:144, 1363-1399, 1607-1611, 1744-1750; calibration README ("the kernel of `63bade13`") |
| Not in the kernel today | **Pin-aware SEE** (`b985fc8`, 2026-12-03, +6.4 Elo): no pin test in the kernel's SEE | `grep -i pin gpu/datagen.cu` finds nothing |
| A known divergence | The LMR history term: the kernel reads continuation history with the moving piece saved before the move; the engine reads it after `do_move` (see 7.1). gpu/README.md:33-35 says the "native release can diverge at that lookup" | gpu/datagen.cu:1746-1749, src/search.cpp:310-315, 666-694 |

So generations 11 to at least 17 were labelled by the search of 2026-11-01, seven accepted search changes behind
the `main` of late November. Which kernel labelled generations 18 to
22 is not recorded. `gpu/ref.cpp`, the CPU parity reference, was last changed on 2026-10-26; it links today's
`src/`, so it carries the engine's side of the divergence.

### 5.3 Throughput

| GPU | Network and search | Positions/s at 5,000 nodes | Nodes/s | Where |
| --- | --- | --- | --- | --- |
| RTX 5080 | net10 (256), October search | about 13,000 | 91M | gpu/README.md:61-69 |
| RTX 5060 Ti | net14 (256), 2026-11-01 search | 6,450 | 44.5M | the same |
| RTX 5060 Ti | net19b (512), after the last speed series | 6,970 | 47.8M | the same |
| 13 CPU cores (265K) | October engine | about 8,300 | 39M | the same |
| Either GPU with a 1,024-unit, 12-bucket, threat network | | **not recorded** | | |
| RTX 5080, 300,000-node match games, net40 | | 39 games a minute (17 CPU cores played 29 a minute at 10+0.1) | | calibration README |

### 5.4 What the matches and the calibration say

- **Networks of one size at equal nodes:** the sign has matched every CPU SPRT so far, and the size is often
  larger than the timed result. net28: GPU +13.2, +11.2, +13.4 against CPU +6.6. net24: +10.4, +12.4, +8.0 against
  +10.5. net22-h768: +28.6, +30.4, +16.0 against +16.8.
- **Networks of different sizes:** equal nodes overrate the bigger network by 20 to 30 Elo; node odds from
  measured CPU speed at about 100,000 nodes come within the error (net19b: +46.4 against CPU +56.6)
  (gpu/README.md:137-150).
- **Search changes, 2026-10-31 calibration (50,000 and 200,000 nodes):** agreed for move ordering and evaluation,
  not for pruning and extensions, and not for constants tuned on the GPU (+26.7 against −0.3). Owner's decision:
  search changes are tested on the CPU only.
- **Search changes, 2026-12-06 calibration (20,000, 100,000 and 300,000 nodes, 2,048 games each, net40):** at
  300,000 nodes nine of ten signs match the CPU and eight intervals overlap; at 20,000 nodes three signs are
  wrong. The error is ± 8 Elo a match, so it says nothing about changes under about 10 Elo. Fixed nodes do not
  charge for speed, and time management cannot be tested this way
  (docs/research/gpu-calibration-2026-12-06/README.md).

## 6. Looked for and not found (or found)

Reference points, read from the engines' current sources in the prepared clones (December 2026 heads):
Stockfish `src/nnue/nnue_architecture.h` (L1 1024, FullThreats and pawn-pair features, L2 32, L3 32);
PlentyChess `src/nnue.h` (12 mirrored king buckets, 59,808 threat and 4,560 pawn-pair features, L1 1024, L2 16,
L3 32, 8 output buckets, 64-byte alignment); Stormphrax `src/eval/arch.h` (16 buckets, threat inputs, L1 1024,
L2 32, L3 64, dual activation); Reckless `src/nnue.rs` (10 buckets, threat accumulator, L1 768, L2 16, L3 32);
Viridithas `src/nnue/network.rs` (59,808 threat features, L1 1024, 32, 32); Alexandria `src/nnue.h` (threat and
pawn-pair inputs, L1 1024, L2 16 doubled by dual activation, L3 32).

| Technique | In ChessSI? | Detail |
| --- | --- | --- |
| Accumulator refresh cache (Finny table) | **Yes** | Per thread, [perspective][flip][bucket], src/nnue.cpp:255-294. Not on the GPU |
| Lazy or deferred accumulator updates | **No** | Eager in `do_move`. Measured: 6.4% of updates are never needed |
| Skipping updates for illegal moves | Yes | src/position.cpp:326-329 |
| Feature factorisation in training | **Yes**, for king buckets only | Shared table + per-bucket residual, folded at export. Not for the threat table |
| First layer of 2,048 to 3,072 units | **No** | 1,024 (512 products a side). 1,536 with pairwise lost to 1,024 in timed games (13cc7c2). The reference engines above are at 768 to 1,024 with threat inputs |
| Sparse second-layer inference (non-zero index lists) | Only in the unused CSNL path | src/nnue.cpp:417-596 |
| Multi-layer head on pairwise inputs | Loader and `fast_streaming --mlp` exist (16 → 32 → 1, float after the first layer); **never the default, no result recorded** | The default has one linear output layer |
| Dual activation (CReLU and SCReLU) | **No** | CSNL uses SCReLU on 15 units plus one linear skip unit |
| King-bucket layout | 12 mirrored buckets, every square of ranks 1-2 its own | PlentyChess also 12 (ranks 3 and above grouped more coarsely), Stormphrax and Viridithas 16, Reckless 10, Alexandria 32 (one per mirrored square) |
| Threat inputs in the first layer, updated incrementally | **No** | ChessSI has a separate 128-unit stream of 3,072 coarse features (which piece is attacked by which class), rebuilt per evaluation. The engines above use about 60,000 (attacker, attacked, squares) features feeding the main accumulator, with int8 weights and incremental updates |
| Pawn-pair or other extra first-layer inputs | **No** | |
| Output buckets by piece count | Yes | 8, `(pieces − 2) / 4` |
| WDL/score blend schedule | **No** | λ = 0.75 constant |
| Score-scale tricks (rescaling targets, fitted WDL model in training, eval scaling by material or the fifty-move counter) | **No** | Plain sigmoid(score / 400); `NormalizeScore` only for UCI output |
| Position filters at training time | **No** | Only the three generation-time filters (4.3) |
| Soft node limits in data generation | **No** | Hard limit; 37% of nodes end in a discarded iteration (measured) |
| Varied node counts | **No** | 5,000 everywhere, except the 20,000-node experiment set (probably `g172s`) |
| Opening randomisation | 8 uniform random plies, always 8, no eval filter, no book | Matches use the UHO book |
| Draw or early-result adjudication beyond the win rule | **No** | |
| Relabelling old data with a newer network | Tool exists; **never used for a recorded network** | |
| Weight clipping | Yes | ±1.98 on first-layer, threat and output weights |
| int8 quantisation | Only CSNL's first head layer | Board and threat weights are int16, output weights int16 |
| Quantisation-aware training | **No** | |
| Learning-rate schedule | Cosine by epoch, no warm-up, no restarts | One hand-made restart: the 3-epoch stage 2 at 0.0002 |
| Optimizer | Adam, no weight decay | Not AdamW, no Ranger/Lookahead |
| EMA of weights | Stage 2 only (0.999) | |
| Training length | 24 + 3 epochs, 99 billion position visits | About 990 of bullet's 100M-position superbatches |
| Validation by game-level holdout | Yes | 2% of games by a stable key; 20M rows used |
| Eval cache or static eval in the TT | **No** | Both measured and dropped (2.6) |
| Compile-time hidden size | **No** | Run-time `net.hidden` |
| AVX-512 or NEON paths | **No** | AVX2 and AVX-VNNI only |
| Aligned network and accumulator memory | **No** | 2.5 |

## 7. Things that look odd

Ordered roughly by how much they could matter.

1. **The LMR history term reads the wrong continuation-history entries, some of them outside the table.**
   `cont_entry(ply, back, m)` (src/search.cpp:310-315) takes the moving piece from `pos.piece_on(from_sq(m))`. In
   the reduction code it is called after `pos.do_move(m)` (src/search.cpp:666-694), when the from-square is empty,
   so the piece is `NO_PIECE` (12) and the column index is `12 * 64 + to`, past the end of the 768-entry row
   (`static_assert(NO_PIECE == 12, "continuation history is indexed by piece 0..11")` sits two lines above the
   table). It reads the first 64 entries of the next row, and past the end of the whole table when the earlier move
   was a black king to h8. The move-ordering and update calls are made before the move and are correct. The GPU
   kernel passes the saved piece (gpu/datagen.cu:1746-1749), so the kernel and the engine differ here, and
   gpu/README.md:33-35 says so in passing.
   **Measured here** (a counter in `cont_entry`, bench 13): 965,029 of 27,674,449 lookups had an empty
   from-square, and 3,493 of those read past the end of `mainContHist`. In the baseline binary the next object in
   memory is `mainPieceCorrHist` (`nm`), so those reads return minor/major correction-history values. In the
   instrumented build the counters themselves landed there and bench 13 changed from 1,971,785 to 1,960,096
   nodes: the search, and the `Bench:` signature, depend on what the linker puts after the table. This is a
   search matter, noted here because it breaks the CPU/GPU parity the data pipeline relies on. No game was
   played with a corrected lookup.
2. **Networks without a record.** AGENTS.md requires an entry in nets/README.md for every network. net31 (both),
   net34, net36 and net40 have none; the first four are not in the repository. Their promotion commits
   (8b89c11, 13cc7c2, 2bdf117, 79e8eab, 661471d) set `EVALFILE` to `/home/lupe/gemini-work/nets/...`, so those five
   commits of `main` cannot be built elsewhere. 8b89c11's `Bench: 49864` is net28's node count.
3. **Generations without a record.** For g18s, g19s, g19bs, g20s, g20bs, g21s, g21bs and g22s the repository does
   not say which network labelled them, at how many nodes, with which kernel, or how many positions each holds.
   Generations 25 and 26 exist and are in no recipe.
4. **The validation set is the oldest data.** The trainer takes the first 20M held rows in manifest order
   (nnue/train.py:983-990; `held.manifest` sorts first in each directory, nnue/shards.py:114-121). In stage 1 the
   first directory is g10s, whose held set is 19,961,243 rows (nets/README.md, net22), so the reported loss is
   measured almost entirely on generation 10, labelled by net14. In stage 2 the list starts at g17s. The stage-1
   and stage-2 losses are on different sets, and stage 2's choice between EMA and raw weights is made on the
   first held rows of that list.
5. **A quarter of the labels come from a 256-unit network** (4.1), in an experiment history where mixing older
   teachers once cost 30 to 44 Elo (net21) and later helped (net24, net27, net28). Which of the two holds at
   4 billion positions and 1,024 units has not been tested since.
6. **A hard node limit wastes 37% of the labelling search** (4.2, measured): the label is the last completed
   iteration, reached after 3,224 of 5,118 nodes on average.
7. **White wins twice as often as Black in self-play** (149 to 75 in 356 games, measured). Always 8 random plies
   means White always makes the first searched move, right after Black's last random one. 29% of games start more
   than a pawn from equal and 11.5% more than three.
8. **The threat stream costs 39% of an evaluation** (2.6) for +8.5 Elo in timed play, is rebuilt at every
   evaluation, and two attempts to avoid the rebuild were slower. Its features do not identify the attacker.
9. **Evaluations in check use untrained threat rows.** Quiescence stands pat without testing for check
   (src/search.cpp:468-478), so 1.15% of evaluations (bench 15) are of positions in check, which the data filter
   removes from training. In those positions the checked king switches on threat rows that still hold their
   random initial values (1.1): each adds up to ±13 to every one of the 128 threat units.
10. **`NormalizeScore = 337` is net27's.** src/types.h:47-49 says to measure it again when a network shifts the
    scale. Seven default networks and two architecture changes later there is no record that it was.
11. **Memory alignment** (2.5): every second vector load on the weights and accumulators splits a cache line; 3.8%
    here.
12. **Stale descriptions.** src/nnue.h:10 and the docstrings of both trainers still describe "(768 → H) × 2 →
    SCReLU → 1" and the CSNN export; the `evaluate` comment at src/nnue.cpp:413-416 describes SCReLU above the
    pairwise code.
13. **Two trainers.** `nnue/train.py` and `nnue/fast_streaming/train.py` duplicate about 1,300 lines, and only the
    second has the multi-layer head and the teacher column. net41's recorded recipe uses the first.
14. **Shards in the trainable form have no ply or key** (4.5), so the filters and re-deduplication that other
    engines apply at training time would need the unscattered shards or the text.
15. **Datagen draws on the first repetition** (`is_draw` is the search's twofold rule), not the third.
16. **Start-up:** `init_magics` takes about 0.45 s on this machine at every start (0.42 s for `echo quit |
    ./chesssi`), a quarter of a bench 13 run. Not the network's, but it showed up in the profile.

## 8. How the measurements here were made

Work copies under the session scratchpad (`work/nnue-map`), built with `g++ -std=c++20 -O3 -march=alderlake
-DNDEBUG`, net41 embedded, pinned with `taskset`.

| Measurement | Method |
| --- | --- |
| Profile shares | `-pg` build, `bench 16`, gprof flat profile; start-up (`init_magics`, `TT.clear`) excluded |
| Never-needed updates, repeat evaluations | one flag byte per accumulator frame, set by `accumulator()`, propagated to the parent on `undo_move`; same node counts as the baseline |
| Threat features per evaluation, half rebuilds, rows per rebuild | counters in `nnue.cpp` |
| `evaluate()` cost | a driver that sets each of 4,986 self-play positions and times 32 calls, 12 passes, best pass reported, net41 and net40 alternated three times |
| Alignment | printed `data() % 64`; a 64-byte-aligned allocator on the network vectors, `accStack` and the refresh cache; 16 alternating `bench 15` pairs, identical nodes |
| Soft-node waste, label depth | the node count at the last completed iteration recorded in `Search::think`; the instrumented `datagen` wrote a file byte-identical to the baseline's (60 games, seed 4242) |
| Data statistics | 356 games from `chesssi datagen` (seeds 4242, 777001, 777002), 5,000 nodes, 8 random plies |
| In-check evaluations | a counter in `evaluate()` on `bench 15` |
