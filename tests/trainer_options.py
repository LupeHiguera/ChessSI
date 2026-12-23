"""The streaming trainer's shard order, thinning and learning rate (no GPU needed).

    python tests/trainer_options.py
"""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "nnue", "fast_streaming"))
import train as T  # noqa: E402

dir_of = np.repeat(np.arange(25), np.random.default_rng(0).integers(10, 90, 25))
n = len(dir_of)
for epoch in range(1, 4):
    assert np.array_equal(T.shard_order(dir_of, 45, epoch, False), np.random.default_rng([45, epoch]).permutation(n))
orders = [T.shard_order(dir_of, 45, epoch, True) for epoch in range(1, 201)]
assert all(np.array_equal(np.sort(o), np.arange(n)) for o in orders)
assert np.array_equal(orders[0], T.shard_order(dir_of, 45, 1, True)) and not np.array_equal(orders[0], orders[1])
half = np.median(dir_of)
newer = {spread: np.array([(dir_of[T.shard_order(dir_of, 45, e, spread)] > half)[i:i + 6].mean()
                           for e in range(1, 51) for i in range(0, n - 5, 6)]) for spread in (False, True)}
assert newer[True].std() < 0.5 * newer[False].std(), [x.std() for x in newer.values()]
print(f"shard order: every shard once; share of newer shards in a group of 6 varies by {newer[True].std():.3f}, {newer[False].std():.3f} without --spread-order")

rng = np.random.default_rng(1)
rows = {"scores": rng.normal(0, 900, 400_000).astype(np.float32), "white": np.arange(400_000)}
out = T.thin_decided(rows, 0.3, 1000, np.random.default_rng(2))
decided = np.abs(rows["scores"]) >= 1000
kept = np.isin(rows["white"], out["white"])
assert kept[~decided].all() and abs(kept[decided].mean() - 0.3) < 0.01
assert np.array_equal(out["scores"], rows["scores"][kept])
print(f"thinning: every undecided row and {kept[decided].mean():.3f} of the decided ones kept")

assert T.cosine_lr(2e-4, 1e-6, 0) == 2e-4 and math.isclose(T.cosine_lr(2e-4, 1e-6, 1), 1e-6) and T.cosine_lr(2e-4, 1e-6, 1.1) == T.cosine_lr(2e-4, 1e-6, 1)
assert math.isclose(T.cosine_lr(2e-4, 1e-6, 0.5), (2e-4 + 1e-6) / 2)
print("learning rate: from start to final along a cosine")
