#!/usr/bin/env bash
# Rate HEAD under CCRL Blitz-style conditions, as in the gauntlets of 2026-11-01 onward (docs/IDEAS.md,
# "The CCRL-style gauntlet"): CCRL's 2'+1" scaled to this machine by a Stockfish 10 bench, Hash 128,
# single-CPU opponents with known CCRL Blitz ratings, balanced openings, no tablebases.
#
#   CPUS=8-19 scripts/ccrl-gauntlet.sh
#
# Settings (environment variables):
#   OPPONENTS=dir    the CCRL pool: binaries plus ratings.txt (default: ~/gauntlet/ccrl/pool)
#   SF10=path        Stockfish 10 binary for the speed reference (default: $OPPONENTS/stockfish10)
#   CPUS=list        cores to use, e.g. 8-19 or 1-4,12-18; one bench runs per core, as the games will
#   CONCURRENCY=N    games in parallel (default: one per core in CPUS)
#   ROUNDS=90        game pairs per opponent (90 x 2 x 7 opponents = 1,260 games, as before)
#   FACTOR=x         skip the bench and use this time factor (machine ms / 2,054 ms)
#
# CCRL's reference machine (i7-4770k) runs Stockfish 10's default `bench` (3,939,338 nodes) in 2,054 ms.
# This script runs that bench on every core at once, takes the median time, and scales 2'+1" by
# median / 2,054. The rest is scripts/gauntlet.sh with TC, HASH=128 and the pool above.
set -euo pipefail
cd "$(dirname "$0")/.."

OPPONENTS=${OPPONENTS:-$HOME/gauntlet/ccrl/pool}
SF10=${SF10:-$OPPONENTS/stockfish10}
ROUNDS=${ROUNDS:-90}
REF_MS=2054
REF_NODES=3939338

expand_cpus() { # "1-4,12-18" -> "1 2 3 4 12 ... 18"
    local part out=()
    IFS=',' read -ra parts <<< "$1"
    for part in "${parts[@]}"; do
        if [[ $part == *-* ]]; then out+=($(seq "${part%-*}" "${part#*-}")); else out+=("$part"); fi
    done
    echo "${out[@]}"
}

if [ -n "${CPUS:-}" ]; then
    cores=($(expand_cpus "$CPUS"))
else
    cores=($(seq 0 $(( $(getconf _NPROCESSORS_ONLN) - 1 ))))
fi
CONCURRENCY=${CONCURRENCY:-${#cores[@]}}

if [ -z "${FACTOR:-}" ]; then
    [ -x "$SF10" ] || { echo "Stockfish 10 not found at $SF10 (set SF10=path)" >&2; exit 1; }
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    echo "Stockfish 10 bench on ${#cores[@]} cores at once (${cores[*]})..."
    for c in "${cores[@]}"; do
        taskset -c "$c" "$SF10" bench > /dev/null 2> "$tmp/$c.txt" &
    done
    wait
    for c in "${cores[@]}"; do
        nodes=$(awk -F: '/Nodes searched/ {gsub(/ /, "", $2); print $2}' "$tmp/$c.txt")
        [ "$nodes" = "$REF_NODES" ] || { echo "Core $c: $nodes nodes, not $REF_NODES: not Stockfish 10's bench" >&2; exit 1; }
        awk -F: '/Total time/ {gsub(/ /, "", $2); print $2}' "$tmp/$c.txt"
    done | sort -n > "$tmp/times"
    n=$(wc -l < "$tmp/times")
    median=$(awk -v n="$n" 'NR == int((n + 1) / 2) {print}' "$tmp/times")
    echo "Bench times: $(head -1 "$tmp/times")-$(tail -1 "$tmp/times") ms, median $median ms (reference $REF_MS)"
    FACTOR=$(awk -v m="$median" -v r="$REF_MS" 'BEGIN {printf "%.4f", m / r}')
fi

TC=$(awk -v f="$FACTOR" 'BEGIN {printf "%.2f+%.3f", 120 * f, f}')
echo "Factor $FACTOR: CCRL's 2'+1\" becomes $TC here"

CPUS=${CPUS:-} TC="$TC" HASH=128 ROUNDS="$ROUNDS" OPPONENTS="$OPPONENTS" CONCURRENCY="$CONCURRENCY" \
    exec scripts/gauntlet.sh
