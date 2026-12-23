"""The trainer's full threat inputs against independent references, on real positions (needs a GPU and python-chess).

    python tests/threat_inputs.py <datagen text file> [exported network to write]

Decoded inputs must equal check_inference's, made with python-chess. The first layer's output and gradients must equal
a plain torch version on the same inputs. With a path, writes a network with random weights for nnue/check_inference.py.
"""
import os
import sys

import numpy as np
import torch

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "nnue")
sys.path.insert(0, root)
import check_inference as ci  # noqa: E402  (imports nnue/train.py as "train")

del sys.modules["train"]
sys.path.insert(0, os.path.join(root, "fast_streaming"))
import train as T  # noqa: E402

fens = []
with open(sys.argv[1]) as f:
    for i, line in enumerate(f):
        if i % 97 == 0:
            fens.append(line.split("|")[0].strip())
        if len(fens) == 1500:
            break
queens = "/".join(["qqqqqqqq", "QQQQQQQQ", "k7", "8", "8", "8", "8", "K7"])
fens += [f"{queens} {c} - - 0 1" for c in "wb"]
feats = np.stack([np.sort(np.array((ids := T.features(fen.split()[0])[0]) + [T.PAD] * (32 - len(ids)))) for fen in fens])
occ, pcs = T.encode(feats)
dev = torch.device("cuda")
occ, pcs = torch.from_numpy(occ.view(np.int64)).to(dev), torch.from_numpy(pcs).to(dev)
white = torch.tensor([fen.split()[1] == "w" for fen in fens], device=dev)
n = len(fens)
ids = T.decode_full_threats_cuda(occ, pcs, white)
got, most = ids.cpu().numpy(), 0
for i, fen in enumerate(fens):
    w, b = ci.full_threats_py(fen.split()[0])
    for row, want in ((i, w if white[i] else b), (i + n, b if white[i] else w)):
        assert sorted(got[row][got[row] >= 0]) == sorted(want), fen
        most = max(most, len(want))
print(f"decode: {2 * n} views equal, {(got >= 0).sum() / (2 * n):.1f} threats each, {most} at most")

torch.manual_seed(1)
for h, t in ((64, 64), (64, 32), (768, 256)):
    lut = torch.tensor(T.KING_BUCKET_MAPS[12], dtype=torch.int32, device=dev)
    board, _ = T.decode_views_cuda(occ, pcs, white, lut, True, 8)
    ws = [torch.randn(12 * 768, h, device=dev) * 0.12, torch.rand(h, device=dev) * 0.5, torch.randn(T.THREAT_INPUTS, t, device=dev) * 0.12]
    ws = [x.half().float() for x in ws]  # the forward pass reads its weights in half precision
    a = [x.clone().requires_grad_() for x in ws]
    b = [x.clone().requires_grad_() for x in ws]
    out = T.ThreatPairwiseFT.apply(board, a[0], a[1], ids, a[2])
    take = lambda w, k: (w[k.clamp(min=0).long()] * (k >= 0)[..., None]).sum(1)
    thr = take(b[2], ids)
    pad = torch.zeros(2 * n, (h - t) // 2, device=dev)
    pre = b[1] + take(b[0], board) + torch.cat([thr[:, :t // 2], pad, thr[:, t // 2:], pad], 1)
    ref = (pre[:, :h // 2].clamp(0, 1) * pre[:, h // 2:].clamp(0, 1)).detach()
    g = torch.randn_like(ref)
    out.backward(g)
    # The kernels keep the values before the clamp in half precision, so a value within rounding of 0 or 1 counts as
    # clamped: the reference gradient is taken at the rounded values.
    kept = pre.detach().half().float()
    x, y = kept[:, :h // 2], kept[:, h // 2:]
    inside = lambda v: (v > 0) & (v < 1)
    pre.backward(torch.cat([g * inside(x) * y.clamp(0, 1), g * inside(y) * x.clamp(0, 1)], 1))
    worst = max(float((x.grad - y.grad).abs().max() / y.grad.abs().max()) for x, y in zip(a, b))
    assert float((out.detach() - ref).abs().max()) < 1e-5 and worst < 1e-4, (h, t, worst)
    print(f"first layer {h}, threats {t}: output and gradients equal the reference (largest relative gradient gap {worst:.1e})")

if len(sys.argv) > 2:
    net = T.Net(768, king_buckets=12, pairwise=True, out_buckets=8, threat_inputs=256).to(dev)
    with torch.no_grad():
        net.full_threats.normal_(0, 0.1)
    net.clip()
    T.export(net, sys.argv[2], True, 12, T.KING_BUCKET_MAPS[12], True, 8)
    print(f"wrote {sys.argv[2]}")
