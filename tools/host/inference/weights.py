"""Map local BF16 safetensors by header. Never deserialize executable objects."""

import json
import math
import struct


def bind(graph, snapshot, path):
    index_file = snapshot / "model.safetensors.index.json"
    if index_file.exists():
        index = json.loads(index_file.read_bytes())["weight_map"]
        names = sorted({index[name] for name, _ in graph.tensors})
        if any(
            not isinstance(n, str) or "/" in n or not n.endswith(".safetensors")
            for n in names
        ):
            raise ValueError("expected safetensors filenames in snapshot")
    else:
        names = ["model.safetensors"]
        index = {name: names[0] for name, _ in graph.tensors}
    files = [snapshot / n for n in names]
    headers = {}
    for i, file in enumerate(files):
        with file.open("rb") as f:
            size = struct.unpack("<Q", f.read(8))[0]
            if not 0 < size <= 16 * 1024**2:
                raise ValueError(file.name)
            headers[file.name] = (
                i,
                8 + size,
                json.loads(f.read(size)),
                file.stat().st_size,
            )
    data = bytearray()
    for key, shape in graph.tensors:
        i, start, header, total = headers[index[key]]
        item = header[key]
        a, b = item["data_offsets"]
        if (
            item["dtype"] != "BF16"
            or item["shape"] != list(shape)
            or type(a) is not int
            or type(b) is not int
            or a < 0
            or b - a != 2 * math.prod(shape)
            or (start + a) % 2
            or start + b > total
        ):
            raise ValueError(f"invalid BF16 tensor {key}")
        data.extend(struct.pack("<3Q", i, start + a, b - a))
    path.write_bytes(data)
    return files
