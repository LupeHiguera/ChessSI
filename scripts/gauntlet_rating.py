"""Fit one rating for ChessSI from a gauntlet PGN and the opponents' CCRL ratings.

    python3 scripts/gauntlet_rating.py games.pgn ratings.txt

ratings.txt has one "<engine name> <rating>" per line. Time forfeits are left out: they measure an
engine's clock handling under WSL, not its play. The rating's error bar holds the luck of the games
and the opponents' disagreement about the rating (errors in their own ratings, styles that suit us).
It does not cover what they share: the time-control difference from CCRL or drift of the whole pool.
"""

import math
import re
import sys
from collections import defaultdict

# 95% point of Student's t for 1, 2, ... degrees of freedom: a few opponents tell little about their own spread.
T95 = (12.71, 4.30, 3.18, 2.78, 2.57, 2.45, 2.36, 2.31, 2.26, 2.23)


def main():
    pgn, ratings_file = sys.argv[1], sys.argv[2]
    ratings = {}
    for line in open(ratings_file):
        if line.split():
            name, rating = line.split()
            ratings[name] = float(rating)

    tally = defaultdict(lambda: [0, 0, 0])  # wins, draws, losses for ChessSI
    forfeits = 0
    for game in re.split(r"\n(?=\[Event )", open(pgn).read()):
        tags = dict(re.findall(r'\[(\w+) "([^"]*)"\]', game))
        if "Result" not in tags or tags["Result"] == "*":
            continue
        if tags.get("Termination") == "time forfeit":
            forfeits += 1
            continue
        white_is_us = tags["White"].startswith("ChessSI")
        opponent = tags["Black"] if white_is_us else tags["White"]
        if tags["Result"] == "1/2-1/2":
            tally[opponent][1] += 1
        elif (tags["Result"] == "1-0") == white_is_us:
            tally[opponent][0] += 1
        else:
            tally[opponent][2] += 1

    def log_likelihood(r):
        total = 0.0
        for opponent, (w, d, l) in tally.items():
            e = 1 / (1 + 10 ** ((ratings[opponent] - r) / 400))
            total += (w + d / 2) * math.log(e) + (l + d / 2) * math.log(1 - e)
        return total

    best = max((x / 2 for x in range(0, 9000)), key=log_likelihood)
    # Points minus expected points, squared: summed game by game (a draw against an equal has no luck in it), and
    # opponent by opponent, where errors in the opponents' ratings show too.
    slope = by_game = by_opponent = 0.0
    for opponent, (w, d, l) in tally.items():
        e = 1 / (1 + 10 ** ((ratings[opponent] - best) / 400))
        slope += (w + d + l) * e * (1 - e) * math.log(10) / 400  # points for one more rating point
        by_game += w * (1 - e) ** 2 + d * (0.5 - e) ** 2 + l * e ** 2
        by_opponent += (w + d / 2 - (w + d + l) * e) ** 2
    luck = 1.96 * math.sqrt(by_game) / slope
    margin = luck
    n = len(tally)
    if n > 1:
        margin = max(luck, T95[min(n - 1, len(T95)) - 1] * math.sqrt(by_opponent * n / (n - 1)) / slope)

    print(f"{'Opponent':12} {'CCRL':>5} {'W':>4} {'D':>4} {'L':>4} {'Score':>6} {'Perf':>5}")
    for opponent in sorted(tally, key=lambda o: ratings[o]):
        w, d, l = tally[opponent]
        score = (w + d / 2) / (w + d + l)
        perf = ratings[opponent] - 400 * math.log10(1 / score - 1) if 0 < score < 1 else float("nan")
        print(f"{opponent:12} {ratings[opponent]:5.0f} {w:4} {d:4} {l:4} {score:6.3f} {perf:5.0f}")
    print(f"Rating: {best:.0f} +/- {margin:.0f} (95%), {forfeits} time forfeits excluded")
    print(f"Luck of the games alone: +/- {luck:.0f}. A step between two runs against the same opponents has this from both "
          "runs (root of the sum of squares), and more if the opponents disagree about the step.")


if __name__ == "__main__":
    main()
