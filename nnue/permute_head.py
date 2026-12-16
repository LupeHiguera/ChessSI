"""Reorder a CSNW network's hidden neurons so that the head skips more of its input, without changing any evaluation.

    python permute_head.py <in.nnue> <positions.txt> <out.nnue> [positions=10000]

The engine's head multiplies its input two values at a time and skips a pair only when both are zero (src/nnue.cpp,
l1_wide). Which neurons share a pair is arbitrary: the first layer's neuron j and j + H/2 form product j, and any
permutation of the products, applied to the first layer's columns and the head's L1 rows alike, computes the same
integers. This measures on the positions how often each product is non-zero and pairs products that are often
non-zero together (greedily, by co-activation), for the board and the threat stream separately. The output evaluates
exactly as the input does; check it with check_inference.py or by comparing the engine's evals of both files.
"""
import struct
import sys

import numpy as np

import check_inference as CI


def sections(data):
    """The CSNW file as named numpy arrays, in file order."""
    magic = data[:4]
    assert magic == b"CSNW", f"{magic} is not a CSNW network"
    h, kb, ob, l1n, l2n, ht, tvocab, scale = struct.unpack("<8i", data[4:36])
    pos = 36 + 32
    out = {"header": np.frombuffer(data[:pos], np.uint8)}

    def take(name, dtype, shape):
        nonlocal pos
        n = int(np.prod(shape)) * np.dtype(dtype).itemsize
        out[name] = np.frombuffer(data[pos:pos + n], dtype).reshape(shape)
        pos += n

    take("ft_w", "<i2", (kb * 768, h))
    take("ft_b", "<i2", (h,))
    if ht:
        take("th_w", "<i2", (tvocab, ht))
        take("th_b", "<i2", (ht,))
    take("l1", "<i2", (ob, (h + ht) // 2, 16, 2))
    take("tail", np.uint8, (len(data) - pos,))
    return out, h, ht


def nonzero_products(path, fens):
    """For each position and perspective, which board and threat products are non-zero, computed as
    check_inference.reference computes them."""
    ft_w, ft_b, head, _, _, bmap, _, _ = CI.load(path)
    nonzero = lambda a: (a[:len(a) // 2] * a[len(a) // 2:] + 64) >> 7 != 0  # noqa: E731
    rows_b, rows_t = [], []
    for fen in fens:
        board = fen.split()[0]
        views = zip(CI.features(board, True, bmap), CI.threat_features_py(board, head["tvocab"]) if "th_w" in head else ([], []))
        for f, t in views:
            rows_b.append(nonzero(np.clip(ft_b + ft_w[f].sum(0), 0, CI.QA)))
            if "th_w" in head:
                rows_t.append(nonzero(np.clip(head["th_b"] + head["th_w"][t].sum(0), 0, CI.QA)))
    return np.array(rows_b), np.array(rows_t) if rows_t else None


def greedy_pairs(nz):
    """An order of the products in which consecutive pairs are often non-zero together: the pairs with the highest
    co-activation first, greedily. Sorted by activity within the result, so busy pairs share cache lines."""
    a = nz.astype(np.float64)
    c = a.T @ a / len(a)
    np.fill_diagonal(c, -1)
    free = np.ones(len(c), bool)
    pairs = []
    for i, j in zip(*np.unravel_index(np.argsort(-c, axis=None), c.shape)):
        if i < j and free[i] and free[j]:
            pairs.append((i, j))
            free[i] = free[j] = False
    pairs.sort(key=lambda p: -(nz[:, p[0]] | nz[:, p[1]]).mean())
    return np.array(pairs).ravel()


def main():
    src, data_path, dst = sys.argv[1:4]
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 10000
    data = open(src, "rb").read()
    s, h, ht = sections(data)
    nz_b, nz_t = nonzero_products(src, CI.read_fens(data_path, count, 1))
    perm_b = greedy_pairs(nz_b)
    perm_t = greedy_pairs(nz_t) if ht else np.arange(0)

    def rate(nz, perm):
        return nz[:, perm].reshape(len(nz), -1, 2).any(2).mean() if len(perm) else 0.0
    print(f"non-zero 2-value blocks on {count} positions: board {rate(nz_b, np.arange(h // 2)):.3f} -> {rate(nz_b, perm_b):.3f}"
          + (f", threat {rate(nz_t, np.arange(ht // 2)):.3f} -> {rate(nz_t, perm_t):.3f}" if ht else ""))

    def columns(perm, half):  # neuron j pairs with j + half, so both move together
        return np.concatenate([perm, perm + half])
    ft_w = s["ft_w"][:, columns(perm_b, h // 2)]
    ft_b = s["ft_b"][columns(perm_b, h // 2)]
    # The head's inputs: per perspective the board products, then the threat products
    half_in = (h + ht) // 2
    one = np.concatenate([perm_b, h // 2 + perm_t])
    l1 = s["l1"].transpose(0, 2, 1, 3).reshape(len(s["l1"]), 16, h + ht)
    l1 = l1[:, :, np.concatenate([one, half_in + one])]
    l1 = l1.reshape(len(l1), 16, (h + ht) // 2, 2).transpose(0, 2, 1, 3)
    parts = [s["header"], ft_w, ft_b]
    if ht:
        parts += [s["th_w"][:, columns(perm_t, ht // 2)], s["th_b"][columns(perm_t, ht // 2)]]
    parts += [l1, s["tail"]]
    out = b"".join(np.ascontiguousarray(p).tobytes() for p in parts)
    assert len(out) == len(data)
    with open(dst, "wb") as f:
        f.write(out)
    print(f"wrote {dst}")


if __name__ == "__main__":
    main()
