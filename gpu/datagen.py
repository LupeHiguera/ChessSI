"""Self-play data generation on the GPU (issue #31, stage 2), with gpu/datagen.cu.

    python gpu/datagen.py run <net.nnue> <out.txt> <games> [nodes=5000] [capacity=auto] [seed=1] [random plies=8]

capacity is the games in flight, or "<k>w" for k full waves of what the GPU runs at once (see resident_warps).
    python gpu/datagen.py <net.nnue> <file of start FENs> <nodes> [-v]

run: like `chesssi datagen`. Each game opens with random legal plies from the start position, then
plays at a fixed node count; lines are appended to out.txt as each game ends, and finished games are
replaced at once so the GPU stays full.

The second form plays one game from each given start position, for checking against gpu/ref.cpp:

Plays one game from each start position, the way src/datagen.cpp plays after its random opening,
and prints the same lines as gpu/ref.cpp ("<fen> | <score> | <result> | <eval>", then "# game <i>
result <r>"), so the two can be compared with diff. With -v it also prints each ply's search, as
"#ply <n> <best> <score> <nodes>" before each game's lines.
"""
import json
import math
import os
import struct
import sys
import time

import cupy as cp
import numpy as np



def wait():
    """Waits for the GPU work queued so far. CUDA's own waits keep a CPU core busy under WSL, even with
    blocking sync set on the context (a 0.5 s kernel cost 0.5 s of CPU), so this polls an event and
    sleeps in between (0.01 s of CPU)."""
    done = cp.cuda.Event(disable_timing=True)
    done.record()
    while not done.done:
        time.sleep(0.001)

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_SAMPLES, MAX_PLIES, MAX_PLY, START_BYTES = 400, 400, 128, 72
# Each game's table has 2^TT_BITS entries of 16 bytes: 1 MB at 16, like gpu/ref.cpp's default. Its
# correction history (64 KB) sits beside it (Tables in datagen.cu).
TT_BITS = int(os.environ.get("GPU_TT_BITS", 16))
PIECES = "PNBRQKpnbrqk"
# How the generation and scoring kernels are launched and built; no choice here changes a game. BLOCK: threads a block, 32
# (one game: its warp starts the next game as soon as it is done) or 128 (four games that wait for the slowest).
BLOCK = int(os.environ.get("GPU_BLOCK", 32))
GEN_DEFINES = os.environ.get("GPU_GEN", "-DEVC_BITS=15 -DLAZY_ACC")
SAMPLE = np.dtype([("board", "u1", 64), ("stm", "u1"), ("castling", "u1"), ("ep", "u1"), ("pad", "u1"),
                   ("rule50", "<i2"), ("fullmove", "<i2"), ("score", "<i2"), ("eval", "<i2"), ("pad2", "<i4")])
assert SAMPLE.itemsize == 80


def zobrist():
    """Position::init's keys: an xorshift from seed 1070372, multiplied out, in the same order."""
    mask, s = (1 << 64) - 1, 1070372
    def rand64():
        nonlocal s
        s ^= s >> 12
        s ^= (s << 25) & mask
        s ^= s >> 27
        return (s * 2685821657736338717) & mask
    psq = [[rand64() for _ in range(64)] for _ in range(12)]
    castling = [rand64() for _ in range(16)]
    ep = [rand64() for _ in range(8)]
    side = rand64()
    return np.array(psq, np.uint64), np.array(castling, np.uint64), np.array(ep, np.uint64), np.array([side], np.uint64)


def reductions(base=0.75, div=2.25):
    """src/search.cpp's reduction table: int(base + log(depth) * log(moves) / div)."""
    r = np.zeros((64, 64), np.uint8)
    for d in range(1, 64):
        for n in range(1, 64):
            r[d, n] = max(0, int(base + math.log(d) * math.log(n) / div))
    return r


# The Params struct of datagen.cu, and src/search.cpp's values.
PARAMS = np.dtype([(name, "<i4") for name in ("rfpDepth", "rfpMargin", "nmpDepth", "nmpBase", "nmpDiv", "nmpEvalDiv", "nmpEvalMax", "lmpDepth", "lmpBase",
                                                "futDepth", "futMargin", "lmrDepth", "lmrMoves", "histMax", "aspDepth",
                                                "aspDelta", "qsSee", "seeDepth", "seeQuiet", "seeCapture", "iirDepth",
                                                "singDepth", "singTTMargin", "singBeta", "negExt", "dextMargin",
                                                "dextLimit", "contHist", "lmpImproving",
                                                "rfpImproving", "lmrImproving", "histPruneDepth",
                                                "histPruneMargin", "qsDelta", "histMul", "histLin", "histOff")]
                  + [("lmr", "u1", (64, 64))])
# src/search.cpp's values since PR #40 (SPSA), SEE pruning's since PR #45, and those of singular extensions
# and IIR since PR #78, the history bonus's since PR #88: keep them equal, or the GPU search stops matching the engine (the parity check in
# gpu/README.md catches it). singBeta is in 1/16: the singular beta is ttScore - singBeta * depth / 16.
DEFAULTS = dict(rfpDepth=5, rfpMargin=77, nmpDepth=3, nmpBase=3, nmpDiv=3, nmpEvalDiv=200, nmpEvalMax=3, lmpDepth=7, lmpBase=6, futDepth=6, futMargin=127,
                lmrDepth=3, lmrMoves=4, histMax=1600, aspDepth=4, aspDelta=22, qsSee=0, seeDepth=6, seeQuiet=60, seeCapture=30,
                iirDepth=4, singDepth=8, singTTMargin=3, singBeta=16, negExt=1, dextMargin=30, dextLimit=10, contHist=1, lmpImproving=1,
                rfpImproving=1, lmrImproving=1, histPruneDepth=0, histPruneMargin=0, qsDelta=0, histMul=1, histLin=300, histOff=250,
                lmrBase=0.82, lmrDiv=2.25)


def make_params(values=None):
    """One Params record: DEFAULTS updated with values (lmrBase and lmrDiv build the reduction table)."""
    v = dict(DEFAULTS, **(values or {}))
    p = np.zeros(1, PARAMS)
    for name in PARAMS.names[:-1]:
        p[name] = math.floor(v[name] + 0.5)
    p["lmr"] = reductions(v["lmrBase"], v["lmrDiv"])
    return p


FULL_THREAT_INPUTS = 60144  # the threat_vocab that stands for full threat inputs ("CSNF"); threat_hidden is their width


def full_threat_index():
    """src/nnue.cpp's ThreatIndex as one uint16 table: edge[7][64][64], then base[2][6][2][6]."""
    steps = {1: [(1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2)],
             2: [(1, 1), (1, -1), (-1, 1), (-1, -1)], 3: [(1, 0), (-1, 0), (0, 1), (0, -1)]}
    steps[4] = steps[2] + steps[3]
    edge, counts = np.zeros((7, 64, 64), np.uint16), [0] * 7
    for t in (0, 1, 2, 3, 4, 6):
        for s in range(64):
            rank, file = s >> 3, s & 7
            if t in (0, 6):
                moves, reach = ([(1 if t == 0 else -1, d) for d in (-1, 1)] if 0 < rank < 7 else []), 1
            else:
                moves, reach = steps[t], 1 if t == 1 else 7
            to = sorted((rank + dr * k) * 8 + file + df * k for dr, df in moves for k in range(1, reach + 1)
                        if 0 <= rank + dr * k < 8 and 0 <= file + df * k < 8)
            for x in to:
                edge[t, s, x] = counts[t]
                counts[t] += 1
    targets, base, total = (0b001011, 0b011111, 0b001111, 0b001111, 0b011111, 0), [], 0
    for _ in range(2):
        for t in range(6):
            for _ in range(2):
                for tt in range(6):
                    base.append(total)
                    total += counts[t] if targets[t] >> tt & 1 else 0
    assert total == FULL_THREAT_INPUTS
    return np.concatenate((edge.reshape(-1), np.array(base, np.uint16)))


def load_net_spec(path):
    """Read the network and both compile-time threat dimensions."""
    ht = vocab = 0
    with open(path, "rb") as f:
        magic = f.read(4)
        if magic not in (b"CSNN", b"CSNM", b"CSNK", b"CSNO", b"CSNL", b"CSNT", b"CSNF"):
            raise ValueError(f"unknown network magic {magic!r}")
        (h,) = struct.unpack("<i", f.read(4))
        mirror = magic in (b"CSNM", b"CSNK", b"CSNO", b"CSNL", b"CSNT", b"CSNF")
        pairwise = magic in (b"CSNO", b"CSNL", b"CSNT", b"CSNF")
        mlp = None
        if magic == b"CSNK":
            (kb,) = struct.unpack("<i", f.read(4))
            ob = 1
            bmap = np.frombuffer(f.read(32), dtype=np.uint8).copy()
        elif magic == b"CSNO":
            kb, ob = struct.unpack("<ii", f.read(8))
            bmap = np.frombuffer(f.read(32), dtype=np.uint8).copy()
        elif magic == b"CSNT":
            kb, ob, ht, vocab = struct.unpack("<iiii", f.read(16))
            if (h, kb, ob, ht) != (1024, 12, 8, 128) or vocab not in (3072, 6144):
                raise ValueError(f"unsupported CUDA CSNT layout H={h}, K={kb}, OB={ob}, Ht={ht}, V={vocab}")
            size = 56 + 2 * (kb * 768 * h + h + vocab * ht + ht + ob * (h + ht)) + 4 * ob
            if os.fstat(f.fileno()).st_size != size:
                raise ValueError("incorrect CSNT file length")
            bmap = np.frombuffer(f.read(32), dtype=np.uint8).copy()
            if np.any(bmap >= kb):
                raise ValueError("CSNT has an invalid king bucket")
        elif magic == b"CSNF":
            kb, ob, ht = struct.unpack("<iii", f.read(12))
            vocab = FULL_THREAT_INPUTS
            if h % 512 or ht != 256:
                raise ValueError(f"unsupported CUDA CSNF layout H={h}, T={ht}")
            if os.fstat(f.fileno()).st_size != 52 + 2 * (kb * 768 * h + h + ob * h) + vocab * ht + 4 * ob:
                raise ValueError("incorrect CSNF file length")
            bmap = np.frombuffer(f.read(32), dtype=np.uint8).copy()
        elif magic == b"CSNL":
            kb, ob, l1, l2 = struct.unpack("<iiii", f.read(16))
            assert l1 == 16 and l2 == 32, f"unsupported CSNL head {l1}->{l2}"
            bmap = np.frombuffer(f.read(32), dtype=np.uint8).copy()
        else:
            kb, ob, bmap = 1, 1, np.zeros(32, dtype=np.uint8)
        ftw = np.frombuffer(f.read(kb * 768 * h * 2), dtype="<i2").copy()
        ftb = np.frombuffer(f.read(h * 2), dtype="<i2").copy()
        if magic == b"CSNL":
            assert h % 256 == 0, f"CSNL GPU requires H divisible by 256, got {h}"
            l1w = np.frombuffer(f.read(ob * h * 16), dtype=np.int8).copy()
            # Disk layout [OB, H//4, 16, 4] -> view int32 [OB, 2*chunks, 32, 16] -> coalesced [OB, 2*chunks, 16, 32]
            l1w_i32 = l1w.view(np.int32).reshape(ob, h // 128, 32, 16).transpose(0, 1, 3, 2).copy()
            l1b = np.frombuffer(f.read(ob * 16 * 4), dtype="<f4").copy()
            l2w = np.frombuffer(f.read(ob * 32 * 15 * 4), dtype="<f4").reshape(ob, 32, 15).transpose(0, 2, 1).copy()
            l2b = np.frombuffer(f.read(ob * 32 * 4), dtype="<f4").copy()
            l3w = np.frombuffer(f.read(ob * 32 * 4), dtype="<f4").copy()
            l3b = np.frombuffer(f.read(ob * 4), dtype="<f4").copy()
            outw = l1w_i32.reshape(-1)
            outb = np.zeros(ob, dtype="<i4")
            mlp = (l1b, l2w.reshape(-1), l2b, l3w, l3b)
        else:
            full = magic == b"CSNF"
            if full:
                # int8 rows; a lane reads units 4l..4l+3 of both halves at once, so they lie together
                threat_w = np.frombuffer(f.read(vocab * ht), dtype="<i4").reshape(vocab, 2, ht // 8).transpose(0, 2, 1).reshape(-1).view("<i2")
            elif ht:
                threat_w = np.frombuffer(f.read(vocab * ht * 2), dtype="<i2")
                threat_b = np.frombuffer(f.read(ht * 2), dtype="<i2")
            out_len = ob * (h if full else h + ht) if pairwise else 2 * h
            outw = np.frombuffer(f.read(out_len * 2), dtype="<i2").copy()
            outb = np.frombuffer(f.read(ob * 4), dtype="<i4").copy()
            if ht:
                if np.any((outw < -128) | (outw > 128)):
                    raise ValueError("CSNT output weight outside native range")
                # One device allocation per net. The leaf kernel derives the two
                # threat pointers from the end of the bucketed output weights.
                outw = np.concatenate((outw, threat_w, full_threat_index().view("<i2") if full else threat_b))
    return (h, mirror, kb, pairwise, ob, bmap, ftw, ftb, outw, outb, mlp), ht, vocab


def load_net_layout(path):
    """Keep the original width-only interface for existing CSNO and CSNT v1 callers."""
    layout, ht, vocab = load_net_spec(path)
    if vocab == 6144:
        raise ValueError("CSNT v2 requires load_net_spec and the threat_vocab build argument")
    return layout, ht


def load_net(path):
    """Read a legacy CSNN/CSNM file into the six fields used by the original GPU tools."""
    layout, _, _ = load_net_spec(path)
    h, mirror, kb, pairwise, ob, _, ftw, ftb, outw, outb, _ = layout
    if kb != 1 or pairwise or ob != 1:
        raise ValueError("bucketed networks require load_net_spec")
    return h, mirror, ftw, ftb, outw, int(outb[0])


def feature_rows(ftw):
    """The feature weights as the kernel reads them, on the GPU: the rows, and (unless -DNO_NEG_ROWS is set
    in GPU_DEFINES) the same rows negated so apply_delta can add instead of subtract."""
    if "-DNO_NEG_ROWS" in os.environ.get("GPU_DEFINES", "").split():
        return cp.asarray(ftw)
    return cp.asarray(np.concatenate([ftw, -ftw]))


def compact(fen):
    f = fen.split()
    out = np.zeros(START_BYTES, np.uint8)
    out[:64] = 12
    rank, file = 7, 0
    for ch in f[0]:
        if ch == "/":
            rank, file = rank - 1, 0
        elif ch.isdigit():
            file += int(ch)
        else:
            out[rank * 8 + file] = PIECES.index(ch)
            file += 1
    stm = int(f[1] == "b")
    out[64] = stm
    # As Position::set: castling rights only with king and rook at home, and an en passant square
    # only if a pawn of the side to move can capture there (otherwise the hash keys would differ).
    out[65] = sum(v for k, v, king, rook, kp, rp in (("K", 1, 4, 7, 5, 3), ("Q", 2, 4, 0, 5, 3), ("k", 4, 60, 63, 11, 9),
                                                     ("q", 8, 60, 56, 11, 9))
                  if k in f[2] and out[king] == kp and out[rook] == rp)
    out[66] = 64
    if len(f[3]) == 2 and f[3][0] in "abcdefgh" and f[3][1] in "36":
        s = (int(f[3][1]) - 1) * 8 + "abcdefgh".index(f[3][0])
        rank = s // 8 - 1 if stm == 0 else s // 8 + 1  # where the capturing pawns stand
        if any(0 <= s % 8 + df < 8 and out[rank * 8 + s % 8 + df] == (0 if stm == 0 else 6) for df in (-1, 1)):
            out[66] = s
    out[67] = int(f[4]) if len(f) > 4 else 0
    full = int(f[5]) if len(f) > 5 else 1
    out[68], out[69] = full & 255, full >> 8
    return out


def to_fen(s):
    rows = []
    for rank in range(7, -1, -1):
        row, empty = "", 0
        for file in range(8):
            p = s["board"][rank * 8 + file]
            if p == 12:
                empty += 1
            else:
                row += (str(empty) if empty else "") + PIECES[p]
                empty = 0
        rows.append(row + (str(empty) if empty else ""))
    c = int(s["castling"])
    castle = "".join(ch for bitv, ch in ((1, "K"), (2, "Q"), (4, "k"), (8, "q")) if c & bitv) or "-"
    ep = "-" if s["ep"] == 64 else "abcdefgh"[s["ep"] & 7] + str((s["ep"] >> 3) + 1)
    return f"{'/'.join(rows)} {'b' if s['stm'] else 'w'} {castle} {ep} {s['rule50']} {s['fullmove']}"


def move_uci(m):
    if m == 0:
        return "0000"
    sq = lambda x: "abcdefgh"[x & 7] + str((x >> 3) + 1)
    out = sq(m & 63) + sq((m >> 6) & 63)
    if (m >> 14) == 1:
        out += "nbrq"[(m >> 12) & 3]
    return out


def resident_warps(kernel, block=BLOCK):
    """How many warps of `kernel`, launched in blocks of `block` threads, the GPU runs at once.

    A launch plays one search per game, one game per warp. With R warps resident, a capacity that is not a
    multiple of R leaves a last, partly filled wave: it keeps the launch open for a whole search while most
    SMs sit idle (3,072 games on an RTX 5080, which holds 1,008, end with a wave of 48)."""
    props = cp.cuda.runtime.getDeviceProperties(cp.cuda.Device().id)
    warps = block // 32
    per_warp = (kernel.num_regs * 32 + 255) // 256 * 256  # registers are allocated per warp, 256 at a time
    blocks = min(props["regsPerMultiprocessor"] // (per_warp * warps), props["maxThreadsPerMultiProcessor"] // block,
                 props["maxBlocksPerMultiProcessor"])
    return blocks * warps * props["multiProcessorCount"]


def parse_capacity(text):
    """A capacity argument: a number of games, "<k>w" for k full waves (see resident_warps), or "auto"."""
    text = str(text)
    if text == "auto":
        return ("auto", 0)
    return ("waves", int(text[:-1])) if text.endswith("w") else ("games", int(text))


AUTO_WAVES, AUTO_MEMORY = 8, 0.8


def auto_capacity(resident, game_bytes, free_bytes):
    """The most games in flight, in whole waves of `resident`, up to AUTO_WAVES waves, that fit in AUTO_MEMORY of
    the free GPU memory. More games in flight measured faster on the RTX 5060 Ti (3,456 games: 6,301 searches/s;
    1,728: 6,084), so this fills what the card holds."""
    fit = int(free_bytes * AUTO_MEMORY) // game_bytes // resident * resident
    return max(resident, min(AUTO_WAVES * resident, fit))


def build_module(h, mirror=False, kb=1, pairwise=False, ob=1, bmap=None, mlp=None, threat_hidden=0, threat_vocab=3072):
    """datagen.cu compiled for CSNN/CSNM/CSNK/CSNO/CSNL/CSNT/CSNF, with Zobrist keys and king bucket map loaded."""
    src = open(os.path.join(HERE, "datagen.cu")).read()
    options = ("--std=c++17", f"-DH={h}", f"-DTT_BITS={TT_BITS}", f"-DKING_BUCKETS={kb}", f"-DOUT_BUCKETS={ob}")
    if threat_vocab == FULL_THREAT_INPUTS:
        options += (f"-DFULL_THREATS={threat_hidden}",)
    elif threat_hidden:
        options += (f"-DTHREAT_HIDDEN={threat_hidden}", f"-DTHREAT_VOCAB={threat_vocab}")
    if mirror:
        options += ("-DMIRROR",)
    if mlp is not None:
        options += ("-DMLP_HEAD",)
    elif pairwise:
        options += ("-DPAIRWISE",)
    options += tuple(GEN_DEFINES.split()) + tuple(os.environ.get("GPU_DEFINES", "").split())
    maxrreg = int(os.environ.get("GPU_MAXRREG") or 128)
    if maxrreg:
        options += (f"--maxrregcount={maxrreg}",)
    mod = cp.RawModule(code=src, options=options)
    for name, arr in zip(("Z_PSQ", "Z_CASTLING", "Z_EP", "Z_SIDE"), zobrist()):
        cp.ndarray(arr.shape, arr.dtype, mod.get_global(name))[...] = cp.asarray(arr)
    if kb > 1 and bmap is not None:
        cp.ndarray((32,), np.uint8, mod.get_global("BUCKET_MAP"))[...] = cp.asarray(bmap)
    if mlp is not None:
        for name, arr in zip(("MLP_L1B", "MLP_L2W", "MLP_L2B", "MLP_L3W", "MLP_L3B"), mlp):
            cp.ndarray(arr.shape, arr.dtype, mod.get_global(name))[...] = cp.asarray(arr)
    mod.get_function("attack_tables_init")((1,), (64,), ())
    return mod


def module_sizes(mod):
    """Bytes of a Game, a Sample, a TT entry, Params and a game's Tables in this build (none depends on H)."""
    sizes = cp.zeros(5, cp.int32)
    mod.get_function("datagen_sizes")((1,), (1,), (sizes,))
    return tuple(int(x) for x in sizes.get())


class GpuDatagen:
    def __init__(self, net_path, capacity, kernel="datagen_step"):
        """capacity: games in flight, or "<k>w" for k full waves of `kernel` (match_step for matches and SPSA)."""
        layout, self.threat_hidden, self.threat_vocab = load_net_spec(net_path)
        self.h, self.mirror, self.kb, self.pairwise, self.ob, self.bmap, ftw, ftb, outw, outb, self.mlp = layout
        self.mod = build_module(self.h, self.mirror, self.kb, self.pairwise, self.ob, self.bmap, self.mlp,
                                self.threat_hidden, self.threat_vocab)
        self.game_bytes, sample_bytes, tt_bytes, params_bytes, self.tables_bytes = module_sizes(self.mod)
        assert sample_bytes == SAMPLE.itemsize and tt_bytes == 16 and params_bytes == PARAMS.itemsize
        # The search's constants: src/search.cpp's, or GPU_PARAMS (JSON, as gpu/spsa.py prints them).
        self.params = cp.asarray(make_params(json.loads(os.environ.get("GPU_PARAMS", "{}"))).view(np.uint8))
        # Nodes a search may run per kernel launch before it pauses until the next; a search gives the
        # same result in any number of launches. Unlimited by default: 5,000-node searches are short.
        self.budget = np.uint64(int(os.environ.get("GPU_BUDGET", 1 << 62)))
        cp.cuda.runtime.deviceSetLimit(0, 1024)  # cudaLimitStackSize, the default: the search needs about 200 bytes
        self.ftw, self.ftb, self.outw, self.outb = feature_rows(ftw), cp.asarray(ftb), cp.asarray(outw), cp.asarray(outb)
        self.resident = resident_warps(self.mod.get_function(kernel))
        kind, value = parse_capacity(capacity)
        # One game: its Game, its Tables (TT, correction and continuation history), its accumulators.
        per_game = self.game_bytes + self.tables_bytes + (MAX_PLY + 2) * 2 * self.h * 2
        free = cp.cuda.runtime.memGetInfo()[0]
        if kind == "auto":
            capacity = auto_capacity(self.resident, per_game, free)
        else:
            capacity = value * self.resident if kind == "waves" else value
            if capacity * per_game > 0.95 * free:  # past free memory the driver pages out to system RAM: a crawl
                raise SystemExit(f"{capacity} games need {capacity * per_game / 2**30:.1f} GiB of GPU memory, "
                                 f"{free / 2**30:.1f} GiB free: use fewer games at once")
        if capacity > self.resident and capacity % self.resident:
            lo, hi = capacity // self.resident * self.resident, -(-capacity // self.resident) * self.resident
            print(f"# capacity {capacity} is {capacity / self.resident:.2f} waves of {self.resident} resident warps: the "
                  f"last wave is {capacity % self.resident / self.resident:.0%} full; {lo} or {hi} would fill it",
                  file=sys.stderr, flush=True)
        self.capacity = capacity
        self.games = cp.zeros(capacity * self.game_bytes, cp.uint8)
        self.accs = cp.zeros(capacity * (MAX_PLY + 2) * 2 * self.h, cp.int16)
        self.tables = cp.zeros(capacity * self.tables_bytes, cp.uint8)  # each game's TT and correction history
        self.k = {n: self.mod.get_function(n) for n in ("datagen_init", "datagen_setup", "datagen_step", "datagen_collect",
                                                         "datagen_done", "datagen_opening", "datagen_collect_slots", "score_step")}

    def play(self, fens, nodes, verbose=False, out=sys.stdout):
        n = len(fens)
        assert n <= self.capacity
        start = cp.asarray(np.stack([compact(f) for f in fens]))
        threads, warps = ((n + 127) // 128,), ((n + 3) // 4,)
        net = (self.ftw, self.ftb, self.outw, self.outb)
        self.k["datagen_init"](threads, (128,), (self.games, np.int32(n), start))
        self.k["datagen_setup"](warps, (128,), (self.games, np.int32(n)) + net + (self.accs, self.tables))
        done = cp.zeros(n, cp.int32)
        steps, t0 = 0, time.perf_counter()
        while True:
            self.k["datagen_step"](((n * 32 + BLOCK - 1) // BLOCK,), (BLOCK,), (self.games, np.int32(n)) + net + (self.params, self.accs, self.tables, np.uint64(nodes),
                                                                                    self.budget))
            steps += 1
            self.k["datagen_done"](threads, (128,), (self.games, np.int32(n), done))
            wait()
            if int(done.sum()) == n:
                break
        cp.cuda.Device().synchronize()
        elapsed = time.perf_counter() - t0
        result, nsamples, plies = cp.zeros(n, cp.float32), cp.zeros(n, cp.int32), cp.zeros(n, cp.int32)
        samples = cp.zeros(n * MAX_SAMPLES * SAMPLE.itemsize, cp.uint8)
        plylog = cp.zeros(n * MAX_PLIES * 3, cp.int32)
        self.k["datagen_collect"](threads, (128,), (self.games, np.int32(n), done, result, nsamples, plies, samples, plylog))
        result, nsamples, plies = result.get(), nsamples.get(), plies.get()
        samples = samples.get().view(SAMPLE).reshape(n, MAX_SAMPLES)
        plylog = plylog.get().reshape(n, MAX_PLIES, 3)
        total_nodes = 0
        for i in range(n):
            text = "1.0" if result[i] == 1.0 else "0.0" if result[i] == 0.0 else "0.5"
            if verbose:
                for k in range(plies[i]):
                    out.write(f"#ply {k} {move_uci(int(plylog[i, k, 0]))} {plylog[i, k, 1]} {plylog[i, k, 2]}\n")
            total_nodes += int(plylog[i, :plies[i], 2].sum())
            for s in samples[i, :nsamples[i]]:
                out.write(f"{to_fen(s)} | {s['score']} | {text} | {s['eval']}\n")
            out.write(f"# game {i} result {text}\n")
        return {"games": n, "steps": steps, "seconds": elapsed, "nodes": total_nodes,
                "positions": int(nsamples.sum()), "plies": int(plies.sum())}


    def run(self, out_path, total_games, nodes, seed=1, random_plies=8, report_seconds=60):
        """Plays total_games games (openings that end in mate or stalemate are replaced) into out_path."""
        assert random_plies < MAX_PLY, "each random ply takes one of the MAX_PLY + 2 accumulator slots"
        cap = self.capacity
        net = (self.ftw, self.ftb, self.outw, self.outb)
        start = cp.asarray(compact("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"))
        next_id, started = 0, 0

        def reset(slots):
            nonlocal next_id
            k = len(slots)
            ids = cp.arange(next_id, next_id + k, dtype=cp.uint64)
            next_id += k
            self.k["datagen_opening"](((k + 3) // 4,), (128,), (self.games, cp.asarray(slots, cp.int32), np.int32(k), start, ids,
                                      np.uint64(seed), np.int32(random_plies)) + net + (self.accs, self.tables))

        reset(np.arange(cap, dtype=np.int32))
        started = cap
        active = np.ones(cap, bool)
        done = cp.zeros(cap, cp.int32)
        games = positions = total_nodes = 0
        collected = None  # the last finished games, written while the GPU plays the next ply

        def write(out, res, ns, nd, smp):
            nonlocal games, positions, total_nodes
            lines = []
            for i in range(len(res)):
                if res[i] < 0:
                    continue  # the random opening ended the game
                text = "1.0" if res[i] == 1.0 else "0.0" if res[i] == 0.0 else "0.5"
                lines.extend(f"{to_fen(x)} | {x['score']} | {text} | {x['eval']}\n" for x in smp[i, :ns[i]])
                games += 1
                positions += int(ns[i])
                total_nodes += int(nd[i])
            out.write("".join(lines))

        t0 = last = time.perf_counter()
        with open(out_path, "a") as out:
            while active.any():
                self.k["datagen_step"](((cap * 32 + BLOCK - 1) // BLOCK,), (BLOCK,), (self.games, np.int32(cap)) + net
                                       + (self.params, self.accs, self.tables, np.uint64(nodes), self.budget))
                if collected is not None:  # format and write on the CPU while the step runs
                    write(out, *collected)
                    collected = None
                self.k["datagen_done"](((cap + 127) // 128,), (128,), (self.games, np.int32(cap), done))
                wait()
                fin = np.flatnonzero(done.get().astype(bool) & active).astype(np.int32)
                if len(fin):
                    k = len(fin)
                    res, ns, nd = cp.zeros(k, cp.float32), cp.zeros(k, cp.int32), cp.zeros(k, cp.int32)
                    smp = cp.zeros(k * MAX_SAMPLES * SAMPLE.itemsize, cp.uint8)
                    self.k["datagen_collect_slots"](((k + 127) // 128,), (128,), (self.games, cp.asarray(fin), np.int32(k), res, ns, smp, nd))
                    collected = (res.get(), ns.get(), nd.get(), smp.get().view(SAMPLE).reshape(k, MAX_SAMPLES))
                    refill = fin[:max(0, min(len(fin), total_games - started))]
                    active[fin[len(refill):]] = False
                    if len(refill):
                        reset(refill)
                        started += len(refill)
                now = time.perf_counter()
                if now - last >= report_seconds or not active.any():
                    if collected is not None and not active.any():
                        write(out, *collected)
                        collected = None
                    last = now
                    out.flush()
                    print(f"games {games} positions {positions} | {positions / (now - t0):.0f} positions/s, "
                          f"{total_nodes / (now - t0) / 1e6:.1f} M nodes/s", file=sys.stderr, flush=True)
        return games, positions


def rescore(dg, in_path, out_path, nodes, report_lines=1_000_000):
    """Each line of a datagen file searched once from a cold start (an empty table, a fresh Searcher), and
    written back with only the score replaced, in order; as gpu/ref.cpp's score mode."""
    cap = dg.capacity
    net = (dg.ftw, dg.ftb, dg.outw, dg.outb)
    done = cp.zeros(cap, cp.int32)
    scores = cp.zeros(cap, cp.int32)
    t0, count = time.perf_counter(), 0
    with open(in_path) as f, open(out_path, "w") as out:
        while True:
            lines = [l.rstrip("\n") for _, l in zip(range(cap), f)]
            lines = [l for l in lines if " | " in l]
            if not lines:
                break
            n = len(lines)
            start = cp.asarray(np.stack([compact(l.split(" | ")[0]) for l in lines]))
            dg.k["datagen_init"](((n + 127) // 128,), (128,), (dg.games, np.int32(n), start))
            dg.k["datagen_setup"](((n + 3) // 4,), (128,), (dg.games, np.int32(n)) + net + (dg.accs, dg.tables))
            while True:
                dg.k["score_step"](((n * 32 + BLOCK - 1) // BLOCK,), (BLOCK,), (dg.games, np.int32(n)) + net
                                   + (dg.params, dg.accs, dg.tables, np.uint64(nodes), dg.budget, scores))
                dg.k["datagen_done"](((n + 127) // 128,), (128,), (dg.games, np.int32(n), done))
                wait()
                if int(done[:n].sum()) == n:
                    break
            new = scores[:n].get()
            out.write("".join(f"{l.split(' | ')[0]} | {s} | {' | '.join(l.split(' | ')[2:])}\n" for l, s in zip(lines, new)))
            count += n
            if count % report_lines < n:
                print(f"{count} positions | {count / (time.perf_counter() - t0):.0f} positions/s", file=sys.stderr, flush=True)
    return count


def main():
    if sys.argv[1] == "rescore":  # rescore <net> <in.txt> <out.txt> [nodes=20000] [capacity=auto]
        net, src, dst = sys.argv[2], sys.argv[3], sys.argv[4]
        nodes = int(sys.argv[5]) if len(sys.argv) > 5 else 20000
        capacity = sys.argv[6] if len(sys.argv) > 6 else "auto"
        n = rescore(GpuDatagen(net, capacity), src, dst, nodes)
        print(f"# rescored {n} positions at {nodes} nodes", file=sys.stderr)
        return
    if sys.argv[1] == "run":  # run <net> <out.txt> <games> [nodes=5000] [capacity=auto] [seed=1] [random plies=8]
        net, out, games = sys.argv[2], sys.argv[3], int(sys.argv[4])
        rest = sys.argv[5:9]
        nodes, capacity, seed, plies = (rest + ["5000", "auto", "1", "8"][len(rest):])[:4]
        dg = GpuDatagen(net, capacity)
        print(f"# capacity {dg.capacity}: {dg.capacity / dg.resident:.2f} waves of {dg.resident} resident warps",
              file=sys.stderr, flush=True)
        dg.run(out, games, int(nodes), int(seed), int(plies))
        return
    net, fen_file, nodes = sys.argv[1], sys.argv[2], int(sys.argv[3])
    verbose = "-v" in sys.argv[4:]
    fens = [l.strip() for l in open(fen_file) if l.strip()]
    dg = GpuDatagen(net, len(fens))
    stats = dg.play(fens, nodes, verbose)
    s = stats
    print(f"# {s['games']} games, {s['plies']} plies in {s['steps']} steps, {s['seconds']:.2f} s: "
          f"{s['nodes'] / s['seconds'] / 1e6:.2f} M nodes/s, {s['positions'] / s['seconds']:.0f} positions/s", file=sys.stderr)


if __name__ == "__main__":
    main()
