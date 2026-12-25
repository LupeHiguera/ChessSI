# Sourced by run-idea.sh and idea-queue.sh.
#
# problems <log>...: how many games of these fastchess logs ended by a fault of an engine or of the PC. Prints
# "problems: N of G games", and PROBLEMS after it from 2 games and more than 0.1% on. Only the reason in braces of
# the "Finished game" lines counts: one crash writes several other lines, and the match summary has "Crashed: 0".
problems() {
    cat -- "$@" | awk '
        /^Finished game/ {
            ++games
            if (match($0, /[{][^{}]*[}][ \r]*$/) &&
                substr($0, RSTART) ~ /loses on time|disconnects|connection stalls|illegal move/) ++bad
        }
        END { printf "problems: %d of %d games%s\n", bad, games, (bad >= 2 && bad * 1000 > games ? " PROBLEMS" : "") }'
}
