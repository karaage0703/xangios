"""Allow-listed model adapters. A snapshot selects a type, never executable code."""

import json
from pathlib import Path

from ..model import Model
from . import muse, rnn

ADAPTERS = {"muse_glimmer": muse.configure, "xos_rnn": rnn.configure}


def load_model(snapshot: Path, requested="auto") -> Model:
    config = json.loads((snapshot / "config.json").read_bytes())
    if not isinstance(config, dict) or not config:
        raise ValueError("expected a JSON object in config.json")
    name = config.get("model_type")
    if not isinstance(name, str) or name not in ADAPTERS:
        raise ValueError(f"unsupported model_type: {name!r}")
    if requested not in ("auto", name):
        raise ValueError(f"requested {requested}, snapshot contains {name}")
    try:
        return ADAPTERS[name](config)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"malformed {name} configuration") from exc
