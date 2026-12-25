"""An interrupted gauntlet must go on where it stopped: scripts/gauntlet.sh with a stand-in for fastchess.

    python3 tests/gauntlet_resume.py [folder with the scripts to test, default: scripts]

The stand-in plays no chess. It deals pairs and openings as fastchess 1.8.2 does, writes a PGN with random results
and can stop after a given number of games, with some of the games then running unfinished.
"""

import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

CONCURRENCY = 12


def play(args):
    """fastchess, without the chess. STOP=n: stop after n games. HOLD=file: write it then, and wait for SIGINT."""
    options = []
    for a in args:
        if a.startswith("-"):
            options.append([a])
        else:
            options[-1].append(a)
    get = {o[0]: o[1:] for o in options}
    if "-config" in get:
        c = json.load(open(get["-config"][0].split("=", 1)[1]))
        if len(c["engines"]) > 2 and not os.environ.get("KEEP_RESULTS"):
            c["played"] = 0  # cli.cpp: "Stats will be dropped for more than 2 engines."
    else:
        engines = [dict(v.split("=", 1) for v in o[1:])["name"] for o in options if o[0] == "-engine"]
        c = dict(engines=engines, rounds=int(get["-rounds"][0]), pgn=get["-pgnout"][0].split("=", 1)[1], played=0,
                 seed=int(get["-srand"][0]) if "-srand" in get else random.getrandbits(63))

    # base_scheduler.hpp and opening_book.cpp
    us, *them = c["engines"]
    pair = c["played"] // 2
    book = list(range(34700))
    random.Random(c["seed"]).shuffle(book)
    book = (book[pair:] + book[:pair])[:c["rounds"]]
    games, dealt = [], 0
    for _ in range(pair + 1, c["rounds"] + 1):
        for opponent in them:
            opening = book[dealt % len(book)]
            dealt, pair = dealt + 1, pair + 1
            games += [(pair, us, opponent, opening), (pair, opponent, us, opening)]

    stop = int(os.environ.get("STOP", 0))
    done = games
    if stop:
        done = games[:stop] + [g for g in games[stop:stop + CONCURRENCY] if random.random() < 0.5]
    with open(c["pgn"], "a") as f:
        for pair, white, black, opening in done:
            result = random.choice(["1-0", "1/2-1/2", "1/2-1/2", "0-1"])
            f.write(f'[Event "stand-in"]\n[Round "{pair}"]\n[White "{white}"]\n[Black "{black}"]\n[Result "{result}"]\n'
                    f'[FEN "{opening}"]\n[Termination "normal"]\n\n{result}\n\n')
    c["played"] += len(done)
    json.dump(c, open("config.json", "w"))
    if stop and os.environ.get("HOLD"):
        interrupted = []
        signal.signal(signal.SIGINT, lambda *_: interrupted.append(1))
        Path(os.environ["HOLD"]).write_text("the owner plays\n")
        while not interrupted:
            time.sleep(0.05)
    if stop:
        sys.exit(1)
    while c["played"] < c["rounds"] * 2 * len(them):  # RoundRobin::start waits for all games
        time.sleep(1)


def executable(path, text):
    path.write_text(text, newline="\n")
    path.chmod(0o755)


def stand_in(path):
    executable(path, f'#!/bin/sh\nexec "{sys.executable}" "{Path(__file__).resolve()}" --play "$@"\n')


def tally(pgn):
    """For each opponent: games as White, games as Black, different openings."""
    seen = defaultdict(lambda: [0, 0, set()])
    for game in re.split(r"\n(?=\[Event )", pgn.read_text()):
        tags = dict(re.findall(r'\[(\w+) "([^"]*)"\]', game))
        ours = tags["White"].startswith("ChessSI")
        s = seen[tags["Black"] if ours else tags["White"]]
        s[ours] += 1
        s[2].add(tags["FEN"])
    return seen


def judge(pgn, opponents, rounds, stops):
    """What is wrong with the games of a gauntlet that was interrupted `stops` times: a list, empty if nothing is."""
    seen, faults = tally(pgn), []
    pairs = [min(w, b) for w, b, _ in seen.values()]
    if len(seen) != opponents or min(pairs) < rounds:
        faults.append(f"an opponent has {min(pairs)} pairs of {rounds}")
    # The running games of one stop, dealt over the opponents, and one added round.
    if max(pairs) > rounds + 1 + 3 * stops:
        faults.append(f"an opponent has {max(pairs)} pairs, not {rounds}")
    fewest = min(len(o) / max(w, b) for w, b, o in seen.values())
    if fewest < 0.95:
        faults.append(f"an opponent met {fewest:.0%} as many openings as it has pairs")
    return faults


def check(scripts, opponents, rounds, stops):
    with tempfile.TemporaryDirectory() as tmp:
        tree, pool = Path(tmp) / "tree", Path(tmp) / "pool"
        for d in (tree / "src", tree / "books", pool):
            d.mkdir(parents=True)
        shutil.copytree(scripts, tree / "scripts")
        (tree / "src/main.cpp").write_text("\n")
        (tree / "books/8moves_v3.pgn").write_text("\n")
        (pool / "ratings.txt").write_text("".join(f"rival-{i} {3500 + 20 * i}\n" for i in range(opponents)))
        executable(tree / "engine", "#!/bin/sh\necho 1 nodes 1 nps\n")
        (tree / "Makefile").write_text("chesssi: engine\n\tcp engine chesssi\n")
        stand_in(Path(tmp) / "fastchess")
        git = ["git", "-C", str(tree), "-c", "user.name=test", "-c", "user.email=test@localhost"]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "src"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "test"], check=True)

        env = dict(os.environ, OPPONENTS=str(pool), ROUNDS=str(rounds), FASTCHESS=f"{tmp}/fastchess", CPUS="")
        for stop in [*stops, 0] + [0] * bool(stops):  # a complete gauntlet, started again, must not play
            subprocess.run(["bash", str(tree / "scripts/gauntlet.sh")], env=dict(env, STOP=str(stop)),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=stop == 0)
        out = next((tree / "engines").glob("gauntlet-*"))
        faults = judge(out / "games.pgn", opponents, rounds, len(stops))
        games = (out / "games.pgn").read_text().count("[Result ")
        if "Rating:" not in (out / "rating.txt").read_text():
            faults.append("no rating")
    print(f"{opponents} opponents, {rounds} rounds, stopped after {stops or 'no'} games: {games} games,",
          "; ".join(faults) or "ok", flush=True)
    return not faults


def main():
    scripts = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent.parent / "scripts")
    random.seed(1)
    cases = [(7, 90, []), (7, 90, [1]), (7, 90, [89]), (7, 90, [700]), (7, 90, [1255]), (7, 90, [300, 400]),
             (8, 200, []), (1, 90, [60])]
    failed = sum(not check(scripts, *case) for case in cases)
    print(f"gauntlet resume: {len(cases) - failed} passed, {failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    play(sys.argv[2:]) if sys.argv[1:2] == ["--play"] else main()
