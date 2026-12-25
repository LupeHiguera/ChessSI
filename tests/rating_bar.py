"""Do the error bars of scripts/gauntlet_rating.py fit results whose luck is known by hand?

    python3 tests/rating_bar.py [gauntlet_rating.py]
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL = sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "scripts" / "gauntlet_rating.py"


def run(results):
    """The tool's rating and error bars for {opponent: (wins, draws, losses)}, every opponent rated 3600."""
    with tempfile.TemporaryDirectory() as folder:
        pgn, ratings = Path(folder, "games.pgn"), Path(folder, "ratings.txt")
        ratings.write_text("".join(f"{name} 3600\n" for name in results))
        pgn.write_text("".join(
            f'[Event "x"]\n[White "ChessSI-x"]\n[Black "{name}"]\n[Result "{result}"]\n\n{result}\n\n'
            for name, counts in results.items()
            for result, count in zip(("1-0", "1/2-1/2", "0-1"), counts) for _ in range(count)))
        out = subprocess.run([sys.executable, str(TOOL), str(pgn), str(ratings)],
                             capture_output=True, text=True, check=True).stdout
    bars = re.findall(r"\+/- (\d+)", out)  # of the rating, then of the games alone; one bar stands for both
    return [int(x) for x in re.findall(r"Rating: (\d+)", out) + (bars * 2)[:2]]


# Against an equal, one point more in 100 games is 6.95 rating points, and a game without draws is worth 0.5 points of
# luck. So 100 decisive games give 1.96 * 0.5 * 10 * 6.95 = 68. With 60 draws among them only 40 games hold luck:
# 1.96 * 0.5 * sqrt(40) * 6.95 = 43.
# Seven opponents, 100 games and 60 draws each: the luck is 43 / sqrt(7) = 16. But the scores of 60, 40, 60, 40, 55, 45
# and 50 are performances 70 points above and below 3600, so the ratings of the seven don't agree. Their mean has the
# standard error 6.95 * sqrt(450 / 6 / 7) = 22.7, which 2.45 (Student, 6 degrees of freedom) makes 56.
CASES = (
    ("100 decisive games", {"a": (50, 0, 50)}, [3600, 68, 68]),
    ("60 draws in 100 games", {"a": (20, 60, 20)}, [3600, 43, 43]),
    ("seven opponents that disagree", {name: (20 + extra, 60, 20 - extra) for name, extra in
                                       zip("abcdefg", (10, -10, 10, -10, 5, -5, 0))}, [3600, 56, 16]),
    ("seven opponents that agree", {name: (20, 60, 20) for name in "abcdefg"}, [3600, 16, 16]),
)
failed = 0
for title, results, want in CASES:
    got = run(results)
    failed += got != want
    print(f"{'ok  ' if got == want else 'FAIL'} {title}: rating and bars {got}, by hand {want}")
sys.exit(failed > 0)
