#!/usr/bin/env bash
# draw.sh <engine>: a draw one move away must score 0 at depth 1, where the drawn position is the search's last.
set -euo pipefail
exe=$1
score() {
    printf '%s\n' "ucinewgame" "position fen $1" "go depth 1" "ucinewgame" "quit" | "$exe" | awk '/ score / { for (i = 1; i < NF; ++i) if ($i == "score") s = $(i + 1) " " $(i + 2) } END { print s }'
}
# Black, a queen down, can repeat for the third time; then a quiet move that ends the game by the fifty-move rule.
for p in "6k1/8/8/8/8/3Q4/8/1K6 w - - 0 1 moves b1b2 g8f8 b2b1 f8g8 b1c1 g8h8 c1b1" "7k/8/8/8/8/3Q4/8/1K6 b - - 99 51" \
         "1k6/8/3q4/8/8/8/8/6K1 b - - 0 1 moves b8b7 g1f1 b7b8 f1g1 b8c8 g1h1 c8b8"; do
    s=$(score "$p")
    [ "$s" = "cp 0" ] || { echo "draw test FAILED: $s, not cp 0, for $p"; exit 1; }
done
echo "draw test passed"
