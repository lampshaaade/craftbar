from pathlib import Path

from assistant.config import Paths
from assistant.launch import photocraft_command


def _paths(root):
    root = Path(root)
    return Paths(root=root, comfy=root / "ComfyUI", models=root / "models", photocraft=root / "PhotoCraft",
                 bridge=root / "bridge", outputs=root / "outputs", logs=root / "logs")


def test_photocraft_is_started_with_its_control_channel_on_the_bridge_folder(tmp_path):
    p = _paths(tmp_path)
    cmd = photocraft_command(p)
    assert cmd[0] == str(p.photocraft / "photocraft.exe")
    assert cmd[cmd.index("--control") + 1] == "7878"
    assert cmd[cmd.index("--control-token-file") + 1] == str(p.bridge / "control.token")
    assert cmd[cmd.index("--automation-read-root") + 1] == str(p.bridge)
    assert cmd[cmd.index("--automation-write-root") + 1] == str(p.bridge)
