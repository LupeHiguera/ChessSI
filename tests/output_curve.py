"""The trainer's win curve (--output-curve), its way and that of --ft-decay from the command line into the trainer, and which
checkpoints a run may start from. Needs a C++20 compiler and no GPU.

    python tests/output_curve.py

The text of the CUDA kernel is compiled as C++, with stand-ins for CUDA's words, and launched by ThreatTrainer.forward(). Its
losses and gradients must equal those of autograd. How the card itself rounds is not covered.
"""
import contextlib
import ctypes
import hashlib
import inspect
import io
import json
import os
import re
import subprocess
import sys
import tempfile

import numpy as np
import torch

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "nnue")
sys.path.insert(0, os.path.join(root, "fast_streaming"))
import train as T  # noqa: E402

CUDA = """
#include <atomic>
#include <barrier>
#include <math.h>
#include <thread>
#include <vector>
#define __global__
#define __shared__ static
#define OUTB 8
#define MAXHEADS 3
struct Index { int x; };
static const Index blockDim{256};
static thread_local Index threadIdx, blockIdx;
static std::barrier<> block_barrier(256);
static void __syncthreads() { block_barrier.arrive_and_wait(); }
template <class V> static void atomicAdd(V* at, V by) { std::atomic_ref<V>(*at).fetch_add(by); }
"""
LAUNCH = """
template <auto Kernel> struct Cpu;
template <class... A, void (*Kernel)(A...)> struct Cpu<Kernel> {
    static void run(int blocks, A... args) {
        std::vector<std::thread> threads;
        for (int t = 0; t < blockDim.x; ++t)
            threads.emplace_back([=] {
                threadIdx.x = t;
                for (blockIdx.x = 0; blockIdx.x < blocks; ++blockIdx.x) { Kernel(args...); __syncthreads(); }
            });
        for (auto& t : threads) t.join();
    }
};
extern "C" { void *cpu_plain = (void*)Cpu<head_losses>::run, *cpu_curve = (void*)Cpu<head_losses_curve>::run; }
"""


def cpu_kernel(lib, name):
    """A compiled kernel, launched the way cupy launches one: (grid, block, arguments)."""
    kinds = {np.uint64: ctypes.c_void_p, np.float32: ctypes.c_float, int: ctypes.c_int}
    address = ctypes.c_void_p.in_dll(lib, f"cpu_{name}").value

    def launch(grid, block, args):
        assert block == (256,)
        run = ctypes.CFUNCTYPE(None, ctypes.c_int, *(kinds[type(x)] for x in args))(address)
        run(*grid, *(x.item() if isinstance(x, np.generic) else x for x in args))
    return launch


def check_losses(plain, curved):
    """ThreatTrainer's losses and gradients against autograd's, with a curve and without one."""
    pairs, weights = [[155 + 13 * b, 580 - 55 * b] for b in range(8)], (1.0, 0.7, 0.3)
    T.curve_kernel = lambda: curved
    for heads, n in ((1, 1000), (2, 700), (3, 777)):
        net = T.Net(8, aux=heads > 1, teacher=heads > 2, king_buckets=12, pairwise=True, out_buckets=8, threat_inputs=8)
        trainer = T.ThreatTrainer(net, torch.optim.Adam(net.parameters()), None, 0.0, weights)
        layers = [net.out, net.aux, net.teach][:heads]
        for x in layers:
            x.bias.data.normal_(0, 0.2)  # a view of trainer.small
        part = 1.5 * torch.randn(heads, 2, n)  # what the forward pass leaves: each perspective's share of the outputs
        part[0, 0, :4] = torch.tensor([75.0, -75.0, 7.5, -7.5])
        bucket, targets, ids = torch.randint(0, 8, (n,)), [torch.rand(n) for _ in range(heads)], torch.zeros(2 * n, 32, dtype=torch.int32)
        T.threat_kernels = lambda: {"row_keys": lambda *_: None, "head_losses": plain,
                                    "threat_net_fwd": lambda *_: trainer.part[:part.numel()].copy_(part.view(-1))}

        def ours(rows):
            trainer.curve = None if rows is None else T.curve_tensor(rows, "cpu")
            trainer.small_grad.zero_()
            trainer.forward(ids, ids, bucket, targets)
            first = heads * 8 * 8
            return trainer.dy.view(heads, n).double(), trainer.small_grad[first:first + heads * 8].view(heads, 8).double(), torch.tensor(trainer.take_losses()[:heads])

        def autograd(rows):
            bias = torch.stack([x.bias.detach().double() for x in layers]).requires_grad_()
            out = part.double().sum(1) + bias[:, bucket]
            out.retain_grad()
            points = torch.sigmoid(out)
            if rows is not None:
                s, o = torch.tensor(rows, dtype=torch.float64)[bucket].unbind(1)
                v = 400 * out[0]
                points = torch.cat([((torch.sigmoid((v - o) / s) + torch.sigmoid((v + o) / s)) / 2)[None], points[1:]])
            squares = (points - torch.stack(targets).double()) ** 2
            (squares.mean(1) @ torch.tensor(weights[:heads], dtype=torch.float64)).backward()
            return out.grad, bias.grad, squares.detach().sum(1)

        gap = lambda got, want: max(float(((g - w).abs().view(heads, -1).amax(1) / w.abs().view(heads, -1).amax(1)).max()) for g, w in zip(got, want))
        flat = [[400, 0]] * 8
        gaps = gap(ours(pairs), autograd(pairs)), gap(ours(None), autograd(None)), gap(ours(flat), ours(None))
        assert max(gaps) < 1e-5, f"the kernel's losses or gradients are wrong: {gaps}"
        assert gap(ours(pairs), autograd(None)) > 0.01  # the comparison can tell the two links apart
        print(f"{heads} heads, {n} rows: the curve equals autograd (largest relative gap {gaps[0]:.1e}), so does the plain kernel "
              f"({gaps[1]:.1e}); at S 400, o 0 the two kernels agree ({gaps[2]:.1e})")


class Started(Exception):
    """The run got past its checks and asked for its shards (or, in check_handover, for its first batch)."""


class CpuTorch:
    """torch as train_streaming sees it without a card: "cuda" is the CPU, and the run ends where it would load its first batch."""
    device = staticmethod(lambda name: torch.device("cpu"))

    class cuda:
        @staticmethod
        def Stream(device):
            raise Started

    def __getattr__(self, name):
        return getattr(torch, name)


def check_handover(folder):
    """Both options reach the ThreatTrainer that a run builds. The other checks build their own, or stop before the run does."""
    shards, net47, made = os.path.join(folder, "shards"), os.path.join(root, "curves", "net47.json"), []
    os.mkdir(shards)
    for name, text in (("FUTURE_PLIES", "8\n"), ("one.manifest", "one 1\n")):
        with open(os.path.join(shards, name), "w") as f:
            f.write(text)
    for column, kind in T.SHARD_COLS.items():
        np.ones(16 if column == "pcs" else 1, dtype=kind).tofile(os.path.join(shards, f"one.{column}"))

    class Recorded(T.ThreatTrainer):
        def __init__(self, *args):
            super().__init__(*args)
            made.append(self)
    T.torch, T.ThreatTrainer, T.screlu_kernels, usual = CpuTorch(), Recorded, lambda: None, T.ThreatTrainer
    want = T.curve_tensor(T.read_curve(net47), "cpu")
    for decay in (0.0, 0.01):
        for curve in (None, want):
            sys.argv = ["train.py", "--shards", shards, os.path.join(folder, "y.nnue"), "--lambda", "0", "--hidden", "8", "--king-buckets", "12",
                        "--pairwise", "--out-buckets", "8", "--threat-inputs", "8", *(["--ft-decay", str(decay)] if decay else []),
                        *([] if curve is None else ["--output-curve", net47])]
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    T.main()
                raise AssertionError("the trainer returned")
            except Started:
                trainer = made.pop()
            assert trainer.ft_decay == decay, f"--ft-decay {decay} does not reach the trainer, which has {trainer.ft_decay}"
            reached = trainer.curve is None if curve is None else trainer.curve is not None and torch.equal(trainer.curve, curve)
            assert reached, "--output-curve does not reach the trainer"
    T.torch, T.ThreatTrainer = torch, usual
    print("a run hands --ft-decay and --output-curve to its trainer, each alone, both and neither")


def refusal(*argv):
    """What the trainer says when it refuses these options, or None when it goes on to its shards."""
    def started(_):
        raise Started
    T.shard_items, T.screlu_kernels, sys.argv, said = started, lambda: None, ["train.py", *argv], io.StringIO()
    try:
        with contextlib.redirect_stderr(said):
            T.main()
    except Started:
        return None
    except SystemExit as e:
        return said.getvalue().rsplit("error: ", 1)[1] if e.code == 2 else e.code  # argparse prints the names of all options first
    raise AssertionError("the trainer returned")


def check_options(folder):
    def write(name, text):
        with open(os.path.join(folder, name), "w") as f:
            f.write(text)
        return f.name
    net47 = os.path.join(root, "curves", "net47.json")
    with open(net47) as f:
        good = json.load(f)["curve"]
    other = [[s + 1, o] for s, o in good]
    out, stage = os.path.join(folder, "x.nnue"), ["--shards", "none", "--threat-inputs", "256", "--lambda", "0"]
    curve, other_curve = ["--output-curve", net47], ["--output-curve", write("other.json", json.dumps({"curve": other}))]

    assert refusal(out, *stage) is None and refusal(out, *stage, *curve) is None and refusal(out, *stage, "--ft-decay", "0.01") is None
    for argv in ([*stage, *curve, "--lambda", "0.75"], [*stage, *curve, "--teacher-blend", "0.1"], [*stage, *curve, "--threat-inputs", "0"], [*stage[2:], *curve]):
        assert (refusal(out, *argv) or "").startswith("--output-curve needs"), argv
    for argv in ([*stage, "--threat-inputs", "0"], stage[2:]):
        assert (refusal(out, *argv, "--ft-decay", "0.01") or "").startswith("--ft-decay needs"), argv
    nan, inf = float("nan"), float("inf")
    rows = [good[:7], good + good[:1], [], [r + [1] for r in good], [r[:1] for r in good], [r[0] for r in good], None,
            *([*good[:7], bad] for bad in ([0, 100], [-300, 100], [300, -1], [nan, 100], [300, nan], [inf, 100], [300, inf], ["x", 100], None))]
    files = [json.dumps({"curve": r}) for r in rows] + [json.dumps(good), json.dumps({"table": good}), "", "{"]
    for text in files:
        assert (refusal(out, *stage, "--output-curve", write("bad.json", text)) or "").startswith("--output-curve "), text
    assert refusal(out, *stage, "--output-curve", os.path.join(folder, "absent.json")).startswith("--output-curve ")
    print(f"options: {len(files) + 1} bad curve files and 6 bad combinations refused")

    absent, off, on, decay = {}, {"output_curve": None, "ft_decay": 0.0}, {"output_curve": [[float(x) for x in r] for r in good], "ft_decay": 0.0}, ["--ft-decay", "0.01"]
    decayed = {**off, "ft_decay": 0.01}
    init, resume = ["--init-pt", os.path.join(folder, "start.pt")], ["--resume"]
    cases = (  # what the checkpoint was trained with, how the run starts from it, the run's options, the option it is refused for
        *((saved, init, now, None) for saved in (absent, off, decayed) for now in ([], curve, decay)),  # a stage may take up either option
        (on, init, curve, None), (on, init, [], "--output-curve"), (on, init, other_curve, "--output-curve"),
        *((saved, resume, now, why) for saved in (absent, off) for now, why in (([], None), (curve, "--output-curve"), (decay, "--ft-decay"))),
        (on, resume, curve, None), (on, resume, [], "--output-curve"), (on, resume, other_curve, "--output-curve"), (on, resume, curve + decay, "--ft-decay"),
        (decayed, resume, decay, None), (decayed, resume, [], "--ft-decay"), (decayed, resume, ["--ft-decay", "0.02"], "--ft-decay"),
    )
    for saved, how, now, why in cases:
        for name in ("start.pt", "x.nnue.pt"):  # the checkpoint that is not asked for would be refused, except by a plain start
            wanted = (name == "start.pt") == (how is init)
            torch.save({"net": {}, "args": saved} if wanted else {"net": {}, "args": {"output_curve": other[::-1], "ft_decay": 0.5}}, os.path.join(folder, name))
        said = refusal(out, *stage, *(init if how is resume else []), *how, *now)
        assert (said is None) == (why is None) and (why is None or f"was trained with {why} " in said), (saved, how, now, said)
    for saved, why in ((on, "Only a stage with --lambda 0"), (absent, None), (off, None), (decayed, None)):  # stages that cannot take a curve
        torch.save({"net": {}, "args": saved}, os.path.join(folder, "start.pt"))
        for now in (["--lambda", "0.75"], ["--teacher-blend", "0.1"]):
            said = refusal(out, *stage, *init, *now)
            assert said is None if why is None else why in (said or ""), f"start of another stage: {(saved, now, said)}"
    torch.save({"net": {}}, os.path.join(folder, "start.pt"))  # a file that a tool wrote, without options
    assert refusal(out, *stage, *init, *curve) is None
    print(f"checkpoints: {len(cases) + 9} starts, {sum(why is not None for *_, why in cases) + 2} of them refused")


torch.manual_seed(5)
torch.set_num_threads(1)
with tempfile.TemporaryDirectory() as tmp:
    plain_code = re.search(r"    __global__ void head_losses\(.*?\n    }\n", inspect.getsource(T.fast_nnue_module), re.S)[0]
    with open(os.path.join(tmp, "kernels.cpp"), "w") as f:
        f.write(CUDA + plain_code + T.CURVE_CODE + LAUNCH)
    subprocess.run([os.environ.get("CXX", "g++"), "-std=c++20", "-O2", "-shared", "-fPIC", "-pthread", f.name, "-o", f"{tmp}/kernels.so"], check=True)
    lib = ctypes.CDLL(f"{tmp}/kernels.so")
    check_losses(cpu_kernel(lib, "plain"), cpu_kernel(lib, "curve"))
    check_handover(tmp)
    check_options(tmp)
# This text was also compared on a card. After a change to it, do that again, then write the new hash here.
assert hashlib.sha256(T.CURVE_CODE.encode()).hexdigest()[:12] == "c63aa6c2a82b", "the kernel's text has changed"
print("all passed")
