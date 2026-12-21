# Ideas

## Benchmark log

Every idea tested, newest first, pass or fail. **Model** is the AI that proposed and wrote the change.
**Kind** is Known (an existing technique, reimplemented) or Novel (not found in prior art: the
chessprogramming wiki, TalkChess, Stockfish's fishtest). Novel ideas are the real benchmark signal.
**Pre-screen** is the verdict and game count from `scripts/prescreen.sh` (2+0.02, loose SPRT); logging
it next to the full result shows whether the pre-screen can be trusted to drop ideas on its own.
**Result** is Passed, Failed or Inconclusive. **Elo** is the SPRT estimate with its error bar.

| Date | Model | Kind | Idea | Result | Elo | Games | Pre-screen |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-12 | GPT-6.3 (Astra), qualification of an existing network | Known | [Embed net42 in place of net41](research/stockfish-gap-2026-12-11/native-net42.md) on cc5b7ba2. Same search, architecture and build flags | Passed normalized SPRT [0, 5] at 10+0.1. LLR 2.95 | +10.33 ± 5.57 logistic Elo (95%) | 4,240 games (4 concurrent on borrowed WSL CPUs 6, 8, 12 and 13). 1,109 wins, 2,148 draws and 983 losses | 2,048 fixed-node games at 300k per move, 51.46%. Bench 44,343 |
| 2026-12-03 | GPT-6 (Codex), Astra | Known | Pin-aware static exchange evaluation on net41 skips recaptures that expose the king during an exchange. | Passed normalized SPRT [0, 5] against 573d82b9 at 10+0.1, LLR 2.97. | +6.38 ± 4.14 logistic Elo (95%) | 7,404 (4 concurrent on borrowed WSL CPUs 0–3, one thread each), 1,762 wins, 4,016 draws and 1,626 losses. An unpaired win is excluded. | 600 games at 2+0.02, 52.58%. Perft and RFP tests passed. Bench 41,553. |
| 2026-10-21 | Claude Opus 5.5 | Known | Killer moves | Passed | +43.5 ± 14.2 | 1,332 (18 concurrent, no adjudication) | Passed, 364 games, +76.6 ± 27.5 |
| 2026-10-21 | Claude Opus 5.5 | Known | History heuristic (gravity, bonus min(d², 1200), malus on earlier quiets) | Failed | −2.7 ± 4.7 | 11,690 (13 concurrent) | Inconclusive at 600-game cap, −23.8 ± 20.5 |
| 2026-10-22 | GPT-6 (Codex) | Known | Check evasions in quiescence | Failed | -11.83 +/- 8.36 | 4,026 (5 concurrent, CPUs 14-19, adjudication) | Not run |
| 2026-10-22 | Claude Opus 5.5 | Known | Null-move pruning (R = 3 + depth/6, needs non-pawn pieces and static eval >= beta) | Passed | +157.1 ± 27.0 | 472 (13 concurrent) | Passed, 310 games, +107.5 ± 35.2 |
| 2026-10-22 | Claude Opus 5.5 | Known | Late move reductions (log table, quiet moves after the third, re-search on fail high) | Passed | +83.7 ± 19.4 | 732 (13 concurrent) | Passed, 284 games, +107.3 ± 32.2 |
| 2026-10-22 | GPT-6 (Codex) | Known | Shallow reverse futility pruning (original baseline; STC only) | Passed | +39.39 +/- 13.98 | 1,568 (5 concurrent, CPUs 14-19, adjudication) | Not run |
| 2026-10-22 | Claude Opus 5.5 | Known | Aspiration windows (from depth 5, ±25 cp, doubling on fail) | Passed | +56.1 ± 15.0 | 944 (13 concurrent) | Passed, 592 games, +43.1 ± 19.8 |
| 2026-10-22 | Claude Opus 5.5 | Known | Late move pruning (non-PV, depth <= 8, skip quiets after 3 + depth²) | Failed | −140.0 ± 39.8 (pre-screen) | 238 (13 concurrent) | Failed, 238 games; full SPRT skipped by the gate |
| 2026-10-22 | GPT-6 (Codex) | Known | Shallow reverse futility pruning (updated main; STC only) | Passed | +68.00 +/- 16.54 | 802 (5 concurrent, CPUs 14-19, adjudication) | Not run |
| 2026-10-22 | Claude Opus 5.5 | Known | History heuristic, retest of the same code on top of LMR | Passed | +60.4 ± 16.1 | 930 (13 concurrent) | Passed, 568 games, +48.6 ± 21.9 |
| 2026-10-22 | Claude Opus 5.5 | Known | Late move pruning, retest of the same code on top of the history heuristic | Passed | +52.5 ± 14.9 | 1,000 (13 concurrent) | Inconclusive at 600-game cap, +12.2 ± 21.0 |
| 2026-10-22 | GPT-6 (Codex) | Known | Shallow reverse futility pruning (updated main; LTC 60+0.6) | Inconclusive | Not established (deadline) | 146 (5 concurrent, CPUs 14-19, adjudication) | Not run |
| 2026-10-22 | Claude Opus 5.5 | Known | Futility pruning (non-PV, depth <= 6, skip quiets when eval + 120 × depth <= alpha) | Passed | +43.3 ± 13.4 | 1,210 (13 concurrent) | Inconclusive at 600-game cap, +33.7 ± 19.5 |
| 2026-10-22 | GPT-6 (Codex) | Known | Shallow reverse futility pruning (depth <= 3, margin 150 × depth), retest on top of futility pruning; run by Claude Code | Passed | +31.4 ± 11.6 | 1,730 (4 concurrent, 4-core cloud container, adjudication) | Not run |
| 2026-10-22 | Claude Opus 5.5 | Known | SEE pruning in quiescence (skip captures with SEE < 0), against 684badc, before reverse futility pruning | Inconclusive (stopped when the PC was needed, LLR 2.48 of 2.94) | +6.0 ± 4.7 | 9,398 (13 concurrent) | Inconclusive at 600-game cap, +30.8 ± 20.9 |
| 2026-10-22 | Claude Opus 5.5 | Known | First NNUE network vs PeSTO: (768 → 256) × 2, SCReLU, 2.5M positions from our SPRT games (net1) | Inconclusive (stopped for net4, trained on 7× the data; LLR 0.84) | +47.8 ± 29.3 | 380 (5 concurrent, cores 8-13) | Not run |
| 2026-10-23 | GPT-6 (Codex) | Known | [RFP removal against historical PeSTO c7e2770 (LTC 60+0.6, normalized [-5, 0])](results/rfp-removal-ltc-2026-10-23.md), from PR #13; the 146-game trial above is a separate, earlier run | Failed (H0; explicit AI policy review) | -37.00 +/- 12.28 | 1,376 (688 pairs; 5 concurrent, CPUs 14-19, adjudication; 18 initial + 1,358 resumed) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Known | NNUE evaluation replaces PeSTO: net4, (768 → 256) × 2, SCReLU, 17.5M positions of our own self-play and test games | Passed | +203.3 ± 33.2 | 416 (5 concurrent, cores 8-13) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Known | TT probe in quiescence only (cutoffs and TT-move ordering, no stores), on the NNUE engine | Failed (pre-screen) | −19.7 ± 19.3 (pre-screen) | 600 (7 concurrent, cores 6-13) | Failed, 600 games; full SPRT skipped by the gate |
| 2026-10-23 | Claude Opus 5.5 | Known | TT probe and store in quiescence (stores never evict a deeper entry for another position) | Stopped (flawed: same-key stores overwrote deeper entries, and the probe without prefetch cost 26% NPS) | −18.3 ± 26.1 (pre-screen) | 380 (7 concurrent, cores 6-13) | Stopped at 380 games |
| 2026-10-23 | Claude Opus 5.5 | Known + Novel | net6 replaces net4: 2.2× the data (38.5M positions, partly from net4 self-play) and the training-only auxiliary head; the aux head alone is tested separately | Passed | +138.6 ± 24.7 | 496 (7 concurrent, cores 6-13) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Partially known | Training-only auxiliary head predicting the win probability 8 plies later (weight 1.0), dropped at export: net6 vs a control trained on the same 38.5M positions with the same seed and epochs, no head (relabelled 2026-10-25: KataGo has trained auxiliary value heads since 2020, per the Cursor assessment on issue #21; untried in a strong chess engine as far as found) | Passed | +53.2 ± 15.6 | 1,066 (4 concurrent, cores 6-9) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Partially known | Auxiliary head, replication on a second data snapshot (47.4M positions; head at 8 plies, weight 1.0) against a no-head control with the same data, seed and epochs (relabelled 2026-10-25: KataGo has trained auxiliary value heads since 2020, per the Cursor assessment on issue #21; untried in a strong chess engine as far as found) | Passed | +34.6 ± 12.2 | 1,502 (4 concurrent, cores 6-9) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Known + Novel | net7 replaces net6: 1.7× the data (64.6M positions, adding about 18.6M from net6 self-play) and the auxiliary head at 4 plies instead of 8 | Passed | +103.7 ± 21.8 | 628 (4 concurrent, cores 0-3) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Known | SEE pruning in quiescence (skip captures with SEE < 0), retest on the NNUE engine (net6, against d243d1c) | Passed | +22.2 ± 9.1 | 2,212 (4 concurrent, cores 10-13) | Inconclusive at 600-game cap, +29.0 ± 19.5 |
| 2026-10-23 | Claude Opus 5.5 | Known | net7's recipe with `--lambda 1.0` (search score only, no game result in the target), same data and seed, vs net7 | Failed | −80.4 ± 18.7 | 642 (4 concurrent, cores 0-3) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Known | Improving flag in LMR: one more ply of reduction when the static eval is not above its value two plies earlier | Inconclusive (stopped to free cores, LLR 0.32) | +6.7 ± 13.9 | 940 (4 concurrent, cores 10-13) | Inconclusive at 600-game cap, +7.0 ± 17.7 |
| 2026-10-23 | Claude Opus 5.5 | Novel | Policy auxiliary head: a training-only head predicting the played move's from and to squares, on net7's recipe and data | Failed (validation loss, no SPRT) | Not run | 0 (validation only: worse than no head at every weight tried) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Known | net7's recipe with `--lambda 0.6` (more game result in the target), same data and seed, vs net7 | Inconclusive (stopped to free cores for datagen, LLR 0.01) | +1.8 ± 13.4 | 1,160 (4 concurrent, cores 6-9) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Known | Eight material output buckets (by piece count), net7's recipe and data, vs net7 in one binary (`claude/output-buckets`) | Inconclusive (stopped to free cores, LLR −0.15) | −0.7 ± 14.7 | 1,002 (4 concurrent, cores 0-3) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Known | Continuation history, 1 and 2 plies back, in quiet-move ordering (tables reset on every `go`, like history) | Failed (pre-screen) | −2.9 ± 18.1 (pre-screen) | 600 (4 concurrent, cores 0-3) | Failed, 600 games; full SPRT skipped by the gate |
| 2026-10-23 | Claude Opus 5.5 | Known | History heuristic kept between moves (cleared only on `ucinewgame`), no decay | Failed (pre-screen) | −9.9 ± 18.5 (pre-screen) | 600 (4 concurrent, cores 0-3) | Failed, 600 games; full SPRT skipped by the gate |
| 2026-10-23 | Claude Opus 5.5 | Known | TT replacement by depth and age (an entry from the current search stays unless the new one, for another position, is at least as deep; older entries always give way), on the PeSTO engine against afe9aab | Inconclusive (stopped when main moved to NNUE, LLR 1.50) | +10.4 ± 8.9 | 2,998 (4 concurrent, 4-core cloud containers on two CPU types) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Known | TT replacement by depth and age, the same change on the NNUE engine (net4, against fb4d163) | Inconclusive (cloud container stopped; handed to the PC, now `claude/tt-replacement` rebased onto main, LLR 0.56) | +4.4 ± 7.9 | 3,660 (4 concurrent, 4-core cloud container) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Known + Novel | net8 replaces net7: net7's recipe (with the training-only auxiliary head) on 1.4× the data, 91.3M self-play positions including 20.3M from net7 | Passed | +43.1 ± 13.2 | 1,208 (4 concurrent, cores 6-9) | Not run |
| 2026-10-23 | Claude Opus 5.5 | Known + Novel | net9 replaces net8: net8's recipe on 1.3× the data (119.8M self-play positions, adding 29.6M more from net7 and 4.1M from net8), the first with deterministic dedup keys and the stable validation split | Passed | +48.4 ± 14.3 | 1,062 (12 concurrent, cores 0-3 and 6-13) | Not run |
| 2026-10-23 | GPT-6 (Codex) proposed, Claude Opus 5.5 implemented | Novel | TT instability flag: a TT entry is flagged when two searches of its position (depths ≥ 4, within 2 plies) give score ranges ≥ 64 cp apart, and flagged nodes reduce one ply less (`claude/astra-tt-conflict`) | Failed (Astra's preregistered frequency gate, no SPRT) | Not run | 0 (47 flags in a depth-11 bench; 0.3% of reductions changed) | Not run |
| 2026-10-24 | Claude Opus 5.5 | Known | Speed series with an identical search: keep the accumulator stack's buffer instead of resizing it every move (+2.6% nps), the NNUE output layer vectorized by hand with AVX2 and AVX-VNNI (+18%), and RFP's stalemate check answered from a few attack lookups (+2.7%); about +21% nps together, bench unchanged (`claude/rfp-fast-legal`) | Passed | +28.4 ± 10.2 | 1,618 (12 concurrent, cores 0-12) | Inconclusive at 600-game cap, +29.0 ± 17.3 |
| 2026-10-24 | Claude Opus 5.5 | Known + Novel | net10 replaces net9: net9's recipe on 1.95× the data (233.7M self-play positions, adding 113.9M from net9's generation 6), trained with a two-pass loader that fits it in RAM | Passed | +56.8 ± 14.5 | 840 (12 concurrent, cores 0-12) | Not run |
| 2026-10-24 | Claude Opus 5.5 | Known + Novel | Mirror castling-free positions a↔h at random in training (`--mirror`; 76.6% of positions qualify), net9's recipe on its frozen data snapshot, vs net9 | Failed | −18.2 ± 9.2 | 2,370 (12 concurrent, cores 0-12) | Not run |
| 2026-10-24 | Claude Opus 5.5 | Novel | Route half of the game result's gradient away from the first layer (`--result-grad 0.5`, with the aux head), net9's recipe on its frozen data snapshot, vs net9 | Failed | −34.5 ± 12.4 | 1,312 (12 concurrent, cores 0-12) | Not run |
| 2026-10-24 | Claude Opus 5.5 | Known + Novel | Training-only HL-Gauss histogram head, 51 bins, weight 0.01 (`--hl-weight 0.01`), net9's recipe on its frozen data snapshot, vs net9 | Failed | −49.3 ± 14.9 | 1,014 (12 concurrent, cores 0-12) | Not run |
| 2026-10-24 | Claude Opus 5.5 | Known | Time management: scale the soft limit by best-move stability (2.50 to 0.75 over 0-4+ iterations) and score trend (2^(drop/100)), after Stash v26, with the zero-time fix below it (`claude/tm-stability`) | Passed | +15.1 ± 7.3 | 3,150 (12 concurrent, cores 0-12) | Inconclusive at 600-game cap, +12.2 ± 17.7 |
| 2026-10-24 | Claude Opus 5.5 | Novel | Correction history keyed by the on/off signs of 14 accumulator units (the cloud research's proposal), offline gate: out-of-sample R² of net9's eval error (5,000-node search score minus static eval) on 1M generation-6 positions, against random, pawn, material and eval-value keys of the same 16,384 buckets | Failed (offline gate) | Not run | 0 (R² ≤ 0 on positions within 200 cp, where pawns reach +0.016 and material +0.020 within games) | Not run |
| 2026-10-24 | Claude Opus 5.5 | Known | Lazy SMP: helper threads on copies of the position sharing the TT (owner's decision), measured as 4 threads against 1 in the same binary (`eb10c7b`), 10+0.1, Hash 64 | Passed (fixed 400-game match, not an SPRT) | +129.0 ± 20.6 | 400 (2 concurrent × 5 threads, cores 0-12) | Not run |
| 2026-10-24 | Claude Opus 5.5 | Known | net10's recipe at 512 hidden units on net10's data (validation 0.00679 against 0.00696), vs net10 at 256 | Inconclusive (stopped at 8,116 games: any gain is small, and h512 searches about 40% slower) | +3.4 ± 4.8 | 8,116 (12 concurrent, cores 0-12) | Not run |
| 2026-10-25 | GPT-6 (Codex), GPT-6 Astra ultra | Known | Repeated-position label aggregation, bounded latest-teacher offline gate | Inconclusive (coverage) | Not run | 0 games; 2M rows, core 19, 2 GiB cap; 1 eligible identity / 3 groups | Not run |
| 2026-10-25 | GPT-6 (Codex) | Known | Rejected-move NNUE update feasibility audit | Inconclusive (speed/Elo untested); diagnostic gate met | Not run | 16 diagnostic self-play games, no match; CPU 19 | 23.16% rejected updates in depth-11 bench; 23.38% in datagen; exact controls |
| 2026-10-25 | Claude Opus 5.5 | Novel (method) | Search constants tuned by SPSA on the GPU (`gpu/spsa.py`: 30,000 game pairs at 50,000 nodes with net10, 800 games at once on an RTX 5080, 90 minutes): RFP to depth 5 with margin 77 (was 3, 150), null-move R = 3 + d/4 (d/6), LMP to depth 7 with 6 + d² (8, 3 + d²), futility 127 (120), LMR after 4 moves with 0.82 + ln d ln n / 1.72 (3, 0.75, 2.25), history cap 1239 (1200), aspiration from depth 4 with 22 (5, 25). CPU/GPU parity byte-identical; GPU match at 50,000 nodes +47.5 ± 14.8 (1,024 games) | Passed | +40.4 ± 11.7 | 1,046 (12 concurrent, cores 0-12) | Passed, 460 games, +52.5 ± 20.7 |
| 2026-10-26 | Claude Opus 5.5 | Known | SEE pruning in the main search (`claude/see-pruning`, against the tuned engine): at non-root nodes not in check, depth 6 or less, once a move has avoided a mate score, skip quiet moves with SEE below −60·depth and captures below −30·depth². Stash v29.0 measured +9.9 ± 6.2 | Passed | +24.2 ± 9.3 | 1,856 (12 concurrent, cores 0-12) | +26.1 ± 17.0, 600 games, no verdict |
| 2026-10-26 | Claude Opus 5.5 | Known | Pawn correction history (`claude/corrhist`, on top of SEE pruning): a table by side to move and pawn hash learns how far the static eval has been off from search scores, and the corrected eval feeds reverse futility, futility, null move and the quiescence stand-pat. Caissa, Alexandria (+11.3 ± 4.7), Stockfish. A first run against the tuned engine was stopped at 1,118 games (+20.9 ± 11.6, 5 concurrent on cores 14-19) and rerun on all free cores against SEE pruning | Passed | +18.5 ± 7.9 | 2,394 (17 concurrent, cores 0-12 and Astra's idle 14-19) | +16.8 ± 17.1, 600 games, no verdict |
| 2026-10-26 | Claude Opus 5.5 | Known | net11: net10's recipe on 537.6M unique positions, net10's data plus generation 7 (363.9M lines of self-play with net10 at 5,000 nodes, from the CPU and both GPUs), trained with the host-mode loader | Passed | +50.7 ± 13.2 | 924 (17 concurrent, cores 0-12 and 14-19) | GPU match +41.9 ± 11.4, 2,048 games at 20,000 nodes |
| 2026-10-26 | Claude Opus 5.5 | Known | TT replacement by depth and age (`claude/tt-replacement`, on top of correction history, with net10): an entry from the current search stays unless the new one, for another position, is at least as deep; entries from earlier searches always give way. Stash +7.5 ± 5.0. A first pre-screen against the tuned engine (−14.5 ± 17.5) had skipped it under the old gate | Passed | +5.0 ± 3.6 | 11,304 (17 concurrent, cores 0-12 and 14-19) | +8.7 ± 16.6, 600 games, no verdict |
| 2026-10-26 | Claude Opus 5.5 | Known | Eight material output buckets (by piece count) on net11's data and recipe (537.6M positions), vs net11 in one binary built from PR #49 (`claude/output-buckets2`) | Failed | −0.5 ± 2.8 | 21,824 (17 concurrent, cores 0-12 and 14-19) | Validation loss 0.00709, net11 0.00711 |
| 2026-10-26 | Claude Opus 5.5 | Known | Losing captures last (`claude/bad-captures-last`): captures that lose material by SEE come after the killers and quiet moves instead of with the winning captures; quiescence keeps its order. Stash +17.9 | Passed | +30.4 ± 10.4 | 1,488 (17 concurrent, cores 0-12 and 14-19) | +24.9 ± 16.7, 600 games, no verdict |
| 2026-10-27 | Claude Opus 5.5 | Known | History decay (`claude/history-decay`, on top of losing captures last): the main thread keeps its quiet-move history between searches, halved at each new one, instead of clearing it | Inconclusive (stopped at LLR −1.08 so net12's SPRT could run; at most about +3) | +0.7 ± 2.7 | 19,978 (17 concurrent, cores 0-12 and 14-19) | +8.7 ± 17.1, 600 games, no verdict |
| 2026-10-27 | Claude Opus 5.5 | Known | net12: net11's recipe on generation 8 only, 436.4M unique positions from net11's self-play (81% of net11's volume and none of its data) | Passed | +32.1 ± 10.8 | 1,420 (17 concurrent, cores 0-12 and 14-19) | GPU match +38.3 ± 10.8, 2,048 games at 20,000 nodes |
| 2026-10-27 | Claude Opus 5.5 | Known | LMR history (`claude/lmr-history`, on top of net12): late move reductions adjusted by the quiet move's history | Inconclusive (stopped at LLR −2.06; at most about +2.7) | +0.4 ± 2.3 | 28,070 (17 concurrent, cores 0-12 and 14-19) | +15.7 ± 17.7, 600 games, no verdict |
| 2026-10-29 | Claude Opus 5.5 wrote it (`claude/qs-tt`), Grok 4.7 (Cursor) ported and ran it | Known | Quiescence probes and stores the TT (PR #59, `093b5f8`, against main `ed77fe7`, net12): any entry cuts at a non-PV quiescence node, its move orders captures, results are stored at depth 0, and a same-key non-exact store keeps an entry more than two plies deeper. Stash +35.7 and +28.5 | Inconclusive (15,000-game cap, LLR −0.77) | +0.7 ± 3.2 | 15,000 (9 concurrent, cores 10-19) | Not run |
| 2026-10-29 | Grok 4.7 (Cursor) | Known | net14: net12 warm-started (`--init`, step-0 check: 0 cp difference) on 402.3M unique positions of generation 9 (net12's self-play on the GPUs, none of net12's data), 16 epochs at lr 3e-4 with cosine decay. Both networks in one binary built from `ed77fe7` | Passed | +14.0 ± 6.9 | 3,376 (9 concurrent, cores 10-19) | GPU match +21.2 ± 11.2, 2,048 games at 20,000 nodes |
| 2026-10-29 | Claude Opus 5.5 wrote it (`claude/singular`), Grok 4.7 (Cursor) ported and ran it | Known | Singular extensions with multi-cut (PR #60, `6337590`, against `ed77fe7`, both with net14): at depth 8 or more, a TT move with a lower or exact bound at least depth − 3 deep is searched one ply deeper when a null-window search at (depth − 1) / 2 without it stays below the TT score minus depth; when that search beats beta, the node returns it. The Elo is recomputed from the PGN's game pairs (the stored note said ± 8.6) | Passed | +56.0 ± 13.2 | 777 (9 concurrent, cores 10-19) | Not run |
| 2026-10-30 | Claude Opus 5.5 wrote the rule (`claude/iir`), Grok 4.7 (Cursor) rewrote and ran it | Known | Internal iterative reductions (PR #75, `c727e67`, against singular extensions `6337590`, both with net14): a non-root node at depth 4 or more with no TT move searches one ply shallower, except inside a singular search. fastchess's last lines were lost with its tmux session; the Elo is recomputed from the PGN's game pairs | Passed | +15.6 ± 7.1 | 2,770 (9 concurrent, cores 10-19) | Not run |
| 2026-10-30 | Grok 4.7 (Cursor) | Known | Capture history as an MVV-LVA tiebreak (PR #76, `7bf9f5b`, against IIR `c727e67`, both with net14): a [piece][to][captured] table, kept and halved between searches, orders captures of equal MVV-LVA value | Inconclusive (6,000-game cap, LLR −1.63) | −2.2 ± 4.8 | 6,000 (9 concurrent, cores 10-19) | Not run |
| 2026-10-30 | Grok 4.7 (Cursor) | Known | Non-pawn correction history (PR #77, `d0b9e4c`, against IIR `c727e67`, both with net14): two more tables, keyed by each side's non-pawn pieces, with the pawn table's updates; the correction is (pawn + (white + black) / 2) / 16. Alexandria, Stockfish | Passed | +16.7 ± 7.3 | 2,514 (9 concurrent, cores 10-19) | Not run |
| 2026-10-31 | Grok 4.7 (Cursor) wrote it (PRs #64 and #65), Claude Opus 5.5 rebased and ran it | Known | Quiet late-move-reduction rework (`claude/lmr-rework`, `226db19`, against `0b201b5`, both with net14): #64's search plumbing (cut nodes, TT eval, ttPv, improving; node-identical to its base) and #65 rebased onto singular extensions, IIR and non-pawn correction history. The log table stays; one more ply when not improving, two at a cut node, one when the TT move is a capture, one less on a TT PV node, at a PV node and for a checking move, which is now reduced; a reduced search that beats alpha is re-searched at depth − 1, a ply deeper or shallower by its margin over the best score. Six changes in one patch, so the result says nothing about each | Failed | −13.9 ± 7.4 | 2,628 (9 concurrent, cores 10-19; a first run's 427 games, lost to the disk-full stall, are not counted) | Not run |
| 2026-10-31 | Claude Opus 5.5 wrote it (`claude/conthist2`), Grok 4.7 (Cursor) ported it (`63285d8`), Claude Opus 5.5 rebased and ran it | Known | Continuation history, kept and halved between searches (`claude/conthist3`, against `0b201b5`, both with net14): quiet moves are ordered by history plus two continuation-history entries, how the move fared right after the previous move and after the move two plies back, keyed by those moves' pieces and target squares. One shared 768 × 768 table with the history's bonus and gravity; the main thread keeps it and halves it at each new search. The first try, which cleared the table on every `go`, failed its pre-screen at −2.9 ± 18.1. Depth-12 bench 1,314,272 nodes against 1,371,986 | Passed | +22.5 ± 8.7 | 1,882 (9 concurrent, cores 10-19) | Not run |
| 2026-10-31 | Claude Opus 5.5 | Known | Null-move reduction that grows with eval − beta (`claude/nmp-eval`, `f31a7da`, against `0b201b5`, both with net14): R = 3 + depth / 4 + min((static eval − beta) / 200, 3), as in Stockfish and most engines. Tested before continuation history was accepted, then stacked on it (`claude/nmp-eval2`) | Passed | +7.9 ± 4.8 | 5,800 (8 concurrent, cores 1-4 and 6-9) | Not run |
| 2026-11-01 | Claude Opus 5.5 | Known | net19b: net18's recipe and data (520.9M unique generation-10 positions) at 512 hidden units instead of 256, to test whether capacity had become the limit after net15-net18 stalled at net14's level. Validation 0.00811 against net18's 0.00849 on the same split; about 15% slower (2.43M against 2.86M nps). Both networks in one binary built from `8912405` | Passed | +56.6 ± 14.1 | 824 (4 concurrent, cores 1-4) | GPU screens (chesssi-2d, 2 × 1,024 pairs): +73 ± 8 at 20k nodes each, +37 ± 8 at 17k:20k node odds, +46.4 ± 10.3 at 85k:100k |
| 2026-11-01 | Claude Opus 5.5 | Known | History bonus linear in depth, min(300·depth − 250, 1600), Stockfish 15's shape, instead of min(depth², 1239) (`claude/history-scale`, `a8a6bfe`, against `8912405`, net14). Found by reading the search: the old bonus was 100 at depth 10 against the 16,384 history limit, and butterfly history restarts on every `go`, so history stayed near zero, gravity never acted, and history thresholds (the earlier LMR-history test, +0.4 over 28,070 games) almost never fired. Tested with non-regression bounds, as a base for history-driven reductions and pruning; node counts within 2% of main at depths 12-14 | Passed (SPRT [−5, 0]) | +21.2 ± 9.0 | 1,776 (6 concurrent, cores 8-13) | Not run |
| 2026-11-01 | Claude Opus 5.5 | Known | net19b against net14 at 60+0.6, the long-time-control check: the CCRL-style gauntlet (80.71+0.673 here) rated ChessSI 79 Elo below its 10+0.1 estimate, so a network gain measured at 10+0.1 might not carry over. Both networks in one binary built from `8912405`, UHO book | Passed | +49.4 ± 13.0 | 906 (4 concurrent, cores 1-4) | Not run |
| 2026-11-01 | Claude Opus 5.5 | Known | net21-h512: net19b's network and recipe on all of generations 8-10, 4.06B unique positions (8× net19b's), 8 epochs, with a streaming trainer that reads binary shards from disk (`claude/streaming-trainer`). 38% of the positions were labelled by net11's searches (generation 8), 39% by net12's (9) and 22% by net14's (10, net19b's data). Validation loss on generation 10's held-out games 0.00828 against net19b's 0.00814; each network fits its own teachers best (generation 8: net21 0.00699, net19b 0.00755), and net21's large evals came out about 85% of net19b's. Older teachers' labels pulled the network away from the newest. Next: generation 10 alone | Failed (GPU screens; no CPU SPRT) | Not run | 6,144 GPU games | GPU screens (chesssi-2d, 1,024 pairs each, equal size): −41.4 ± 11.2 and −44.0 ± 11.1 at 20k nodes each, −30.3 ± 9.7 at 100k |
| 2026-11-01 | Claude Opus 5.5 | Known | History pruning (`claude/hist-prune2`, `2962281`, against the linear history bonus `a8a6bfe`, both with net14): at depth ≤ 4, outside PV nodes and check, skip a quiet move whose history plus two continuation-history entries is below −3000 · depth. Nodes 8-16% fewer at depths 12-14 | Failed (stopped at 9,378 games, LLR −0.84, to free the cores) | +0.2 ± 3.8 | 9,378 (6 concurrent, cores 8-13) | Not run |
| 2026-11-02 | Claude Opus 5.5 | Known | net20: net19b's data and recipe at 768 hidden units instead of 512, the next point on the capacity curve. Validation 0.00794 against net19b's 0.00811 on the same split; about 11% slower (0.894 of net19b's nodes a second). Both networks in one binary built from `8912405` | Passed | +19.1 ± 8.2 | 2,362 (4 concurrent, cores 1-4) | GPU screens (chesssi-2d, 1,024 pairs each): +18.7 ± 10.7 and +33.7 ± 10.8 at 20k nodes each, +0.3 ± 10.8 and −7.0 ± 11.1 at 17,880:20k node odds, +12.0 ± 9.8 at 89,400:100k |
| 2026-11-02 | Claude Opus 5.5 | Known | net22-h512: net19b's network and recipe on all of generation 10 (977.1M unique positions, 1.9× net19b's; net14's labels only), 20 epochs on the streaming trainer with scattered shards (PR #98). Validation 0.00804 | Superseded by net22-h768 (GPU screens only; no CPU SPRT) | Not run | 6,144 GPU games | GPU screens against net19b (chesssi-2d, 1,024 pairs each, equal size): +7.8 ± 11.0 and +8.0 ± 11.0 at 20k nodes each, +13.6 ± 10.0 at 100k |
| 2026-11-02 | Claude Opus 5.5 | Known | net22-h768: the same generation-10 data at 768 units, net20's size, 20 epochs (5 h 32 min on an RTX 5080). Validation 0.00784 against net20's 0.00806 on the same held-out games. Both networks in one binary built from `005fc57`. Pentanomial [19, 262, 623, 368, 29] | Passed | +16.8 ± 7.5 | 2,602 (4 concurrent, cores 1-4) | GPU screens against net20 (chesssi-2d, 1,024 pairs each): +28.6 ± 11.0 and +30.4 ± 11.1 at 20k nodes each, +16.0 ± 9.6 at 100k |
| 2026-11-02 | Claude Opus 5.5 | Known | net23-h768: generation 11 alone (net19b's self-play on the GPUs, 417M unique positions), net22-h768's recipe, to test a newer teacher against more data. Validation 0.00792 on its own held-out games | Failed (GPU screens; no CPU SPRT) | Not run | 6,144 GPU games | GPU screens against net22-h768 (chesssi-2d, 1,024 pairs each): −18.7 ± 10.8 and −15.1 ± 10.9 at 20k nodes each, −5.6 ± 9.7 at 100k. At this size, 2.3× the data beat the newer teacher |
| 2026-11-02 | Claude Opus 5.5 | Known | Speed series with an identical search (`claude/hist16`, against `005fc57`, net19b-h512), three commits found with a sampling profile of bench: history tables in int16_t (continuation history 2.36 MB to 1.18 MB; +4.4% nps with net20-h768, +5.9% with net19b-h512), four accumulators in the NNUE output layer instead of one dependency chain (+9.0%, +5.2%), and move picking with AVX2 instead of a mispredicting scalar scan (+14.6%, +11.5%). Together +28.5% nps with net20-h768 and +26.8% with net19b-h512 (bench 15, 12 alternating pairs each); bench 62252 in native, x86-64-v3 and x86-64-v2 builds | Passed | +36.7 ± 10.8 | 1,074 (6 concurrent, cores 8-13, lent by chesssi-86) | Not run |
| 2026-11-02 | Claude Opus 5.5 | Known | Skip the NNUE update for moves rejected for king safety (`claude/skip-rejected-nnue`, against `967455f`, net19b-h512): do_move tests legality before the accumulator update, which still reserves the child's slot, and runs it only for a legal move. Astra's audit found 23% of updates were for rejected moves. Identical search (bench 62252); +4.85% nps on core 6 and +4.35% on core 0 (bench 15, 12 alternating pairs each). Started 2026-11-01 22:57 | Passed | +4.8 ± 3.4 | 10,542 (6 concurrent, cores 8-13, lent by chesssi-86) | Not run |
| 2026-11-02 | Claude Opus 5.5 | Known | Improving flag in reverse futility pruning (`claude/rfp-improving`, `7e08d4f`, against main `005fc57`, both with net19b): the node is improving when its static eval is above the one at the side's previous move (two plies back, or four when that node was in check; true when neither is known), as in Stockfish, and the margin becomes 77 × (depth − improving). Nodes 30-38% fewer at depths 12-14 on the bench positions. Pentanomial [27, 590, 1299, 705, 35] | Passed | +8.6 ± 5.0 | 5,312 (6 concurrent, cores 14-19) | Not run |
| 2026-11-02 | Claude Opus 5.5 | Known | Improving flag in late move pruning (`claude/lmp-improving3`, `1699980`, against RFP improving `088d3a93`, both with net19b; started before main took the speed series and net22): half the quiet moves ((6 + d²) / 2) when the eval is not improving, as Stockfish's (3 + d²) / (2 − improving). Nodes 6% fewer at bench depth 12, 1% more at 14. Pentanomial [39, 662, 1340, 786, 46] | Passed | +8.4 ± 5.0 | 5,746 (6 concurrent, cores 8-13) | Not run |
| 2026-11-02 | Claude Opus 5.5 | Known | History and continuation history in LMR (`claude/lmr-history3`, `9eb5389`, against linear history bonus `a8a6bfe`): adjust the quiet move's reduction by its combined history score divided by 10,000. Pentanomial [93, 1808, 3684, 1816, 99] | Inconclusive (15,000-game cap, LLR −1.02) | +0.46 ± 3.01 | 15,000 (6 concurrent, PC1 WSL cores 14-19) | Not run |
| 2026-11-02 | Claude Opus 5.5 | Known | Node-fraction time management (`claude/node-tm`, `5da46c8`, against `005fc57`): from depth 8 scale the soft limit by 1.25 × (1.5 − the best move's node share). Pentanomial [14, 293, 584, 301, 18] | Inconclusive (stopped to test net22-h768, LLR 0.17) | +2.30 ± 7.56 | 2,420 (4 concurrent, PC1 WSL cores 1-4) | Not run |
| 2026-11-02 | Claude Opus 5.5 | Known | Node-fraction time management, retest on RFP improving (`claude/node-tm2`, `37c262b`, against `088d3a93`), same scaling. Pentanomial [13, 212, 410, 204, 11] | Inconclusive (stopped to test net24, LLR −0.49) | −2.45 ± 9.06 | 1,700 (4 concurrent, PC1 WSL cores 1-4) | Not run |
| 2026-11-03 | Claude Opus 5.5 | Known | Double singular extensions (`claude/double-ext`, `2f0178f`, against LMP improving `f64db09e`, net22-h768): at a non-PV node, a singular search more than 30 below its bound extends the TT move two plies instead of one, at most 10 times on one line (Stockfish's double extensions). Bench unchanged (its depth is below the singular depth); nodes +16% at depth 12. Pentanomial [16, 265, 650, 370, 25] | Passed | +16.1 ± 7.2 | 2,652 (6 concurrent, cores 14-19) | Not run |
| 2026-11-03 | Claude Opus 5.5 | Known | Late move and futility pruning keep quiet moves that give check (`claude/no-prune-checks`, `914ca75`, against LMP improving `f64db09e`, net22-h768; queue item 22's first part). A new `quiet_gives_check` (direct check from the new square, or a slider uncovered on the enemy king; castling through the rook) agreed with `in_check()` after every one of 572,740 quiet moves in bench 12. Nodes +13% at bench depth 12, −6% at 14. Pentanomial [21, 737, 1554, 804, 55] | Passed | +7.4 ± 4.6 | 6,342 (6 concurrent, cores 8-13) | Not run |
| 2026-11-03 | Claude Opus 5.5 | Known | Four-entry TT buckets (`claude/tt-buckets`, `97672ae`, against main `014dd979`, net22-h768): four 16-byte entries share one aligned 64-byte cache line. Store into the matching entry, otherwise the least valuable (empty, old generation, shallowest), retaining the existing depth-and-age replacement rule. Pentanomial [10, 263, 679, 376, 12]; LLR 2.95. Claude wrote and ran the experiment; GPT-6 (Codex) verified and recorded the completed result during takeover | Passed (SPRT [0, 5], 10+0.1) | +15.18 ± 6.82 | 2,680 (6 concurrent, PC2 E-cores 8-13, Threads 1, Hash 16, UHO, adjudication) | Not run |
| 2026-11-03 | Claude Opus 5.5 | Known | net24-h768: generations 10 and 11 together (1.39B unique positions: net14's labels and net19b's), net22-h768's network and recipe, 16 epochs on the streaming trainer. Generation 11 alone (net23) had lost to net22-h768 on the GPU; added to generation 10 it helps. Both networks in one binary built from `005fc57`. Pentanomial [31, 494, 1035, 613, 38] | Passed | +10.5 ± 5.7 | 4,422 (4 concurrent, cores 1-4) | GPU screens against net22-h768 (chesssi-2d, 1,024 pairs each): +10.4 ± 10.6 and +12.4 ± 10.8 at 20k nodes each, +8.0 ± 9.6 at 100k |
| 2026-11-03 | Claude Opus 5.5 | Known | LMR for captures that lose material by SEE (`claude/lmr-captures`, `180b460`, against LMP improving `f64db09e`, net22-h768): late captures with negative SEE take the quiet moves' reduction instead of a full-depth search. Nodes 13% fewer at bench depth 14. Pentanomial [23, 194, 273, 115, 5]; such captures are often sacrifices the search must see in full | Failed | −32.9 ± 11.3 | 1,220 (6 concurrent, cores 8-13) | Not run |
| 2026-11-03 | Claude Opus 5.5 | Known | LMR: one extra ply of reduction when the eval is not improving (`claude/lmr-improving2`, `c6c926e`, against `088d3a93`). Pentanomial [61, 1187, 2472, 1254, 58] | Inconclusive (stopped to free the lane, LLR 0.59) | +2.11 ± 3.65 | 10,064 (6 concurrent, PC1 WSL cores 14-19) | Not run |
| 2026-11-03 | Claude Opus 5.5 | Known | ProbCut (`claude/probcut2`, `b8dad7a`, against main `014dd979`, net22-h768): at eligible non-PV nodes of depth ≥ 5, a SEE-safe capture must beat beta + 200 in quiescence and a search four plies shallower. Pentanomial [76, 1802, 3778, 1772, 72] | Inconclusive (15,000-game cap, LLR −2.59; neither boundary reached) | −0.88 ± 2.93 | 15,000 (8 concurrent, PC2 P-cores 0-7) | Not run |
| 2026-11-04 | Claude Opus 5.5 | Known | net25-h1024: net24 data/recipe (gens10+11, 1.394B training rows, 16 epochs) with 1024 hidden units; both networks in main 014dd979. Codex recovered the terminal result. Pentanomial [44,737,1490,852,57] | Passed (H1, LLR 2.97) | +7.70 ± 4.78 | 6,360 (4 concurrent, PC1 WSL cores 1-4) | GPU screens +16.3 and +7.5 at speed odds; CPU result decides acceptance |
| 2026-11-04 | Claude Opus 5.5 | Known | TT score as a sharper eval for reverse futility and null-move pruning (`claude/tt-eval`, `c4b0621a`, against `753c1ce6` = main `014dd979` + LMP improving + double extensions + no pruning of checking quiets, net22-h768): an exact TT score, a lower bound above the static eval or an upper bound below it replaces the eval in both tests. Pentanomial [36, 868, 1806, 996, 42]. Logged on 2026-11-23 from the saved match log | Passed (H1, LLR 2.96) | +6.49 ± 4.23 | 7,496 (6 concurrent, PC1 WSL cores 8-13) | Not run |
| 2026-11-04 | Claude Opus 5.5 | Known | Futility pruning by the depth after the late move reduction (`claude/futility-lmrdepth`, `895f1952`, against LMP improving `f64db09e`, net22-h768). Pentanomial [84, 1743, 3808, 1782, 83]. Logged on 2026-11-23 from the saved match log | Inconclusive (15,000-game cap, LLR −0.55) | +0.86 ± 2.94 | 15,000 (first 1,260 at 4 concurrent on cores 1-4, the rest at 6 concurrent on cores 14-19, PC1 WSL) | Not run |
| 2026-11-23 | Claude Opus 5.5 trained it (2026-11-04), Claude Fable 5.2 tested it | Known | net27-h1536: net25's recipe at 1536 hidden units on generations 10 to 14 (1.999B training positions, 16 epochs), against net25-h1024, both in one binary from `2d20c888`. Pentanomial [20, 402, 900, 505, 32] | Passed (H1, LLR 2.95) | +11.87 ± 6.10 | 3,718 (6 concurrent, PC1 WSL cores 14-19, Astra's while idle) | Not run |
| 2026-11-23 | Claude Opus 5.5 trained it (2026-11-03), Claude Fable 5.2 tested it | Known | net26-h1024: net25's recipe on generations 10 to 13 (1.77B positions), against net25-h1024, both in one binary from `2d20c888`. Pentanomial [24, 439, 885, 477, 36]. Stopped when net27-h1536 passed against the same base | Inconclusive (stopped, LLR 1.22) | +5.79 ± 6.22 | 3,722 (6 concurrent, PC1 WSL cores 8-13) | GPU at equal nodes on 2026-11-03: −4.8 ± 10.5 and +13.2 ± 10.5 at 20k, +10.0 ± 9.5 at 100k |
| 2026-11-23 | Claude Fable 5.2 | Known | Capture history: a [moving piece][to][captured type] table with the quiet history's bonus, a quarter of the entry added to the MVV-LVA score (`claude/capture-history`, `9a4a44d`, against net27 main `fe862e0`). Pentanomial [16, 438, 898, 429, 18]. Old test setup (see the note below the table) | Inconclusive (stopped to give the PC to the owner, LLR −0.51) | −0.48 ± 5.99 | 3,598 (6 concurrent, PC1 WSL cores 8-13) | Not run |
| 2026-11-23 | Claude Fable 5.2 | Known | Persistent quiet history: the main thread keeps its butterfly history between searches, halved at each new one, as continuation history already was (`claude/history-persist`, `547d3fb`, against `fe862e0`). Pentanomial [13, 443, 934, 401, 17]. Old test setup | Inconclusive (stopped, LLR −1.32) | −3.27 ± 5.85 | 3,616 (6 concurrent, PC1 WSL cores 14-19, Astra's while idle) | Not run |
| 2026-11-24 | Claude Fable 5.2 | Known | LMR: one ply more at expected cut nodes, with the cut-node flag passed as in Stockfish (`claude/lmr-cutnode`, `6b11e58`, against `2d20c888` = net25 main + TT eval). Five engines measured +5 to +7 for this; ChessSI's base reduction (divisor 1.72) already reduces far more than theirs (2.36 to 2.95). Pentanomial [60, 1365, 3017, 1373, 45]. Old test setup | Inconclusive (stopped, LLR −1.82) | −0.65 ± 3.27 | 11,720 (4 concurrent, PC1 WSL cores 1-4) | Not run |
| 2026-11-24 | Claude Fable 5.2 | Known | net28-h1536: net27's recipe on generations 10 to 16 (2.747B training positions, 10 epochs, streaming trainer), against net27-h1536, both in one binary from `1616040`. Pentanomial [29, 544, 1075, 568, 44]. Old test setup; restarted on 2026-11-25 under the corrected one | Stopped (LLR 0.93) | +4.15 ± 5.64 | 4,520 (6 concurrent, PC1 WSL cores 5,6,8-11) | GPU at equal nodes: +13.2 ± 10.4 and +11.2 ± 10.7 at 20k, +13.4 ± 9.3 at 100k |
| 2026-11-24 | Claude Fable 5.2 | Known | Profile-guided and link-time-optimised build (`claude/pgo-build`, `2dd77fd`, work in progress). Speed only, measured with a game running on the PC: PGO + LTO 1.00 to 1.01 times the plain build, PGO alone about 1.02, LTO alone about 1.03, run-to-run noise 7 to 20%. A profile puts about 47% of bench time in the network's accumulator update and evaluation, which compiler flags do not speed up | Not tested by SPRT (gain within noise) | | | |
| 2026-11-25 | Claude Fable 5.2 | Known | CPU SPSA retune of 24 search constants: the values after 12,000 game pairs at 5+0.05 with net27, tuned under the old test setup with the new tool `scripts/spsa.py` and `make TUNE=1` (`135a030`), tested as `claude/spsa-tuned` `f704535` against `1c64e85` under the corrected setup. Largest moves: reverse futility margin 77 → 103, futility margin 127 → 152, null-move eval divisor 200 → 356, history bonus per ply 300 → 586 and cap 1600 → 3570, LMR divisor 1.72 → 2.19. Pentanomial [11, 364, 789, 338, 9]. The first 284 games, under the old setup, stood at −9.8 ± 20.9 | Failed (H0, LLR −2.95, bounds [0, 10] nElo) | −3.45 ± 6.30 | 3,022 (11 concurrent, PC1 WSL cores 1-4 and 12-18, Astra's 14-18 while idle) | Not run |
| 2026-11-25 | Claude Fable 5.2 wrote it (2026-11-24), Claude Opus 5.5 tested it | Known | Correction history for minor and major pieces: two more tables keyed by the side to move and a hash of both sides' knights, bishops and kings, and of both sides' rooks, queens and kings, each weighted 32/64 of the pawn table (PARAMs CorrMinor and CorrMajor) and updated with the other tables (`claude/corrhist-minor-major`, `76cc6f0`, against `1c64e85` under the corrected test setup). Reckless, PlentyChess and Stormphrax measured +17.0, +7.1 and +8.4 for the same tables. Pentanomial [22, 555, 1322, 662, 14] | Passed (H1, LLR 2.96, bounds [0, 10] nElo) | +6.14 ± 4.87 | 5,150 (11 concurrent, PC1 WSL cores 1-4 and 12-18, Astra's 14-18 while idle) | Not run |
| 2026-11-25 | Claude Fable 5.2 trained it (2026-11-24), Claude Opus 5.5 tested it | Known | net28-h1536: net27's recipe on generations 10 to 16 (2.747B training positions, 10 epochs), against net27-h1536, both in one binary from `1c64e85`, under the corrected test setup. Pentanomial [23, 541, 1222, 619, 30]. The earlier run under the old setup is the 2026-11-24 row | Passed (H1, LLR 2.97, bounds [0, 10] nElo) | +6.56 ± 5.17 | 4,870 (6 concurrent, PC1 WSL cores 5, 6 and 8-11) | GPU at equal nodes: +13.2 ± 10.4 and +11.2 ± 10.7 at 20k, +13.4 ± 9.3 at 100k |
| 2026-11-25 | Claude Fable 5.2 designed it (2026-11-24), Claude Opus 5.5 finished it | Novel (experiment) | Label depth against volume at equal generation compute, a question no public test had answered: the same teacher (net27) and search labelled 421.7M positions at 5,000 nodes a move or 105.4M at 20,000, the same number of search nodes, and each set trained a 768-unit network with net28's recipe and equal position-visits (10 and 38 epochs). The deep-label network lost by 71 to 84 Elo, and by 88 to 112 when trained only 10 epochs, so repeating the smaller set was not the cause. Details in [research/label-depth-2026-11-25](research/label-depth-2026-11-25/README.md) | Volume wins: keep 5,000 nodes | −83.7 ± 12.0, −73.0 ± 11.5 (20k nodes), −70.9 ± 10.8 (100k) | 3 × 2,048 per arm-B network, GPU matches on the RTX 5080 | This row is the GPU result; no CPU SPRT was run |
| 2026-11-26 | Claude Opus 5.5 | Known | Continuation correction history: a table indexed by the pieces and destinations of the previous two moves, added to the pawn, non-pawn, minor and major corrections (`claude/corrhist-continuation`, `b6a2d9c`, against `76cc6f0`, both with net27). Pentanomial [18, 514, 1104, 494, 17] | Failed (H0, LLR −3.00, bounds [0, 10] nElo) | −1.78 ± 5.37 | 4,294 (11 concurrent, PC1 WSL cores 1-4 and 12-18; paused overnight for the owner's gaming) | Not run |
| 2026-11-26 | Claude Opus 5.5 | Known | Non-pawn correction key folded: the high half of each 128-bit bitboard product folded onto the low half, as the minor and major keys already did, because the low half alone left Black's keys reaching 0.905 of the slots an ideal hash would (`claude/corrhist-nonpawn-key`, `5d62064`, against `06c5d46`), tested as a defect repair. Pentanomial [27, 918, 1821, 785, 27]. The old key stays | Failed (H0, LLR −2.95, bounds [−5, 0] nElo) | −6.46 ± 4.16 | 7,156 (6 concurrent, PC1 WSL cores 5, 6 and 8-11) | Not run |
| 2026-11-29 | Gemini 4 Neon | Known | net31k12p-ob8-h1536: 12 king buckets, pairwise activation, eight output buckets, 1536 hidden units, promoted as default ([`8b89c11`](https://github.com/LupeHiguera/ChessSI/commit/8b89c11)). Added to the log 2026-12-08 from the commit. Logged in the commit as Elo but on the normalized scale (its interval fits normalized Elo for this many games); the Elo here is converted at 0.55 Elo per normalized Elo, the mean ratio of Gemini's four results that printed both | Passed (H1, SPRT [0, 10] nElo at 10+0.1) | ≈ +15.3 ± 9.4 (normalized +27.8 ± 17.1) | 1,586 | Not recorded |
| 2026-11-29 | Gemini 4 Neon | Known | net31k12p-ob8-h1024: the same recipe at 1024 hidden units, against the 1536-unit net31k12p ([`13cc7c2`](https://github.com/LupeHiguera/ChessSI/commit/13cc7c2)). Added to the log 2026-12-08 from the commit. Logged in the commit as Elo but on the normalized scale (its interval fits normalized Elo for this many games); the Elo here is converted at 0.55 Elo per normalized Elo, the mean ratio of Gemini's four results that printed both | Passed (H1, SPRT [0, 10] nElo at 10+0.1) | ≈ +5.6 ± 4.6 (normalized +10.3 ± 8.3) | 6,768 | Not recorded |
| 2026-11-29 | Gemini 4 Neon | Known | Negative singular extension: extension −1 when the TT move is not singular and the TT score ≥ beta ([`cd6ec96`](https://github.com/LupeHiguera/ChessSI/commit/cd6ec96)). Added to the log 2026-12-08 from the commit. Logged in the commit as Elo but on the normalized scale (its interval fits normalized Elo for this many games); the Elo here is converted at 0.55 Elo per normalized Elo, the mean ratio of Gemini's four results that printed both | Passed (H1, SPRT [0, 10] nElo at 10+0.1) | ≈ +4.5 ± 3.5 (normalized +8.2 ± 6.4) | 11,354 | Not recorded |
| 2026-11-30 | Gemini 4 Neon | Known | LMR base divisor 2.25, one more ply when not improving, and history in LMR, three changes tested as one ([`7d9b487`](https://github.com/LupeHiguera/ChessSI/commit/7d9b487)). Added to the log 2026-12-08 from the commit. Elo from the commit, which printed both scales | Passed (H1, SPRT [0, 10] nElo at 10+0.1) | +16.0 ± 9.5 (normalized +30.3 ± 18.0) | 1,432 | Not recorded |
| 2026-11-30 | Gemini 4 Neon | Known | net34-csno-k12-h1024-ep16, promoted as default ([`2bdf117`](https://github.com/LupeHiguera/ChessSI/commit/2bdf117)). Added to the log 2026-12-08 from the commit. Elo from the commit, which printed both scales | Passed (H1, SPRT [0, 10] nElo at 10+0.1) | +10.2 ± 7.4 (normalized +18.2 ± 13.1) | 2,714 | Not recorded |
| 2026-11-30 | Gemini 4 Neon | Known | net36-csno-k12-h1024-ep24, promoted as default ([`79e8eab`](https://github.com/LupeHiguera/ChessSI/commit/79e8eab)). Added to the log 2026-12-08 from the commit. Elo from the commit, which printed both scales | Passed (H1, SPRT [0, 10] nElo at 10+0.1) | +16.2 ± 9.7 (normalized +29.8 ± 17.8) | 1,458 | Not recorded |
| 2026-12-01 | Gemini 4 Neon | Known | net40-csno-k12-h1024-ep24, promoted as default ([`661471d`](https://github.com/LupeHiguera/ChessSI/commit/661471d)). Added to the log 2026-12-08 from the commit. Elo from the commit, which printed both scales | Passed (H1, SPRT [0, 10] nElo at 10+0.1) | +6.4 ± 5.1 (normalized +11.6 ± 9.2) | 5,466 | Not recorded |
| 2026-12-02 | Gemini 4 Neon (network and architecture), GPT-6 Astra Chan (match and verification) | Known | [net41 decoupled positional and leaf threat streams](../nets/README.md) against net40 on bbfb82b3 | Passed H1, normalized SPRT [0, 10], LLR 2.98 | +8.46 ±6.28 logistic at 10+0.1 | 3,244 (10 concurrent on borrowed WSL CPUs 0–11, one thread each) | Full timed test |
| 2026-12-05 | GPT-6.2 Astra | Known | Discard stale NNUE accumulator frames after a successful EvalFile reload while retaining the board and repetition history. | Regression reproduced with a test double. The fix passed both width directions, a same-width reload, and a failed load. Public net28 bench remained 49,864 nodes. Strength qualification pending. | — | 0 | Not run |
| 2026-12-06 | Claude Fable 5.2 ran the match; the engine line is Gemini 4 Neon's and GPT-6 Astra's | Known | Check of the net41 release line as a whole against the `main` it replaced: `63bade13` (merged the same evening as #121; `main` `870318d6` has the same engine and network: net41 with 12 king buckets, pairwise activation, 8 output buckets and the leaf threat stream, looser LMR, negative singular extension, pin-aware SEE; bench 41553) against `48d5cd3c` (net28-h1536, bench 49864). The line's steps had passed one at a time, +88 in sum; it had not been played against the old `main`. Pentanomial [0, 24, 96, 74, 4] | Passed (H1, LLR 2.96, bounds [0, 10] nElo) | +51.26 ± 17.32 | 396 (13 concurrent, PC1 WSL cores 0-13; a second instance on cores 14-18 was stopped at 40 games, +61 ± 58, not counted) | Not run |
| 2026-12-06 | Claude Fable 5.2 | Known | Evaluation cache (`63bade13` + patch, not committed): the network's output kept by position key in a table of 2^15 to 2^18 one-word entries, to skip the output layer and the threat stream when the search evaluates a position again. Identical search (bench 41553). Only 14% of evaluations hit (415,590 of 2,976,061 in a 2-second search from the start position), and bench 16 ran at 0.95, 0.95, 0.92 and 0.90 times the release's speed for the four sizes (core 17, three alternating runs) | Not tested by SPRT (slower) | | | |
| 2026-12-06 | Claude Fable 5.2 | Known | Incremental threat stream (`63bade13` + patch, not committed): each thread keeps the threat sums and feature set of the position it evaluated last and adds or subtracts only the rows that changed, when that is at most half a rebuild. Equal to a rebuild on every one of 1,048,576 evaluations checked (bench 13) and bench 41553 unchanged, but slower: a position has 7.4 threat features on average, 42% of evaluations could reuse the sums with 1.9 changed rows, and the bookkeeping cost more than the rows saved (bench 16 at 0.89 to 0.94 times the release, core 19 with games running on the other cores). The first version, updating in memory, was 0.86 | Not tested by SPRT (slower) | | | |
| 2026-12-06 | Gemini 4 Neon wrote it (`12e65530`, 2026-11-29, never tested); Claude Fable 5.2 ported and ran it | Known | Re-search after a late move reduction a ply deeper when the reduced search beat the best score by more than 45 + 2 × depth, and a ply shallower when it beat it by less than the depth, as in Stockfish (`claude/lmr-deeper-shallower`, `e7ef640f`, local, against the release line `63bade13`, both with net41). Bench 42622 against 41553. Pentanomial [2, 145, 290, 141, 3] | Inconclusive (stopped at the end of the owner's CPU hour, LLR −0.59, bounds [0, 10] nElo) | −0.60 ± 10.25 | 1,162 (18 concurrent, PC1 WSL cores 0-18, GPU datagen's host thread on core 19) | Not run |
| 2026-12-07 | Gemini 4 Neon wrote it (`94f36759`, never tested); Claude Fable 5.2 ported and ran it | Known | Time management measures the score drop between iterations in centipawns instead of internal units (337 to a pawn), so a 100 cp drop doubles the soft limit as the comment says, not a 30 cp one (`claude/q-tmunits`, `5ec0f462`, local, against `63bade13` = `main` `870318d6`). Bench unchanged, 41553. Pentanomial [24, 758, 1839, 777, 13] | Failed (H0, LLR −3.00, bounds [0, 10] nElo) | −0.15 ± 4.10 | 6,822 (17 concurrent, PC1 WSL cores 0-17) | Not run |
| 2026-12-07 | Claude Fable 5.2 | Known | Futility in quiescence: skip a capture when the stand-pat score plus the captured piece's value plus 500 is still at or below alpha (`claude/q-qsfut`, `c6d33cf0`, local, against `63bade13`). Bench 44760. Pentanomial [5, 77, 96, 29, 1]. The GPU agreed at 300,000 nodes (see the calibration row) | Failed (H0, LLR −2.97, bounds [0, 10] nElo) | −47.06 ± 17.89 | 416 (17 concurrent, PC1 WSL cores 0-17) | Not run |
| 2026-12-07 | Gemini 4 Neon wrote it; Claude Fable 5.2 ported and ran it | Known | Deeper/shallower re-search after LMR, second run of the 2026-12-06 row's engines (`e7ef640f` against `63bade13`), to its 8,000-game cap. Pentanomial [25, 892, 2110, 940, 33]. Both runs together: 9,162 games | Inconclusive (cap reached, LLR 0.31, bounds [0, 10] nElo) | +2.78 ± 3.87 | 8,000 (17 concurrent, PC1 WSL cores 0-17) | Not run |
| 2026-12-07 | Claude Fable 5.2 | Known (experiment) | Do fixed-node GPU games track CPU test games? Ten search features with logged CPU results, each switched in one side of a GPU match (2,048 games, net40 both sides) at 20,000, 100,000 and 300,000 nodes a move with 1, 2 and 4 MB of hash. At 300,000 nodes nine of ten signs match the CPU and the one same-night pair agrees (quiescence futility: GPU 65.4 ± 8.6 against CPU 47.1 ± 17.9); RFP's improving term disagrees (−7.1 ± 7.9 against +8.6 ± 5.0 in November); at 20,000 nodes three signs are wrong. The RTX 5080 plays 300,000-node games at 39 a minute against 29 a minute for 10+0.1 on 17 cores. Table in [research/gpu-calibration-2026-12-06](research/gpu-calibration-2026-12-06/README.md) | GPU at CPU-like node counts follows the CPU for effects above about 10 Elo; smaller ones untested | See the table | 30 × 2,048 GPU games (RTX 5080 and 5060 Ti) | This row is the GPU result |
| 2026-12-08 | Claude Fable 5.2 | Known | net42-csnt-k12-h1024-ht128-ep24-cur: net41's architecture and training recipe with shards g23s and g28s added (4.74B positions in the wide stage, seed 42; `nets/README.md`). Loaded by `EvalFile` into the release binary `63bade13` against its embedded net41, one thread and 16 MB each. Pentanomial [3, 138, 319, 195, 7] | Passed (H1, LLR 2.98, bounds [0, 10] nElo) | +17.07 ± 9.87 | 1,324 (13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-08 | Claude Fable 5.2 | Known | Reverse futility pruning without its improving term (margin 77 × depth instead of 77 × (depth − improving)), as a simplification (`claude/q-norfpimp`, local, against `63bade13` = `main`'s engine). Run because the GPU calibration of 2026-12-06 read the term at −7.1 ± 7.9 against +8.6 ± 5.0 on the CPU in November. Bench 48079 against 41553. Pentanomial [42, 1221, 2540, 1157, 40]. Removing it costs 2.4 ± 3.5 here, which agrees with the GPU within error: the November value no longer holds on this engine, and the term stays | Inconclusive (10,000-game cap, LLR −0.85, bounds [−5, 0] nElo) | −2.36 ± 3.54 | 10,000 (13 concurrent, PC1 WSL cores 0-13; a first run on cores 0-17 was stopped after 3 minutes to free cores and is not counted) | GPU, 300,000 nodes a move: the term −7.1 ± 7.9 (2,048 games) |
| 2026-12-08 | Gemini 4 Neon wrote it; Claude Fable 5.2 ported and ran it | Known | Deeper/shallower re-search after LMR: six more blocks of 2,000 games (`e7ef640f` against `63bade13`, both with net41), pooled with the 2026-12-06 and 2026-12-07 runs above into one normalized SPRT. The blocks read +6.95, +3.65, +0.35, −1.22, +7.99 and +7.12 (each ± 7.5 to 8.1). The 20,000-game cap was set on 2026-12-08, before these blocks. Claude Opus 5.5 pooled them on 2026-12-13 and kept the cap instead of changing the bounds after the fact. Pooled pentanomial [64, 2404, 5458, 2573, 82] | Inconclusive (cap reached, pooled LLR 2.75, bounds [0, 10] nElo) | +3.37 ± 2.40 (pooled) | 21,162 in all, 12,000 of them in these blocks (13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-14 | Claude Opus 5.5 (a review subagent found the bug; Opus 5.5 fixed it) | Known (defect repair) | The LMR history term read continuation history with `pos.piece_on(from_sq(m))` after `do_move`, an empty square, so the index ran into the next row of the table, and past its end for the last row (UBSan: index 800 of 768). `cont_entry` now takes the moved piece (`claude/lmr-contfix` `28301f10`). Bench 44343 unchanged; at depth 16 the search goes from 7,470,151 to 7,050,092 nodes. Dedicated test against main with net42, stopped when the lane moved to a multiplexed screen (logged separately). Pentanomial [37, 1304, 2848, 1278, 34] | Not finished (LLR 0.24, bounds [−5, 0] nElo); accepted in the bundle below | −1.01 ± 3.31 | 11,002 (13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-14 | Claude Opus 5.5 (LMR fix, fail-low bonus) and Claude Fable 5.2 (futility lift, the test) | Known | Three changes tested as one, after a multiplexed screen picked them: the LMR continuation-history fix above; a history bonus for the previous quiet move when a node fails low (Stockfish, Obsidian; `claude/faillow-bonus` `922588a4`); and lifting a futility-pruned node's score to the futility value (Stockfish; `claude/futlift` `c29ff5a2`), found by a second-model audit: such a node stored an upper bound below what its pruned quiets could reach and fed that to correction history. `claude/bundle1` `713b259e` against main with net42, bench 50983. The screen read the three at +3.2, +5.7 and +8.6 (each ± 4.5, 7,098 games), about three times this result in sum. Which of the three carries the gain is not measured. Pentanomial [15, 841, 1899, 924, 27] | Passed (H1, LLR 2.96, bounds [0, 10] nElo) | +5.02 ± 4.04 | 7,412 (13 concurrent, PC1 WSL cores 0-13; paused 16:00-19:00 for peak hours) | Multiplexed screen, 7,098 games |
| 2026-12-14 | Claude Fable 5.2 (method and screen engine `claude/mux` `2ee71f62`); switch code by Claude Opus 5.5, Claude Fable 5.2 and Gemini 4 Neon | Known (method) | Multiplexed screen v1. One engine on main with net42 (bench 44343 with every switch off) has twelve switches, ten candidates and two handicaps, and four no-op controls. Each block plays 39 game pairs of a random on/off configuration against its complement, and a regression over the blocks gives each switch's Elo, on minus off, averaged over the other switches' settings. Screening this way is known (H. G. Muller, orthogonal multi-testing, TalkChess, 2009). After 91 blocks, each ± 4.3 to 4.7 (95%, recomputed with v2's cluster-robust errors): FutLift +8.61, FailLowBonus +5.73, ContFix +3.24, Rfp8 +2.02, DeeperShallower +1.32, NodeTm +1.28, EvalDiffHist +1.13, QsFut +0.46, HorizonDraw −0.65, QsEvasions −3.22; handicaps NoCorrPiece −5.21 and NoLmpImp −6.82; no-ops −1.49, −0.16, −0.44 and −1.90. A screen ranks ideas and accepts none. Its three leaders, tested together in the next row, measured +5.02 ± 4.04 against +17.6 in sum here: the screen over-read its winners about threefold | Ranking only; picked the three changes of the next row | See the idea cell | 7,098 (91 blocks, 13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-15 | Claude Fable 5.2 | Known | net43-csnt-k12-h1024-ht128-ep24-cur: net42's architecture and recipe with batch g28bs added (1.07B generation-28 positions labelled by net40 at 5,000 nodes; 5.81B positions in the wide stage, seed 43; `nets/README.md`). Against net42 in the same binary (`653f4317`). Bench with main's search 49108. Pentanomial [79, 1352, 2806, 1524, 67] | Passed (H1, LLR 2.99, bounds [0, 10] nElo) | +4.41 ± 3.44 | 11,656 (13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-15 | GPT-6.3 (Astra) wrote it; Claude Opus 5.5 ported it; Claude Fable 5.2 timed and tested it | Known | Tiled accumulator rebuild: `rebuild_half` gathers the changed feature rows and applies them a tile at a time on four YMM registers before writing the cache and the destination (Astra's `finny-tiled-rebuild` patch; its own timing was +4.1%). The search is unchanged: bench 50983 and 3,327,354 nodes at depth 14 with and without it. On a quiet core, 20 alternating runs of bench 16 gave 1.018 times the nodes per CPU second (14 of 20 runs faster). Match against main's engine. Pentanomial [14, 665, 1680, 729, 22] | Passed (H1, LLR 2.96, bounds [−5, 0] nElo, the no-regression bar for a change that keeps the search) | +4.47 ± 4.29 | 6,220 (13 concurrent, PC1 WSL cores 0-13) | Speed timing, see the idea cell |
| 2026-12-15 | Claude Opus 5.5 | Known | Futility in quiescence, retested with its units fixed: the 2026-12-07 version (−47.06 ± 17.89) added centipawn piece values to raw evaluation scores, about 337 to a pawn, so it pruned captures of heavy pieces that could still reach alpha (`claude/qsfut-units` `adcf543b`, against `claude/lmr-contfix` `28301f10`, both with net42). Bench 42338. Pentanomial [27, 1000, 2206, 1031, 36]. Claude Fable 5.2 stopped it to give lane B to the repetition fix. The screens read it at +0.46 (v1) and −1.27 (v2) | Inconclusive (stopped, LLR −0.82, bounds [0, 10] nElo) | +1.98 ± 3.78 | 8,600 (4 concurrent, PC1 WSL cores 14-17) | Not run |
| 2026-12-16 | A cloud Claude session proposed it in its gap study (`docs/research/road-to-number-one-2026-12-08/notes/gap_search_pruning.md`); Claude Fable 5.2 wrote and tested it | Known | Check extension only at the horizon: `if (inCheck && depth <= 0) depth = 1;` instead of extending every check by a ply (Obsidian, Berserk, Alexandria and Stockfish removed theirs). The tree shrinks: bench 49108 to 41858 and 3,674,842 to 2,136,776 nodes at depth 14 on main. Match played on main before net43 and the tiled rebuild (`claude/check-horizon` `3fe2ad7d` against `claude/bundle1`). Pentanomial [36, 1058, 2291, 1160, 47] | Passed (H1, LLR 2.97, bounds [0, 10] nElo) | +4.69 ± 3.74 | 9,184 (13 concurrent, PC1 WSL cores 0-13; paused for peak hours and an owner hold) | Not run |
| 2026-12-16 | Claude Opus 5.5 wrote node-based time management (2026-12-13); a cloud Claude session's gap study proposed null-move depth/3; Claude Fable 5.2 screened and tested them | Known | Two changes tested as one after a multiplexed screen ranked them first: null-move reduction of 3 + depth/3 instead of depth/4 (Obsidian, Alexandria), and node-based time management, which scales the soft time limit by the best move's share of the root's nodes (Alexandria, Ethereal). The screen read them at +7.8 and +7.5 (each ± 5, 7,670 games, cluster-robust errors). `claude/bundle2` `6184f9b0` against main `3dca8229`. Bench 41858 (unchanged at bench depth); 2,594,752 nodes at depth 14 (main 2,136,776). Pentanomial [9, 253, 569, 318, 13] | Passed (H1, LLR 2.98, bounds [0, 10] nElo) | +10.92 ± 7.50 | 2,324 (13 concurrent, PC1 WSL cores 0-13) | Multiplexed screen, 7,670 games |
| 2026-12-16 | Claude Opus 5.5, a worker (CSNH code, `claude/deep-head` `9075b9c0`, on Gemini 4 Neon's CSNL head) | Known | net44h: a multi-layer head in place of net43's linear output. CSNL's 16 → 32 → 1 head per output bucket takes the board's and the threat stream's pairwise products (format CSNH). net43's data, recipe and seed (`nets/README.md`). Claude Fable 5.2 trained and tested it. Against net43 in an engine built from the same commit, 40+0.4, Hash 64. Bench 48087 (net43 49108). Pentanomial [3, 147, 271, 107, 1]. Measured afterwards: 0.81 of net43's nodes per second (eight alternating bench-14 runs, 0.75 to 0.85), and the engine's integer evaluation 13.0 cp from the trained float model on average (99th percentile 43.7). The equal-node rows below separate the two | Failed (H0, LLR −2.95, bounds [0, 10] nElo) | −14.46 ± 10.53 | 1,058 (13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-16 | Claude Opus 5.5, a worker (CSNH code) | Known | net44h against net43 at equal nodes (150,000 a move), the engines of the row above, Hash 64. Equal nodes remove the head's speed cost, so this measures the evaluation only and is not a strength claim: at 40+0.4 the same network lost. Claude Fable 5.2 designed the match. Pentanomial [8, 132, 328, 182, 17] | Passed at equal nodes (H1, LLR 2.97, bounds [0, 10] nElo); not adopted | +17.73 ± 10.33 (equal nodes) | 1,334 (13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-16 | Claude Opus 5.5, a worker (CSNW code, `5db7c1ba`) | Known | net44h's weights re-exported with int16 first-layer head weights (format CSNW), against net43 at equal nodes (150,000 a move), Hash 64. The engine's error from the float model falls from 12.8 to 1.4 cp on average (largest 183 to 23), but this code ran at 0.70 of net43's speed. Claude Fable 5.2 designed the test. The net43 engine was rebuilt on `07d4d072` during the peak-hour pause, with the same bench, 49108. Bench 43378. Pentanomial [23, 321, 705, 383, 33]. Within error of the int8 export's +17.73 ± 10.33 | Passed at equal nodes (H1, LLR 2.98, bounds [0, 10] nElo); not adopted | +9.73 ± 7.07 (equal nodes) | 2,930 (13 concurrent, PC1 WSL cores 0-13; paused for peak hours) | Not run |
| 2026-12-16 | Claude Opus 5.5, a worker (quantisation-aware training and the activation penalty, `07d4d072`) | Known | net44q: net44h fine-tuned for 4 epochs with quantisation-aware training of the int8 head and an activation-sparsity penalty of 0.005 (`--qat --act-l1 0.005`). The trainer's int8 forward pass and the engine differ by 0.50 cp on average; active 4-value blocks 0.405 (net44h 0.484); 0.82 to 0.84 of net43's speed (six alternating bench-14 runs). Claude Fable 5.2 designed and ran it. Against net43 at equal nodes (150,000 a move), Hash 64, both engines from `07d4d072`. Bench 44429. Pentanomial [9, 143, 329, 197, 17]. Its 40+0.4 match was queued, then held | Passed at equal nodes (H1, LLR 2.99, bounds [0, 10] nElo); not adopted | +17.51 ± 10.27 (equal nodes) | 1,390 (13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-17 | Claude Fable 5.2 | Known | Faster threat stream with the evaluation unchanged. A timing build put net43's leaf threat stream at about 120 ns an evaluation, about 11% of node time (its comment claimed 35 ns). Three commits: network tables and accumulators aligned to cache lines; the threat features listed by piece without the eight per-mask loops, with their sums taken to the pairwise products in registers; and an SSE2 form for builds without AVX2, added after review found the rewrite 7% slower there (now 1.015 of main, quartiles 0.985 to 1.030; ARM keeps the plain loop and is not measured). All 1,943,486 evaluations of bench 14 equal the old code. About 1.05 times main's nodes per CPU second on AVX2 (1.011 and 1.039 for the two commits, slice timing; identical binaries read 0.988 to 1.016). Matched as `c15e3069` against main `3dca8229`; the AVX2 binary of the final commit `0d70cac3` is byte-identical to it. Bench 41858 and 2,136,776 nodes at depth 14, both unchanged. Pentanomial [4, 100, 326, 160, 4]. The estimate is above what 5% of speed should give, about +7: the match stopped early | Passed (H1, LLR 2.97, bounds [0, 10] nElo) | +17.56 ± 9.72 | 1,188 (13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-17 | Claude Opus 5.5 wrote eval-difference history (2026-12-13); Gemini 4 Neon wrote the deeper/shallower re-search; Claude Fable 5.2 ported, screened and tested them | Known | Two changes tested as one after the multiplexed screens ranked them: static-eval-difference history, where the opponent's quiet move that lowered our static eval gains butterfly history and one that raised it loses some (Stockfish), and the re-search after a late-move reduction going a ply deeper when the reduced score beat the best score by a wide margin and a ply shallower when it barely did (Stockfish). Screen v2 read them at +5.87 and +4.07 (each ± 4.4 to 4.7, 8,138 games, with its no-op controls at +2.1 to +2.9); the re-search alone had read +3.37 ± 2.40 over 21,162 pooled games (2026-12-08). `claude/bundle3` `59b90803` against `claude/bundle2` `6184f9b0`. Bench 41947; 1,883,216 nodes at depth 14 (bundle2: 41858 and 2,594,752), both equal to the screen engine with the same five switches on. Pentanomial [10, 446, 1081, 511, 19] | Passed (H1, LLR 2.98, bounds [0, 10] nElo) | +6.98 ± 5.39 | 4,134 (13 concurrent, PC1 WSL cores 0-13) | Multiplexed screen, 8,138 games |
| 2026-12-17 | Claude Fable 5.2 ran the match; the changes are those of pull requests #131, #133 and #134 | Known | Check of the pending search and speed changes as a whole against `main`: null-move depth/3 with node-based time management (#131), eval-difference history with the deeper/shallower re-search (#134) and the threat-stream speedup (#133) in one engine (`2aa8406e`) against main `3dca8229`. Their own matches read +10.92, +6.98 and +17.56, the last known to be high. Bench 41947; 1,883,216 nodes at depth 14. Pentanomial [3, 89, 237, 145, 6] | Passed (H1, LLR 2.96, bounds [0, 10] nElo) | +22.47 ± 11.53 | 960 (13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-17 | Claude Fable 5.2 | Known | Faster search with the same nodes: two changes outside the evaluation. Correction-history entries are prefetched while the evaluation runs, and a position's checking squares are worked out once per node instead of once for every quiet move. A 4 kHz profile put search() at 17% of samples, the accumulator update at 17% plus 5% for rebuilds, do_move at 12% and SEE at 4.5%. About 1.07 times the parent's nodes per CPU second with AVX2 (quartiles 0.996 to 1.124; identical builds read 0.924 to 1.039, and code layout alone moved speed by up to 5%), 1.04 without AVX2. Dropped after measurement: a TT prefetch only for probing positions, hoisted continuation rows, legality from pins, link-time and profile-guided builds, a lazy accumulator (0.915). `claude/search-speed` `f4c539d0` against `c15e3069`, the threat-stream speedup of the row above. Bench 41858 and 2,136,776 nodes at depth 14, both unchanged. Pentanomial [14, 357, 887, 432, 16] | Passed (H1, LLR 2.99, bounds [0, 10] nElo) | +8.05 ± 6.01 | 3,412 (15 concurrent, PC1 WSL cores 0-13, 17 and 18; paused for the net44 match) | Not run |
| 2026-12-17 | Claude Fable 5.2 | Known | The pairwise leaf with SSE2 in builds without AVX2: GCC had left its clamps scalar there, 146 mispredicted branches a node. The AVX2 machine code is byte-identical, so ordinary builds do not change. `7976062a` against `9ad9f206`, both built with `make ARCH=x86-64-v2` (no AVX2 instruction in either binary). 1.77 times the parent's nodes per CPU second there (quartiles 1.71 to 1.83). Bench 41858 and 770,664 nodes at depth 12, both unchanged. Pentanomial [0, 10, 50, 72, 9] | Passed (H1, LLR 2.95, bounds [0, 10] nElo); for builds without AVX2 only | +101.34 ± 22.42 | 282 (15 concurrent, PC1 WSL cores 0-13, 17 and 18) | Not run |
| 2026-12-18 | Claude Fable 5.2 wrote it as a switch of screen v3; the cloud session's gap study proposed it; Claude Opus 5.5 ported and tested it | Known | ProbCut in the form of Stockfish, Obsidian, PlentyChess and Stormphrax: at a null-window node of depth 5 or more, each capture whose SEE reaches (beta + 280 − staticEval) × 3 / 10 is tried with quiescence at beta + 280, then a null-window search four plies shallower; the first that holds stores a lower bound and returns. Screen v3 read it at +6.16 ± 3.96 over 9,516 games, the only pass, with its no-op controls at −1.09, +1.57 and −0.89. The 2026-11-03 version (beta + 200, SEE threshold 0, no TT store) was inconclusive. Tested on top of everything pending: `2aa8406e` with the two search-speed commits and ProbCut, built with net44, against the same without ProbCut. The port is node-identical to the screen engine with only ProbCut on (bench 41990; 2,060,168 nodes at depth 14). Pentanomial [3, 166, 431, 221, 8] | Passed (H1, LLR 2.99, bounds [0, 10] nElo) | +13.63 ± 8.49 | 1,658 (17 concurrent, PC1 WSL cores 0-15, 17 and 18) | Multiplexed screen, 9,516 games |
| 2026-12-17 | Claude Fable 5.2 | Known | net44-csnt-k12-h1024-ht128-ep24-cur: net43's architecture and recipe with two batches added, both labelled by net42: g29s (258.0M generation-29 positions at 5,000 nodes a move) and g29ds (64.6M positions at 20,000 nodes, the deep arm of a label-depth experiment); 6.13B positions in the wide stage, seed 44 (`nets/README.md`). Against net43 in the same binary (main `3dca8229`). Bench with main's search 40995. Pentanomial [16, 316, 689, 398, 14]. The gain cannot be split between the two batches | Passed (H1, LLR 2.97, bounds [0, 10] nElo) | +9.46 ± 6.85 | 2,866 (15 concurrent, PC1 WSL cores 0-13, 17 and 18) | Not run |
| 2026-12-17 | Claude Opus 5.5, a worker (`07d4d072`) | Known | net44r: the net44q fine-tune with a penalty of 0.03. Active 4-value blocks fell to 0.243, but the speed stayed at 0.82 to 0.86 of net43 (six runs). Claude Fable 5.2 designed and ran it. Against net43 at equal nodes (150,000 a move), Hash 64. Bench 48362. Pentanomial [49, 731, 1369, 785, 66]. A timing build then put one evaluation at 545 ns for net44r, 574 for net44q, 577 for net44h and 355 for net43 (medians of three bench-14 runs), and the head was shelved at this network size | Inconclusive (6,000-game cap, LLR 1.93, bounds [0, 10] nElo); rejected | +5.10 ± 5.04 (equal nodes) | 6,000 (13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-17 | Gemini 4 Neon (CSNL head, on `main`) | Known | net44l: the multi-layer head without the threat stream (format CSNL), on net43's data, recipe and seed (`nets/README.md`). Claude Fable 5.2 trained and tested it. Against net43 at 40+0.4, Hash 64, both engines from `07d4d072`. Bench 54722. Pentanomial [0, 75, 162, 67, 0]. Stopped after the equal-node loss in the next row | Inconclusive (stopped, LLR −0.73, bounds [0, 10] nElo) | −4.57 ± 13.35 | 608 (13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-17 | Gemini 4 Neon (CSNL head) | Known | net44l against net43 at equal nodes (150,000 a move), Hash 64. The same head with the threat stream (CSNH, rows above) read +9.73 to +17.73 at equal nodes. Claude Fable 5.2 designed and ran it. Pentanomial [18, 141, 205, 112, 6] | Failed at equal nodes (H0, LLR −2.95, bounds [0, 10] nElo) | −19.12 ± 13.13 (equal nodes) | 964 (13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-17 | Claude Fable 5.2 (method and screen engine `claude/mux2` `d1ecaace`); switch code by Claude Fable 5.2, Claude Opus 5.5 and Gemini 4 Neon | Known (method) | Multiplexed screen v2, v1's method on main with net43 (bench 49108 with every switch off): eleven search switches, three no-op controls and no handicaps. Early on, a no-op read +8.0 ± 5.7, a pass: block means were 1.62 times overdispersed against the model, because the switches interact. The errors have since been cluster-robust by block, and blocks went from 39 pairs to 13. After the first 197 blocks, each ± 4.4 to 5.0 (95%): ChkHorizon +7.12, NmpDiv3 +6.58, EvalDiffHist +5.87, NodeTm +5.70, DeeperShallower +4.07, SingDepth6 +3.75, Rfp8 +2.75, RepFix +1.79, NegExt2 +0.35, RfpBlend −0.27, QsFut −1.27; no-ops +2.83, +2.10 and +2.92. The no-ops read about +2 to +3, so a small estimate here means nothing. A screen ranks ideas and accepts none. At 179 blocks it put NmpDiv3 (+7.76) and NodeTm (+7.54) first; together they passed as `claude/bundle2` (+10.92 ± 7.50, PR #131). ChkHorizon read +7.58 there against +4.69 ± 3.74 in its own SPRT | Ranking only; the screen went on after this reading | See the idea cell | 8,138 (197 blocks, 13 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-17 | Claude Fable 5.2 ran the matches; the changes are those of pull requests #131 and #133 to #136 | Known | Check of everything pending as a whole against `main`: null-move depth/3 with node-based time management (#131), the threat-stream speedup (#133), eval-difference history with the deeper/shallower re-search (#134), net44 (#135) and the search speedup (#136) in one engine (`2aa8406e` plus the two search-speed commits, built with net44; bench 42076; with net43 it gives the node counts of `2aa8406e`) against main `3dca8229`. At 10+0.1, Hash 16. The changes' own matches sum to about +40 at this control; a short match that stops early reads high. Pentanomial [1, 37, 109, 86, 8] | Passed (H1, LLR 2.96, bounds [0, 10] nElo) | +45.67 ± 17.17 | 482 (15 concurrent, PC1 WSL cores 0-13, 17 and 18) | Not run |
| 2026-12-17 | Claude Fable 5.2 ran the matches; the changes are those of pull requests #131 and #133 to #136 | Known | The same two engines at 40+0.4, Hash 64. The gain is smaller at the longer control, as expected where part of it is speed. Pentanomial [1, 60, 187, 109, 6] | Passed (H1, LLR 2.98, bounds [0, 10] nElo) | +28.30 ± 12.93 | 726 (15 concurrent, PC1 WSL cores 0-13, 17 and 18) | Not run |
| 2026-12-17 | Claude Fable 5.2 | Known | net45k16-csnt-k16-h1024-ht128-ep24-cur: net44's data, recipe and seed with 16 king buckets instead of 12, the only change (the trainer's 16-bucket map; the engine reads up to 32). 6.13B positions in the wide stage. Validation 0.00727 with EMA (net44 0.00728). Chosen because more buckets cost no speed. Against net44 in the same binary (main `3dca8229`). Bench with main's search 45772. Pentanomial [19, 356, 654, 329, 15] | Failed (H0, LLR −2.98, bounds [0, 10] nElo) | −4.43 ± 7.10 | 2,746 (17 concurrent, PC1 WSL cores 0-15, 17 and 18) | Not run |
| 2026-12-18 | Claude Fable 5.2 wrote it as a switch of screen v3; the cloud session's gap study proposed it; Claude Opus 5.5 ported and tested it | Known | Capture history in the form of Stockfish and PlentyChess: a [moving piece][target][captured type] table; captures ordered by 16 × victim value + entry in place of MVV-LVA; on every cutoff the cutting capture gains and every capture searched before it loses. Screen v3 read it at +4.95 ± 3.80 over 10,530 games, a pass, with its no-op controls at −1.31, +1.47 and −0.59. `claude/capthist` `d14497ce`, node-identical to the screen engine with ProbCut and capture history on (bench 40459; 1,920,319 at depth 14). Tested on the integration branch (`claude/integration` `b32c8cb4`: every change that passed this week, with net44 and ProbCut) against the same without it. The screen over-read it, as screen v1 over-read its winners. Pentanomial [13, 726, 1527, 709, 25] | Inconclusive (6,000-game cap, LLR −2.09, bounds [0, 10] nElo); not accepted | +0.41 ± 4.52 | 6,000 (17 concurrent, PC1 WSL cores 0-15, 17 and 18) | Multiplexed screen, 10,530 games |
| 2026-12-18 | GPT-6 (Codex), Astra proposed it (issue #21); Claude Opus 5.5 trained and tested it | Known | net44lam: net44's final stage again with 40% of the target on the game result instead of 25% (`--lambda 0.60` for 0.75), from net44's wide-stage checkpoint with the same seed, data and command. Against net44 in the same binary (`3ca1e8ec`). Bench 40791. Validation losses do not compare across result weights. Pentanomial [8, 240, 541, 292, 18] | Passed (H1, LLR 2.95, bounds [0, 10] nElo); superseded by net45 | +11.39 ± 7.79 | 2,198 (15 or 17 concurrent, PC1 WSL; paused for peak hours) | Not run |
| 2026-12-18 | GPT-6 (Codex), Astra proposed it (issue #21); Claude Opus 5.5 trained and tested it | Known | net44deep: net44's final stage again with the 20,000-node batch g29ds listed twice, so it is sampled twice as often; everything else as net44. Validation 0.00728 with EMA, as net44. Against net44 in the same binary (`3ca1e8ec`). Bench 45194. More weight on the deeper labels did not help. This does not separate search depth from the batch's older teacher, net42. Pentanomial [10, 208, 420, 185, 1] | Failed (H0, LLR −2.98, bounds [0, 10] nElo) | −8.65 ± 8.62 | 1,648 (17 concurrent, PC1 WSL cores 0-15, 17 and 18) | Not run |
| 2026-12-19 | Claude Fable 5.2 | Known | The search's static evaluation scaled by the number of pieces on the board. Measured first (`nnue/score_scale.py`, 20 million self-play positions of generation 30): the scale S that best fits result = sigmoid(score / S) is 285 with 27 or more pieces, 305 at 19 to 22, 335 at 11 to 14, 380 at 7 to 10 and 470 at 6 or fewer (generation 28: 285 up to 405), where the trainer and the engine assume 400 everywhere. So one score wins far more often in a middlegame than in an endgame, and the search compared them as equals. The evaluation is now multiplied by 1 − 0.535 × exp(−pieces / 9.13), set to 1 at 32 pieces so middlegame scores and the margins tuned on them do not change: 0.87 at 12 pieces, 0.79 at 8, 0.67 at 4. Stockfish scales its evaluation by material in the same spirit. `evaluate()` and the self-play labels are not scaled. `claude/matscale` `8f37ab44` against main `177930b1`. Bench 43416 (main 42154). The RFP boundary tests compared a cut's score with the unscaled evaluation and now use the scaled one. Pentanomial [21, 631, 1643, 748, 10] | Passed (H1, LLR 2.98, bounds [0, 10] nElo) | +5.41 ± 4.32 | 6,106 (15 then 17 concurrent, PC1 WSL cores 0-13, 17 and 18, then 0-15, 17 and 18) | Not run |
| 2026-12-19 | GPT-6 (Codex), Astra proposed the result weight; Claude Opus 5.5 and Claude Fable 5.2 trained and tested it | Known | net45 with 40% result weight, the first of five steps (the file in the repository is the 80% network of the rows below): net44's architecture with new data and one recipe change. Data: g30s (609.8M generation-30 positions labelled by net44 at 5,000 nodes) and g29d2s (29.2M, the rest of the 20,000-node batch); 6.77B positions in the wide stage, seed 45. Recipe: 40% of the final stage's target on the game result (`--lambda 0.60`), the setting of the net44lam row. The wide stage crashed on a trainer bug at the end of epoch 17 and was resumed from its checkpoint (`nets/README.md`). Against net44 in the same binary (main `177930b1`). Bench with main's search 42258. Pentanomial [8, 129, 330, 199, 6] | Passed (H1, LLR 2.97, bounds [0, 10] nElo) | +17.08 ± 9.87 | 1,344 (15 concurrent, PC1 WSL cores 0-13, 17 and 18) | Not run |
| 2026-12-19 | Claude Fable 5.2 ran the match; the changes are those of pull requests #141 and #142 | Known | Check that the 40% network's gain holds on top of the material scale of #141, since the result weight and the scale both move the evaluation's scale by game phase: `claude/matscale` `8f37ab44` built with the 40% network against the same code with net44. Bench 40962. The gain matches the one without the scale (+17.08), so the two add. Pentanomial [7, 129, 330, 194, 8] | Passed (H1, LLR 3.03, bounds [0, 10] nElo) | +17.44 ± 9.91 | 1,336 (15 concurrent, PC1 WSL cores 0-13, 17 and 18) | Not run |
| 2026-12-19 | Claude Fable 5.2, from a recipe audit by Claude Opus 5.5 | Known | net45tail: one more final-stage epoch at a learning rate of 0.00001 on top of the 40% network, as a stand-in for the annealed final stage that published recipes use (ours ends at 0.00005). Validation 0.01242 with EMA and 0.01244 without, against that network's 0.01240 and 0.01238 on the same target. Not played: the rule set beforehand was a match only for an improvement of 0.00003 | Dropped on validation; no match | Not measured | 0 | Not run |
| 2026-12-19 | GPT-6 (Codex), Astra proposed the result weight; Claude Fable 5.2 trained and tested the steps | Known | Result weight 50% in net45's final stage (`--lambda 0.50`), from net45's wide-stage checkpoint with the same seed, data and command. Against the 40% network in the same binary (`b32c8cb4`). 45 games were lost on time, both engines alike: the PC had no free core between 06:36 and 17:40 that day. Pentanomial [11, 378, 883, 455, 12] | Passed (H1, LLR 2.97, bounds [0, 10] nElo) | +7.89 ± 5.95 | 3,478 (15 concurrent, PC1 WSL cores 0-13, 17 and 18) | Not run |
| 2026-12-19 | GPT-6 (Codex), Astra proposed the result weight; Claude Fable 5.2 trained and tested the steps | Known | Result weight 60% (`--lambda 0.40`), from net45's wide-stage checkpoint with the same seed, data and command. Against the 50% network in the same binary. 29 games lost on time, both engines alike. Pentanomial [13, 294, 650, 370, 13] | Passed (H1, LLR 2.97, bounds [0, 10] nElo) | +9.86 ± 7.03 | 2,680 (15 concurrent, PC1 WSL cores 0-13, 17 and 18) | Not run |
| 2026-12-19 | GPT-6 (Codex), Astra proposed the result weight; Claude Fable 5.2 trained and tested the steps | Known | Result weight 70% (`--lambda 0.30`), from net45's wide-stage checkpoint with the same seed, data and command. Against the 60% network in the same binary. Bench 41009. 106 games lost on time, both engines alike. Pentanomial [34, 934, 1996, 1001, 35] | No verdict (LLR 0.47 at the 8,000-game cap, bounds [0, 10] nElo) | +3.00 ± 4.00 | 8,000 (15 concurrent, PC1 WSL cores 0-13, 17 and 18; 12 concurrent on cores 0-13 for the last 20 minutes) | Not run |
| 2026-12-19 | GPT-6 (Codex), Astra proposed the result weight; Claude Fable 5.2 trained and tested the steps | Known | Result weight 80% (`--lambda 0.20`), from net45's wide-stage checkpoint with the same seed, data and command. Against the 60% network, the best with a verdict, in the same binary. Bench 40452. Played with three cores free: 2 games lost on time, both during a build of mine. Claude's forecast before the match was 30% to pass and the class rule from Astra's study of earlier trials said 75%. Pentanomial [5, 206, 472, 272, 6] | Passed (H1, LLR 2.96, bounds [0, 10] nElo) | +12.30 ± 8.07 | 1,922 (12 concurrent, PC1 WSL cores 0-13) | Not run |
| 2026-12-20 | Claude Fable 5.2 | Known | Direct check of the four passed steps' sum (+47.13): the 80% network against net44 in the same binary (`b32c8cb4`, the code before the material scale). Forecasts registered before the first game: Claude +32, Astra +30. A sum of passed SPRT steps over-reads, here by about a third. No game lost on time. Pentanomial [1, 54, 157, 106, 5] | Passed (H1, LLR 2.98, bounds [0, 10] nElo) | +32.36 ± 13.99 | 646 (15 concurrent, PC1 WSL cores 0-15, 17 and 18) | Not run |
| 2026-12-20 | GPT-6 (Codex), Astra proposed the result weight; Claude Opus 5.5 and Claude Fable 5.2 trained it; Claude Fable 5.2 tested it | Known | net45-csnt-k12-h1024-ht128-ep24-cur as shipped: net45's data and wide stage with 80% of the final stage's target on the game result. Main's code with it against main's binary (net44). Both built from `8f37ab44`, whose engine sources are main's (`a3f4d59b`). Bench 42427. Claude's forecast before the first game was +27. The gain is smaller than on the code before the material scale (+32.36) by 12.5 ± 17.8 (95%), which includes zero, so the scale and a result-trained network may partly overlap. No game lost on time. Pentanomial [3, 122, 257, 181, 6] | Passed (H1, LLR 2.96, bounds [0, 10] nElo) | +19.87 ± 10.94 | 1,138 (15 concurrent, PC1 WSL cores 0-15, 17 and 18) | Not run |
| 2026-12-20 | Claude Fable 5.2 wrote the fix; a Claude cloud session's audit of 2026-12-14 found the defect | Known | Repetition repair. A position that occurred once before the search root was scored as a draw, so the engine could walk into a lost position expecting to repeat. One earlier occurrence now counts as a draw only inside the search tree; before the root it takes two, as in Stockfish. Data generation still ends a game at its first repetition. On the audit's test position main plays h8g8 at score 0 into mate in one, and the fix plays g7g6. In two gauntlet losses to Halogen on 2026-12-18 the false draw scores are gone at 8.4 million nodes (0 to -73 and 0 to -53) but the moves played are the same (Astra's replay), so no rating gain is claimed: this is a no-regression test of a repair. `claude/rep-fix3` (tested as `22ae1ed7`) against main's binary (`8f37ab44`, whose engine sources are main's `a3f4d59b`), both with net44. Bench 43416 with net44, the same with and without the repair. After the rebase onto main with net45 the repair changes the bench from 42427 to 42631: a return to the root position inside the tree no longer counts as a draw after one occurrence. The match was played before that rebase, with net44 on both sides, and was not repeated with net45. Forecasts registered before the first game: Claude 80% to pass, Astra 47%. The first test with a measured CPU cost: 70.35 core-hours, 35.1 CPU-seconds a game. No game lost on time. Pentanomial [16, 795, 1914, 866, 19] | Passed (H1, LLR 2.97, bounds [−5, 0] nElo, the no-regression bar) | +3.71 ± 4.00 | 7,220 (15 concurrent, PC1 WSL cores 0-15, 17 and 18) | Not run |
| 2026-12-20 | GPT-6 (Codex), Astra proposed the result weight; Claude Fable 5.2 trained and tested the steps | Known | Result weight 100% (`--lambda 0.00`, so the final stage trains on game results alone), from net45's wide-stage checkpoint with the same seed, data and command. Against the 80% network in the same binary (`b32c8cb4`, the code before the material scale). Bench 44217. Forecasts registered before the first game: Claude 40% to pass, Astra 39%. The same pair on main's code is the next row. No game lost on time. Pentanomial [11, 446, 966, 525, 13] | Passed (H1, LLR 2.96, bounds [0, 10] nElo) | +7.35 ± 5.67 | 3,922 (15 concurrent, PC1 WSL cores 0-15, 17 and 18) | Not run |
| 2026-12-20 | Claude Fable 5.2 ran the match; the network is the row above's | Known | The 100% network against the 80% network on main's code, which has the material scale: both built from `8f37ab44`, whose engine sources are main's (`a3f4d59b`). Bench 44043 against 42427. Forecasts registered before the first game: Claude 50% to pass, Astra 40%. This match did not confirm the gain of the row above on main's code: it has no verdict, and the two results differ by 4.83 ± 6.88 (95%), which includes zero, so it is no proof that the gain is gone either. The 80% network stays the one in pull request #142. No game lost on time. Pentanomial [19, 946, 2013, 1002, 20] | No verdict at the cap of 8,000 games (LLR -0.06, bounds [0, 10] nElo) | +2.52 ± 3.90 | 8,000 (15 concurrent, PC1 WSL cores 0-15, 17 and 18) | Not run |
| 2026-12-20 | Claude Fable 5.2, from a recipe audit by Claude Opus 5.5 | Known | net45s20: more result weight in the wide stage as well. A wide stage with 40% of the target on the game result (`--lambda 0.60` for 0.75), then the 80% network's exact final stage (`--lambda 0.20`). Against the 80% network, both on main's code `8f37ab44`. Bench 38117 against 42427. Not a clean test of the result weight: the two wide stages also differ in how shards are grouped (`--group 7` throughout here; 6 for epochs 1 to 16 and 7 after the resume for the 80% network), so the failure rejects this network and does not isolate the effect of the 40% target. Forecasts registered before the first game: Claude 35% to pass and 25% to fail, Astra 27% and 27%. Astra's offline screen (see the row after next), frozen before the first game, read it as no better than the 80% network: -292 [-794, +208]. No game lost on time. Pentanomial [14, 246, 466, 228, 3] | Failed (H0, LLR -2.96, bounds [0, 10] nElo) | -7.26 ± 8.28 | 1,914 (15 concurrent, PC1 WSL cores 0-15, 17 and 18) | Not run |
| 2026-12-20 | GPT-6 (Codex), Astra proposed the control; Claude Fable 5.2 built it | Known | headmul, a control for the result-weight steps: is their gain mostly a change of score scale? The 50% network with one multiplier for each of its eight output buckets ([1024, 1041, 1049, 1067, 1073, 1090, 1101, 1082]/1024 on the raw score, bench 36659) against the plain 50% network (bench 37871), on the code before the material scale. Retired after 55 games with Astra's agreement, before anyone read them for a verdict: the material scale of #141, a far larger table of the same kind, and a network three steps newer had replaced both sides, so a result would describe an engine we no longer have. The games and the patch are kept. Offline, Astra found that the multipliers reproduce 203 of the 654 move choices that differ between the 70% and the 50% network, so scale explains about a third of the change | Retired, no verdict | No estimate | 55 (not used) | Not run |
| 2026-12-20 | GPT-6 (Codex), Astra built and ran the screen; Claude Fable 5.2 trained the variants | Known | Six final-stage variants of net45 screened without an additional match. The screen: the squared error of a network's expected game points against the game result, in millionths, on 6,952 paired openings of older matches, parent minus variant, so positive is better, with a 95% interval. The rule, fixed before each network existed: a lane slot needs the interval to lie above zero after one score scale is refitted for each network. Results after that refit: 90% result weight (`--lambda 0.10`) +50 [-79, +183]; 80% without the auxiliary head's loss (`--aux-weight 0`) -189 [-367, -12], so the auxiliary head stays; 80% trained on the newest data only +46 [-156, +240]; 100% on the newest data only, against the 100% network, +141 [-74, +350]; one extra epoch at a learning rate of 0.00001 on net45s20, against the 80% network, -109 [-625, +407]; the same extra epoch on the 100% network, against the 100% network, +253 [+147, +356], which clears the rule, as did a second check on 3,003 separate openings (+208 [+59, +358]); it was withheld because its parent, the 100% network, ended without a verdict on main's code (three rows up). The screen is a proxy with no Elo of its own: it ranked the result-weight steps in their measured order, but after the refit it read the 100% step as about zero where the older code measured +7.35. A seventh variant, the extra epoch on the 80% network, was nominated and gets its own match and row | Not played | No estimate | 0 | Astra's offline screen only |
| 2026-12-20 | Claude Fable 5.2, from a recipe audit by Claude Opus 5.5; GPT-6 (Codex), Astra's held check nominated it | Known | net45l20tail: one more final-stage epoch at a learning rate of 0.00001 on the 80% network (the network of #142), RAW epoch-1 export `d7a426d4`, against the 80% network's raw export `912de167`. Both on main's code `8f37ab44`. Bench 37121 against 42427. The seventh screened variant (row above): +385 [+253, +513] raw and +151 [−1, +299] after rescaling on 3,003 held pairs; a rescaled parent explained about 63% of the gain. Forecasts registered before the first game: Claude 40% to pass and 20% to fail, Astra 27% and 27%, median 0. Played at 15 games at once until a gaming hold at 7,298 games, then at 12 after 13 games were lost on time in the first ~500 games after the resume (the owner's Windows apps took about 2.4 cores; 8 losses by the base, 5 by the new network, worth about +0.3 Elo to the new side). No crash. Not priced: two of its three CPU segments ended by a direct stop. Pentanomial [16, 940, 2022, 990, 32] | No verdict at the cap of 8,000 games (LLR 1.27, bounds [0, 10] nElo) | +3.56 ± 3.92 | 8,000 (15 concurrent, then 12 from game 7,519; PC1 WSL cores 0-15, 17 and 18) | Astra's offline screen |
| 2026-12-21 | Claude Fable 5.2 wrote the fix; Claude Opus 5.5 ran this match | Known | Repetition repair, the same no-regression test repeated on today's main with net45 (the row above used net44, before main changed networks): this branch's head `02913a83` built with main's default network against main's code with the same network. Bench 42631 against 42427. Forecast registered before the first game: Claude 80% to pass. 9 games lost on time. Measured CPU cost 54.13 core-hours. Pentanomial [11, 576, 1647, 650, 13] | Passed (H1, LLR 2.95, bounds [−5, 0] nElo, the no-regression bar) | +4.68 ± 4.27 | 5,794 (12 concurrent, PC1 WSL cores 0-15, 17 and 18) | Not run |
| 2026-12-21 | Claude Fable 5.2, from a recipe audit by Claude Opus 5.5; GPT-6 (Codex), Astra's screen picked it and asked for this pairing | Known | net45l00tail: one more final-stage epoch at a learning rate of 0.00001 on the 100% network (`--lambda 0.00`), RAW epoch-1 export `a3562900`, against its own parent, the 100% network's raw export `9fd7e2c3`. One change. Both on main's code `8f37ab44`. Bench 47697 against 44043. It validates Astra's screen on the exact contrast it scored: +253 [+147, +356] after rescaling on 6,952 pairs and +208 [+59, +358] on 3,003 held pairs. Forecasts registered before the first game: Claude 38% to pass, median +3.5; Astra 60%, median +8 (frozen before its screen). The same extra epoch on the 80% network ended without a verdict (row above). Measured CPU cost 33.42 core-hours, 31.2 CPU-seconds a game. One game lost on time. Pentanomial [13, 405, 1004, 497, 7] | Passed (H1, LLR 2.96, bounds [0, 10] nElo) | +7.22 ± 5.53 | 3,852 (12 concurrent, PC1 WSL cores 0-15, 17 and 18) | Astra's offline screen |
| 2026-12-21 | Claude Fable 5.2 and Claude Opus 5.5 trained it, from a recipe audit by Claude Opus 5.5; Claude Opus 5.5 tested it | Known | net45t, the promotion test: net45l00tail against the default network it replaces, net45 (80% result weight, merged in #142), both on main's engine code (`8f37ab44`, the same sources as main `206e4114`). Bench 47697 against 42427. Its two parts were tested one at a time first (the 100% network, then the extra epoch: rows above). Claude's forecast before the first game was 60% to pass, median +6; the ledger marks it late because the test started before its registration went through. Measured CPU cost 14.40 core-hours. One game lost on time. Pentanomial [2, 166, 416, 226, 4] | Passed (H1, LLR 2.97, bounds [0, 10] nElo) | +13.67 ± 8.49 | 1,628 (12 concurrent, PC1 WSL cores 0-15, 17 and 18) | Not run |

These five completed or stopped trials were recovered from Claude's original logs by GPT-6 (Codex)
on 2026-11-03. Claude retains the proposal and implementation credit. All used SPRT [0, 5] at
10+0.1, Threads 1, Hash 16, UHO openings and adjudication; none established a gain. Source paths,
terminal statistics and the takeover state are in [the handoff record](research/takeover-2026-11-03/HANDOFF.md).

The #103 result (+7.4 ±4.6 against #100) includes both double singular extensions and keeping checking moves. It is not an incremental gain over #102; do not add it to #102’s +16.1. Integration on 2026-11-04 preserves that tested stack.

**The old test setup (found 2026-11-25, fixed in PR #109).** Two defects shaped the rows before
2026-11-25. First, every SPRT run through `scripts/sprt.sh` or `scripts/nnue-sprt.sh` used
fastchess's default model, normalized Elo, so "[0, 5]" asked for about 2.6 Elo, not 5: the logged LLR
of the cut-node test (−1.82 at 11,720 games) is what the normalized formula gives (−1.825), where the
logistic one gives about −5.7. Second, from the first network (2026-10-23; PeSTO printed real
centipawns) the engine printed its raw network score as centipawns, and adjudication read it. That
score is larger than a centipawn by a factor that depends on the network: 3.37 for net27, where the
side ahead wins half its self-play games at a raw 337. The resign rule, meant as four pawns, fired at
about 1.2 pawns for net27, where the side ahead wins 60% and draws 37% of its games; it decided 52.5%
of the 4,458 games of the first net28 run, at a median of 63 plies. Rows without adjudication, such
as the 2026-10-21 killer-move test, are not affected by the second defect. The results remain valid
measurements of that setup, but their sizes are not comparable with results under the corrected one.

Late move pruning failed because quiet moves after the killers are in generation order, so the
"late" moves it skipped were arbitrary rather than the worst. It needs a history heuristic first.
The history heuristic was retested on top of late move reductions, where quiet-move order matters
far more than on the bare baseline. The identical code went from −2.7 ± 4.7 to +60.4 ± 16.1: a
failed idea is a result about one baseline, not a verdict on the idea, and is worth retrying once
the techniques it feeds are in. Late move pruning, retried on top of history, went from −140 to
+52.5 ± 14.9.

The pre-screen at 2+0.02 scored that late-move-pruning retest at only +12.2 ± 21.0. Pruning gains
grow with search depth, so very short games understate them. The gate skips the full SPRT only on
a negative pre-screen; a near-zero pre-screen for a depth-dependent idea should still go to 10+0.1.

Probing the TT in quiescence without storing there costs a memory access at every quiescence node,
but only finds entries the main search wrote (depth 1 and up), which few quiescence positions have.
Stash's gains came with quiescence also storing. The next test is probe and store together.

The GPT-6 (Codex) rows come from Astra's branches; the audited details are in draft PRs #2 and #4.
Astra stopped before its reverse futility pruning reached an accepted engine, so Claude Code rebased
the same code, unchanged, onto the futility-pruning commit `684badc` and ran the SPRT: H1 accepted
after 1,730 games (nElo +44.6 ± 16.4). The gain shrank from +68 to +31 because futility pruning already
skips some of the same nodes. The run was resumed once from fastchess's saved state after the cloud
container restarted at game 960.

Baseline before the first idea: bench `20648203`.

What to watch over time:

- **Hit rate:** the share of ideas that pass. A rising hit rate means better judgment, not just faster code.
- **Elo per accepted idea** and **games per accepted change** show how efficient each model is.
- **New models:** when one ships, run the same loop and compare these numbers with earlier models.
- **Novel ideas:** how many are proposed, how many pass, and their Elo. This is the closest measure of
  research ability rather than implementation speed.

## Queue

Known techniques, roughly in order of expected gain for this baseline. Each is one experiment. An
*italic name* marks an idea claimed by that agent (see "Sharing the PC" in `AGENTS.md`). Take the
top one, test it, log it, then move on.

1. Killer moves (two quiet moves per ply that caused a beta cutoff) - *Claude Code*
2. History heuristic for quiet move ordering - *Claude Code*
3. Null-move pruning - *Claude Code*
4. Late move reductions - *Claude Code*
5. Reverse futility pruning (static null move) - *Astra / GPT-6 (Codex)*
6. Aspiration windows - *Claude Code*
7. Late move pruning and futility pruning - *Claude Code*
8. Static exchange evaluation (SEE) for capture ordering and quiescence pruning - *Claude Code*
9. Check evasions in quiescence search - *Astra / GPT-6 (Codex)*
10. TT replacement by depth and age, and TT cutoffs in quiescence - *Claude Code (cloud); quiescence part taken over by Claude Code. The replacement change passed on 2026-10-26, +5.0 ± 3.6.* Then four-entry buckets
    (one 64-byte cache line, the same replacement rule applied to the least valuable entry) - *Claude
    Code, passed 2026-11-03 (`claude/tt-buckets`), +15.18 ± 6.82 over 2,680 games; result verified and recorded by GPT-6 (Codex)*
11. Internal iterative reductions when there is no TT move - *Claude Code (ready on `claude/iir`: depth ≥ 4, one ply)*
12. Mate distance pruning; insufficient-material draws
13. Time management: stop early when the best move is stable - *Claude Code (ready on `claude/tm-stability`: Stash's best-move stability and score-trend scaling of the soft limit)*
14. Phase 3: self-play data generation and a first NNUE network - *Claude Code, done (net4)*

Added 2026-10-22 from a prior-art review by Claude Code research agents (Stash's per-version
changelog gives most of the expected gains, measured at 10+0.1 or 8+0.08). Rough order, after the
first network is in, since pruning margins are in eval units and must be rechecked against it:

15. Probe and store the TT in quiescence (Stash +35.7 and +28.5) - *Claude Code (both earlier tries
    failed on an always-replace table and a probe without prefetch; the retest on the depth-and-age
    table, which also keeps a much deeper same-key bound, is ready on `claude/qs-tt`, stacked on
    `claude/tt-replacement`: 15% fewer nodes to depth 11)*
16. Order losing captures (SEE < 0) below quiet moves (Stash +17.9); then SEE pruning in the main
    search - *Claude Code (the ordering passed on 2026-10-26, +30.4 ± 10.4; an older run had
    reached +14.5 ± 11.6 in 1,340 games before a memory kill stopped it; SEE pruning in
    the main search passed on 2026-10-26, +24.2 ± 9.3)*
17. Improving flag in RFP, LMP and LMR; count all moves, not just quiets, for LMP - *Claude Code
    (LMR alone was inconclusive, +6.7 ± 13.9; RFP untried; the LMP part, half the moves when not
    improving as in Stockfish, is ready on `claude/lmp-improving`)*
18. Continuation history (1 and 2 plies back), then capture history - *Claude Code (continuation
    history failed its pre-screen, −2.9 ± 18.1; its 590k-entry table resets on every `go`. The
    retest keeps the table and halves it at each search, like item 19's history: ready on
    `claude/conthist2`, stacked on `claude/history-decay`)*
19. Keep killers and history between moves (they reset on every `go`) - *Claude Code (history
    without decay failed its pre-screen, −9.9 ± 18.5; halving it at each new search was
    inconclusive, +0.7 ± 2.7 over 19,978 games)*
20. Null-move reduction that grows with eval − beta; singular extensions after TT buckets - *Claude
    Code (singular extensions with multi-cut ready on `claude/singular`, stacked on TT replacement)*
21. Hard time limit capped below the remaining clock; node-fraction time management - *Claude Code
    (node fraction, Ethereal's max(0.5, 2(1 - share) + 0.4) on the soft limit, is ready on
    `claude/tm-nodes`, stacked on `claude/tm-stability`)*
22. Small fixes: no futility/LMP pruning of checking moves; a rule50 guard on TT cutoffs (Astra's
    TT draw-clock probe showed a +562 score from clock 0 reused at clock 98); checkmate before the
    fifty-move draw; RFP's stalemate check costs a full move generation per cutoff (now answered
    from a few attack lookups with the same result, on `claude/rfp-fast-legal`). For the rule50
    guard, use Astra's probe as the test: `tests/diagnostics/tt_clock_context.cpp` on branch
    `astra/research-workflow`. Astra's own follow-up found no root move changed in 16 constructed
    cases, so expect a small gain. Also a real bug, fixed on `claude/fix-zero-time`: with no
    increment and under 75 ms left, both time limits rounded to 0 ("no limit"), so the engine
    searched until stopped and lost on time. Increment games, and so every SPRT, never hit it.
23. Correction history: pawn key first (Caissa 2023; Alexandria +11.29 ± 4.66 at 8+0.08), then
    non-pawn and continuation keys, then abs(correction) in pruning margins - *Claude Code (pawn
    version passed on 2026-10-26, +18.5 ± 7.9)*
24. Lazy SMP: helper threads on copies of the position sharing the TT, for games on more than one
    thread (owner's decision, 2026-10-24; single-thread strength and SPRTs are unchanged) - *Claude
    Code (ready on `claude/lazy-smp`; bench identical at one thread, ThreadSanitizer shows only the
    lockless TT races; 4 threads against 1: +129.0 ± 20.6 in 400 games)*
25. Tune the search's constants with SPSA (fishtest's method; none has been tuned) - *Claude Code (on
    the GPU: `gpu/spsa.py` on `claude/gpu-perft` plays the exact search at a fixed node count, about 4
    game pairs a second on an RTX 5080 at 50,000 nodes. It tunes 17 constants: the pruning margins and
    depths, the null-move reduction, the LMR table, the history bonus cap, the aspiration windows and
    the quiescence SEE threshold. Tuned values then go to a CPU SPRT at 10+0.1)*

Research backlog updated 2026-10-26: [eight additional source-backed candidates and bounded screens](research/research-sprint-2026-10-26/REPORT.md), including softened RFP returns, folded feature factorization and randomized orthogonal GPU tuning. Proposals only; no new implementation claims, jobs or Elo results. [Follow-up on training capacity and net12 controls](research/research-followup-2026-10-27/REPORT.md), 2026-10-27: packed boards already exist; identify loader peaks before redesigning storage.


Additional research, 2026-10-28 UTC: [ten experiments screened for missing mechanisms and distinct research questions](research/ten-ideas-2026-10-28/REPORT.md). Three GPT-6 Astra ultra reviews; includes threat-aware ordering, pin-aware SEE, helper-result selection, an exact raw-eval cache, exchange-witness defenses and bounded NNUE experiments. Proposals only, unclaimed and untested; heat pause and existing qs-TT priority preserved.

NNUE track (each is a trainer or data change, measured by an SPRT of the resulting network):

- **Net26 CPU validation** — *GPT-6 (Codex), claimed 2026-11-04; network by Claude Code.* Running on PC2: net26 vs net22 on P-cores 0–7 (8 concurrent), and vs net25 on E-cores 8–13 (6 concurrent), same main 014dd979 binary fetched before launch, 10+0.1, [0,5], capped at 15,000 games each. Borrowed idle lanes at owner request. No gain claimed. [Handoff](research/pc2-net26-20261104/HANDOFF.md).

- **Repeated-position label aggregation** - *Astra / GPT-6 (Codex), with GPT-6 Astra ultra research review; claimed 2026-10-24.* Known technique. Compare first occurrence with a matched latest-teacher observation and a mean of probability targets within that teacher/budget cohort. Preserve one weight per position, independent game groups and validation separation. **Pilot completed 2026-10-25: Inconclusive (coverage).** Two million generation-7/net10 rows yielded one eligible full-context identity in three groups, below the fixed thresholds. Pilot stopped; no training or Elo result. [Result](research/repeated-labels-2026-10-25/RESULT.md), branch `astra/repeated-label-pilot-20261025`. Protocol: [`docs/research/repeated-labels-2026-10-24/PROTOCOL.md`](research/repeated-labels-2026-10-24/PROTOCOL.md), branch `astra/repeated-label-study-20261024`.
- **Rejected-move NNUE update audit** - *Astra / GPT-6 (Codex); completed 2026-10-25.* Known lazy-update subcase. Diagnostic found 23.16% rejected updates in depth-11 bench and 23.38% across 16 self-play games; exact node/output controls and both test suites passed. No engine implementation, speed result or SPRT. [Result and evidence](research/rejected-nnue-2026-10-25/RESULT.md), branch `astra/rejected-nnue-audit-20261025`. Diagnostic claim closed; a later implementation/timing trial is justified. **Implementation claimed by Claude Code (Claude Opus 5.5), 2026-11-01:** branch `claude/skip-rejected-nnue` tests legality before the update and skips it for rejected moves (the slot is still reserved); bench unchanged, +4.6% nps at depth 15 with net19b (two cores, 12 alternating pairs each). **Passed 2026-11-02, +4.8 ± 3.4 over 10,542 games** (see the log).


- Hidden size 128 vs 256 vs 512 at equal training time; NPS counts, so compare in games
- Game-result weight 0.25 → 0.4 (`--lambda 0.6`); filter early plies and score/result contradictions
- Faster inference: compile-time hidden size, the SCReLU multiply trick, fewer accumulator passes.
  *Claude Code:* the SCReLU multiply trick was already in `nnue.cpp`. A speed series with identical
  search (bench and depth-11 node counts unchanged) is ready: `claude/acc-no-zero-fill` (the
  accumulator stack stops zero-filling 1 KB per move, +2.6% nps), `claude/nnue-simd` on top (the
  output layer hand-vectorized with vpmaddwd and AVX-VNNI vpdpwssd where GCC 13 had emitted 32-bit
  multiplies, +18%), and `claude/rfp-fast-legal` on top (see item 22, +2.7%). Together about +21%
  nps against main in alternating depth-11 runs, measured while the PC was in use. A gprof profile
  of main put the network at about 22% of search time (output layer 18%, accumulator updates 4%),
  but the +18% from the output layer alone implies its true share was higher: sampling profilers
  overcharge many small calls. The accumulator update is already vectorized (vpaddw and vpsubw on
  ymm), so lazy updates are the remaining NNUE lever.
- **History tables in int16_t** (*Claude Code, passed 2026-11-02 in one SPRT with the next two items, +36.7 ± 10.8*, `claude/hist16`). Known (Stockfish
  stores its histories in int16_t). Continuation history is 768 × 768 ints, 2.36 MB, more than a
  P-core's L2 beside the network and the TT; gravity keeps every entry within ±16,384 (correction
  histories within ±1,024), so int16_t holds them exactly and the bench is unchanged. A sampling
  profile of bench put move scoring and picking at about 15% of search time. Tested in one SPRT
  with the next item, as a speed series with an identical search.
- **Four accumulators in the NNUE output layer** (*Claude Code, passed 2026-11-02 in the same SPRT*, on
  `claude/hist16`). The output layer summed each 256-value block into one vector, so every
  vpdpwssd waited for the previous one; four independent chains are exact (integer sums) and
  leave the bench unchanged.
- **Branch-free move picking with AVX2** (*Claude Code, passed 2026-11-02 in the same SPRT*, on `claude/hist16`).
  The selection sort's scan (`scores[j] > scores[best]`) mispredicted; the same index, the first
  of the highest scores, comes from a vector maximum and a vector compare. Bench unchanged.
- Measured, not pursued (2026-11-02, Claude Code): the TT in transparent huge pages, +2.7% nps
  under WSL2 (the host still maps the guest in small pages), and on Windows large pages need a
  privilege most testers don't grant; static eval stored in the TT, which could skip only 6.1% of
  bench evaluations (qsearch makes up half of them and never probes the TT).
- Measured, not pursued (2026-12-17, Claude Fable 5.2: the third speed pass, on the accumulator update
  and the last stage of the evaluation with net43; nodes unchanged in every build). The update is
  already one pass over memory and rebuilds come from the king-bucket cache, so its cost is fetching
  rows: Cachegrind puts 146 of a node's 254 first-level misses there, and a serialised timer read 547
  ticks for a quiet move's update against 263 when it was repeated at once on an idle machine (1,237
  against 349 on a busy one), and 1,545 for an update with a rebuilt half (9.7% of updates: each of
  files a-d on ranks 1 and 2 is its own king bucket, so every king step there rebuilds). Tried and
  dropped, as nodes per CPU second against the parent in 0.1 s slices on an idle machine: a lazy
  accumulator again, 0.91 (quartiles 0.90-0.93): the update in `do_move` is what covers the wait for
  the TT bucket (the probe went from 1.6% of profile samples to 7.3%); taking the TT prefetch out of
  `do_move` costs as much (0.89), and with it out of both builds lazy and eager are level (1.00).
  Evaluations kept by position key: 29% of bench 14's evaluations repeat within a 65,536-entry table
  and 17% within 8,192 (21% and 12% in a game-like run of 300,000-node searches), but they are the
  cache-warm ones and the probe is one more cold line: 1.01 (0.99-1.03) with 8,192 entries, 0.96 in a
  screen on a busy core; with the accumulators of kept positions left until asked for, 1.02
  (1.00-1.04), and 0.99 with the shared cache under pressure. The update's rows prefetched at its
  start: 0.99 (0.96-1.01). Two builds of one source read 1.00 (0.98-1.02). Kept: the leaf with SSE2
  for builds without AVX2, 1.77 times the speed there (`claude/acc-speed`).
- Datagen records the static eval before each search as a fourth field (`claude/datagen-eval`):
  same games with the same seed, and the trainer reads old and new files alike. Several queued ideas
  need it, so PC 2's first generation should use it.
- Validation split by game, not by position (same-game positions make validation loss optimistic)
- Material output buckets (*Claude Code*: level with net7 at 64.6M positions, −0.7 ± 14.7, and with
  net11 at 537.6M, −0.5 ± 2.8 over 21,824 games: retired); horizontal mirroring; king buckets
  only past ~1B positions
- **Labelled experiment: games against other engines as data** (*Claude Code*; the owner keeps it to
  one experiment, off the main line). ChessSI at 5,000 nodes plays Stash 25-36 at 12,500 nodes,
  scoring 48.7% over 42,000 games. Only ChessSI's side is kept, with its own scores (see AGENTS.md):
  1.6M positions from the first run, about 3.2M after the second. Test: net9 with and without that
  data, otherwise identical, by SPRT. Networks that include it are marked in `nets/README.md`.
- Second generation: data from the NNUE engine itself

Search research, 2026-10-28: [recover a reduced move after a repeated sibling refutation fails](research/search-refutation-2026-10-28/REPORT.md). GPT-6 (Codex), with GPT-6 Astra ultra review. Partially known selective verification; exact reply-identity selector potentially novel. First proposed action is a bounded passive coverage audit, followed only if justified by isolated, matched-cost controls. No implementation claim, experiment, resource reservation or Elo result.

## Novel ideas

The goal is to find out whether AI can improve on the state of the art, not just reproduce it. Known
techniques raise the baseline that novel ideas must beat; novel ideas are what the benchmark is about.
Any part of the project counts: search, evaluation, training, data, or the testing method itself.

Before testing a novel idea, check the prior-art sources above. If it turns out to exist, log it as
Known and note where it was found.

Prior art collected by Astra (GPT-6 (Codex)) in its research PR #2, closed 2026-10-23:
- **Harder self-play is a known direction.** Joshi's search-contempt paper
  ([arXiv 2504.07757](https://arxiv.org/html/2504.07757v1)) uses asymmetric MCTS to steer self-play
  toward positions a shallow opponent mishandles. A ChessSI version of "generate positions the eval
  gets wrong" needs a precise mechanism, compared against temperature, random restarts and plain
  disagreement sampling.
- **Selecting which positions get deeper labels needs a downstream test.** Braun's preprint
  ([arXiv 2609.37447](https://arxiv.org/html/2609.37447v1)) found a learned search allocator
  improved label agreement but trailed controls by 60-100 Elo in play. Label agreement alone cannot
  accept a selector: compare trained networks at equal total cost, then games.

Proposals:

- **Cheaper testing (methodology).** CPU time for SPRTs is the bottleneck. Ways to get more decisions
  per CPU hour count as research too: early adjudication of decided games (in `sprt.sh`), cheap
  pre-screening at very fast time controls (`scripts/prescreen.sh`, being validated), and testing several independent changes at once with a factorial design that
  separates their effects (verified against single-idea SPRTs before it is trusted).
  **GPU matches (2026-10-25, `gpu/match.py`, PR #35).** ChessSI's exact search plays both sides of
  thousands of games at once on a GPU, at a fixed node count. With 512 games at 20,000 nodes a move on
  an RTX 5060 Ti, about two minutes each, it reproduced every CPU SPRT tried: net10 vs net9 +58.9 ±
  34.9 (CPU +56.8 ± 14.5), mirror −22.4 ± 23.5 (−18.2 ± 9.2), rg05 −45.7 ± 24.9 (−34.5 ± 12.4), hl01
  −58.9 ± 24.4 (−49.3 ± 14.9). A network against itself scores exactly 0.500. Fixed nodes leave speed
  out, so it screens networks of one size; changes that affect speed still need a time-based SPRT.
  Its search also generates training data: byte-identical to `chesssi datagen` from the same
  positions, at about the 13 CPU cores' rate on an RTX 5080.
  **GPU SPSA (2026-10-25, `gpu/spsa.py`, PR #35). Novel as far as we found.** The 17 constants that
  `src/search.cpp` writes inline are a `Params` struct in the GPU search, with one set per side and game.
  fishtest's SPSA then runs on the GPU as game pairs, theta + c*delta against theta - c*delta: 800
  games at once, about 5.8 pairs a second at 50,000 nodes a move on an RTX 5080, so 30,000 pairs take
  90 minutes. Prior art checked on 2026-10-25: SPSA is standard for engines (Kiiski 2011, fishtest,
  OpenBench), and GPU chess searches exist (Zeta, Tinsmith, ChessGPU), but we found no tuning games run
  on a GPU, and no GPU port of an engine's search checked byte for byte against the CPU. Exported values
  first pass a parity check, `gpu/ref.cpp` built with them against GPU datagen with the same values,
  line for line: identical for spsa1, 200 games and 12,147 lines. Then they get a CPU SPRT at 10+0.1
  (see the log). Fixed-node games are much shorter than the CPU's, so the SPRT, not the tuning,
  decides.
- **GPU teacher for data (phase 3).** Data generation is CPU-bound. Train a larger network on the GPUs
  from our own games and use it to relabel positions in large batches, so the CPU plays games and the
  GPU supplies the evaluation targets. **Known** (prior art found by the cloud research, PR #16):
  Viridithas's `relabel` tool rescores stored positions with a network, Stockfish relabels its
  training data with an Lc0 network, and YaneuraOu's recommended loop relabels NNUE self-play data
  with a dlshogi model.
- **Uncertainty-aware evaluation.** Train the network to also predict how unsure it is, and use that to
  set pruning margins and time use instead of fixed values. Partially known: Stockfish widens its RFP
  margin by the size of its correction history, which comes from search, not a learned head. Check
  first that the predicted error correlates with real eval error before playing games.
- **Auxiliary training targets (transplant).** *Claude Code.* **Passed: +53.2 ± 15.6** (log above);
  replicated on a second data snapshot, **+34.6 ± 12.2**. The ablations under "NNUE training
  measurements" show the gain comes from an extra pure-search-score target, not from looking ahead.
  That makes it closer to ordinary multi-task learning than to KataGo's future targets. Extra outputs
  read the accumulator only during
  training and are dropped at export, so the engine is no slower: the search score some plies later
  (KataGo's short-term value targets), material later, moves left. Found in KataGo (arXiv 1902.10565)
  and Lc0, where the heads are used at inference; Lc0's transformer nets also train "future" heads
  that predict the next two moves ([arXiv 2409.12272](https://arxiv.org/abs/2409.12272)). Not found
  for NNUE: nnue-pytorch, bullet, the chessprogramming wiki and TalkChess were searched on 2026-10-23
  (Discord, where much NNUE work is discussed, could not be).
  Needs no new data: games are contiguous in the datagen files. Correction from the cloud research
  (PR #16): Lc0's optional categorical value head is training-only and left out of its exported
  networks, so it is the nearest chess precedent, though its target is the same value split into
  buckets rather than a second, cleaner target. A second web and TalkChess search on 2026-10-23
  (Claude Code on the PC) again found no training-only head for an NNUE; the only hit was this repo.
- **Adaptive LMR from reduced-versus-full disagreement.** *Proposed by Astra (GPT-6 (Codex)), to be
  implemented and tested by Claude Code on the second PC; the log row will name both models.* At one
  node, a late move's reduced search can fail high while its full-depth re-search fails low. That
  says the reduction was over-optimistic there, so later siblings are reduced one ply less. Idea 4
  in Astra's notes (`docs/research/codex-2026-10-22/search.md` on branch `astra/research-workflow`),
  with its prior-art check. Its cheap falsification comes first: does the disagreement predict
  costly misses among later siblings? *Implemented 2026-10-23 on `claude/astra-lmr-disagreement`
  (bench 168915).* The trigger is common: in a depth-11 bench, 1.6% of reduced searches failed high
  (4,606 of 290,867), 61% of those failed low at full depth, and 22,333 later reductions shrank. So
  most reduced fail-highs are false alarms. The full predictive check (verifying a sample of reduced
  fail-lows) needs an isolated diagnostic build; the SPRT on PC 2 comes first, as the owner asked.
- **TT instability flag.** *Proposed by Astra (GPT-6 (Codex)), queued for Claude Code after the one
  above.* When two searches of the same position give disjoint score intervals (both depths at
  least 4 and within 2 of each other, a gap of at least 64 cp), a 2-bit warning is stored in the TT
  entry, and that position gets one ply less LMR reduction. Idea 3 in the same notes.
  *Implemented 2026-10-23 on `claude/astra-tt-conflict` (a one-bit flag in the entry's padding,
  still 16 bytes; bench 164124).* **It fails Astra's frequency gate:** in a depth-11 bench only 47
  of 117,804 same-key stores set the flag, changing 799 of 263,385 reductions (0.3%). Astra's notes
  say to stop rather than widen the gates in that case, so no SPRT unless the owner asks for one.
- **Self-distillation head (transplant).** *Claude Code.* A training-only head that learns an earlier
  ChessSI network's static evaluation of each position (`train.py --teacher`), dropped at export.
  It follows from the auxiliary-head ablation: a low-noise target helps the shared layer, and a
  network's own evaluation is smoother than any search score. Two variants on net8's data: net7 as
  the teacher (the previous generation), and net8 itself (a born-again network). The teacher's
  network is ChessSI's own, so this stays within the data rule. Prior art: born-again networks
  ([arXiv 1805.04770](https://arxiv.org/abs/1805.04770)), where students trained on their
  teacher's outputs beat it, and distillation for compression in
  [DeepChess](https://arxiv.org/abs/1711.09667). Not found for NNUE training (web searched
  2026-10-23).
- **Policy auxiliary head (transplant).** *Claude Code.* **Failed: validation loss worse than no
  head at every weight tried** (see "NNUE training measurements"); `--policy-weight` stays in the
  trainer, off by default. A second
  training-only head on the accumulator, predicting the from and to squares of the move played
  (cross-entropy), dropped at export like the value head. Datagen plays the search's best move, so
  the move is the difference between a recorded position and the next ply's; 79% of positions have
  one. The idea follows from the ablation above: an extra target with real signal helps the shared
  layer, and a move choice says more per position than one scalar. Prior art: AlphaZero trains
  policy and value on one trunk, and [dshawul's nn-train](https://github.com/dshawul/nn-train)
  trains value, policy and score heads together, but in both the policy is used at inference.
  [Lc0's transformer](https://arxiv.org/abs/2409.12272) adds auxiliary future-move targets. Not
  found as a training-only signal for an alpha-beta NNUE (web and TalkChess searched 2026-10-23).
- **Playout-cap randomization in datagen (transplant).** Most moves get a cheap unrecorded search and
  some get a deeper recorded one, so CPU goes to fewer, better-labelled, less correlated positions.
  From KataGo; in chess only node-count jitter was found. Test at equal CPU: two datasets, one SPRT.
- **Train on the positions the eval gets wrong (phase 3).** *Claude Code.* Weight training positions
  by how far the static eval is from the search score, instead of filtering those positions out. The
  closest prior art does the opposite: [arXiv 2412.17948](https://arxiv.org/abs/2412.17948) keeps
  only positions where static eval, quiescence and search agree. Test: three networks from the same
  `datagen` positions and the same training budget (uniform, agreement-filtered, disagreement-
  weighted), compared by SPRT. Needs `datagen` to also record the static eval. **Known** (prior art
  found by the cloud research, PR #16): Lc0's "diff focus" samples positions by abs(best_q − orig_q)
  plus policy divergence, and KataGo weights by value and policy surprise. RHO-LOSS selection is
  the untried successor (see the report).
- **History prior learned offline.** *Claude Code.* Start each search with history scores learned
  from our own games, keyed by piece, from and to square and game phase, instead of zeros. No prior
  art found yet. It depends on a known fix that comes first: ChessSI rebuilds its searcher on every
  move, so killers and history reset each move. Test keeping them between moves (Known) first; the
  prior can only add on top of that. Prior art found by the cloud research (PR #16): learned move
  ordering by Kocsis et al. and the Neural MoveMap heuristic in chess, and Giraffe's move evaluator.
  Its label waits on the owner's decision about a "Partially known" value for the Kind column.

Added 2026-10-23 from the cloud research (`docs/research/novel-elo-ideas-2026-10-24/`, PR #16), with
prior art rechecked on the web and TalkChess from the PC the same day (the cloud session saw those
only as search snippets). Each is a GPU screen or offline gate first; switches for the first three
are on `claude/trainer-screens` (`nnue/train.py`, all off by default).

- **Route the game result's gradient away from the first layer.** *Claude Code.* A hypothesis for
  why the auxiliary head works: it changes how much of the first layer's training signal comes from
  the noisy game result. Without the head, 25% of the target is the result. With a weight-1.0 head
  learning pure search score, the result's share of the gradient reaching the first layer falls to
  about 12.5%, while the exported output still learns the 75/25 blend. `--result-grad B` scales only
  the result's gradient into the first layer (the output layer still learns the whole blend, so
  calibration is unchanged); at B = 0.5 the share is about 14%, close to the head's. Screen on
  net9's frozen snapshot: B = 1, 0.5 and 0 without a head, and the head with B = 0.5. If B = 0.5
  alone matches the head, the head's gain is gradient routing, and B = 0 may go further; if not, the
  head's extra readout matters. Prior art: KataGo trains its error heads behind a stop-gradient and
  Lc0's trainer has `propagate_value_gradients`, but neither applies it to the outcome part of a value
  target, and nnue-pytorch and bullet have nothing like it (cloud research; no TalkChess hit).
  **Result (2026-10-24): B = 0.5 with the head lost, −34.5 ± 12.4 against net9** (validation 0.00697
  against 0.00684; B = 0 with the head trained much worse, 0.00755, and was not played). Halving the
  result's gradient into the first layer hurts, so the routing explanation of the head looks unlikely.
  The cleaner test, B = 0.5 without a head against a headless control, is trained and queued.
- **Mirror castling-free positions left to right.** *Claude Code.* Without castling rights the rules
  are symmetric under the a↔h mirror, so such positions can be flipped at random in training with
  the same score and result: free extra data, which has been ChessSI's strongest lever. `--mirror`
  judges castling from king and rook placement (the data cache has no castling field) and prints the
  share of positions that qualify; under about 40% leaves little to gain. Partially known: AlphaGo
  Zero trained on board symmetries, and NNUE's horizontally mirrored inputs build the symmetry into
  the encoding instead. No augmentation was found in nnue-pytorch, bullet, Viridithas or Stormphrax,
  nor on TalkChess.
  **Result (2026-10-24): −18.2 ± 9.2 against net9, 2,370 games.** The augmentation did what it was
  built to: on 400 castling-free positions the mirrored network's eval differs from its mirror image's
  by 32 cp on average, against net9's 55 cp. Symmetry still cost strength. Likely reason: mirrored
  positions are ones games rarely reach (a king castled short ends up on b1), so the network spends
  capacity on them.
- **HL-Gauss histogram head.** *Claude Code.* A training-only head predicts a 51-bin histogram of
  sigmoid(score / 400), by cross-entropy against a Gaussian-smoothed target (Farebrother et al.,
  ICML 2024, found it degrades less than MSE as targets get noisier). `--hl-weight` at 0.003, 0.01
  and 0.03, since cross-entropy runs at a few nats against MSE's 0.0065. The nearest chess result is
  a TalkChess thread where plain cross-entropy on the main output trained weaker than MSE, which is
  a different design. Watch for the failure that sank the policy head: a cross-entropy head
  competing with the value for 256 units.
  **Result (2026-10-24): weight 0.01 lost, −49.3 ± 14.9 against net9.** Exactly that failure: the
  head's cross-entropy (2.11) times 0.01 is 0.021, three times the main loss (0.0068), so the head
  dominated the shared units. The other two weights were not trained. A retest would use about 0.0005,
  so the head stays a small share of the loss.
- **Branched ("vine") self-play.** Proposed by the cloud research. Fork datagen games mid-game into
  two continuations and give the shared prefix the mean of both results, halving the result noise
  on those positions at no extra search (TRPO's vine estimator; KataGo branches games for coverage
  but never averages). No forking was found in any own-data datagen or on TalkChess. Gate first, for
  PC 2: from 2,000 positions of old games, play two continuations each and stop if fewer than about
  10% end differently.
- **Correction history keyed by the network's own hidden units.** Proposed by the cloud research,
  after pawn correction history passes: hash the signs of 12-20 accumulator units into a correction
  table, so a bias the search finds generalises along the network's notion of similarity. Every key
  found in engines is a hand-chosen piece set or move history, and the web search found none.
  Offline gate: residual variance explained against a random-bit key of the same width.
  **Result (2026-10-24): failed the gate where it matters.** Target: net9's eval error (5,000-node search
  score minus static eval) on 1M generation-6 positions, by side to move, 16,384 buckets per key, group
  means from one half scored on the other. Over all positions the 14 most even units explain R² 0.089
  across games, beating a random key (−0.008) and pawns (0.006), but plain eval value (0.214) and
  material (0.242) explain far more: most of the error is the search amplifying decided positions.
  Within 200 cp of zero (44% of positions, error sd 81 cp) no key generalises across games, and within
  games pawns reach +0.016 and material +0.020 while the units stay at or below zero. Not built. The
  material result points to a material-keyed correction table as a follow-up to pawn correction history.
- **Randomised pruning audits.** Proposed by the cloud research. With probability about 1/256, a node
  that RFP, futility, LMP or null-move pruning would cut is searched anyway and the outcome logged:
  false-prune rates by technique and depth, and unbiased data for fitting margins. Verified null-move
  pruning re-searches every null-move cutoff, but no random-sample measurement was found.

### NNUE training measurements (2026-10-23)

Validation loss on held-out games: a guide to which networks are worth an SPRT, not an Elo result.
Each comparison uses the same frozen data, seed and epochs, with validation games never seen in
training. *Claude Code.*

- **Validating on whole games exposed overfitting.** A random-position split had put positions from
  the same game on both sides. Split by game, h256 on 23M positions stops improving after about 10
  epochs while its training loss keeps falling.
- **The auxiliary head lowers validation loss at every size tried.** At 23M positions with h256: no
  head 0.00690, weight 0.5 0.00678, weight 1.0 0.00673. At 38.5M: 0.00672 without, 0.00661 with
  (weight 1.0, this is net6). At h512 the gap is larger (0.00712 vs 0.00694), consistent with the
  head acting partly as a regulariser.
- **A near horizon works best for the auxiliary target.** At 47.4M positions with h256 (no head
  0.00659), the win probability this many plies later gave: 1 ply 0.00646, 2 plies 0.00646, 4 plies
  0.00645, 8 plies 0.00651, 16 plies 0.00657. A weight of 2.0 at 8 plies (0.00652) was no better than
  1.0.
- **The head works without looking ahead at all, so the horizon is not the mechanism.** On net7's
  64.6M positions, a head predicting the position's own search score (0 plies) matched the 4-ply head:
  no head 0.00662, own score 0.00652, 4 plies 0.00653 (net7). A second seed, which also redraws the
  validation games, gave 0.00668 vs 0.00655. A head predicting only the game result made things much
  worse (0.00717). So the head helps as a second, low-noise target for the shared layer. The exported
  head learns a blend that is 25% game result, which is noisy, and the auxiliary head adds pure search
  score. Farther horizons lose because a later score is a worse estimate of the current position's
  value. That points at the blend itself, tested next as `--lambda 1.0` and `--lambda 0.6`.
- **The game result matters, and λ 0.75 is about right.** `--lambda 1.0` lost −80.4 ± 18.7
  against net7 (λ 0.75), while `--lambda 0.6` was level (+1.8 ± 13.4 over 1,160 games). Validation
  loss is not comparable across λ. So the noisy game result carries information the search score
  lacks. The auxiliary head lets the network keep it and still get a clean score target.
- **Wider networks are only slightly better at 64.6M positions.** With net7's recipe: h256 0.00653,
  h384 0.00649, h512 0.00649. At 47.4M all three were level. The gap is opening as data grows, but
  h512 searches about 40% slower, so h256 stays for now.
- **A policy head hurts at every weight tried.** The move played (from and to squares,
  cross-entropy), on net7's recipe and data: weight 0.0003 0.00655, 0.001 0.00657, 0.003 0.00668,
  0.03 0.00726 at epoch 12 (stopped), against 0.00653 without it. The harm grows steadily with the
  weight. Predicting moves seems to compete with the value target for 256 hidden units rather than
  teach them anything useful. A wider first layer might change that.
- **A self-distillation head helps a little, and a validation pitfall turned up.** On net8's
  snapshot (91.3M positions, net8 0.00674), a head learning net8's own evaluation (born-again)
  reached 0.00671. That result is clean, since net8 never saw its validation games. A head
  learning net7 reached 0.00667, but that number is contaminated. The validation split is redrawn
  whenever the data changes, so most of net8's validation games were in net7's training data. That
  is why net7 itself scores 0.00671 there, better than net8, while losing to net8 by 43 Elo in
  games. Fix: choose validation games by a stable hash of each game, so networks from different
  generations share the same unseen games. Both variants need SPRTs.
- **Two data-pipeline fixes for net9 onward.** Position keys came from Python's `hash()`, which is
  randomised per process, so duplicates across cache chunks from different runs were never removed.
  On the 79.0M positions of generations 1-3 and the SPRT games, deterministic keys remove 10.19% as
  duplicates against 9.03% before: 918k positions (1.16%) had been counted twice. Validation games
  are now chosen by a stable per-game key (the key of the game's first position), the fix for the
  pitfall above. Networks up to net8 were trained without either fix.
- **Training hyperparameters barely move validation loss.** Against net7's 0.00653: 40 epochs
  0.00649, learning rate 0.002 0.00651, batch 8,192 0.00651. Eight material output buckets reached
  0.00650; their SPRT is running.
- **More hidden neurons don't help yet.** At 47.4M positions with the head: h256 0.00651, h384
  0.00652, h512 0.00653, while h512 searches about 40% slower. Data, not network size, is the limit.

### Findings from existing games (2026-10-22, no new games played)

Two methodology questions, answered from the 32,743 SPRT and pre-screen games in `engines/sprt.pgn`
by *Claude Code* while the PC was in use. Scripts: `scripts/research/` (each reads only the PGN).

- **Truncated games judged by the base engine: rejected.** The idea: stop each game after P plies and
  score it with the unchanged engine's eval instead of playing it out. Signal per CPU second, relative
  to the final results: 0.18× at P=10, 0.56× at 20, 0.35× at 30, 0.59× at 40, 0.85× at 60. It
  is never cheaper, and it is misleading. For the history heuristic's first test it found a large
  "effect" the results did not (a shift in eval scale, not strength), and for SEE it got the sign
  wrong. Engine evals are not a substitute for results.
- **Openings the engine itself scores as unbalanced carry more signal: a lead.** UHO openings never
  repeat between tests (the book has 2.6 million), so "openings that were informative before" cannot
  be measured. Binning pairs by ChessSI's own |eval| of the opening instead, signal per pair relative
  to its run was 0.63× below 0.3 pawns, about 0.8-1.05× between 0.3 and 0.7, 1.29× at 0.7-0.8 and
  1.46× at 0.8-1.0 (about ±0.2 each; 5,072 pairs). Selecting openings by an eval band is what UHO
  already does with Stockfish's eval, so this is Known in principle. The candidate variation is
  re-filtering by the tested engine's own eval, so the band tracks the engine's strength. Next: build a
  book from the 0.7+ band, then compare SPRT lengths on the same patches.

## Measurements

Rating checks, not ideas: they change no code, get no SPRT and don't count toward the hit rate. Log
each result here with the date, the commit and its bench.

- **Gauntlet against rated engines,** after ideas 1-4 are tested. Play a few hundred games against 3-4
  open-source engines with known CCRL Blitz ratings, picked to sit above and below ChessSI, using
  `fastchess -tournament gauntlet` with the same book and time control as SPRTs. Fitting the scores
  to the opponents' ratings turns the strength estimate into a measured rating. Repeat after major
  milestones (end of phase 2, first NNUE) to chart progress.

| Date | Commit | Bench | Opponents | Games | Rating |
| --- | --- | --- | --- | --- | --- |
| 2026-10-22 | `74412b7` | 864538 | Stash 12, 13, 14, 15.3, 17, 19 (CCRL Blitz 1883-2474) | 2,400 at 10+0.1, 8moves_v3 book, 13 concurrent | **2440 ± 19** |
| 2026-10-23 | `cdfc298` (net7) | 264979 | Stash 19, 20.0.1, 21, 25, 27, 30, 31, 33, 34, 36 (CCRL Blitz 2474-3375) | 959 at 10+0.1, 8moves_v3 book, 4 concurrent (cores 0-3) | **3150 ± 26** |
| 2026-10-23 | `d2b1e25` (net8, SEE in quiescence) | 137954 | Stash 27, 30, 31, 33, 34, 36 (CCRL Blitz 3049-3375) | 600 at 10+0.1, 8moves_v3 book, 4 concurrent (cores 6-9) | 3176 ± 29 |
| 2026-10-24 | `7af0aae` (net10, speed series) | 158506 | Stash 27, 30, 31, 33, 34, 36 (CCRL Blitz 3049-3375) | 1,200 at 10+0.1, 8moves_v3 book, 12 concurrent (cores 0-12) | **3284 ± 21** |
| 2026-10-31 | `da0d59c` (net14, continuation history, null move scaled by eval − beta; the tree of `main` at `dcb9226`) | 64462 | Stash 30, 31, 33, 34, 36, 37 (CCRL Blitz 3153-3417) | 1,200 at 10+0.1, 8moves_v3 book, 8 concurrent (cores 12-19, PC in use) | **3499 ± 23** |
| 2026-11-01 | `8912405` (the same engine as `da0d59c`) | 64462 | CCRL-style: Stash 36, 37, Stockfish 10, Viridithas 10.0.0, Koivisto 9.0, Stormphrax 6.0.0, Halogen 16.0.0 (single-CPU CCRL Blitz 3375-3720, 2026-10-31 list) | 1,260 at **80.71+0.673** (CCRL's 2'+1" on an i7-4770k, scaled by a Stockfish 10 bench), Hash 128, 8moves_v3 book, no tablebases, 12 concurrent (cores 8-19) | **3420 ± 21** |
| 2026-11-03 | `014dd979` (net22-h768, linear history bonus, RFP improving, NNUE and move-ordering speedups) | 50868 | Same seven-engine CCRL-style pool as 2026-11-01 (single-CPU CCRL Blitz 3375-3720, 2026-10-31 list) | 1,260 at **80.65+0.672**, Hash 128, Threads 1, 8moves_v3 book, no tablebases, 12 concurrent (PC2 E-cores 8-19) | **3482 ± 21** |
| 2026-12-07 | `870318d6` (net41, bench 41553; played with the engine-identical `63bade13`) | 41553 | Same seven-engine CCRL-style pool (single-CPU CCRL Blitz 3375-3720, 2026-10-31 list) | 1,260 at **80.71+0.673**, Hash 128, Threads 1, 8moves_v3 book, no tablebases, 17 concurrent (PC1 WSL cores 0-17, performance and efficiency cores mixed) | **3582 ± 20** |
| 2026-12-18 | `177930b1` (net44, bench 42154; played with the binary-identical `b32c8cb4` of `claude/integration`) | 42154 | Same seven-engine CCRL-style pool (single-CPU CCRL Blitz 3375-3720, 2026-10-31 list) | 1,260 at **80.71+0.673**, Hash 128, Threads 1, 8moves_v3 book, no tablebases, 17 concurrent (PC1 WSL cores 0-15, 17 and 18, performance and efficiency cores mixed). Scores: Stash 36 85.6%, Stash 37 80.8%, Stockfish 10 67.8%, Viridithas 10 65.3%, Koivisto 9 46.1%, Stormphrax 6 40.6%, Halogen 16 34.2% (0 wins, 57 losses, 123 draws) | **3634 ± 21** |
| 2026-12-19 | `8f37ab44` with net45 (80% result weight; engine sources identical to main `a3f4d59b`) | 42427 | Same seven-engine CCRL-style pool | 1,260 at **80.71+0.673**, Hash 128, Threads 1, 8moves_v3 book with the 2026-12-18 run's seed, so each opponent and round had the same opening, no tablebases, 15 concurrent (17 on 2026-12-18, same PC; at the first White move after the book the unchanged opponents searched 0.375 plies deeper in this run, so the conditions were not equal). Scores: Stash 36 88.9%, Stash 37 79.7%, Stockfish 10 71.7%, Viridithas 10 66.4%, Koivisto 9 51.1%, Stormphrax 6 44.2%, Halogen 16 36.4% (1 win, 50 losses, 129 draws). Paired with 2026-12-18: +2.58 percentage points (60.04% to 62.62%), 95% interval +1.07 to +4.13, endpoint fixed beforehand with one interim look at 819 games. Koivisto, Stormphrax and Halogen together: 25 wins, 424 draws, 91 losses (8, 419, 113 before). No game lost on time | **3654 ± 21** |

The 2026-11-03 gauntlet finished on PC2 at 05:30 Arizona time, with no time forfeits. Its Stockfish
10 bench median was 1,380 ms, versus PC1's 1,381 ms for the earlier run. The same opponent pool
gave an estimate 62 points above the earlier 3420; this is still an estimate under the recorded
conditions, not a CCRL listing. There were no wins in the 540 games against Koivisto, Stormphrax and
Halogen. Source: PC2 `~/gauntlet/ccrl/run-main-014dd97/{info,rating}.txt`.

**The CCRL-style gauntlet (2026-11-01).** CCRL Blitz plays 2'+1" on an i7-4770k and scales each tester's
time control by a Stockfish 10 `bench` (3,939,338 nodes in 2,054 ms on the reference machine, per the
CCRL Blitz conditions thread on TalkChess). Here 12 simultaneous benches on the gauntlet's cores took a
median 1,381 ms (all within 1,367-1,395), a factor of 0.6726, so 2'+1" became 80.71+0.673. Hash 128 as
on CCRL, generic balanced book, no pondering. ChessSI scored 56.9% against Stash 36, 51.1% against
Stash 37, 34.4% against Stockfish 10, 40.8% against Viridithas 10.0.0, and 18.3%, 14.4% and 16.1% against
Koivisto 9.0, Stormphrax 6.0.0 and Halogen 16.0.0, with no wins in 540 games against those three (30%
draws). The rating is 79 points below the 10+0.1 gauntlet of the same engine: at about 5× the thinking
time, and against stronger, more varied opponents, ChessSI does relatively worse. Two differences from
CCRL remain: CCRL gives 4-6 piece tablebases to engines that use them (the opponents here had none,
which flatters ChessSI a little), and its testers' machines differ. This is an estimate under those
conditions, not a CCRL rating.

The 2026-10-22 gauntlet used a balanced book (`8moves_v3`), not the SPRT book: UHO openings give one
side an edge, which stretches rating gaps. Run it with `scripts/gauntlet.sh`. The ± is statistical
only; 10+0.1 is much faster than CCRL's 2+1, so treat the rating as approximate. Performance rose
with opponent strength (2356-2402 vs the weakest, 2461-2467 vs Stash 17 and 19), a sign of rating
compression at the extremes, so the true figure is likely nearer 2460. The 12 time forfeits, all by
Stash, were excluded. Stash 20.0.1 (2512) and 21 (2714) are now built for later gauntlets, so the
next one has opponents above ChessSI.

The 2026-10-23 gauntlet rates net7 before SEE pruning in quiescence, 710 Elo above the first
gauntlet. Since `74412b7` the engine gained the NNUE, which was worth +203, +139 and +104 in
self-play across three networks. It also gained aspiration windows, the history heuristic, late move
pruning, futility pruning and RFP. It ran in two parts. The first pool was
Stash 19-27, where ChessSI scored 70-99%, too high to say much. It was stopped after 359 games, and
600 more were played against Stash 27-36, chosen to bracket ChessSI. Those alone give 3140 ± 30.
ChessSI scored 49% against Stash 30 (3153). Performance was 3090-3150 against the four strongest
opponents and 3200 against Stash 27, so compression at the extremes again lifts the combined figure
a little. Each Stash build reproduces the bench in its release commit. The same caveat applies: this
is 10+0.1 under WSL, not CCRL's conditions.

The net8 gauntlet used only the Stash 27-36 pool, where net7 had scored 3140 ± 30. So the gain is
+36 against outside engines, from net8 and SEE pruning together, whose self-play gains were +43
and +22. Against the same opponents: Stash 30 went from 49% to 62%, Stash 33 from 30% to 36%, and
Stash 36 from 18% to 22%.

The 2026-10-24 gauntlet rates `main` after net9 (+48.4 in self-play), the speed series (+28.4) and
net10 (+56.8): +133.6 in self-play became +108 against the same Stash 27-36 pool, a larger share than
net8's (+65 became +36). Scores: Stash 27 80%, Stash 30 65%, Stash 31 66%, Stash 33 52%, Stash 34 48%,
Stash 36 31%; performance 3238-3321 against each. It ran at 12 concurrent rather than 4, with twice
the games. Only Stash 36 is now clearly stronger, so the next gauntlet needs opponents above 3400.

The 2026-10-31 gauntlet rates `main` after the promotion of #78 and the merges of #81 and #82. The last
gauntlet before it, 3452 ± 24 on 2026-10-30 (run by Grok, see README.md, not in this table), rated net14
with singular extensions and IIR; since then non-pawn correction history (+16.7 in self-play),
continuation history (+22.5) and the eval-scaled null move (+7.9) were added: +47.1 in self-play, +47
here, though against a different pool. Stash 27 (91% last time) was dropped and Stash 37 added, built
from its `v37.0` tag (bench 4,646,465, as in its release commit), at 3417 ± 11 from the CCRL Blitz list
of 2026-10-31 (2,359 games); the other ratings are the ones used before. Scores: Stash 30 89%, Stash 31
89%, Stash 33 82%, Stash 34 79%, Stash 36 64%, Stash 37 52%. Performance was 3429 against Stash 37 and
3475 against Stash 36, but 3507-3571 against the four weaker ones: the compression at the extremes seen
before, so the true figure is likely somewhat below 3499. The next gauntlet needs opponents above
Stash, with known CCRL ratings.
