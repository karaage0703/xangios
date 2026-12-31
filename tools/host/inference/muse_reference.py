"""Independent CPU FP32 check. Accepts a comma-separated list of IDs per argument."""

import argparse
import json
import sys
from pathlib import Path

import torch as t
from safetensors import safe_open
from tokenizers import Tokenizer

from tools.inference.models import load_model

from .run import add_context, resolve_context


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("prompts", nargs="+")
    add_context(parser)
    args = parser.parse_args()
    root = args.snapshot
    config = json.loads((root / "config.json").read_text())["text_config"]
    index = json.loads((root / "model.safetensors.index.json").read_text())[
        "weight_map"
    ]
    tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
    limit = resolve_context(load_model(root, "muse_glimmer"), args.context_length)
    prompts = [
        list(map(int, (sys.stdin.read() if p == "-" else p).split(",")))
        for p in args.prompts
    ]
    if any(
        not 1 <= len(p) <= limit or any(i < 0 or i >= config["vocab_size"] for i in p)
        for p in prompts
    ):
        parser.error(f"expected 1 to {limit} vocabulary IDs")
    # Right padding has no effect on the first position under the causal mask.
    length = max(map(len, prompts))
    ids = [i for p in prompts for i in (p + [0] * length)[:length]]
    t.set_num_threads(4)
    t.set_float32_matmul_precision("highest")
    base = "model.language_model."
    eps = config["rms_norm_eps"]
    post = config["post_norm_eps"]
    kv, heads, dim = (
        config[k] for k in ("num_key_value_heads", "num_attention_heads", "head_dim")
    )

    def read(name, x=None):
        key = prefix + name + ".weight"
        with safe_open(str(root / index[key]), framework="pt", device="cpu") as f:
            w = f.get_slice(key)
            if name == "embed_tokens":
                return t.cat([w[i : i + 1].float() for i in ids])
            if x is None:
                return w[:].float()
            return t.cat(
                [
                    x @ w[i : i + 4096].float().T
                    for i in range(0, w.get_shape()[0], 4096)
                ],
                dim=-1,
            )

    def norm(x, epsilon, name=None, centered=True):
        y = x * (x.square().mean(-1, keepdim=True) + epsilon).rsqrt()
        if name:
            gain = read(name)
            y = y * (1 + gain if centered else gain)
        return y

    theta = config["rope_parameters"]["rope_theta"]
    freq = 1.0 / (theta ** (t.arange(0, dim, 2, dtype=t.float32) / dim))
    angles = t.arange(length)[:, None].float() * freq.repeat(2)
    cos, sin = angles.cos(), angles.sin()

    def rotate(x):
        a, b = x.chunk(2, -1)
        return x * cos + t.cat((-b, a), -1) * sin

    def attention(x, rope, local):
        def project(name, n):
            y = read("self_attn." + name + "_proj", x)
            return y.view(len(prompts), length, n, dim).transpose(1, 2)

        q = norm(project("q", heads), eps) * config["qk_scale_factor"]
        k = norm(project("k", kv), eps)
        v = project("v", kv)
        if rope:
            q, k = rotate(q), rotate(k)
        # Bound peak logits memory by tiling query positions.
        parts = []
        for start in range(0, length, 64):
            end = min(start + 64, length)
            first = max(0, start + 1 - config["sliding_window"]) if local else 0
            i = t.arange(start, end)[:, None]
            j = t.arange(first, end)[None, :]
            mask = j > i
            if local:
                mask |= j <= i - config["sliding_window"]
            keys, values = [
                z[:, :, first:end].repeat_interleave(heads // kv, dim=1) for z in (k, v)
            ]
            scores = (q[:, :, start:end] @ keys.transpose(-1, -2)) * dim**-0.5
            parts.append(scores.masked_fill(mask, -t.inf).softmax(-1) @ values)
        return t.cat(parts, dim=2).transpose(1, 2).reshape(len(ids), -1)

    prefix = base
    h = norm(read("embed_tokens"), eps)
    for layer in range(config["num_hidden_layers"]):
        prefix = f"{base}layers.{layer}."
        x = norm(h, eps, "input_layernorm")
        a = attention(
            x,
            config["layer_rope_theta"][layer],
            config["layer_types"][layer] == "sliding_attention",
        )
        a = a * read("self_attn.gate_proj", x).sigmoid()
        h = h + norm(read("self_attn.o_proj", a), post, "post_attention_layernorm")
        x = norm(h, eps, "pre_feedforward_layernorm")
        y = t.nn.functional.silu(read("mlp.gate_proj", x)) * read("mlp.up_proj", x)
        h = h + norm(read("mlp.down_proj", y), post, "post_feedforward_layernorm")
    prefix = base
    h = norm(
        h[[length * i + len(p) - 1 for i, p in enumerate(prompts)]], eps, "norm", False
    )
    prefix = ""
    raw = read("lm_head", h)
    cap = config["final_logit_softcapping"]
    logits = (raw * config["output_multiplier"] / cap).tanh() * cap
    for i, prompt in enumerate(prompts):
        pos = i
        best = int(logits[pos].argmax())
        print(
            json.dumps(
                {
                    "prompt": prompt,
                    "best": best,
                    "text": tokenizer.decode([best]),
                    "score": raw[pos, best].item(),
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
