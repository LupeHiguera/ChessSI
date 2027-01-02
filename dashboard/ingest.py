#!/usr/bin/env python3
"""Turn ChessSI's existing result files into JSON for the dashboard.

Reads the benchmark table in docs/IDEAS.md, the measured-rating table in
README.md, fastchess logs, gauntlet rating.txt files, and PGNs. Nothing is
estimated: a field that is not in the source is left null.

Sample files under dashboard/fixtures are tagged fixture=true. They are not
ChessSI results.

    python3 dashboard/ingest.py
    python3 dashboard/ingest.py --log engines/sprt.log --pgn engines/sprt.pgn \\
        --rating engines/gauntlet-abc/rating.txt
"""

from __future__ import annotations

import argparse
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import chess
import chess.pgn


REPO = Path(__file__).resolve().parents[1]
FIXTURE_SPRT_ID = "fixture-sample-sprt"

ELO_RE = re.compile(
    r"([+−–-]?\d+(?:\.\d+)?)\s*(?:±|\+/-)\s*(\d+(?:\.\d+)?)"
)
LLR_RE = re.compile(
    r"LLR\s*[~≈]?\s*([+−–-]?\d+(?:\.\d+)?)(?:\s*of\s*(\d+(?:\.\d+)?))?",
    re.I,
)
BOUNDS_RE = re.compile(
    r"(?:SPRT|bounds|normalized)\s*\[([+−–-]?\d+(?:\.\d+)?)\s*,\s*([+−–-]?\d+(?:\.\d+)?)\]",
    re.I,
)
PENTA_RE = re.compile(r"[Pp]entanomial\s*\[([^\]]+)\]")
CAP_RE = re.compile(r"([\d,]+)\s*-game cap", re.I)
TIMES_RE = re.compile(r"(\d+)\s*[×x]\s*([\d,]+)")
LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")

FC_HEADER_RE = re.compile(r"^Results of (.+?) vs (.+?) \((.+)\)\s*:?\s*$")
FC_ELO_RE = re.compile(
    r"Elo:\s*([+-]?\d+(?:\.\d+)?)\s*\+/-\s*(\d+(?:\.\d+)?)"
    r"(?:,\s*nElo:\s*([+-]?\d+(?:\.\d+)?)\s*\+/-\s*(\d+(?:\.\d+)?))?"
)
FC_GAMES_RE = re.compile(
    r"Games:\s*([\d,]+),\s*Wins:\s*([\d,]+),\s*Losses:\s*([\d,]+),\s*Draws:\s*([\d,]+)"
)
FC_PENTA_RE = re.compile(r"Ptnml\(0-2\):\s*\[([^\]]+)\]")
FC_LLR_RE = re.compile(
    r"LLR:\s*([+-]?\d+(?:\.\d+)?)\s*(?:\([^)]*\))?\s*"
    r"\(([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\)\s*"
    r"\[([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\]"
)
FC_HYP_RE = re.compile(r"SPRT \([^)]*\) completed - (H[01]) was accepted")
FC_OF_RE = re.compile(r"Started game \d+ of (\d+)")
DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")
NET_RE = re.compile(r"net\d+[a-z0-9-]*", re.I)
COMMIT_RE = re.compile(r"`([0-9a-f]{7,})`")
RATING_RE = re.compile(
    r"Rating:\s*([0-9]+(?:\.[0-9]+)?)\s*\+/-\s*([0-9]+(?:\.[0-9]+)?)"
)
GAUNTLET_PATH_RE = re.compile(r"gauntlet-([0-9a-fA-F]{6,})-(.+)/rating\.txt$")
EVAL_RE = re.compile(
    r"([+-])(M|#)?(\d+(?:\.\d+)?)(?:/(\d+))?(?:\s+(\d+(?:\.\d+)?)s)?"
)


def fnum(value):
    if value is None or value == "":
        return None
    return float(str(value).replace("−", "-").replace("–", "-").replace("—", "-"))


def inum(value):
    return int(str(value).replace(",", ""))


def rel(repo, path):
    path = Path(path)
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def is_fixture(path, text):
    if "fixtures" in Path(path).parts:
        return True
    return "FIXTURE" in "\n".join(text.splitlines()[:8])


def slugify(text):
    text = text.lower().replace("−", "-")
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return (text or "run")[:48]


def split_row(line):
    raw = line.strip()
    if raw.startswith("|"):
        raw = raw[1:]
    if raw.endswith("|"):
        raw = raw[:-1]
    return [cell.strip() for cell in raw.split("|")]


def status_of(result):
    text = result.strip().lower()
    if text.startswith("passed"):
        return "pass"
    if text.startswith("failed"):
        return "fail"
    if text.startswith("inconclusive"):
        return "inconclusive"
    if text.startswith("stopped"):
        return "stopped"
    if text.startswith("not tested"):
        return "not_tested"
    if text.startswith("superseded"):
        return "superseded"
    if text.startswith("volume wins"):
        return "concluded"
    return "other"


def title_of(idea):
    text = LINK_RE.sub(r"\1", idea).strip()
    head, sep, _rest = text.partition(":")
    head = head.strip()
    if sep and 8 <= len(head) <= 96:
        return head
    if len(text) > 96:
        return text[:93].rstrip() + "…"
    return text


def parse_games_cell(cell):
    if not cell.strip():
        return None
    times = TIMES_RE.search(cell)
    if times:
        return int(times.group(1)) * inum(times.group(2))
    match = re.search(r"([\d,]+)", cell)
    if not match:
        return None
    return inum(match.group(1))


def parse_int_list(text):
    return [int(part.strip()) for part in text.split(",") if part.strip()]


def extract_llr(*texts):
    for text in texts:
        match = LLR_RE.search(text or "")
        if not match:
            continue
        upper = fnum(match.group(2)) if match.group(2) else None
        lower = -upper if upper is not None else None
        return fnum(match.group(1)), lower, upper
    return None, None, None


def extract_bounds(*texts):
    for text in texts:
        match = BOUNDS_RE.search(text or "")
        if match:
            return fnum(match.group(1)), fnum(match.group(2))
    return None, None


def empty_run():
    return {
        "id": None,
        "fixture": False,
        "title": "",
        "date": None,
        "model": None,
        "kind": None,
        "idea": "",
        "result": "",
        "status": "other",
        "elo": None,
        "elo_error": None,
        "elo_text": None,
        "elo_is_prescreen": False,
        "games": None,
        "games_text": None,
        "target_games": None,
        "wins": None,
        "losses": None,
        "draws": None,
        "llr": None,
        "llr_lower": None,
        "llr_upper": None,
        "elo0": None,
        "elo1": None,
        "nelo": None,
        "nelo_error": None,
        "pentanomial": None,
        "prescreen": None,
        "candidate": None,
        "baseline": None,
        "settings": None,
        "sources": [],
        "trajectory": [],
    }


def parse_ideas_markdown(text, source="docs/IDEAS.md"):
    """Parse the benchmark-log table. One row becomes one SPRT record."""
    rows = []
    capturing = False
    for line in text.splitlines():
        stripped = line.strip()
        if not capturing:
            cells = split_row(stripped) if stripped.startswith("|") else []
            if cells[:4] == ["Date", "Model", "Kind", "Idea"]:
                capturing = True
            continue
        if not stripped.startswith("|"):
            break
        cells = split_row(stripped)
        if not cells or re.fullmatch(r":?-{3,}:?", cells[0]):
            continue
        if cells[0] == "Date":
            continue
        if len(cells) != 8:
            raise ValueError(f"expected 8 cells, got {len(cells)}: {stripped[:120]}")
        date, model, kind, idea, result, elo_cell, games_cell, prescreen = cells
        run = empty_run()
        run["date"] = date or None
        run["model"] = model or None
        run["kind"] = kind or None
        run["idea"] = idea
        run["title"] = title_of(idea)
        run["result"] = result
        run["status"] = status_of(result)
        run["elo_text"] = elo_cell or None
        run["elo_is_prescreen"] = "pre-screen" in elo_cell.lower()
        elo_match = ELO_RE.search(elo_cell)
        if elo_match:
            run["elo"] = fnum(elo_match.group(1))
            run["elo_error"] = fnum(elo_match.group(2))
        run["games_text"] = games_cell or None
        run["games"] = parse_games_cell(games_cell)
        run["prescreen"] = prescreen or None
        llr, lower, upper = extract_llr(result, idea)
        run["llr"], run["llr_lower"], run["llr_upper"] = llr, lower, upper
        run["elo0"], run["elo1"] = extract_bounds(result, idea)
        penta = PENTA_RE.search(idea) or PENTA_RE.search(result)
        if penta:
            run["pentanomial"] = parse_int_list(penta.group(1))
        cap = CAP_RE.search(result)
        if cap:
            run["target_games"] = inum(cap.group(1))
        run["sources"] = [source]
        rows.append(run)
    if not rows:
        raise ValueError(f"no benchmark table found in {source}")
    return rows


def parse_fastchess_log(text, source, fixture=False):
    """One series per engine pair. Each Results block is a trajectory point.

    Markdown excerpts are parsed the same way; the caller decides whether an
    unmatched series is allowed to become its own run.
    """
    if "Results of " not in text or "LLR:" not in text:
        return []
    lines = text.splitlines()
    blocks = []
    current = None
    of_since = None

    def finish(block, end):
        flags = {"hypothesis": None, "finished": False}
        seen = 0
        for line in lines[end:]:
            stripped = line.strip()
            if stripped.startswith("Results of ") or stripped.startswith("==>"):
                break
            if (
                not stripped
                or stripped.startswith("#")
                or stripped.startswith("Started game")
                or stripped.startswith("Finished game")
                or set(stripped) <= {"-"}
            ):
                continue
            seen += 1
            if seen > 6:
                break
            hyp = FC_HYP_RE.search(stripped)
            if hyp:
                flags["hypothesis"] = hyp.group(1)
            if stripped == "Finished match":
                flags["finished"] = True
        block["flags"] = flags
        blocks.append(block)

    for index, line in enumerate(lines):
        header = FC_HEADER_RE.match(line.strip())
        if header:
            if current is not None:
                finish(current, index)
            current = {
                "candidate": header.group(1).strip(),
                "base": header.group(2).strip(),
                "settings": header.group(3).strip(),
                "lines": [line],
                "target": of_since,
            }
            of_since = None
            continue
        of_match = FC_OF_RE.search(line)
        if of_match:
            value = int(of_match.group(1))
            of_since = value if of_since is None else max(of_since, value)
        if current is None:
            continue
        if re.fullmatch(r"-{5,}", line.strip()) and len(current["lines"]) > 1:
            finish(current, index + 1)
            current = None
            continue
        current["lines"].append(line)
    if current is not None:
        finish(current, len(lines))

    groups = []
    by_pair = {}
    for block in blocks:
        body = "\n".join(block["lines"])
        games = FC_GAMES_RE.search(body)
        elo = FC_ELO_RE.search(body)
        llr = FC_LLR_RE.search(body)
        if not games or not elo or not llr:
            continue
        penta = FC_PENTA_RE.search(body)
        point = {
            "games": inum(games.group(1)),
            "wins": inum(games.group(2)),
            "losses": inum(games.group(3)),
            "draws": inum(games.group(4)),
            "elo": fnum(elo.group(1)),
            "elo_error": fnum(elo.group(2)),
            "nelo": fnum(elo.group(3)) if elo.group(3) else None,
            "nelo_error": fnum(elo.group(4)) if elo.group(4) else None,
            "llr": fnum(llr.group(1)),
            "llr_lower": fnum(llr.group(2)),
            "llr_upper": fnum(llr.group(3)),
            "elo0": fnum(llr.group(4)),
            "elo1": fnum(llr.group(5)),
            "pentanomial": parse_int_list(penta.group(1)) if penta else None,
        }
        key = (block["candidate"], block["base"])
        if key not in by_pair:
            by_pair[key] = {
                "candidate": block["candidate"],
                "base": block["base"],
                "points": [],
                "targets": [],
                "last_flags": block["flags"],
                "settings": block["settings"],
            }
            groups.append(by_pair[key])
        group = by_pair[key]
        group["points"].append(point)
        group["last_flags"] = block["flags"]
        group["settings"] = block["settings"]
        if block["target"]:
            group["targets"].append(block["target"])

    dates = [] if fixture else DATE_RE.findall(text)
    date = dates[-1] if dates else None
    series_list = []
    for group in groups:
        last = group["points"][-1]
        flags = group["last_flags"]
        if flags.get("hypothesis") == "H1":
            status = "pass"
        elif flags.get("hypothesis") == "H0":
            status = "fail"
        elif flags.get("finished"):
            status = "inconclusive"
        else:
            status = "running"
        run = empty_run()
        run["fixture"] = fixture
        run["candidate"] = group["candidate"]
        run["baseline"] = group["base"]
        run["title"] = f"{group['candidate']} vs {group['base']}"
        run["date"] = date
        run["status"] = status
        run["settings"] = group["settings"]
        run["sources"] = [source]
        for key in (
            "games", "wins", "losses", "draws", "elo", "elo_error", "nelo",
            "nelo_error", "llr", "llr_lower", "llr_upper", "elo0", "elo1",
            "pentanomial",
        ):
            run[key] = last.get(key)
        if run["elo"] is not None and run["elo_error"] is not None:
            run["elo_text"] = f"{run['elo']:+.2f} +/- {run['elo_error']:.2f}"
        run["target_games"] = max(group["targets"]) if group["targets"] else None
        run["trajectory"] = downsample(group["points"])
        run["from_markdown"] = source.endswith(".md")
        if fixture and group["candidate"] == "sample-candidate":
            run["id"] = FIXTURE_SPRT_ID
            run["title"] = "Sample trajectory (not a ChessSI test)"
            run["model"] = "fixture"
            run["kind"] = "Fixture"
            run["result"] = "Running fixture"
            run["idea"] = (
                "Synthetic fastchess log shipped with the dashboard so the "
                "LLR and Elo charts have more than one snapshot. These "
                "numbers are not a ChessSI test. A real curve is drawn when "
                "a fastchess log with repeated Results blocks is passed to "
                "dashboard/ingest.py."
            )
        series_list.append(run)
    return series_list


def downsample(points, limit=400):
    if len(points) <= limit:
        return points
    if limit < 2:
        return [points[-1]]
    chosen = {0, len(points) - 1}
    step = (len(points) - 1) / (limit - 1)
    for i in range(limit):
        chosen.add(int(round(i * step)))
    return [points[i] for i in sorted(chosen)]


def can_merge(row, series):
    """Attach a fastchess series to a benchmark row only when the finals agree."""
    if row.get("fixture") or series.get("fixture"):
        return False
    if row.get("games") is None or series.get("games") is None:
        return False
    if row.get("elo") is None or series.get("elo") is None:
        return False
    if abs(row["games"] - series["games"]) > 1:
        return False
    if abs(row["elo"] - series["elo"]) > 0.15:
        return False
    if (
        row.get("elo_error") is not None
        and series.get("elo_error") is not None
        and abs(row["elo_error"] - series["elo_error"]) > 0.25
    ):
        return False
    return True


def merge_series(row, series):
    """Fill blanks from the log. The benchmark row keeps its own Elo and status."""
    for key in ("wins", "losses", "draws", "nelo", "nelo_error", "candidate", "baseline", "settings"):
        if row.get(key) is None and series.get(key) is not None:
            row[key] = series[key]
    if row.get("llr") is None and series.get("llr") is not None:
        row["llr"] = series["llr"]
    if row.get("llr_lower") is None and series.get("llr_lower") is not None:
        row["llr_lower"] = series["llr_lower"]
        row["llr_upper"] = series["llr_upper"]
    if row.get("elo0") is None and series.get("elo0") is not None:
        row["elo0"] = series["elo0"]
        row["elo1"] = series["elo1"]
    if row.get("pentanomial") is None and series.get("pentanomial") is not None:
        row["pentanomial"] = series["pentanomial"]
    if row.get("target_games") is None and series.get("target_games") is not None:
        row["target_games"] = series["target_games"]
    if len(series.get("trajectory") or []) > len(row.get("trajectory") or []):
        row["trajectory"] = series["trajectory"]
    for source in series.get("sources") or []:
        if source not in row["sources"]:
            row["sources"].append(source)
    row["merged"] = True


def parse_readme_ratings(text, source="README.md"):
    rows = []
    capturing = False
    for line in text.splitlines():
        stripped = line.strip()
        if not capturing:
            cells = split_row(stripped) if stripped.startswith("|") else []
            if cells[:4] == ["Date", "Engine", "Rating", "Games"]:
                capturing = True
            continue
        if not stripped.startswith("|"):
            break
        cells = split_row(stripped)
        if not cells or re.fullmatch(r":?-{3,}:?", cells[0]) or cells[0] == "Date":
            continue
        if len(cells) != 4:
            raise ValueError(f"expected 4 rating cells, got {len(cells)}: {stripped[:120]}")
        date, engine, rating_cell, games_cell = cells
        clean_engine = engine.replace("*", "").replace("`", "").strip()
        clean_rating = rating_cell.replace("*", "")
        match = re.search(r"(\d+(?:\.\d+)?)\s*±\s*(\d+(?:\.\d+)?)", clean_rating)
        if not match:
            continue
        blob = f"{engine} {games_cell}"
        if re.search(r"CCRL", blob, re.I):
            protocol = "CCRL-style"
            protocol_note = "Stated in the README row."
        elif "10+0.1" in blob:
            protocol = "10+0.1"
            protocol_note = "Stated in the README row."
        elif date <= "2026-10-31":
            protocol = "10+0.1"
            protocol_note = (
                "The README says gauntlets through 2026-10-31 were played at 10+0.1."
            )
        else:
            protocol = None
            protocol_note = None
        nets = NET_RE.findall(clean_engine)
        commits = COMMIT_RE.findall(engine)
        games = parse_games_cell(games_cell)
        rows.append({
            "date": date,
            "name": clean_engine,
            "rating": fnum(match.group(1)),
            "error": fnum(match.group(2)),
            "games": games,
            "games_text": games_cell,
            "net": nets[0] if nets else None,
            "commit": commits[0] if commits else None,
            "protocol": protocol,
            "protocol_note": protocol_note,
            "fixture": False,
            "source": source,
            "opponents": None,
        })
    if not rows:
        raise ValueError(f"no measured-rating table found in {source}")
    return rows


def parse_rating_text(text, source, fixture=False):
    match = RATING_RE.search(text)
    if not match:
        return None
    opponents = []
    for line in text.splitlines():
        stripped = line.strip()
        if (
            not stripped
            or stripped.startswith("#")
            or stripped.startswith("Opponent")
            or stripped.startswith("Rating:")
        ):
            continue
        parts = stripped.split()
        if len(parts) < 6:
            continue
        try:
            opponents.append({
                "name": parts[0],
                "rating": float(parts[1]),
                "w": int(parts[2]),
                "d": int(parts[3]),
                "l": int(parts[4]),
                "score": float(parts[5]),
            })
        except ValueError:
            continue
    path = source.replace("\\", "/")
    found = GAUNTLET_PATH_RE.search(path)
    commit = found.group(1) if found else None
    tc = found.group(2).replace("_", "+", 1) if found else None
    games = sum(item["w"] + item["d"] + item["l"] for item in opponents) or None
    if fixture:
        name = "Sample gauntlet (not a ChessSI result)"
    elif commit:
        name = f"ChessSI {commit}"
    else:
        name = Path(source).parent.name or "Gauntlet"
    return {
        "date": None,
        "name": name,
        "rating": fnum(match.group(1)),
        "error": fnum(match.group(2)),
        "games": games,
        "games_text": None,
        "net": None,
        "commit": commit,
        "protocol": tc,
        "protocol_note": "Time control parsed from the gauntlet directory name." if tc else None,
        "fixture": fixture,
        "source": source,
        "opponents": opponents or None,
    }


def parse_engine_eval(comment, white_to_move):
    """Read a fastchess move comment. Scores are pawns from the mover's side.

    Returns eval_cp from White's point of view, a signed mate distance (positive
    when White is mating), and the depth. Comments that are not scores stay null.
    """
    match = EVAL_RE.search(comment or "")
    if not match:
        return {"eval_cp": None, "mate": None, "depth": None}
    sign = 1 if match.group(1) == "+" else -1
    depth = int(match.group(4)) if match.group(4) else None
    if match.group(2):
        mate = sign * int(float(match.group(3)))
        eval_cp = None
    else:
        mate = None
        eval_cp = sign * int(round(float(match.group(3)) * 100))
    if not white_to_move:
        if eval_cp is not None:
            eval_cp = -eval_cp
        if mate is not None:
            mate = -mate
    return {"eval_cp": eval_cp, "mate": mate, "depth": depth}


def parse_pgn_text(text, source, fixture=False, stem=None):
    games = []
    stream = io.StringIO(text)
    index = 0
    while True:
        game = chess.pgn.read_game(stream)
        if game is None:
            break
        headers = game.headers
        board = game.board()
        start_fen = board.fen()
        moves = []
        broken = None
        try:
            for node in game.mainline():
                move = node.move
                san = board.san(move)
                white_to_move = board.turn == chess.WHITE
                origin = chess.square_name(move.from_square)
                dest = chess.square_name(move.to_square)
                board.push(move)
                parsed = parse_engine_eval(node.comment or "", white_to_move)
                moves.append({
                    "ply": len(moves) + 1,
                    "san": san,
                    "from": origin,
                    "to": dest,
                    "fen": board.fen(),
                    "comment": node.comment or "",
                    "eval_cp": parsed["eval_cp"],
                    "mate": parsed["mate"],
                    "depth": parsed["depth"],
                })
        except (AssertionError, ValueError) as exc:
            broken = str(exc)
        has_eval = any(move["eval_cp"] is not None or move["mate"] is not None for move in moves)
        base = stem or slugify(headers.get("Event", "game"))
        game_id = base if index == 0 else f"{base}-{index + 1}"
        games.append({
            "id": game_id,
            "fixture": fixture,
            "event": headers.get("Event", ""),
            "white": headers.get("White", ""),
            "black": headers.get("Black", ""),
            "result": headers.get("Result", "*"),
            "date": headers.get("Date") or None,
            "round": headers.get("Round") or None,
            "time_control": headers.get("TimeControl") or None,
            "termination": headers.get("Termination") or None,
            "annotator": headers.get("Annotator") or None,
            "start_fen": start_fen,
            "ply_count": len(moves),
            "has_eval": has_eval,
            "opening": opening_preview(moves),
            "error": broken,
            "source": source,
            "moves": moves,
        })
        index += 1
    return games


def opening_preview(moves, limit=8):
    bits = []
    for move in moves[:limit]:
        if move["ply"] % 2 == 1:
            bits.append(f"{(move['ply'] + 1) // 2}. {move['san']}")
        else:
            bits.append(move["san"])
    return " ".join(bits)


def assign_ids(runs):
    used = set()
    for run in runs:
        if run.get("id") in used:
            run["id"] = None
        if run.get("id"):
            used.add(run["id"])
            continue
        base = f"{run.get('date') or 'undated'}-{slugify(run.get('title') or 'run')}"
        candidate = base
        n = 2
        while candidate in used:
            candidate = f"{base}-{n}"
            n += 1
        run["id"] = candidate
        used.add(candidate)


def sort_runs(runs):
    def key(run):
        date = run.get("date") or ""
        # ISO dates sort lexicographically; negate by inverting digits via reverse later.
        return (bool(run.get("fixture")), date, run.get("title") or "")

    dated = sorted(runs, key=key, reverse=True)
    # reverse=True puts fixtures (True) first and later dates first. Pull fixtures
    # back to the end while keeping the date order inside each group.
    real = [run for run in dated if not run.get("fixture")]
    fake = [run for run in dated if run.get("fixture")]
    return real + fake


def network_name(idea):
    """A passed row is a network test when it is named as one.

    "replaces the eval" in a search patch is not a network test, even if the
    sentence also mentions which net was loaded.
    """
    text = LINK_RE.sub(r"\1", idea or "").strip()
    if not (
        re.match(r"net\d+", text, re.I)
        or re.search(r"replaces\s+(?:net\d+|PeSTO)", text, re.I)
    ):
        return None
    nets = NET_RE.findall(text)
    return nets[0] if nets else None


def accepted_networks(runs):
    found = []
    for run in runs:
        if run.get("fixture") or run.get("status") != "pass" or run.get("elo") is None:
            continue
        if run.get("elo_is_prescreen"):
            continue
        name = network_name(run.get("idea"))
        if not name:
            continue
        found.append({
            "id": run["id"],
            "date": run.get("date"),
            "name": name,
            "elo": run["elo"],
            "elo_error": run.get("elo_error"),
            "title": run.get("title"),
            "games": run.get("games"),
        })
    found.sort(key=lambda item: (item.get("date") or "", item["name"]))
    return found


def discover(repo, extra_logs, extra_pgns, extra_ratings):
    logs = list(extra_logs)
    pgns = list(extra_pgns)
    ratings = list(extra_ratings)
    markdown = []
    fixtures = repo / "dashboard" / "fixtures"
    if fixtures.is_dir():
        for path in sorted(fixtures.iterdir()):
            if path.suffix == ".log":
                logs.append(path)
            elif path.suffix == ".pgn":
                pgns.append(path)
            elif "rating" in path.name and path.suffix == ".txt":
                ratings.append(path)
    engines = repo / "engines"
    if engines.is_dir():
        logs.extend(engines.rglob("*.log"))
        logs.extend(engines.rglob("*.txt"))
        pgns.extend(engines.rglob("*.pgn"))
        ratings.extend(engines.rglob("rating.txt"))
    research = repo / "docs" / "research"
    if research.is_dir():
        logs.extend(research.rglob("*.log"))
        logs.extend(research.rglob("*.txt"))
        for path in research.rglob("*.md"):
            markdown.append(path)
    return dedupe(logs), dedupe(pgns), dedupe(ratings), dedupe(markdown)


def dedupe(paths):
    seen = set()
    out = []
    for path in paths:
        path = Path(path)
        if not path.is_file():
            continue
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
    return out


def read_text(path):
    return Path(path).read_text(encoding="utf-8", errors="replace")


def build_manifest(repo, extra_logs=(), extra_pgns=(), extra_ratings=(), max_games=40):
    repo = Path(repo)
    ideas_path = repo / "docs" / "IDEAS.md"
    readme_path = repo / "README.md"
    if not ideas_path.is_file():
        raise SystemExit(f"missing {ideas_path}")
    if not readme_path.is_file():
        raise SystemExit(f"missing {readme_path}")

    runs = parse_ideas_markdown(read_text(ideas_path), rel(repo, ideas_path))
    ratings = parse_readme_ratings(read_text(readme_path), rel(repo, readme_path))
    logs, pgns, rating_files, markdown = discover(repo, extra_logs, extra_pgns, extra_ratings)

    series_list = []
    for path in logs:
        text = read_text(path)
        series_list.extend(parse_fastchess_log(text, rel(repo, path), is_fixture(path, text)))
    markdown_series = []
    for path in markdown:
        text = read_text(path)
        if "Results of " not in text or "LLR:" not in text:
            continue
        markdown_series.extend(parse_fastchess_log(text, rel(repo, path), is_fixture(path, text)))

    for series in series_list + markdown_series:
        matches = [row for row in runs if can_merge(row, series)]
        if not matches:
            continue
        matches.sort(key=lambda row: abs(row["elo"] - series["elo"]))
        merge_series(matches[0], series)
        series["consumed"] = True

    for series in series_list:
        if series.get("consumed"):
            continue
        if series.get("from_markdown"):
            continue
        runs.append(series)

    for path in rating_files:
        text = read_text(path)
        parsed = parse_rating_text(text, rel(repo, path), is_fixture(path, text))
        if parsed:
            ratings.append(parsed)

    assign_ids(runs)
    runs = sort_runs(runs)
    for run in runs:
        run.pop("merged", None)
        run.pop("from_markdown", None)
        run.pop("consumed", None)

    games = []
    notices = []
    for path in pgns:
        text = read_text(path)
        fixture = is_fixture(path, text)
        parsed = parse_pgn_text(text, rel(repo, path), fixture, Path(path).stem)
        if len(parsed) > max_games:
            notices.append({
                "source": rel(repo, path),
                "kept": max_games,
                "omitted": len(parsed) - max_games,
            })
            parsed = parsed[:max_games]
        games.extend(parsed)

    recorded = [run for run in runs if not run["fixture"]]
    summary = {
        "sprt_recorded": len(recorded),
        "passed": sum(run["status"] == "pass" for run in recorded),
        "failed": sum(run["status"] == "fail" for run in recorded),
        "undecided": sum(run["status"] not in ("pass", "fail") for run in recorded),
        "running": sum(run["status"] == "running" for run in recorded),
        "fixtures": sum(run["fixture"] for run in runs),
    }
    return {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "note": (
            "Numbers are copied from the files in sources. "
            "fixture=true rows are synthetic samples in dashboard/fixtures, not ChessSI results. "
            "A null field was not in the source and was not estimated."
        ),
        "summary": summary,
        "sprt": runs,
        "ratings": ratings,
        "networks": accepted_networks(runs),
        "games": games,
        "notices": notices,
    }


def package(manifest):
    """Split full games out of the index the page loads first."""
    index = dict(manifest)
    full = {}
    summaries = []
    for game in manifest["games"]:
        full[game["id"]] = game
        summary = dict(game)
        summary.pop("moves", None)
        summary.pop("start_fen", None)
        summaries.append(summary)
    index["games"] = summaries
    return index, full


def write_site(manifest, out_dir):
    out_dir = Path(out_dir)
    games_dir = out_dir / "games"
    games_dir.mkdir(parents=True, exist_ok=True)
    index, full = package(manifest)
    _dump(out_dir / "index.json", index)
    for game_id, game in full.items():
        _dump(games_dir / f"{game_id}.json", game)
    return out_dir / "index.json"


def _dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Build dashboard JSON from ChessSI result files.")
    parser.add_argument("--repo", type=Path, default=REPO)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--log", action="append", default=[], type=Path, help="fastchess log to add")
    parser.add_argument("--pgn", action="append", default=[], type=Path, help="PGN file to add")
    parser.add_argument("--rating", action="append", default=[], type=Path, help="gauntlet rating.txt to add")
    parser.add_argument("--max-games", type=int, default=40, help="games kept per PGN file")
    args = parser.parse_args()
    out = args.out or (Path(__file__).resolve().parent / "data")
    manifest = build_manifest(
        args.repo,
        extra_logs=args.log,
        extra_pgns=args.pgn,
        extra_ratings=args.rating,
        max_games=args.max_games,
    )
    path = write_site(manifest, out)
    recorded = manifest["summary"]["sprt_recorded"]
    print(
        f"wrote {path} ({recorded} recorded SPRT rows, "
        f"{len(manifest['ratings'])} rating rows, {len(manifest['games'])} games)"
    )


if __name__ == "__main__":
    main()
