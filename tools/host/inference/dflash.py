"""Muse DFlash2 proposer. One append-only sequence per Model. Call reset() before replacing any confirmed prefix, even at equal length."""

import heapq
import math
import struct

import torch
from torch.nn import functional as F

from .q4_k import Header


def index(path, wanted=None):
    """Read the GGUF directory only. Shapes are returned in torch order."""
    size = path.stat().st_size
    with path.open("rb") as f:
        header = Header(f)

        def read(fmt):
            decoder = struct.Struct("<" + fmt)
            return decoder.unpack(header.read(decoder.size))

        magic, version, count, keys = read("4sIQQ")
        if magic != b"GGUF" or version != 3:
            raise ValueError(path)
        if max(count, keys) > 65536:
            raise ValueError("GGUF directory too large")
        meta = {}
        for _ in range(keys):
            name = header.string(256)
            if not name or name in meta:
                raise ValueError("duplicate or empty GGUF key")
            meta[name] = header.value(header.number("I"))
        rows = {}
        seen = set()
        for _ in range(count):
            name = header.string(256)
            if not name or name in seen:
                raise ValueError("duplicate or empty GGUF tensor name")
            seen.add(name)
            rank = read("I")[0]
            if not 1 <= rank <= 4:
                raise ValueError("invalid GGUF rank")
            shape = read(str(rank) + "Q")[::-1]
            kind, offset = read("IQ")
            if wanted is None or name in wanted:
                if (
                    kind not in (0, 12, 30)
                    or min(shape) < 1
                    or math.prod(shape) > 2**32
                ):
                    raise ValueError("invalid proposal tensor")
                rows[name] = (shape, kind, offset)
        a = meta.get("general.alignment", 32)
        if type(a) is not int or not 1 <= a <= 4096 or a & (a - 1):
            raise ValueError("invalid GGUF alignment")
        start = ((f.tell() + a - 1) // a) * a
        for shape, kind, offset in rows.values():
            if kind == 12 and shape[-1] % 256:
                raise ValueError("incomplete Q4_K block")
            n = math.prod(shape)
            if start + offset + {0: n * 4, 12: n // 256 * 144, 30: n * 2}[kind] > size:
                raise ValueError("truncated GGUF")
        return meta, {n: (path, s, k, start + o) for n, (s, k, o) in rows.items()}


def q4k(raw):
    """Each 144-byte superblock stores eight affine 32-element groups."""
    b = raw.reshape(-1, 144)
    factors = b[:, :4].view(torch.float16).float()
    codes = b[:, 4:16].reshape(-1, 3, 4)
    low = codes[:, :2] & 63
    high = torch.stack((codes[:, 2] & 15, codes[:, 2] >> 4), 1)
    params = torch.cat((low, high | ((codes[:, :2] >> 6) << 4)), 2)
    scale, minimum = (params.float() * factors[:, :, None]).unbind(1)
    pairs = b[:, 16:].reshape(-1, 4, 32)
    vals = torch.stack((pairs & 15, pairs >> 4), 2).reshape(-1, 8, 32)
    return (vals.float() * scale[..., None] - minimum[..., None]).flatten()


class Weights:
    def __init__(self, device, dtype, target, draft):
        self.dtype = dtype
        self.used = 0
        self.device = torch.device(device)
        self.meta, self.rows = index(draft)
        _, shared = index(target, {"token_embd.weight", "output.weight"})
        if len(shared) != 2:
            raise ValueError("missing shared target tensors")
        self.rows.update(shared)
        self.cache = {}

    def read(self, name, first=0, end=None):
        path, shape, kind, offset = self.rows[name]
        end = shape[0] if end is None else end
        if not 0 <= first < end <= shape[0]:
            raise IndexError((name, first, end))
        width = 1
        for size in shape[1:]:
            width *= size
        stride = {0: width * 4, 30: width * 2, 12: width // 256 * 144}[kind]
        buf = bytearray(stride * (end - first))
        with path.open("rb") as f:
            f.seek(offset + stride * first)
            if f.readinto(buf) != len(buf):
                raise EOFError(name)
        dtype = {0: torch.float32, 30: torch.bfloat16, 12: torch.uint8}[kind]
        x = torch.frombuffer(buf, dtype=dtype).to(self.device)
        return (q4k(x) if kind == 12 else x.float()).reshape(end - first, *shape[1:])

    def reserve(self, size):
        # Persistent tensors only. Leave space for unpacking and activations.
        if self.device.type == "cuda" and self.used + size > 10_000_000_000:
            raise MemoryError(f"budget exceeded {self.used}+{size}")
        self.used += size

    def __call__(self, *names):
        if names not in self.cache:
            shapes = [self.rows[n][1] for n in names]
            shape = (sum(s[0] for s in shapes), *shapes[0][1:])
            dtype = self.dtype
            self.reserve(torch.Size(shape).numel() * dtype.itemsize)
            out = torch.empty(shape, device=self.device, dtype=dtype)
            offset = 0
            for name, (rows, *_) in zip(names, shapes):
                for i in range(0, rows, 256):
                    end = min(rows, i + 256)
                    out[offset + i : offset + end].copy_(self.read(name, i, end))
                offset += rows
            self.cache[names] = out
        return self.cache[names]

    def linear(self, x, *names):
        rows = sum(self.rows[n][1][0] for n in names)
        if self.device.type != "cuda" or rows < 4096 or x.shape[1] < 4096:
            return F.linear(x, self(*names))
        key = ("e4m3", *names)
        dtype = torch.float8_e4m3fn
        if key not in self.cache:
            mat = self(*names)
            scale = (mat.abs().amax().float() / 400.0).clamp(min=1.0e-9)
            compressed = torch.empty_like(mat, dtype=dtype)
            for a, b in zip(compressed.split(2048), mat.split(2048)):
                a.copy_((b.float() / scale).to(dtype))
            self.cache[key] = (compressed, scale)
            del self.cache[names]
            self.used -= mat.numel()
        packed, scale = self.cache[key]
        count = len(x)
        if not count:
            return x.new_empty((0, rows))
        if count % 16:
            x = F.pad(x, (0, 0, 0, 16 - count % 16))
        q = (x.abs().amax().float() / 400.0).clamp(min=1.0e-9)
        res = torch._scaled_mm(
            (x.float() / q).to(dtype),
            packed.t(),
            scale_a=q,
            scale_b=scale,
            out_dtype=self.dtype,
        )
        return res[:count]

    def seed(self, anchor, mask):
        # Keep the large shared embedding packed. Decode only the two seed rows.
        name = "token_embd.weight"
        path, (rows, width), kind, offset = self.rows[name]
        if kind != 12:
            table = self(name)
            return table[anchor : anchor + 1], table[mask : mask + 1]
        if not hasattr(self, "packed"):
            stride = width // 256 * 144
            self.reserve(rows * stride)
            table = torch.empty((rows, stride), device=self.device, dtype=torch.uint8)
            with path.open("rb") as f:
                f.seek(offset)
                for chunk in table.split(2048):
                    buf = bytearray(chunk.numel())
                    if f.readinto(buf) != len(buf):
                        raise EOFError(name)
                    chunk.copy_(torch.frombuffer(buf, dtype=torch.uint8).view_as(chunk))
            self.packed = table
            self.mask_row = q4k(table[mask]).view(1, width).to(self.dtype)
        return q4k(self.packed[anchor]).view(1, width).to(self.dtype), self.mask_row


def rms(x, weight, eps):
    return F.rms_norm(x, (x.size(-1),), weight, eps)


def convolve(x, weights):
    out = x * weights[:, 0]
    for lag in range(1, min(len(x), weights.size(1))):
        out[lag:].addcmul_(x[:-lag], weights[lag:, lag])
    return out


def rotate(x, cos, sin, split):
    c, s = cos[-len(x) :], sin[-len(x) :]
    a, b = x.chunk(2, -1) if split else (x[..., ::2], x[..., 1::2])
    u, v = a * c - b * s, a * s + b * c
    y = torch.cat((u, v), -1) if split else torch.stack((u, v), -1).flatten(-2)
    return y.to(x.dtype)


def attend(q, k, v, outside):
    # Fold GQA groups into the query axis, avoiding repeated history tensors.
    n, heads, d = q.shape
    groups = k.size(1)
    query = q.transpose(0, 1).reshape(groups, -1, d)
    scores = torch.bmm(query, k.permute(1, 2, 0)).view(heads, n, -1)
    scores.mul_(d**-0.5).masked_fill_(outside, -torch.inf)
    p = scores.softmax(-1).view(groups, -1, len(k))
    return torch.bmm(p, v.transpose(0, 1)).view(heads, n, d).transpose(0, 1).flatten(1)


class Model:
    def __init__(self, target, draft, device="cuda", *, dtype=None):
        dtype = dtype or (
            torch.bfloat16 if torch.device(device).type == "cuda" else torch.float32
        )
        self.w = Weights(device, dtype, target, draft)
        m = self.w.meta
        self.mask = m["tokenizer.ggml.mask_token_id"]
        self.width = m["dflash.embedding_length"]
        self.depth = m["dflash.block_count"]
        self.head_dim = m["dflash.attention.key_length"]
        self.window = m["dflash.attention.sliding_window"]
        self.theta = m["dflash.rope.freq_base"]
        self.eps = m["dflash.attention.layer_norm_rms_epsilon"]
        self.top_k = m["dflash.selector_top_k"]
        self.vocab = self.w.rows["output.weight"][1][0]
        if (
            self.width != 6656
            or not 0 < self.depth <= 64
            or not 1 <= self.top_k <= 256
            or not 0 < self.window
            or self.head_dim != 128
            or not 0 <= self.mask < self.vocab
        ):
            raise ValueError("unexpected DFlash configuration")
        self.split_rope = True
        self.logit_scale = m.get("dflash.logit_scale", 1.0)
        self.softcap = m.get("dflash.final_logit_softcapping", 0.0)
        self.freq = self.theta ** (
            -torch.arange(0, self.head_dim, 2, device=device).float() / self.head_dim
        )
        self.kv = {}
        self.reset()

    def reset(self):
        """Invalidate all confirmed positions. Keep storage and immutable weights."""
        self.length = self.start = 0
        self.offsets = {}
        self.cached_split = self.split_rope
        self.valid = None

    def block(self, x, context, cos, sin, outside, layer, keep, offset):
        def weight(*keys):
            return self.w(*(f"blk.{layer}.{key}" for key in keys))

        def project(data, *keys):
            return self.w.linear(data, *(f"blk.{layer}.{k}.weight" for k in keys))

        def heads(key, data):
            h = data.view(len(data), -1, self.head_dim)
            h = rms(h, weight("attn_" + key + "_norm.weight"), self.eps)
            return rotate(h, cos, sin, self.split_rope)

        for part in ("attn", "ffn"):
            z = rms(x, weight(part + "_norm.weight"), self.eps)
            base = weight(part + "_conv_base")
            dyn = project(z, part + "_conv_proj").view(len(z), 2, base.size(1), -1)
            coeff = dyn.repeat_interleave(self.width // dyn.size(-1), -1)
            before, after = (coeff + base).unbind(1)
            z = convolve(z, before)
            if part == "attn":
                q = heads("q", project(z, "attn_q"))
                data = torch.cat((context, z)) if len(context) else z
                key, value = project(data, "attn_k", "attn_v").chunk(2, -1)
                key = heads("k", key)
                # Only [offset:offset+keep] survives. Draft slots are overwritten.
                buf = self.kv.get(layer)
                needed = keep + len(data)
                if buf is None or needed > buf.size(1):
                    # Grow on demand even if GGUF specifies a very large window.
                    limit = self.window + 15 + min(self.window, 256)
                    capacity = min(limit, max(256, 1 << (needed - 1).bit_length()))
                    shape = (2, capacity, *key.shape[1:])
                    old = 0 if buf is None else buf.numel()
                    self.w.reserve(
                        (torch.Size(shape).numel() - old) * key.element_size()
                    )
                    grown = key.new_empty(shape)
                    if keep:
                        grown[:, :keep].copy_(buf[:, offset : offset + keep])
                    self.kv[layer] = buf = grown
                    offset = 0
                elif offset + needed > buf.size(1):
                    buf[:, :keep].copy_(buf[:, offset : offset + keep].clone())
                    offset = 0
                active = buf[:, offset : offset + keep + len(data)]
                active[0, keep:].copy_(key)
                active[1, keep:].copy_(value.view_as(key))
                y = project(attend(q, active[0], active[1], outside), "attn_output")
            else:
                gate, up = project(z, "ffn_gate", "ffn_up").chunk(2, -1)
                y = project(F.silu(gate) * up, "ffn_down")
            x = x + convolve(y, after)
        return x, offset

    def _forward(self, hidden, anchor):
        w = self.w
        length = len(hidden)
        start = max(0, length - self.window + 1)
        keep = max(0, self.length - start)
        history = hidden[start + keep :].flatten(1).to(w.device, dtype=w.dtype)
        context = rms(
            w.linear(history, "fc.weight"), w("enc.output_norm.weight"), self.eps
        )
        seed, mask = w.seed(anchor, self.mask)
        x = torch.cat((seed, mask.expand(15, -1)))
        pos = torch.arange(start + keep, length + 16, device=w.device)
        phase = pos[:, None, None] * self.freq
        cos, sin = phase.cos(), phase.sin()
        outside = (
            pos[-16:, None] - torch.arange(start, length + 16, device=w.device)
            >= self.window
        )
        for i in range(self.depth):
            offset = self.offsets[i] + start - self.start if keep else 0
            x, self.offsets[i] = self.block(
                x, context, cos, sin, outside, i, keep, offset
            )
        self.start, self.length = start, length

        features = rms(x[1:], w("output_norm.weight"), self.eps)
        logits = w.linear(features, "output.weight").float().mul_(self.logit_scale)
        if self.softcap:
            logits.div_(self.softcap).tanh_().mul_(self.softcap)
        gate = F.linear(features, w("selector_hidden.weight")).float()
        valid = (
            torch.isfinite(history).all()
            & torch.isfinite(logits).all()
            & torch.isfinite(gate).all()
        )
        unary, ids = logits.topk(self.top_k, dim=-1)
        return ids, unary, gate, valid

    @torch.inference_mode()
    def candidates(self, hidden, anchor):
        """Return device ids, unary scores [15,K], gate [15,D], scalar valid.
        Check valid before consuming.
        """
        if (
            hidden.dtype != torch.float32
            or hidden.ndim != 3
            or hidden.shape[1:] != (5, self.width)
        ):
            raise ValueError(f"expected float32 [L,5,{self.width}]")
        if type(anchor) is not int or not 0 <= anchor < self.vocab:
            raise ValueError("invalid anchor")
        if len(hidden) < self.length or self.cached_split != self.split_rope:
            self.reset()
        try:
            result = self._forward(hidden, anchor)
            # Do not let a failed asynchronous check silently poison later calls.
            self.valid = result[-1] if self.valid is None else self.valid & result[-1]
            return (*result[:3], self.valid)
        except Exception:
            self.reset()
            raise


@torch.inference_mode()
def suggest(model, h, anchor):
    ids, unary, gate, valid = model.candidates(h, anchor)
    prev = torch.cat([ids.new_full((1, ids.size(1)), anchor), ids[:-1]])
    a = model.w("selector_predecessor.weight")[prev].float() * gate[:, None, :]
    b = model.w("selector_successor.weight")[ids].float()
    # This coefficient only ranks the speculative frontier. The guest
    # always uses its original full-vocabulary greedy selection.
    scores = unary[:, None, :] + 0.5 * (a @ b.transpose(1, 2))
    costs, ix = (-scores.log_softmax(-1)).topk(
        min(12, ids.size(1)), dim=-1, largest=False
    )
    tokens = ids[:, None, :].expand(-1, ids.size(1), -1).gather(2, ix)
    r = torch.stack([costs, ix, tokens], -1).cpu().numpy()

    if not valid.item():
        raise ValueError("nonfinite proposal")
    todo = [(0.0, 0, 0, 0, 0)]
    parents = []
    seq = []
    while len(seq) < 16:
        cost, parent, token, d, k = heapq.heappop(todo)
        row = len(seq)
        seq.append(token)
        parents.append(parent)
        if d < 15:
            for c, col, v in r[d, k]:
                heapq.heappush(todo, (cost + float(c), row, int(v), d + 1, int(col)))
    return seq[1:] + parents
