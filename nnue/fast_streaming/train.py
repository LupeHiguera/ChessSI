"""Train ChessSI's NNUE on positions in the datagen text format.

    python train.py <data.txt>... <out.nnue> [--hidden 128] [--epochs 20] [--lambda 0.75] [--cache-dir dir]
                    [--aux-weight 0] [--future-plies 8] [--policy-weight 0] [--mirror]
    python train.py --shards <dir> <out.nnue> [same options] [--group 8] [--val-max N] [--resume]

With --shards, positions stream from binary shards on disk (made by shards.cpp and shards.py), so the
data can be far larger than RAM; see train_streaming. Train on shards that went through `shards.py
scatter`: on shards in file order, the --group shuffle keeps each game's positions close together, and
validation loss came out 0.0003 worse than in-memory training on the same data (0.00918 vs 0.00886 after
one epoch); scattered, 0.00891.

Network: (768 -> H) x 2 perspectives -> SCReLU -> 1, the usual first NNUE. Input features are
(piece colour relative to the perspective, piece type, square), with squares mirrored vertically for
Black's perspective. With --mirror, a perspective's squares are also mirrored left to right while its own
king stands on files e-h, so each side sees its king on files a-d only. The output, times SCALE, is
centipawns for the side to move.

--ft picks how the first layer is computed. dense (the default, needs CuPy) multiplies a one-hot
matrix by the weights; bag is torch's EmbeddingBag, the only path before 2026-11-25 and the slower
one. They are the same function: trained in float64 they export the same file. In float32 the order
of additions differs, so the two exports differ slightly and a printed loss can differ in its last
digit.

Loss: mean squared error between sigmoid(output) and a blend of sigmoid(score / SCALE) and the game
result, both from the side to move: target = lambda * score + (1 - lambda) * result. With
--aux-weight, a second head (training only, not exported) also learns the win probability
--future-plies later in the game. With --policy-weight, a third training-only head learns the
from and to squares of the move played (cross-entropy), where the next recorded position shows it.
With --teacher <net.nnue>, a training-only head learns that network's evaluation of each position
(self-distillation from an earlier ChessSI network), weighted by --teacher-weight.

Export (little-endian, see src/nnue.cpp): magic "CSNN" ("CSNM" with --mirror), hidden size (int32), feature
weights int16[768][H] and biases int16[H] scaled by QA, output weights int16[2H] scaled by QB, output bias
int32 scaled by QA * QB.
"""
import argparse
import functools
import glob
import hashlib
import os
import math
import random
import struct
from array import array
import time

import numpy as np
import torch

SCALE = 400
QA, QB = 255, 64
PIECES = {"P": 0, "N": 1, "B": 2, "R": 3, "Q": 4, "K": 5}
PAD = 768
THREAT_INPUTS = 60144  # full threat inputs (CSNF), as in src/nnue.cpp
MAX_THREATS = 96  # kept per perspective in training; the engine has no limit
THREAT_CLIP = 127 / 255  # threat rows are exported as int8 at scale QA


# Horizontally-mirrored king-bucket layouts, indexed by mirrored king square (rank * 4 + file_0..3).
# Ranks 1-2 hold the vast majority of middlegame king placements (castled short/long, corner, loft), so
# K=12 gives every square on ranks 1-2 its own bucket and splits ranks 3-4 and 5-8 into wing vs center.
KING_BUCKET_MAPS = {
    8: [
        0, 1, 2, 3,
        4, 4, 5, 5,
        6, 6, 6, 6,
        6, 6, 6, 6,
        7, 7, 7, 7,
        7, 7, 7, 7,
        7, 7, 7, 7,
        7, 7, 7, 7,
    ],
    12: [
        0, 1, 2, 3,
        4, 5, 6, 7,
        8, 8, 9, 9,
        8, 8, 9, 9,
        10, 10, 11, 11,
        10, 10, 11, 11,
        10, 10, 11, 11,
        10, 10, 11, 11,
    ],
    16: [
        0, 1, 2, 3,
        4, 5, 6, 7,
        8, 8, 9, 9,
        10, 10, 11, 11,
        12, 12, 13, 13,
        12, 12, 13, 13,
        14, 14, 15, 15,
        14, 14, 15, 15,
    ],
}


def king_bucket_for_sq(sq, bucket_map):
    """Bucket index for a perspective-relative king square (0..63, already rank-flipped for Black)."""
    ms = (sq ^ 7) if (sq & 4) else sq
    return bucket_map[(ms >> 3) * 4 + (ms & 3)]


def features(board_field, mirror=False, bucket_map=None):
    """Feature indices from White's and Black's perspective for one FEN board field; with mirror (or
    bucket_map), each perspective's squares are flipped left to right while its own king stands on files e-h."""
    use_mirror = mirror or (bucket_map is not None)
    pieces = []
    rank = 7
    file = 0
    for ch in board_field:
        if ch == "/":
            rank -= 1
            file = 0
        elif ch.isdigit():
            file += int(ch)
        else:
            pieces.append((ch.isupper(), PIECES[ch.upper()], rank * 8 + file))
            file += 1
    king_sq = {c: sq for c, pt, sq in pieces if pt == PIECES["K"]}
    flip_w = 7 if use_mirror and (king_sq[True] & 4) else 0
    flip_b = 7 if use_mirror and (king_sq[False] & 4) else 0
    off_w = king_bucket_for_sq(king_sq[True], bucket_map) * PAD if bucket_map is not None else 0
    off_b = king_bucket_for_sq(king_sq[False] ^ 56, bucket_map) * PAD if bucket_map is not None else 0
    white = [off_w + (0 if is_white else 384) + pt * 64 + (sq ^ flip_w) for is_white, pt, sq in pieces]
    black = [off_b + (0 if not is_white else 384) + pt * 64 + (sq ^ 56 ^ flip_b) for is_white, pt, sq in pieces]
    return white, black


# FLIP[f] is feature f seen from the other side: colours swap, squares mirror vertically. So one
# White-perspective list per position is enough; the Black one is FLIP applied to it.
FLIP = np.array([((f + 384) % 768) ^ 56 for f in range(PAD)] + [PAD], dtype=np.int64)


def mirror_files(f):
    """One perspective's feature lists (b, 32), flipped left to right (square ^ 7) in the rows where that
    perspective's own king, the one feature in [320, 384), stands on files e-h. Bit 2 of a feature is bit 2
    of its square, the high bit of the file."""
    king_east = ((f >= 5 * 64) & (f < 6 * 64) & ((f & 4) != 0)).any(1, keepdim=True)
    return torch.where(king_east & (f != PAD), f ^ 7, f)


def bucket_and_mirror(f, bucket_lut_t):
    """Mirror files when own king is on e-h and add king-bucket offset * 768; PAD becomes -1 (int32)."""
    is_king = (f >= 5 * 64) & (f < 6 * 64)
    ksq = (f * is_king).sum(1, keepdim=True) - 5 * 64
    flip = (ksq & 4) != 0
    msq = torch.where(flip, ksq ^ 7, ksq)
    idx32 = (msq >> 3) * 4 + (msq & 3)
    bucket = bucket_lut_t[idx32]
    valid = f != PAD
    fm = torch.where(flip & valid, f ^ 7, f)
    return torch.where(valid, bucket * PAD + fm, -1).to(torch.int32)


def views(feats_w, white, flip_t, mirror, bucket_lut_t=None):
    """The network's two inputs, side to move first, from White-perspective feature lists and whether White is
    to move (bool, b); see mirror_files / bucket_and_mirror."""
    feats_b = flip_t[feats_w]
    if bucket_lut_t is not None:
        feats_w = bucket_and_mirror(feats_w, bucket_lut_t)
        feats_b = bucket_and_mirror(feats_b, bucket_lut_t)
    elif mirror:
        feats_w, feats_b = mirror_files(feats_w), mirror_files(feats_b)
    wt = white.unsqueeze(1)
    return torch.where(wt, feats_w, feats_b), torch.where(wt, feats_b, feats_w)


def white_features(board_field):
    """White-perspective feature indices for one FEN board field (the Black ones are FLIP of these)."""
    out = []
    rank, file = 7, 0
    for ch in board_field:
        if ch == "/":
            rank -= 1
            file = 0
        elif ch.isdigit():
            file += int(ch)
        else:
            out.append((0 if ch.isupper() else 384) + PIECES[ch.upper()] * 64 + rank * 8 + file)
            file += 1
    return out


# Positions are kept in memory as an occupancy mask (one bit per square, a1 = bit 0) and a 4-bit
# piece code (feature // 64: 0-5 White, 6-11 Black) per occupied square in ascending square order,
# 24 bytes instead of the 64 of the padded feature list. decode() rebuilds that list exactly, in
# FEN order with PAD at the end, so training sees the same tensors.


def encode(feats, chunk=1 << 20):
    """(n, 32) White-perspective feature lists padded with PAD -> occupancy uint64[n], pieces uint8[n, 16]."""
    n = len(feats)
    occ, pcs = np.empty(n, dtype=np.uint64), np.empty((n, 16), dtype=np.uint8)
    for s in range(0, n, chunk):
        f = feats[s:s + chunk].astype(np.int64)
        valid = f != PAD
        sq = np.where(valid, f % 64, 64)
        order = np.argsort(sq, axis=1, kind="stable")
        sq, pc = np.take_along_axis(sq, order, 1), np.take_along_axis(np.where(valid, f // 64, 0), order, 1)
        bits = np.where(sq < 64, np.left_shift(np.uint64(1), np.minimum(sq, 63).astype(np.uint64)), np.uint64(0))
        occ[s:s + chunk] = np.bitwise_or.reduce(bits, axis=1)
        pcs[s:s + chunk] = (pc[:, 0::2] | (pc[:, 1::2] << 4)).astype(np.uint8)
    return occ, pcs


def decode(occ, pcs):
    """occupancy int64[b] (the uint64 bits) and pieces uint8[b, 16] (torch, same device) -> the
    (b, 32) feature lists encode() started from."""
    dev = occ.device
    asc = torch.arange(64, device=dev)
    bits = (occ.unsqueeze(1) >> asc) & 1
    nib = torch.stack((pcs & 15, pcs >> 4), 2).reshape(-1, 32).long()
    piece = torch.gather(nib, 1, (torch.cumsum(bits, 1) - 1).clamp(0, 31))
    # asc ^ 56 is FEN order, rank 8 first. Built on the device: a copy from host memory here made every
    # step wait for the GPU to finish all queued work.
    f = torch.where(bits.bool(), piece * 64 + asc, PAD)[:, asc ^ 56]
    order = torch.sort((f == PAD).to(torch.int8), dim=1, stable=True).indices[:, :32]
    return torch.gather(f, 1, order)


FIELDS = ("feats", "white", "scores", "results", "keys", "ply")
# Cache files are named <data file>.<fingerprint>.v<CACHE_VERSION>.<byte offset>.npz (see
# cache_stem). Version 2: deterministic position keys (version 1 used Python's hash(), which differs
# between processes, so duplicates in chunks cached by different runs were never found).
CACHE_VERSION = 2


def cache_stem(path, cache_dir):
    """Where one data file's parsed chunks are cached. The fingerprint hashes the file's first
    megabyte, which appending lines never changes. Without it, two data files with the same name (the
    20M-line pieces of different datagen files, say) shared cached chunks: the second file was read as
    the first one's positions plus whatever followed at the first one's length."""
    with open(path, "rb") as f:
        tag = hashlib.blake2b(f.read(1 << 20), digest_size=6).hexdigest()
    return os.path.join(cache_dir, f"{os.path.basename(path)}.{tag}.v{CACHE_VERSION}")


def position_key(fields):
    """64-bit key of a position from its first four FEN fields (board, side, castling, en passant;
    not the move counters). The same in every process, unlike Python's hash()."""
    digest = hashlib.blake2b(fields.encode(), digest_size=8).digest()
    return int.from_bytes(digest, "little") & 0x7FFFFFFFFFFFFFFF


def parse_lines(lines):
    """Raw arrays (no deduplication) for datagen text lines; returns them and the malformed count."""
    feats, white, scores, results, keys, ply = array("h"), array("b"), array("f"), array("f"), array("q"), array("h")
    bad = 0
    for line in lines:
        try:
            fen, score, result = (x.strip() for x in line.split("|")[:3])  # a 4th field, the static eval, is unused
            parts = fen.split()
            w = white_features(parts[0])
            cp, res = int(score), float(result)
            p = 2 * (int(parts[5]) - 1) + (parts[1] == "b")
        except (ValueError, KeyError, IndexError):
            bad += 1  # e.g. a line cut short by stopping datagen
            continue
        keys.append(position_key(" ".join(parts[:4])))  # ignore move counters
        feats.extend(w + [PAD] * (32 - len(w)))
        white.append(parts[1] == "w")
        scores.append(cp)
        results.append(res)
        ply.append(min(p, 4095))
    out = {"feats": np.frombuffer(feats, dtype=np.int16).reshape(-1, 32), "white": np.frombuffer(white, dtype=np.int8),
           "scores": np.frombuffer(scores, dtype=np.float32), "results": np.frombuffer(results, dtype=np.float32),
           "keys": np.frombuffer(keys, dtype=np.int64), "ply": np.frombuffer(ply, dtype=np.int16)}
    return out, bad


def forget_pages(path):
    """Asks the OS to drop a file's pages from its cache once read. Under WSL the page cache is RAM
    that Windows does not get back, and a training run reads its data cache, hundreds of GB, once."""
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)
    except (AttributeError, OSError):
        pass


def load_file(path, cache_dir, frozen=False, fields=FIELDS):
    """Raw arrays for one file, only `fields` of them. With cache_dir, each parsed byte range is kept
    as an .npz and only lines appended since the last run are parsed (datagen files grow while it
    runs). frozen: use only what is cached, so runs compared with each other see the same data."""
    chunks, start = [], 0
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
        stem = cache_stem(path, cache_dir)
        while os.path.exists(f"{stem}.{start}.npz"):
            with np.load(f"{stem}.{start}.npz") as z:
                chunks.append({k: z[k] for k in fields})
                end = int(z["end"])
            forget_pages(f"{stem}.{start}.npz")
            start = end
    if frozen:  # files with nothing cached yet are left out
        return {k: np.concatenate([c[k] for c in chunks]) for k in fields} if chunks else None
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read()
    forget_pages(path)
    end = start + data.rfind(b"\n") + 1  # only complete lines
    if end > start:
        chunk, bad = parse_lines(data[:end - start].decode().splitlines())
        if bad:
            print(f"{path}: skipped {bad} malformed lines")
        if cache_dir:
            np.savez(f"{stem}.{start}.npz", end=end, **chunk)
        chunks.append({k: chunk[k] for k in fields})
    return {k: np.concatenate([c[k] for c in chunks]) for k in fields} if chunks else None


def count_games(game):
    """Distinct game numbers in a non-decreasing array (the games with a position kept)."""
    return int(len(game) > 0) + int(np.count_nonzero(game[1:] != game[:-1]))


def per_file(d, game_base, future_plies):
    """Game numbers (from game_base), the win probability future_plies later and each game's stable
    key, for one file's raw arrays. Games never span files, so this is the same per file as over
    all of them at once."""
    n = len(d["ply"])
    ply = d["ply"].astype(np.int64)
    new_game = np.ones(n, dtype=bool)
    new_game[1:] = (ply[1:] <= ply[:-1]) | (d["results"][1:] != d["results"][:-1])
    game = game_base + np.cumsum(new_game) - 1
    # Win probability future_plies later: the first recorded position at least that far ahead.
    order_key = game * 4096 + ply
    j = np.searchsorted(order_key, order_key + future_plies)
    jc = np.minimum(j, n - 1)
    valid = (j < n) & (game[jc] == game)
    future = np.where(valid, 1 / (1 + np.exp(-d["scores"][jc] / SCALE)), d["results"]).astype(np.float32)
    # A stable identity for each game, for the validation split: the key of its first recorded
    # position. Unlike the game number, it does not change when files grow or are added.
    starts = np.flatnonzero(np.r_[True, game[1:] != game[:-1]])
    gkey = d["keys"][starts][game - game[0]]
    return game, future, gkey


def first_occurrences(keys, parts=8):
    """np.unique(keys, return_index=True)[1], sorted: the index of each key's first occurrence. Equal
    keys share their top bits, so the keys are split into `parts` ranges by those bits and each range
    is deduplicated alone, which needs a fraction of the memory of one np.unique over everything."""
    shift = np.uint64(64 - int(math.log2(parts)))
    top = (keys.view(np.uint64) >> shift).astype(np.uint8)
    firsts = []
    for part in range(parts):
        idx = np.flatnonzero(top == part)
        _, f = np.unique(keys[idx], return_index=True)
        firsts.append(idx[f])
    del top
    first = np.concatenate(firsts)
    first.sort()
    return first


def load(paths, cache_dir=None, future_plies=8, frozen=False, moves=False):
    """Unique positions from datagen text files: White-perspective features int16[n, 32] padded
    with PAD, side to move (1 for White), White-relative score and result, a game number, and the
    White-relative win probability `future_plies` later in the same game (the game result if it
    ends first). With `moves`, also the played move's squares (see played_moves), which takes
    several minutes on tens of millions of positions. Games are contiguous in each file; a new one
    starts where the ply goes back or the result changes.

    With a cache, the files are read twice so the memory peak stays near one copy of the result:
    first everything but the features, to find the unique positions, then the features of the
    positions kept, one file at a time. Without one, or with `moves`, everything is loaded at once."""
    if moves or not cache_dir:
        return load_at_once(paths, cache_dir, future_plies, frozen, moves)
    small, used, game_base = [], [], 0
    for path in paths:
        d = load_file(path, cache_dir, frozen, fields=("keys", "white", "scores", "results", "ply"))
        if d is None:
            continue
        game, future, gkey = per_file(d, game_base, future_plies)
        game_base = int(game[-1]) + 1
        small.append({"keys": d["keys"], "white": d["white"], "scores": d["scores"], "results": d["results"],
                      "game": game.astype(np.int32), "future": future, "is_val": gkey % 50 == 0})
        used.append((path, len(game)))
        del d, game, gkey  # the features are read again below, file by file
    d = {k: np.concatenate([p.pop(k) for p in small]) for k in ("keys", "white", "scores", "results", "game", "future", "is_val")}
    first = first_occurrences(d.pop("keys")).astype(np.int32)  # 32 bits hold up to 2^31 positions
    out = {k: d.pop(k)[first] for k in ("white", "scores", "results", "future", "is_val")}
    out["ngames"] = count_games(d.pop("game")[first])

    # Every file is cached by now, so frozen reads return exactly what was just used. The kept
    # positions are stored compactly (see encode) as each file is read.
    occ, pcs = np.empty(len(first), dtype=np.uint64), np.empty((len(first), 16), dtype=np.uint8)
    offset = filled = 0
    for path, n in used:
        f = load_file(path, cache_dir, frozen=True, fields=("feats",))["feats"]
        if len(f) != n:
            raise RuntimeError(f"{path} changed while loading ({n} then {len(f)} positions)")
        lo, hi = np.searchsorted(first, (offset, offset + n))
        for s in range(lo, hi, 1 << 22):  # the kept rows' features, 4M at a time
            e = min(s + (1 << 22), hi)
            occ[filled + s - lo:filled + e - lo], pcs[filled + s - lo:filled + e - lo] = encode(f[first[s:e] - offset])
        del f
        filled, offset = filled + hi - lo, offset + n
    out["occ"], out["pcs"] = occ, pcs
    return out


def load_at_once(paths, cache_dir=None, future_plies=8, frozen=False, moves=False):
    """load() with every file in memory at once; peaks at about twice the raw data."""
    parts, game_base = [], 0
    for path in paths:
        d = load_file(path, cache_dir, frozen)
        if d is None:
            continue
        d["game"], d["future"], d["gkey"] = per_file(d, game_base, future_plies)
        game_base = int(d["game"][-1]) + 1
        parts.append(d)
    d = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}

    first = first_occurrences(d["keys"]).astype(np.int32)
    out = {"feats": d["feats"][first], "white": d["white"][first], "scores": d["scores"][first],
           "results": d["results"][first], "future": d["future"][first], "is_val": d["gkey"][first] % 50 == 0,
           "ngames": count_games(d["game"][first])}
    if moves:
        pfrom, pto = played_moves(d)
        out["pfrom"], out["pto"] = pfrom[first], pto[first]
    return out


def played_moves(d, chunk=1 << 18):
    """From and to squares of the move played in each position, from the side to move's view
    (mirrored for Black, as the network sees the board), or -1 where the next recorded position is
    not the very next ply. Datagen plays the search's best move, so this is the move it chose. The
    move is the difference between the two positions: the mover's piece that left a square and the
    one that arrived (the king's, when castling moves a rook too)."""
    n = len(d["ply"])
    ply = d["ply"].astype(np.int64)
    valid = np.zeros(n, dtype=bool)
    valid[:-1] = (d["game"][1:] == d["game"][:-1]) & (ply[1:] == ply[:-1] + 1)
    nxt = np.minimum(np.arange(1, n + 1), n - 1)
    pfrom, pto = np.full(n, -1, dtype=np.int8), np.full(n, -1, dtype=np.int8)

    def moved(x, y, mover):
        # Squares of the mover's pieces in x that are not in y; the highest piece type wins.
        gone = (x != PAD) & ((x // 384) == mover) & ~(x[:, :, None] == y[:, None, :]).any(2)
        rank = np.where(gone, (x % 384) // 64, -1)
        sq = x[np.arange(len(x)), rank.argmax(1)] % 64
        return np.where(rank.max(1) >= 0, sq, -1)

    for s in range(0, n, chunk):
        e = min(s + chunk, n)
        a, b = d["feats"][s:e].astype(np.int32), d["feats"][nxt[s:e]].astype(np.int32)
        white = d["white"][s:e] == 1
        mover = np.where(white, 0, 1)[:, None]
        f, t = moved(a, b, mover), moved(b, a, mover)
        ok = valid[s:e] & (f >= 0) & (t >= 0)
        flip = np.where(white, 0, 56)
        pfrom[s:e] = np.where(ok, f ^ flip, -1)
        pto[s:e] = np.where(ok, t ^ flip, -1)
    return pfrom, pto


def teacher_predictions(path, inputs, n, dev, data_dev, chunk=1 << 18):
    """Win probability, from the side to move's view, that an exported one-bucket network gives
    each of the n positions (`inputs` maps position indices on data_dev, and whether to mirror, to
    feature tensors on dev, as in main), kept on data_dev. The weights are dequantised back to floats,
    so this matches the engine's eval up to rounding."""
    with open(path, "rb") as f:
        magic = f.read(4)
        assert magic in (b"CSNN", b"CSNM"), "the teacher must be a one-bucket (CSNN or CSNM) network"
        (h,) = struct.unpack("<i", f.read(4))
        ft_w = np.frombuffer(f.read(PAD * h * 2), dtype="<i2").reshape(PAD, h)
        ft_b = np.frombuffer(f.read(h * 2), dtype="<i2")
        out_w = np.frombuffer(f.read(2 * h * 2), dtype="<i2")
        (out_b,) = struct.unpack("<i", f.read(4))
    w = torch.zeros(PAD + 1, h, device=dev)  # the PAD row stays zero
    w[:PAD] = torch.from_numpy(ft_w.astype(np.float32)).to(dev) / QA
    b = torch.from_numpy(ft_b.astype(np.float32)).to(dev) / QA
    ow = torch.from_numpy(out_w.astype(np.float32)).to(dev) / QB
    out = torch.empty(n, device=data_dev)
    with torch.no_grad():
        for s in range(0, n, chunk):
            idx = torch.arange(s, min(s + chunk, n), device=data_dev)
            stm, nstm = inputs(idx, magic == b"CSNM")
            a = torch.clamp(torch.nn.functional.embedding_bag(stm, w, mode="sum") + b, 0, 1) ** 2
            c = torch.clamp(torch.nn.functional.embedding_bag(nstm, w, mode="sum") + b, 0, 1) ** 2
            out[s:s + len(idx)] = torch.sigmoid(a @ ow[:h] + c @ ow[h:] + out_b / (QA * QB)).to(data_dev)
    return out


@functools.cache
def screlu_kernels():
    import cupy  # only the dense path needs it, so the CPU tools that import this file do not
    return (cupy.asarray,
            cupy.ElementwiseKernel("T a", "T x", "T c = min(max(a, (T)0), (T)1); x = c * c", "screlu"),
            cupy.ElementwiseKernel("T g, T a", "T d", "d = a >= (T)0 && a <= (T)1 ? g * ((T)2 * a) : (T)0", "screlu_grad"))


@functools.cache
def fast_nnue_module():
    """Optimized CUDA kernels for CSNK/CSNO training:
      - decode_views_kernel: 1-kernel bitboard decode + horizontal mirror + king bucket + output bucket
        (replaces ~25 PyTorch kernels including torch.sort and cumsum).
      - clip_factorized_kernel: zero-allocation in-place float4 clip of base_ft + bucket_ft.
      - sparse_ft_fwd_v2 / bwd_v2 & sparse_ft_pw_fwd_v2 / bwd_v2:
        * float4 vectorized 128-bit weight loads and activation stores
        * FP16 pre-activation storage via inline PTX cvt.rn.f16.f32 (cuts pre_out HBM traffic 50%)
        * 4 rows/block forward (amortizes bias loads) and 16 rows/block backward (cuts global
          grad_bias atomicAdd contention by 16x via register accumulation)
        * early skip when all 4 units in a float4 lane have zero gradient
    """
    import cupy
    code = r"""
    __device__ __forceinline__ unsigned short f32_to_f16(float x) {
        unsigned short h;
        asm("cvt.rn.f16.f32 %0, %1;" : "=h"(h) : "f"(x));
        return h;
    }
    __device__ __forceinline__ float f16_to_f32(unsigned short h) {
        float x;
        asm("cvt.f32.f16 %0, %1;" : "=f"(x) : "h"(h));
        return x;
    }
    __device__ __forceinline__ uint2 pack4_f16(float a, float b, float c, float d) {
        unsigned short h0 = f32_to_f16(fminf(fmaxf(a, -2.0f), 2.0f));
        unsigned short h1 = f32_to_f16(fminf(fmaxf(b, -2.0f), 2.0f));
        unsigned short h2 = f32_to_f16(fminf(fmaxf(c, -2.0f), 2.0f));
        unsigned short h3 = f32_to_f16(fminf(fmaxf(d, -2.0f), 2.0f));
        return make_uint2((unsigned)h0 | ((unsigned)h1 << 16), (unsigned)h2 | ((unsigned)h3 << 16));
    }

    extern "C" {

    __global__ void decode_views_kernel(
        const unsigned long long* __restrict__ occ,
        const unsigned char* __restrict__ pcs,
        const unsigned char* __restrict__ white,
        const int* __restrict__ bucket_lut,
        int* __restrict__ out_feats,
        long long* __restrict__ out_ob,
        int N, int use_mirror, int use_kb, int out_buckets
    ) {
        int row = blockIdx.x * blockDim.x + threadIdx.x;
        if (row >= N) return;
        unsigned long long b = occ[row];
        const unsigned char* pr = pcs + (size_t)row * 16;
        unsigned char sqs[32];
        unsigned char pvs[32];
        int wk = 0, bk = 0, cnt = 0;
        while (b && cnt < 32) {
            int sq = __ffsll(b) - 1;
            b &= b - 1;
            unsigned char byte = pr[cnt >> 1];
            unsigned char pc = (cnt & 1) ? (byte >> 4) : (byte & 15);
            sqs[cnt] = (unsigned char)sq;
            pvs[cnt] = pc;
            if (pc == 5) wk = sq;
            else if (pc == 11) bk = sq;
            ++cnt;
        }
        int flip_w = (use_mirror && (wk & 4)) ? 7 : 0;
        int bk_rel = bk ^ 56;
        int flip_b = (use_mirror && (bk_rel & 4)) ? 7 : 0;
        int off_w = 0, off_b = 0;
        if (use_kb) {
            int mwk = wk ^ flip_w;
            int mbk = bk_rel ^ flip_b;
            off_w = bucket_lut[(mwk >> 3) * 4 + (mwk & 3)] * 768;
            off_b = bucket_lut[(mbk >> 3) * 4 + (mbk & 3)] * 768;
        }
        int is_w = white[row] != 0;
        int* stm_row  = out_feats + (size_t)row * 32;
        int* nstm_row = out_feats + (size_t)(row + N) * 32;
        int* w_dst = is_w ? stm_row : nstm_row;
        int* b_dst = is_w ? nstm_row : stm_row;
        for (int i = 0; i < cnt; ++i) {
            int sq = sqs[i];
            int pc = pvs[i];
            w_dst[i] = off_w + pc * 64 + (sq ^ flip_w);
            int bpc = (pc < 6) ? (pc + 6) : (pc - 6);
            b_dst[i] = off_b + bpc * 64 + ((sq ^ 56) ^ flip_b);
        }
        for (int i = cnt; i < 32; ++i) {
            w_dst[i] = -1;
            b_dst[i] = -1;
        }
        if (out_ob != nullptr) {
            int ob = (cnt - 2) / 4;
            if (ob < 0) ob = 0;
            if (ob >= out_buckets) ob = out_buckets - 1;
            out_ob[row] = (long long)ob;
        }
    }

    __global__ void clip_factorized_kernel(
        float* __restrict__ base_ft,
        float* __restrict__ bucket_ft,
        int K, int PAD_H4, float lim
    ) {
        int idx4 = blockIdx.x * blockDim.x + threadIdx.x;
        if (idx4 >= PAD_H4) return;
        float4* bptr = (float4*)base_ft;
        float4 b = bptr[idx4];
        b.x = fminf(fmaxf(b.x, -lim), lim);
        b.y = fminf(fmaxf(b.y, -lim), lim);
        b.z = fminf(fmaxf(b.z, -lim), lim);
        b.w = fminf(fmaxf(b.w, -lim), lim);
        bptr[idx4] = b;
        for (int k = 0; k < K; ++k) {
            float4* kptr = ((float4*)bucket_ft) + (size_t)k * PAD_H4 + idx4;
            float4 r = *kptr;
            r.x = fminf(fmaxf(r.x + b.x, -lim), lim) - b.x;
            r.y = fminf(fmaxf(r.y + b.y, -lim), lim) - b.y;
            r.z = fminf(fmaxf(r.z + b.z, -lim), lim) - b.z;
            r.w = fminf(fmaxf(r.w + b.w, -lim), lim) - b.w;
            *kptr = r;
        }
    }

    __global__ void sparse_ft_fwd_v2(
        const int* __restrict__ feats,
        const float4* __restrict__ weight4,
        const float4* __restrict__ bias4,
        uint2* __restrict__ pre_out,
        float4* __restrict__ act_out,
        int N, int H4
    ) {
        __shared__ int s_feat[4 * 32];
        int row0 = blockIdx.x * 4;
        int rows = min(4, N - row0);
        int tid = threadIdx.x;
        int h4 = blockIdx.y * blockDim.x + tid;
        if (tid < rows * 32) s_feat[tid] = feats[(size_t)row0 * 32 + tid];
        __syncthreads();
        if (h4 >= H4) return;
        float4 b4 = bias4[h4];
        for (int r = 0; r < rows; ++r) {
            float4 acc = b4;
            const int* rf = s_feat + r * 32;
            #pragma unroll 4
            for (int i = 0; i < 32; ++i) {
                int idx = rf[i];
                if (idx < 0) break;
                float4 w = weight4[(size_t)idx * H4 + h4];
                acc.x += w.x; acc.y += w.y; acc.z += w.z; acc.w += w.w;
            }
            size_t out_idx = (size_t)(row0 + r) * H4 + h4;
            pre_out[out_idx] = pack4_f16(acc.x, acc.y, acc.z, acc.w);
            float cx = fminf(fmaxf(acc.x, 0.0f), 1.0f);
            float cy = fminf(fmaxf(acc.y, 0.0f), 1.0f);
            float cz = fminf(fmaxf(acc.z, 0.0f), 1.0f);
            float cw = fminf(fmaxf(acc.w, 0.0f), 1.0f);
            act_out[out_idx] = make_float4(cx * cx, cy * cy, cz * cz, cw * cw);
        }
    }

    __global__ void sparse_ft_bwd_v2(
        const int* __restrict__ feats,
        const uint2* __restrict__ pre_out,
        const float4* __restrict__ grad_act,
        float* __restrict__ grad_weight,
        float* __restrict__ grad_bias,
        int N, int H
    ) {
        __shared__ int s_feat[16 * 32];
        int row0 = blockIdx.x * 16;
        int rows = min(16, N - row0);
        int tid = threadIdx.x;
        int H4 = H >> 2;
        int h4 = blockIdx.y * blockDim.x + tid;
        for (int i = tid; i < rows * 32; i += blockDim.x)
            s_feat[i] = feats[(size_t)row0 * 32 + i];
        __syncthreads();
        if (h4 >= H4) return;
        int h = h4 << 2;
        float gb0 = 0.0f, gb1 = 0.0f, gb2 = 0.0f, gb3 = 0.0f;
        for (int r = 0; r < rows; ++r) {
            size_t pos_idx = (size_t)(row0 + r) * H4 + h4;
            uint2 p = pre_out[pos_idx];
            float a0 = f16_to_f32((unsigned short)(p.x & 0xFFFFu));
            float a1 = f16_to_f32((unsigned short)(p.x >> 16));
            float a2 = f16_to_f32((unsigned short)(p.y & 0xFFFFu));
            float a3 = f16_to_f32((unsigned short)(p.y >> 16));
            float4 ga = grad_act[pos_idx];
            float g0 = (a0 > 0.0f && a0 < 1.0f) ? (ga.x * (2.0f * a0)) : 0.0f;
            float g1 = (a1 > 0.0f && a1 < 1.0f) ? (ga.y * (2.0f * a1)) : 0.0f;
            float g2 = (a2 > 0.0f && a2 < 1.0f) ? (ga.z * (2.0f * a2)) : 0.0f;
            float g3 = (a3 > 0.0f && a3 < 1.0f) ? (ga.w * (2.0f * a3)) : 0.0f;
            if (g0 == 0.0f && g1 == 0.0f && g2 == 0.0f && g3 == 0.0f) continue;
            gb0 += g0; gb1 += g1; gb2 += g2; gb3 += g3;
            const int* rf = s_feat + r * 32;
            #pragma unroll 4
            for (int i = 0; i < 32; ++i) {
                int idx = rf[i];
                if (idx < 0) break;
                float* gw = grad_weight + (size_t)idx * H + h;
                if (g0 != 0.0f) atomicAdd(gw + 0, g0);
                if (g1 != 0.0f) atomicAdd(gw + 1, g1);
                if (g2 != 0.0f) atomicAdd(gw + 2, g2);
                if (g3 != 0.0f) atomicAdd(gw + 3, g3);
            }
        }
        if (gb0 != 0.0f) atomicAdd(grad_bias + h + 0, gb0);
        if (gb1 != 0.0f) atomicAdd(grad_bias + h + 1, gb1);
        if (gb2 != 0.0f) atomicAdd(grad_bias + h + 2, gb2);
        if (gb3 != 0.0f) atomicAdd(grad_bias + h + 3, gb3);
    }

    __global__ void sparse_ft_pw_fwd_v2(
        const int* __restrict__ feats,
        const float4* __restrict__ weight4,
        const float4* __restrict__ bias4,
        uint2* __restrict__ pre_out,
        float4* __restrict__ act_out,
        int N, int H4, int pitch4, int offset4
    ) {
        __shared__ int s_feat[4 * 32];
        int row0 = blockIdx.x * 4;
        int rows = min(4, N - row0);
        int tid = threadIdx.x;
        int halfH4 = H4 >> 1;
        int h4 = blockIdx.y * blockDim.x + tid;
        if (tid < rows * 32) s_feat[tid] = feats[(size_t)row0 * 32 + tid];
        __syncthreads();
        if (h4 >= halfH4) return;
        float4 b0 = bias4[h4];
        float4 b1 = bias4[h4 + halfH4];
        for (int r = 0; r < rows; ++r) {
            float4 a0 = b0, a1 = b1;
            const int* rf = s_feat + r * 32;
            #pragma unroll 4
            for (int i = 0; i < 32; ++i) {
                int idx = rf[i];
                if (idx < 0) break;
                const float4* wrow = weight4 + (size_t)idx * H4;
                float4 w0 = wrow[h4];
                float4 w1 = wrow[h4 + halfH4];
                a0.x += w0.x; a0.y += w0.y; a0.z += w0.z; a0.w += w0.w;
                a1.x += w1.x; a1.y += w1.y; a1.z += w1.z; a1.w += w1.w;
            }
            size_t prow = (size_t)(row0 + r) * H4;
            pre_out[prow + h4]          = pack4_f16(a0.x, a0.y, a0.z, a0.w);
            pre_out[prow + h4 + halfH4] = pack4_f16(a1.x, a1.y, a1.z, a1.w);
            float c0x = fminf(fmaxf(a0.x, 0.0f), 1.0f), c1x = fminf(fmaxf(a1.x, 0.0f), 1.0f);
            float c0y = fminf(fmaxf(a0.y, 0.0f), 1.0f), c1y = fminf(fmaxf(a1.y, 0.0f), 1.0f);
            float c0z = fminf(fmaxf(a0.z, 0.0f), 1.0f), c1z = fminf(fmaxf(a1.z, 0.0f), 1.0f);
            float c0w = fminf(fmaxf(a0.w, 0.0f), 1.0f), c1w = fminf(fmaxf(a1.w, 0.0f), 1.0f);
            act_out[(size_t)(row0 + r) * pitch4 + offset4 + h4] = make_float4(c0x * c1x, c0y * c1y, c0z * c1z, c0w * c1w);
        }
    }

    __global__ void sparse_ft_pw_bwd_v2(
        const int* __restrict__ feats,
        const uint2* __restrict__ pre_out,
        const float4* __restrict__ grad_act,
        float* __restrict__ grad_weight,
        float* __restrict__ grad_bias,
        int N, int H, int pitch4, int offset4
    ) {
        __shared__ int s_feat[16 * 32];
        int row0 = blockIdx.x * 16;
        int rows = min(16, N - row0);
        int tid = threadIdx.x;
        int halfH = H >> 1;
        int H4 = H >> 2;
        int halfH4 = halfH >> 2;
        int h4 = blockIdx.y * blockDim.x + tid;
        for (int i = tid; i < rows * 32; i += blockDim.x)
            s_feat[i] = feats[(size_t)row0 * 32 + i];
        __syncthreads();
        if (h4 >= halfH4) return;
        int h = h4 << 2;
        float gb00 = 0.0f, gb01 = 0.0f, gb02 = 0.0f, gb03 = 0.0f;
        float gb10 = 0.0f, gb11 = 0.0f, gb12 = 0.0f, gb13 = 0.0f;
        for (int r = 0; r < rows; ++r) {
            size_t prow = (size_t)(row0 + r) * H4;
            uint2 p0 = pre_out[prow + h4];
            uint2 p1 = pre_out[prow + h4 + halfH4];
            float a00 = f16_to_f32((unsigned short)(p0.x & 0xFFFFu));
            float a01 = f16_to_f32((unsigned short)(p0.x >> 16));
            float a02 = f16_to_f32((unsigned short)(p0.y & 0xFFFFu));
            float a03 = f16_to_f32((unsigned short)(p0.y >> 16));
            float a10 = f16_to_f32((unsigned short)(p1.x & 0xFFFFu));
            float a11 = f16_to_f32((unsigned short)(p1.x >> 16));
            float a12 = f16_to_f32((unsigned short)(p1.y & 0xFFFFu));
            float a13 = f16_to_f32((unsigned short)(p1.y >> 16));
            float4 ga = grad_act[(size_t)(row0 + r) * pitch4 + offset4 + h4];
            float g00 = (a00 > 0.0f && a00 < 1.0f) ? (ga.x * fminf(fmaxf(a10, 0.0f), 1.0f)) : 0.0f;
            float g01 = (a01 > 0.0f && a01 < 1.0f) ? (ga.y * fminf(fmaxf(a11, 0.0f), 1.0f)) : 0.0f;
            float g02 = (a02 > 0.0f && a02 < 1.0f) ? (ga.z * fminf(fmaxf(a12, 0.0f), 1.0f)) : 0.0f;
            float g03 = (a03 > 0.0f && a03 < 1.0f) ? (ga.w * fminf(fmaxf(a13, 0.0f), 1.0f)) : 0.0f;
            float g10 = (a10 > 0.0f && a10 < 1.0f) ? (ga.x * fminf(fmaxf(a00, 0.0f), 1.0f)) : 0.0f;
            float g11 = (a11 > 0.0f && a11 < 1.0f) ? (ga.y * fminf(fmaxf(a01, 0.0f), 1.0f)) : 0.0f;
            float g12 = (a12 > 0.0f && a12 < 1.0f) ? (ga.z * fminf(fmaxf(a02, 0.0f), 1.0f)) : 0.0f;
            float g13 = (a13 > 0.0f && a13 < 1.0f) ? (ga.w * fminf(fmaxf(a03, 0.0f), 1.0f)) : 0.0f;
            if (g00 == 0.0f && g01 == 0.0f && g02 == 0.0f && g03 == 0.0f &&
                g10 == 0.0f && g11 == 0.0f && g12 == 0.0f && g13 == 0.0f) continue;
            gb00 += g00; gb01 += g01; gb02 += g02; gb03 += g03;
            gb10 += g10; gb11 += g11; gb12 += g12; gb13 += g13;
            const int* rf = s_feat + r * 32;
            #pragma unroll 4
            for (int i = 0; i < 32; ++i) {
                int idx = rf[i];
                if (idx < 0) break;
                float* gw = grad_weight + (size_t)idx * H + h;
                if (g00 != 0.0f) atomicAdd(gw + 0, g00);
                if (g01 != 0.0f) atomicAdd(gw + 1, g01);
                if (g02 != 0.0f) atomicAdd(gw + 2, g02);
                if (g03 != 0.0f) atomicAdd(gw + 3, g03);
                if (g10 != 0.0f) atomicAdd(gw + halfH + 0, g10);
                if (g11 != 0.0f) atomicAdd(gw + halfH + 1, g11);
                if (g12 != 0.0f) atomicAdd(gw + halfH + 2, g12);
                if (g13 != 0.0f) atomicAdd(gw + halfH + 3, g13);
            }
        }
        if (gb00 != 0.0f) atomicAdd(grad_bias + h + 0, gb00);
        if (gb01 != 0.0f) atomicAdd(grad_bias + h + 1, gb01);
        if (gb02 != 0.0f) atomicAdd(grad_bias + h + 2, gb02);
        if (gb03 != 0.0f) atomicAdd(grad_bias + h + 3, gb03);
        if (gb10 != 0.0f) atomicAdd(grad_bias + h + halfH + 0, gb10);
        if (gb11 != 0.0f) atomicAdd(grad_bias + h + halfH + 1, gb11);
        if (gb12 != 0.0f) atomicAdd(grad_bias + h + halfH + 2, gb12);
        if (gb13 != 0.0f) atomicAdd(grad_bias + h + halfH + 3, gb13);
    }

    __device__ __forceinline__ unsigned long long d_knight_att(int sq) {
        unsigned long long b = 1ULL << sq;
        const unsigned long long notA  = 0xfefefefefefefefeULL;
        const unsigned long long notAB = 0xfcfcfcfcfcfcfcfcULL;
        const unsigned long long notH  = 0x7f7f7f7f7f7f7f7fULL;
        const unsigned long long notGH = 0x3f3f3f3f3f3f3f3fULL;
        return ((b & notA)  << 15) | ((b & notH)  << 17)
             | ((b & notAB) << 6)  | ((b & notGH) << 10)
             | ((b & notH)  >> 15) | ((b & notA)  >> 17)
             | ((b & notGH) >> 6)  | ((b & notAB) >> 10);
    }

    __device__ __forceinline__ unsigned long long d_king_att(int sq) {
        unsigned long long b = 1ULL << sq;
        const unsigned long long notA = 0xfefefefefefefefeULL;
        const unsigned long long notH = 0x7f7f7f7f7f7f7f7fULL;
        unsigned long long r = ((b & notA) >> 1) | ((b & notH) << 1);
        unsigned long long u = b | r;
        return r | (u << 8) | (u >> 8);
    }

    __device__ __forceinline__ unsigned long long d_ray_att(int sq, unsigned long long occ, int df, int dr) {
        unsigned long long a = 0;
        int f = (sq & 7) + df;
        int r = (sq >> 3) + dr;
        while (f >= 0 && f < 8 && r >= 0 && r < 8) {
            unsigned long long bit = 1ULL << ((r << 3) | f);
            a |= bit;
            if (occ & bit) break;
            f += df;
            r += dr;
        }
        return a;
    }

    __global__ void decode_threats_kernel(
        const unsigned long long* __restrict__ occ_arr,
        const unsigned char* __restrict__ pcs_arr,
        const unsigned char* __restrict__ white_arr,
        int* __restrict__ out_tfeats,
        int N, int nChan
    ) {
        int row = blockIdx.x * blockDim.x + threadIdx.x;
        if (row >= N) return;
        unsigned long long occ = occ_arr[row];
        const unsigned char* pr = pcs_arr + (size_t)row * 16;
        unsigned long long bb_color[2] = {0ULL, 0ULL};
        unsigned long long wp = 0ULL, bp = 0ULL;
        unsigned long long wr = 0ULL, br = 0ULL, wq = 0ULL, bq = 0ULL;
        unsigned long long minorAtt[2] = {0ULL, 0ULL};
        unsigned long long rookAtt[2] = {0ULL, 0ULL};
        unsigned long long majorAtt[2] = {0ULL, 0ULL};
        unsigned long long kingAtt[2] = {0ULL, 0ULL};
        unsigned char pt_on_sq[64];
        int wk = 0, bk = 0, cnt = 0;
        unsigned long long b = occ;
        while (b && cnt < 32) {
            int sq = __ffsll(b) - 1;
            b &= b - 1;
            unsigned char byte = pr[cnt >> 1];
            unsigned char pc = (cnt & 1) ? (byte >> 4) : (byte & 15);
            int c = (pc >= 6) ? 1 : 0;
            int pt = c ? (pc - 6) : pc;
            pt_on_sq[sq] = (unsigned char)pt;
            unsigned long long bit = 1ULL << sq;
            bb_color[c] |= bit;
            if (pt == 0) {
                if (c == 0) wp |= bit; else bp |= bit;
            } else if (pt == 1) {
                minorAtt[c] |= d_knight_att(sq);
            } else if (pt == 2) {
                minorAtt[c] |= d_ray_att(sq, occ, 1, 1) | d_ray_att(sq, occ, -1, 1)
                             | d_ray_att(sq, occ, 1, -1) | d_ray_att(sq, occ, -1, -1);
            } else if (pt == 3) {
                if (c == 0) wr |= bit; else br |= bit;
                unsigned long long ra = d_ray_att(sq, occ, 1, 0) | d_ray_att(sq, occ, -1, 0)
                                      | d_ray_att(sq, occ, 0, 1) | d_ray_att(sq, occ, 0, -1);
                rookAtt[c] |= ra;
                majorAtt[c] |= ra;
            } else if (pt == 4) {
                if (c == 0) wq |= bit; else bq |= bit;
                majorAtt[c] |= d_ray_att(sq, occ, 1, 1) | d_ray_att(sq, occ, -1, 1)
                             | d_ray_att(sq, occ, 1, -1) | d_ray_att(sq, occ, -1, -1)
                             | d_ray_att(sq, occ, 1, 0) | d_ray_att(sq, occ, -1, 0)
                             | d_ray_att(sq, occ, 0, 1) | d_ray_att(sq, occ, 0, -1);
            } else {
                kingAtt[c] |= d_king_att(sq);
                if (c == 0) wk = sq; else bk = sq;
            }
            ++cnt;
        }
        const unsigned long long notA = 0xfefefefefefefefeULL;
        const unsigned long long notH = 0x7f7f7f7f7f7f7f7fULL;
        unsigned long long pawnAtt[2];
        pawnAtt[0] = ((wp & notA) << 7) | ((wp & notH) << 9);
        pawnAtt[1] = ((bp & notA) >> 9) | ((bp & notH) >> 7);
        unsigned long long anyAtt[2];
        anyAtt[0] = pawnAtt[0] | minorAtt[0] | majorAtt[0] | kingAtt[0];
        anyAtt[1] = pawnAtt[1] | minorAtt[1] | majorAtt[1] | kingAtt[1];

        int orientW = (wk & 4) ? 7 : 0;
        int orientB = 56 ^ ((bk & 4) ? 7 : 0);
        int is_w = white_arr[row] != 0;
        int* stm_row  = out_tfeats + (size_t)row * 32;
        int* nstm_row = out_tfeats + (size_t)(row + N) * 32;
        int* w_dst = is_w ? stm_row : nstm_row;
        int* b_dst = is_w ? nstm_row : stm_row;

        unsigned long long masks[8][2];
        int tType[8];
        if (nChan == 4) {
            masks[0][0] = bb_color[0] & anyAtt[1] & ~anyAtt[0]; masks[0][1] = bb_color[1] & anyAtt[0] & ~anyAtt[1]; tType[0] = 3;
            masks[1][0] = bb_color[0] & pawnAtt[1];             masks[1][1] = bb_color[1] & pawnAtt[0];             tType[1] = 0;
            masks[2][0] = bb_color[0] & minorAtt[1];            masks[2][1] = bb_color[1] & minorAtt[0];            tType[2] = 1;
            masks[3][0] = bb_color[0] & majorAtt[1];            masks[3][1] = bb_color[1] & majorAtt[0];            tType[3] = 2;
        } else {
            unsigned long long wkb = 1ULL << wk, bkb = 1ULL << bk;
            unsigned long long bA = bp >> 8; bA |= bA >> 8; bA |= bA >> 16; bA |= bA >> 32;
            unsigned long long blkW = bA | ((bA & notA) >> 1) | ((bA & notH) << 1);
            unsigned long long wA = wp << 8; wA |= wA << 8; wA |= wA << 16; wA |= wA << 32;
            unsigned long long blkB = wA | ((wA & notA) >> 1) | ((wA & notH) << 1);
            masks[0][0] = bb_color[0] & anyAtt[1] & ~anyAtt[0]; masks[0][1] = bb_color[1] & anyAtt[0] & ~anyAtt[1]; tType[0] = 3;
            masks[1][0] = ((bb_color[0] & ~wp & ~wkb) & pawnAtt[1]) | ((wr | wq) & minorAtt[1]) | (wq & rookAtt[1]);
            masks[1][1] = ((bb_color[1] & ~bp & ~bkb) & pawnAtt[0]) | ((br | bq) & minorAtt[0]) | (bq & rookAtt[0]);
            tType[1] = 4;
            masks[2][0] = wp & ~blkW;                           masks[2][1] = bp & ~blkB;                           tType[2] = 7;
            masks[3][0] = bb_color[0] & pawnAtt[1];             masks[3][1] = bb_color[1] & pawnAtt[0];             tType[3] = 0;
            masks[4][0] = bb_color[0] & minorAtt[1];            masks[4][1] = bb_color[1] & minorAtt[0];            tType[4] = 1;
            masks[5][0] = bb_color[0] & majorAtt[1];            masks[5][1] = bb_color[1] & majorAtt[0];            tType[5] = 2;
            masks[6][0] = bb_color[0] & anyAtt[1] & (minorAtt[0] | majorAtt[0]);
            masks[6][1] = bb_color[1] & anyAtt[0] & (minorAtt[1] | majorAtt[1]);
            tType[6] = 6;
            masks[7][0] = bb_color[0] & pawnAtt[0];             masks[7][1] = bb_color[1] & pawnAtt[1];             tType[7] = 5;
        }
        int tCnt = 0;
        for (int pIdx = 0; pIdx < nChan && tCnt < 32; ++pIdx) {
            int tt = tType[pIdx];
            for (int c = 0; c < 2 && tCnt < 32; ++c) {
                unsigned long long m = masks[pIdx][c];
                while (m && tCnt < 32) {
                    int sq = __ffsll(m) - 1;
                    m &= m - 1;
                    int pt = (int)pt_on_sq[sq];
                    w_dst[tCnt] = ((tt * 2 + (c == 0 ? 0 : 1)) * 6 + pt) * 64 + (sq ^ orientW);
                    b_dst[tCnt] = ((tt * 2 + (c == 1 ? 0 : 1)) * 6 + pt) * 64 + (sq ^ orientB);
                    ++tCnt;
                }
            }
        }
        for (int i = tCnt; i < 32; ++i) {
            w_dst[i] = -1;
            b_dst[i] = -1;
        }
    }

    // Full threat inputs (CSNF), numbered as src/nnue.cpp numbers them. `edge` and `base` are threat_tables().
    __global__ void decode_full_threats(
        const unsigned long long* __restrict__ occ_arr,
        const unsigned char* __restrict__ pcs_arr,
        const unsigned char* __restrict__ white_arr,
        const unsigned short* __restrict__ edge,
        const int* __restrict__ base,
        int* __restrict__ out,
        int N
    ) {
        int row = blockIdx.x * blockDim.x + threadIdx.x;
        if (row >= N) return;
        const unsigned long long occ = occ_arr[row];
        const unsigned char* pr = pcs_arr + (size_t)row * 16;
        unsigned char pc_on[64];
        int king[2] = {0, 0}, cnt = 0;
        for (unsigned long long b = occ; b && cnt < 32; b &= b - 1, ++cnt) {
            int sq = __ffsll(b) - 1;
            unsigned char byte = pr[cnt >> 1];
            unsigned char pc = (cnt & 1) ? (byte >> 4) : (byte & 15);
            pc_on[sq] = pc;
            if (pc % 6 == 5) king[pc / 6] = sq;
        }
        const int orient[2] = {(king[0] & 4) ? 7 : 0, 56 ^ ((king[1] & 4) ? 7 : 0)};
        int* dst[2];
        dst[white_arr[row] ? 0 : 1] = out + (size_t)row * MAXT;
        dst[white_arr[row] ? 1 : 0] = out + (size_t)(row + N) * MAXT;
        int n[2] = {0, 0};
        const unsigned long long notA = 0xfefefefefefefefeULL, notH = 0x7f7f7f7f7f7f7f7fULL;
        for (unsigned long long b = occ; b; b &= b - 1) {
            const int from = __ffsll(b) - 1, pc = pc_on[from], at = pc % 6, ac = pc / 6;
            const unsigned long long bit = 1ULL << from;
            unsigned long long a = 0;
            if (at == 0) a = ac == 0 ? ((bit & notA) << 7) | ((bit & notH) << 9) : ((bit & notA) >> 9) | ((bit & notH) >> 7);
            if (at == 1) a = d_knight_att(from);
            if (at == 2 || at == 4) a |= d_ray_att(from, occ, 1, 1) | d_ray_att(from, occ, -1, 1) | d_ray_att(from, occ, 1, -1) | d_ray_att(from, occ, -1, -1);
            if (at == 3 || at == 4) a |= d_ray_att(from, occ, 1, 0) | d_ray_att(from, occ, -1, 0) | d_ray_att(from, occ, 0, 1) | d_ray_att(from, occ, 0, -1);
            for (a &= occ; a; a &= a - 1) {
                const int to = __ffsll(a) - 1, tt = pc_on[to] % 6, tc = pc_on[to] / 6;
                for (int p = 0; p < 2; ++p) {
                    const int side = ac != p, tside = tc != p, f = from ^ orient[p], t = to ^ orient[p];
                    const int start = base[((side * 6 + at) * 2 + tside) * 6 + tt];
                    if (start < 0 || (at == tt && (at != 0 || side != tside) && f < t) || n[p] >= MAXT) continue;
                    dst[p][n[p]++] = start + edge[((at == 0 && side ? 6 : at) * 64 + f) * 64 + t];
                }
            }
        }
        for (int p = 0; p < 2; ++p)
            for (int i = n[p]; i < MAXT; ++i) dst[p][i] = -1;
    }

    __global__ void threat_pw_fwd(
        const int* __restrict__ feats,
        const float4* __restrict__ weight4,
        const float4* __restrict__ bias4,
        uint2* __restrict__ pre_out,
        float4* __restrict__ act_out,
        const int* __restrict__ tfeats, const float4* __restrict__ tweight4,
        int N, int H4, int T4
    ) {
        __shared__ int s_feat[4 * 32];
        __shared__ int s_thr[4 * MAXT];
        int row0 = blockIdx.x * 4;
        int rows = min(4, N - row0);
        int tid = threadIdx.x;
        int halfH4 = H4 >> 1;
        int h4 = blockIdx.y * blockDim.x + tid;
        if (tid < rows * 32) s_feat[tid] = feats[(size_t)row0 * 32 + tid];
        for (int i = tid; i < rows * MAXT; i += blockDim.x) s_thr[i] = tfeats[(size_t)row0 * MAXT + i];
        __syncthreads();
        if (h4 >= halfH4) return;
        float4 b0 = bias4[h4];
        float4 b1 = bias4[h4 + halfH4];
        for (int r = 0; r < rows; ++r) {
            float4 a0 = b0, a1 = b1;
            const int* rf = s_feat + r * 32;
            #pragma unroll 4
            for (int i = 0; i < 32; ++i) {
                int idx = rf[i];
                if (idx < 0) break;
                const float4* wrow = weight4 + (size_t)idx * H4;
                float4 w0 = wrow[h4];
                float4 w1 = wrow[h4 + halfH4];
                a0.x += w0.x; a0.y += w0.y; a0.z += w0.z; a0.w += w0.w;
                a1.x += w1.x; a1.y += w1.y; a1.z += w1.z; a1.w += w1.w;
            }
            for (int i = 0; i < MAXT && h4 < (T4 >> 1); ++i) {
                int idx = s_thr[r * MAXT + i];
                if (idx < 0) break;
                const float4* wrow = tweight4 + (size_t)idx * T4;
                float4 w0 = wrow[h4];
                float4 w1 = wrow[h4 + (T4 >> 1)];
                a0.x += w0.x; a0.y += w0.y; a0.z += w0.z; a0.w += w0.w;
                a1.x += w1.x; a1.y += w1.y; a1.z += w1.z; a1.w += w1.w;
            }
            size_t prow = (size_t)(row0 + r) * H4;
            pre_out[prow + h4]          = pack4_f16(a0.x, a0.y, a0.z, a0.w);
            pre_out[prow + h4 + halfH4] = pack4_f16(a1.x, a1.y, a1.z, a1.w);
            float c0x = fminf(fmaxf(a0.x, 0.0f), 1.0f), c1x = fminf(fmaxf(a1.x, 0.0f), 1.0f);
            float c0y = fminf(fmaxf(a0.y, 0.0f), 1.0f), c1y = fminf(fmaxf(a1.y, 0.0f), 1.0f);
            float c0z = fminf(fmaxf(a0.z, 0.0f), 1.0f), c1z = fminf(fmaxf(a1.z, 0.0f), 1.0f);
            float c0w = fminf(fmaxf(a0.w, 0.0f), 1.0f), c1w = fminf(fmaxf(a1.w, 0.0f), 1.0f);
            act_out[(size_t)(row0 + r) * halfH4 + h4] = make_float4(c0x * c1x, c0y * c1y, c0z * c1z, c0w * c1w);
        }
    }

    __global__ void threat_pw_bwd(
        const int* __restrict__ feats,
        const uint2* __restrict__ pre_out,
        const float4* __restrict__ grad_act,
        float* __restrict__ grad_weight,
        float* __restrict__ grad_bias,
        const int* __restrict__ tfeats, float* __restrict__ grad_tweight,
        int N, int H, int T
    ) {
        __shared__ int s_feat[16 * 32];
        __shared__ int s_thr[16 * MAXT];
        int row0 = blockIdx.x * 16;
        int rows = min(16, N - row0);
        int tid = threadIdx.x;
        int halfH = H >> 1;
        int H4 = H >> 2;
        int halfH4 = halfH >> 2;
        int h4 = blockIdx.y * blockDim.x + tid;
        for (int i = tid; i < rows * 32; i += blockDim.x)
            s_feat[i] = feats[(size_t)row0 * 32 + i];
        for (int i = tid; i < rows * MAXT; i += blockDim.x)
            s_thr[i] = tfeats[(size_t)row0 * MAXT + i];
        __syncthreads();
        if (h4 >= halfH4) return;
        int h = h4 << 2;
        float gb00 = 0.0f, gb01 = 0.0f, gb02 = 0.0f, gb03 = 0.0f;
        float gb10 = 0.0f, gb11 = 0.0f, gb12 = 0.0f, gb13 = 0.0f;
        for (int r = 0; r < rows; ++r) {
            size_t prow = (size_t)(row0 + r) * H4;
            uint2 p0 = pre_out[prow + h4];
            uint2 p1 = pre_out[prow + h4 + halfH4];
            float a00 = f16_to_f32((unsigned short)(p0.x & 0xFFFFu));
            float a01 = f16_to_f32((unsigned short)(p0.x >> 16));
            float a02 = f16_to_f32((unsigned short)(p0.y & 0xFFFFu));
            float a03 = f16_to_f32((unsigned short)(p0.y >> 16));
            float a10 = f16_to_f32((unsigned short)(p1.x & 0xFFFFu));
            float a11 = f16_to_f32((unsigned short)(p1.x >> 16));
            float a12 = f16_to_f32((unsigned short)(p1.y & 0xFFFFu));
            float a13 = f16_to_f32((unsigned short)(p1.y >> 16));
            float4 ga = grad_act[(size_t)(row0 + r) * halfH4 + h4];
            float g00 = (a00 > 0.0f && a00 < 1.0f) ? (ga.x * fminf(fmaxf(a10, 0.0f), 1.0f)) : 0.0f;
            float g01 = (a01 > 0.0f && a01 < 1.0f) ? (ga.y * fminf(fmaxf(a11, 0.0f), 1.0f)) : 0.0f;
            float g02 = (a02 > 0.0f && a02 < 1.0f) ? (ga.z * fminf(fmaxf(a12, 0.0f), 1.0f)) : 0.0f;
            float g03 = (a03 > 0.0f && a03 < 1.0f) ? (ga.w * fminf(fmaxf(a13, 0.0f), 1.0f)) : 0.0f;
            float g10 = (a10 > 0.0f && a10 < 1.0f) ? (ga.x * fminf(fmaxf(a00, 0.0f), 1.0f)) : 0.0f;
            float g11 = (a11 > 0.0f && a11 < 1.0f) ? (ga.y * fminf(fmaxf(a01, 0.0f), 1.0f)) : 0.0f;
            float g12 = (a12 > 0.0f && a12 < 1.0f) ? (ga.z * fminf(fmaxf(a02, 0.0f), 1.0f)) : 0.0f;
            float g13 = (a13 > 0.0f && a13 < 1.0f) ? (ga.w * fminf(fmaxf(a03, 0.0f), 1.0f)) : 0.0f;
            if (g00 == 0.0f && g01 == 0.0f && g02 == 0.0f && g03 == 0.0f &&
                g10 == 0.0f && g11 == 0.0f && g12 == 0.0f && g13 == 0.0f) continue;
            gb00 += g00; gb01 += g01; gb02 += g02; gb03 += g03;
            gb10 += g10; gb11 += g11; gb12 += g12; gb13 += g13;
            const int* rf = s_feat + r * 32;
            #pragma unroll 4
            for (int i = 0; i < 32; ++i) {
                int idx = rf[i];
                if (idx < 0) break;
                float* gw = grad_weight + (size_t)idx * H + h;
                if (g00 != 0.0f) atomicAdd(gw + 0, g00);
                if (g01 != 0.0f) atomicAdd(gw + 1, g01);
                if (g02 != 0.0f) atomicAdd(gw + 2, g02);
                if (g03 != 0.0f) atomicAdd(gw + 3, g03);
                if (g10 != 0.0f) atomicAdd(gw + halfH + 0, g10);
                if (g11 != 0.0f) atomicAdd(gw + halfH + 1, g11);
                if (g12 != 0.0f) atomicAdd(gw + halfH + 2, g12);
                if (g13 != 0.0f) atomicAdd(gw + halfH + 3, g13);
            }
            for (int i = 0; i < MAXT && h < (T >> 1); ++i) {
                int idx = s_thr[r * MAXT + i];
                if (idx < 0) break;
                float* gw = grad_tweight + (size_t)idx * T + h;
                if (g00 != 0.0f) atomicAdd(gw + 0, g00);
                if (g01 != 0.0f) atomicAdd(gw + 1, g01);
                if (g02 != 0.0f) atomicAdd(gw + 2, g02);
                if (g03 != 0.0f) atomicAdd(gw + 3, g03);
                if (g10 != 0.0f) atomicAdd(gw + (T >> 1) + 0, g10);
                if (g11 != 0.0f) atomicAdd(gw + (T >> 1) + 1, g11);
                if (g12 != 0.0f) atomicAdd(gw + (T >> 1) + 2, g12);
                if (g13 != 0.0f) atomicAdd(gw + (T >> 1) + 3, g13);
            }
        }
        if (gb00 != 0.0f) atomicAdd(grad_bias + h + 0, gb00);
        if (gb01 != 0.0f) atomicAdd(grad_bias + h + 1, gb01);
        if (gb02 != 0.0f) atomicAdd(grad_bias + h + 2, gb02);
        if (gb03 != 0.0f) atomicAdd(grad_bias + h + 3, gb03);
        if (gb10 != 0.0f) atomicAdd(grad_bias + h + halfH + 0, gb10);
        if (gb11 != 0.0f) atomicAdd(grad_bias + h + halfH + 1, gb11);
        if (gb12 != 0.0f) atomicAdd(grad_bias + h + halfH + 2, gb12);
        if (gb13 != 0.0f) atomicAdd(grad_bias + h + halfH + 3, gb13);
    }

    }
    """
    mod = cupy.RawModule(code=f"#define MAXT {MAX_THREATS}\n" + code)
    return mod


@functools.cache
def fast_nnue_kernels():
    import cupy
    mod = fast_nnue_module()
    return (
        cupy.asarray,
        mod.get_function("decode_views_kernel"),
        mod.get_function("clip_factorized_kernel"),
        mod.get_function("sparse_ft_fwd_v2"),
        mod.get_function("sparse_ft_bwd_v2"),
        mod.get_function("sparse_ft_pw_fwd_v2"),
        mod.get_function("sparse_ft_pw_bwd_v2"),
        mod.get_function("decode_threats_kernel"),
    )


@functools.cache
def full_threat_kernels():
    """decode, forward and backward for --threat-inputs, from the same module as fast_nnue_kernels()."""
    mod = fast_nnue_module()
    return tuple(mod.get_function(n) for n in ("decode_full_threats", "threat_pw_fwd", "threat_pw_bwd"))


def threat_tables():
    """(edge [7, 64, 64], base [2, 6, 2, 6], total): the numbering of src/nnue.cpp's ThreatIndex. Type 6 is the
    opponent's pawn; base is -1 where the attacker's type does not count that target."""
    def attacks(t, sq):
        f, r = sq & 7, sq >> 3
        steps = {0: [(-1, 1), (1, 1)], 6: [(-1, -1), (1, -1)],
                 1: [(a, b) for a in (-2, -1, 1, 2) for b in (-2, -1, 1, 2) if abs(a) != abs(b)]}
        if t in steps:
            if t in (0, 6) and r in (0, 7):
                return []
            return sorted((r + b) * 8 + f + a for a, b in steps[t] if 0 <= f + a < 8 and 0 <= r + b < 8)
        diagonal = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
        straight = [(1, 0), (-1, 0), (0, 1), (0, -1)]
        rays = {2: diagonal, 3: straight, 4: diagonal + straight}[t]
        return sorted((r + k * b) * 8 + f + k * a for a, b in rays for k in range(1, 8)
                      if 0 <= f + k * a < 8 and 0 <= r + k * b < 8)
    edge, counts = np.zeros((7, 64, 64), np.uint16), [0] * 7
    for t in (0, 1, 2, 3, 4, 6):
        for sq in range(64):
            for to in attacks(t, sq):
                edge[t, sq, to] = counts[t]
                counts[t] += 1
    targets = {0: (0, 1, 3), 1: (0, 1, 2, 3, 4), 2: (0, 1, 2, 3), 3: (0, 1, 2, 3), 4: (0, 1, 2, 3, 4), 5: ()}
    base, total = np.full((2, 6, 2, 6), -1, np.int32), 0
    for side in range(2):
        for t in range(6):
            for tside in range(2):
                for tt in targets[t]:
                    base[side, t, tside, tt] = total
                    total += counts[t]
    return edge, base, total


@functools.cache
def threat_tables_cuda(device):
    edge, base, total = threat_tables()
    assert total == THREAT_INPUTS
    return torch.from_numpy(edge.view(np.int16)).to(device), torch.from_numpy(base).to(device)


def decode_full_threats_cuda(occ, pcs, white):
    """The full threat inputs of N positions, [2 * N, MAX_THREATS] int32: the side to move's view, then the other's."""
    view, decode_fn = fast_nnue_kernels()[0], full_threat_kernels()[0]
    n = occ.shape[0]
    edge, base = threat_tables_cuda(occ.device)
    out = torch.empty((2 * n, MAX_THREATS), dtype=torch.int32, device=occ.device)
    decode_fn(((n + 255) // 256,), (256,), (view(occ.contiguous()), view(pcs.contiguous()), view(white.contiguous()),
                                            view(edge), view(base), view(out), n))
    return out


def decode_views_cuda(occ, pcs, white, bucket_lut_i32, mirror, out_buckets):
    """Single-kernel bitboard decode + horizontal mirror + king buckets + output buckets.
    Returns (feats_2n [2*N, 32] int32, ob [N] int64 or None)."""
    view, dec_fn, _, _, _, _, _, _ = fast_nnue_kernels()
    N = occ.shape[0]
    out_feats = torch.empty((2 * N, 32), dtype=torch.int32, device=occ.device)
    use_kb = 1 if bucket_lut_i32 is not None else 0
    use_mirror = 1 if (mirror or use_kb) else 0
    lut_ptr = view(bucket_lut_i32) if use_kb else np.uint64(0)
    if out_buckets > 1:
        out_ob = torch.empty((N,), dtype=torch.int64, device=occ.device)
        ob_ptr = view(out_ob)
    else:
        out_ob = None
        ob_ptr = np.uint64(0)
    grid = ((N + 255) // 256,)
    dec_fn(grid, (256,), (
        view(occ.contiguous()), view(pcs.contiguous()), view(white.contiguous()),
        lut_ptr, view(out_feats), ob_ptr, N, use_mirror, use_kb, out_buckets
    ))
    return out_feats, out_ob


def decode_threats_cuda(occ, pcs, white, threat_vocab=3072):
    """Compute leaf-only Attack/Hanging-Piece threat features [2*N, 32] int32 on GPU."""
    view, _, _, _, _, _, _, thr_fn = fast_nnue_kernels()
    N = occ.shape[0]
    out_tfeats = torch.empty((2 * N, 32), dtype=torch.int32, device=occ.device)
    grid = ((N + 255) // 256,)
    thr_fn(grid, (256,), (
        view(occ.contiguous()), view(pcs.contiguous()), view(white.contiguous()),
        view(out_tfeats), N, 8 if threat_vocab == 6144 else 4
    ))
    return out_tfeats


class SparseFT(torch.autograd.Function):
    """Vectorized float4 + FP16-preout + 16-row bias-reduced sparse feature transformer + SCReLU."""

    @staticmethod
    def forward(ctx, feats, weight, bias):
        view, _, _, fwd, _, _, _, _ = fast_nnue_kernels()
        N = feats.shape[0]
        H = weight.shape[1]
        assert H % 4 == 0, "SparseFT requires H divisible by 4"
        H4 = H // 4
        pre = torch.empty((N, H), dtype=torch.float16, device=weight.device)
        act = torch.empty((N, H), dtype=weight.dtype, device=weight.device)
        grid = ((N + 3) // 4, (H4 + 255) // 256)
        fwd(grid, (256,), (view(feats.contiguous()), view(weight.detach().contiguous()),
                           view(bias.detach().contiguous()), view(pre), view(act), N, H4))
        ctx.save_for_backward(feats, pre)
        ctx.weight_shape = weight.shape
        return act

    @staticmethod
    def backward(ctx, grad_act):
        view, _, _, _, bwd, _, _, _ = fast_nnue_kernels()
        feats, pre = ctx.saved_tensors
        N = feats.shape[0]
        V, H = ctx.weight_shape
        H4 = H // 4
        gw = torch.zeros((V, H), dtype=grad_act.dtype, device=grad_act.device)
        gb = torch.zeros((H,), dtype=grad_act.dtype, device=grad_act.device)
        grid = ((N + 15) // 16, (H4 + 255) // 256)
        bwd(grid, (256,), (view(feats.contiguous()), view(pre), view(grad_act.detach().contiguous()),
                           view(gw), view(gb), N, H))
        return None, gw, gb


class SparseFTPairwise(torch.autograd.Function):
    """Vectorized float4 + FP16-preout + 16-row bias-reduced sparse FT + pairwise clipped multiply."""

    @staticmethod
    def forward(ctx, feats, weight, bias):
        view, _, _, _, _, fwd, _, _ = fast_nnue_kernels()
        N = feats.shape[0]
        H = weight.shape[1]
        assert H % 8 == 0, "SparseFTPairwise requires H divisible by 8"
        H4 = H // 4
        halfH = H // 2
        halfH4 = halfH // 4
        pre = torch.empty((N, H), dtype=torch.float16, device=weight.device)
        act = torch.empty((N, halfH), dtype=weight.dtype, device=weight.device)
        grid = ((N + 3) // 4, (halfH4 + 255) // 256)
        fwd(grid, (256,), (view(feats.contiguous()), view(weight.detach().contiguous()),
                           view(bias.detach().contiguous()), view(pre), view(act), N, H4, halfH4, 0))
        ctx.save_for_backward(feats, pre)
        ctx.weight_shape = weight.shape
        return act

    @staticmethod
    def backward(ctx, grad_act):
        view, _, _, _, _, _, bwd, _ = fast_nnue_kernels()
        feats, pre = ctx.saved_tensors
        N = feats.shape[0]
        V, H = ctx.weight_shape
        halfH4 = (H // 2) // 4
        gw = torch.zeros((V, H), dtype=grad_act.dtype, device=grad_act.device)
        gb = torch.zeros((H,), dtype=grad_act.dtype, device=grad_act.device)
        grid = ((N + 15) // 16, (halfH4 + 255) // 256)
        bwd(grid, (256,), (view(feats.contiguous()), view(pre), view(grad_act.detach().contiguous()),
                           view(gw), view(gb), N, H, halfH4, 0))
        return None, gw, gb

class SharedPairwiseFT(torch.autograd.Function):
    """Write both pairwise transforms into the contiguous head input."""
    @staticmethod
    def forward(ctx, base_ids, base_weight, base_bias, threat_ids, threat_weight, threat_bias):
        view, _, _, _, _, forward, _, _ = fast_nnue_kernels()
        rows = base_ids.size(0)
        assert threat_ids.size(0) == rows
        widths = (base_weight.size(1), threat_weight.size(1))
        assert all(width % 8 == 0 for width in widths)
        pitch4 = sum(widths) // 8
        hidden = base_weight.new_empty((rows, 4 * pitch4))
        pre = []
        start4 = 0
        for ids, weight, bias, width in (
                (base_ids, base_weight, base_bias, widths[0]),
                (threat_ids, threat_weight, threat_bias, widths[1])):
            half4 = width // 8
            saved = torch.empty((rows, width), dtype=torch.float16, device=weight.device)
            forward(((rows + 3) // 4, (half4 + 255) // 256), (256,),
                    (view(ids.contiguous()), view(weight.detach().contiguous()),
                     view(bias.detach().contiguous()), view(saved), view(hidden),
                     rows, width // 4, pitch4, start4))
            pre.append(saved)
            start4 += half4
        ctx.save_for_backward(base_ids, pre[0], threat_ids, pre[1])
        ctx.shapes = (base_weight.shape, threat_weight.shape)
        return hidden

    @staticmethod
    def backward(ctx, grad_hidden):
        view, _, _, _, _, _, backward, _ = fast_nnue_kernels()
        base_ids, base_pre, threat_ids, threat_pre = ctx.saved_tensors
        # A custom downstream consumer can supply an expanded or transposed tensor.
        # With the production batched head this gradient is already contiguous.
        grad = grad_hidden.detach().contiguous()
        rows, combined = grad.shape
        results = [None] * 6
        for index, ids, pre, offset4 in (
                (1, threat_ids, threat_pre, ctx.shapes[0][1] // 8),
                (0, base_ids, base_pre, 0)):
            count, width = ctx.shapes[index]
            gw = grad.new_zeros((count, width))
            gb = grad.new_zeros((width,))
            backward(((rows + 15) // 16, (width // 8 + 255) // 256), (256,),
                     (view(ids.contiguous()), view(pre), view(grad), view(gw), view(gb),
                      rows, width, combined // 4, offset4))
            results[index * 3 + 1:index * 3 + 3] = (gw, gb)
        return tuple(results)


class ThreatPairwiseFT(torch.autograd.Function):
    """The pairwise first layer with threat inputs: rows of threat_weight [THREAT_INPUTS, T] are added to units
    [0, T / 2) and [H / 2, H / 2 + T / 2) before the clamp."""
    @staticmethod
    def forward(ctx, ids, weight, bias, threat_ids, threat_weight):
        view, fwd = fast_nnue_kernels()[0], full_threat_kernels()[1]
        n, h, t = ids.shape[0], weight.shape[1], threat_weight.shape[1]
        assert h % 8 == 0 and t % 8 == 0 and t <= h
        pre = torch.empty((n, h), dtype=torch.float16, device=weight.device)
        act = torch.empty((n, h // 2), dtype=weight.dtype, device=weight.device)
        fwd(((n + 3) // 4, (h // 8 + 255) // 256), (256,),
            (view(ids.contiguous()), view(weight.detach().contiguous()), view(bias.detach().contiguous()), view(pre),
             view(act), view(threat_ids), view(threat_weight.detach().contiguous()), n, h // 4, t // 4))
        ctx.save_for_backward(ids, pre, threat_ids)
        ctx.shapes = weight.shape, threat_weight.shape
        return act

    @staticmethod
    def backward(ctx, grad_act):
        view, bwd = fast_nnue_kernels()[0], full_threat_kernels()[2]
        ids, pre, threat_ids = ctx.saved_tensors
        (rows, h), (threat_rows, t) = ctx.shapes
        n = ids.shape[0]
        gw, gb, gt = grad_act.new_zeros((rows, h)), grad_act.new_zeros((h,)), grad_act.new_zeros((threat_rows, t))
        bwd(((n + 15) // 16, (h // 8 + 255) // 256), (256,),
            (view(ids.contiguous()), view(pre), view(grad_act.detach().contiguous()), view(gw), view(gb),
             view(threat_ids), view(gt), n, h, t))
        return None, gw, gb, None, gt


class SCReLU(torch.autograd.Function):
    """clamp(a, 0, 1) ** 2 with the gradient PyTorch gives that expression, as one CUDA kernel each way.
    The hidden layer of a batch is 200 MB at 1536 units and these operations cost what it costs to move
    that through memory, so separate clamp and power kernels, forward and backward, pay for it several
    times over."""

    @staticmethod
    def forward(ctx, a):
        view, fwd, _ = screlu_kernels()
        ctx.save_for_backward(a)
        x = torch.empty_like(a)
        fwd(view(a.detach()), view(x))
        return x

    @staticmethod
    def backward(ctx, g):
        view, _, bwd = screlu_kernels()
        (a,) = ctx.saved_tensors
        d = torch.empty_like(a)
        bwd(view(g.detach().contiguous()), view(a.detach()), view(d))
        return d


class Net(torch.nn.Module):
    def __init__(self, hidden, aux=False, policy=False, teacher=False, dense=True,
                 king_buckets=0, pairwise=False, out_buckets=1, mlp=False, threat_hidden=0, threat_vocab=3072,
                 threat_inputs=0):
        super().__init__()
        self.dense = dense
        self.king_buckets = king_buckets
        self.pairwise = pairwise
        self.out_buckets = out_buckets
        self.mlp = mlp
        self.threat_hidden = threat_hidden
        self.threat_vocab = threat_vocab
        if king_buckets > 0:
            # Factorized king-bucket feature transformer: shared base (768, H) + per-bucket residual
            # (K, 768, H). Summed into (K*768, H) before SparseFT and folded at export, so inference
            # has zero factorizer overhead while rare king buckets inherit shared piece-square knowledge.
            self.ft = None
            self.base_ft = torch.nn.Parameter(torch.empty(PAD, hidden))
            self.bucket_ft = torch.nn.Parameter(torch.zeros(king_buckets, PAD, hidden))
            with torch.no_grad():
                self.base_ft.uniform_(-0.05, 0.05)
        else:
            self.ft = torch.nn.EmbeddingBag(PAD + 1, hidden, mode="sum", padding_idx=PAD)
            self.base_ft = None
            self.bucket_ft = None
            with torch.no_grad():
                self.ft.weight.uniform_(-0.05, 0.05)
                self.ft.weight[PAD].zero_()
        out_dim = (hidden + threat_hidden) if pairwise else 2 * hidden
        self.ft_bias = torch.nn.Parameter(torch.zeros(hidden))
        if threat_hidden > 0:
            assert king_buckets > 0 and pairwise and not mlp, "--threat-hidden requires --king-buckets --pairwise (non-mlp)"
            self.threat_ft = torch.nn.Parameter(torch.empty(threat_vocab, threat_hidden))
            self.threat_bias = torch.nn.Parameter(torch.zeros(threat_hidden))
            with torch.no_grad():
                self.threat_ft.uniform_(-0.05, 0.05)
        else:
            self.threat_ft = None
            self.threat_bias = None
        self.full_threats = None
        if threat_inputs > 0:
            assert king_buckets > 0 and pairwise and not mlp and threat_hidden == 0, \
                "--threat-inputs requires --king-buckets --pairwise, without --mlp or --threat-hidden"
            self.full_threats = torch.nn.Parameter(torch.zeros(THREAT_INPUTS, threat_inputs))
        if mlp:
            assert king_buckets > 0 and pairwise, "--mlp requires --king-buckets and --pairwise"
            self.out = None
            self.l1_w = torch.nn.Parameter(torch.empty(out_buckets, 16, out_dim))
            self.l1_b = torch.nn.Parameter(torch.zeros(out_buckets, 16))
            self.l2_w = torch.nn.Parameter(torch.empty(out_buckets, 32, 15))
            self.l2_b = torch.nn.Parameter(torch.zeros(out_buckets, 32))
            self.l3_w = torch.nn.Parameter(torch.empty(out_buckets, 32))
            self.l3_b = torch.nn.Parameter(torch.zeros(out_buckets))
            with torch.no_grad():
                bound1 = 1.0 / math.sqrt(out_dim)
                self.l1_w.uniform_(-bound1, bound1)
                self.l2_w.uniform_(-0.2, 0.2)
                self.l3_w.uniform_(-0.15, 0.15)
        else:
            self.out = torch.nn.Linear(out_dim, out_buckets)
        # Auxiliary head, used only in training and not exported: predicts the outcome a few plies
        # later from the same hidden layer, as extra signal for the shared first layer.
        self.aux = torch.nn.Linear(out_dim, out_buckets) if aux else None
        # Policy head, also training only: logits for the played move's from square (first 64)
        # and to square (last 64).
        self.policy = torch.nn.Linear(out_dim, 128) if policy else None
        # Teacher head, also training only: predicts an earlier network's evaluation. Made after
        # the first layer's initialisation, so a run with a teacher starts from the same weights
        # as one without.
        self.teach = torch.nn.Linear(out_dim, 1) if teacher else None

    def _heads(self, hidden, ob=None):
        if self.mlp:
            n = hidden.shape[1]
            x = hidden.permute(1, 0, 2).reshape(n, -1)
            row_idx = torch.arange(n, device=x.device)
            ob_i = ob if self.out_buckets > 1 else torch.zeros(n, dtype=torch.long, device=x.device)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=x.is_cuda):
                all_y1 = (x @ self.l1_w.view(self.out_buckets * 16, -1).T).view(n, self.out_buckets, 16)
                y1 = all_y1[row_idx, ob_i].float() + self.l1_b[ob_i]
                h1 = y1[:, :15].clamp(0.0, 1.0).square()
                skip = y1[:, 15]
                all_y2 = (h1 @ self.l2_w.view(self.out_buckets * 32, 15).T).view(n, self.out_buckets, 32)
                y2 = all_y2[row_idx, ob_i].float() + self.l2_b[ob_i]
                h2 = y2.clamp(0.0, 1.0).square()
                main = skip + (h2 * self.l3_w[ob_i]).sum(1) + self.l3_b[ob_i]
                aux = None
                if self.aux is not None:
                    av = self.aux(x).float()
                    aux = av.gather(1, ob_i.unsqueeze(1)).squeeze(1) if self.out_buckets > 1 else av.squeeze(1)
            teach = self.teach(x).squeeze(1) if self.teach is not None else None
            return (main, aux, None, teach)
        slots = (self.out, self.aux, self.policy, self.teach)
        heads = [h for h in slots if h is not None]
        hw = torch.cat([h.weight for h in heads]).view(-1, 2, hidden.shape[2]).permute(1, 2, 0)
        y = (hidden @ hw).sum(0) + torch.cat([h.bias for h in heads])
        parts = iter(y.split([h.out_features for h in heads], dim=1))
        res = []
        for h in slots:
            if h is None:
                res.append(None)
                continue
            v = next(parts)
            if (h is self.out or h is self.aux) and self.out_buckets > 1:
                v = v.gather(1, ob.unsqueeze(1)).squeeze(1)
            elif h.out_features == 1:
                v = v.squeeze(1)
            res.append(v)
        return tuple(res)

    def forward_packed(self, feats_2n, ob=None, threat_feats_2n=None):
        n = feats_2n.shape[0] // 2
        tot = (self.bucket_ft + self.base_ft.unsqueeze(0)).view(self.king_buckets * PAD, -1)
        if self.full_threats is not None:
            hidden = ThreatPairwiseFT.apply(feats_2n, tot, self.ft_bias, threat_feats_2n, self.full_threats)
            return self._heads(hidden.view(2, n, -1), ob)
        if self.pairwise and self.threat_hidden > 0:
            hidden = SharedPairwiseFT.apply(feats_2n, tot, self.ft_bias,
                                            threat_feats_2n, self.threat_ft, self.threat_bias)
            return self._heads(hidden.view(2, n, -1), ob)
        fn = SparseFTPairwise if self.pairwise else SparseFT
        hidden = fn.apply(feats_2n, tot, self.ft_bias).view(2, n, -1)
        return self._heads(hidden, ob)

    def forward(self, stm, nstm, ob=None):
        if self.king_buckets > 0:
            return self.forward_packed(torch.cat([stm, nstm], dim=0), ob)
        if self.dense:
            return self.forward_dense(stm, nstm)
        a = torch.clamp(self.ft(stm) + self.ft_bias, 0, 1) ** 2
        b = torch.clamp(self.ft(nstm) + self.ft_bias, 0, 1) ** 2
        x = torch.cat([a, b], dim=1)
        return (self.out(x).squeeze(1), self.aux(x).squeeze(1) if self.aux is not None else None,
                self.policy(x) if self.policy is not None else None,
                self.teach(x).squeeze(1) if self.teach is not None else None)

    def forward_dense(self, stm, nstm):
        """forward() as matrix products, the same function of the same parameters. Both perspectives
        are the rows of one 0/1 matrix, (2 * batch, 769): a 1 for each feature present, and a last
        column of ones that multiplies the bias, appended to the weights as row 768. EmbeddingBag's
        backward sorts every index and re-reads each position's gradient row once per piece; here the
        weight gradient is one more product. This works while there are only 768 features: the cost
        grows with the number of feature rows, not with the pieces on the board."""
        n, w = stm.shape[0], self.ft.weight
        x = torch.zeros(2 * n, PAD + 1, dtype=w.dtype, device=w.device)
        x.scatter_(1, torch.cat([stm, nstm]), 1.0)
        x[:, PAD] = 1.0
        hidden = SCReLU.apply(x @ torch.cat([w[:PAD], self.ft_bias[None]])).view(2, n, -1)
        return self._heads(hidden)

    def clip(self):
        # Keeps quantised values in range: QA * w and QB * w must fit int16, and the int32
        # output sum must not overflow (see src/nnue.cpp).
        with torch.no_grad():
            if self.king_buckets > 0:
                H = self.base_ft.shape[1]
                if self.base_ft.is_cuda and H % 4 == 0:
                    view, _, clip_fn, _, _, _, _, _ = fast_nnue_kernels()
                    pad_h4 = (PAD * H) // 4
                    clip_fn(((pad_h4 + 255) // 256,), (256,), (
                        view(self.base_ft.detach()), view(self.bucket_ft.detach()), self.king_buckets, pad_h4, np.float32(1.98)
                    ))
                else:
                    self.base_ft.clamp_(-1.98, 1.98)
                    tot = self.bucket_ft + self.base_ft.unsqueeze(0)
                    self.bucket_ft.copy_(tot.clamp(-1.98, 1.98) - self.base_ft.unsqueeze(0))
            else:
                self.ft.weight.clamp_(-1.98, 1.98)
            if self.threat_ft is not None:
                self.threat_ft.clamp_(-1.98, 1.98)
            if self.full_threats is not None:
                self.full_threats.clamp_(-THREAT_CLIP, THREAT_CLIP)
            (self.l1_w if self.mlp else self.out.weight).clamp_(-1.98, 1.98)


def export(net, path, mirror, king_buckets=0, bucket_map=None, pairwise=False, out_buckets=1, mlp=False, threat_hidden=0, threat_vocab=3072):
    hidden = net.ft_bias.shape[0]
    if king_buckets > 0:
        folded = (net.bucket_ft + net.base_ft.unsqueeze(0)).view(king_buckets * PAD, hidden)
        ft_w = torch.round(folded * QA).to(torch.int16).cpu().numpy()
    else:
        ft_w = torch.round(net.ft.weight[:PAD] * QA).to(torch.int16).cpu().numpy()
    ft_b = torch.round(net.ft_bias * QA).to(torch.int16).cpu().numpy()
    if mlp:
        assert king_buckets > 0 and pairwise and bucket_map is not None
        l1_q = torch.round(net.l1_w * 64.0).clamp(-127, 127).to(torch.int8).cpu().numpy()
        l1_t = np.ascontiguousarray(l1_q.reshape(out_buckets, 16, hidden // 4, 4).transpose(0, 2, 1, 3))
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(b"CSNL")
            f.write(struct.pack("<iiiii", hidden, king_buckets, out_buckets, 16, 32))
            f.write(bytes(bucket_map))
            f.write(ft_w.astype("<i2").tobytes())
            f.write(ft_b.astype("<i2").tobytes())
            f.write(l1_t.tobytes())
            f.write(net.l1_b.detach().cpu().numpy().astype("<f4").tobytes())
            f.write(net.l2_w.detach().cpu().numpy().astype("<f4").tobytes())
            f.write(net.l2_b.detach().cpu().numpy().astype("<f4").tobytes())
            f.write(net.l3_w.detach().cpu().numpy().astype("<f4").tobytes())
            f.write(net.l3_b.detach().cpu().numpy().astype("<f4").tobytes())
        os.replace(tmp, path)
        return
    if pairwise and threat_hidden > 0:
        th_w = torch.round(net.threat_ft * QA).to(torch.int16).cpu().numpy()
        th_b = torch.round(net.threat_bias * QA).to(torch.int16).cpu().numpy()
        out_w = torch.round(net.out.weight * QB).to(torch.int16).cpu().numpy()
        out_b = torch.round(net.out.bias * (QA * QB)).to(torch.int32).cpu().numpy()
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(b"CSNT")
            f.write(struct.pack("<iiiii", hidden, king_buckets, out_buckets, threat_hidden, threat_vocab))
            f.write(bytes(bucket_map))
            f.write(ft_w.astype("<i2").tobytes())
            f.write(ft_b.astype("<i2").tobytes())
            f.write(th_w.astype("<i2").tobytes())
            f.write(th_b.astype("<i2").tobytes())
            f.write(out_w.astype("<i2").tobytes())
            f.write(out_b.astype("<i4").tobytes())
        os.replace(tmp, path)
        return
    if pairwise:
        out_w = torch.round(net.out.weight * QB).to(torch.int16).cpu().numpy()  # [out_buckets, hidden]
        out_b = torch.round(net.out.bias * (QA * QB)).to(torch.int32).cpu().numpy()  # [out_buckets]
        with open(path, "wb") as f:
            threats = net.full_threats
            f.write(b"CSNO" if threats is None else b"CSNF")
            f.write(struct.pack("<iii", hidden, king_buckets, out_buckets))
            if threats is not None:
                f.write(struct.pack("<i", threats.shape[1]))
            f.write(bytes(bucket_map))
            f.write(ft_w.astype("<i2").tobytes())
            f.write(ft_b.astype("<i2").tobytes())
            if threats is not None:
                f.write(torch.round(threats * QA).to(torch.int8).cpu().numpy().tobytes())
            f.write(out_w.astype("<i2").tobytes())
            f.write(out_b.astype("<i4").tobytes())
        return
    out_w = torch.round(net.out.weight[0] * QB).to(torch.int16).cpu().numpy()
    out_b = int(round(net.out.bias.item() * QA * QB))
    with open(path, "wb") as f:
        if king_buckets > 0:
            f.write(b"CSNK")
            f.write(struct.pack("<ii", hidden, king_buckets))
            f.write(bytes(bucket_map))
        else:
            f.write(b"CSNM" if mirror else b"CSNN")
            f.write(struct.pack("<i", hidden))
        f.write(ft_w.astype("<i2").tobytes())
        f.write(ft_b.astype("<i2").tobytes())
        f.write(out_w.astype("<i2").tobytes())
        f.write(struct.pack("<i", out_b))


SHARD_COLS = {"occ": np.uint64, "pcs": np.uint8, "white": np.int8, "scores": np.float32, "results": np.float32,
              "future": np.float32, "isval": np.uint8, "keep": np.uint8, "teacher": np.float16}


def shard_items(dirs):
    """(path stem, positions) of every shard in the directories, in manifest order (see shards.py)."""
    out = []
    for d in dirs:
        for m in sorted(glob.glob(os.path.join(d, "*.manifest"))):
            with open(m) as f:
                out.extend((os.path.join(d, line.split()[0]), int(line.split()[1])) for line in f if line.strip())
    return out


def shard_rows(stem, n, val, need_teacher=False):
    """The kept training (val=False) or validation (val=True) rows of one shard, as a dict of arrays."""
    def col(c):
        a = np.fromfile(f"{stem}.{c}", dtype=SHARD_COLS[c])
        a = a.reshape(-1, 16) if c == "pcs" else a
        if len(a) != n:
            raise RuntimeError(f"{stem}.{c}: {len(a)} rows, the manifest says {n}")
        return a
    held = col("isval").astype(bool)
    idx = np.flatnonzero(col("keep").astype(bool) & (held if val else ~held))
    cols = ("occ", "pcs", "white", "scores", "results", "future") + (("teacher",) if need_teacher else ())
    return {c: col(c)[idx] for c in cols}


def concat_shuffled(parts, rng):
    n = sum(len(p["white"]) for p in parts)
    perm = rng.permutation(n)
    return {c: np.concatenate([p[c] for p in parts])[perm] for c in parts[0]}


def train_streaming(args):
    """Training from shards on disk, so the data can be far larger than RAM. Each epoch reads every shard
    once, in a fresh random order, --group shards at a time: their kept training rows are loaded,
    shuffled together and trained on, while a background thread loads the next group. Validation is the
    first --val-max kept validation rows. The targets are the in-memory trainer's, computed per batch.
    After every epoch the network is exported to <out>.eNN and the run's state saved to <out>.pt, which
    --resume continues from."""
    import queue
    import threading

    t0 = time.time()
    torch.manual_seed(args.seed)
    items = shard_items(args.shards)
    for d in args.shards:
        with open(os.path.join(d, "FUTURE_PLIES")) as f:
            if int(f.read()) != args.future_plies:
                raise SystemExit(f"{d} holds future targets for another --future-plies")
    ntrain = nval = 0
    for stem, n in items:
        keep = np.fromfile(f"{stem}.keep", dtype=np.uint8).astype(bool)
        held = np.fromfile(f"{stem}.isval", dtype=np.uint8).astype(bool)
        ntrain += int(np.count_nonzero(keep & ~held))
        nval += int(np.count_nonzero(keep & held))
    val_parts, got = [], 0
    for stem, n in items:
        if got >= args.val_max:
            break
        need_t = (args.teacher_col_weight > 0 or args.teacher_blend > 0)
        p = shard_rows(stem, n, val=True, need_teacher=need_t)
        val_parts.append(p)
        got += len(p["white"])
    val = {c: np.concatenate([p[c] for p in val_parts])[:args.val_max] for c in val_parts[0]}
    del val_parts
    print(f"{len(items)} shards: {ntrain} training positions, {nval} validation ({len(val['white'])} used), "
          f"{sum(n for _, n in items)} before deduplication; set up in {time.time() - t0:.0f}s", flush=True)

    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True
    dev = torch.device("cuda")
    flip_t = torch.from_numpy(FLIP).to(dev)
    bucket_map = KING_BUCKET_MAPS[args.king_buckets] if args.king_buckets > 0 else None
    bucket_lut_t = torch.tensor(bucket_map, dtype=torch.int64, device=dev) if bucket_map is not None else None
    bucket_lut_i32 = torch.tensor(bucket_map, dtype=torch.int32, device=dev) if bucket_map is not None else None
    need_t = (args.teacher_col_weight > 0 or args.teacher_blend > 0)
    net = Net(args.hidden, aux=args.aux_weight > 0, teacher=args.teacher_col_weight > 0, dense=args.ft == "dense",
              king_buckets=args.king_buckets, pairwise=args.pairwise, out_buckets=args.out_buckets, mlp=args.mlp, threat_hidden=args.threat_hidden, threat_vocab=args.threat_vocab,
              threat_inputs=args.threat_inputs).to(dev)
    opt = torch.optim.Adam(net.parameters(), lr=args.lr, fused=(args.king_buckets > 0))
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs)
    first_epoch = 1
    state_path = args.out + ".pt"
    ema_params = None
    if args.resume:
        state = torch.load(state_path, map_location=dev)
        saved_decay = state["args"].get("ema", 0.0)
        if saved_decay != args.ema and (saved_decay > 0 or args.ema > 0):
            raise SystemExit(f"{state_path} was started with --ema {saved_decay}; "
                             "use --init-pt to start a fresh schedule with a different decay")
        if args.ema > 0:
            ema_params = state.get("ema")
            if ema_params is None:
                raise SystemExit(f"{state_path} has no saved EMA; use --init-pt to start a fresh schedule")
            params = list(net.parameters())
            if (not isinstance(ema_params, list) or len(ema_params) != len(params)
                    or any(not torch.is_tensor(ep) or ep.shape != p.shape or ep.dtype != p.dtype
                           for ep, p in zip(ema_params, params))):
                raise SystemExit(f"{state_path} has incompatible EMA parameters")
        if state["args"]["epochs"] != args.epochs:  # the schedule's length is fixed at the start
            raise SystemExit(f"{state_path} was started with --epochs {state['args']['epochs']}")
        if state["args"].get("mirror", False) != args.mirror:
            raise SystemExit(f"{state_path} was started {'without' if args.mirror else 'with'} --mirror")
        if state["args"].get("king_buckets", 0) != args.king_buckets:
            raise SystemExit(f"{state_path} was started with --king-buckets {state['args'].get('king_buckets', 0)}")
        net.load_state_dict(state["net"])
        opt.load_state_dict(state["opt"])
        sched.load_state_dict(state["sched"])
        first_epoch = state["epoch"] + 1
        print(f"resumed after epoch {state['epoch']}", flush=True)
        del state
    elif args.init_pt:
        state = torch.load(args.init_pt, map_location=dev)
        missing, unexpected = net.load_state_dict(state["net"], strict=False)
        if missing:
            print(f"  init-pt: freshly initialized new head params: {missing}", flush=True)
        print(f"warm-started weights from {args.init_pt} (fresh cosine schedule, lr={args.lr})", flush=True)
        del state
    if args.ema > 0 and not args.resume:
        ema_params = [p.detach().clone() for p in net.parameters()]

    def on_gpu(b):
        """Rows as GPU tensors (async non-blocking H2D when pinned): occ, pcs, stm, targets."""
        def _t(x):
            return x.to(dev, non_blocking=True) if torch.is_tensor(x) else torch.from_numpy(x).to(dev, non_blocking=True)
        occ = _t(b["occ"].view(np.int64) if isinstance(b["occ"], np.ndarray) else b["occ"])
        pcs = _t(b["pcs"])
        w = _t(b["white"]).bool()
        score = _t(b["scores"]) * (w.float() * 2 - 1)
        result_w = _t(b["results"])
        target = args.lam * torch.sigmoid(score / SCALE) + (1 - args.lam) * torch.where(w, result_w, 1 - result_w)
        future_w = _t(b["future"])
        future = torch.where(w, future_w, 1 - future_w)
        if need_t:
            tw = _t(b["teacher"]).float()
            teach = torch.where(w, tw, 1.0 - tw)
            if args.teacher_blend > 0:
                target = (1.0 - args.teacher_blend) * target + args.teacher_blend * teach
        else:
            teach = future
        return occ, pcs, w, target, future, teach

    def losses(occ, pcs, w, target, future, teach):
        if args.king_buckets > 0:
            feats_2n, ob = decode_views_cuda(occ, pcs, w, bucket_lut_i32, args.mirror, args.out_buckets)
            t_feats_2n = decode_threats_cuda(occ, pcs, w, args.threat_vocab) if args.threat_hidden > 0 else None
            if args.threat_inputs > 0:
                t_feats_2n = decode_full_threats_cuda(occ, pcs, w)
            main, aux, _, t_out = net.forward_packed(feats_2n, ob, t_feats_2n)
        else:
            fw = decode(occ, pcs)
            ob = ((fw != PAD).sum(1) - 2).div(4, rounding_mode="floor").clamp(0, args.out_buckets - 1) if args.out_buckets > 1 else None
            stm, nstm = views(fw, w, flip_t, args.mirror, bucket_lut_t)
            main, aux, _, t_out = net(stm, nstm, ob)
        main_loss = torch.mean((torch.sigmoid(main) - target) ** 2)
        aux_loss = torch.mean((torch.sigmoid(aux) - future) ** 2) if aux is not None else torch.zeros((), device=dev)
        t_loss = torch.mean((torch.sigmoid(t_out) - teach) ** 2) if t_out is not None else torch.zeros((), device=dev)
        return main_loss, aux_loss, t_loss

    @torch.no_grad()
    def validation_losses():
        net.eval()
        total_main = total_aux = 0.0
        nv = len(val["white"])
        for i in range(0, nv, 65536):
            batch = on_gpu({c: val[c][i:i + 65536] for c in val})
            main, aux, _ = losses(*batch)
            total_main += main.item() * len(batch[0])
            total_aux += aux.item() * len(batch[0])
        return total_main / nv, total_aux / nv

    from concurrent.futures import ThreadPoolExecutor
    io_pool = ThreadPoolExecutor(max_workers=3)
    copy_stream = torch.cuda.Stream(device=dev)
    compute_stream = torch.cuda.current_stream(device=dev)

    block = 256 * args.batch  # ~4.19M rows = ~155 MB VRAM per chunk (fits easily even alongside Windows desktop!)

    def prefetch_gpu_blocks(epoch):
        # Parallel CPU shard reads, then contiguous 1/n_chunks slice from each of the 6 shards (pure
        # sequential memcpy, zero strided gather, mixes all 6 shards uniformly!) streamed on copy_stream.
        order = np.random.default_rng([args.seed, epoch]).permutation(len(items))
        raw_q = queue.Queue(maxsize=1)
        gpu_q = queue.Queue(maxsize=2)

        def reader():
            try:
                for g_i, s in enumerate(range(0, len(order), args.group)):
                    parts = list(io_pool.map(lambda i: shard_rows(*items[i], val=False, need_teacher=need_t), order[s:s + args.group]))
                    raw_q.put((g_i, parts))
                raw_q.put(None)
            except BaseException as e:
                raw_q.put(e)

        def uploader():
            try:
                while True:
                    item = raw_q.get()
                    if item is None:
                        gpu_q.put(None)
                        break
                    if isinstance(item, BaseException):
                        gpu_q.put(item)
                        break
                    g_i, parts = item
                    m = sum(len(p["white"]) for p in parts)
                    if m == 0:  # only validation shards in this group (an epoch's last group can be one shard)
                        continue
                    n_chunks = max(1, (m + block - 1) // block)
                    cols = tuple(parts[0].keys())
                    for k in range(n_chunks):
                        sub = {}
                        for c in cols:
                            slices = []
                            for pt in parts:
                                ln = len(pt[c])
                                a0 = (k * ln) // n_chunks
                                a1 = ((k + 1) * ln) // n_chunks
                                if a1 > a0:
                                    slices.append(pt[c][a0:a1])
                            sub[c] = np.concatenate(slices)
                        with torch.cuda.stream(copy_stream):
                            gpu_chunk = on_gpu(sub)
                            ev = torch.cuda.Event()
                            ev.record(copy_stream)
                        del sub
                        gpu_q.put((g_i, k == n_chunks - 1, gpu_chunk, ev))
                    del parts
            except BaseException as e:
                gpu_q.put(e)

        threading.Thread(target=reader, daemon=True).start()
        threading.Thread(target=uploader, daemon=True).start()
        while True:
            item = gpu_q.get()
            if item is None:
                break
            if isinstance(item, BaseException):
                raise item
            yield item

    gpu_rng = torch.Generator(device=dev)
    raw_val = None
    for epoch in range(first_epoch, args.epochs + 1):
        net.train()
        total, seen, te = torch.zeros((), dtype=torch.float64, device=dev), 0, time.time()
        chunk_idx = 0
        for g_idx, is_last_chunk, gpu_chunk, ready_ev in prefetch_gpu_blocks(epoch):
            compute_stream.wait_event(ready_ev)
            for t in gpu_chunk:
                t.record_stream(compute_stream)
            m = len(gpu_chunk[0])
            gpu_rng.manual_seed(int(args.seed * 1000003 + epoch * 1009 + chunk_idx))
            chunk_idx += 1
            perm = torch.randperm(m, device=dev, generator=gpu_rng)
            shuffled = [t.index_select(0, perm) for t in gpu_chunk]
            del perm, gpu_chunk
            for i in range(0, m, args.batch):
                b = [t[i:i + args.batch] for t in shuffled]
                opt.zero_grad(set_to_none=True)
                main_loss, aux_loss, t_loss = losses(*b)
                (main_loss + args.aux_weight * aux_loss + args.teacher_col_weight * t_loss).backward()
                opt.step()
                net.clip()
                if ema_params is not None:
                    torch._foreach_lerp_(ema_params, [param.detach() for param in net.parameters()], 1.0 - args.ema)
                total += main_loss.detach().double() * len(b[0])
            del shuffled
            seen += m
            if is_last_chunk and ((g_idx + 1) % 4 == 0 or seen >= ntrain):
                torch.cuda.synchronize()
                print(f"  epoch {epoch}: {seen}/{ntrain} positions, {seen / (time.time() - te):,.0f}/s", flush=True)
        sched.step()
        raw_val, aux_val = validation_losses()
        aux_text = f" aux {aux_val:.5f}" if args.aux_weight > 0 else ""
        print(f"epoch {epoch:3d} train {total.item() / seen:.5f} val {raw_val:.5f}{aux_text}  ({time.time() - t0:.0f}s)", flush=True)
        export(net, f"{args.out}.e{epoch:02d}", args.mirror, args.king_buckets, bucket_map, args.pairwise, args.out_buckets, args.mlp, args.threat_hidden, args.threat_vocab)
        torch.save({"net": net.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(), "epoch": epoch,
                    **({"ema": ema_params} if ema_params is not None else {}), "args": vars(args)}, state_path + ".tmp")
        os.replace(state_path + ".tmp", state_path)
        if args.stop_after and epoch >= args.stop_after:
            print(f"stopped after epoch {epoch} (--stop-after); continue with --resume", flush=True)
            return

    if ema_params is not None:
        if raw_val is None:  # A resume from the last epoch has only the final export left.
            raw_val, _ = validation_losses()
        raw_params = [param.detach().clone() for param in net.parameters()]
        with torch.no_grad():
            for param, ep in zip(net.parameters(), ema_params):
                param.copy_(ep)
            net.clip()
            ema_val, _ = validation_losses()
            print(f"EMA check: ema_val {ema_val:.5f} vs raw_val {raw_val:.5f}", flush=True)
            if ema_val <= raw_val:
                export(net, args.out, args.mirror, args.king_buckets, bucket_map, args.pairwise, args.out_buckets, args.mlp, args.threat_hidden, args.threat_vocab)
                print(f"wrote {args.out} (EMA weights, -{raw_val - ema_val:.5f} val)")
            else:
                for param, rp in zip(net.parameters(), raw_params):
                    param.copy_(rp)
                export(net, args.out, args.mirror, args.king_buckets, bucket_map, args.pairwise, args.out_buckets, args.mlp, args.threat_hidden, args.threat_vocab)
                print(f"wrote {args.out} (raw weights beat EMA)")
    else:
        export(net, args.out, args.mirror, args.king_buckets, bucket_map, args.pairwise, args.out_buckets, args.mlp, args.threat_hidden, args.threat_vocab)
        print(f"wrote {args.out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data", nargs="*", help="datagen text files (not with --shards)")
    ap.add_argument("out")
    ap.add_argument("--shards", action="append", help="train streaming from a shard directory (see shards.py); repeatable")
    ap.add_argument("--group", type=int, default=8, help="with --shards: shards shuffled together in memory at once")
    ap.add_argument("--val-max", type=int, default=20_000_000, help="with --shards: validation positions kept")
    ap.add_argument("--resume", action="store_true", help="with --shards: continue from <out>.pt")
    ap.add_argument("--stop-after", type=int, help="with --shards: stop after this epoch (the schedule still spans --epochs)")
    ap.add_argument("--ft", choices=("dense", "bag"), default="dense",
                    help="first layer as a matrix product (needs CuPy) or as torch's EmbeddingBag, the slower earlier path")
    ap.add_argument("--mirror", action="store_true",
                    help="mirror each perspective's squares left to right while its king is on files e-h (exports CSNM)")
    ap.add_argument("--king-buckets", type=int, default=0, choices=(0, 8, 12, 16),
                    help="horizontally-mirrored king buckets with factorizer (exports CSNK)")
    ap.add_argument("--pairwise", action="store_true",
                    help="pairwise clipped multiplication clamp(a[i])*clamp(a[i+H/2]) (exports CSNO, requires --king-buckets)")
    ap.add_argument("--ema", type=float, default=0.0, help="EMA weight decay (e.g. 0.999) for lower-variance export")
    ap.add_argument("--mlp", action="store_true", help="CSNL multi-layer head: pairwise uint8 -> L1(16) -> L2(32) -> 1 + skip")
    ap.add_argument("--threat-hidden", type=int, default=0, help="CSNT decoupled leaf-only attack/threat stream width (e.g. 128)")
    ap.add_argument("--threat-vocab", type=int, default=3072, help="CSNT threat vocab: 3072 (v1, 4ch) or 6144 (v2, 8ch)")
    ap.add_argument("--threat-inputs", type=int, default=0,
                    help="with --shards: full threat inputs feeding this many of the --hidden units (exports CSNF)")
    ap.add_argument("--out-buckets", type=int, default=1, choices=(1, 4, 8),
                    help="material output buckets (with --pairwise, exports CSNO)")
    ap.add_argument("--init-pt", default=None,
                    help="with --shards: load net weights from a .pt checkpoint and run a fresh cosine schedule")
    ap.add_argument("--teacher-col-weight", type=float, default=0.0,
                    help="with --shards: weight of training-only head predicting shard .teacher column")
    ap.add_argument("--teacher-blend", type=float, default=0.0,
                    help="with --shards: blend shard .teacher probability directly into main target (0..0.5)")
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--batch", type=int, default=16384)
    ap.add_argument("--lr", type=float, default=0.001)
    ap.add_argument("--lambda", dest="lam", type=float, default=0.75)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--cache-dir", default=None, help="keeps parsed data per file; later runs parse only new lines")
    ap.add_argument("--frozen", action="store_true", help="use only already-cached data (see --cache-dir)")
    ap.add_argument("--aux-weight", type=float, default=0.0, help="weight of the auxiliary future-outcome loss")
    ap.add_argument("--future-plies", type=int, default=8)
    ap.add_argument("--gpu-data-gb", type=float, default=6.0, help="above this, positions stay in host RAM")
    ap.add_argument("--policy-weight", type=float, default=0.0, help="weight of the auxiliary played-move loss")
    ap.add_argument("--teacher", help="an exported network whose evaluation a training-only head learns")
    ap.add_argument("--teacher-weight", type=float, default=1.0, help="weight of the teacher loss (with --teacher)")
    args = ap.parse_args()
    if args.ft == "dense":
        try:
            screlu_kernels()
        except ImportError:
            ap.error("--ft dense needs CuPy (see gpu/README.md); --ft bag runs without it")
    if args.shards:
        if args.data or args.policy_weight > 0 or args.teacher:
            ap.error("--shards takes no data files, --policy-weight or --teacher")
        return train_streaming(args)
    if not args.data:
        ap.error("give data files or --shards")

    torch.manual_seed(args.seed)
    random.seed(args.seed)
    t0 = time.time()
    policy = args.policy_weight > 0
    d = load(args.data, args.cache_dir, args.future_plies, args.frozen, moves=policy)
    n = len(d["scores"])
    # Validation holds whole games, about 2%, chosen by each game's stable key. So no game has
    # positions on both sides, and the same games stay held out as data grows and from one network
    # generation to the next. Networks trained before this split (net8 and earlier) used a random
    # one, so they did train on some of these games. --seed now sets only initialisation and order.
    games = d.pop("ngames")
    is_val = d.pop("is_val")
    val, train = np.flatnonzero(is_val).astype(np.int32), np.flatnonzero(~is_val).astype(np.int32)
    moves_text = f"; {np.mean(d['pfrom'] >= 0):.0%} have the played move" if policy else ""
    print(f"{n} unique positions from {games} games ({len(train)} train, {len(val)} validation), "
          f"loaded in {time.time() - t0:.0f}s{moves_text}", flush=True)

    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True
    dev = torch.device("cuda")
    # Positions are stored compactly (24 bytes, see encode) and decoded and flipped per batch on the
    # GPU. Up to --gpu-data-gb everything per position lives on the GPU. Above it, everything per
    # position (positions, targets, indices, the shuffle) stays in host RAM, and each batch is gathered
    # there and copied over: at 537M positions the targets and indices alone, with a GPU shuffle,
    # passed a 16 GB card, and Windows paged GPU memory to RAM instead.
    if "feats" in d:  # load_at_once keeps the feature lists
        d["occ"], d["pcs"] = encode(d.pop("feats"))
    on_gpu = d["occ"].nbytes + d["pcs"].nbytes <= args.gpu_data_gb * 1e9
    data_dev = dev if on_gpu else torch.device("cpu")
    occ_t = torch.from_numpy(d["occ"].view(np.int64)).to(data_dev)
    pcs_t = torch.from_numpy(d["pcs"]).to(data_dev)
    white_t = torch.from_numpy(d["white"]).to(data_dev).bool()
    flip_t = torch.from_numpy(FLIP).to(dev)
    # Targets are computed on the GPU in either case (chunk by chunk), so both modes train on the
    # same float32 values.
    target = torch.empty(n, device=data_dev)
    future_t = torch.empty(n, device=data_dev)
    for s in range(0, n, 1 << 24):
        sl = slice(s, min(s + (1 << 24), n))
        w = torch.from_numpy(d["white"][sl]).to(dev).bool()
        score = torch.from_numpy(d["scores"][sl]).to(dev) * (w.float() * 2 - 1)
        result_w = torch.from_numpy(d["results"][sl]).to(dev)
        target[sl] = (args.lam * torch.sigmoid(score / SCALE) + (1 - args.lam) * torch.where(w, result_w, 1 - result_w)).to(data_dev)
        future_w = torch.from_numpy(d["future"][sl]).to(dev)
        future_t[sl] = torch.where(w, future_w, 1 - future_w).to(data_dev)
    if policy:
        pfrom_t = torch.from_numpy(d["pfrom"].astype(np.int64)).to(data_dev)
        pto_t = torch.from_numpy(d["pto"].astype(np.int64)).to(data_dev)
    del d

    def to_dev(x):
        return x.to(dev, non_blocking=True)

    bucket_map = KING_BUCKET_MAPS[args.king_buckets] if args.king_buckets > 0 else None
    bucket_lut_t = torch.tensor(bucket_map, dtype=torch.int64, device=dev) if bucket_map is not None else None

    def inputs(idx, mirror=args.mirror):  # idx on data_dev
        return views(decode(to_dev(occ_t[idx]), to_dev(pcs_t[idx])), to_dev(white_t[idx]), flip_t, mirror, bucket_lut_t)

    train_t, val_t = torch.from_numpy(train).to(data_dev), torch.from_numpy(val).to(data_dev)
    teacher = args.teacher is not None
    if teacher:
        teacher_t = teacher_predictions(args.teacher, inputs, n, dev, data_dev)
        tv = torch.mean((teacher_t[val_t] - target[val_t]) ** 2).item()
        print(f"teacher {os.path.basename(args.teacher)}: validation loss {tv:.5f} on this run's target", flush=True)

    net = Net(args.hidden, aux=args.aux_weight > 0, policy=args.policy_weight > 0, teacher=teacher,
              dense=args.ft == "dense", king_buckets=args.king_buckets).to(dev)
    opt = torch.optim.Adam(net.parameters(), lr=args.lr, fused=(args.king_buckets > 0))
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs)
    zero = torch.zeros((), device=dev)

    def losses(idx):
        main, aux, pol, teach = net(*inputs(idx))
        main_loss = torch.mean((torch.sigmoid(main) - to_dev(target[idx])) ** 2)
        aux_loss = torch.mean((torch.sigmoid(aux) - to_dev(future_t[idx])) ** 2) if aux is not None else zero
        pol_loss = zero
        if pol is not None:
            f, t = to_dev(pfrom_t[idx]), to_dev(pto_t[idx])
            ok = f >= 0
            if ok.any():
                ce = torch.nn.functional.cross_entropy
                pol_loss = ce(pol[ok, :64], f[ok]) + ce(pol[ok, 64:], t[ok])
        teach_loss = torch.mean((torch.sigmoid(teach) - to_dev(teacher_t[idx])) ** 2) if teach is not None else zero
        return main_loss, aux_loss, pol_loss, teach_loss

    shuffle = torch.Generator().manual_seed(args.seed)  # on the CPU: the same order in either mode
    for epoch in range(1, args.epochs + 1):
        net.train()
        order = train_t[torch.randperm(len(train_t), generator=shuffle, dtype=torch.int32).to(data_dev)]
        total = torch.zeros((), dtype=torch.float64, device=dev)  # on the GPU: see train_streaming
        for i in range(0, len(order), args.batch):
            idx = order[i:i + args.batch]
            opt.zero_grad()
            main_loss, aux_loss, pol_loss, teach_loss = losses(idx)
            (main_loss + args.aux_weight * aux_loss + args.policy_weight * pol_loss
             + args.teacher_weight * teach_loss).backward()
            opt.step()
            net.clip()
            total += main_loss.detach().double() * len(idx)
        total = total.item()
        sched.step()
        net.eval()
        v = va = vp = vt = 0.0
        with torch.no_grad():
            for i in range(0, len(val_t), 65536):
                idx = val_t[i:i + 65536]
                main_loss, aux_loss, pol_loss, teach_loss = losses(idx)
                v += main_loss.item() * len(idx)
                va += aux_loss.item() * len(idx)
                vp += pol_loss.item() * len(idx)
                vt += teach_loss.item() * len(idx)
        aux_text = f" aux {va / len(val):.5f}" if args.aux_weight > 0 else ""
        aux_text += f" policy {vp / len(val):.3f}" if args.policy_weight > 0 else ""
        aux_text += f" teacher {vt / len(val):.5f}" if teacher else ""
        print(f"epoch {epoch:3d} train {total / len(train):.5f} val {v / len(val):.5f}{aux_text}  "
              f"({time.time() - t0:.0f}s)", flush=True)

    export(net.cpu(), args.out, args.mirror, args.king_buckets, bucket_map)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
