"""Install one or more local snapshots into an offline SUBLEQ image."""

import argparse
import os
import platform
import shutil
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.host import ROOT
from tools.inference import bpe
from tools.inference.boot import boot, select_model
from tools.inference.core import checked_kernels
from tools.inference.models import load_model
from tools.inference.ports import Assembler

from .predecode import generate
from .weights import bind


def compile_cpu(cpu, backend, flags=()):
    arm = platform.machine() in ("arm64", "aarch64")
    cc = ["cc", "-std=gnu11", "-O3", "-fopenmp", Path(__file__).with_name("machine.c")]
    if backend == "arm64" or (backend == "auto" and arm):
        if not arm:
            raise ValueError("native Arm64 execution requires an Arm64 host")
        cc.extend(["-DARM_LOOP", "adapters/arch/arm64/run.S"])
    elif backend not in ("auto", "portable"):
        raise ValueError("unknown CPU backend")
    subprocess.run([*cc, *flags, "-o", cpu], cwd=ROOT, check=True)


def compile_spark(work, flags=()):
    if platform.system() != "Linux" or platform.machine() != "aarch64":
        raise ValueError("Spark requires a Linux AArch64 build host")
    subprocess.run(
        ["sh", "adapters/boards/spark/build.sh", work.resolve(), *flags],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        [
            "cc",
            "-O3",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pthread",
            "tools/host/spark/kvm.c",
            "tools/host/spark/launch.c",
            "-o",
            work.resolve() / "spark",
        ],
        cwd=ROOT,
        check=True,
    )


def compile_cuda(work, *, spark=False, predecode=False):
    """Add GPU launchers without changing the portable or guest image."""
    nvcc = shutil.which("nvcc")
    if not nvcc or platform.system() != "Linux":
        raise ValueError("--cuda needs Linux and nvcc on PATH")
    work = work.resolve()
    flags = ["-DXOS_PREDECODE", "-I", work] if predecode else []
    cc = [
        "cc",
        "-O3",
        "-std=gnu11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pthread",
        "-DXOS_GPU",
    ]
    gpu = [
        nvcc,
        "-Xcompiler",
        "-fopenmp",
        "-arch=native",
        "-O3",
        "-std=c++17",
        "-I",
        ROOT / "tools/host/inference",
    ]
    with TemporaryDirectory() as tmp:

        def obj(source, compiler):
            path = Path(tmp) / (Path(source).stem + ".o")
            subprocess.run(
                [*compiler, *flags, "-c", source, "-o", path], cwd=ROOT, check=True
            )
            return path

        kernel = obj("tools/host/inference/gpu.cu", gpu)
        machine = obj("tools/host/inference/machine.c", cc)
        subprocess.run(
            [*gpu, machine, kernel, "-o", work / "gpu"], cwd=ROOT, check=True
        )
        if spark:
            drivers = [
                obj(f"tools/host/spark/{name}.c", cc)
                for name in ("launch", "kvm", "device")
            ]
            subprocess.run(
                [
                    *gpu,
                    *drivers,
                    kernel,
                    "-Xcompiler",
                    "-pthread",
                    "-o",
                    work / "spark-gpu",
                ],
                cwd=ROOT,
                check=True,
            )


def install(
    snapshots,
    work,
    backend="auto",
    *,
    text=True,
    spark=False,
    predecode=True,
    cuda=False,
    text_stop=None,
    batch_size=1,
    compact_prefill=False,
    draft_batch=1,
    proposal_tree=False,
    muse_q4_k=None,
):
    if muse_q4_k is not None:
        from . import q4_k

        if len(snapshots) != 1 or not text:
            raise ValueError("--muse-q4-k requires one Muse text snapshot")
        if not muse_q4_k.is_file():
            raise ValueError("--muse-q4-k requires a regular GGUF file")
    if type(batch_size) is not int or not 1 <= batch_size <= 1024:
        raise ValueError("prefill batch must be in 1..1024")
    if type(draft_batch) is not int or not 1 <= draft_batch <= min(16, batch_size):
        raise ValueError("--draft-batch must be in 1..16 and <= --prefill-batch")
    if proposal_tree and (
        muse_q4_k is None
        or not compact_prefill
        or batch_size not in (16, 32)
        or draft_batch != 16
    ):
        raise ValueError(
            "--proposal-tree requires --muse-q4-k, --compact-prefill, --prefill-batch 16 or 32 and --draft-batch 16"
        )
    if compact_prefill and (
        not (spark and cuda and predecode and text)
        or batch_size < 16
        or len(snapshots) != 1
    ):
        raise ValueError(
            "--compact-prefill requires one text model, --spark --cuda, "
            "--prefill-batch >= 16 and predecoded execution"
        )
    if not snapshots:
        raise ValueError("expected at least one snapshot")
    if text_stop is not None and (len(snapshots) != 1 or not text):
        raise ValueError("--text-stop requires one text model")
    models = []
    for snapshot in snapshots:
        root = snapshot.resolve()
        model = load_model(root)
        if muse_q4_k is not None and model.name != "muse_glimmer":
            raise ValueError("--muse-q4-k requires a Muse text snapshot")
        tok = model.tokenizer(root) if text and model.tokenizer else None
        models.append((root, model, tok))
    if len({m.name for _, m, _ in models}) != len(models):
        raise ValueError("duplicate model type")
    code = checked_kernels()
    # byte capacity also bounds token count: no token consumes an empty span.
    # A truncated byte sequence may expand to three replacement bytes per byte.
    capacity = max(
        m.capacity * (bpe.max_bytes(t) if t is not None else 1) for _, m, t in models
    )
    p = Assembler(code, capacity)
    p.ram(1, 0)
    p.ram(1, 0)
    p.ram(0, 128)
    choices = [(m.name, p.label()) for _, m, _ in models]
    select_model(p, choices)
    sources = []
    for (root, model, tok), (_, entry) in zip(models, choices, strict=True):
        p.mark(entry)
        offsets, rom = model.constants()
        graph = model.graph(offsets, code).build(1, model.capacity)
        if compact_prefill:
            if not getattr(graph, "supports_scalar_digits", False):
                raise ValueError("model does not support --compact-prefill")
            graph.scalar_digits = True
        if muse_q4_k is not None:
            bank = q4_k.prepare(muse_q4_k, graph.tensors)
            rom = q4_k.direct_rom(offsets, rom)
            bindings = bank.bindings
            files = [work / "source-0"]
        else:
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / "ports"
                files = bind(graph, root, path)
                bindings = path.read_bytes()
        ports = [
            p.ram(0, graph.tokens + graph.length + 1),
            p.bank(1, len(rom) // 4, rom),
        ]
        for num, start, length in struct.iter_unpack("<3Q", bindings):
            ports.append(p.bank(2, length // 2, file=num + len(sources), offset=start))
        sources.extend(files)
        boot(
            p,
            graph,
            model.vocab,
            ports,
            rom,
            tok,
            text_stop=text_stop,
            batch_size=batch_size,
            draft_batch=draft_batch,
            proposal_tree=proposal_tree,
        )
    source = generate(p) if predecode else ""
    flags = []
    if source:
        (work / "predecoded.h").write_text(source)
        flags = ["-DXOS_PREDECODE", "-iquote", work.resolve()]
    compile_cpu(work.resolve() / "cpu", backend, flags)
    (work / ".gitignore").write_text("*\n")
    if muse_q4_k is None:
        for i, path in enumerate(sources):
            os.symlink(path, work / f"source-{i}")
    p.save(work / "program.xsi", sources, xsqt=spark)
    if spark:
        compile_spark(work, flags)
    if cuda:
        compile_cuda(work, spark=spark, predecode=bool(source))
    if muse_q4_k is not None:
        bank.write(sources[0])
    return len(p.blocks), len(p.programs), p.registers


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshots", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cpu", choices=["auto", "arm64", "portable"], default="auto")
    parser.add_argument(
        "--muse-q4-k",
        action="append",
        type=Path,
        metavar="PATH",
        help="experimentally import Muse Glimmer 1.5 30B Q4_K GGUF weights "
        "with one text snapshot (about 52 GiB output)",
    )
    parser.add_argument("--ids-only", action="store_true")
    parser.add_argument(
        "--compact-prefill",
        action="store_true",
        help="use 16-position compact streams for a supported Spark CUDA text model",
    )
    parser.add_argument(
        "--prefill-batch",
        type=int,
        default=1,
        help="process up to this many prompt positions per layer (1..1024)",
    )
    parser.add_argument(
        "--proposal-tree",
        action="store_true",
        help="enable the local speculative input port for Muse on Spark (development only)",
    )
    parser.add_argument(
        "--draft-batch",
        type=int,
        default=1,
        help="verify up to 16 generated positions per batch (Muse, generated suffix prediction, "
        "requires --prefill-batch at least as large, 1 disables speculation)",
    )
    parser.add_argument(
        "--text-stop",
        type=int,
        metavar="ID",
        help="end text generation at this predicted token, excluding it from output",
    )
    parser.add_argument(
        "--interpret",
        action="store_true",
        help="use the instruction interpreter for all blocks",
    )
    parser.add_argument(
        "--spark",
        action="store_true",
        help="build a freestanding xangiOS image and Linux Arm64 KVM launcher",
    )
    parser.add_argument(
        "--cuda",
        action="store_true",
        help="build GPU SUBLEQ lanes for Linux hosts with shared CPU/GPU page tables",
    )
    args = parser.parse_args()
    if args.muse_q4_k and len(args.muse_q4_k) != 1:
        parser.error("specify --muse-q4-k only once")
    out = args.out.absolute()
    if out.exists() or out.is_symlink():
        parser.error("choose a new output directory")
    try:
        with TemporaryDirectory(dir=out.parent) as d:
            staging = Path(d) / "image"
            staging.mkdir(mode=0o700)
            info = install(
                args.snapshots,
                staging,
                args.cpu,
                text=not args.ids_only,
                muse_q4_k=args.muse_q4_k[0] if args.muse_q4_k else None,
                spark=args.spark,
                cuda=args.cuda,
                text_stop=args.text_stop,
                batch_size=args.prefill_batch,
                draft_batch=args.draft_batch,
                proposal_tree=args.proposal_tree,
                compact_prefill=args.compact_prefill,
                predecode=not args.interpret,
            )
            staging.rename(out)
    except (OSError, ValueError, KeyError, ImportError) as exc:
        if args.muse_q4_k is None:
            raise
        parser.error(str(exc))
    print("blocks, programs, registers:", *info)


if __name__ == "__main__":
    main()
