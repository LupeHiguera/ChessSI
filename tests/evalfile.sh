#!/usr/bin/env bash
# evalfile.sh <engine> [network]: loading a network must forget the old one's searches, and a failed load must change nothing.
set -euo pipefail
exe=$1; net=${2:-}
# Nodes and move of a second search of one position, with the given command between the two searches.
second() {
    printf '%s\n' "ucinewgame" "position fen r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3" "go depth 7" "$1" \
        "position fen r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3" "go depth 7" "ucinewgame" "quit" |
        "$exe" | awk '/ nodes / { for (i = 1; i < NF; ++i) if ($i == "nodes") n = $(i + 1) } /^bestmove/ { last = n " " $2 } END { print last }'
}
fresh=$(second ucinewgame); warm=$(second isready); failed=$(second "setoption name EvalFile value /nonexistent")
[ "$fresh" != "$warm" ] || { echo "EvalFile: the test position does not tell a warm search from a fresh one"; exit 1; }
[ "$failed" = "$warm" ] || { echo "EvalFile: a failed load changed the search: $failed, not $warm"; exit 1; }
for file in "<embedded>" $net; do
    loaded=$(second "setoption name EvalFile value $file")
    [ "$loaded" = "$fresh" ] || { echo "EvalFile: $file kept old searches: $loaded, not $fresh"; exit 1; }
done
echo "EvalFile test passed"
