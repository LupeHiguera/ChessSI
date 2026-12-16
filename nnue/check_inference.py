"""Check that ChessSI's C++ inference matches the exported network.

    python check_inference.py <net.nnue> <chesssi binary> <data.txt> [positions=200] [stride=997]

Recomputes the eval of every stride-th position from the quantised file in exact integer arithmetic (the
same steps as src/nnue.cpp) and compares it with the engine's "eval" command after loading the network
with "setoption name EvalFile". Any difference is a bug in one of the two.

The heads (CSNL, CSNH, CSNW) are exact through their first layer; after it the engine works in float32 and turns
out * 400 into an integer (CSNL and CSNH truncate, CSNW rounds to the nearest), while the reference works in float64.
So such a position also passes when the reference lies within 0.001 of the boundary between two integers and the
engine is within 1 of it: rounding, not a bug. CSNH and CSNW feed the threat stream's products into the head after the
board's, per perspective.
"""
import math
import struct
import subprocess
import sys

import numpy as np

from train import QA, QB, SCALE, features


def load(path):
    with open(path, "rb") as f:
        magic = f.read(4)
        assert magic in (b"CSNN", b"CSNM", b"CSNK", b"CSNO", b"CSNT", b"CSNL", b"CSNH", b"CSNW")
        (h,) = struct.unpack("<i", f.read(4))
        pairwise = magic in (b"CSNO", b"CSNT", b"CSNL", b"CSNH", b"CSNW")
        ht = 0
        if magic == b"CSNK":
            (kb,) = struct.unpack("<i", f.read(4))
            ob = 1
            bmap = list(f.read(32))
        elif magic == b"CSNO":
            kb, ob = struct.unpack("<ii", f.read(8))
            bmap = list(f.read(32))
        elif magic == b"CSNT":
            kb, ob, ht, tvocab = struct.unpack("<iiii", f.read(16))
            assert tvocab in (3072, 6144)
            bmap = list(f.read(32))
        elif magic in (b"CSNL", b"CSNH", b"CSNW"):
            kb, ob, l1n, l2n = struct.unpack("<iiii", f.read(16))
            assert (l1n, l2n) == (16, 32)
            if magic == b"CSNH":
                ht, tvocab = struct.unpack("<ii", f.read(8))
            if magic == b"CSNW":
                ht, tvocab, l1_scale = struct.unpack("<iii", f.read(12))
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
        if magic in (b"CSNL", b"CSNH", b"CSNW"):
            def f32(*shape):
                return np.frombuffer(f.read(4 * int(np.prod(shape))), dtype="<f4").astype(np.float64).reshape(shape)
            head = {}
            if ht:
                head["th_w"] = np.frombuffer(f.read(tvocab * ht * 2), dtype="<i2").reshape(tvocab, ht).astype(np.int64)
                head["th_b"] = np.frombuffer(f.read(ht * 2), dtype="<i2").astype(np.int64)
                head["tvocab"] = tvocab
            n_in = h + ht
            # Stored [OB][inputs/4][16][4] (CSNW: int16 [OB][inputs/2][16][2]) so each input block's 16 outputs are
            # adjacent (see src/nnue.cpp).
            if magic == b"CSNW":
                l1 = np.frombuffer(f.read(ob * n_in * 32), dtype="<i2").reshape(ob, n_in // 2, 16, 2)
                head["l1_scale"] = l1_scale
            else:
                l1 = np.frombuffer(f.read(ob * n_in * 16), dtype=np.int8).reshape(ob, n_in // 4, 16, 4)
            head |= {"l1": l1.transpose(0, 2, 1, 3).reshape(ob, 16, n_in).astype(np.int64), "l1_b": f32(ob, 16),
                     "l2": f32(ob, 32, 15), "l2_b": f32(ob, 32), "l3": f32(ob, 32), "l3_b": f32(ob)}
            assert not f.read(), f"bytes left after the {magic.decode()} head"
            return ft_w, ft_b, head, None, True, bmap, True, ob
        if pairwise:
            out_w = np.frombuffer(f.read(ob * h * 2), dtype="<i2").reshape(ob, h).astype(np.int64)
            out_b = np.frombuffer(f.read(ob * 4), dtype="<i4").astype(np.int64)
        else:
            out_w = np.frombuffer(f.read(2 * h * 2), dtype="<i2").astype(np.int64)
            (out_b,) = struct.unpack("<i", f.read(4))
    return ft_w, ft_b, out_w, out_b, magic in (b"CSNM", b"CSNK", b"CSNO"), bmap, pairwise, ob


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


def reference(net, fen):
    ft_w, ft_b, out_w, out_b, mirror, bmap, pairwise, ob_n = net
    parts = fen.split()
    w, b = features(parts[0], mirror, bmap)
    us, them = (w, b) if parts[1] == "w" else (b, w)
    a0 = np.clip(ft_b + ft_w[us].sum(0), 0, QA)
    a1 = np.clip(ft_b + ft_w[them].sum(0), 0, QA)
    if isinstance(out_w, dict):
        ob = min(max((len(w) - 2) // 4, 0), ob_n - 1)
        parts_us, parts_them = [a0], [a1]
        if "th_w" in out_w:
            tw, tb = threat_features_py(parts[0], out_w["tvocab"])
            tus, tthem = (tw, tb) if parts[1] == "w" else (tb, tw)
            parts_us.append(np.clip(out_w["th_b"] + out_w["th_w"][tus].sum(0), 0, QA))
            parts_them.append(np.clip(out_w["th_b"] + out_w["th_w"][tthem].sum(0), 0, QA))
        if "l1_scale" in out_w:  # CSNW: int16 products and weights
            x = np.concatenate([(a[:len(a) // 2] * a[len(a) // 2:] + 64) >> 7 for a in parts_us + parts_them])
            dequant = float(np.float32(128 / (QA * QA * out_w["l1_scale"])))
        else:
            x = np.concatenate([(a[:len(a) // 2] * a[len(a) // 2:]) >> 9 for a in parts_us + parts_them])
            dequant = float(np.float32(1 / (127 * 64)))
        y1 = (out_w["l1"][ob] @ x) * dequant + out_w["l1_b"][ob]
        h1 = np.clip(y1[:15], 0, 1) ** 2
        h2 = np.clip(out_w["l2"][ob] @ h1 + out_w["l2_b"][ob], 0, 1) ** 2
        return float((y1[15] + out_w["l3_b"][ob] + h2 @ out_w["l3"][ob]) * SCALE)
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


def rounds(net):
    """Whether the engine rounds this network's output to the nearest centipawn (CSNW) instead of truncating it."""
    return isinstance(net[2], dict) and "l1_scale" in net[2]


def expected(ref, nearest=False):
    """The engine's integer for a reference: itself if an integer, else rounded half away from zero (nearest, as
    std::lround) or truncated toward zero."""
    if isinstance(ref, int):
        return ref
    return int(math.copysign(math.floor(abs(ref) + 0.5), ref)) if nearest else int(ref)


def agrees(engine, ref, nearest=False):
    """An integer reference must match exactly; a float one (the heads) must round or truncate to the engine's value,
    or lie within 0.001 of the boundary that the engine's float32 arithmetic may have crossed instead."""
    if isinstance(ref, int):
        return engine == ref
    frac = abs(ref - math.trunc(ref))
    near = abs(frac - 0.5) if nearest else min(frac, 1 - frac)
    return engine == expected(ref, nearest) or (near < 1e-3 and abs(engine - ref) < 1 + 1e-3)


def engine_evals(engine, net_path, fens):
    """The engine's "eval" of each FEN with the network loaded, or None after printing why not."""
    script = f"setoption name EvalFile value {net_path}\n"
    script += "".join(f"position fen {fen}\neval\n" for fen in fens) + "quit\n"
    out = subprocess.run([engine], input=script, capture_output=True, text=True, check=True).stdout.splitlines()
    loaded = [l for l in out if "network" in l]
    evals = [int(l.split()[1]) for l in out if l.startswith("eval ")]
    if f"info string loaded network {net_path}" not in loaded:
        print(f"engine did not confirm loading {net_path}: {loaded}")
        return None
    print(f"loaded {net_path}")
    if len(evals) != len(fens):
        print(f"expected {len(fens)} evals, parsed {len(evals)}; engine output starts: {out[:5]}")
        return None
    return evals


def read_fens(data, count, stride):
    fens = []
    with open(data) as f:
        for i, line in enumerate(f):
            if i % stride == 0:
                fens.append(line.split("|")[0].strip())
            if len(fens) >= count:
                break
    return fens


def main():
    net_path, engine, data = sys.argv[1:4]
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 200
    stride = int(sys.argv[5]) if len(sys.argv) > 5 else 997
    fens = read_fens(data, count, stride)
    if not fens or count < 1:
        raise ValueError("provide at least one position to check")
    net = load(net_path)
    evals = engine_evals(engine, net_path, fens)
    if evals is None:
        return 1
    refs = [reference(net, fen) for fen in fens]
    nearest = rounds(net)
    bad = [(fen, e, r) for fen, e, r in zip(fens, evals, refs) if not agrees(e, r, nearest)]
    print(f"{len(fens) - len(bad)}/{len(fens)} positions match")
    if isinstance(refs[0], float):
        edge = [(fen, e, r) for fen, e, r in zip(fens, evals, refs) if e != expected(r, nearest) and agrees(e, r, nearest)]
        print(f"  {len(fens) - len(bad) - len(edge)} equal to the {'rounded' if nearest else 'truncated'} reference, "
              f"{len(edge)} at a rounding boundary")
        for fen, e, r in edge[:3]:
            print(f"  boundary: {fen}: engine {e}, reference {r:.6f}")
    for fen, e, r in bad[:5]:
        print(f"  {fen}: engine {e}, reference {r}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
