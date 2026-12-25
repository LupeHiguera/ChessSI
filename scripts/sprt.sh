#!/usr/bin/env bash
# SPRT the working tree against a git ref with fastchess.
#
#   scripts/sprt.sh [base-ref]          base-ref defaults to HEAD
#
# Settings (environment variables):
#   TC=10+0.1        time control; confirm winners with TC=60+0.6 HASH=128
#   HASH=16          hash per engine in MB. Time per move over hash size, against CCRL Blitz (2'+1", 128 MB)
#                    at this PC's speed (calculated): 10+0.1 with 16 MB about 1.05 times, 60+0.6 with 16 MB
#                    about 6.3 times, 60+0.6 with 128 MB about 0.8 times. A match needs
#                    2 x CONCURRENCY x HASH MB for the tables: 3.75 GB for 15 games at 128
#   ELO0=0 ELO1=10   SPRT bounds in normalized Elo; use ELO0=-5 ELO1=0 for simplifications
#   ALPHA=0.05 BETA=0.05  SPRT error rates (false pass, false fail)
#   ROUNDS=100000    maximum game pairs before stopping undecided
#   CONCURRENCY=N    games in parallel (default: cores - 2)
#   CPUS=list        run everything on these cores only, e.g. CPUS=0-13 (see "Sharing the PC" in AGENTS.md)
#   BOOK=path        EPD opening book (default: books/UHO_Lichess_4852_v1.epd)
#   FASTCHESS=path   fastchess binary (default: fastchess on PATH)
#
# Decided games end early to save CPU: a resign when both engines agree one side is 4+ pawns up for
# 3 moves, a draw from move 40 when both report a score within 0.1 pawns for 8 moves.
set -euo pipefail
if [ -n "${CPUS:-}" ] && [ -z "${SPRT_PINNED:-}" ]; then
    SPRT_PINNED=1 exec taskset -c "$CPUS" "$0" "$@"
fi
cd "$(dirname "$0")/.."

BASE_REF=${1:-HEAD}
TC=${TC:-10+0.1}
HASH=${HASH:-16}
ELO0=${ELO0:-0}
ELO1=${ELO1:-10}
ALPHA=${ALPHA:-0.05}
BETA=${BETA:-0.05}
ROUNDS=${ROUNDS:-100000}
BOOK=${BOOK:-books/UHO_Lichess_4852_v1.epd}
FASTCHESS=${FASTCHESS:-fastchess}
CORES=$(getconf _NPROCESSORS_ONLN)
CONCURRENCY=${CONCURRENCY:-$(( CORES > 3 ? CORES - 2 : 1 ))}

if [ ! -f "$BOOK" ]; then
    echo "Opening book not found: $BOOK (see docs/SETUP.md)" >&2
    exit 1
fi
command -v "$FASTCHESS" >/dev/null || { echo "fastchess not found (see docs/SETUP.md)" >&2; exit 1; }

mkdir -p engines
rm -rf engines/base-src
mkdir engines/base-src
git archive "$BASE_REF" | tar -x -C engines/base-src

# make compares times only, and git archive gives files the time of their commit: without the rm, an engine left here
# from a newer ref would be kept and played as the older one.
rm -f engines/new engines/base
make -s EXE=engines/new
make -s -C engines/base-src EXE="$PWD/engines/base"

# The node count of an engine's bench; a crash or a last line without one stops the script.
bench() {
    local out nodes
    out=$("$1" bench) || { echo "BENCH FAILED: $1 (exit $?)" >&2; exit 1; }
    nodes=$(tail -1 <<< "$out" | cut -d' ' -f1)
    [[ $nodes =~ ^[0-9]+$ ]] || { echo "BENCH FAILED: $1 printed no node count" >&2; exit 1; }
    echo "$nodes"
}
new_bench=$(bench engines/new)
base_bench=$(bench engines/base)
echo "new  ($(git rev-parse --short HEAD)+working tree): bench $new_bench"
echo "base ($BASE_REF): bench $base_bench"
if [ "$new_bench" = "$base_bench" ]; then
    echo "NOTE: equal benches: right for a speedup or refactor, wrong for a change to the search or evaluation"
fi
echo "SPRT [$ELO0, $ELO1] alpha $ALPHA beta $BETA at $TC, Hash $HASH, $CONCURRENCY games in parallel${CPUS:+ on cores $CPUS}, at most $ROUNDS pairs"

"$FASTCHESS" \
    -engine cmd=engines/new name=new \
    -engine cmd=engines/base name=base \
    -each tc="$TC" option.Hash="$HASH" option.Threads=1 \
    -openings file="$BOOK" format=epd order=random \
    -rounds "$ROUNDS" -games 2 -repeat -recover \
    -resign movecount=3 score=400 twosided=true \
    -draw movenumber=40 movecount=8 score=10 \
    -concurrency "$CONCURRENCY" \
    -sprt elo0="$ELO0" elo1="$ELO1" alpha="$ALPHA" beta="$BETA" model=normalized \
    -pgnout file=engines/sprt.pgn
