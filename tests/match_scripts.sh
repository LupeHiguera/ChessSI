#!/usr/bin/env bash
# match_scripts.sh [scripts-folder] [older-scripts-folder]: can nnue-sprt.sh, sprt.sh, prescreen.sh, run-idea.sh and
# idea-queue.sh be made to report a wrong verdict? Runs them in throwaway repositories with a fake make, fastchess,
# taskset and engine, so nothing is compiled and no game is played (about four minutes a folder under Git Bash). Exits 1 if a case is
# wrong with the first folder (default: scripts/ of this repository); the second is only shown beside it.
set -uo pipefail
cd "$(dirname "$0")/.."
new_scripts=$(realpath -e "${1:-scripts}") || exit 1
old_scripts=; [ -z "${2:-}" ] || old_scripts=$(realpath -e "$2") || exit 1
tmp=$(mktemp -d "$PWD/match-scripts.XXXXXX"); trap 'rm -rf "$tmp"' EXIT
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@localhost \
       GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@localhost
unset CPUS SPRT_PINNED TC HASH ELO0 ELO1 ALPHA BETA ROUNDS CONCURRENCY BOOK FASTCHESS NAME REF FULL SPRT_ROUNDS

# --- The fake programs ---
mkdir "$tmp/bin"
cat > "$tmp/bin/taskset" <<'X'
#!/usr/bin/env bash
shift 2; exec "$@"
X
# The Makefile's rule: build only if the target is missing or a source is newer than it.
cat > "$tmp/bin/make" <<'X'
#!/usr/bin/env bash
dir=. exe=chesssi goal=all
while [ $# -gt 0 ]; do
    case $1 in -s) ;; -C) dir=$2; shift ;; EXE=*) exe=${1#EXE=} ;; *) goal=$1 ;; esac
    shift
done
cd "$dir" || exit 2
build=0; [ -e "$exe" ] || build=1
for f in src/*; do [ "$f" -nt "$exe" ] && build=1; done
if [ $build = 1 ]; then { echo '#!/usr/bin/env bash'; cat src/engine; } > "$exe"; chmod +x "$exe"; fi
[ "$goal" != test ] || echo "10 passed, 0 failed"
X
# src/engine is a list of settings (the version, the bench) followed by this body, which reads and answers like
# src/uci.cpp: a path ends at its first space, and a network that cannot be loaded leaves the old one in place.
cat > "$tmp/engine-body" <<'X'
if [ "${1:-}" = bench ]; then echo "position 1"; echo "$BENCH"; exit "$BENCH_EXIT"; fi
net=embedded
while read -r w1 w2 w3 w4 value _; do
    case "$w1 $w3" in
        "setoption EvalFile")
            type=; [ -f "$value" ] && read -r type label < "$value"
            if [ "$type" = CSNR ]; then net=$label; echo "info string loaded network $value"
            else echo "info string could not load network $value"; fi ;;
        "which "*) echo "$VERSION/$net" ;;
        "quit "*) exit 0 ;;
    esac
done
X
# Asks each engine what it is and what network it holds, notes that in $CASE/played, and prints the log $CASE/pre or
# $CASE/sprt; with a file <log>.exit it stops with that code instead of "Finished match".
cat > "$tmp/bin/fastchess" <<'X'
#!/usr/bin/env bash
cmd= name= net= nets= line= log=sprt
ask() {
    [ -z "$cmd" ] || line+=" $name=$({ [ -z "$net" ] || echo "setoption name EvalFile value $net"; echo which; echo quit; } | "$cmd" | tail -1)"
    cmd= name= net=
}
for a in "$@"; do
    case $a in
        -engine|-each) ask ;; cmd=*) cmd=${a#*=} ;; name=*) name=${a#*=} ;; option.EvalFile=*) net=${a#*=}; nets+=" $net" ;;
        tc=2+0.02) log=pre ;;
    esac
done
echo "$log:$line" >> "$CASE/played"
echo "$nets" >> "$CASE/nets"
cat "$CASE/$log"
[ ! -e "$CASE/$log.exit" ] || exit "$(cat "$CASE/$log.exit")"
echo "Finished match"
X
# Git for Windows' grep drops the carriage returns that the queue's Linux grep keeps; -U makes it keep them too.
printf '#!/usr/bin/env bash\nexec %s -U "$@"\n' "$(command -v grep)" > "$tmp/bin/grep"
chmod +x "$tmp"/bin/*
export PATH="$tmp/bin:$PATH"

# match_log <H0|H1|none> <elo> <error> <games> [reason...]: a fastchess log, one game ending with each reason given.
match_log() {
    local verdict=$1 elo=$2 err=$3 games=$4 i; shift 4
    echo "Started game 1 of $games (new vs base)"
    for ((i = 1; i <= games - $#; ++i)); do echo "Finished game $i (new vs base): 1-0 {White wins by adjudication}"; done
    for reason in "$@"; do echo "Finished game $((i++)) (base vs new): 0-1 {$reason}"; done
    echo "Elo: $elo +/- $err, nElo: $elo +/- $err"
    echo "Games: $games, Wins: 1, Losses: 1, Draws: 1, Points: 1.0 (50.00 %)"
    echo "LLR: 1.00 (50.0%) (-2.94, 2.94) [0.00, 10.00]"
    [ "$verdict" = none ] || echo "SPRT ([0.00, 10.00]) completed - $verdict was accepted"
    [ $# -eq 0 ] || printf '\nPlayer: new\n  Timeouts: 0\n  Crashed: 0\nPlayer: base\n  Timeouts: 0\n  Crashed: 0\n\n'
}
late="White loses on time (12ms overrun)"

# --- The repository: v1 (2020), v2 = origin/main (2021), branches idea (another bench) and broken (bench exits 1) ---
template() { # <scripts folder> <where>
    mkdir -p "$2/repo/src"; cp -r "$1" "$2/repo/scripts"
    (
        cd "$2/repo" && git init -q -b main . && git config core.autocrlf false
        version() { { echo "VERSION=$1 BENCH='$2 nodes 1 nps' BENCH_EXIT=$3"; cat "$tmp/engine-body"; } > src/engine; }
        commit() { git add src scripts; GIT_COMMITTER_DATE="$1-01-01T00:00:00Z" GIT_AUTHOR_DATE="$1-01-01T00:00:00Z" git commit -qm "$2"; git tag "$2"; }
        version v1 1000 0; commit 2020 v1
        version v2 2000 0; commit 2021 v2
        git switch -qc idea; version idea 3000 0; commit 2022 v3
        git switch -qc broken main; version broken 3000 1; commit 2022 v4
        git switch -qc wordless main; version wordless Segmentation 0; commit 2022 v5
        git switch -q main
        git clone -q --bare . ../origin.git && git remote add origin ../origin.git && git fetch -q origin
        mkdir books nets "nets/a folder"; : > books/UHO_Lichess_4852_v1.epd
        echo "CSNR a" > nets/a.nnue; cp nets/a.nnue nets/a-again.nnue; echo "CSNR b" > nets/b.nnue
        echo "CSNV s" > nets/signed.nnue; echo "CSNR m" > "nets/a folder/m.nnue"
    ) || exit 1
}

# --- What a case leaves behind, in one line ---
run() { timeout 60 "$@" < /dev/null > "$CASE/out" 2>&1; echo "exit $?"; }
played() { if [ -e "$CASE/played" ]; then sed "s/^$1: //;t;d" "$CASE/played" | paste -sd'|'; else echo "no match"; fi; }
# "problems" lines of a run: each count, and PROBLEMS where it says so.
counts() { grep -oE 'problems: [0-9]+( of [0-9]+ games)?( PROBLEMS)?' <<< "$1" | sed 's/problems: //' | paste -sd';' | sed 's/^$/no count/'; }
summary() { tail -"${1:-1}" engines/queue.log | head -1; }
# The verdict in the last line of queue.log: its words, and the Elo.
verdict() { summary | grep -oE 'done|UNDECIDED|GATED|REFUSED|EQUAL BENCHES|skipped|INFRA|BENCH FAILED|H[01] was|(^| )Elo: [-0-9.]+' | paste -sd' ' | sed 's/ was//;s/  */ /g'; }
word() { awk -v w="$1" '{ for (i = 1; i <= NF; ++i) if ($i ~ "^" w "$") { print $i; exit } }'; }
queue() { printf '%b' "$1" > queue.txt; run scripts/idea-queue.sh queue.txt; }
nnue() { run env NAME=t REF="$1" CPUS=0 scripts/nnue-sprt.sh "$2" "$3"; }

rows=() wrong=0
# check <kind> <title> <expected> <function>: the function runs in a fresh copy of the repository and prints the result.
# (A new folder each time: what a time limit left running may still hold the last one.)
check() {
    local kind=$1 title=$2 want=$3 fn=$4 side got res=()
    for side in old new; do
        [ -d "$tmp/$side" ] || { res+=("-"); continue; }
        export CASE=$tmp/case${#rows[@]}$side; cp -r "$tmp/$side" "$CASE"
        match_log H1 9.00 5.00 600 > "$CASE/pre"; match_log H1 6.00 4.00 1000 > "$CASE/sprt"
        got=$(cd "$CASE/repo" && $fn)
        if [ "$got" = "$want" ]; then res+=("right"); else
            [ ${#got} -le 120 ] || got="${got:0:120}..."
            res+=("WRONG: $got"); [ $side = old ] || wrong=$((wrong + 1)); fi
    done
    want=${want//$'\n'/; } res=("${res[@]//$'\n'/; }")
    rows+=("$kind | $title | $want | ${res[0]} | ${res[1]}")
    echo "${rows[-1]}"
}

[ -z "$old_scripts" ] || template "$old_scripts" "$tmp/old"
template "$new_scripts" "$tmp/new"
echo "kind | case | expected | older scripts | scripts tested"
echo "--- | --- | --- | --- | ---"

# --- nnue-sprt.sh ---
c() { nnue v2 nets/a.nnue nets/b.nnue; played sprt; };                 check normal "two good networks" $'exit 0\na=v2/a b=v2/b' c
c() { nnue v2 nets/typo.nnue nets/b.nnue; played sprt; };              check fault "missing network file" $'exit 1\nno match' c
c() { nnue v2 nets/signed.nnue nets/b.nnue; played sprt; };            check fault "network the binary refuses" $'exit 1\nno match' c
c() { nnue v2 nets/a.nnue nets/a-again.nnue; played sprt; };           check fault "two equal network files" $'exit 1\nno match' c
c() { nnue v2 "nets/a folder/m.nnue" nets/b.nnue; played sprt; };      check fault "network file in a folder with a space" $'exit 0\nm=v2/m b=v2/b' c
c() { mv ../repo "../my repo"; cd "../my repo" || exit; nnue v2 nets/a.nnue nets/b.nnue; played sprt; }
check fault "repository in a folder with a space" $'exit 1\nno match' c
c() { nnue v2 nets/a.nnue nets/b.nnue > /dev/null; rm "$CASE/played"; nnue v1 nets/a.nnue nets/b.nnue; played sprt; }
check fault "nnue-sprt: older ref after a newer one" $'exit 0\na=v1/a b=v1/b' c
# fastchess loads the networks again before each game: what the first test's paths hold once a second one has started.
c() {
    echo "CSNR c" > nets/c.nnue; echo "CSNR d" > nets/d.nnue
    nnue v2 nets/a.nnue nets/b.nnue; nnue v2 nets/c.nnue nets/d.nnue
    head -1 "$CASE/nets" | xargs cat
}
check normal "a second test with the same NAME leaves the first one's networks alone" $'exit 0\nexit 0\nCSNR a\nCSNR b' c
c() { nnue v2 nets/a.nnue nets/b.nnue > /dev/null; nnue v2 engines/net-*.nnue; played sprt | tr '|' '\n' | wc -l | tr -d ' '; cat engines/net-*.nnue | sort; ls engines | grep -c tmp; }
check new "networks given as their own copies" $'exit 0\n2\nCSNR a\nCSNR b\n0' c
c() { sed -i '2,$d; s/$/; exit 1/' src/engine; git commit -qam dead; git tag dead; nnue dead nets/a.nnue nets/b.nnue; grep -c REFUSED "$CASE/out"; played sprt; }
check fault "binary that does not run: no match, not called REFUSED" $'exit 1\n0\nno match' c

# --- sprt.sh and prescreen.sh ---
c() { git switch -q idea; run scripts/sprt.sh v2; played sprt; };      check normal "sprt.sh against main" $'exit 0\nnew=idea/embedded base=v2/embedded' c
c() { git switch -q idea; run scripts/prescreen.sh v2; played pre; };  check normal "prescreen.sh against main" $'exit 0\nnew=idea/embedded base=v2/embedded' c
c() { git switch -q idea; run scripts/sprt.sh v2 > /dev/null; rm "$CASE/played"; run scripts/sprt.sh v1; played sprt; }
check fault "sprt.sh: older ref after a newer one" $'exit 0\nnew=idea/embedded base=v1/embedded' c
c() { git switch -q idea; run scripts/sprt.sh broken; played sprt; };  check fault "bench of the base exits 1" $'exit 1\nno match' c
c() { git switch -q idea; run scripts/sprt.sh wordless; played sprt; }; check fault "bench of the base prints no number" $'exit 1\nno match' c
c() { run scripts/sprt.sh v2; played sprt; };                          check normal "equal benches: the match is played" $'exit 0\nnew=v2/embedded base=v2/embedded' c
c() { run scripts/sprt.sh v2 > /dev/null; grep -o '^NOTE: equal benches' "$CASE/out"; }; check fault "equal benches: a note says so" "NOTE: equal benches" c

# --- run-idea.sh: exit codes, and the count of problems ---
idea() { git switch -q "$1"; run scripts/run-idea.sh x v2; }
c() { idea idea; };                                                    check normal "run-idea: finished is exit 0" "exit 0" c
c() { match_log H0 -9.00 5.00 600 > "$CASE/pre"; idea idea; played sprt; grep -o GATED "$CASE/out"; }
check normal "run-idea: gated is exit 0, no SPRT" $'exit 0\n\nGATED' c
c() { idea broken; };                                                  check normal "run-idea: failed bench is exit 1" "exit 1" c
c() { echo 1 > "$CASE/pre.exit"; idea idea; };                         check normal "run-idea: stopped pre-screen is exit 2" "exit 2" c
c() { echo 1 > "$CASE/sprt.exit"; idea idea; };                        check normal "run-idea: stopped SPRT is exit 2" "exit 2" c
c() { match_log H0 -9.00 5.00 600 "$late" "$late" "$late" "$late" "$late" > "$CASE/pre"; idea idea; counts "$(cat "$CASE/out")"; }
check fault "run-idea: 5 time losses in a gated pre-screen" $'exit 0\n5 of 600 games PROBLEMS' c
c() { match_log H1 6.00 4.00 1000 "White's connection stalls" "Black's connection stalls" "White disconnects" "Black makes an illegal move" > "$CASE/sprt"; idea idea; counts "$(cat "$CASE/out")"; }
check fault "run-idea: 2 stalls, 1 disconnect, 1 illegal move" $'exit 0\n0 of 600 games;4 of 1000 games PROBLEMS' c
c() { { match_log H1 6.00 4.00 1000; printf 'Player: new\n  Crashed: 0\nPlayer: base\n  Crashed: 0\n'; } > "$CASE/sprt"; idea idea; counts "$(cat "$CASE/out")"; }
check fault "run-idea: only 'Crashed: 0' lines" $'exit 0\n0 of 600 games;0 of 1000 games' c
c() { match_log H1 6.00 4.00 3000 "$late" "$late" > "$CASE/sprt"; idea idea; counts "$(cat "$CASE/out")"; }
check fault "run-idea: 2 in 3,000 games is counted, not flagged" $'exit 0\n0 of 600 games;2 of 3000 games' c

# --- idea-queue.sh ---
# Older scripts and Windows line ends: under Git Bash $( ) drops the carriage return, so the old queue never finds the
# line in its done list and repeats it until the time limit. By its source, on Linux the name keeps the carriage return
# instead, so the file is missing and the built-in network plays, as in the case "missing network file" above.
c() { queue 'idea\n'; verdict; played sprt; };                         check normal "queue: SPRT ends with H1" $'exit 0\ndone Elo: 6.00 H1\nnew=idea/embedded base=v2/embedded' c
c() { match_log H0 -1.00 4.00 1000 > "$CASE/sprt"; queue 'idea\n'; verdict; }; check normal "queue: SPRT ends with H0" $'exit 0\ndone Elo: -1.00 H0' c
c() { match_log none 2.00 4.00 1000 > "$CASE/sprt"; queue 'idea\n'; verdict; }
check fault "queue: pre-screen H1, then an undecided SPRT" $'exit 0\nUNDECIDED Elo: 2.00' c
c() { match_log H0 -9.00 5.00 600 "$late" "$late" "$late" "$late" "$late" > "$CASE/pre"; queue 'idea\n'; summary | word GATED:; counts "$(summary)"; }
check fault "queue: gated idea with 5 time losses" $'exit 0\nGATED:\n5 of 600 games PROBLEMS' c
c() { queue 'broken\n'; verdict; cat engines/queue-done.txt; };        check normal "queue: failed bench is a verdict" $'exit 0\nBENCH FAILED\nbroken' c
c() { echo 1 > "$CASE/sprt.exit"; queue 'idea\n'; summary | word INFRA; cat engines/queue-done.txt; }
check normal "queue: stopped SPRT stays pending" $'exit 2\nINFRA' c
c() { queue 'nnue n nets/a.nnue nets/b.nnue\n'; verdict; played sprt; }; check normal "queue: nnue line with H1" $'exit 0\ndone Elo: 6.00 H1\na=v2/a b=v2/b' c
c() { match_log none 2.00 4.00 1000 "$late" "White disconnects" > "$CASE/sprt"; queue 'nnue n nets/a.nnue nets/b.nnue\n'; verdict; counts "$(summary)"; }
check fault "queue: undecided nnue line with 2 problems" $'exit 0\nUNDECIDED Elo: 2.00\n2 of 1000 games PROBLEMS' c
c() { queue 'nnue n nets/a.nnue nets/b.nnue\r\n'; played sprt; };      check fault "queue: nnue line with a Windows line end" $'exit 0\na=v2/a b=v2/b' c
refused() { queue "nnue n $1 nets/b.nnue\\nidea\\n"; grep -c 'REFUSED: .*, skipped$' engines/queue.log; played sprt; }
c() { refused nets/typo.nnue; };                                       check fault "queue: missing network is skipped, the next line runs" $'exit 0\n1\nnew=idea/embedded base=v2/embedded' c
c() { refused nets/signed.nnue; };                                     check fault "queue: unreadable network is skipped, the next line runs" $'exit 0\n1\nnew=idea/embedded base=v2/embedded' c
c() { refused nets/b.nnue; };                                          check fault "queue: equal networks are skipped, the next line runs" $'exit 0\n1\nnew=idea/embedded base=v2/embedded' c
c() { printf 'no result\n\n' > "$CASE/sprt"; echo 1 > "$CASE/sprt.exit"; queue 'nnue n nets/a.nnue nets/b.nnue\nidea\n'; summary | grep -o 'INFRA.*pending'; cat engines/queue-done.txt; }
check fault "queue: stopped nnue match stops it, with the reason" $'exit 2\nINFRA FAILURE (exit 1): no result, left pending' c
c() { git branch same main; git push -q origin same; queue 'same\n'; verdict; }
check fault "queue: branch that plays like its base" $'exit 0\ndone Elo: 6.00 H1 EQUAL BENCHES' c
c() { queue 'nnue n nets/a.nnue nets/b.nnue v1\n'; played sprt; };     check fault "queue: nnue line with a ref" $'exit 0\na=v1/a b=v1/b' c
stale() { git branch -f idea v1; } # the local branch, behind origin/idea
c() { stale; queue 'nnue n nets/a.nnue nets/b.nnue idea\n'; played sprt; }; check fault "queue: ref with a stale local branch" $'exit 0\na=idea/a b=idea/b' c
c() { queue 'nnue n nets/a.nnue nets/b.nnue origin/idea\n'; played sprt; }; check fault "queue: ref with origin/" $'exit 0\na=idea/a b=idea/b' c
c() { git switch -q idea; queue 'nnue n nets/a.nnue nets/b.nnue HEAD\n'; played sprt; }; check fault "queue: HEAD is this folder's" $'exit 0\na=idea/a b=idea/b' c
c() { git switch -qc work; git branch -f main v1; queue 'idea main\n'; played sprt; }
check fault "queue: base-ref with a stale local branch" $'exit 0\nnew=idea/embedded base=v2/embedded' c
c() { queue 'nnue n nets/a.nnue nets/b.nnue # remark\nidea # remark\n'; played sprt; }
check fault "queue: remarks after a line" $'exit 0\na=v2/a b=v2/b|new=idea/embedded base=v2/embedded' c
c() { queue 'nnue n nets/a.nnue nets/b.nnue nowhere\nidea\n'; played sprt; }
check fault "queue: unknown ref is skipped, the next line runs" $'exit 0\nnew=idea/embedded base=v2/embedded' c
c() { mkdir -p engines; echo idea > engines/queue-done.txt; queue 'idea\n'; played sprt; }; check normal "queue: line in the done list" $'exit 0\nno match' c
c() { mkdir -p engines; echo idea > engines/queue-done.txt; queue '# list\r\n\r\nidea\r\n'; played sprt; }
check fault "queue: the same line with a Windows line end" $'exit 0\nno match' c
c() { mkdir -p engines; printf 'idea\r\n' > engines/queue-done.txt; queue 'idea\n'; played sprt; }
check fault "queue: Windows line end in the done list only" $'exit 0\nno match' c

echo "$wrong of ${#rows[@]} cases wrong"
[ "$wrong" -eq 0 ]
