#!/usr/bin/env bash
# dead_draw.sh <engine>: self-play must stop at the first position in which neither side can mate (bare kings, or one minor piece).
set -euo pipefail
exe=$1; out=$(mktemp); trap 'rm -f "$out"' EXIT
"$exe" datagen "$out" 150 1 200 > /dev/null
# Such a position has two or three men and no pawn, rook or queen. The row after it must belong to the next game.
read -r dead on notdrawn < <(awk -F' [|] ' '{ split($1, f, " "); men = f[1]; gsub(/[^A-Za-z]/, "", men); d = length(men) <= 3 && men !~ /[PRQprq]/
    dead += d; on += d && last; last = d; notdrawn += d && $3 != "0.5" } END { print dead + 0, on + 0, notdrawn + 0 }' "$out")
[ "$dead" -gt 0 ] || { echo "dead draw test FAILED: no game reached such a position"; exit 1; }
[ "$on" = 0 ] && [ "$notdrawn" = 0 ] || { echo "dead draw test FAILED: $dead rows, $on of them played on, $notdrawn not drawn"; exit 1; }
echo "dead draw test passed ($dead games)"
