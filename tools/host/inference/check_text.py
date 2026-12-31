"""Compare an installed text image with the snapshot's tokenizer offline.

The tokenizer library is only the oracle for this test. Each request uses the
same executable and image, with an empty search path.
"""

import argparse
import json
import random
import subprocess
from pathlib import Path


def check(snapshot, image, prompt=None):
    from tokenizers import Tokenizer

    path = snapshot / "tokenizer.json"
    ref = Tokenizer.from_file(str(path))
    data = json.loads(path.read_bytes())
    cpu = image / "cpu"

    def request(mode, raw, *, reject=False):
        proc = subprocess.run(
            [cpu, image, mode, "1", "auto", "muse_glimmer"],
            input=raw,
            capture_output=True,
            check=False,
            env={"PATH": "", "OMP_NUM_THREADS": "1"},
        )
        if reject:
            if proc.returncode != 3 or proc.stdout:
                raise AssertionError("malformed UTF-8 must fail without output")
        else:
            proc.check_returncode()
        return proc.stdout

    def decode(ids):
        payload = ",".join(map(str, ids)).encode()
        if (
            request("decode", payload)
            != ref.decode(ids, skip_special_tokens=False).encode()
        ):
            raise AssertionError(f"decode mismatch for {len(ids)} IDs")

    rng = random.Random(42)
    samples = [
        "",
        "東京",
        "hello\n\rWorld!!  1234589-ABC'll THAT's ＡＢＣテスト🐈",
        "".join(entry["content"] for entry in data["added_tokens"]),
        "ab" * 32000,
        "".join(rng.choices("abcDEFG'ſ's \n\r\t. /123医𠮷🍊こ123ÜÃêब私あ☀️", k=30000)),
    ]
    if prompt:
        samples.append(prompt.read_bytes().decode())
    for text in samples:
        raw = text.encode()
        ids = ref.encode(text, add_special_tokens=False).ids
        if request("encode", raw) != (",".join(map(str, ids)) + "\n").encode():
            raise AssertionError(f"encode mismatch for {len(raw)} bytes")
        if ids:
            decode(ids)
        print(len(raw), "bytes", len(ids), "IDs matched")
    vocab = ref.get_vocab_size()
    decode(list(range(vocab)))
    decode(rng.choices(range(vocab), k=40000))
    print("decoded all", vocab, "IDs in order and 40000 random IDs")
    for raw in (
        b"\xff",
        b"\xc0\x80",
        b"\xe0\x90\x90",
        b"\xed\xa0\x80",
        b"\xf4\x90\x80\x80",
        b"\xe3\x81",
    ):
        request("encode", raw, reject=True)
    print("malformed UTF-8 rejected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("image", type=Path)
    parser.add_argument("--prompt", type=Path)
    args = parser.parse_args()
    check(args.snapshot, args.image, args.prompt)
