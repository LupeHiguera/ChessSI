"""GPU regression for train.py --shards epoch checkpoints. Run with a free CUDA device."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import torch


# Original packed G26 self-play rows: game, occupancy, packed pieces, White to move,
# White-relative search score, game result and four-ply future probability. Last four are held.
ROWS = (
    (80362, 0x603018A480401C00, "5001036a6467b9000000000000000000", 0, -299, .5, .5392938256263733),
    (10735, 0x5108101001010281, "3502669a840b00000000000000000000", 1, 256, 0, .08203600347042084),
    (6713, 0x21AE5286B5C94848, "520300041630016696867ab679000000", 0, 293, 1, .7412546873092651),
    (99024, 0x5178C90E415EEA09, "33125000410070666067666a98b90000", 1, -80, 0, .10433121770620346),
    (80371, 0x48C161012404044, "5310006498a6b6000000000000000000", 1, -335, 0, .21290548145771027),
    (42649, 0x4020041931407012, "230005790186660b0000000000000000", 0, 311, 1, .816453218460083),
    (79915, 0x201021866C81044E, "253200a407676666b900000000000000", 0, -297, 1, .3230041563510895),
    (11700, 0x28CFD22B1C9668B1, "235301400120600067766686a6b89900", 0, 56, 1, .8141946792602539),
    (94195, 0x201C5010560A3920, "a3526000046066b69800000000000000", 1, 51, .5, .39472347497940063),
    (80227, 0x800420042001, "63b09500000000000000000000000000", 1, -267, .5, .40612688660621643),
    (66632, 0xA104948D7B584271, "4353000102060766606a6698b9000000", 1, -404, .5, .20709924399852753),
    (96967, 0x8A2605D04000171A, "35030071086167269b09000000000000", 0, -127, .5, .5106233954429626),
)
TRAINER = Path(__file__).resolve().parents[1] / "nnue" / "fast_streaming" / "train.py"


def write_fixture(folder):
    folder.mkdir()
    (folder / "FUTURE_PLIES").write_text("4\n")
    (folder / "data.manifest").write_text(f"tiny {len(ROWS)}\n")
    _, occ, pcs, white, scores, results, future = zip(*ROWS)
    for name, values, dtype in (("occ", occ, "<u8"), ("white", white, "i1"),
                                ("scores", scores, "<f4"), ("results", results, "<f4"),
                                ("future", future, "<f4"), ("keep", [1] * len(ROWS), "u1"),
                                ("isval", [0] * 8 + [1] * 4, "u1")):
        np.asarray(values, dtype=dtype).tofile(folder / f"tiny.{name}")
    (folder / "tiny.pcs").write_bytes(bytes.fromhex("".join(pcs)))


def assert_same(left, right):
    if isinstance(left, torch.Tensor):
        torch.testing.assert_close(left, right, rtol=0, atol=0)
    elif isinstance(left, (dict, list, tuple)):
        assert type(left) is type(right) and len(left) == len(right)
        if isinstance(left, dict):
            assert left.keys() == right.keys()
        for key in left if isinstance(left, dict) else range(len(left)):
            assert_same(left[key], right[key])
    else:
        assert left == right


def exercise(root):
    torch.set_num_threads(1)
    shards = root / "shards"
    write_fixture(shards)
    cases = []

    def train(name, *extra, ema="0.9", expect=None):
        out = root / name
        cmd = [sys.executable, str(TRAINER), "--shards", str(shards), str(out),
               "--epochs", "3", "--batch", "1", "--lr", ".003", "--seed", "41",
               "--hidden", "32", "--king-buckets", "12", "--pairwise", "--out-buckets", "8",
               "--threat-hidden", "16", "--aux-weight", "1", "--future-plies", "4",
               "--group", "1", "--ema", ema, *extra]
        p = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        log = root / f"{len(cases) + 1:02d}-{name}.log"
        log.write_text(p.stdout)
        cases.append({"name": name, "command": cmd, "exit": p.returncode})
        if expect:
            assert p.returncode and expect in p.stdout, (log, p.stdout[-2000:])
        else:
            assert p.returncode == 0, (log, p.stdout[-2000:])
        return p.stdout

    def state(name):
        return torch.load(root / (name + ".pt"), map_location="cpu", weights_only=True)

    def ema_report(text):
        return re.search(r"^EMA check:.*$", text, re.M)[0]

    continuous = train("continuous")
    train("split", "--stop-after", "1")
    one = state("split")
    assert isinstance(one["ema"], list) and len(one["ema"]) == len(one["net"])
    # A genuine optimization step must separate raw parameters and their moving averages.
    gap = max(float((ep - raw).abs().max()) for ep, raw in zip(one["ema"], one["net"].values()))
    assert gap > 1e-5
    split = train("split", "--resume")
    final = state("continuous")
    for key in ("net", "opt", "sched", "epoch", "ema"):
        assert_same(final[key], state("split")[key])
    for suffix in (".e01", ".e02", ".e03", ""):
        assert (root / ("continuous" + suffix)).read_bytes() == (root / ("split" + suffix)).read_bytes()
    assert ema_report(continuous) == ema_report(split)

    exported = (root / "split").read_bytes()
    (root / "split").rename(root / "split.first-export")
    terminal = train("split", "--resume")
    assert "resumed after epoch 3" in terminal and "epoch   3 train" not in terminal
    assert ema_report(terminal) == ema_report(continuous) and (root / "split").read_bytes() == exported

    # Historical fast-producer checkpoints stored the decay but omitted the EMA field.
    legacy = {k: v for k, v in one.items() if k != "ema"}
    torch.save(legacy, root / "legacy.pt")
    train("legacy", "--resume", expect="has no saved EMA; use --init-pt")
    train("split", "--resume", ema="0.8", expect="was started with --ema 0.9")
    train("warm", "--init-pt", str(root / "legacy.pt"), "--stop-after", "1", ema="1")
    warm = state("warm")
    assert warm["epoch"] == 1 and len(warm["ema"]) == len(one["ema"])
    assert_same(warm["ema"], list(legacy["net"].values()))  # Decay 1 freezes the warm-start weights.
    assert all(float(x["step"]) == 8 for x in warm["opt"]["state"].values())

    train("plain", "--stop-after", "1", ema="-1")  # Nonpositive decay disables EMA.
    assert "ema" not in state("plain")
    train("plain", "--resume", ema="0")
    assert state("plain")["epoch"] == 3 and "ema" not in state("plain")
    assert (root / "plain").read_bytes() == (root / "plain.e03").read_bytes()
    assert all(float(x["step"]) == 24 for x in final["opt"]["state"].values())
    result = dict(cases=cases, train_rows=8, held_rows=4, adam_steps=24, first_epoch_raw_ema_gap=gap,
                  selected_sha256=hashlib.sha256(exported).hexdigest(), validation=ema_report(continuous),
                  parameters=len(final["ema"]), exact=["raw", "optimizer", "scheduler", "ema", "all exports"])
    (root / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"EMA checkpoint regression passed with {len(cases)} real trainer invocations.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", type=Path, help="create and retain all checkpoints and logs here")
    args = ap.parse_args()
    if args.output:
        args.output.mkdir()
        exercise(args.output.resolve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            exercise(Path(tmp))
