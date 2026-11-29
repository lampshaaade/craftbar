"""Where everything lives. By default all folders sit next to this repository's folder (the layout the
installer creates: <root>/CraftBar, <root>/ComfyUI, <root>/models, ...). `config.toml` at the repo
root (written by install.ps1) or the CRAFTBAR_ROOT environment variable move them:

    root = "D:/AI"
    [paths]            # optional, one folder at a time
    comfy = "E:/ComfyUI"
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULTS = {"comfy": "ComfyUI", "models": "models", "photocraft": "PhotoCraft",
            "bridge": "photocraft-bridge", "outputs": "outputs", "logs": "logs"}


@dataclass(frozen=True)
class Paths:
    root: Path
    comfy: Path        # ComfyUI portable (holds python_embeded and ComfyUI/)
    models: Path       # shared model folders (extra_model_paths.yaml points here)
    photocraft: Path   # PhotoCraft portable
    bridge: Path       # PhotoCraft's automation folder (control.token, exchanged images)
    outputs: Path      # ComfyUI outputs and checks
    logs: Path


def load(env=os.environ, repo: Path = REPO) -> Paths:
    data = {}
    f = Path(repo) / "config.toml"
    if f.is_file():
        with open(f, "rb") as fh:
            data = tomllib.load(fh)
    root = Path(env.get("CRAFTBAR_ROOT") or data.get("root") or Path(repo).parent)
    given = data.get("paths", {})
    return Paths(root=root, **{k: Path(given[k]) if k in given else root / v for k, v in DEFAULTS.items()})


PATHS = load()
