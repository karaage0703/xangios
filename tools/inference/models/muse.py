"""Muse Glimmer 1.5 30B text adapter. All model-specific dimensions live here."""

import hashlib
import json
import math

from ..cache import CacheLayout
from ..core import DIST, POS, Graph, read, write
from ..fixed import fixed_tables
from ..kernels import kernels
from ..model import Model

H, FF, HEADS, V, VOCAB = 6656, 19968, 4096, 256, 202048
# Static scratch offsets. No model values or prompt bits in the schedule.
HID, X, Y, U, G, W, S, FACTOR = (10000 + 20000 * i for i in range(8))
HIGH, LOW, LOGITS, TABLE = 200000, 410000, 620000, 840000
KEY, V0, K_EXP, MIX, SCORE, LSE, P, Q, RQ, TMP = (
    TABLE + 256 * FF + i * 8192 for i in range(10)
)
WORDS = TMP + 8192
# Tokens follow the fixed scratch area, then the two KV banks.
WINDOW = 2048

CACHE = CacheLayout((True, True, True, False) * 13, WINDOW, 2 * V)
LOCAL_STRIDE, FULL_STRIDE = CACHE.local_stride, CACHE.full_stride


def ram_words(length):
    return WORDS + length + 1 + CACHE.words(length)


def norm_table(precision, eps, segments):
    return (
        round(32768 / math.sqrt((q << (i * 4)) / (H * 2**precision) + eps))
        for i in segments
        for q in range(4096)
    )


def constants():
    offsets, data = fixed_tables((15, 13))

    def add(key, values):
        offsets[key] = len(data)
        data.extend(values)

    add(
        "sigmoid",
        (round(65536 / (1 + math.exp(-i / 2048))) for i in range(-32768, 32769)),
    )
    for kind, precision, eps in (
        ("embedding", 16, 1e-5),
        ("pre", 6, 1e-5),
        ("post", 15, 1e-8),
    ):
        add(kind, norm_table(precision, eps, range(6)))
    add(
        "head",
        (
            round(32768 / math.sqrt((q << (i * 4)) / (128 * 32768) + 1e-5))
            for i in range(6)
            for q in range(4096)
        ),
    )
    # A single head's coefficients are broadcast to all 32 heads.
    theta = [500000 ** (-(i % 64) / 64) for i in range(128)]
    add("cos", (round(math.cos(x * d) * 65536) for d in range(WINDOW) for x in theta))
    add(
        "sin",
        (
            round(math.sin(x * d) * 65536 * (-1 if i < 64 else 1))
            for d in range(WINDOW)
            for i, x in enumerate(theta)
        ),
    )
    add(
        "softplus",
        (
            round(math.log1p(math.exp(-abs(i) / 2048)) * 2**18)
            for i in range(-32768, 32769)
        ),
    )
    return offsets, data.tobytes()


class MuseGraph(Graph):
    # All projection tables are private outputs of Graph.linear. Nothing
    # edits a digit between its creation and the final fold that reads it.
    supports_scalar_digits = True
    supports_draft = True
    group_residuals = True
    cache = CACHE
    hidden, vocab, scratch = H, VOCAB, WORDS
    high, low, table = HIGH, LOW, TABLE
    mix_buffer, context_out, heads_width = MIX, U, HEADS

    def position(self):
        self.embed(POS)
        # At each boundary only HID crosses layers. Keys and values are
        # private to their own layer. Input positions stay in causal order.
        self.front_regions = {}
        self.out_regions = {}
        self.vector_regions = {}
        self.reductions = {}
        self.prefill_state = (HID, H)
        self.prefill_ends = [len(self.stages)]
        for layer in range(len(self.cache.local)):
            self.layer(layer)
            self.prefill_ends.append(len(self.stages))

    @staticmethod
    def post_extension():
        # Additional segments for the XSI wide reduction, starting at 2**32.
        return norm_table(15, 1e-8, range(6, 11))

    def norm(self, src, dst, kind, name=None, centered=True):
        sq, shift = {"embedding": (16, 18), "pre": (20, 15), "post": (21, 20)}[kind]
        self.stage(f"squares{sq}", 1, H, [read(0, src, 0, 1)], [write(9, FACTOR)])
        init = {3 + i: -(4096 << (4 * i)) for i in range(5)}
        init.update({11 + i: 4096 * i for i in range(6)})
        self.unary("index", FACTOR, FACTOR, 1, 9, init)
        self.stage(
            "move",
            1,
            1,
            [read(1, FACTOR), read(0, self.rom[kind], 0, port=1, index=1, count=24576)],
            [write(0, FACTOR)],
        )
        self.mul(src, FACTOR, dst, H, shift, True)
        if name:
            self.gain(self.tensor(name, H), centered, S)
            self.mul(dst, S, dst, H, 16)

    def gated(self, n, src=G):
        self.unary("logistic", src, S, n, 2, {3: 32768, 4: 65536})
        self.stage(
            "move",
            n,
            1,
            [read(1, S), read(0, self.rom["sigmoid"], 0, port=1, index=1, count=65537)],
            [write(0, S)],
        )

    def residual(self, state):
        self.stage("sum", H, 1, [read(0, X), read(1, state)], [write(1, state)])

    def heads(self, src, dest, bank=None):
        for g in range(2):
            offset = src + 128 * g
            if bank is not None:
                inputs = [read(17, bank.past, 0), bank.load(0, offset, 1)]
            else:
                inputs = [read(0, offset, 0, 1)]
            self.stage(
                "move", 16, 128, inputs, [write(0, dest + 2048 * g, 128, 1)], every=True
            )

    def qk(self, name, out, n):
        self.linear_from_digits(name, out, n * 128, H)
        self.stage("squares21", n, 128, [read(0, out, 128, 1)], [write(9, FACTOR)])
        init = {3 + i: -(4096 << (4 * i)) for i in range(5)}
        init.update({11 + i: 4096 * i for i in range(6)})
        self.unary("index", FACTOR, FACTOR, n, 9, init)
        self.stage(
            "move",
            n,
            1,
            [
                read(1, FACTOR),
                read(0, self.rom["head"], 0, port=1, index=1, count=24576),
            ],
            [write(0, FACTOR)],
        )
        self.stage(
            "mul20",
            n,
            128,
            [read(0, out, 128, 1), read(1, FACTOR, 1, 0)],
            [write(9, out, 128, 1)],
            every=True,
        )

    def rotate(self):
        def coeff(name, half=0):
            return read(
                1,
                self.rom[name] + half,
                0,
                1,
                port=1,
                index=17,
                count=min(WINDOW, self.length),
                scale=128,
            )

        self.stage(
            "mul16",
            32,
            128,
            [read(17, DIST, 0), read(0, Q, 128, 1), coeff("cos")],
            [write(9, RQ, 128, 1)],
            every=True,
        )
        for half in (0, 64):
            self.stage(
                "mul16",
                32,
                64,
                [read(17, DIST, 0), read(0, Q + 64 - half, 128, 1), coeff("sin", half)],
                [write(9, TMP + half, 128, 1)],
                every=True,
            )
        self.stage("sum", HEADS, 1, [read(0, TMP), read(1, RQ)], [write(1, RQ)])

    def context(self, attn, layer):
        # Cache the original two heads, before duplicating them for GQA.
        key_index = len(self.stages)
        self.qk(attn + "k_proj", KEY, 2)
        bank = self.bank(layer)
        for src, dst in [(KEY, 0), (Y, V)]:
            self.stage(
                "move",
                V,
                1,
                [read(0, src)],
                [bank.store(0, dst)],
            )
        self.choose(POS, 0, ("end", layer))
        query_index = len(self.stages)
        self.qk(attn + "q_proj", Q, 32)
        self.reductions[len(self.stages)] = (
            layer,
            bank,
            Q,
            U,
            round(3.87 / math.sqrt(128) * 2**18),
        )
        self.scan(layer, bank)
        self.label(("end", layer))
        return key_index, query_index

    def pair_score(self, layer, bank):
        self.heads(0, K_EXP, bank)
        self.heads(V, V0, bank)
        # R(pos)q . R(j)k == R(pos-j)q . k. Every fourth layer skips RoPE.
        if self.cache.local[layer]:
            self.rotate()
            query = RQ
        else:
            query = Q
        self.mul(query, K_EXP, P, HEADS, 10)
        self.stage("sum", 32, 128, [read(0, P, 128, 1)], [write(1, TMP)])
        self.stage(
            "mul16",
            32,
            1,
            [read(0, TMP)],
            [write(9, SCORE)],
            {1: round(3.87 / math.sqrt(128) * 2**18)},
        )

    def mix(self):
        # Online softmax over every earlier key and the current key.
        self.diff(SCORE, LSE, P, 32)
        self.unary("logistic", P, S, 32, 2, {3: 32768, 4: 65536})
        self.stage("maximum", 32, 1, [read(0, SCORE), read(1, LSE)], [write(1, LSE)])
        self.stage(
            "sum",
            32,
            1,
            [
                read(2, S),
                read(0, self.rom["softplus"], 0, port=1, index=2, count=65537),
                read(1, LSE),
            ],
            [write(1, LSE)],
        )
        self.stage(
            "move",
            32,
            1,
            [read(1, S), read(0, self.rom["sigmoid"], 0, port=1, index=1, count=65537)],
            [write(0, S)],
        )
        self.diff(V0, MIX, TMP, HEADS)
        self.stage(
            "mul16",
            32,
            128,
            [read(0, TMP, 128, 1), read(1, S, 1, 0)],
            [write(9, V0, 128, 1)],
            every=True,
        )
        self.stage("sum", HEADS, 1, [read(0, V0), read(1, MIX)], [write(1, MIX)])

    def seed(self):
        self.unary("move", SCORE, LSE, 32)
        self.unary("move", V0, MIX, HEADS)

    def embed(self, source):
        self.gain(
            self.tensor("model.language_model.embed_tokens", VOCAB, H),
            False,
            HID,
            source,
        )
        self.norm(HID, HID, "embedding")

    def layer(self, layer):
        prefix = f"model.language_model.layers.{layer}."
        self.norm(HID, X, "pre", prefix + "input_layernorm")
        attn = prefix + "self_attn."
        # V, K, Q and gate use the same pre-normalized X. Neither
        # attention nor the position-zero shortcut touches TABLE or X.
        begin = len(self.stages)
        self.linear(attn + "v_proj", X, Y, V, H)
        self.heads(Y, U)
        if self.length > 1:
            k, q = self.context(attn, layer)
            self.front_regions[begin] = (
                begin,
                [begin + 1, k, q, len(self.stages)],
                [X, Y, KEY, Q, G, None, HIGH, LOW],
            )
        self.linear_from_digits(attn + "gate_proj", G, HEADS, H)
        self.out_regions[len(self.stages)] = (U, G, S, Y, HEADS, H)
        self.gated(HEADS)
        self.mul(U, S, U, HEADS, 21)
        self.linear(attn + "o_proj", U, Y, H, HEADS)
        self.norm(Y, X, "post", prefix + "post_attention_layernorm")
        self.residual(HID)
        self.norm(HID, X, "pre", prefix + "pre_feedforward_layernorm")
        i = len(self.stages)
        self.vector_regions[i] = (X, Y, i, [X, G, U, W, S, None, HIGH, LOW])
        self.vector_width = FF
        self.linear(prefix + "mlp.gate_proj", X, G, FF, H)
        self.linear_from_digits(prefix + "mlp.up_proj", U, FF, H)
        self.gated(FF)
        self.mul(G, S, W, FF, 21)
        self.mul(W, U, W, FF, 18)
        self.linear(prefix + "mlp.down_proj", W, Y, H, FF)
        self.norm(Y, X, "post", prefix + "post_feedforward_layernorm")
        self.residual(HID)

    def project(self):
        root = "model.language_model."
        norm = len(self.stages)
        self.norm(HID, X, "pre", root + "norm", False)
        self.draft_head = (norm, len(self.stages), X, LOGITS, 13)
        self.linear("lm_head", X, LOGITS, VOCAB, H, 13)
        self.select(LOGITS)


def check_config(config):
    expected = {
        "model_type": "muse_glimmer_text",
        "hidden_size": H,
        "intermediate_size": FF,
        "num_hidden_layers": 52,
        "sliding_window": WINDOW,
        "layer_types": (["sliding_attention"] * 3 + ["full_attention"]) * 13,
        "num_attention_heads": 32,
        "num_key_value_heads": 2,
        "head_dim": 128,
        "hidden_activation": "silu",
        "attention_bias": False,
        "rms_norm_eps": 1e-5,
        "post_norm_eps": 1e-8,
        "qk_scale_factor": 3.87,
        "vocab_size": VOCAB,
        "layer_rope_theta": [500000, 500000, 500000, 0] * 13,
        "rope_parameters": {"rope_type": "default", "rope_theta": 500000},
    }
    for name, value in expected.items():
        if config.get(name) != value:
            raise ValueError(f"unexpected text_config.{name}")
    if (
        type(config["max_position_embeddings"]) is not int
        or config["max_position_embeddings"] < 1
        or not config["output_multiplier"] > 0
        or not config["final_logit_softcapping"] > 0
    ):
        raise ValueError("unsupported window or readout")


def tokenizer(root):
    """Only accept the split, byte, BPE and normalization rules compiled here."""
    data = json.loads((root / "tokenizer.json").read_bytes())
    vocab = data["model"]["vocab"]
    added = data["added_tokens"]
    rules = {k: v for k, v in data.items() if k != "added_tokens"}
    rules["model"] = {
        k: v for k, v in data["model"].items() if k not in ("vocab", "merges")
    }
    # Fingerprint the configuration only. Tables and IDs are read from the snapshot.
    if (
        hashlib.sha256(json.dumps(rules, sort_keys=True).encode()).hexdigest()
        != "fb0ffc3f3004df1e5e18933179bc307219095f7e7ac58ccfd13085efe670390c"
        or not vocab
        or "" in vocab
        or sorted(vocab.values()) != list(range(len(vocab)))
        or sorted(t["id"] for t in added) != list(range(len(vocab), VOCAB))
        or any(not t["content"] for t in added)
    ):
        raise ValueError("unsupported Muse tokenizer configuration")
    return data


def configure(config) -> Model:
    text = config.get("text_config", {})
    check_config(text)
    return Model(
        config["model_type"],
        text["max_position_embeddings"],
        VOCAB,
        constants,
        MuseGraph,
        context_env="MUSE_CONTEXT_LENGTH",
        tokenizer=tokenizer,
    )


def compile_graph(routes=None):
    if routes is None:
        routes = {"wires": (1, 1), "pair": (2, 1), "generate": (1, 3)}
    offsets, rom = constants()
    code = kernels()
    graphs = {
        name: MuseGraph(offsets, code).build(*shape) for name, shape in routes.items()
    }
    return graphs, {
        **code,
        "constants": rom,
        **{name: g.wire() for name, g in graphs.items()},
    }
