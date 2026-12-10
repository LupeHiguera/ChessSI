"""Parser tests for the dashboard ingest. Run: python3 dashboard/test_ingest.py"""

import json
import tempfile
import unittest
from pathlib import Path

import ingest


REPO = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"


class IngestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = ingest.build_manifest(REPO)

    def test_ideas_rows_have_known_results(self):
        rows = ingest.parse_ideas_markdown((REPO / "docs" / "IDEAS.md").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(rows), 90)
        null_move = next(row for row in rows if row["title"].startswith("Null-move pruning"))
        self.assertEqual(null_move["status"], "pass")
        self.assertEqual(null_move["elo"], 157.1)
        self.assertEqual(null_move["elo_error"], 27.0)
        self.assertEqual(null_move["games"], 472)
        self.assertIsNone(null_move["wins"])
        self.assertIsNone(null_move["llr"])

        check = next(row for row in rows if row["title"].startswith("Check evasions"))
        self.assertEqual(check["status"], "fail")
        self.assertEqual(check["elo"], -11.83)
        self.assertEqual(check["elo_error"], 8.36)

        late = next(row for row in rows if row["title"].startswith("Late move pruning ("))
        self.assertTrue(late["elo_is_prescreen"])
        self.assertEqual(late["elo"], -140.0)
        self.assertEqual(late["status"], "fail")

        net25 = next(row for row in rows if row["idea"].startswith("net25-h1024"))
        self.assertEqual(net25["games"], 6360)
        self.assertEqual(net25["elo"], 7.70)
        self.assertEqual(net25["llr"], 2.97)
        self.assertEqual(net25["pentanomial"], [44, 737, 1490, 852, 57])
        self.assertIsNone(net25["wins"])
        self.assertEqual(net25["status"], "pass")

        quiet = next(row for row in rows if row["idea"].startswith("Quiescence probes"))
        self.assertEqual(quiet["llr"], -0.77)
        # The row records the LLR and not the decision lines, so the bounds stay empty.
        self.assertIsNone(quiet["llr_lower"])
        self.assertIsNone(quiet["llr_upper"])
        self.assertEqual(quiet["target_games"], 15000)
        self.assertEqual(quiet["games"], 15000)

        minor = next(row for row in rows if row["idea"].startswith("Correction history for minor"))
        self.assertEqual(minor["elo0"], 0)
        self.assertEqual(minor["elo1"], 10)
        self.assertEqual(minor["llr"], 2.96)

        removal = next(row for row in rows if "RFP removal" in row["idea"])
        self.assertEqual(removal["elo0"], -5)
        self.assertEqual(removal["elo1"], 0)
        self.assertEqual(removal["elo"], -37.0)

        depth = next(row for row in rows if row["idea"].startswith("Label depth"))
        self.assertEqual(depth["games"], 6144)
        self.assertEqual(depth["elo"], -83.7)
        self.assertEqual(depth["status"], "concluded")

        pgo = next(row for row in rows if row["idea"].startswith("Profile-guided"))
        self.assertIsNone(pgo["elo"])
        self.assertIsNone(pgo["games"])
        self.assertEqual(pgo["status"], "not_tested")

    def test_pentanomial_does_not_invent_wdl(self):
        text = """
| Date | Model | Kind | Idea | Result | Elo | Games | Pre-screen |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-11-02 | M | Known | net22-h768: both networks. Pentanomial [19, 262, 623, 368, 29] | Passed | +16.8 ± 7.5 | 2,602 | Not run |
"""
        row = ingest.parse_ideas_markdown(text, "memory")[0]
        self.assertEqual(row["pentanomial"], [19, 262, 623, 368, 29])
        self.assertIsNone(row["wins"])
        self.assertIsNone(row["losses"])
        self.assertIsNone(row["draws"])

    def test_fastchess_block_and_merge(self):
        text = (REPO / "docs" / "research" / "merge-2026-11-04" / "net25-result.txt").read_text()
        series = ingest.parse_fastchess_log(text, "docs/research/merge-2026-11-04/net25-result.txt")
        self.assertEqual(len(series), 1)
        run = series[0]
        self.assertEqual(run["candidate"], "net25-h1024")
        self.assertEqual(run["baseline"], "net24-h768")
        self.assertEqual(run["games"], 6360)
        self.assertEqual(run["wins"], 1772)
        self.assertEqual(run["losses"], 1631)
        self.assertEqual(run["draws"], 2957)
        self.assertEqual(run["elo"], 7.70)
        self.assertEqual(run["llr"], 2.97)
        self.assertEqual(run["llr_lower"], -2.94)
        self.assertEqual(run["elo0"], 0)
        self.assertEqual(run["elo1"], 5)
        self.assertEqual(run["status"], "pass")
        self.assertEqual(len(run["trajectory"]), 1)

        net25 = next(row for row in self.manifest["sprt"] if row["idea"].startswith("net25-h1024"))
        self.assertEqual(net25["wins"], 1772)
        self.assertEqual(net25["losses"], 1631)
        self.assertEqual(net25["draws"], 2957)
        self.assertEqual(net25["status"], "pass")
        self.assertEqual(net25["elo"], 7.70)
        self.assertEqual(len(net25["trajectory"]), 1)
        same = [
            row for row in self.manifest["sprt"]
            if row.get("games") == 6360 and row.get("elo") == 7.70
        ]
        self.assertEqual(len(same), 1)

        capture = next(row for row in self.manifest["sprt"] if row["idea"].startswith("Capture history as an MVV"))
        self.assertEqual(capture["wins"], 1387)
        self.assertEqual(capture["losses"], 1425)
        self.assertEqual(capture["draws"], 3188)
        self.assertEqual(capture["llr"], -1.63)
        self.assertEqual(capture["status"], "inconclusive")

    def test_sample_sprt_is_labeled_and_running(self):
        run = next(row for row in self.manifest["sprt"] if row["id"] == ingest.FIXTURE_SPRT_ID)
        self.assertTrue(run["fixture"])
        self.assertEqual(run["status"], "running")
        self.assertEqual(run["games"], 5200)
        self.assertEqual(run["target_games"], 8000)
        self.assertEqual(run["wins"], 1600)
        self.assertEqual(run["losses"], 1380)
        self.assertEqual(run["draws"], 2220)
        self.assertEqual(run["llr"], 2.46)
        self.assertEqual(len(run["trajectory"]), 6)
        games = [point["games"] for point in run["trajectory"]]
        self.assertEqual(games, sorted(games))
        self.assertIn("not a ChessSI test", run["idea"])
        recorded = [row for row in self.manifest["sprt"] if not row["fixture"]]
        self.assertTrue(all(not row["fixture"] for row in recorded))
        self.assertEqual(self.manifest["summary"]["sprt_recorded"], len(recorded))
        self.assertNotIn(ingest.FIXTURE_SPRT_ID, {row["id"] for row in recorded})

    def test_ratings_from_readme_and_fixture(self):
        ratings = [row for row in self.manifest["ratings"] if not row["fixture"]]
        self.assertGreaterEqual(len(ratings), 8)
        first = next(row for row in ratings if row["rating"] == 2440)
        self.assertEqual(first["error"], 19)
        self.assertEqual(first["date"], "2026-10-22")
        self.assertEqual(first["protocol"], "10+0.1")
        self.assertIn("10+0.1", first["protocol_note"])
        latest = next(row for row in ratings if row.get("commit") == "014dd979")
        self.assertEqual(latest["rating"], 3482)
        self.assertEqual(latest["error"], 21)
        self.assertEqual(latest["protocol"], "CCRL-style")
        self.assertEqual(latest["net"], "net22-h768")
        sample = next(row for row in self.manifest["ratings"] if row["fixture"])
        self.assertEqual(sample["rating"], 1400)
        self.assertIsNone(sample["date"])
        self.assertEqual(sample["opponents"][0]["w"], 10)

    def test_gauntlet_path_fields(self):
        text = """
Opponent      CCRL    W    D    L  Score  Perf
stash-36.0    3375   78   72   50  0.570  3424
Rating: 3482 +/- 21 (95%), 0 time forfeits excluded
"""
        parsed = ingest.parse_rating_text(
            text,
            "engines/gauntlet-014dd979-80.65_0.672/rating.txt",
            fixture=False,
        )
        self.assertEqual(parsed["commit"], "014dd979")
        self.assertEqual(parsed["protocol"], "80.65+0.672")
        self.assertEqual(parsed["rating"], 3482)
        self.assertEqual(parsed["games"], 200)
        self.assertFalse(parsed["fixture"])

    def test_pgn_evals_and_missing_evals(self):
        with_eval = next(game for game in self.manifest["games"] if game["id"] == "sample-with-eval")
        self.assertTrue(with_eval["fixture"])
        self.assertTrue(with_eval["has_eval"])
        moves = with_eval["moves"]
        self.assertEqual(moves[0]["san"], "e4")
        self.assertEqual(moves[0]["fen"], "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")
        self.assertEqual(moves[0]["eval_cp"], 30)
        self.assertEqual(moves[0]["depth"], 10)
        self.assertEqual(moves[1]["san"], "e5")
        self.assertEqual(moves[1]["eval_cp"], 22)
        self.assertEqual(moves[-1]["san"], "Qxf7#")
        self.assertEqual(moves[-1]["mate"], 1)
        self.assertIsNone(moves[-1]["eval_cp"])

        plain = next(game for game in self.manifest["games"] if game["id"] == "sample-no-eval")
        self.assertFalse(plain["has_eval"])
        self.assertTrue(plain["fixture"])
        self.assertTrue(all(move["eval_cp"] is None and move["mate"] is None for move in plain["moves"]))
        self.assertIn("O-O", [move["san"] for move in plain["moves"]])

    def test_book_comment_is_not_zero(self):
        self.assertEqual(
            ingest.parse_engine_eval("book", True),
            {"eval_cp": None, "mate": None, "depth": None},
        )
        self.assertEqual(
            ingest.parse_engine_eval("White wins by adjudication", False),
            {"eval_cp": None, "mate": None, "depth": None},
        )
        pgn = (
            '[Event "t"]\n[White "w"]\n[Black "b"]\n[Result "1-0"]\n\n'
            "1. e4 {+0.30/10 0.1s} e5 {book} 2. Qh5 {+0.50/11 0.1s} Nc6 1-0\n"
        )
        game = ingest.parse_pgn_text(pgn, "mem.pgn", fixture=True, stem="mixed")[0]
        self.assertTrue(game["has_eval"])
        self.assertEqual(game["moves"][0]["eval_cp"], 30)
        self.assertIsNone(game["moves"][1]["eval_cp"])
        self.assertEqual(game["moves"][2]["eval_cp"], 50)
        self.assertIsNone(game["moves"][3]["eval_cp"])

    def test_black_mate_flips_sign(self):
        parsed = ingest.parse_engine_eval("+M2/9 0.2s", white_to_move=False)
        self.assertEqual(parsed["mate"], -2)
        self.assertIsNone(parsed["eval_cp"])
        self.assertEqual(parsed["depth"], 9)

    def test_networks_are_passed_sprts_only(self):
        names = [item["name"] for item in self.manifest["networks"]]
        self.assertIn("net25-h1024", names)
        self.assertIn("net4", names)
        self.assertTrue(all(item["elo"] is not None for item in self.manifest["networks"]))
        titles = " ".join(item["title"] for item in self.manifest["networks"])
        self.assertNotIn("Auxiliary head", titles)
        self.assertNotIn("Sample trajectory", titles)
        self.assertFalse(any(item["title"].startswith("TT score") for item in self.manifest["networks"]))

    def test_write_site_splits_games(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            ingest.write_site(self.manifest, out)
            index = json.loads((out / "index.json").read_text(encoding="utf-8"))
            self.assertNotIn("moves", index["games"][0])
            game = json.loads((out / "games" / "sample-with-eval.json").read_text(encoding="utf-8"))
            self.assertEqual(game["moves"][0]["san"], "e4")
            self.assertTrue(game["fixture"])

    def test_downsample_keeps_ends(self):
        points = [{"games": i} for i in range(1000)]
        kept = ingest.downsample(points, limit=10)
        self.assertEqual(kept[0]["games"], 0)
        self.assertEqual(kept[-1]["games"], 999)
        self.assertLessEqual(len(kept), 10)


if __name__ == "__main__":
    unittest.main()
