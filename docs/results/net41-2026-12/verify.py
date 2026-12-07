"""Recount the two paired fastchess matches. Run with Python 3.8 or later."""

import collections
import gzip
import hashlib
import json
import math
import re
from pathlib import Path


DIRECTORY = Path(__file__).resolve().parent
WHITE_POINTS = {"1-0": 2, "1/2-1/2": 1, "0-1": 0}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_archive(filename, expected_hashes):
    data = (DIRECTORY / filename).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    require(digest == expected_hashes[filename], f"SHA-256 mismatch for {filename}")
    return gzip.decompress(data).decode("ascii")


def read_referee(text):
    records, terminal = text.rstrip().split("\n\n")
    results = {}
    for line in records.splitlines():
        match = re.fullmatch(r"Finished game (\d+) \((.+?) vs (.+?)\): (1-0|0-1|1/2-1/2) \{[^{}]+\}", line)
        require(match is not None, f"Malformed referee record: {line}")
        game_id, white, black, result = match.groups()
        require(int(game_id) not in results, f"Duplicate referee game {game_id}")
        results[int(game_id)] = (white, black, result)
    return results, terminal


def read_rounds(pgn, candidate, baseline, referee):
    rounds = collections.defaultdict(dict)
    for block in re.split(r"(?m)(?=^\[Event )", pgn.strip()):
        if not block:
            continue
        headers, moves = block.strip().split("\n\n")
        tags = dict(re.findall(r'(?m)^\[(\w+) "([^"\n]*)"\]$', headers))
        number = int(tags["Round"])
        white, black, result = tags["White"], tags["Black"], tags["Result"]
        require({white, black} == {candidate, baseline}, f"Unknown player in round {number}")
        require(white not in rounds[number], f"Duplicate White in round {number}")
        game_id = 2 * number - int(white == candidate)
        require(referee.pop(game_id, None) == (white, black, result), f"Referee mismatch for game {game_id}")
        tokens = moves.split()
        require(result == tokens[-1], f"Movetext result mismatch for game {game_id}")
        plies = sum(not re.fullmatch(r"\d+\.+", token) for token in tokens[:-1])
        require(plies == int(tags["PlyCount"]) > 0, f"PlyCount mismatch for game {game_id}")
        points = WHITE_POINTS[result]
        rounds[number][white] = (tags["FEN"], points if white == candidate else 2 - points)
    require(not referee, "Referee records remain without PGN games")
    return rounds


def logistic(score):
    return 400 * math.log10(score / (1 - score))


def verify(name, match):
    hashes = match["public_sha256"]
    referee, terminal = read_referee(read_archive(name + ".referee.txt.gz", hashes))
    pgn = read_archive(name + ".pgn.gz", hashes)
    candidate, baseline = match["candidate"], match["baseline"]
    rounds = read_rounds(pgn, candidate, baseline, referee)

    counts = [0, 0, 0]
    penta = [0] * 5
    for number, games in rounds.items():
        require(games.keys() == {candidate, baseline}, f"Missing return game in round {number}")
        (fen1, score1), (fen2, score2) = games[candidate], games[baseline]
        require(fen1 == fen2, f"Opening FEN differs in round {number}")
        counts[score1] += 1
        counts[score2] += 1
        penta[score1 + score2] += 1
    losses, draws, wins = counts
    total = sum(counts)
    require([wins, draws, losses] == match["wdl"], f"Unexpected W/D/L for {name}")
    require(penta == match["pentanomial"], f"Unexpected pair distribution for {name}")

    # Each independent observation is the candidate's mean score in one opening pair.
    pairs = len(rounds)
    score = (wins + 0.5 * draws) / total
    variance = sum(n * (index / 4 - score) ** 2 for index, n in enumerate(penta)) / pairs
    margin = 1.95996398454 * math.sqrt(variance / pairs)
    elo = logistic(score)
    error = (logistic(score + margin) - logistic(score - margin)) / 2
    require(round(elo, 2) == match["logistic_elo"], "Unexpected logistic Elo")
    require(round(error, 2) == match["error_95"], "Unexpected 95% error bar")

    report_fields = [
        f"Games: {total}, Wins: {wins}, Losses: {losses}, Draws: {draws},",
        f"Ptnml(0-2): {penta},",
        f"Elo: {elo:.2f} +/- {error:.2f},",
        f"LLR: {match['terminal_llr']:.2f} ",
        f"SPRT ([0.00, {match['elo1']:.2f}]) completed - H1 was accepted",
    ]
    for field in report_fields:
        require(field in terminal, f"Missing referee terminal field: {field}")
    print(f"{name}: {pairs:,} pairs, W/D/L {wins}/{draws}/{losses}, pentanomial {penta}, "
          f"logistic Elo {elo:+.2f} +/- {error:.2f}, referee LLR {match['terminal_llr']:.2f}, H1")


if __name__ == "__main__":
    manifest = json.loads((DIRECTORY / "manifest.json").read_text(encoding="utf-8"))
    for name, match in manifest["matches"].items():
        verify(name, match)
