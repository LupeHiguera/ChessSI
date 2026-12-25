#!/usr/bin/env bash
# bench.sh <engine>: bench typed in a session must count what it counts in a new process, whatever was searched before.
set -euo pipefail
exe=$1
# The node count of "bench 5" after the given commands, and how many moves those announced.
count() {
    printf '%s\n' "$@" "bench 5" "quit" | "$exe" | awk '/^bestmove/ { ++moves } / nodes .* nps$/ && !/^info/ { n = $1 } END { print n, moves + 0 }'
}
fresh=$(count isready)
[[ $fresh =~ ^[1-9][0-9]*\ 0$ ]] || { echo "bench test FAILED: no node count, but '$fresh'"; exit 1; }
check() {
    local want="${fresh% *} $1" got; shift
    got=$(count "$@") || got="no clean exit"
    [ "$got" = "$want" ] || { echo "bench test FAILED: $got, not $want (nodes, moves), after: $*"; exit 1; }
}
check 0 stop
check 1 "go depth 3" stop
check 1 "go infinite" stop
check 1 "go depth 3" ucinewgame
check 1 "go infinite"
check 1 "go depth 60"
echo "bench test passed"
