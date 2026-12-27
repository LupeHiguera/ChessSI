"""Check that ChessSI's C++ inference matches the exported network.

    python check_inference.py <net.nnue> <chesssi binary> <data.txt> [positions=200]

Recomputes each position's eval from the trainer's file in exact integer arithmetic, with the same steps as
src/nnue.cpp, and compares it with the engine's "eval" command: once with that file loaded, once with what
"chesssi savenet" makes of it. Any difference is a bug on one of the two sides.
"""
import functools
import os
import struct
import subprocess
import sys
import tempfile

import numpy as np

from train import QA, QB, SCALE, features


def load(path):
    with open(path, "rb") as f:
        magic = f.read(4)
        assert magic in (b"CSNF", b"CSNP"), "not a network with full threat inputs from nnue/fast_streaming/train.py"
        h, king_buckets, out_buckets, width = struct.unpack("<4i", f.read(16))

        def table(dtype, *shape):
            return np.frombuffer(f.read(int(np.prod(shape)) * np.dtype(dtype).itemsize), dtype).reshape(shape)

        net = {"buckets": list(f.read(32)), "board": table("<i2", king_buckets * 768, h), "bias": table("<i2", h),
               "threats": table("i1", 60144, width), "out": table("<i2", out_buckets, h), "out_bias": table("<i4", out_buckets)}
        if magic == b"CSNP":  # --output-form parts16
            net["units"] = [table(*x).astype(np.int64) for x in (("<i2", 16, 16), ("<i4", 16), ("<i4", 12, 16), ("<i2", out_buckets, 16))]
    # The engine keeps the board's part in steps of 4. np.rint takes halves to the even neighbour, and so does the engine.
    net["board"] = np.clip(np.rint(net["board"] / 4), -127, 127).astype(np.int64)
    net["bias"] = np.rint(net["bias"] / 4).astype(np.int64)
    return net


def tdiv(a, b):
    """Integer division truncating toward zero, as in C++."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


@functools.cache
def full_threat_numbers():
    """{(attacker theirs, type, target theirs, type, from, to): input}, numbered as the trainer does, on python-chess's
    attack tables rather than the trainer's."""
    import chess
    def attacks(t, theirs, sq):
        if t == 0 and chess.square_rank(sq) in (0, 7):
            return []
        board = chess.Board(None)
        board.set_piece_at(sq, chess.Piece(t + 1, not theirs))
        return sorted(board.attacks(sq))
    ids, total = {}, 0
    for side in range(2):
        for t, targets in enumerate(((0, 1, 3), (0, 1, 2, 3, 4), (0, 1, 2, 3), (0, 1, 2, 3), (0, 1, 2, 3, 4))):
            for tside in range(2):
                for tt in targets:
                    for sq in range(64):
                        for to in attacks(t, side, sq):
                            ids[side, t, tside, tt, sq, to] = total
                            total += 1
    assert total == 60144
    return ids


def full_threats_py(board_fen):
    """The full threat inputs of a position, for White's view and for Black's."""
    import chess
    board, ids, out = chess.Board(None), full_threat_numbers(), ([], [])
    board.set_board_fen(board_fen)
    for white, rows in ((True, out[0]), (False, out[1])):
        flip = (0 if white else 56) ^ (7 if chess.square_file(board.king(white)) >= 4 else 0)
        for sq, a in board.piece_map().items():
            for to in board.attacks(sq):
                t = board.piece_at(to)
                if t is None:
                    continue
                mutual = a.piece_type == t.piece_type and (a.piece_type != chess.PAWN or a.color != t.color)
                key = (int(a.color != white), a.piece_type - 1, int(t.color != white), t.piece_type - 1, sq ^ flip, to ^ flip)
                if key in ids and not (mutual and sq ^ flip < to ^ flip):
                    rows.append(ids[key])
    return out


def material_facts(board_fen):
    """The rows of a parts16 network's offsets that a position adds."""
    import chess
    board = chess.Board(None)
    board.set_board_fen(board_fen)
    pieces = [[board.pieces(t, c) for t in range(1, 6)] for c in (True, False)]
    p, n, b, r, q = (len(x) - len(y) for x, y in zip(*pieces))
    worth = abs(3 * n + 3 * b + 5 * r + 9 * q)
    state = 0 if (n, b, r, q) == (0, 0, 0, 0) else 1 if (n + b, r, q) == (0, 0, 0) else 2 if worth <= 2 else 3
    bishops = [side[2] for side in pieces]
    opposite = all(len(x) == 1 for x in bishops) and len((bishops[0] | bishops[1]) & chess.BB_DARK_SQUARES) == 1
    return min(abs(p), 3), 4 + state, 8 + any(side[4] for side in pieces) + 2 * opposite


def reference(net, fen):
    board, side = fen.split()[:2]
    views = list(zip(features(board, True, net["buckets"]), full_threats_py(board)))
    if side == "b":
        views.reverse()
    half, fed = len(net["bias"]) // 2, net["threats"].shape[1] // 2
    products = []
    for pieces, threats in views:
        units = 4 * (net["bias"] + net["board"][pieces].sum(0))
        added = net["threats"][threats].astype(np.int64).sum(0)
        units[:fed] += added[:fed]
        units[half:half + fed] += added[fed:]
        units = np.clip(units, 0, QA)
        products.append(units[:half] * units[half:])
    bucket = min((len(pieces) - 2) // 4, len(net["out_bias"]) - 1)
    shares = np.concatenate(products) * net["out"][bucket]
    total = tdiv(int(shares.sum()), QA) + int(net["out_bias"][bucket])
    if "units" in net:
        weights, offsets, by_fact, out = net["units"]
        lane = np.arange(half) // 2 % 8
        parts = np.array([shares[side * half:][:half][lane == k].sum() for side in (0, 1) for k in range(8)])
        sums = offsets + by_fact[list(material_facts(board))].sum(0) + weights @ np.clip(parts >> 12, -32768, 32767)
        total += int(np.clip(sums >> 10, 0, 1016) @ out[bucket]) * 257 >> 14
    return tdiv(total * SCALE, QA * QB)


def engine_evals(engine, net_path, fens):
    script = f"setoption name EvalFile value {net_path}\n" + "".join(f"position fen {fen}\neval\n" for fen in fens) + "quit\n"
    out = subprocess.run([engine], input=script, capture_output=True, text=True, check=True).stdout.splitlines()
    assert f"info string loaded network {net_path}" in out, f"the engine did not load {net_path}: {out[:5]}"
    evals = [int(line.split()[1]) for line in out if line.startswith("eval ")]
    assert len(evals) == len(fens), f"expected {len(fens)} evals, parsed {len(evals)}"
    return evals


def main():
    net_path, engine, data = sys.argv[1:4]
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 200
    fens = []
    with open(data) as f:
        for i, line in enumerate(f):
            if i % 997 == 0:
                fens.append(line.split("|")[0].strip())
            if len(fens) >= count:
                break
    if not fens or count < 1:
        raise ValueError("provide at least one position to check")
    net = load(net_path)
    want, failed = [reference(net, fen) for fen in fens], False
    with tempfile.TemporaryDirectory() as folder:
        ready = os.path.join(folder, "ready.nnue")
        subprocess.run([engine, "savenet", net_path, ready], check=True)
        for path in (net_path, ready):
            bad = [(fen, e, r) for fen, e, r in zip(fens, engine_evals(engine, path, fens), want) if e != r]
            print(f"{path}: {len(fens) - len(bad)}/{len(fens)} positions match")
            for fen, e, r in bad[:5]:
                print(f"  {fen}: engine {e}, reference {r}")
            failed |= bool(bad)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
