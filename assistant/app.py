"""Barre IA: a Photoshop-style contextual bar next to PhotoCraft. Entry point: python -m assistant.app"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import json
import threading
import time
import traceback
import logging
import os
from pathlib import Path

import webview

from .actions import Actions, ActionResult
from .comfy import ComfyClient, ComfyError, ComfyUnavailable
from .controller import BAR_SIZE, layout
from .geometry import expand_preset
from .pc import PhotoCraft, PhotoCraftUnavailable

log = logging.getLogger("barre")
UI = Path(__file__).parent / "ui" / "index.html"
# Private user32 with explicit prototypes (do not touch ctypes.windll.user32, pywebview uses it).
W = ctypes.wintypes
user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.ShowWindow.argtypes = [W.HWND, ctypes.c_int]
user32.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
user32.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
user32.FindWindowW.restype = W.HWND
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
HWND_TOPMOST = W.HWND(-1)
SWP_NOSIZE, SWP_NOACTIVATE, SWP_NOZORDER = 0x0001, 0x0010, 0x0004


class App:
    def __init__(self):
        self.window = None
        self.hwnd = None
        self.poll_pc = PhotoCraft()
        self.work_pc = PhotoCraft()
        self.comfy = ComfyClient()
        self.actions = Actions(self.work_pc, self.comfy)
        self.lock = threading.Lock()
        self.session = None
        self.busy = False
        self.focused = False
        self.pinned_at = None
        self.last_pos = None
        self.shown = False
        self.hidden_by_user = False
        self.last_sel = None
        self.variants = 3
        self.session_text = ""
        self.dragging = False
        self.busy_until = 0.0
        self.drag_until = 0.0
        self.state = None
        self.pushed = None
        self.message_until = 0.0

    # ---- window helpers ------------------------------------------------------
    def js(self, payload: dict):
        if self.window:
            self.window.evaluate_js(f"window.bar && bar.setState({json.dumps(payload)})")

    def _hwnd(self):
        if not self.hwnd and self.window:
            try:
                self.hwnd = int(self.window.native.Handle.ToInt64())
            except Exception:
                self.hwnd = user32.FindWindowW(None, "Barre IA")
            if self.hwnd:  # Windows 11 rounded corners (DWMWA_WINDOW_CORNER_PREFERENCE = ROUND)
                pref = ctypes.c_int(2)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(self.hwnd, 33, ctypes.byref(pref), 4)
        return self.hwnd

    def _show(self, on: bool):
        h = self._hwnd()
        if h and on != self.shown:
            user32.ShowWindow(h, SW_SHOWNOACTIVATE if on else SW_HIDE)
            if on:
                user32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | 0x0002)
            self.shown = on

    def _move(self, pos):
        h = self._hwnd()
        log.debug("move hwnd=%s pos=%s last=%s winpos=%s", h, pos, self.last_pos, self._window_pos() if h else None)
        # re-apply until the window really sits there (a move while hidden can be dropped)
        if h and pos and (pos != self.last_pos or self._window_pos() != tuple(pos)):
            user32.SetWindowPos(h, HWND_TOPMOST, int(pos[0]), int(pos[1]), 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)
            self.last_pos = pos

    def _window_pos(self):
        r = ctypes.wintypes.RECT()
        user32.GetWindowRect(self._hwnd(), ctypes.byref(r))
        return (r.left, r.top)

    # ---- polling ---------------------------------------------------------------
    def poll_loop(self):
        while True:
            try:
                self.tick()
                time.sleep(0.25)
            except PhotoCraftUnavailable:
                self.state = None
                self._show(False)
                time.sleep(2)
            except Exception:
                traceback.print_exc()
                time.sleep(1)

    def tick(self):
        was_busy = self.busy or time.time() < self.busy_until
        st = self.poll_pc.state()
        if st and os.environ.get("BARRE_ALWAYS_SHOW"):  # checks/screenshots from a background shell
            st.foreground = True
        self.state = st
        # the user dragged the bar: keep it there (like PhotoCraft's own task bar)
        if self.dragging:
            self.pinned_at = self._window_pos()
            self.dragging = time.time() < self.drag_until
        sel = st.selection_bounds if st and st.has_selection else None
        if sel != self.last_sel:
            self.hidden_by_user = False
            self.last_sel = sel
        result = bool(self.session and st and st.index == self.session.doc and self.session.layer_id in st.layer_ids)
        # only a state read while nothing ran can prove the generated layer is gone (it is swapped
        # during a variation change, and a read taken mid-swap would wrongly drop the session)
        if self.session and st and not result and not was_busy and not self.busy \
                and self.session.layer_id not in st.layer_ids:
            self.session = None
        lay = layout(st, self.focused, busy=self.busy, result=result, pinned_at=self.pinned_at)
        if not lay.visible or self.hidden_by_user:
            self._show(False)
            return
        self._move(lay.pos)
        self._show(True)
        mode = lay.mode
        if time.time() < self.message_until and not self.busy:
            return
        payload = {"mode": mode}
        if result:
            payload.update(index=self.session.index, count=self.session.count)
        if payload != self.pushed:
            self.pushed = payload
            self.js(payload)

    # ---- running actions ------------------------------------------------------
    def _progress(self, frac, label):
        self.js({"mode": "busy", "progress": frac, "label": label})

    def _message(self, text, error=False):
        self.message_until = time.time() + 3.5
        self.pushed = None
        self.js({"mode": "message", "message": text, "error": error})

    def run_action(self, fn, *args, **kw):
        with self.lock:
            if self.busy:
                return
            self.busy = True
        self.js({"mode": "busy", "progress": 0, "label": "Démarrage de l'IA…"})

        def work():
            try:
                self.comfy.ensure_running()
                r: ActionResult = fn(*args, progress=self._progress, **kw)
                if r.session:
                    self.session = r.session
                if not r.ok:
                    self._message(r.message_fr, error=True)
                elif r.message_fr:
                    self._message(r.message_fr)
            except ComfyError as e:
                self._message("Annulé" if "Annulé" in str(e) else f"Erreur IA : {e}"[:120], error=True)
            except (ComfyUnavailable, PhotoCraftUnavailable, LookupError) as e:
                self._message(str(e), error=True)
            except Exception as e:
                traceback.print_exc()
                self._message(f"Erreur : {e}"[:120], error=True)
            finally:
                self.busy = False
                self.busy_until = time.time() + 1.0
                self.pushed = None

        threading.Thread(target=work, daemon=True).start()


class Api:
    """Methods callable from the page (window.pywebview.api)."""

    def __init__(self, app: App):
        self._app = app

    def ready(self):
        return {"mode": "idle", "variants": self._app.variants}

    def resize(self, w, h):
        a = self._app
        if a.window:
            a.window.resize(int(w), int(h))

    def dragged(self):
        """The grip was grabbed: follow the window for a few seconds, then keep it there."""
        self._app.dragging = True
        self._app.drag_until = time.time() + 3.0

    def set_focused(self, on):
        self._app.focused = bool(on)

    # actions
    def select_subject(self):
        self._app.run_action(self._app.actions.select_subject)

    def remove_background(self):
        self._app.run_action(self._app.actions.remove_background)

    def select_by_text(self, text):
        self._app.run_action(self._app.actions.select_by_text, text)

    def generate_image(self, text):
        self._app.session_text = text.strip()
        self._app.run_action(self._app.actions.generate_image, text, self._app.variants)

    def generative_fill(self, text):
        self._app.session_text = text.strip()
        self._app.run_action(self._app.actions.generative_fill, text, self._app.variants)

    def generative_expand(self, text):
        if not self._app.state:
            return
        self._app.session_text = text.strip()
        self._app.run_action(self._app.actions.generative_expand, text, self._app.variants, from_crop=True)

    def expand_preset(self, name, text=""):
        st = self._app.state
        if not st:
            return
        plan = expand_preset((st.width, st.height), name)
        self._app.run_action(self._app.actions.generative_expand, text or "", self._app.variants, plan=plan)

    def regenerate(self, text):
        a = self._app
        s = a.session
        if not s:
            return
        text = (text or "").strip()
        # same prompt (or empty field) = more variants of this layer; a new prompt = a new generation
        if text and text != a.session_text:
            if s.name == "Image générée":
                return self.generate_image(text)
            if s.name != "Extension générative" and a.state and a.state.has_selection:
                return self.generative_fill(text)

        def more(progress=None):
            a.actions.more(s, a.variants, progress)
            return ActionResult(True)
        a.run_action(more)

    def variation(self, delta):
        a = self._app
        s = a.session
        if not s or a.busy:
            return

        def show(progress=None):
            s.show(s.index + int(delta))
            return ActionResult(True)
        a.run_action(show)

    def close_result(self):
        self._app.session = None
        self._app.pushed = None

    def cancel(self):
        self._app.comfy.interrupt()

    def inverse(self):
        self._safe("select.inverse")

    def deselect(self):
        self._safe("select.deselect")

    def _safe(self, command):
        try:
            self._app.work_pc.run(command, {})
        except Exception as e:
            self._app._message(str(e)[:100], error=True)

    # settings
    def set_variations(self, n):
        self._app.variants = max(1, min(4, int(n)))

    def set_native(self, on):
        self._app.actions.use_native = bool(on)

    def pin(self, on):
        a = self._app
        a.pinned_at = a._window_pos() if on else None

    def reset_position(self):
        a = self._app
        a.pinned_at = None
        a.last_pos = None

    def hide(self):
        self._app.hidden_by_user = True


def main():
    if os.environ.get("BARRE_DEBUG"):
        logging.basicConfig(level=logging.DEBUG, filename=str(Path("H:/AI/logs/barre.log")))
    app = App()
    api = Api(app)
    app.window = webview.create_window(
        "Barre IA", str(UI), js_api=api, width=BAR_SIZE[0], height=BAR_SIZE[1],
        frameless=True, on_top=True, transparent=False, resizable=False, hidden=True, min_size=(100, 40),
        background_color="#2b2b2b", easy_drag=False, focus=True,
    )
    threading.Thread(target=lambda: app.comfy.ensure_running(timeout=180), daemon=True).start()
    webview.start(lambda: threading.Thread(target=app.poll_loop, daemon=True).start())


if __name__ == "__main__":
    main()
