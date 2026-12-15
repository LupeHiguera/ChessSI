# Do fixed-node GPU games track CPU test games? (2026-12-06/07)

Claude Fable 5.2. The owner asked whether the GPUs can stand in for the CPU when testing search changes.
The 2026-10-31 calibration said no, at 50,000 and 200,000 nodes a move with the kernel of that time. This
repeats it with the kernel of `63bade13` (the net41 release, the same engine as `main` `870318d6`), a
larger hash and node counts up to what a 10+0.1 CPU game searches.

## Method

`gpu/sprt.py` with the bounds set so it never stops early: A is the search with `src/search.cpp`'s
constants, B the same search with one feature changed through `GPU_PARAMS_B`, both with
net40-csno-k12-h1024-ep24-cur, UHO openings played with both colours, 1,024 pairs (2,048 games) a match.

| Level | Card | Hash (`GPU_TT_BITS`) | Games at once | Time for 2,048 games |
| --- | --- | --- | --- | --- |
| 20,000 nodes a move | RTX 5080 | 16 (1 MB) | one wave | about 5 minutes |
| 100,000 | RTX 5060 Ti | 17 (2 MB) | 576 | about 23 minutes |
| 300,000 | RTX 5080 | 18 (4 MB) | 704 | about 55 minutes |

The CPU column is each feature's logged SPRT at 10+0.1 (16 MB hash). Most were measured weeks ago on older
networks and searches, so they are references, not the same experiment. The last row is the exception: its
CPU test ran the same night on the same engine.

## Results

Elo of A (the feature as in `main`) over B, ± 95%.

| Change in B | CPU | GPU 20,000 | GPU 100,000 | GPU 300,000 |
| --- | --- | --- | --- | --- |
| Continuation history off (`contHist` 0) | +22.5 | +33.0 ± 9.8 | +32.7 ± 8.6 | +40.6 ± 8.2 |
| Old depth² history bonus (`histLin` 0, `histMax` 1239) | +21.2 ± 9.0 | +7.8 ± 9.5 | +7.5 ± 8.8 | +15.4 ± 8.1 |
| Double singular extension off (`dextLimit` 0) | +16.1 ± 7.2 | +3.6 ± 9.8 | +9.8 ± 8.6 | +10.9 ± 8.0 |
| LMR divisor 1.72 and no improving term (the CPU test also added history to LMR, which has no GPU switch) | +16.0 ± 9.5 | −7.5 ± 10.2 | −5.6 ± 8.6 | +5.9 ± 8.0 |
| RFP without improving (`rfpImproving` 0) | +8.6 ± 5.0 | −3.9 ± 9.7 | −1.7 ± 8.6 | −7.1 ± 7.9 |
| LMP without improving (`lmpImproving` 0) | +8.4 ± 5.0 | +16.5 ± 9.6 | +20.2 ± 8.6 | +14.8 ± 8.0 |
| Null move not scaled by eval (`nmpEvalMax` 0) | +7.9 | −4.9 ± 9.3 | +0.3 ± 8.8 | +3.7 ± 8.0 |
| Negative singular extension off (`negExt` 0) | +4.2 ± 3.3 | +5.9 ± 9.6 | +1.7 ± 8.4 | +0.7 ± 8.1 |
| History pruning on (depth 4, margin 3000) | −0.2 ± 3.8 | −1.9 ± 9.1 | +1.5 ± 8.4 | −0.8 ± 8.0 |
| Quiescence futility on (`qsDelta` 500; CPU: `claude/q-qsfut`, margin 500, the same night) | +47.1 ± 17.9 | +128.4 ± 10.9 | +70.2 ± 9.4 | +65.4 ± 8.6 |

## Reading

- At 300,000 nodes the GPU has the CPU's sign for nine of the ten, and for eight its interval overlaps the
  CPU's value or interval. The one fresh, same-engine pair (quiescence futility) agrees: +65.4 ± 8.6 against
  +47.1 ± 17.9.
- Reverse futility's improving term is the disagreement: −7.1 ± 7.9 here against +8.6 ± 5.0 on the CPU in
  November. Either the term stopped paying on the current engine or fixed nodes misjudge it; a CPU SPRT of
  removing it from `main` would say which.
- Follow-up, 2026-12-08: that CPU SPRT ran to 10,000 games. Removing the term scored −2.36 ± 3.54, so on the
  current engine the term is worth about +2.4 ± 3.5, which the GPU's −7.1 ± 7.9 overlaps. The disagreement
  was the old reference, not the GPU.
- Node count matters. At 20,000 nodes three signs are wrong and quiescence futility reads twice its CPU
  size; 100,000 is in between. Shallow screens are not a substitute.
- With 2,048 games a match the GPU error is ± 8 Elo, so this says nothing yet about changes worth under
  about 10 Elo, which is what most remaining ideas are.
- Capacity: the RTX 5080 played 300,000-node games at 39 a minute, against 29 a minute for 10+0.1 games on
  17 CPU cores the same night. Fixed nodes do not charge a change for running slower per node, and time
  management cannot be tested this way at all.

Logs: WSL `~/claude-scratch/d1206/calib/gpu0` and `gpu1` (`summary.txt` and one log per match); drivers
`claude-work/2026-12-06/calib_run.sh` and `calib_one.sh`.
