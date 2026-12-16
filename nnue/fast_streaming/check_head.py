"""Check that a multi-layer-head network (CSNW, or the int8 CSNH and CSNL, with or without the threat stream in the
head's input) evaluates in ChessSI as it did in the trainer that made it.

    python check_head.py <out.nnue.pt> <net.nnue> <chesssi binary> <data.txt> [positions=10000] [stride=1]

<out.nnue.pt> is the state train.py saves after each epoch; <net.nnue> is that epoch's export (<out>.eNN) or the
run's final <out>, which may hold the EMA copy of the weights. The file's format says how the checkpoint is read:
CSNH and CSNL as the int8 head that --qat trains for (Net.qat), CSNW as the int16 one. Run on CPU:

1. Export: exporting the checkpoint's weights (raw, or EMA) with train.export reproduces <net.nnue> byte for byte.
2. Engine: the engine's "eval" equals check_inference.py's reference for the file on every position (exact through
   the head's first layer; see check_inference.py for the float tail).
3. Meaning: the trainer's own head (Net._heads) on the engine's integer products and weights equals the engine on
   every position, with check 2's tolerance. This is the check that the trainer and the engine read the file the same
   way (perspective order, threat products after the board's, buckets). For the int8 head it is the trainer's own
   quantisation-aware forward pass, in float32 as in training; for CSNW, the weights and products are rounded here.
4. For information, the trainer minus the engine: on the float weights and products (the model a run without --qat
   optimises), and for the int8 head its quantisation-aware forward pass (the model a --qat run optimises), which
   differs from the engine only where the engine truncates to a centipawn.
5. For information: the share of the head's input values, and of its 2- and 4-value blocks, that are non-zero in the
   engine, which skips zero blocks (4 values for the int8 head, 2 for CSNW).
"""
import copy
import os
import sys
import tempfile

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import train as T  # noqa: E402  (this folder's trainer; check_inference's "from train import" then resolves to it)
import check_inference as CI  # noqa: E402


def make_net(state, qat=None):
    """The checkpoint's network with its raw weights, read as the int8 head if qat (None: as its run trained it)."""
    a = state["args"]
    net = T.Net(a["hidden"], aux=a.get("aux_weight", 0) > 0, teacher=a.get("teacher_col_weight", 0) > 0,
                king_buckets=a["king_buckets"], pairwise=a["pairwise"], out_buckets=a["out_buckets"], mlp=a["mlp"],
                threat_hidden=a.get("threat_hidden", 0), threat_vocab=a.get("threat_vocab", 3072),
                qat=a.get("qat", False) if qat is None else qat)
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


def head_input(net, batch, quantised=False):
    """Net.head_input's (2, n, width), with the first layer and threat stream computed by embedding_bag on the CPU
    from Net.ft_weights (on the int16 grid for the int8 head). quantised, for CSNW: the weights rounded as
    train.export rounds them, and each product rounded as the engine's (a * b + 64) >> 7, on the 0..255 scale."""
    us, them, threats, _ = batch
    assert not (quantised and net.qat), "the int8 head's own forward pass rounds as the engine does"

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

    if quantised:  # export folds the king buckets in float32
        tot = (net.bucket_ft.float() + net.base_ft.float().unsqueeze(0)).view(-1, net.base_ft.shape[1])
        bias, threat_w, threat_b = net.ft_bias, net.threat_ft, net.threat_bias
    else:
        tot, bias, threat_w, threat_b = net.ft_weights()
    sides = [pairwise(us, tot, bias), pairwise(them, tot, bias)]
    if threats is not None:
        sides = [torch.cat([s, pairwise(t, threat_w, threat_b)], 1) for s, t in zip(sides, threats)]
    return torch.stack(sides)


def forward(net, batch, quantised=False):
    """The trainer's output (before sigmoid; times 400 is centipawns): head_input, then the trainer's own Net._heads,
    for CSNW quantised with its L1 weights rounded to their int16 scale."""
    hidden = head_input(net, batch, quantised)
    l1_w = net.l1_w.data
    if quantised:
        s = T.l1_scale(l1_w)
        net.l1_w.data = torch.round(l1_w.float() * s).double() / s
    try:
        return net._heads(hidden, batch[3])[0]
    finally:
        net.l1_w.data = l1_w


def errors(name, d):
    return (f"{name}: mean {d.mean():+.2f} cp, mean |.| {np.abs(d).mean():.2f}, "
            f"99th percentile |.| {np.percentile(np.abs(d), 99):.1f}, max |.| {np.abs(d).max():.1f}")


def main():
    pt, nnue, engine, data = sys.argv[1:5]
    count = int(sys.argv[5]) if len(sys.argv) > 5 else 10000
    stride = int(sys.argv[6]) if len(sys.argv) > 6 else 1
    state = torch.load(pt, map_location="cpu", weights_only=False)
    a = state["args"]
    assert a["mlp"], "check_head.py is for --mlp networks; check_inference.py covers the others"
    with open(nnue, "rb") as f:
        target = f.read()
    int8 = target[:4] in (b"CSNH", b"CSNL")
    optimised = "the model this run optimised"
    net = make_net(state, qat=int8)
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
    print(f"1. export: {nnue} ({target[:4].decode()}) is "
          f"{'the export of the checkpoint' + chr(39) + 's ' + match + ' weights' if match else 'NOT an export of this checkpoint'}"
          f"; the run {'used' if a.get('qat') else 'did not use'} --qat")
    if not match:
        return 1

    fens = CI.read_fens(data, count, stride)
    evals = CI.engine_evals(engine, nnue, fens)
    if evals is None:
        return 1
    qnet = CI.load(nnue)
    nearest = CI.rounds(qnet)
    refs = [CI.reference(qnet, fen) for fen in fens]
    bad = sum(not CI.agrees(e, r, nearest) for e, r in zip(evals, refs))
    edge = sum(e != CI.expected(r, nearest) and CI.agrees(e, r, nearest) for e, r in zip(evals, refs))
    print(f"2. engine: {len(fens) - bad}/{len(fens)} positions equal to the file's reference ({edge} at a rounding boundary)")

    # The int8 head's forward pass runs in float32 as in training, so its first layer rounds as export's does; the
    # float model and the CSNW emulation run in float64.
    net = net.eval()
    net64 = copy.deepcopy(net).double()
    net64.qat = False
    quant, flt, nz = [], [], []
    with torch.no_grad():
        for i in range(0, len(fens), 512):
            batch = encode(fens[i:i + 512], a)
            if int8:
                quant.append(forward(net, batch).double() * T.SCALE)
                nz.append(T.int8_products(head_input(net, batch)) > 0)
            else:
                quant.append(forward(net64, batch, quantised=True) * T.SCALE)
                nz.append(head_input(net64, batch, quantised=True) > 0)
            flt.append(forward(net64, batch) * T.SCALE)
    quant = torch.cat(quant).tolist()
    qbad = [(f, e, r) for f, e, r in zip(fens, evals, quant) if not CI.agrees(e, r, nearest)]
    qedge = sum(e != CI.expected(r, nearest) and CI.agrees(e, r, nearest) for e, r in zip(evals, quant))
    what = "quantisation-aware forward pass" if int8 else "head on quantised weights and activations"
    print(f"3. meaning: {len(fens) - len(qbad)}/{len(fens)} positions where the engine equals the trainer's {what} "
          f"({qedge} at a rounding boundary)")
    for f, e, r in qbad[:3]:
        print(f"   {f}: engine {e}, trainer {r:.4f}")
    ev = np.array(evals)
    print(errors(f"4. trainer on float weights minus engine{'' if a.get('qat') else ' (' + optimised + ')'}",
                 torch.cat(flt).numpy() - ev))
    if int8:
        print(errors(f"   trainer's quantisation-aware forward pass minus engine{' (' + optimised + ')' if a.get('qat') else ''}",
                     np.array(quant) - ev))
    nz = torch.cat([z.permute(1, 0, 2).reshape(z.shape[1], -1) for z in nz])  # per position, the head's whole input
    half_h, half_t = a["hidden"] // 2, a.get("threat_hidden", 0) // 2
    board = torch.cat([nz[:, :half_h], nz[:, half_h + half_t:2 * half_h + half_t]], 1)
    threat = torch.cat([nz[:, half_h:half_h + half_t], nz[:, 2 * half_h + half_t:]], 1)

    def share(z, size):
        return z.view(z.shape[0], -1, size).any(-1).float().mean().item()

    print(f"5. non-zero in the engine: values {share(nz, 1):.3f}, 2-value blocks {share(nz, 2):.3f}, "
          f"4-value blocks {share(nz, 4):.3f} (board {share(board, 4):.3f}"
          + (f", threat {share(threat, 4):.3f}" if half_t else "")
          + f"), {share(nz, 4) * nz.shape[1] / 4:.0f} of {nz.shape[1] // 4} 4-value blocks per evaluation")
    ok = bad == 0 and not qbad
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
