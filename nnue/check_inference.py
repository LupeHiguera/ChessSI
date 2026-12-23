"""Check that ChessSI's C++ inference matches the exported network.

    python check_inference.py <net.nnue> <chesssi binary> <data.txt> [positions=200]

Recomputes each position's eval from the quantised file in exact integer arithmetic (the same
steps as src/nnue.cpp) and compares it with the engine's "eval" command after loading the network
with "setoption name EvalFile". Any difference is a bug in one of the two.
"""
import functools
import struct
import subprocess
import sys

import numpy as np

from train import QA, QB, SCALE, features


def load(path):
    with open(path, "rb") as f:
        magic = f.read(4)
        assert magic in (b"CSNN", b"CSNM", b"CSNK", b"CSNO", b"CSNT", b"CSNF")
        (h,) = struct.unpack("<i", f.read(4))
        pairwise = magic in (b"CSNO", b"CSNT", b"CSNF")
        if magic == b"CSNK":
            (kb,) = struct.unpack("<i", f.read(4))
            ob = 1
            bmap = list(f.read(32))
        elif magic == b"CSNO":
            kb, ob = struct.unpack("<ii", f.read(8))
            bmap = list(f.read(32))
        elif magic == b"CSNF":
            kb, ob, width = struct.unpack("<iii", f.read(12))
            bmap = list(f.read(32))
        elif magic == b"CSNT":
            kb, ob, ht, tvocab = struct.unpack("<iiii", f.read(16))
            assert tvocab in (3072, 6144)
            bmap = list(f.read(32))
        else:
            kb, ob, bmap = 1, 1, None
        ft_w = np.frombuffer(f.read(kb * 768 * h * 2), dtype="<i2").reshape(kb * 768, h).astype(np.int64)
        ft_b = np.frombuffer(f.read(h * 2), dtype="<i2").astype(np.int64)
        if magic == b"CSNT":
            th_w = np.frombuffer(f.read(tvocab * ht * 2), dtype="<i2").reshape(tvocab, ht).astype(np.int64)
            th_b = np.frombuffer(f.read(ht * 2), dtype="<i2").astype(np.int64)
            out_w = np.frombuffer(f.read(ob * (h + ht) * 2), dtype="<i2").reshape(ob, h + ht).astype(np.int64)
            out_b = np.frombuffer(f.read(ob * 4), dtype="<i4").astype(np.int64)
            return ft_w, ft_b, (out_w, th_w, th_b, tvocab), out_b, True, bmap, True, ob
        if magic == b"CSNF":
            threats = np.frombuffer(f.read(60144 * width), dtype=np.int8).reshape(60144, width)
        if pairwise:
            out_w = np.frombuffer(f.read(ob * h * 2), dtype="<i2").reshape(ob, h).astype(np.int64)
            out_b = np.frombuffer(f.read(ob * 4), dtype="<i4").astype(np.int64)
            if magic == b"CSNF":
                out_w = {"out": out_w, "threats": threats}
        else:
            out_w = np.frombuffer(f.read(2 * h * 2), dtype="<i2").astype(np.int64)
            (out_b,) = struct.unpack("<i", f.read(4))
    return ft_w, ft_b, out_w, out_b, magic in (b"CSNM", b"CSNK", b"CSNO", b"CSNF"), bmap, pairwise, ob


def tdiv(a, b):
    """Integer division truncating toward zero, as in C++."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def threat_features_py(board_fen, tvocab=3072):
    """Enumerate native-priority threat IDs for each perspective, capped at 32 per board."""
    PIECES = {"P": 0, "N": 1, "B": 2, "R": 3, "Q": 4, "K": 5}
    bb_color = [0, 0]
    wp = bp = wr = br = wq = bq = 0
    occ = 0
    pt_on_sq = [0] * 64
    wk = bk = 0
    pieces = []
    rank, file = 7, 0
    for ch in board_fen:
        if ch == "/":
            rank -= 1; file = 0
        elif ch.isdigit():
            file += int(ch)
        else:
            sq = rank * 8 + file
            c = 0 if ch.isupper() else 1
            pt = PIECES[ch.upper()]
            pt_on_sq[sq] = pt
            bit = 1 << sq
            occ |= bit
            bb_color[c] |= bit
            if pt == 0:
                if c == 0: wp |= bit
                else: bp |= bit
            elif pt == 3:
                if c == 0: wr |= bit
                else: br |= bit
            elif pt == 4:
                if c == 0: wq |= bit
                else: bq |= bit
            elif pt == 5:
                if c == 0: wk = sq
                else: bk = sq
            pieces.append((c, pt, sq))
            file += 1
    MASK64 = (1 << 64) - 1
    notA = 0xfefefefefefefefe
    notAB = 0xfcfcfcfcfcfcfcfc
    notH = 0x7f7f7f7f7f7f7f7f
    notGH = 0x3f3f3f3f3f3f3f3f
    pawnAtt = [
        (((wp & notA) << 7) | ((wp & notH) << 9)) & MASK64,
        (((bp & notA) >> 9) | ((bp & notH) >> 7)) & MASK64,
    ]
    minorAtt = [0, 0]
    rookAtt = [0, 0]
    majorAtt = [0, 0]
    kingAtt = [0, 0]
    def ray(sq, df, dr):
        a = 0
        f, r = (sq & 7) + df, (sq >> 3) + dr
        while 0 <= f < 8 and 0 <= r < 8:
            bit = 1 << ((r << 3) | f)
            a |= bit
            if occ & bit: break
            f += df; r += dr
        return a
    for c, pt, sq in pieces:
        b = 1 << sq
        if pt == 1:
            minorAtt[c] |= ((((b & notA) << 15) | ((b & notH) << 17) | ((b & notAB) << 6) | ((b & notGH) << 10)
                             | ((b & notH) >> 15) | ((b & notA) >> 17) | ((b & notGH) >> 6) | ((b & notAB) >> 10)) & MASK64)
        elif pt == 2:
            for df, dr in ((1,1),(-1,1),(1,-1),(-1,-1)): minorAtt[c] |= ray(sq, df, dr)
        elif pt == 3:
            for df, dr in ((1,0),(-1,0),(0,1),(0,-1)):
                ra = ray(sq, df, dr)
                rookAtt[c] |= ra
                majorAtt[c] |= ra
        elif pt == 4:
            for df, dr in ((1,1),(-1,1),(1,-1),(-1,-1),(1,0),(-1,0),(0,1),(0,-1)): majorAtt[c] |= ray(sq, df, dr)
        elif pt == 5:
            rr = (((b & notA) >> 1) | ((b & notH) << 1)) & MASK64
            u = b | rr
            kingAtt[c] |= (rr | ((u << 8) & MASK64) | (u >> 8))
    anyAtt = [pawnAtt[0] | minorAtt[0] | majorAtt[0] | kingAtt[0],
              pawnAtt[1] | minorAtt[1] | majorAtt[1] | kingAtt[1]]
    orientW = 7 if (wk & 4) else 0
    orientB = 56 ^ (7 if (bk & 4) else 0)
    if tvocab == 3072:
        masks = [
            (3, [bb_color[0] & anyAtt[1] & (~anyAtt[0] & MASK64), bb_color[1] & anyAtt[0] & (~anyAtt[1] & MASK64)]),
            (0, [bb_color[0] & pawnAtt[1], bb_color[1] & pawnAtt[0]]),
            (1, [bb_color[0] & minorAtt[1], bb_color[1] & minorAtt[0]]),
            (2, [bb_color[0] & majorAtt[1], bb_color[1] & majorAtt[0]]),
        ]
    else:
        wkb, bkb = 1 << wk, 1 << bk
        bA = bp >> 8; bA |= bA >> 8; bA |= bA >> 16; bA |= bA >> 32
        blkW = (bA | ((bA & notA) >> 1) | ((bA & notH) << 1)) & MASK64
        wA = (wp << 8) & MASK64; wA |= (wA << 8) & MASK64; wA |= (wA << 16) & MASK64; wA |= (wA << 32) & MASK64
        blkB = (wA | ((wA & notA) >> 1) | ((wA & notH) << 1)) & MASK64
        masks = [
            (3, [bb_color[0] & anyAtt[1] & (~anyAtt[0] & MASK64), bb_color[1] & anyAtt[0] & (~anyAtt[1] & MASK64)]),
            (4, [((bb_color[0] & (~wp & MASK64) & (~wkb & MASK64)) & pawnAtt[1]) | ((wr | wq) & minorAtt[1]) | (wq & rookAtt[1]),
                 ((bb_color[1] & (~bp & MASK64) & (~bkb & MASK64)) & pawnAtt[0]) | ((br | bq) & minorAtt[0]) | (bq & rookAtt[0])]),
            (7, [wp & (~blkW & MASK64), bp & (~blkB & MASK64)]),
            (0, [bb_color[0] & pawnAtt[1], bb_color[1] & pawnAtt[0]]),
            (1, [bb_color[0] & minorAtt[1], bb_color[1] & minorAtt[0]]),
            (2, [bb_color[0] & majorAtt[1], bb_color[1] & majorAtt[0]]),
            (6, [bb_color[0] & anyAtt[1] & (minorAtt[0] | majorAtt[0]), bb_color[1] & anyAtt[0] & (minorAtt[1] | majorAtt[1])]),
            (5, [bb_color[0] & pawnAtt[0], bb_color[1] & pawnAtt[1]]),
        ]
    fw, fb = [], []
    for tt, ms in masks:
        for c in (0, 1):
            m = ms[c]
            while m and len(fw) < 32:
                lsb = m & -m
                sq = lsb.bit_length() - 1
                m ^= lsb
                pt = pt_on_sq[sq]
                fw.append(((tt * 2 + (0 if c == 0 else 1)) * 6 + pt) * 64 + (sq ^ orientW))
                fb.append(((tt * 2 + (0 if c == 1 else 1)) * 6 + pt) * 64 + (sq ^ orientB))
    return fw, fb


@functools.cache
def full_threat_numbers():
    """{(attacker theirs, type, target theirs, type, from, to): input}, numbered as src/nnue.cpp does, on python-chess's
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


def reference(net, fen):
    ft_w, ft_b, out_w, out_b, mirror, bmap, pairwise, ob_n = net
    parts = fen.split()
    w, b = features(parts[0], mirror, bmap)
    us, them = (w, b) if parts[1] == "w" else (b, w)
    a0, a1 = ft_b + ft_w[us].sum(0), ft_b + ft_w[them].sum(0)
    if isinstance(out_w, dict):
        threats, out_w = out_w["threats"], out_w["out"]
        half, half_t = len(ft_b) // 2, threats.shape[1] // 2
        tw, tb = full_threats_py(parts[0])
        for acc, rows in zip((a0, a1), (tw, tb) if parts[1] == "w" else (tb, tw)):
            added = threats[rows].astype(np.int64).sum(0)
            acc[:half_t] += added[:half_t]
            acc[half:half + half_t] += added[half_t:]
    a0, a1 = np.clip(a0, 0, QA), np.clip(a1, 0, QA)
    if isinstance(out_w, tuple):
        out_w_mat, th_w, th_b, tvocab = out_w
        half = len(ft_b) // 2
        ht = len(th_b)
        half_t = ht // 2
        ob = min(max((len(w) - 2) // 4, 0), ob_n - 1) if ob_n > 1 else 0
        tw, tb = threat_features_py(parts[0], tvocab)
        tus, tthem = (tw, tb) if parts[1] == "w" else (tb, tw)
        ta0 = np.clip(th_b + (th_w[tus].sum(0) if tus else 0), 0, QA)
        ta1 = np.clip(th_b + (th_w[tthem].sum(0) if tthem else 0), 0, QA)
        pw = np.concatenate([
            a0[:half] * a0[half:], ta0[:half_t] * ta0[half_t:],
            a1[:half] * a1[half:], ta1[:half_t] * ta1[half_t:],
        ])
        total = int((pw * out_w_mat[ob]).sum())
        total = tdiv(total, QA) + int(out_b[ob])
        return tdiv(total * SCALE, QA * QB)
    if pairwise:
        half = len(ft_b) // 2
        ob = min(max((len(w) - 2) // 4, 0), ob_n - 1) if ob_n > 1 else 0
        pw = np.concatenate([a0[:half] * a0[half:], a1[:half] * a1[half:]])
        total = int((pw * out_w[ob]).sum())
        total = tdiv(total, QA) + int(out_b[ob])
        return tdiv(total * SCALE, QA * QB)
    x = np.concatenate([a0, a1])
    total = int((x * x * out_w).sum())
    total = tdiv(total, QA) + out_b
    return tdiv(total * SCALE, QA * QB)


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
    script = f"setoption name EvalFile value {net_path}\n"
    script += "".join(f"position fen {fen}\neval\n" for fen in fens) + "quit\n"
    out = subprocess.run([engine], input=script, capture_output=True, text=True, check=True).stdout.splitlines()
    loaded = [l for l in out if "network" in l]
    evals = [int(l.split()[1]) for l in out if l.startswith("eval ")]
    if f"info string loaded network {net_path}" not in loaded:
        print(f"engine did not confirm loading {net_path}: {loaded}")
        return 1
    print(f"loaded {net_path}")
    if len(evals) != len(fens):
        print(f"expected {len(fens)} evals, parsed {len(evals)}; engine output starts: {out[:5]}")
        return 1
    bad = [(fen, e, r) for fen, e in zip(fens, evals) if e != (r := reference(net, fen))]
    print(f"{len(fens) - len(bad)}/{len(fens)} positions match")
    for fen, e, r in bad[:5]:
        print(f"  {fen}: engine {e}, reference {r}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
