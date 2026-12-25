"""The trainer's full threat inputs against independent references, on real positions (needs a GPU and python-chess).

    python tests/threat_inputs.py <datagen text file> [exported network to write]

Decoded inputs must equal check_inference's, made with python-chess. The network's losses and gradients, and its
parameters after some training steps, must equal a plain torch version's. With a path, writes a network with random
weights for nnue/check_inference.py.
"""
import functools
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
lut = torch.tensor(T.KING_BUCKET_MAPS[12], dtype=torch.int32, device=dev)
board, bucket = T.decode_views_cuda(occ, pcs, white, lut, True, 8)


def pair(h, t, aux, teacher):
    """Two networks with the same random weights, their optimizers and EMA copies."""
    nets = [T.Net(h, aux=aux, teacher=teacher, king_buckets=12, pairwise=True, out_buckets=8, threat_inputs=t).to(dev) for _ in range(2)]
    with torch.no_grad():
        for name, p in nets[0].named_parameters():
            p.uniform_(0, 0.5) if name == "ft_bias" else p.normal_(0, 0.1)
    nets[1].load_state_dict(nets[0].state_dict())
    # A high learning rate, so that weights reach the clip.
    opts = [torch.optim.Adam(net.parameters(), lr=0.5, fused=True) for net in nets]
    return nets, opts, [[p.detach().clone() for p in net.parameters()] for net in nets]


for h, t, aux, teacher, decay in ((64, 64, False, False, 0.0), (64, 32, True, True, 0.1), (768, 256, True, False, 0.0)):
    (net, mine), (opt, my_opt), (ema, my_ema) = pair(h, t, aux, teacher)
    trainer = T.ThreatTrainer(mine, my_opt, my_ema, 0.9, (1.0, 0.7, 0.3), decay)
    heads = [(x, w) for x, w in ((net.out, 1.0), (net.aux, 0.7), (net.teach, 0.3)) if x is not None]
    targets = [torch.rand(n, device=dev) for _ in heads]
    trainer.backward(*trainer.forward(board, ids, bucket, targets))

    # The reference reads the tables in half precision, as the kernels do. They also keep the values before the clamp in half
    # precision, so the outputs' gradient is taken at those. torch passes the gradient at exactly 0 and 1, where the kernels do not.
    leaf = lambda x: x.detach().double().requires_grad_()
    piece, threat = leaf((net.bucket_ft + net.base_ft).view(-1, h).half()), leaf(net.full_threats.half())
    bias, weights, biases = leaf(net.ft_bias), leaf(torch.stack([x.weight for x, _ in heads])), leaf(torch.stack([x.bias for x, _ in heads]))
    take = lambda w, k: (w[k.clamp(min=0).long()] * (k >= 0)[..., None]).sum(1)
    thr = take(threat, ids)
    pad = torch.zeros(2 * n, (h - t) // 2, device=dev, dtype=torch.float64)
    pre = bias + take(piece, board) + torch.cat([thr[:, :t // 2], pad, thr[:, t // 2:], pad], 1)

    def outputs(v):
        act = v[:, :h // 2].clamp(0, 1) * v[:, h // 2:].clamp(0, 1)
        return (torch.cat([act[:n], act[n:]], 1) * weights[:, bucket]).sum(2) + biases[:, bucket]
    out = leaf(outputs(pre))
    losses = (torch.sigmoid(out) - torch.stack(targets).double()) ** 2
    for got, want in zip(trainer.take_losses(), losses.sum(1).tolist()):
        assert abs(got - want) < 1e-6 * want, (h, t, got, want)
    (losses.mean(1) * torch.tensor([w for _, w in heads], device=dev)).sum().backward()
    kept = trainer.pre.double()
    capped = pre.detach().clamp(-2, 2)  # as the kernels store them; the clamp to [0, 1] follows
    assert ((kept - capped).abs() <= capped.abs() * 2 ** -11 + 1e-5).all()  # a half's rounding, and a float sum's
    edge = (kept <= 0) | (kept >= 1)
    kept.requires_grad_()
    outputs(kept).backward(out.grad)
    pre.backward(kept.grad.masked_fill(edge, 0))
    small = torch.cat([x.grad.reshape(-1) for x in (weights, biases, bias)])
    gaps = [float((x - y).abs().max() / y.abs().max()) for x, y in
            ((trainer.grad, piece.grad), (trainer.threat_grad, threat.grad), *zip(trainer.small_grad.split([weights.numel(), biases.numel(), h]),
                                                                                  small.split([weights.numel(), biases.numel(), h])))]
    assert max(gaps) < 1e-5, (h, t, gaps)
    print(f"first layer {h}, threats {t}, {len(heads)} heads: losses and gradients equal the reference (largest relative gap {max(gaps):.1e})")

    for step in range(8):
        grads = {name: torch.randn_like(p) * 1e-3 for name, p in net.named_parameters()}
        # Summed in the kernel's order: Adam magnifies the rounding of a sum that nearly cancels.
        grads["base_ft"] = functools.reduce(torch.add, grads["bucket_ft"])
        for name, p in net.named_parameters():
            p.grad = grads[name]
        trainer.grad.copy_(grads["bucket_ft"].view(trainer.grad.shape))
        trainer.threat_grad.copy_(grads["full_threats"])
        parts = [x for x in ("out", "aux", "teach") if getattr(net, x) is not None]
        trainer.small_grad.copy_(torch.cat([grads[f"{x}.weight"].view(-1) for x in parts] + [grads[f"{x}.bias"] for x in parts] + [grads["ft_bias"]]))
        with torch.no_grad():  # AdamW's decay, on the piece weights only
            net.base_ft.mul_(1 - 0.5 * decay)
            net.bucket_ft.mul_(1 - 0.5 * decay)
        opt.step()
        net.clip()
        torch._foreach_lerp_(ema, [p.detach() for p in net.parameters()], 0.1)
        trainer.update()
    gap = 0.0
    for (name, p), q, e, f in zip(net.named_parameters(), mine.parameters(), ema, my_ema):
        x, y = opt.state[p], my_opt.state[q]
        assert int(x["step"]) == int(y["step"]) == 8, name
        for u, v in ((p.detach(), q.detach()), (e, f), (x["exp_avg"], y["exp_avg"]), (x["exp_avg_sq"], y["exp_avg_sq"])):
            gap = max(gap, float((u - v).abs().max() / u.abs().max()))
    assert gap < 1e-4, gap
    assert not any(float(g.abs().max()) for g in (trainer.grad, trainer.threat_grad, trainer.small_grad))
    assert torch.equal(trainer.half, (mine.bucket_ft + mine.base_ft).detach().view(trainer.half.shape).half())
    assert torch.equal(trainer.threat_half, mine.full_threats.detach().half())
    print(f"  8 steps of Adam (decay {decay}), clip and EMA equal torch's (largest relative gap {gap:.1e})")
    del net, mine, trainer

if len(sys.argv) > 2:
    net = T.Net(768, king_buckets=12, pairwise=True, out_buckets=8, threat_inputs=256).to(dev)
    with torch.no_grad():
        net.full_threats.normal_(0, 0.1)
    net.clip()
    T.export(net, sys.argv[2], True, 12, T.KING_BUCKET_MAPS[12], True, 8)
    print(f"wrote {sys.argv[2]}")
