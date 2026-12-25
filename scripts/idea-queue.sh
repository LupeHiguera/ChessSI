#!/usr/bin/env bash
# Run a queue of tests one after another, each candidate branch in its own worktree, so a worker can
# work through them unattended.
#
#   scripts/idea-queue.sh <queue-file>
#
# The queue file has one test per line; blank lines and lines starting with # are skipped:
#
#   <branch> [base-ref]                  scripts/run-idea.sh on the branch, rebased onto base-ref
#                                        (default origin/main; for a stacked candidate, name the
#                                        branch below it, e.g. origin/claude/tt-replacement)
#   nnue <name> <new.nnue> <base.nnue> [ref]
#                                        scripts/nnue-sprt.sh, with the binary built from ref (default
#                                        origin/main; name a branch when main can't read the network)
#
# A base-ref or ref that names a branch on origin means that branch, with or without "origin/": the local branch of
# the same name isn't moved by the fetch. Fields are separated by spaces, so no path may hold one. A # after a space
# starts a remark. Windows line ends are accepted.
#
# The file is read again before each test, so lines can be added, removed or reordered while the
# queue runs. Each finished or skipped line is appended to engines/queue-done.txt and not run again;
# to repeat a test, delete its line there. A test interrupted by stopping the script isn't listed, so
# it starts again from the beginning when the script is restarted. Before each test the script fetches origin and fixes the base to one
# commit, so a merge to main mid-test can't change what the pre-screen and the SPRT compare against.
# The branch is rebased onto that commit, so it is tested against the latest accepted engine, as
# AGENTS.md asks; a branch that doesn't rebase cleanly is skipped and logged. Each branch is tested in
# ../queue-<name>, which is removed afterwards. Its logs and games are copied to
# engines/<name>-pre.log, engines/<name>-sprt.log and engines/<name>.pgn, and one summary line per
# test goes to engines/queue.log: "done" with the SPRT's Elo and accepted hypothesis, "UNDECIDED" with
# its Elo if it stopped at its cap, or why there was no SPRT (for example GATED, or REFUSED for networks that are missing,
# equal or unreadable for the binary); "EQUAL BENCHES" if the branch searches exactly like its base; then for each match
# "problems: N of G games", with PROBLEMS after it if they are too many (problems.sh): read that test's
# log before believing the verdict. Create engines/queue.stop to stop after the current test. CPUS,
# CONCURRENCY, FULL and the other run-idea.sh and sprt.sh settings pass through.
set -uo pipefail
cd "$(dirname "$0")/.."
. scripts/problems.sh
queue=${1:?usage: scripts/idea-queue.sh <queue-file>}
[ -f "$queue" ] || { echo "no queue file: $queue" >&2; exit 1; }
mkdir -p engines
repo=$PWD
done_list=engines/queue-done.txt
touch "$done_list"
rm -f engines/queue.stop

log() { echo "$(date '+%Y-%m-%d %H:%M') $1: $2" | tee -a engines/queue.log; }
finish() { echo "$line" >> "$done_list"; }

# The verdict in the fastchess output on stdin, which must hold one match only.
sprt_result() {
    awk '/Elo:/ { elo = $0 } /H0 was|H1 was/ { verdict = $0 }
         END { print (verdict == "" ? "UNDECIDED" : "done"), elo, verdict }' | tr -s ' '
}

# The commit that a base-ref or ref of the queue file stands for.
commit_of() {
    [[ $1 != HEAD* ]] && git rev-parse --verify -q "refs/remotes/origin/$1^{commit}" && return
    git rev-parse --verify -q "$1^{commit}"
}

# The first line of the queue file that isn't in the done list, or nothing.
next_test() {
    tr -d '\r' < "$queue" | grep -vE '^[[:space:]]*(#|$)' | while IFS= read -r line; do
        grep -qxF -- "$line" <(tr -d '\r' < "$done_list") || { echo "$line"; break; }
    done
}

while [ ! -e engines/queue.stop ] && line=$(next_test) && [ -n "$line" ]; do
    if ! git fetch -q origin < /dev/null; then
        log "$line" "fetch failed, retrying in 5 minutes"; sleep 300; continue
    fi
    read -r first second third fourth fifth _ <<< "${line%%[[:space:]]#*}"

    if [ "$first" = nnue ]; then
        name=$second
        ref=$(commit_of "${fifth:-origin/main}") || { log "$name" "no such ref: ${fifth:-origin/main}, skipped"; finish; continue; }
        log "$name" "started: $third vs $fourth, binary from ${ref:0:7}"
        NAME=$name REF=$ref scripts/nnue-sprt.sh "$third" "$fourth" < /dev/null > "engines/$name.log" 2>&1
        rc=$?
        if [ "$rc" -eq 1 ] && refused=$(grep -m1 '^REFUSED:' "engines/$name.log"); then
            log "$name" "$refused, skipped"; finish; continue
        fi
        if [ "$rc" -ne 0 ] || ! grep -q "Finished match" "engines/$name.log"; then
            log "$name" "INFRA FAILURE (exit $rc): $(grep '[^[:space:]]' "engines/$name.log" | tail -1), left pending; queue stopped"; stopped=1; break
        fi
        log "$name" "$(sprt_result < "engines/$name.log") $(problems "engines/$name.log")"
        finish; continue
    fi

    branch=$first base=${second:-origin/main}
    name=${branch//\//-}
    dir=$repo/../queue-$name
    base_sha=$(commit_of "$base") || { log "$branch vs $base" "no such base, skipped"; finish; continue; }
    git worktree remove --force "$dir" 2>/dev/null
    git worktree add -q --detach "$dir" "origin/$branch" < /dev/null || { log "$branch vs $base" "checkout failed, skipped"; finish; continue; }
    if ! git -C "$dir" -c user.name=idea-queue -c user.email=idea-queue@localhost rebase -q "$base_sha" < /dev/null > /dev/null 2>&1; then
        git -C "$dir" rebase --abort 2>/dev/null
        git worktree remove --force "$dir"
        log "$branch vs $base" "doesn't rebase cleanly onto ${base_sha:0:7}, skipped"; finish; continue
    fi
    [ -d books ] && ln -s "$repo/books" "$dir/books" # the opening book is shared and read-only

    log "$branch vs $base" "started: $(git -C "$dir" log -1 --format='%h %s') on ${base_sha:0:7}"
    rm -f "engines/$name-pre.log" "engines/$name-sprt.log" # an earlier run's, if this one ends before its matches
    (cd "$dir" && scripts/run-idea.sh "$name" "$base_sha") < /dev/null > "engines/queue-$name.log" 2>&1
    rc=$?
    for f in "$name-pre.log" "$name-sprt.log"; do
        [ -f "$dir/engines/$f" ] && cp "$dir/engines/$f" engines/
    done
    [ -f "$dir/engines/sprt.pgn" ] && cp "$dir/engines/sprt.pgn" "engines/$name.pgn"
    verdict=$(grep -E 'BUILD FAILED|TEST FAILED|BENCH FAILED|GATED|DID NOT RUN' "engines/queue-$name.log" | head -1)
    # Only what follows "sprt:" is the SPRT's; the pre-screen's own H0 or H1 stands above it.
    if [ -z "$verdict" ] && [ "$rc" -eq 0 ]; then
        verdict=$(sed -n '/^sprt:$/,$p' "engines/queue-$name.log" | sprt_result)
    fi
    verdict=${verdict:-$(tail -1 "engines/queue-$name.log")}
    if grep -q '^NOTE: equal benches' "engines/queue-$name.log"; then verdict+=" EQUAL BENCHES"; fi
    for f in pre sprt; do
        [ -f "engines/$name-$f.log" ] && verdict+=" $f $(problems "engines/$name-$f.log")"
    done
    git worktree remove --force "$dir"
    # Exit 2 (pre-screen or SPRT didn't complete; a failed build, test or bench is exit 1, a verdict) is an infrastructure failure: leave the
    # line pending so no partial or pre-screen result is recorded as a verdict, and stop the queue.
    if [ "$rc" -ne 0 ] && [ "$rc" -ne 1 ]; then
        log "$branch vs $base" "INFRA FAILURE (exit $rc): $verdict, left pending; queue stopped"
        stopped=1; break
    fi
    log "$branch vs $base" "$verdict"
    finish
done
if [ -e engines/queue.stop ]; then log queue "stopped by engines/queue.stop"; fi
[ "${stopped:-0}" = 1 ] && exit 2
exit 0
