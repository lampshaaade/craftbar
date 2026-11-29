"""PhotoCraft control-channel client and document I/O helpers.

Pixels travel as PNG files through the exchange folder (= PhotoCraft's automation read/write root).
Logic for exporting and placing follows ComfyUI-Photocraft-Bridge/nodes.py.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import socket
import threading
import time
import uuid
from dataclasses import dataclass

from PIL import Image

from .config import PATHS

BRIDGE_DIR = str(PATHS.bridge)
TOKEN_FILE = os.path.join(BRIDGE_DIR, "control.token")
PORT = 7878

# Canvas area inside PhotoCraft's client rect (PhotoCraft 0.23.1 reports no canvas rect).
INSETS = (48, 88, 320, 28)  # left, top, right, bottom


class PhotoCraftUnavailable(RuntimeError):
    pass


class PhotoCraft:
    def __init__(self, port: int = PORT, token_file: str = TOKEN_FILE, bridge_dir: str = BRIDGE_DIR):
        self.port, self.token_file, self.dir = port, token_file, bridge_dir
        self.sock = self.f = None
        self.n = 0
        self.last = 0.0
        self._lock = threading.RLock()

    # ---- transport --------------------------------------------------------
    def connect(self):
        self.close()
        try:
            with open(self.token_file, encoding="utf-8") as fh:
                token = fh.read().strip()
            self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=90)
        except OSError as e:
            self.sock = None
            raise PhotoCraftUnavailable("PhotoCraft n'est pas joignable (lancez « PhotoCraft CraftBar.bat »)") from e
        self.f = self.sock.makefile("rw", encoding="utf-8", newline="\n")
        self._send("auth", {"token": token})

    def close(self):
        for o in (self.f, self.sock):
            try:
                o and o.close()
            except OSError:
                pass
        self.sock = self.f = None

    def _send(self, method, params):
        self.n += 1
        try:
            self.f.write(json.dumps({"id": self.n, "method": method, "params": params or {}}) + "\n")
            self.f.flush()
            while True:
                line = self.f.readline()
                if not line:
                    raise OSError("connection closed")
                reply = json.loads(line)
                if reply.get("id") == self.n:
                    break
        except (OSError, ValueError) as e:
            self.close()
            raise PhotoCraftUnavailable("La connexion à PhotoCraft a été perdue") from e
        if not reply.get("ok"):
            raise RuntimeError(f"PhotoCraft {method}: {reply.get('error')}")
        return reply.get("result")

    IDLE_LIMIT = 25.0  # PhotoCraft closes connections idle for 30 s

    def call(self, method, params=None):
        # one request/reply at a time: threads sharing the socket would read each other's replies
        with self._lock:
            if self.sock is None or time.monotonic() - self.last > self.IDLE_LIMIT:
                self.connect()
            try:
                return self._send(method, params)
            finally:
                self.last = time.monotonic()

    def run(self, command, params=None):
        return self.call("engine.execute", {"command": command, "params": params or {}})

    def path(self, name):
        return os.path.join(self.dir, name)

    # ---- state --------------------------------------------------------------
    def state(self) -> "DocState | None":
        ui = self.call("ui.inspect")
        idx = ui["session"]["active"]
        if idx is None:
            return None
        doc = ui["document"]
        view = (ui.get("views") or [{}])[0] if ui.get("views") else {}
        pid, client = _photocraft_window()
        area = estimate_canvas_area(client) if client else None
        ppp = ui.get("window", {}).get("pixelsPerPoint", 1.0)
        image = image_rect_from_view(area, view, ppp) if area and view.get("zoom") else None
        tb = ui.get("taskBar") or {}
        opts = ui.get("toolOptions") or {}
        return DocState(
            index=idx, width=doc["width"], height=doc["height"],
            has_selection=bool(doc.get("hasSelection")), selection_bounds=_xywh_to_rect(doc.get("selectionBounds")),
            active_layer=doc.get("activeLayer"), layer_ids=[l["id"] for l in doc.get("layers", [])],
            canvas_area=area, image_rect=image,
            foreground=in_front(_foreground_pid(), pid, os.getpid()),
            tool=ui.get("tool"), crop_rect=opts.get("crop_rect"), crop_angle=opts.get("crop_angle") or 0.0,
            task_bar_rect=client_rect_to_screen(tb.get("rect"), client, ppp) if client else None,
        )

    def find_document(self, layer_id) -> int | None:
        return self.find_document_by_ids([layer_id])

    def find_document_by_ids(self, ids) -> int | None:
        """Index of the open document holding any of these layer ids (unique within a PhotoCraft run)."""
        wanted = set(ids)
        n = len(self.call("ui.inspect")["session"]["documents"])
        for i in range(n):
            if wanted & {l["id"] for l in self.run("document.inspect", {"document": i})["layers"]}:
                return i
        return None

    def add_adjustment(self, doc: int, kind: str, params: dict, above_layer: int, name: str) -> int:
        """New adjustment layer (colorBalance, hueSaturation, curves…) right above `above_layer`,
        clipped to the layer below it (it joins an existing clip group). Returns its id."""
        self.run("document.activate", {"document": doc})
        before = {l["id"] for l in self.run("document.inspect", {"document": doc})["layers"]}
        self.run("layer.select", {"layer": above_layer})
        self.run(f"layer.newAdjustmentLayer.{kind}", {**params, "clipToPrevious": True, "name": name})
        new = [l["id"] for l in self.run("document.inspect", {"document": doc})["layers"] if l["id"] not in before]
        if not new:
            raise RuntimeError("Le calque de réglage n'a pas pu être créé")
        return new[0]

    def set_adjustment(self, layer_id: int, params: dict):
        self.run("layer.setAdjustment", {"layer": layer_id, **params})

    def layer_below(self, doc: int, layer_id: int) -> int | None:
        """The first visible layer under `layer_id` (document.inspect lists the top layer first).
        Hidden layers are skipped: after a cut-out the original sits hidden right under it."""
        layers = self.run("document.inspect", {"document": doc})["layers"]
        ids = [l["id"] for l in layers]
        if layer_id not in ids:
            return None
        for l in layers[ids.index(layer_id) + 1:]:
            if l.get("visible", True):
                return l["id"]
        return None

    def history_len(self, doc: int) -> int:
        return len(self.run("document.inspect", {"document": doc}).get("history") or [])

    # ---- export ---------------------------------------------------------------
    def _export_temp(self, temp, back_to) -> str:
        name = f"pca_{uuid.uuid4().hex[:12]}.png"
        try:
            self.call("app.save", {"path": name})
        finally:
            self.run("file.close", {"document": temp})
            self.run("document.activate", {"document": back_to})
        return self.path(name)

    def _load(self, path, mode, crop):
        try:
            with Image.open(path) as im:
                if mode == "RGB" and im.mode in ("RGBA", "LA", "PA"):
                    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
                    im = Image.alpha_composite(bg, im.convert("RGBA"))
                im = im.convert(mode)
                if crop:
                    x, y, w, h = crop
                    im = im.crop((x, y, x + w, y + h))
                im.load()
                return im
        finally:
            os.remove(path)

    def export_composite(self, doc: int, crop=None) -> Image.Image:
        self.run("document.activate", {"document": doc})
        dup = self.run("image.duplicate", {"mergedOnly": True, "name": "IA"})["document"]
        return self._load(self._export_temp(dup, doc), "RGB", crop)

    def export_layer_rgba(self, doc: int, layer_id: int) -> Image.Image:
        """One layer alone, canvas-sized, with its transparency and layer mask as alpha."""
        self.run("document.activate", {"document": doc})
        d = self.run("document.inspect", {"document": doc})
        tmp = self.run("file.new", {"width": d["width"], "height": d["height"], "background": "transparent"})["document"]
        try:
            self.run("layer.copyToDocument", {"document": tmp, "source": doc, "layers": [layer_id]})
            self.run("document.activate", {"document": tmp})
        except Exception:   # never leave an empty "Untitled" document behind
            self.run("file.close", {"document": tmp})
            self.run("document.activate", {"document": doc})
            raise
        path = self._export_temp(tmp, doc)
        try:
            with Image.open(path) as im:
                out = im.convert("RGBA")
                out.load()
                return out
        finally:
            os.remove(path)

    def export_selection_mask(self, doc: int, crop=None) -> Image.Image:
        self.run("document.activate", {"document": doc})
        d = self.run("document.inspect", {"document": doc})
        channel = "quickMask" if d.get("quickMask") else "selection"
        sel = self.run("channel.duplicate", {"channel": channel, "document": "new"})["document"]
        return self._load(self._export_temp(sel, doc), "L", crop)

    # ---- import ---------------------------------------------------------------
    def place_layer(self, doc: int, image: Image.Image, xy, name: str, mask: Image.Image | None = None,
                    above_layer: int | None = None) -> int:
        """New layer from `image` at `xy`; `mask` (L, same size) becomes a layer mask. Returns its id."""
        rgba = image.convert("RGBA")
        if mask is not None:
            rgba.putalpha(mask.convert("L").resize(rgba.size))
        fname = f"pca_{uuid.uuid4().hex[:12]}_out.png"
        rgba.save(self.path(fname))
        try:
            before = {l["id"] for l in self.run("document.inspect", {"document": doc})["layers"]}
            self.call("app.open", {"path": fname})
        finally:
            os.remove(self.path(fname))
        src = self.call("ui.inspect")["session"]["active"]
        try:
            layer = self.run("document.inspect", {"document": src})["layers"][0]["id"]
            self.run("layer.setProps", {"layer": layer, "name": name})
            if mask is not None:
                self.run("layer.layerMask.fromTransparency", {"layer": layer})
            self.run("document.activate", {"document": doc})
            if above_layer is not None:
                self.run("layer.select", {"layer": above_layer})
            self.run("layer.copyToDocument", {"document": doc, "source": src, "layers": [layer],
                                              "offset": [int(xy[0]), int(xy[1])]})
        finally:
            self.run("file.close", {"document": src})
            self._forget_temp_files()
        self.run("document.activate", {"document": doc})
        after = [l["id"] for l in self.run("document.inspect", {"document": doc})["layers"]]
        new = [i for i in after if i not in before]
        if not new:  # never hand back one of the user's layers: callers may delete it
            raise RuntimeError("Le calque n'a pas pu être ajouté")
        return new[0]

    def delete_layer(self, doc: int, layer_id: int):
        self.run("document.activate", {"document": doc})
        self.run("layer.delete", {"layer": layer_id})

    def mask_to_selection(self, doc: int, mask: Image.Image, xy=(0, 0)):
        """Make `mask` (L) the document's selection, through a temporary masked layer."""
        tmp = self.place_layer(doc, Image.new("RGB", mask.size, (0, 0, 0)), xy, "IA temp", mask)
        try:
            self.run("select.loadSelection", {"layer": tmp, "channel": "mask", "operation": "new"})
        finally:
            self.delete_layer(doc, tmp)

    def reveal_selection_as_mask(self, doc: int, layer_id: int):
        self.run("document.activate", {"document": doc})
        layer = next(l for l in self.run("document.inspect", {"document": doc})["layers"] if l["id"] == layer_id)
        if layer.get("kind") == "Background" or layer.get("isBackground"):
            self.run("layer.fromBackground", {"layer": layer_id})
        self.run("layer.select", {"layer": layer_id})
        self.run("layer.layerMask.revealSelection", {"layer": layer_id})

    def commit_crop(self, timeout: float = 15.0):
        """Commit the Crop tool's pending frame (the options bar's Done = Enter) and wait for it."""
        self.call("ui.key", {"key": "Enter"})
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            try:
                self.run("document.inspect", {})  # refused while the crop is still pending
                return
            except RuntimeError:
                time.sleep(0.2)
        raise RuntimeError("Le recadrage n'a pas pu être validé")

    def cancel_crop(self):
        """Drop the Crop tool's pending frame (the options bar's Cancel = Escape)."""
        self.call("ui.key", {"key": "Escape"})

    def _forget_temp_files(self):
        try:
            recent = self.run("prefs.get", {"path": "fileHandling.recentFiles"}) or []
            kept = [p for p in recent if not re.fullmatch(r"pca_[0-9a-f]{12}(_out)?\.png", os.path.basename(p))]
            if kept != recent:
                self.run("prefs.set", {"path": "fileHandling.recentFiles", "value": kept})
        except RuntimeError:
            pass


@dataclass
class DocState:
    index: int
    width: int
    height: int
    has_selection: bool
    selection_bounds: list | None
    active_layer: int | None
    layer_ids: list
    canvas_area: tuple | None
    image_rect: tuple | None
    foreground: bool
    tool: str | None
    crop_rect: list | None
    crop_angle: float
    task_bar_rect: list | None


def client_rect_to_screen(rect, client, ppp: float = 1.0):
    """PhotoCraft UI rects are in points from its client area; the bar is placed in screen pixels."""
    if not rect:
        return None
    cx, cy = client[0], client[1]
    return tuple(int(round(v * ppp)) + (cx if i % 2 == 0 else cy) for i, v in enumerate(rect))


def _xywh_to_rect(b):
    """PhotoCraft's selectionBounds are [x, y, w, h]; the bar uses (x0, y0, x1, y1)."""
    if not b:
        return None
    x, y, w, h = b
    return (x, y, x + w, y + h)


# ---- geometry of the PhotoCraft window ----------------------------------------
def estimate_canvas_area(client_rect):
    x0, y0, x1, y1 = client_rect
    l, t, r, b = INSETS
    return (x0 + l, y0 + t, x1 - r, y1 - b)


def image_rect_from_view(area, view, ppp: float = 1.0):
    """Screen rect of the document: the view's `center` (doc px) sits at the canvas area's centre."""
    ax0, ay0, ax1, ay1 = area
    mx, my = (ax0 + ax1) / 2, (ay0 + ay1) / 2
    cx, cy = view["center"]
    dw, dh = view["doc_size"]
    k = view["zoom"] / ppp
    return (int(round(mx - cx * k)), int(round(my - cy * k)),
            int(round(mx + (dw - cx) * k)), int(round(my + (dh - cy) * k)))


_user32 = ctypes.WinDLL("user32", use_last_error=True) if os.name == "nt" else None


def _foreground_pid() -> int | None:
    if not _user32:
        return None
    pid = wt.DWORD()
    _user32.GetWindowThreadProcessId(_user32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value


def in_front(fg_pid, photocraft_pid, bar_pid) -> bool:
    """PhotoCraft is the app in use: its window, or the bar (which belongs with it), has the focus."""
    return bool(photocraft_pid) and fg_pid in (photocraft_pid, bar_pid)


def is_photocraft_exe(path) -> bool:
    return bool(path) and os.path.basename(str(path)).lower() == "photocraft.exe"


def _process_path(pid: int) -> str | None:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        return buf.value if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else None
    finally:
        k32.CloseHandle(h)


def photocraft_hwnd():
    """PhotoCraft's main window handle, or None."""
    if not _user32:
        return None
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if not _user32.IsWindowVisible(hwnd):
            return True
        n = _user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        _user32.GetWindowTextW(hwnd, buf, n + 1)
        if "PhotoCraft" in buf.value:
            p = wt.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
            if is_photocraft_exe(_process_path(p.value)):  # not an Explorer window on PhotoCraft's folder
                found.append(hwnd)
                return False
        return True

    _user32.EnumWindows(cb, 0)
    return found[0] if found else None


def _photocraft_window():
    """(pid, client rect on screen) of PhotoCraft's main window, or (None, None)."""
    hwnd = photocraft_hwnd()
    if not hwnd:
        return None, None
    pid = wt.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    r = wt.RECT()
    _user32.GetClientRect(hwnd, ctypes.byref(r))
    pt = wt.POINT(0, 0)
    _user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pid.value, (pt.x, pt.y, pt.x + r.right, pt.y + r.bottom)
