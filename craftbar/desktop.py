"""ComfyUI Desktop already installed: the bar reads its settings (never writes them) to start its ComfyUI
hidden, the way Desktop itself starts it, or to find it when Desktop is open."""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

DEFAULT_CONFIG_DIR = Path(os.environ.get("APPDATA", "")) / "Comfy Desktop"
MIN_VERSION = "0.46.0"


@dataclass(frozen=True)
class DesktopInstall:
    id: str
    name: str
    install_path: Path
    version: str     # "0.46.4", "" when unknown
    python: Path     # the install's own .venv


def _read_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_install(install_id: str, config_dir: Path = DEFAULT_CONFIG_DIR) -> DesktopInstall | None:
    """The install `install_id` of installations.json, if its files are really there."""
    items = _read_json(Path(config_dir) / "installations.json")
    for i in items if isinstance(items, list) else []:
        if not isinstance(i, dict) or i.get("id") != install_id or i.get("status") != "installed":
            continue
        root = Path(i.get("installPath") or "")
        python = root / "ComfyUI" / ".venv" / "Scripts" / "python.exe"
        if not (root / "ComfyUI" / "main.py").is_file() or not python.is_file():
            return None
        tag = (i.get("comfyVersion") or {}).get("baseTag") or i.get("comfyVersionTag") or ""
        return DesktopInstall(id=install_id, name=i.get("name") or "", install_path=root,
                              version=str(tag).lstrip("v"), python=python)
    return None


def server_command(inst: DesktopInstall, port: int, extra_yaml: Path | None = None,
                   config_dir: Path = DEFAULT_CONFIG_DIR) -> tuple[list[str], Path]:
    """Desktop's own command line for this install (its model paths, input and output folders), on `port`,
    plus CraftBar's model folder when the models were put there. Run it in the returned folder."""
    config_dir = Path(config_dir)
    settings = _read_json(config_dir / "settings.json") or {}
    cmd = [str(inst.python), "-s", r"ComfyUI\main.py"]
    yaml = config_dir / "instance-model-paths" / f"{inst.id}.yaml"
    if yaml.is_file():
        cmd += ["--extra-model-paths-config", str(yaml)]
    if extra_yaml is not None:
        cmd += ["--extra-model-paths-config", str(extra_yaml)]
    if settings.get("inputDir"):
        cmd += ["--input-directory", str(settings["inputDir"])]
    if settings.get("outputDir"):
        cmd += ["--output-directory", str(settings["outputDir"])]
    return cmd + ["--port", str(port)], inst.install_path


def running_server_port(inst: DesktopInstall, processes: Iterable[tuple], exclude=()) -> int | None:
    """Port of a ComfyUI server of this install among (pid, command line[, parent pid]) entries; None if none
    runs. `exclude`: our own hidden server (the .venv launcher's PID; its child has the same command line)."""
    root = str(inst.install_path).lower().rstrip("\\") + "\\"
    skip = set(exclude)
    for entry in processes:
        pid, line = entry[0], entry[1]
        if pid in skip or (len(entry) > 2 and entry[2] in skip):
            continue
        low = (line or "").lower()
        if root not in low or "main.py" not in low or "--help" in low:
            continue
        m = re.search(r"--port\s+(\d+)", line)
        return int(m.group(1)) if m else 8188
    return None


def _parts(v: str) -> tuple[int, ...]:
    return tuple(int(re.sub(r"\D", "", p) or 0) for p in v.lstrip("v").split("."))


def version_ok(version: str, minimum: str = MIN_VERSION) -> bool:
    if not version:
        return True
    a, b = _parts(version), _parts(minimum)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) >= b + (0,) * (n - len(b))


def python_processes() -> list[tuple[int, str, int]]:
    """(pid, command line, parent pid) of the running python*.exe; empty if Windows cannot tell."""
    script = ("Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
              "Select-Object ProcessId, CommandLine, ParentProcessId | ConvertTo-Json -Compress")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
        data = json.loads(out) if out else []
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    if isinstance(data, dict):
        data = [data]
    return [(int(p.get("ProcessId") or 0), p.get("CommandLine") or "", int(p.get("ParentProcessId") or 0))
            for p in data if isinstance(p, dict)]
