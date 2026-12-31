"""Optional local proposal input for the development Spark launcher."""

import argparse
import os
import socket
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path


def receive(sock, size):
    data = bytearray(size)
    dest = memoryview(data)
    while dest:
        n = sock.recv_into(dest)
        if not n:
            if len(dest) == size:
                return None
            raise EOFError("short proposal message")
        dest = dest[n:]
    return data


def serve(sock, model):
    import torch

    from .dflash import suggest

    hidden = torch.empty((1024, 5, 6656), device=model.w.device)
    previous = 0
    while (packet := receive(sock, 12)) is not None:
        sent, first, anchor = struct.unpack("<iii", packet)
        if not 0 <= sent < first <= len(hidden) or (sent and sent != previous):
            raise ValueError("invalid proposal prefix")
        if sent == 0:
            model.reset()
        count = first - sent
        data = receive(sock, count * 6656 * 5 * 4)
        if data is None:
            raise EOFError("missing proposal inputs")
        rows = torch.frombuffer(data, dtype=torch.int32).view(5, count, 6656)
        hidden[sent:first] = rows.transpose(0, 1).to(hidden.device).float() / 8192
        guesses = suggest(model, hidden[:first], anchor)
        sock.sendall(struct.pack("<32i", 15, *guesses))
        previous = first


@contextmanager
def proposer(target, draft):
    import torch

    from .dflash import Model, suggest

    model = Model(target, draft)
    # Charge conversion and initialization to startup, before XSR1.
    suggest(model, torch.zeros((1, 5, 6656), device=model.w.device), 1)
    model.reset()
    local, child = socket.socketpair()

    def worker():
        with local:
            serve(local, model)

    with ThreadPoolExecutor(max_workers=1) as pool, child:
        task = pool.submit(worker)
        try:
            yield child.fileno()
        finally:
            child.close()
            task.result()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("draft", type=Path)
    parser.add_argument("limit", type=int)
    args = parser.parse_args()
    header = args.image / "predecoded.h"
    if not header.exists() or "#define XOS_PROPOSALS " not in header.read_text():
        parser.error("requires an image built with --proposal-tree")
    with proposer(args.target, args.draft) as fd:
        subprocess.run(
            [
                args.image.resolve() / "spark-gpu",
                args.image,
                "text",
                str(args.limit),
                "auto",
                "muse_glimmer",
            ],
            env=dict(os.environ, XOS_PROPOSAL_FD=str(fd)),
            pass_fds=(fd,),
            check=True,
        )


if __name__ == "__main__":
    main()
