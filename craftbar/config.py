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
from dataclasses import dataclass, field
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


def _read(repo: Path) -> dict:
    f = Path(repo) / "config.toml"
    if not f.is_file():
        return {}
    with open(f, "rb") as fh:
        return tomllib.load(fh)


def load(env=os.environ, repo: Path = REPO) -> Paths:
    data = _read(repo)
    root = Path(env.get("CRAFTBAR_ROOT") or data.get("root") or Path(repo).parent)
    given = data.get("paths", {})
    return Paths(root=root, **{k: Path(given[k]) if k in given else root / v for k, v in DEFAULTS.items()})


PATHS = load()


@dataclass(frozen=True)
class ComfySettings:
    """Which ComfyUI the bar uses (the [comfy] / [models] block the installer writes in config.toml)."""
    mode: str = "portable"                 # "portable": <root>/ComfyUI; "desktop": a ComfyUI Desktop install
    install_id: str = ""                   # the Desktop install (its id in installations.json)
    extra_model_paths: Path | None = None  # CraftBar's own model folder, when the models were put there
    model_names: dict[str, str] = field(default_factory=dict)   # file name -> name to ask ComfyUI for


def load_comfy(repo: Path = REPO) -> ComfySettings:
    data = _read(repo)
    c = data.get("comfy", {})
    extra = c.get("extra_model_paths")
    return ComfySettings(mode=c.get("mode", "portable"), install_id=c.get("install_id", ""),
                         extra_model_paths=Path(extra) if extra else None,
                         model_names={str(k): str(v) for k, v in data.get("models", {}).items()})


COMFY = load_comfy()
