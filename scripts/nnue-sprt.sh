#!/usr/bin/env bash
# SPRT one network against another, both loaded with EvalFile into the same binary.
#
#   scripts/nnue-sprt.sh <new.nnue> <base.nnue>
#
# The binary is built from REF (default HEAD) into engines/<NAME>-bin, so the working tree can hold
# other changes. Output goes to stdout (redirect it to a log); games go to engines/<NAME>.pgn.
#
# Both networks are copied to engines/net-<sha256>.nnue and played from there. fastchess has each engine load its
# network again before every game, so a file must not change during a match; a copy named after its contents never does,
# whatever other tests start. The match does not start (exit 1) when a file is missing, when both hold the same bytes,
# or when the binary does not say that it loaded each copy: an engine that cannot load a network plays on with its
# built-in one. "REFUSED:" marks a fault of the networks given, which another try would meet again (idea-queue.sh skips
# such a line). The engine reads a path only up to its first space, so this folder's path must have none.
#
# Settings (environment variables), as in sprt.sh:
#   NAME=nnue-sprt   name for the binary and PGN, so several tests can run at once
#   REF=HEAD         commit to build the binary from
#   HASH=16          hash per engine in MB; use HASH=128 with TC=60+0.6 (see sprt.sh)
#   TC=10+0.1  ELO0=0 ELO1=10  ALPHA=0.05 BETA=0.05  ROUNDS=100000  CONCURRENCY=N  CPUS=list
#   BOOK=path        EPD opening book (default: books/UHO_Lichess_4852_v1.epd)
#   FASTCHESS=path   fastchess binary (default: fastchess on PATH)
set -euo pipefail
if [ -n "${CPUS:-}" ] && [ -z "${SPRT_PINNED:-}" ]; then
    SPRT_PINNED=1 exec taskset -c "$CPUS" "$0" "$@"
fi
cd "$(dirname "$0")/.."

new=${1:?usage: scripts/nnue-sprt.sh <new.nnue> <base.nnue>}
base=${2:?usage: scripts/nnue-sprt.sh <new.nnue> <base.nnue>}
NAME=${NAME:-nnue-sprt} REF=${REF:-HEAD}
TC=${TC:-10+0.1} HASH=${HASH:-16} ELO0=${ELO0:-0} ELO1=${ELO1:-10} ALPHA=${ALPHA:-0.05} BETA=${BETA:-0.05}
ROUNDS=${ROUNDS:-100000}
BOOK=${BOOK:-books/UHO_Lichess_4852_v1.epd}
FASTCHESS=${FASTCHESS:-fastchess}
CORES=$(getconf _NPROCESSORS_ONLN)
CONCURRENCY=${CONCURRENCY:-$(( CORES > 3 ? CORES - 2 : 1 ))}
[ -f "$BOOK" ] || { echo "Opening book not found: $BOOK (see docs/SETUP.md)" >&2; exit 1; }
command -v "$FASTCHESS" >/dev/null || { echo "fastchess not found (see docs/SETUP.md)" >&2; exit 1; }

case $PWD in *" "*) echo "the path of this folder has a space, so the engine cannot load a network from it: $PWD" >&2; exit 1 ;; esac
refuse() { echo "REFUSED: $1" >&2; exit 1; }
for f in "$new" "$base"; do [ -f "$f" ] || refuse "no such network file: $f"; done

mkdir -p engines
# Copies a network and prints the copy's path. The hash is the copy's own, so a source still being written does no harm.
keep() {
    local tmp=engines/net-$$.tmp sum copy
    cp "$1" "$tmp" && sum=$(sha256sum < "$tmp") || return 1
    copy=engines/net-${sum%% *}.nnue
    if cmp -s "$tmp" "$copy"; then rm -f "$tmp"; else mv -f "$tmp" "$copy"; fi || return 1
    echo "$PWD/$copy"
}
new_copy=$(keep "$new")
base_copy=$(keep "$base")
[ "$new_copy" != "$base_copy" ] || refuse "the two networks are the same: $new, $base"

# make compares times only, and git archive gives files the time of their commit: without the rm, an engine left here
# from a newer ref would be kept and played under the name of the older one.
rm -f "engines/$NAME-bin"
rm -rf "engines/$NAME-src"; mkdir "engines/$NAME-src"
git archive "$REF" | tar -x -C "engines/$NAME-src"
make -s -C "engines/$NAME-src" EXE="$PWD/engines/$NAME-bin"
for f in "$new_copy" "$base_copy"; do
    out=$(printf 'setoption name EvalFile value %s\nquit\n' "$f" | "engines/$NAME-bin") || true
    grep -qxF "info string loaded network $f" <<< "$out" && continue
    if [ "$f" = "$new_copy" ]; then given=$new; else given=$base; fi
    if grep -qxF "info string could not load network $f" <<< "$out"; then refuse "the binary from $REF cannot load $given"; fi
    echo "the binary from $REF did not say whether it loaded $given" >&2; exit 1 # it does not run, or not as expected
done
sha256sum "engines/$NAME-bin" "$new_copy" "$base_copy"
n=$(basename "$new" .nnue) b=$(basename "$base" .nnue)
echo "binary from $(git rev-parse --short "$REF"); $n vs $b at $TC, Hash $HASH, SPRT [$ELO0, $ELO1], $CONCURRENCY games in parallel${CPUS:+ on cores $CPUS}"

"$FASTCHESS" \
    -engine cmd="engines/$NAME-bin" name="$n" option.EvalFile="$new_copy" \
    -engine cmd="engines/$NAME-bin" name="$b" option.EvalFile="$base_copy" \
    -each tc="$TC" option.Hash="$HASH" option.Threads=1 \
    -openings file="$BOOK" format=epd order=random \
    -rounds "$ROUNDS" -games 2 -repeat -recover \
    -resign movecount=3 score=400 twosided=true \
    -draw movenumber=40 movecount=8 score=10 \
    -concurrency "$CONCURRENCY" \
    -sprt elo0="$ELO0" elo1="$ELO1" alpha="$ALPHA" beta="$BETA" model=normalized \
    -pgnout file="engines/$NAME.pgn"
