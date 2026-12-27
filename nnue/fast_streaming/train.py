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
--output-curve, the main head's sigmoid(output) becomes a curve that is flat around a draw, fitted for each
output bucket (tables in nnue/curves; only for a stage on game results alone). With
--output-form parts16, the main head gets a small hidden layer beside it, which reads the head's own part sums. With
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
import json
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
BWD_ROWS, BWD_LANES = 64, 16  # rows (at most 64) and groups of 4 unit pairs a block of threat_net_bwd takes
# It runs 256 threads a block: at 512 its 72 registers a thread let one block fit on a processor, and it takes 1.5 times as long.
OUT_BUCKETS = 8  # of a --threat-inputs network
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
def fast_nnue_module(parts=False):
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
    __device__ __forceinline__ float4 unpack4_f16(uint2 p) {
        return make_float4(f16_to_f32((unsigned short)(p.x & 0xFFFFu)), f16_to_f32((unsigned short)(p.x >> 16)),
                           f16_to_f32((unsigned short)(p.y & 0xFFFFu)), f16_to_f32((unsigned short)(p.y >> 16)));
    }
    // Four gradient sums in one instruction (each float is atomic by itself), about 1.4 times the speed of four
    // atomicAdd calls in the backward pass. p must be 16-byte aligned global memory.
    __device__ __forceinline__ void atomic_add4(float* p, float a, float b, float c, float d) {
        if (a != 0.0f || b != 0.0f || c != 0.0f || d != 0.0f)
            asm volatile("red.global.add.v4.f32 [%0], {%1, %2, %3, %4};" :: "l"(p), "f"(a), "f"(b), "f"(c), "f"(d) : "memory");
    }
    __device__ __forceinline__ float clamp01(float x) { return fminf(fmaxf(x, 0.0f), 1.0f); }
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
                atomic_add4(gw, g0, g1, g2, g3);
            }
        }
        if (gb0 != 0.0f) atomicAdd(grad_bias + h + 0, gb0);
        if (gb1 != 0.0f) atomicAdd(grad_bias + h + 1, gb1);
        if (gb2 != 0.0f) atomicAdd(grad_bias + h + 2, gb2);
        if (gb3 != 0.0f) atomicAdd(grad_bias + h + 3, gb3);
    }

    __global__ void sparse_ft_pw_fwd_v2(
        const int* __restrict__ feats,
        const uint2* __restrict__ weight4,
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
                const uint2* wrow = weight4 + (size_t)idx * H4;
                float4 w0 = unpack4_f16(wrow[h4]);
                float4 w1 = unpack4_f16(wrow[h4 + halfH4]);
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
                atomic_add4(gw, g00, g01, g02, g03);
                atomic_add4(gw + halfH, g10, g11, g12, g13);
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

    // Rows with the same king bucket (they share weight rows), then the same side and output bucket, get the same key.
    __global__ void row_keys(const int* __restrict__ feats, const long long* __restrict__ bucket, unsigned char* __restrict__ key, int N) {
        const int row = blockIdx.x * blockDim.x + threadIdx.x;
        if (row >= N) return;
        const bool other = row >= N / 2;
        key[row] = feats[(size_t)row * 32] / 768 * 16 + (other ? OUTB : 0) + (int)bucket[other ? row - N / 2 : row];
    }

    // First layer, pairwise product and heads of a --threat-inputs network. A row is one side's view of a position (the
    // side to move's in the first half); only its output bucket's weights are used, so the hidden layer is never stored:
    // `part` gets each view's share of each head, and `pre_out` what the backward pass needs.
    __global__ void threat_net_fwd(
        const long long* __restrict__ order, const int* __restrict__ feats, const int* __restrict__ tfeats, const unsigned char* __restrict__ key,
        const uint2* __restrict__ weight4, const uint2* __restrict__ tweight4, const float4* __restrict__ bias4, const float4* __restrict__ head4,
        uint2* __restrict__ pre_out, float* __restrict__ part,
        int N, int H4, int T4, int heads
        #if PARTS
        , float* __restrict__ lanes
        #endif
    ) {
        __shared__ int s_feat[32], s_thr[MAXT];
        const int tid = threadIdx.x, halfH4 = H4 >> 1, halfT4 = T4 >> 1, h4 = blockIdx.y * 128 + tid, k = key[blockIdx.x];
        const size_t row = order[blockIdx.x];
        if (tid < 32) s_feat[tid] = feats[row * 32 + tid];
        for (int i = tid; i < MAXT; i += 128) s_thr[i] = tfeats[row * MAXT + i];
        __syncthreads();
        float sum[MAXHEADS] = {0.0f, 0.0f, 0.0f};
        #if PARTS
        float lane_xy = 0.0f, lane_zw = 0.0f;
        #endif
        if (h4 < halfH4) {
            float4 a0 = bias4[h4], a1 = bias4[h4 + halfH4];
            #define ADD(table, half) { const uint2* wrow = table; const float4 w0 = unpack4_f16(wrow[h4]), w1 = unpack4_f16(wrow[h4 + half]); \
                a0.x += w0.x; a0.y += w0.y; a0.z += w0.z; a0.w += w0.w; a1.x += w1.x; a1.y += w1.y; a1.z += w1.z; a1.w += w1.w; }
            for (int i = 0; i < 32 && s_feat[i] >= 0; ++i) ADD(weight4 + (size_t)s_feat[i] * H4, halfH4)
            for (int i = 0; i < MAXT && h4 < halfT4 && s_thr[i] >= 0; ++i) ADD(tweight4 + (size_t)s_thr[i] * T4, halfT4)
            #undef ADD
            pre_out[row * H4 + h4] = pack4_f16(a0.x, a0.y, a0.z, a0.w);
            pre_out[row * H4 + h4 + halfH4] = pack4_f16(a1.x, a1.y, a1.z, a1.w);
            const float x = clamp01(a0.x) * clamp01(a1.x), y = clamp01(a0.y) * clamp01(a1.y);
            const float z = clamp01(a0.z) * clamp01(a1.z), w = clamp01(a0.w) * clamp01(a1.w);
            const float4* o = head4 + (size_t)(k & 7) * H4 + (k & 8 ? halfH4 : 0) + h4;
            #if PARTS
            lane_xy = x * o->x + y * o->y; lane_zw = z * o->z + w * o->w;
            #endif
            #pragma unroll
            for (int q = 0; q < MAXHEADS; ++q, o += OUTB * H4)
                if (q < heads) { const float4 c = *o; sum[q] = x * c.x + y * c.y + z * c.z + w * c.w; }
        }
        #pragma unroll
        for (int q = 0; q < MAXHEADS; ++q) {
            if (q >= heads) break;
            for (int d = 16; d; d >>= 1) sum[q] += __shfl_down_sync(0xffffffffu, sum[q], d);
            if (tid % 32 == 0) atomicAdd(part + (size_t)q * N + row, sum[q]);
        }
        #if PARTS
        for (int d = 16; d >= 4; d >>= 1) { lane_xy += __shfl_down_sync(0xffffffffu, lane_xy, d); lane_zw += __shfl_down_sync(0xffffffffu, lane_zw, d); }
        if (tid % 32 < 4) { atomicAdd(lanes + row * 8 + 2 * (tid & 3), lane_xy); atomicAdd(lanes + row * 8 + 2 * (tid & 3) + 1, lane_zw); }
        #endif
    }

    #if PARTS
    // --output-form parts16. `lanes` holds each view's share of the main output in 8 parts: pair i belongs to lane (i >> 1) & 7.
    // The 16 parts of a position and its material feed 16 hidden units, whose output is added to the linear one.
    struct Form { float r[16][16], b[16], d[12][16], v[OUTB][16]; }; // ThreatTrainer.form
    __device__ __forceinline__ void hidden_units(
        const Form* f, const float* lanes, const float* size, int facts, int i, int n, float* x, float* t
    ) {
        for (int j = 0; j < 16; ++j) x[j] = lanes[(size_t)(j < 8 ? i : i + n) * 8 + (j & 7)] / size[j];
        for (int m = 0; m < 16; ++m) {
            t[m] = f->b[m] + f->d[facts & 3][m] + f->d[4 + (facts >> 2 & 3)][m] + f->d[8 + (facts >> 4)][m];
            for (int j = 0; j < 16; ++j) t[m] += f->r[m][j] * x[j];
        }
    }

    // Adds the hidden layer's output to `part`. `facts` gets three facts of 2 bits about the material, the same for both sides:
    // pawns apart (3 = 3 or more); pieces equal, one minor for another, worth within 2, more; queens on + 2 * opposite bishops.
    __global__ void parts_out(
        const float* __restrict__ lanes, const int* __restrict__ feats, const long long* __restrict__ bucket,
        const Form* __restrict__ f, const float* __restrict__ size, int* __restrict__ facts, float* __restrict__ part, int n
    ) {
        const int i = blockIdx.x * blockDim.x + threadIdx.x;
        if (i >= n) return;
        int d[6] = {0, 0, 0, 0, 0, 0}, bishops[2] = {0, 0}, dark = 0, queens = 0;
        for (int k = 0; k < 32; ++k) {
            const int id = feats[(size_t)i * 32 + k];
            if (id < 0) break;
            const int type = id / 64 % 6, theirs = id / 384 % 2;
            d[type] += theirs ? -1 : 1;
            if (type == 2) { ++bishops[theirs]; dark ^= (id >> 3 ^ id) & 1; }
            if (type == 4) queens = 1;
        }
        const int minors = d[1] + d[2], worth = 3 * minors + 5 * d[3] + 9 * d[4];
        const int pieces = !(d[1] | d[2] | d[3] | d[4]) ? 0 : !(minors | d[3] | d[4]) ? 1 : abs(worth) <= 2 ? 2 : 3;
        const int opposite = bishops[0] == 1 && bishops[1] == 1 && dark;
        facts[i] = min(abs(d[0]), 3) | pieces << 2 | (queens + 2 * opposite) << 4;
        float x[16], t[16], y = 0.0f;
        hidden_units(f, lanes, size, facts[i], i, n, x, t);
        for (int m = 0; m < 16; ++m) y += clamp01(t[m]) * f->v[bucket[i]][m];
        part[i] += y;
    }

    // The gradient of parts_out from the loss's, `dy`: of the hidden layer's numbers, and of each part of the main output in `lane_dy`.
    __global__ void parts_grad(
        const float* __restrict__ lanes, const long long* __restrict__ bucket, const Form* __restrict__ f, const float* __restrict__ size,
        const int* __restrict__ facts, const float* __restrict__ dy, float* __restrict__ lane_dy, Form* __restrict__ grad, int n
    ) {
        __shared__ float x[128][16], dt[128][16], dv[128][16];
        __shared__ int fact[128], set[128];
        const int tid = threadIdx.x, first = blockIdx.x * 128, i = first + tid, rows = min(128, n - first);
        if (i < n) {
            float t[16];
            fact[tid] = facts[i]; set[tid] = (int)bucket[i];
            hidden_units(f, lanes, size, facts[i], i, n, x[tid], t);
            for (int m = 0; m < 16; ++m) {
                dv[tid][m] = dy[i] * clamp01(t[m]);
                dt[tid][m] = t[m] > 0.0f && t[m] < 1.0f ? dy[i] * f->v[bucket[i]][m] : 0.0f;
            }
            for (int j = 0; j < 16; ++j) {
                float s = 0.0f;
                for (int m = 0; m < 16; ++m) s += dt[tid][m] * f->r[m][j];
                lane_dy[(size_t)(j < 8 ? i : i + n) * 8 + (j & 7)] = s / size[j];
            }
        }
        __syncthreads();
        for (int e = tid; e < 37 * 16; e += 128) { // number e of Form: row k of its 16 + 1 + 12 + OUTB rows
            const int k = e >> 4, m = e & 15;
            float s = 0.0f;
            for (int p = 0; p < rows; ++p)
                if (k < 16) s += dt[p][k] * x[p][m];
                else if (k == 16 || (k < 29 && (fact[p] >> (k - 17) / 4 * 2 & 3) == (k - 17) % 4)) s += dt[p][m];
                else if (k >= 29 && set[p] == k - 29) s += dv[p][m];
            atomicAdd((float*)grad + e, s);
        }
    }
    #endif

    // For each block of GR rows of `order`: the distinct weight rows they use, and which of them use each one (bit r = the
    // r-th row of the block). A weight row that finds no free slot in the hash table is listed again, which costs a little time.
    __global__ void group_rows(
        const long long* __restrict__ order, const int* __restrict__ feats,
        int* __restrict__ out_row, unsigned long long* __restrict__ out_mask, int* __restrict__ out_count,
        int N, int width
    ) {
        __shared__ int key[SLOTS], count;
        __shared__ unsigned long long mask[SLOTS];
        const int row0 = blockIdx.x * GR, rows = min(GR, N - row0), tid = threadIdx.x;
        const size_t out = (size_t)row0 * width;
        for (int i = tid; i < SLOTS; i += blockDim.x) { key[i] = -1; mask[i] = 0ULL; }
        if (tid == 0) count = 0;
        __syncthreads();
        for (int e = tid; e < rows * width; e += blockDim.x) {
            const int r = e / width, idx = feats[(size_t)order[row0 + r] * width + e % width];
            if (idx < 0) continue;
            unsigned slot = (unsigned)idx * 2654435761u >> 16;
            int probe = 0;
            for (; probe < 16; ++probe, ++slot) {
                const int seen = atomicCAS(&key[slot % SLOTS], -1, idx);
                if (seen == -1 || seen == idx) { atomicOr(&mask[slot % SLOTS], 1ULL << r); break; }
            }
            if (probe == 16) { const int k = atomicAdd(&count, 1); out_row[out + k] = idx; out_mask[out + k] = 1ULL << r; }
        }
        __syncthreads();
        for (int i = tid; i < SLOTS; i += blockDim.x)
            if (key[i] >= 0) { const int k = atomicAdd(&count, 1); out_row[out + k] = key[i]; out_mask[out + k] = mask[i]; }
        __syncthreads();
        if (tid == 0) out_count[blockIdx.x] = count;
    }

    // The gradient of threat_net_fwd; `dy` is the loss's gradient for each head and position. A block takes GR rows and GL
    // groups of 4 unit pairs, and sums the rows that share a weight row (see group_rows) before it adds them to the table,
    // because this pass costs what its atomic adds cost.
    __global__ void threat_net_bwd(
        const long long* __restrict__ order, const unsigned char* __restrict__ key,
        const uint2* __restrict__ pre_out, const float4* __restrict__ head4, const float* __restrict__ dy,
        float* __restrict__ grad_weight, const int* __restrict__ rows_p, const unsigned long long* __restrict__ mask_p, const int* __restrict__ count_p,
        float* __restrict__ grad_tweight, const int* __restrict__ rows_t, const unsigned long long* __restrict__ mask_t, const int* __restrict__ count_t,
        float* __restrict__ grad_bias, float* __restrict__ grad_head,
        int N, int H, int T, int heads
        #if PARTS
        , const float* __restrict__ lane_dy
        #endif
    ) {
        __shared__ float4 g_lo[GR * GL], g_hi[GR * GL];
        __shared__ unsigned long long live_rows[GL];
        const int row0 = blockIdx.x * GR, rows = min(GR, N - row0);
        const int tid = threadIdx.x, lane = tid % GL, worker = tid / GL, workers = blockDim.x / GL, each = GR / workers;
        const int H4 = H >> 2, halfH4 = H >> 3, h4 = blockIdx.y * GL + lane, h = h4 << 2;
        const bool used = h4 < halfH4;
        const float4 zero = make_float4(0.0f, 0.0f, 0.0f, 0.0f);
        const int from = worker * each, to = min(rows, from + each);
        for (int q = 0; q < heads; ++q) {
            // Heads' weights: each thread sums its rows, then one in 8 adds up 8 threads' sums. `order` puts rows of one
            // output bucket and side (the low 4 bits of key) together, so few sums are split.
            #define HEAD_GRAD(k, t) atomic_add4(grad_head + ((size_t)q * OUTB + ((k) & 7)) * H + ((k) & 8 ? H >> 1 : 0) + h, t.x, t.y, t.z, t.w)
            float4 t = zero;
            for (int r = from; r < to && used; ++r) {
                const size_t row = order[row0 + r];
                const float4 a = unpack4_f16(pre_out[row * H4 + h4]), b = unpack4_f16(pre_out[row * H4 + h4 + halfH4]);
                float d = dy[(size_t)q * (N / 2) + row % (N / 2)], e = d; // of pairs x and y, and of z and w: a lane each
                #if PARTS
                if (q == 0) { d += lane_dy[row * 8 + 2 * (h4 & 3)]; e += lane_dy[row * 8 + 2 * (h4 & 3) + 1]; }
                #endif
                if (r > from && ((key[row0 + r] ^ key[row0 + r - 1]) & 15)) { HEAD_GRAD(key[row0 + r - 1], t); t = zero; }
                t.x += d * clamp01(a.x) * clamp01(b.x); t.y += d * clamp01(a.y) * clamp01(b.y);
                t.z += e * clamp01(a.z) * clamp01(b.z); t.w += e * clamp01(a.w) * clamp01(b.w);
            }
            __syncthreads();
            g_lo[worker * GL + lane] = t;
            __syncthreads();
            if (used && worker % 8 == 0) {
                t = zero;
                for (int w = worker; w < worker + 8 && w * each < rows; ++w) {
                    const float4 a = g_lo[w * GL + lane];
                    const int last = min(rows, (w + 1) * each) - 1, next = min(rows, (w + 2) * each) - 1;
                    t.x += a.x; t.y += a.y; t.z += a.z; t.w += a.w;
                    if (w + 1 == worker + 8 || next == last || ((key[row0 + last] ^ key[row0 + next]) & 15)) { HEAD_GRAD(key[row0 + last], t); t = zero; }
                }
            }
            __syncthreads();
            #undef HEAD_GRAD
        }
        if (tid < GL) live_rows[tid] = 0ULL;
        __syncthreads();
        float4 b_lo = zero, b_hi = zero;
        for (int r = from; r < to && used; ++r) {
            const size_t row = order[row0 + r];
            float4 ga = zero;
            for (int q = 0; q < heads; ++q) {
                float d = dy[(size_t)q * (N / 2) + row % (N / 2)], e = d;
                #if PARTS
                if (q == 0) { d += lane_dy[row * 8 + 2 * (h4 & 3)]; e += lane_dy[row * 8 + 2 * (h4 & 3) + 1]; }
                #endif
                const float4 c = head4[(size_t)(q * OUTB + (key[row0 + r] & 7)) * H4 + (key[row0 + r] & 8 ? halfH4 : 0) + h4];
                ga.x += d * c.x; ga.y += d * c.y; ga.z += e * c.z; ga.w += e * c.w;
            }
            const float4 a = unpack4_f16(pre_out[row * H4 + h4]), b = unpack4_f16(pre_out[row * H4 + h4 + halfH4]);
            float4 lo, hi;
            #define PAIR(c) lo.c = (a.c > 0.0f && a.c < 1.0f) ? ga.c * clamp01(b.c) : 0.0f; hi.c = (b.c > 0.0f && b.c < 1.0f) ? ga.c * clamp01(a.c) : 0.0f; \
                            b_lo.c += lo.c; b_hi.c += hi.c;
            PAIR(x) PAIR(y) PAIR(z) PAIR(w)
            #undef PAIR
            g_lo[r * GL + lane] = lo; g_hi[r * GL + lane] = hi;
            if (lo.x != 0.0f || lo.y != 0.0f || lo.z != 0.0f || lo.w != 0.0f || hi.x != 0.0f || hi.y != 0.0f || hi.z != 0.0f || hi.w != 0.0f)
                atomicOr(&live_rows[lane], 1ULL << r);
        }
        __syncthreads();
        if (!used) return;
        atomic_add4(grad_bias + h, b_lo.x, b_lo.y, b_lo.z, b_lo.w);
        atomic_add4(grad_bias + h + (H >> 1), b_hi.x, b_hi.y, b_hi.z, b_hi.w);
        const unsigned long long live = live_rows[lane];
        for (int threats = 0; threats < 2; ++threats) {
            const int width = threats ? T : H, count = (threats ? count_t : count_p)[blockIdx.x];
            const size_t list = (size_t)row0 * (threats ? MAXT : 32);
            const int* idx = (threats ? rows_t : rows_p) + list;
            const unsigned long long* mask = (threats ? mask_t : mask_p) + list;
            float* table = threats ? grad_tweight : grad_weight;
            for (int k = worker; k < count && h < (width >> 1); k += workers) {
                unsigned long long m = mask[k] & live;
                if (!m) continue;
                float4 lo = make_float4(0.0f, 0.0f, 0.0f, 0.0f), hi = lo;
                for (; m; m &= m - 1) {
                    const int c = (__ffsll(m) - 1) * GL + lane;
                    const float4 a = g_lo[c], b = g_hi[c];
                    lo.x += a.x; lo.y += a.y; lo.z += a.z; lo.w += a.w;
                    hi.x += b.x; hi.y += b.y; hi.z += b.z; hi.w += b.w;
                }
                float* gw = table + (size_t)idx[k] * width + h;
                atomic_add4(gw, lo.x, lo.y, lo.z, lo.w);
                atomic_add4(gw + (width >> 1), hi.x, hi.y, hi.z, hi.w);
            }
        }
    }

    // Squared error of each head's win probability, summed into `sums`, and its gradient times the head's weight for the mean
    // over the batch. `part` holds each view's share of each output and is zeroed for the next forward pass.
    __global__ void head_losses(
        float* __restrict__ part, const float* __restrict__ bias, const long long* __restrict__ bucket,
        const float* target0, const float* target1, const float* target2, float weight0, float weight1, float weight2,
        float* __restrict__ dy, float* __restrict__ grad_bias, double* __restrict__ sums, int n, int heads
    ) {
        __shared__ float s_bias[MAXHEADS * OUTB], s_sum[MAXHEADS];
        const int tid = threadIdx.x, i = blockIdx.x * blockDim.x + tid;
        const float* target[MAXHEADS] = {target0, target1, target2};
        const float weight[MAXHEADS] = {weight0, weight1, weight2};
        if (tid < MAXHEADS * OUTB) s_bias[tid] = 0.0f;
        if (tid < MAXHEADS) s_sum[tid] = 0.0f;
        __syncthreads();
        for (int q = 0; q < heads && i < n; ++q) {
            float* p = part + (size_t)q * 2 * n + i;
            const int b = (int)bucket[i];
            const float y = 1.0f / (1.0f + expf(-(p[0] + p[n] + bias[q * OUTB + b]))), e = y - target[q][i];
            const float d = 2.0f * weight[q] / n * e * y * (1.0f - y);
            p[0] = p[n] = 0.0f;
            dy[(size_t)q * n + i] = d;
            atomicAdd(&s_bias[q * OUTB + b], d);
            atomicAdd(&s_sum[q], e * e);
        }
        __syncthreads();
        if (tid < heads * OUTB) atomicAdd(grad_bias + tid, s_bias[tid]);
        if (tid < heads) atomicAdd(sums + tid, (double)s_sum[tid]);
    }

    // Adam as torch's fused kernel computes it; the gradient is zeroed for the next backward pass.
    struct Adam { float step_size, beta1, beta2, root_bias2, eps, lim, ema; };
    __device__ __forceinline__ float adam1(float p, float g, float& m, float& v, const Adam& c) {
        m = m - (m - g) * (1.0f - c.beta1);
        v = c.beta2 * v + (1.0f - c.beta2) * g * g;
        return p - c.step_size * m / (sqrtf(v) / c.root_bias2 + c.eps);
    }
    __device__ __forceinline__ float clampf(float x, float lim) { return fminf(fmaxf(x, -lim), lim); }
    __device__ __forceinline__ float4 adam4(float4 p, float4 g, float4* m, float4* v, const Adam& c) {
        float4 a = *m, b = *v;
        p.x = adam1(p.x, g.x, a.x, b.x, c); p.y = adam1(p.y, g.y, a.y, b.y, c);
        p.z = adam1(p.z, g.z, a.z, b.z, c); p.w = adam1(p.w, g.w, a.w, b.w, c);
        *m = a; *v = b;
        return p;
    }
    __device__ __forceinline__ void ema4(float4* e, float4 p, const Adam& c) {
        float4 a = *e;
        a.x += c.ema * (p.x - a.x); a.y += c.ema * (p.y - a.y); a.z += c.ema * (p.z - a.z); a.w += c.ema * (p.w - a.w);
        *e = a;
    }

    __device__ __forceinline__ float4 scale4(float4 a, float s) { return make_float4(a.x * s, a.y * s, a.z * s, a.w * s); }

    // One pass over a weight table instead of six (gradient zeroing and summing, Adam, clip, EMA, half conversion).
    __global__ void update_factorized(
        float4* __restrict__ base, float4* __restrict__ base_m, float4* __restrict__ base_v, float4* base_ema,
        float4* __restrict__ res, float4* __restrict__ res_m, float4* __restrict__ res_v, float4* res_ema,
        float4* __restrict__ grad, uint2* __restrict__ half,
        int K, int n4, float shrink, float step_size, float beta1, float beta2, float root_bias2, float eps, float lim, float ema
    ) {
        const Adam c = {step_size, beta1, beta2, root_bias2, eps, lim, ema};
        int i = blockIdx.x * blockDim.x + threadIdx.x;
        if (i >= n4) return;
        float4 g[MAXK], sum = make_float4(0.0f, 0.0f, 0.0f, 0.0f);
        for (int k = 0; k < K; ++k) {
            g[k] = grad[(size_t)k * n4 + i];
            grad[(size_t)k * n4 + i] = make_float4(0.0f, 0.0f, 0.0f, 0.0f);
            sum.x += g[k].x; sum.y += g[k].y; sum.z += g[k].z; sum.w += g[k].w;
        }
        float4 b = adam4(scale4(base[i], shrink), sum, base_m + i, base_v + i, c);
        b.x = clampf(b.x, lim); b.y = clampf(b.y, lim); b.z = clampf(b.z, lim); b.w = clampf(b.w, lim);
        base[i] = b;
        if (base_ema) ema4(base_ema + i, b, c);
        for (int k = 0; k < K; ++k) {
            size_t j = (size_t)k * n4 + i;
            float4 r = adam4(scale4(res[j], shrink), g[k], res_m + j, res_v + j, c);
            r.x = clampf(r.x + b.x, lim) - b.x; r.y = clampf(r.y + b.y, lim) - b.y;
            r.z = clampf(r.z + b.z, lim) - b.z; r.w = clampf(r.w + b.w, lim) - b.w;
            res[j] = r;
            if (res_ema) ema4(res_ema + j, r, c);
            half[j] = pack4_f16(r.x + b.x, r.y + b.y, r.z + b.z, r.w + b.w);
        }
    }

    // The same for a plain table. Only its first clipped4 groups are clipped.
    __global__ void update_table(
        float4* __restrict__ w, float4* __restrict__ m, float4* __restrict__ v, float4* w_ema,
        float4* __restrict__ grad, uint2* half,
        int n4, int clipped4, float step_size, float beta1, float beta2, float root_bias2, float eps, float lim, float ema
    ) {
        const Adam c = {step_size, beta1, beta2, root_bias2, eps, lim, ema};
        int i = blockIdx.x * blockDim.x + threadIdx.x;
        if (i >= n4) return;
        float4 p = adam4(w[i], grad[i], m + i, v + i, c);
        grad[i] = make_float4(0.0f, 0.0f, 0.0f, 0.0f);
        if (i < clipped4) { p.x = clampf(p.x, lim); p.y = clampf(p.y, lim); p.z = clampf(p.z, lim); p.w = clampf(p.w, lim); }
        w[i] = p;
        if (w_ema) ema4(w_ema + i, p, c);
        if (half) half[i] = pack4_f16(p.x, p.y, p.z, p.w);
    }

    }
    """
    mod = cupy.RawModule(code=f"#define GR {BWD_ROWS}\n#define GL {BWD_LANES}\n#define SLOTS 2048\n#define OUTB {OUT_BUCKETS}\n#define MAXHEADS 3\n#define MAXK {max(KING_BUCKET_MAPS)}\n#define MAXT {MAX_THREATS}\n#define PARTS {int(parts)}\n" + code)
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
def threat_kernels(parts=False):
    """Kernels of a --threat-inputs network, by name, from the same module as fast_nnue_kernels(); with `parts` from one compiled
    for --output-form parts16."""
    names = ("decode_full_threats", "row_keys", "threat_net_fwd", "head_losses", "group_rows", "threat_net_bwd",
             "update_factorized", "update_table") + (("parts_out", "parts_grad") if parts else ())
    return {n: fast_nnue_module(parts).get_function(n) for n in names}


def ptr(t):
    """A contiguous tensor's address as a kernel argument. A cupy view of it costs Python several times as much."""
    return np.uint64(t.data_ptr())


# head_losses with --output-curve: the main head's points are 0.5 * (sigmoid(a * x - c) + sigmoid(a * x + c)) of its output x, where
# a = SCALE / S and c = o / S are its output bucket's pair in `curve`. The other heads keep sigmoid(x). A module of its own, so that a
# run without the option compiles exactly what it did before.
CURVE_CODE = r"""
    extern "C" __global__ void head_losses_curve(
        float* __restrict__ part, const float* __restrict__ bias, const long long* __restrict__ bucket,
        const float* target0, const float* target1, const float* target2, float weight0, float weight1, float weight2,
        float* __restrict__ dy, float* __restrict__ grad_bias, double* __restrict__ sums, int n, int heads,
        const float* __restrict__ curve
    ) {
        __shared__ float s_bias[MAXHEADS * OUTB], s_sum[MAXHEADS];
        const int tid = threadIdx.x, i = blockIdx.x * blockDim.x + tid;
        const float* target[MAXHEADS] = {target0, target1, target2};
        const float weight[MAXHEADS] = {weight0, weight1, weight2};
        if (tid < MAXHEADS * OUTB) s_bias[tid] = 0.0f;
        if (tid < MAXHEADS) s_sum[tid] = 0.0f;
        __syncthreads();
        for (int q = 0; q < heads && i < n; ++q) {
            float* p = part + (size_t)q * 2 * n + i;
            const int b = (int)bucket[i];
            const float x = p[0] + p[n] + bias[q * OUTB + b], a = q ? 1.0f : curve[2 * b], c = q ? 0.0f : curve[2 * b + 1];
            const float lo = 1.0f / (1.0f + expf(-(a * x - c))), hi = 1.0f / (1.0f + expf(-(a * x + c)));
            const float e = 0.5f * (lo + hi) - target[q][i];
            const float d = 2.0f * weight[q] / n * e * 0.5f * a * (lo * (1.0f - lo) + hi * (1.0f - hi));
            p[0] = p[n] = 0.0f;
            dy[(size_t)q * n + i] = d;
            atomicAdd(&s_bias[q * OUTB + b], d);
            atomicAdd(&s_sum[q], e * e);
        }
        __syncthreads();
        if (tid < heads * OUTB) atomicAdd(grad_bias + tid, s_bias[tid]);
        if (tid < heads) atomicAdd(sums + tid, (double)s_sum[tid]);
    }
"""


@functools.cache
def curve_kernel():
    import cupy
    return cupy.RawModule(code=f"#define OUTB {OUT_BUCKETS}\n#define MAXHEADS 3\n" + CURVE_CODE).get_function("head_losses_curve")


def read_curve(path):
    """The pairs S, o of the 8 output buckets from --output-curve's file."""
    with open(path) as f:
        rows = [[float(x) for x in row] for row in json.load(f)["curve"]]
    if len(rows) != OUT_BUCKETS or any(len(row) != 2 or not (0 < row[0] < math.inf and 0 <= row[1] < math.inf) for row in rows):
        raise ValueError(f'"curve" must hold {OUT_BUCKETS} pairs S > 0, o >= 0')
    return rows


def curve_tensor(rows, dev):
    """SCALE / S and o / S of the 8 output buckets, from their pairs S, o."""
    assert len(rows) == OUT_BUCKETS and all(s > 0 and o >= 0 for s, o in rows), rows
    return torch.tensor([[SCALE / s, o / s] for s, o in rows], dtype=torch.float32, device=dev)


FORM_LR = 5.0   # the learning rate of the numbers of --output-form, which start from nothing, over the others'
FORM_CLIP = 3.9  # their limit; the engine takes 4.0


class ThreatTrainer:
    """Trains a --threat-inputs network by launching its kernels directly: through autograd and torch's optimizer, Python
    took longer to issue a step than a 5080 takes to run it.

    Checkpoints keep torch's format: `opt` holds the Adam state, and the parameters other than the two weight tables, with
    their state and EMA, become views of one flat array each (`small`: the heads' weights, their biases, the first layer's
    bias). Gradients live here, zero between steps. So do the half-precision weights the forward pass reads: they are
    current only while nothing else writes the parameters, so call refresh() after anything that does.

    `ft_decay` is AdamW's decoupled decay, on the piece weights only (base_ft and bucket_ft). The numbers of --output-form are a
    second flat array, `form`, laid out as the kernels' struct Form."""

    def __init__(self, net, opt, ema_params, decay, head_weights, ft_decay=0.0):
        self.net, self.opt, self.ema_weight, self.dev = net, opt, 1.0 - decay, net.ft_bias.device
        self.ft_decay = ft_decay
        heads = [x for x in (net.out, net.aux, net.teach) if x is not None]
        self.head_weights = [w for w, x in zip(head_weights, (net.out, net.aux, net.teach)) if x is not None]
        self.h, self.t = net.ft_bias.shape[0], net.full_threats.shape[1]
        assert self.h % 8 == 0 and self.t % 8 == 0 and self.t <= self.h
        where = {p: i for i, p in enumerate(net.parameters())}
        tables = [net.base_ft, net.bucket_ft, net.full_threats]
        small = [x.weight for x in heads] + [x.bias for x in heads] + [net.ft_bias]
        form = [net.extra_r, net.extra_b, net.extra_d, net.extra_v] if net.output_form else []
        arrays = [small, form] if form else [small]
        assert set(where) == set(tables + small + form)
        opt.step()  # does nothing without gradients, but the learning-rate schedule warns if it never happens
        started = [int(opt.state[p]["step"].item()) if opt.state[p] else 0 for p in where]
        assert len(set(started)) == 1
        self.steps = started[0]
        self.counts = torch.full((len(where),), float(self.steps), device=self.dev)
        moments = [[opt.state[p][k] if opt.state[p] else torch.zeros_like(p) for p in tables + small + form] for k in ("exp_avg", "exp_avg_sq")]
        ema = [ema_params[where[p]] for p in tables + small + form] if ema_params is not None else None

        def flat(tensors):
            whole = torch.cat([x.detach().reshape(-1) for x in tensors])
            return whole, [v.view_as(x) for v, x in zip(whole.split([x.numel() for x in tensors]), tensors)]
        wholes = []
        for tensors in arrays:
            whole, views = flat(tensors)
            wholes.append(whole)
            for p, v in zip(tensors, views):
                p.data = v
        self.small, self.form = wholes[0], wholes[1] if form else None
        columns = []  # exp_avg, exp_avg_sq and EMA, each as [base_ft, bucket_ft, full_threats, small] and form
        for i, column in enumerate(moments + ([ema] if ema else [])):
            flats = [flat(x) for x in (column[3:3 + len(small)], column[3 + len(small):]) if x]
            columns.append(column[:3] + [whole for whole, _ in flats])
            for p, v in zip(tables + small + form, column[:3] + [v for _, views in flats for v in views]):
                if i == 2:
                    ema_params[where[p]] = v
                else:
                    opt.state[p].update({("exp_avg", "exp_avg_sq")[i]: v, "step": self.counts[where[p]]})
        self.state = [[ptr(w), *map(ptr, rest), *([] if ema else [np.uint64(0)])]
                      for w, *rest in zip([p.detach() for p in tables] + wholes, *columns)]
        self.keep = columns
        self.grad = torch.zeros((net.king_buckets * PAD, self.h), device=self.dev)
        self.threat_grad, self.small_grad = torch.zeros_like(net.full_threats), torch.zeros_like(self.small)
        self.half, self.threat_half = (torch.empty_like(x, dtype=torch.float16) for x in (self.grad, self.threat_grad))
        self.loss_sums = torch.zeros(3, dtype=torch.float64, device=self.dev)  # of each head, over the positions seen
        self.rows = 0
        self.curve = None  # curve_tensor() of --output-curve
        if form:
            self.form_grad, self.sized = torch.zeros_like(self.form), bool(net.part_size.any())
        self.refresh()

    @property
    def run(self):
        return threat_kernels() if self.form is None else threat_kernels(True)

    def refresh(self):
        with torch.no_grad():
            self.half.copy_((self.net.bucket_ft + self.net.base_ft).view(self.half.shape))
            self.threat_half.copy_(self.net.full_threats)

    def take_losses(self):
        """Each head's squared errors summed since the last call."""
        out = self.loss_sums.tolist()
        self.loss_sums.zero_()
        return out

    def _make_room(self, n):
        """Work arrays for n rows, two a position."""
        blocks = (n + BWD_ROWS - 1) // BWD_ROWS
        new = lambda shape, dtype: torch.zeros(shape, dtype=dtype, device=self.dev)
        lists = lambda width: [new(blocks * BWD_ROWS * width, torch.int32), new(blocks * BWD_ROWS * width, torch.int64), new(blocks, torch.int32)]
        self.rows, heads = n, len(self.head_weights)
        self.key, self.pre = new(n, torch.uint8), new((n, self.h), torch.float16)
        self.part, self.dy = new(heads * n, torch.float32), new(heads * (n // 2), torch.float32)
        self.pieces, self.threats = lists(32), lists(MAX_THREATS)
        if self.form is not None:
            self.lanes, self.lane_dy, self.facts = new((n, 8), torch.float32), new((n, 8), torch.float32), new(n // 2, torch.int32)

    def _form_output(self, ids, bucket, n):
        """Adds the hidden layer of --output-form to the main head's sums."""
        net = self.net
        if net.training and not self.sized:  # the parts are read in units of their usual size in the first batch
            net.part_size.copy_(self.lanes[:n].view(2, n // 2, 8).square().mean(1).sqrt().clamp_min(1e-3).view(16))
            self.sized = True
        self.run["parts_out"](((n // 2 + 255) // 256,), (256,), (
            ptr(self.lanes), ptr(ids), ptr(bucket), ptr(self.form), ptr(net.part_size), ptr(self.facts), ptr(self.part), n // 2))

    def forward(self, ids, threat_ids, bucket, targets):
        """Adds the batch's losses to loss_sums and leaves what backward() needs. `targets` are the heads' in their order."""
        n, h, t, heads, run = ids.shape[0], self.h, self.t, len(self.head_weights), self.run
        if n > self.rows:
            self._make_room(n)
        weights, biases = ptr(self.small), np.uint64(self.small.data_ptr() + 4 * heads * OUT_BUCKETS * h)
        ft_bias = np.uint64(int(biases) + 4 * heads * OUT_BUCKETS)
        run["row_keys"](((n + 255) // 256,), (256,), (ptr(ids), ptr(bucket), ptr(self.key), n))
        key, order = torch.sort(self.key[:n])
        lanes = () if self.form is None else (ptr(self.lanes.zero_()),)
        run["threat_net_fwd"]((n, (h // 8 + 127) // 128), (128,), (
            ptr(order), ptr(ids), ptr(threat_ids), ptr(key), ptr(self.half), ptr(self.threat_half), ft_bias, weights,
            ptr(self.pre), ptr(self.part), n, h // 4, t // 4, heads, *lanes))
        if lanes:
            self._form_output(ids, bucket, n)
        slots = range(3)
        grad_bias = np.uint64(self.small_grad.data_ptr() + 4 * heads * OUT_BUCKETS * h)
        loss, extra = (run["head_losses"], ()) if self.curve is None else (curve_kernel(), (ptr(self.curve),))
        loss(((n // 2 + 255) // 256,), (256,), (
            ptr(self.part), biases, ptr(bucket), *(ptr(targets[q]) if q < heads else np.uint64(0) for q in slots),
            *(np.float32(self.head_weights[q] if q < heads else 0) for q in slots),
            ptr(self.dy), grad_bias, ptr(self.loss_sums), n // 2, heads, *extra))
        return ids, threat_ids, key, order, bucket

    def backward(self, ids, threat_ids, key, order, bucket):
        """Adds the gradients to grad, threat_grad and small_grad."""
        n, h, t, heads, run = ids.shape[0], self.h, self.t, len(self.head_weights), self.run
        blocks = (n + BWD_ROWS - 1) // BWD_ROWS
        for feats, lists in ((ids, self.pieces), (threat_ids, self.threats)):
            run["group_rows"]((blocks,), (256,), (ptr(order), ptr(feats), *map(ptr, lists), n, feats.shape[1]))
        ft_bias = np.uint64(self.small_grad.data_ptr() + 4 * heads * OUT_BUCKETS * (h + 1))
        lane_dy = () if self.form is None else (ptr(self.lane_dy),)
        if lane_dy:
            run["parts_grad"](((n // 2 + 127) // 128,), (128,), (
                ptr(self.lanes), ptr(bucket), ptr(self.form), ptr(self.net.part_size), ptr(self.facts), ptr(self.dy), *lane_dy, ptr(self.form_grad), n // 2))
        run["threat_net_bwd"]((blocks, (h // 8 + BWD_LANES - 1) // BWD_LANES), (256,), (
            ptr(order), ptr(key), ptr(self.pre), ptr(self.small), ptr(self.dy), ptr(self.grad), *map(ptr, self.pieces),
            ptr(self.threat_grad), *map(ptr, self.threats), ft_bias, ptr(self.small_grad), n, h, t, heads, *lane_dy))

    def update(self):
        """Adam, clip and EMA, and the gradients back to zero, in one pass over each table."""
        self.steps += 1
        self.counts += 1
        group, run, net = self.opt.param_groups[0], self.run, self.net
        beta1, beta2 = group["betas"]
        scalars = [np.float32(x) for x in (group["lr"] / (1 - beta1 ** self.steps), beta1, beta2,
                                           math.sqrt(1 - beta2 ** self.steps), group["eps"])]
        ema = np.float32(self.ema_weight)
        base, residual, threats, small, *form = self.state
        n4 = net.base_ft.numel() // 4
        run["update_factorized"](((n4 + 255) // 256,), (256,), (
            *base, *residual, ptr(self.grad), ptr(self.half), net.king_buckets, n4, np.float32(1 - group["lr"] * self.ft_decay),
            *scalars, np.float32(1.98), ema))
        n4 = net.full_threats.numel() // 4
        run["update_table"](((n4 + 255) // 256,), (256,), (
            *threats, ptr(self.threat_grad), ptr(self.threat_half), n4, n4, *scalars, np.float32(THREAT_CLIP), ema))
        n4 = self.small.numel() // 4
        run["update_table"](((n4 + 255) // 256,), (256,), (
            *small, ptr(self.small_grad), np.uint64(0), n4, net.out.weight.numel() // 4, *scalars, np.float32(1.98), ema))
        if form:
            n4 = self.form.numel() // 4
            run["update_table"](((n4 + 255) // 256,), (256,), (
                *form[0], ptr(self.form_grad), np.uint64(0), n4, n4, scalars[0] * np.float32(FORM_LR), *scalars[1:], np.float32(FORM_CLIP), ema))
            net.clip_form()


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
    n = occ.shape[0]
    edge, base = threat_tables_cuda(occ.device)
    out = torch.empty((2 * n, MAX_THREATS), dtype=torch.int32, device=occ.device)
    threat_kernels()["decode_full_threats"](((n + 255) // 256,), (256,), (
        ptr(occ.contiguous()), ptr(pcs.contiguous()), ptr(white.contiguous()), ptr(edge), ptr(base), ptr(out), n))
    return out


def decode_views_cuda(occ, pcs, white, bucket_lut_i32, mirror, out_buckets):
    """Single-kernel bitboard decode + horizontal mirror + king buckets + output buckets.
    Returns (feats_2n [2*N, 32] int32, ob [N] int64 or None)."""
    dec_fn = fast_nnue_kernels()[1]
    N = occ.shape[0]
    out_feats = torch.empty((2 * N, 32), dtype=torch.int32, device=occ.device)
    use_kb = 1 if bucket_lut_i32 is not None else 0
    use_mirror = 1 if (mirror or use_kb) else 0
    lut_ptr = ptr(bucket_lut_i32) if use_kb else np.uint64(0)
    if out_buckets > 1:
        out_ob = torch.empty((N,), dtype=torch.int64, device=occ.device)
        ob_ptr = ptr(out_ob)
    else:
        out_ob = None
        ob_ptr = np.uint64(0)
    grid = ((N + 255) // 256,)
    dec_fn(grid, (256,), (
        ptr(occ.contiguous()), ptr(pcs.contiguous()), ptr(white.contiguous()),
        lut_ptr, ptr(out_feats), ob_ptr, N, use_mirror, use_kb, out_buckets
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
        fwd(grid, (256,), (view(feats.contiguous()), view(weight.detach().half().contiguous()),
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
                    (view(ids.contiguous()), view(weight.detach().half().contiguous()),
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
                 threat_inputs=0, output_form=None):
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
            assert king_buckets > 0 and pairwise and not mlp and threat_hidden == 0 and out_buckets == OUT_BUCKETS, \
                f"--threat-inputs requires --king-buckets --pairwise --out-buckets {OUT_BUCKETS}, without --mlp or --threat-hidden"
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
        self.teach = torch.nn.Linear(out_dim, out_buckets if threat_inputs > 0 else 1) if teacher else None
        # parts16: a small hidden layer beside the main output, on the output's own part sums and the material (see parts_out in
        # fast_nnue_module). It starts as nothing, and only the ThreatTrainer computes it.
        self.output_form = output_form
        if output_form:
            assert threat_inputs > 0, "--output-form requires --threat-inputs"
            self.extra_r = torch.nn.Parameter(torch.empty(16, 16).uniform_(-0.25, 0.25))
            self.extra_b = torch.nn.Parameter(torch.empty(16).uniform_(0.1, 0.9))
            self.extra_d = torch.nn.Parameter(torch.zeros(12, 16))
            self.extra_v = torch.nn.Parameter(torch.zeros(out_buckets, 16))
            self.register_buffer("part_size", torch.zeros(16))

    def clip_form(self):
        """Keeps extra_r / part_size within the engine's +-2."""
        with torch.no_grad():
            self.extra_r.copy_(torch.clamp(self.extra_r, -2 * self.part_size, 2 * self.part_size))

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
            if self.output_form:
                self.clip_form()


def form_numbers(net):
    """The numbers of --output-form as src/nnue.cpp reads them, each with its type: weights [16, 16] in steps of 2^-10, offsets [16],
    offsets by material [12, 16], output weights [out_buckets, 16] in steps of 2^-10. The engine's hidden layer reads a part sum >> 12
    and clamps its own sums >> 10. Both round down, so the offsets carry half a step for each."""
    unit = QA * QA * QB / 4096
    weights = torch.round(net.extra_r.double() / net.part_size * 1024)
    offsets = torch.round(net.extra_b.double() * unit * 1024 + weights.sum(1) / 2 + 512)
    material, out = torch.round(net.extra_d.double() * unit * 1024), torch.round(net.extra_v.double() * 1024)
    if weights.abs().max() > 2048 or max(offsets.abs().max(), material.abs().max()) > 1 << 22 or out.abs().max() > 32767:
        raise ValueError("--output-form: a number is outside the engine's limits")
    return (weights, "<i2"), (offsets, "<i4"), (material, "<i4"), (out, "<i2")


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
            f.write(b"CSNO" if threats is None else b"CSNP" if net.output_form else b"CSNF")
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
            if net.output_form:
                for numbers, kind in form_numbers(net):
                    f.write(numbers.detach().cpu().numpy().astype(kind).tobytes())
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


def order_pairs(state, order):
    """Moves the unit pairs of a --threat-inputs network's state: the old pair order[i] goes to place i. No value changes, but
    places decide which pairs share a part sum of --output-form. The pairs that the threats feed must stay the first ones."""
    half, fed = state["ft_bias"].shape[0] // 2, state["full_threats"].shape[1] // 2
    order = torch.as_tensor(order, dtype=torch.long, device=state["ft_bias"].device)
    if not torch.equal(order.sort().values, torch.arange(half, device=order.device)) or (order[:fed] >= fed).any():
        raise SystemExit("--pair-order: not an order of all pairs that keeps the threat-fed ones first")
    units, columns = torch.cat([order, order + half]), torch.cat([order[:fed], order[:fed] + fed])
    for name, value in state.items():
        if name == "full_threats":
            state[name] = value[:, columns]
        elif value.shape[-1] == 2 * half:
            state[name] = value[..., units]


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


def start_conflict(saved, args):
    """Why a run may not start from a checkpoint trained with the options `saved`, or None. A resumed run keeps its win curve and its
    decay. A fresh schedule (--init-pt) keeps a win curve too: without it, training would pull the values back to those of
    sigmoid(output) and nothing would show it. It may take up a curve that the checkpoint was trained without. A stage that cannot take
    a curve is refused too: --lambda is 0.75 when nobody gives it, so a forgotten --lambda 0 would look the same."""
    curve, decay = saved.get("output_curve"), saved.get("ft_decay", 0.0)  # checkpoints from before the options hold neither
    if curve != args.output_curve and (args.resume or curve is not None):
        if not args.resume and (args.lam != 0 or args.teacher_blend > 0):
            return f"--output-curve {curve}. Only a stage with --lambda 0 and no --teacher-blend can go on from it; start others from a checkpoint without a curve"
        return f"--output-curve {curve}, not {args.output_curve}"
    if args.resume and decay != args.ft_decay:
        return f"--ft-decay {decay}, not {args.ft_decay}"
    form = saved.get("output_form")
    if form != args.output_form and (args.resume or form):
        return f"--output-form {form}, not {args.output_form}"
    if form and args.pair_order and not args.resume:
        return f"--output-form {form}, so its pairs must stay where they are: no --pair-order"
    return None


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
    if start := (args.out + ".pt" if args.resume else args.init_pt):
        if conflict := start_conflict(torch.load(start, map_location="cpu", mmap=True).get("args", {}), args):
            raise SystemExit(f"{start} was trained with {conflict}")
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
              threat_inputs=args.threat_inputs, output_form=args.output_form).to(dev)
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
        if args.pair_order:
            order_pairs(state["net"], np.load(args.pair_order))
            print(f"  init-pt: unit pairs put in the order of {args.pair_order}", flush=True)
        missing, unexpected = net.load_state_dict(state["net"], strict=False)
        if missing:
            print(f"  init-pt: freshly initialized new head params: {missing}", flush=True)
        print(f"warm-started weights from {args.init_pt} (fresh cosine schedule, lr={args.lr})", flush=True)
        del state
    if args.ema > 0 and not args.resume:
        ema_params = [p.detach().clone() for p in net.parameters()]

    trainer = ThreatTrainer(net, opt, ema_params, args.ema, (1.0, args.aux_weight, args.teacher_col_weight), args.ft_decay) if args.threat_inputs > 0 else None
    if args.output_curve:
        trainer.curve = curve_tensor(args.output_curve, dev)
        print(f"win curve, S and o by output bucket: {args.output_curve}; the main head's losses are its own, not sigmoid(output)'s", flush=True)

    def forward(occ, pcs, w, target, future, teach):
        ids, bucket = decode_views_cuda(occ, pcs, w, bucket_lut_i32, args.mirror, args.out_buckets)
        targets = [target] + ([future] if net.aux is not None else []) + ([teach] if net.teach is not None else [])
        return trainer.forward(ids, decode_full_threats_cuda(occ, pcs, w), bucket, targets)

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
            if trainer is not None:
                forward(*batch)
                trainer.small_grad.zero_()  # forward() adds the biases' gradient
                continue
            main, aux, _ = losses(*batch)
            total_main += main.item() * len(batch[0])
            total_aux += aux.item() * len(batch[0])
        if trainer is not None:
            total_main, total_aux = trainer.take_losses()[:2] if net.aux is not None else (trainer.take_losses()[0], 0.0)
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
                if trainer is not None:
                    trainer.backward(*forward(*b))
                    trainer.update()
                    continue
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
        if trainer is not None:
            total += trainer.take_losses()[0]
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
            if trainer is not None:
                trainer.refresh()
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
    ap.add_argument("--ft-decay", type=float, default=0.0,
                    help="with --threat-inputs: AdamW's decoupled weight decay on the first layer's piece weights")
    ap.add_argument("--output-curve", metavar="FILE",
                    help="with --threat-inputs and --lambda 0: JSON with \"curve\", a pair S, o for each output bucket. The main head's points become "
                         "the mean of sigmoid((v - o) / S) and sigmoid((v + o) / S) of its value v = 400 x output (tables in nnue/curves)")
    ap.add_argument("--output-form", choices=("parts16",),
                    help="with --threat-inputs: 16 hidden units beside the main output, fed by 16 part sums of it and the material (exports CSNP)")
    ap.add_argument("--pair-order", metavar="FILE",
                    help="with --output-form and --init-pt: a .npy with the old unit pair for each new place, which decides what pairs share a part sum")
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
    streams_threats = bool(args.shards) and args.threat_inputs > 0
    if args.ft_decay and not streams_threats:
        ap.error("--ft-decay needs --shards and --threat-inputs")
    if args.output_form and not streams_threats:
        ap.error("--output-form needs --shards and --threat-inputs")
    if args.pair_order and not (args.output_form and args.init_pt):
        ap.error("--pair-order needs --output-form and --init-pt")
    if args.output_curve is not None:
        if not streams_threats or args.lam != 0 or args.teacher_blend > 0:  # scores and the teacher give points by sigmoid(value / 400)
            ap.error("--output-curve needs --shards, --threat-inputs and --lambda 0, and takes no --teacher-blend")
        try:
            args.output_curve = read_curve(args.output_curve)
        except (OSError, KeyError, TypeError, ValueError) as e:
            ap.error(f"--output-curve {args.output_curve}: {e!r}")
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
