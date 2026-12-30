# ChessSI

**A chess program built mostly by AI.**

I want to see how good AI really is at research. So I gave it a hard job: build the best chess program in the world.

The AI comes up with the ideas, writes most of the code and tests it. I decide where it goes and what gets in.

## How good is it?

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/rating-dark.svg">
  <img src="docs/rating-light.svg" width="760" alt="Line chart. ChessSI's measured rating rises from 3420 on 1 November 2026 to 3710 on 25 December 2026. First place on the CCRL Blitz list is at about 3790.">
</picture>

Very good. It is far stronger than any human player, but it is not the best program yet.

Its rating is about **3710**. The best one, Stockfish, is at about 3790 when it runs on one processor core like ours, and 3805 on eight. We measured the 3710 ourselves, so it is not official.

The goal is to reach first place and beat Stockfish, the most famous chess program.

## How does it work?

- **It looks ahead.** It tries moves, then the replies, then the replies to those.
- **It judges.** A small neural network looks at each position and says who is winning.
- **It learns by playing itself.** It has played millions of games against itself. It never learns from another chess program.

## How does it get better?

1. The AI has an idea and writes the code.
2. The new version plays the old version, often for thousands of games.
3. If the new version is clearly better, we keep it. If not, we throw it out.

We write down every idea, even the bad ones. There are more than 250 results in [the list](docs/IDEAS.md).

## What have we learned?

- **Lots of quick practice games beat a few slow ones.**
- **Winning and losing teaches it more than its own opinions do.**
- **New ideas are hard.** The AI's four completely new chess ideas all failed. Most of the progress came from known ideas,
  done well.

## What's new?

*27 December 2026*

- It uses its time better during a game.
- It has a new neural network that judges positions a little better.
- Several other ideas did not work out.

## Can I play against it?

Yes, but you have to build it yourself for now. You need Linux, a Mac, or Windows with WSL.
[This guide](docs/SETUP.md) helps you get ready. Then run:

```
git clone https://github.com/LupeHiguera/ChessSI.git
cd ChessSI
make
```

You now have a program called `chesssi`. It has no board of its own, so add it to a free chess app such as
Cute Chess, Arena or En Croissant.

<details>
<summary><b>For developers</b></summary>

| Command | What it does |
| --- | --- |
| `make test` | Checks the move generator against known counts. Every result must say `0 failed` |
| `./chesssi bench` | Runs a fixed search, to check the build |
| `make pgo CXX=clang++` | Builds a version that is about 10% faster. Needs clang, lld and llvm-profdata |

**Bench:** `38540` nodes. If your build prints another number, it is not the same engine.

**Search.** Principal variation search with a transposition table, null-move, futility and late-move pruning, ProbCut,
late move reductions and singular extensions. The `Threads` option runs Lazy SMP.

**Network.** An NNUE with a first layer of 1,024 units for each side, fed by the pieces and by the attacks between them, then
16 hidden units in the output.

**Testing.** SPRT matches with fastchess. The rules are in [AGENTS.md](AGENTS.md).

| Folder | What is in it |
| --- | --- |
| `src/` | The engine, in C++ |
| `nnue/` | The network trainer, in PyTorch |
| `gpu/` | Self-play and tuning on graphics cards |
| `nets/` | The networks |
| `scripts/` | Testing and match tools |

</details>

## Want to know more?

- [Every idea we tried, in plain words](docs/AUDIT.md)
- [The full test log, for developers](docs/IDEAS.md)
- [Every rating we measured](docs/RATINGS.md)
- [Every neural network we trained](nets/README.md)
- [The rules the AI works by](AGENTS.md)
- [The plan](docs/PLAN.md)

ChessSI is free and open source, under the [MIT License](LICENSE).
