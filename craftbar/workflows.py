"""ComfyUI API-format templates in ../workflows; placeholders are strings like "$PROMPT"."""
from __future__ import annotations

import copy
import json
import re
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).resolve().parents[1] / "workflows"
NAMES = ("birefnet_mask", "sam3_mask", "qwen_t2i", "qwen_fill", "qwen_refine", "matte_hr", "matte_hr_vitmatte", "lama_inpaint", "sam3_box", "sam3_points")
_PH = re.compile(r"^\$([A-Z_]+)$")


@lru_cache
def _template(name: str) -> dict:
    return json.loads((DIR / f"{name}.json").read_text(encoding="utf-8"))


def build(name: str, model_names: dict[str, str] | None = None, **values) -> dict:
    """The template with its $PLACEHOLDERS filled; model file names renamed by `model_names` (default: the
    installer's [models] block, for files kept beside a different one of the same name)."""
    if model_names is None:
        from .config import COMFY
        model_names = COMFY.model_names
    wf = copy.deepcopy(_template(name))

    def sub(v):
        if isinstance(v, str) and v in model_names:
            return model_names[v]
        if isinstance(v, str):
            m = _PH.match(v)
            if m:
                if m.group(1) not in values:
                    raise KeyError(f"{name}: no value for ${m.group(1)}")
                return values[m.group(1)]
        return v

    for node in wf.values():
        node["inputs"] = {k: sub(v) for k, v in node["inputs"].items()}
    return wf
