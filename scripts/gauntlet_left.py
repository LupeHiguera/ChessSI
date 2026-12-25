"""Print how many rounds a gauntlet still needs, so that ChessSI has met every opponent in that many game pairs.

    python3 scripts/gauntlet_left.py games.pgn ratings.txt rounds

fastchess cannot resume a gauntlet: with more than two engines, `-config file=config.json` drops the saved
results and plays every game again, on the same openings. So the missing rounds are played as a new gauntlet
into the same PGN, which is made if it does not exist. A round holds a pair for every opponent, so those that
were ahead when the first one stopped get a few pairs more.

fastchess deals its openings, one per round, to the pairs in turn. If the numbers of rounds and opponents share
a factor, every opponent meets only a part of the openings, each several times; then rounds are added.
"""

import math
import os
import re
import sys
from collections import Counter


def main():
    pgn, ratings_file, rounds = sys.argv[1], sys.argv[2], int(sys.argv[3])
    opponents = [line.split()[0] for line in open(ratings_file) if line.split()]

    white, black = Counter(), Counter()
    games = open(pgn).read() if os.path.exists(pgn) else ""
    for game in re.split(r"\n(?=\[Event )", games):
        tags = dict(re.findall(r'\[(\w+) "([^"]*)"\]', game))
        if tags.get("Result", "*") != "*":
            white[tags["White"]] += 1
            black[tags["Black"]] += 1

    left = max(0, *(rounds - min(white[o], black[o]) for o in opponents))
    while left and math.gcd(left, len(opponents)) > 1:
        left += 1
    print(left)


if __name__ == "__main__":
    main()
