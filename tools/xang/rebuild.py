"""Regenerate controller images in an empty directory for byte comparison."""

import argparse
from pathlib import Path

from tools.xang import (
    IMAGES,
    assets,
    emitter,
    kana,
    peer,
    pipeline,
    raster,
    reader,
    romaji,
)
from tools.xang.proof import check


def controllers():
    return {
        emitter.PATH: emitter.build,
        IMAGES / "raster.bin": raster.build,
        kana.PATH: kana.build,
        romaji.IMAGE_PATH: romaji.build,
        **{
            IMAGES / name: build
            for module in (assets, pipeline, reader, peer)
            for name, build in module.BUILDERS.items()
        },
    }


def rebuild(out):
    out.mkdir()
    spec = emitter.build()
    seed = spec.binary()
    check(spec, seed)
    for path, build in controllers().items():
        xang = build()
        image = emitter.execute_assembler(xang, seed)
        if image != xang.binary():
            raise ValueError("reference assembler mismatch", path.name)
        check(xang, image)
        (out / path.name).write_bytes(image)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    rebuild(parser.parse_args().out)
