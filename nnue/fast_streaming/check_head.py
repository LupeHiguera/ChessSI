"""Check that a multi-layer-head network (CSNW, with or without the threat stream in the head's input) evaluates in
ChessSI as it did in the trainer that made it.

    python check_head.py <out.nnue.pt> <net.nnue> <chesssi binary> <data.txt> [positions=10000] [stride=1]

<out.nnue.pt> is the state train.py saves after each epoch; <net.nnue> is that epoch's export (<out>.eNN) or the
run's final <out>, which may hold the EMA copy of the weights. Three checks, run on CPU:

1. Export: exporting the checkpoint's weights (raw, or EMA) with train.export reproduces <net.nnue> byte for byte.
2. Engine: the engine's "eval" equals check_inference.py's reference for the file on every position (exact through
   the int16 layer; see check_inference.py for the float tail).
3. Meaning: the trainer's own head (Net._heads, in float64) on the exported weights and the engine's int16 products
   equals the engine on every position, with check 2's tolerance. This is the check that the trainer and the engine
   read the file the same way (perspective order, threat products after the board's, buckets).
4. For information: the same head on the float weights and activations minus the engine, so the size of the
   quantisation error.
"""
import os
import sys
import tempfile

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import train as T  # noqa: E402  (this folder's trainer; check_inference's "from train import" then resolves to it)
import check_inference as CI  # noqa: E402


def make_net(state):
    a = state["args"]
    net = T.Net(a["hidden"], aux=a.get("aux_weight", 0) > 0, teacher=a.get("teacher_col_weight", 0) > 0,
                king_buckets=a["king_buckets"], pairwise=a["pairwise"], out_buckets=a["out_buckets"], mlp=a["mlp"],
                threat_hidden=a.get("threat_hidden", 0), threat_vocab=a.get("threat_vocab", 3072))
    net.load_state_dict(state["net"])
    return net


def export_bytes(net, a):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "net.nnue")
        T.export(net, path, a["mirror"], a["king_buckets"], T.KING_BUCKET_MAPS[a["king_buckets"]], a["pairwise"],
                 a["out_buckets"], a["mlp"], a.get("threat_hidden", 0), a.get("threat_vocab", 3072))
        with open(path, "rb") as f:
            return f.read()


def encode(fens, a):
    """Index tensors for a batch of FENs: board and threat features per perspective (side to move first), padded
    with the index one past the table, and the output bucket."""
    bmap = T.KING_BUCKET_MAPS[a["king_buckets"]]
    pad, tpad = a["king_buckets"] * T.PAD, a.get("threat_vocab", 3072)
    ht = a.get("threat_hidden", 0)
    us, them, tus, tthem, ob = [], [], [], [], []
    for fen in fens:
        board, side = fen.split()[:2]
        w, b = T.features(board, True, bmap)
        u, t = (w, b) if side == "w" else (b, w)
        us.append(u + [pad] * (32 - len(u)))
        them.append(t + [pad] * (32 - len(t)))
        ob.append(min(max((len(w) - 2) // 4, 0), a["out_buckets"] - 1))
        if ht:
            tw, tb = CI.threat_features_py(board, tpad)
            tu, tt = (tw, tb) if side == "w" else (tb, tw)
            tus.append(tu + [tpad] * (32 - len(tu)))
            tthem.append(tt + [tpad] * (32 - len(tt)))
    t = lambda x: torch.tensor(x, dtype=torch.long)  # noqa: E731
    return t(us), t(them), (t(tus), t(tthem)) if ht else None, t(ob)


def forward(net, batch, quantised=False):
    """The trainer's output (before sigmoid; times 400 is centipawns) with the first layer and threat stream computed
    by embedding_bag on the CPU, and the head by the trainer's own Net._heads. quantised: weights rounded as
    train.export rounds them, and each pairwise product rounded as the engine's (a * b + 64) >> 7 on the 0..255
    scale."""
    us, them, threats, ob = batch

    def grid(t, scale):  # export rounds in float32
        return torch.round(t.float() * scale).double() / scale if quantised else t

    def pairwise(idx, table, bias):
        table = grid(table, T.QA)
        table = torch.cat([table, table.new_zeros(1, table.shape[1])])
        acc = torch.nn.functional.embedding_bag(idx, table, mode="sum") + grid(bias, T.QA)
        half = acc.shape[1] // 2
        if quantised:
            a = torch.round(acc * T.QA).clamp(0, T.QA)
            k = T.L1_SHIFT
            return torch.floor((a[:, :half] * a[:, half:] + 2 ** (k - 1)) / 2 ** k) * 2 ** k / (T.QA * T.QA)
        return acc[:, :half].clamp(0, 1) * acc[:, half:].clamp(0, 1)

    if quantised:
        tot = net.bucket_ft.float() + net.base_ft.float().unsqueeze(0)
    else:
        tot = net.bucket_ft + net.base_ft.unsqueeze(0)
    tot = tot.view(-1, net.base_ft.shape[1])
    sides = [pairwise(us, tot, net.ft_bias), pairwise(them, tot, net.ft_bias)]
    if threats is not None:
        sides = [torch.cat([s, pairwise(t, net.threat_ft, net.threat_bias)], 1) for s, t in zip(sides, threats)]
    l1_w = net.l1_w.data
    if quantised:
        s = T.l1_scale(l1_w)
        net.l1_w.data = torch.round(l1_w.float() * s).double() / s
    try:
        return net._heads(torch.stack(sides), ob)[0]
    finally:
        net.l1_w.data = l1_w


def main():
    pt, nnue, engine, data = sys.argv[1:5]
    count = int(sys.argv[5]) if len(sys.argv) > 5 else 10000
    stride = int(sys.argv[6]) if len(sys.argv) > 6 else 1
    state = torch.load(pt, map_location="cpu", weights_only=False)
    a = state["args"]
    assert a["mlp"], "check_head.py is for --mlp networks; check_inference.py covers the others"
    net = make_net(state)
    with open(nnue, "rb") as f:
        target = f.read()
    match = None
    with torch.no_grad():
        if export_bytes(net, a) == target:
            match = "raw"
        elif "ema" in state:
            for p, e in zip(net.parameters(), state["ema"]):
                p.copy_(e)
            net.clip()
            if export_bytes(net, a) == target:
                match = "EMA"
    print(f"1. export: {nnue} is {'the export of the checkpoint' + chr(39) + 's ' + match + ' weights' if match else 'NOT an export of this checkpoint'}")
    if not match:
        return 1

    fens = CI.read_fens(data, count, stride)
    evals = CI.engine_evals(engine, nnue, fens)
    if evals is None:
        return 1
    qnet = CI.load(nnue)
    refs = [CI.reference(qnet, fen) for fen in fens]
    bad = sum(not CI.agrees(e, r, True) for e, r in zip(evals, refs))
    edge = sum(e != CI.expected(r, True) and CI.agrees(e, r, True) for e, r in zip(evals, refs))
    print(f"2. engine: {len(fens) - bad}/{len(fens)} positions equal to the file's reference ({edge} at a rounding boundary)")

    net = net.double().eval()
    quant, flt = [], []
    with torch.no_grad():
        for i in range(0, len(fens), 512):
            batch = encode(fens[i:i + 512], a)
            quant.append(forward(net, batch, quantised=True) * T.SCALE)
            flt.append(forward(net, batch) * T.SCALE)
    quant = torch.cat(quant).tolist()
    qbad = [(f, e, r) for f, e, r in zip(fens, evals, quant) if not CI.agrees(e, r, True)]
    qedge = sum(e != CI.expected(r, True) and CI.agrees(e, r, True) for e, r in zip(evals, quant))
    print(f"3. meaning: {len(fens) - len(qbad)}/{len(fens)} positions where the engine equals the trainer's head on "
          f"quantised weights and activations ({qedge} at a rounding boundary)")
    for f, e, r in qbad[:3]:
        print(f"   {f}: engine {e}, trainer {r:.4f}")
    d = torch.cat(flt).numpy() - np.array(evals)
    print(f"4. quantisation: trainer on float weights minus engine: mean {d.mean():+.2f} cp, mean |.| {np.abs(d).mean():.2f}, "
          f"99th percentile |.| {np.percentile(np.abs(d), 99):.1f}, max |.| {np.abs(d).max():.1f}")
    ok = bad == 0 and not qbad
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
