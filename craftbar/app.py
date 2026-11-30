"""CraftBar: a Photoshop-style contextual bar next to PhotoCraft. Entry point: python -m craftbar.app"""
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
from . import __version__, update
from .config import PATHS, REPO
from .controller import BAR_SIZE, layout
from .pc import PhotoCraft, PhotoCraftUnavailable, _foreground_pid, _photocraft_window, photocraft_hwnd
from .tray import Tray

log = logging.getLogger("barre")
UI = Path(__file__).parent / "ui" / "index.html"
TUTORIAL_UI = Path(__file__).parent / "ui" / "tutorial.html"
TUTORIAL_TITLE = "CraftBar · Tutoriel"
TUTORIAL_SIZE = (560, 440)
# Private user32 with explicit prototypes (do not touch ctypes.windll.user32, pywebview uses it).
W = ctypes.wintypes
user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.ShowWindow.argtypes = [W.HWND, ctypes.c_int]
user32.IsWindowVisible.argtypes = [W.HWND]
user32.SetWindowLongPtrW.argtypes = [W.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
user32.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
user32.FindWindowW.restype = W.HWND
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
HWND_TOPMOST = W.HWND(-1)
HWND_NOTOPMOST = W.HWND(-2)
GWLP_HWNDPARENT = -8
SWP_NOSIZE, SWP_NOACTIVATE, SWP_NOZORDER = 0x0001, 0x0010, 0x0004
user32.GetWindowLongPtrW.argtypes = [W.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = -20, 0x00000080, 0x00040000


def without_taskbar_button(ex_style: int) -> int:
    """A tool window, like a floating panel: no taskbar button (the tray icon stands for the bar)."""
    return (ex_style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW


def centered(rect, size):
    """Top-left corner that centres a window of `size` on `rect` (left, top, right, bottom)."""
    return (rect[0] + (rect[2] - rect[0] - size[0]) // 2, rect[1] + (rect[3] - rect[1] - size[1]) // 2)


def photocraft_in_front() -> bool:
    """PhotoCraft's own window (matched by its executable) is the foreground window."""
    pid, _ = _photocraft_window()
    return bool(pid) and _foreground_pid() == pid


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
        self.variants = _load_settings().get("variants", 3)
        self.session_text = ""
        self.dragging = False
        self.busy_until = 0.0
        self.cancel_grace = 10.0  # s after "Annuler" before a job that ignores it is ended by restarting ComfyUI
        self.drag_until = 0.0
        self.state = None
        self.pushed = None
        self.message_until = 0.0
        self.update_info = None   # {'version', 'title'} when a newer release exists
        self.pushed_at = 0.0
        self.sessions = []        # every generated layer's variants, to come back to them later
        self.dismissed = None     # layer whose variants the user closed (✕) while it stays selected
        self.tutorial = None      # the tutorial window while it is open
        self.tutorial_tried = False
        self._tutorial_lock = threading.Lock()
        self.api = None
        self._js_lock = threading.Lock()  # one message at a time, delivered in the order sent

    # ---- window helpers ------------------------------------------------------
    def js(self, payload: dict):
        if self.window:
            with self._js_lock:
                self.window.evaluate_js(f"window.bar && bar.setState({json.dumps(payload)})")

    def _hwnd(self):
        if not self.hwnd and self.window:
            try:
                self.hwnd = int(self.window.native.Handle.ToInt64())
            except Exception:
                self.hwnd = user32.FindWindowW(None, "CraftBar")
            if self.hwnd:  # Windows 11 rounded corners (DWMWA_WINDOW_CORNER_PREFERENCE = ROUND)
                pref = ctypes.c_int(2)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(self.hwnd, 33, ctypes.byref(pref), 4)
                ex = user32.GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE)
                user32.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE, without_taskbar_button(ex))
        return self.hwnd

    def _attach(self):
        """Make the bar a window owned by PhotoCraft's: it then sits above PhotoCraft, is minimised with
        it and goes behind other apps with it, like one of its panels (instead of floating over all of
        Windows). Re-done when PhotoCraft restarts (new window)."""
        h, owner = self._hwnd(), photocraft_hwnd()
        if h and owner and owner != getattr(self, "owner", None):
            user32.SetWindowLongPtrW(h, GWLP_HWNDPARENT, owner)
            user32.SetWindowPos(h, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | 0x0002)
            self.owner = owner

    def _show(self, on: bool):
        h = self._hwnd()
        if not h:
            return
        # the window's real state decides, not what we last did: resizing a hidden window can show it
        # again behind our back, and the bar then stayed frozen on its last display
        if on != bool(user32.IsWindowVisible(h)):
            user32.ShowWindow(h, SW_SHOWNOACTIVATE if on else SW_HIDE)
            if on:
                self.pushed = None   # what it shows may be stale: push the real state now
        self.shown = on

    def _move(self, pos):
        h = self._hwnd()
        log.debug("move hwnd=%s pos=%s last=%s winpos=%s", h, pos, self.last_pos, self._window_pos() if h else None)
        # re-apply until the window really sits there (a move while hidden can be dropped)
        if h and pos and (pos != self.last_pos or self._window_pos() != tuple(pos)):
            user32.SetWindowPos(h, None, int(pos[0]), int(pos[1]), 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOZORDER)
            self.last_pos = pos

    def _window_pos(self):
        r = ctypes.wintypes.RECT()
        user32.GetWindowRect(self._hwnd(), ctypes.byref(r))
        return (r.left, r.top)

    # ---- polling ---------------------------------------------------------------
    def poll_loop(self):
        while True:
            time.sleep(self.poll_once())

    def poll_once(self) -> float:
        """One poll; returns how long to wait before the next one."""
        try:
            self.tick()
            return 0.25
        except PhotoCraftUnavailable as e:
            self.state = None
            # layer ids are only unique within one PhotoCraft run: a restart makes the sessions meaningless
            self.session = None
            self.sessions = []
            if photocraft_in_front():  # started without the control channel (Start menu…): say so
                self._show(True)
                if self.pushed != {"mode": "message", "message": str(e)}:
                    self.pushed = {"mode": "message", "message": str(e)}
                    self.js({"mode": "message", "message": str(e), "error": True})
            else:
                self._show(False)
            return 2.0
        except Exception:
            traceback.print_exc()
            return 1.0

    def tick(self):
        was_busy = self.busy or time.time() < self.busy_until
        st = self.poll_pc.state()
        self._attach()
        self.maybe_show_tutorial(st)
        if st and os.environ.get("CRAFTBAR_ALWAYS_SHOW"):  # checks/screenshots from a background shell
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
        # Selecting a layer the bar generated brings its variants back (as Photoshop's generative layers).
        if st and not self.busy:
            if self.dismissed is not None and st.active_layer != self.dismissed:
                self.dismissed = None
            mine = next((x for x in list(self.sessions) if x.layer_id == st.active_layer), None)
            if mine is not None and mine is not self.session and st.active_layer != self.dismissed:
                self.session = mine
        session = self.session  # one consistent view: other threads may replace it meanwhile
        # layer ids are unique within a PhotoCraft run, so they identify the session's document
        # whatever its tab index (tabs get reordered or closed)
        present = bool(session and st and session.layer_id in st.layer_ids)
        # the variants show while their layer is selected (Photoshop's generative layers behave so)
        result = present and st.active_layer == session.layer_id
        on_session_doc = bool(session and st and (set(session.anchors) | {session.layer_id}) & set(st.layer_ids))
        # only a state read while nothing ran can prove the generated layer is gone (it is swapped
        # during a variation change, and a read taken mid-swap would wrongly drop the session);
        # and only on the session's own document (another document never holds that layer)
        if session and st and on_session_doc and not present and not was_busy and not self.busy:
            if session in self.sessions:  # its layer was deleted: nothing to come back to
                self.sessions.remove(session)
            self.session = session = None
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
        if self.update_info:
            payload["update"] = self.update_info
        if result:
            payload.update(index=session.index, count=session.count)
        # re-sent every 2 s as well, so a display that missed a message always recovers
        if payload != self.pushed or time.time() - self.pushed_at > 2.0:
            self.pushed = payload
            self.pushed_at = time.time()
            self.js(payload)

    # ---- tutorial ----------------------------------------------------------------
    def maybe_show_tutorial(self, st):
        """First launch: show the tutorial once, as soon as PhotoCraft is in front."""
        if self.tutorial_tried or not (st and st.foreground):
            return
        self.tutorial_tried = True
        if not _load_settings().get("tutorial_done"):
            self.open_tutorial()

    def open_tutorial(self):
        """Create the tutorial window (or bring the open one forward): owned by PhotoCraft's window like the
        bar, centred on it; the bar stays usable meanwhile."""
        with self._tutorial_lock:
            if self.tutorial is not None:
                try:
                    h = user32.FindWindowW(None, TUTORIAL_TITLE)
                    if h:
                        user32.ShowWindow(h, 9)   # SW_RESTORE
                except Exception:
                    pass
                return
            win = webview.create_window(
                TUTORIAL_TITLE, str(TUTORIAL_UI), js_api=self.api or Api(self), width=TUTORIAL_SIZE[0],
                height=TUTORIAL_SIZE[1], frameless=True, on_top=False, resizable=False, hidden=True,
                background_color="#2b2b2b", easy_drag=False, focus=True,
            )
            self.tutorial = win
        threading.Thread(target=self._place_tutorial, args=(win,), daemon=True).start()

    def _tutorial_closed(self, *_):
        """Every way of closing (buttons, Alt+F4, PhotoCraft closing) counts as seen."""
        self.tutorial = None
        _save_settings(tutorial_done=True)

    def _place_tutorial(self, win):
        try:
            try:
                win.events.closed += self._tutorial_closed
                win.events.loaded.wait(15)
            except Exception:
                pass
            try:
                h = int(win.native.Handle.ToInt64())
            except Exception:
                h = user32.FindWindowW(None, TUTORIAL_TITLE)
            if not h:
                return
            owner = photocraft_hwnd()
            if owner:
                user32.SetWindowLongPtrW(h, GWLP_HWNDPARENT, owner)
            pref = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(h, 33, ctypes.byref(pref), 4)
            r, me = W.RECT(), W.RECT()
            if owner and user32.GetWindowRect(owner, ctypes.byref(r)):
                user32.GetWindowRect(h, ctypes.byref(me))
                x, y = centered((r.left, r.top, r.right, r.bottom), (me.right - me.left, me.bottom - me.top))
                user32.SetWindowPos(h, None, x, y, 0, 0, SWP_NOSIZE | SWP_NOZORDER)
            user32.ShowWindow(h, 5)   # SW_SHOW
        except Exception:
            log.exception("tutorial window")

    # ---- update check ----------------------------------------------------------
    def check_update_once(self):
        rel = update.latest_release()
        if rel and update.is_newer(rel["version"], __version__):
            self.update_info = {"version": rel["version"], "title": rel["title"]}
            self.pushed = None

    def update_loop(self):
        while True:
            try:
                self.check_update_once()
            except Exception:
                log.exception("update check")
            time.sleep(24 * 3600)

    # ---- running actions ------------------------------------------------------
    def _progress(self, frac, label):
        if not self.busy:  # a late progress message would leave the bar stuck on "busy"
            return
        payload = {"mode": "busy", "progress": frac, "label": label}
        self.pushed = payload  # the display now shows this: the next tick must push the real state
        self.js(payload)

    def _message(self, text, error=False):
        self.message_until = time.time() + 3.5
        self.pushed = None
        self.js({"mode": "message", "message": text, "error": error})

    def run_action(self, fn, *args, needs_comfy: bool = True, **kw):
        with self.lock:
            if self.busy:
                return
            self.busy = True
        self.js({"mode": "busy", "progress": 0, "label": "Démarrage de l'IA…" if needs_comfy else "…"})

        def work():
            try:
                if needs_comfy:
                    self.comfy.ensure_running()
                r: ActionResult = fn(*args, progress=self._progress, **kw)
                if r.session:
                    self.session = r.session
                    if r.session not in self.sessions:
                        self.sessions.append(r.session)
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
            if not a.shown and a._hwnd():   # resizing must not reveal a bar that is meant to be hidden
                user32.ShowWindow(a._hwnd(), SW_HIDE)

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

    def generate_background(self, text):
        self._app.session_text = text.strip()
        self._app.run_action(self._app.actions.generate_background, text, self._app.variants)

    def harmonize(self, opts):
        o = dict(opts or {})
        a = self._app
        a.run_action(a.actions.harmonize, o.get("direction", "subject"),
                     density=bool(o.get("density", True)), definition=bool(o.get("definition", True)),
                     wb=bool(o.get("wb", True)), saturation=bool(o.get("saturation", True)),
                     strength=float(o.get("strength", 0.7)), use_ai=bool(o.get("ai", False)), n=a.variants,
                     output=str(o.get("output", "layers")),
                     needs_comfy=bool(o.get("ai", False)))

    def remove_object(self):
        self._app.session_text = ""
        self._app.run_action(self._app.actions.remove_object, self._app.variants)

    def generative_fill(self, text):
        self._app.session_text = text.strip()
        self._app.run_action(self._app.actions.generative_fill, text, self._app.variants)

    def generative_expand(self, text):
        if not self._app.state:
            return
        self._app.session_text = text.strip()
        self._app.run_action(self._app.actions.generative_expand, text, self._app.variants, from_crop=True)

    def expand_preset(self, name, text=""):
        if not self._app.state:
            return
        self._app.session_text = (text or "").strip()
        # the plan is built in the worker, from the document actually being expanded
        self._app.run_action(self._app.actions.generative_expand, text or "", self._app.variants, preset=name)

    def regenerate(self, text):
        a = self._app
        s = a.session
        if not s:
            return
        text = (text or "").strip()
        # same prompt (or empty field) = more variants; a new prompt = new variants from that prompt,
        # on the same layer and area (fill, expansion or generated image alike)
        new_prompt = text if text and text != a.session_text else None
        if new_prompt is not None:
            a.session_text = new_prompt

        def more(progress=None):
            a.actions.more(s, a.variants, progress, text=new_prompt)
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
        a.run_action(show, needs_comfy=False)  # variants are already in memory

    def close_result(self):
        """Hide the variants; they come back when their layer is selected again."""
        a = self._app
        s = a.session
        if s is not None:
            a.dismissed = s.layer_id
        a.session = None
        a.pushed = None

    def cancel(self):
        """Interrupt the running job; one that ignores it (a single long GPU call that spilled into shared
        memory) is ended by restarting ComfyUI after a short grace."""
        a = self._app
        a.comfy.interrupt()

        def watchdog():
            end = time.time() + a.cancel_grace
            while time.time() < end:
                if not a.busy:
                    return
                time.sleep(0.25)
            if a.busy and not getattr(a.comfy, "owned", True):
                a._message("ComfyUI Desktop ne répond pas : redémarrez-le depuis Comfy Desktop", error=True)
            elif a.busy:
                a._message("Arrêt forcé : relance de ComfyUI…")
                try:
                    a.comfy.restart()
                except Exception as e:
                    a._message(str(e)[:120], error=True)
        threading.Thread(target=watchdog, daemon=True).start()

    def inverse(self):
        self._safe("select.inverse")

    def deselect(self):
        self._safe("select.deselect")

    def _safe(self, command):
        if self._app.busy:  # never interleave with a running action's PhotoCraft edits
            return
        try:
            self._app.work_pc.run(command, {})
        except Exception as e:
            self._app._message(str(e)[:100], error=True)

    # settings
    def set_variations(self, n):
        self._app.variants = max(1, min(4, int(n)))
        _save_settings(variants=self._app.variants)

    def set_hair_refine(self, on):
        self._app.actions.hair_refine = bool(on)

    def set_cutout_as_mask(self, on):
        self._app.actions.cutout_as_mask = bool(on)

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

    def show_tutorial(self):
        self._app.open_tutorial()

    def tutorial_done(self):
        """Closing the tutorial (end or "Passer") counts as seen."""
        a = self._app
        _save_settings(tutorial_done=True)
        win, a.tutorial = a.tutorial, None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass   # already closed

    def update_now(self):
        """Download the latest installer and run it (/UPDATE); the bar closes, the installer relaunches it."""
        a = self._app

        def go(progress=None):
            try:
                update.start_update(PATHS, progress=progress)
            except update.UpdateError as e:
                return ActionResult(False, str(e))
            if a.window:
                a.window.destroy()
            return ActionResult(True)
        a.run_action(go, needs_comfy=False)


SETTINGS = PATHS.bridge / "craftbar_settings.json"


def _load_settings() -> dict:
    try:
        return json.loads(Path(SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_settings(**values):
    data = _load_settings()
    data.update(values)
    try:
        Path(SETTINGS).write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass   # a setting that cannot be saved only lasts for this run


def ensure_console_streams(log_path):
    """pythonw has no console (sys.stderr is None): send prints and tracebacks to a log file,
    otherwise the first traceback.print_exc() raises and silently kills the poll thread."""
    import sys
    if sys.stderr is None or sys.stdout is None:
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        stream = open(log_path, "a", encoding="utf-8", buffering=1)
        if sys.stderr is None:
            sys.stderr = stream
        if sys.stdout is None:
            sys.stdout = stream


def main():
    ensure_console_streams(PATHS.logs / "craftbar.err")
    if os.environ.get("CRAFTBAR_DEBUG"):
        logging.basicConfig(level=logging.DEBUG, filename=str(PATHS.logs / "craftbar.log"))
    app = App()
    api = Api(app)
    app.api = api
    app.window = webview.create_window(
        "CraftBar", str(UI), js_api=api, width=BAR_SIZE[0], height=BAR_SIZE[1],
        frameless=True, on_top=False, transparent=False, resizable=False, hidden=True, min_size=(100, 40),
        background_color="#2b2b2b", easy_drag=False, focus=True,
    )
    def start_comfy():
        try:
            app.comfy.ensure_running(timeout=180)
        except Exception as e:   # the first action will say it again
            app._message(str(e)[:120], error=True)
            return
        msg = app.comfy.check_compat()
        if msg:
            app._message(msg, error=True)

    def watch_desktop():
        """ComfyUI Desktop opened meanwhile: the bar switches to its server (one ComfyUI at a time)."""
        while True:
            time.sleep(15)
            try:
                if not app.busy and app.comfy.adopt_desktop_if_open():
                    app._message("ComfyUI Desktop est ouvert : CraftBar l'utilise")
            except Exception:
                traceback.print_exc()

    threading.Thread(target=start_comfy, daemon=True).start()
    if app.comfy.settings.mode == "desktop":
        threading.Thread(target=watch_desktop, daemon=True).start()

    def start_threads():
        try:
            app.tray = Tray(app)
            app.tray.start()
        except Exception:   # the bar works without its tray icon
            traceback.print_exc()
        threading.Thread(target=app.poll_loop, daemon=True).start()
        if not update.is_dev_checkout(REPO):
            threading.Thread(target=app.update_loop, daemon=True).start()
    webview.start(start_threads)
    tray = getattr(app, "tray", None)
    if tray is not None and tray.icon is not None:
        tray.icon.stop()   # no ghost icon left next to the clock


if __name__ == "__main__":
    main()
