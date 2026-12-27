"""The trainer's --output-form parts16 against plain torch, on real positions (needs a GPU).

    python tests/output_parts.py <checkpoint of a --threat-inputs 256 network> <shard, without its extension>

Losses and gradients must equal autograd's, with and without a win curve; steps, a checkpoint and an ordering of the unit
pairs must do what they say.
"""
import os
import sys

import numpy as np
import torch

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "nnue")
sys.path.insert(0, os.path.join(root, "fast_streaming"))
import train as T  # noqa: E402

dev, n = torch.device("cuda"), 4096
start = torch.load(sys.argv[1], map_location=dev)["net"]
raw = {c: np.fromfile(f"{sys.argv[2]}.{c}", dtype=T.SHARD_COLS[c], count=n * (16 if c == "pcs" else 1)) for c in ("occ", "pcs", "white", "results", "future")}
occ, pcs = torch.from_numpy(raw["occ"].view(np.int64)).to(dev), torch.from_numpy(raw["pcs"].reshape(-1, 16)).to(dev)
white = torch.from_numpy(raw["white"]).to(dev).bool()
targets = [torch.where(white, x, 1 - x) for x in (torch.from_numpy(raw[c]).to(dev) for c in ("results", "future"))]
ids, bucket = T.decode_views_cuda(occ, pcs, white, torch.tensor(T.KING_BUCKET_MAPS[12], dtype=torch.int32, device=dev), True, 8)
threats = T.decode_full_threats_cuda(occ, pcs, white)
FORM = ("extra_r", "extra_b", "extra_d", "extra_v")


def facts_of(row):
    """The three rows of extra_d for a position: [stm's pieces and the other's, by feature number]."""
    pieces = [(i // 64 % 12, i % 64) for i in row if i >= 0]
    count = [sum(p == q for p, _ in pieces) for q in range(12)]
    apart = [count[t] - count[t + 6] for t in range(5)]
    worth = sum(a * v for a, v in zip(apart, (0, 3, 3, 5, 9)))
    if not any(apart[1:]):
        state = 0
    elif apart[1] == -apart[2] and apart[3] == apart[4] == 0:
        state = 1
    else:
        state = 2 if abs(worth) <= 2 else 3
    shades = [[(s // 8 + s % 8) % 2 for p, s in pieces if p == b] for b in (2, 8)]
    opposite = [len(x) for x in shades] == [1, 1] and shades[0] != shades[1]
    return min(abs(apart[0]), 3), 4 + state, 8 + (count[4] + count[10] > 0) + 2 * opposite


facts = torch.tensor([facts_of(row) for row in ids[:n].tolist()], device=dev)
print("positions by fact:", torch.bincount(facts.view(-1), minlength=12).tolist())


def network(state):
    torch.manual_seed(5)
    net = T.Net(1024, aux=True, king_buckets=12, pairwise=True, out_buckets=8, threat_inputs=256, output_form="parts16").to(dev)
    net.load_state_dict(state, strict=False)
    opt = torch.optim.Adam(net.parameters(), lr=1e-3, fused=True)
    return net, opt, [p.detach().clone() for p in net.parameters()]


def output(net, par, act):
    """The main output from the products [n, 1024], in plain torch, and its part sums."""
    x = act * par["out.weight"][bucket]
    parts = x.view(n, 2, 32, 8, 2).sum((2, 4)).view(n, 16)
    h = (par["extra_b"] + par["extra_d"][facts].sum(1) + (parts / net.part_size) @ par["extra_r"].T).clamp(0, 1)
    return x.sum(1) + par["out.bias"][bucket] + (h * par["extra_v"][bucket]).sum(1), parts


worst = 1.0
for name in (None, "net47.json"):
    rows = name and T.read_curve(os.path.join(root, "curves", name))
    for zero in (True, False):
        net, opt, ema = network(start)
        if not zero:
            with torch.no_grad():
                for k in FORM:
                    getattr(net, k).add_(torch.randn_like(getattr(net, k)) * 0.1)
        trainer = T.ThreatTrainer(net, opt, ema, 0.999, (1.0, 1.0, 0.0))
        trainer.curve = rows and T.curve_tensor(rows, dev)
        net.train()
        trainer.backward(*trainer.forward(ids, threats, bucket, targets))
        losses = trainer.take_losses()[:2]
        # The tables in half precision, as the kernels read them.
        par = {k: v.detach().double().requires_grad_() for k, v in net.named_parameters() if k not in ("base_ft", "bucket_ft", "full_threats")}
        table, threat = (x.double().requires_grad_() for x in (trainer.half, trainer.threat_half))
        take = lambda w, k: torch.cat([(w[j.clamp(min=0).long()] * (j >= 0)[..., None]).sum(1) for j in k.split(1024)])
        got = take(threat, threats)
        pad = torch.zeros(2 * n, 384, device=dev, dtype=torch.float64)
        unit = (take(table, ids) + par["ft_bias"] + torch.cat([got[:, :128], pad, got[:, 128:], pad], 1)).clamp(0, 1)
        act = (unit[:, :512] * unit[:, 512:]).view(2, n, 512).transpose(0, 1).reshape(n, 1024)
        main, parts = output(net, par, act)
        aux = (act * par["aux.weight"][bucket]).sum(1) + par["aux.bias"][bucket]
        if rows:
            s, o = torch.tensor(rows, dtype=torch.float64, device=dev)[bucket].unbind(1)
            points = (torch.sigmoid((400 * main - o) / s) + torch.sigmoid((400 * main + o) / s)) / 2
        else:
            points = torch.sigmoid(main)
        squares = [(points - targets[0].double()) ** 2, (torch.sigmoid(aux) - targets[1].double()) ** 2]
        (squares[0].mean() + squares[1].mean()).backward()
        assert torch.allclose(net.part_size.double(), parts.detach().square().mean(0).sqrt(), rtol=1e-4)
        print(f"curve {name}, {'start' if zero else 'random numbers'}: losses {[x / n for x in losses]}, reference {[float(x.detach().mean()) for x in squares]}")
        assert all(abs(a - float(b.detach().sum())) < 1e-5 * a for a, b in zip(losses, squares))
        small = ("out.weight", "aux.weight", "out.bias", "aux.bias", "ft_bias")
        pairs = [("pieces", trainer.grad, table.grad), ("threats", trainer.threat_grad, threat.grad)]
        for names, flat in ((small, trainer.small_grad), (FORM, trainer.form_grad)):
            pairs += [(k, g, par[k].grad) for k, g in zip(names, flat.split([par[k].numel() for k in names]))]
        for k, a, b in pairs:
            a, b = a.double().reshape(-1), b.reshape(-1)
            if zero and k in FORM[:3]:  # with output weights of nothing these have no gradient yet
                assert not a.any() and not b.any()
                continue
            cosine, gap = float(torch.nn.functional.cosine_similarity(a, b, 0)), float((a - b).norm() / b.norm())
            worst = min(worst, cosine)
            print(f"  {k:10s} size {float(b.norm()):.3e}, relative difference {gap:.1e}, cosine {cosine:.7f}")
        del trainer, table, threat, par, act, unit, got
assert worst > 0.9999, worst
print(f"gradients: least cosine {worst:.7f}")


def steps(trainer, count):
    for _ in range(count):
        trainer.backward(*trainer.forward(ids, threats, bucket, targets))
        trainer.update()
    return trainer.take_losses()[0] / n / count


net, opt, ema = network(start)
trainer = T.ThreatTrainer(net, opt, ema, 0.9, (1.0, 1.0, 0.0))
# One step of the form's numbers against torch's own Adam.
trainer.backward(*trainer.forward(ids, threats, bucket, targets))
plain = torch.nn.Parameter(trainer.form.clone())
plain.grad = trainer.form_grad.clone()
torch.optim.Adam([plain], lr=1e-3 * T.FORM_LR, fused=True).step()
trainer.update()
assert torch.allclose(trainer.form, plain.detach(), atol=1e-6) and not trainer.form_grad.any()
first = steps(trainer, 20)
saved = {"net": {k: v.clone() for k, v in net.state_dict().items()}, "opt": opt.state_dict(), "ema": [e.clone() for e in ema]}
torch.save(saved, "/dev/shm/output_parts.pt")
saved = torch.load("/dev/shm/output_parts.pt", map_location=dev)
os.remove("/dev/shm/output_parts.pt")
again, opt2, _ = network(saved["net"])
opt2.load_state_dict(saved["opt"])
other = T.ThreatTrainer(again, opt2, saved["ema"], 0.9, (1.0, 1.0, 0.0))
a, b = steps(trainer, 5), steps(other, 5)
assert trainer.steps == other.steps == 26 and b < first and abs(a - b) < 1e-5, (first, a, b)
gap = max(float((x - y).abs().max()) for x, y in zip([*net.parameters(), *ema], [*again.parameters(), *saved["ema"]]))
moments = max(float((x - y).abs().max()) for x, y in zip(trainer.keep[1][4:], other.keep[1][4:]))
assert float((trainer.form - other.form).abs().max()) < 1e-3
print(f"20 steps, saved and resumed: loss {first:.5f} -> {a:.5f} and {b:.5f}; largest gap of a parameter or its average {gap:.1e}, of the form's second moment {moments:.1e}")

order = np.concatenate([np.random.default_rng(1).permutation(128), 128 + np.random.default_rng(2).permutation(384)])
moved = dict(start)
T.order_pairs(moved, order)
values = []
for state in (start, moved):
    net, opt, ema = network(state)
    trainer = T.ThreatTrainer(net, opt, ema, 0.9, (1.0, 1.0, 0.0))
    trainer.forward(ids, threats, bucket, targets)
    values.append((trainer.dy.clone(), trainer.lanes[:2 * n].clone()))
assert torch.allclose(values[0][0], values[1][0], atol=1e-9) and not torch.allclose(values[0][1], values[1][1], atol=1e-3)
try:
    T.order_pairs(dict(start), np.arange(512)[::-1].copy())
except SystemExit:
    print("a new order of the unit pairs changes the parts and no value; an order that moves the threat-fed pairs is refused")
else:
    raise AssertionError("a bad order was taken")
print("all passed")
