"""Start everything: PhotoCraft with its control channel (if not running yet), then the bar, which starts
ComfyUI hidden on its own. Paths come from craftbar.config (config.toml / CRAFTBAR_ROOT)."""
from __future__ import annotations

import subprocess

from .config import PATHS, Paths
from .pc import PORT


def photocraft_command(p: Paths) -> list[str]:
    bridge = str(p.bridge)
    return [str(p.photocraft / "photocraft.exe"), "--control", str(PORT),
            "--control-token-file", str(p.bridge / "control.token"),
            "--automation-read-root", bridge, "--automation-write-root", bridge]


def photocraft_running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq photocraft.exe", "/NH"], capture_output=True, text=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return "photocraft.exe" in out.lower()


def main():
    for d in (PATHS.bridge, PATHS.logs, PATHS.outputs):
        d.mkdir(parents=True, exist_ok=True)
    if not photocraft_running():
        subprocess.Popen(photocraft_command(PATHS), cwd=str(PATHS.photocraft))
    from .app import main as bar
    bar()


if __name__ == "__main__":
    main()
