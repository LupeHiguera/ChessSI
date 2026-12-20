"""How decisive is a score, by the number of pieces on the board?

    python nnue/score_scale.py <shard directory> [shards to sample, default 3]

For kept positions of a few shards (see shards.py), fits the scale S in result = sigmoid(score / S), overall and
by piece count, and prints each piece-count band's share of the data. Scores and results are flipped to the side
to move, as the trainer does. The trainer and the engine assume S = 400 (SCALE in train.py, Scale in src/nnue.cpp);
src/search.cpp's MatScale table was fitted to this script's output on generations 28 and 30.
"""
import glob, os, sys, numpy as np
d = sys.argv[1]; nsh = int(sys.argv[2]) if len(sys.argv) > 2 else 3
items = []
for m in sorted(glob.glob(os.path.join(d, "*.manifest"))):
    for line in open(m):
        if line.strip(): items.append((os.path.join(d, line.split()[0]), int(line.split()[1])))
items = items[:: max(1, len(items) // nsh)][:nsh]
S, R, P = [], [], []
for stem, n in items:
    keep = np.fromfile(stem + ".keep", dtype=np.uint8).astype(bool)
    sc = np.fromfile(stem + ".scores", dtype=np.float32); rs = np.fromfile(stem + ".results", dtype=np.float32)
    wh = np.fromfile(stem + ".white", dtype=np.int8); occ = np.fromfile(stem + ".occ", dtype=np.uint64)
    assert len(sc) == len(rs) == len(wh) == len(occ) == len(keep), (len(sc), len(rs), len(wh), len(occ), len(keep))
    pc = np.bitwise_count(occ) if hasattr(np, "bitwise_count") else np.array([bin(int(x)).count("1") for x in occ[:2000000]])
    k = keep[: len(pc)]
    w = wh[: len(pc)][k] > 0
    # Scores and results are White-relative in the shard; the trainer flips both for Black to move (train.py:1466).
    S.append(np.where(w, sc[: len(pc)][k], -sc[: len(pc)][k])); R.append(np.where(w, rs[: len(pc)][k], 1 - rs[: len(pc)][k])); P.append(pc[k])
    if stem == items[0][0]: print(f"White-relative in one shard: mean score {sc[: len(pc)][k].mean():+.1f}, mean result {rs[: len(pc)][k].mean():.3f}, white to move {w.mean():.3f}")
s = np.concatenate(S).astype(np.float64); r = np.concatenate(R).astype(np.float64); p = np.concatenate(P)
print(f"{d}: {len(items)} shards, {len(s):,} kept positions; white flag values {np.unique(wh)[:4]}, results {np.unique(rs)[:5]}")
print(f"score: mean {s.mean():+.1f}, mean |score| {np.abs(s).mean():.1f}, 99th pct |score| {np.percentile(np.abs(s), 99):.0f}; result mean {r.mean():.3f}, draws {np.mean(r == 0.5):.3f}")
def fit(s, r):
    best = None
    for S0 in range(150, 1201, 5):
        q = np.clip(1 / (1 + np.exp(-s / S0)), 1e-7, 1 - 1e-7)
        ll = -(r * np.log(q) + (1 - r) * np.log(1 - q)).mean()
        if best is None or ll < best[1]: best = (S0, ll)
    q = np.clip(1 / (1 + np.exp(-s / 400)), 1e-7, 1 - 1e-7)
    return best[0], best[1], -(r * np.log(q) + (1 - r) * np.log(1 - q)).mean()
m = np.abs(s) < 2000
S0, ll, ll400 = fit(s[m], r[m]); print(f"best scale, |score| < 2000: {S0} (loss {ll:.5f}; at 400: {ll400:.5f})")
m = np.abs(s) < 600
S0, ll, ll400 = fit(s[m], r[m]); print(f"best scale, |score| < 600:  {S0} (loss {ll:.5f}; at 400: {ll400:.5f})")
print("pieces  share   best scale (|score| < 2000)")
for lo, hi in ((2, 6), (7, 10), (11, 14), (15, 18), (19, 22), (23, 26), (27, 30), (31, 32)):
    k = (p >= lo) & (p <= hi)
    if k.sum() > 20000: print(f"{lo:2d}-{hi:2d}   {k.mean():6.3f}   {fit(s[k & (np.abs(s) < 2000)], r[k & (np.abs(s) < 2000)])[0]}   draws {np.mean(r[k] == 0.5):.2f}  mean |score| {np.abs(s[k]).mean():.0f}")
