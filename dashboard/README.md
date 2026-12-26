# ChessSI self-play dashboard

A local page for SPRT runs, measured strength, and game replay. It only
displays numbers that are already in a file. Empty cells were not in the
source. Rows badged **Fixture** come from `dashboard/fixtures/` and are not
ChessSI results.

## Run

From the repo root:

```bash
./dashboard/run.sh
```

Then open <http://127.0.0.1:8765>. The script creates `dashboard/.venv`
if needed, installs the Python `chess` package there, rebuilds
`dashboard/data/`, and serves the page.
Stop it with Ctrl-C. Another port: `./dashboard/run.sh --port 8770`.

Re-run the same command after a test finishes. The server does not watch
the files.

## What it reads

| View | Source |
| --- | --- |
| SPRT table | The benchmark log in `docs/IDEAS.md` |
| W/D/L, LLR bounds, trajectories | fastchess logs: `engines/**/*.log`, `engines/**/*.txt`, `docs/research/**/*.txt`, and any file passed with `--log`. A markdown file is used only to fill in a row the benchmark log already has. |
| Strength curve | The measured-rating table in `README.md` |
| Extra rating points | `engines/**/rating.txt` and `--rating`. A file is plotted on the curve only when it has a date. Gauntlet directories named `engines/gauntlet-<commit>-<tc>/` are listed with that commit and time control. |
| Games | `engines/**/*.pgn`, `dashboard/fixtures/*.pgn`, and `--pgn`. The first 40 games of each file are kept (`--max-games` changes that). |

`engines/` is gitignored, so a fresh checkout has the benchmark log and the
README ratings, and no PGNs. Game replay and a multi-point LLR curve then
use the labeled fixtures.

Point the page at a live test:

```bash
python3 dashboard/ingest.py \
  --log engines/sprt.log \
  --pgn engines/sprt.pgn \
  --rating engines/gauntlet-abcdef1-10_0.1/rating.txt
python3 dashboard/serve.py
```

fastchess prints a `Results of …` block as the match goes. Each block becomes
one point on the LLR and Elo charts. A log that never prints `Finished match`
or `H0`/`H1 was accepted` is shown as running. Move comments shaped like
`{+0.32/12 0.10s}` (the form fastchess writes, pawns from the side to move)
are the eval bar and the eval graph. A PGN without those comments leaves the
bar labeled unavailable.

## Tests

```bash
python3 dashboard/test_ingest.py
```
