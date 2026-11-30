"""Notification-area icon (next to the clock): right-click to restart ComfyUI, the bar, both, or quit
everything. PhotoCraft is never closed from here (it may hold unsaved work)."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[1]


def icon_image(size: int = 64) -> Image.Image:
    """The bar's colours: a dark rounded square with an orange spark."""
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((1, 1, size - 2, size - 2), radius=size // 5, fill=(43, 43, 43, 255))
    c, r, k = size / 2, size * 0.32, size * 0.09
    d.polygon([(c, c - r), (c + k, c - k), (c + r, c), (c + k, c + k), (c, c + r), (c - k, c + k), (c - r, c),
               (c - k, c - k)], fill=(255, 153, 51, 255))
    return im


def relaunch_command() -> list[str]:
    """The bar again, through the launcher (it also starts PhotoCraft if it was closed), without a console."""
    exe = Path(sys.executable)
    windowless = exe.with_name("pythonw.exe")
    return [str(windowless if windowless.exists() else exe), "-m", "craftbar.launch"]


def _thread(fn):
    threading.Thread(target=fn, daemon=True).start()


class Tray:
    def __init__(self, app, popen=subprocess.Popen, exit=os._exit, background=_thread):
        self.app, self._popen, self._exit, self._bg = app, popen, exit, background
        self.icon = None

    def items(self):
        return [("Relancer ComfyUI", self.restart_comfy), ("Relancer la barre", self.restart_bar),
                ("Relancer les deux", self.restart_all), ("Tout quitter", self.quit_all)]

    def restart_comfy(self):
        def go():
            self.app._message("Relance de ComfyUI…")
            try:
                self.app.comfy.restart()
                self.app._message("ComfyUI relancé")
            except Exception as e:
                self.app._message(str(e)[:120], error=True)
        self._bg(go)

    def restart_bar(self, stop_comfy: bool = False):
        if stop_comfy:
            self.app.comfy.stop()
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        self._popen(relaunch_command(), cwd=str(REPO), creationflags=flags, close_fds=True)
        self._quit_bar()

    def restart_all(self):
        self.restart_bar(stop_comfy=True)

    def quit_all(self):
        self.app.comfy.stop()
        self._quit_bar()

    def _quit_bar(self):
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass
        self._exit(0)   # every window and thread of the bar goes with the process

    def start(self):
        import pystray
        menu = pystray.Menu(*[pystray.MenuItem(label, (lambda f: lambda icon, item: f())(fn))
                              for label, fn in self.items()])
        self.icon = pystray.Icon("CraftBar", icon_image(), "CraftBar", menu)
        _thread(self.icon.run)
