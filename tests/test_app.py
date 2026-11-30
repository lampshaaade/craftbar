import pytest

from craftbar.app import Api, App
from craftbar.pc import DocState


@pytest.fixture(autouse=True)
def _tutorial_seen(tmp_path, monkeypatch):
    """Tests never touch the user's settings and never open the tutorial unless they ask for it."""
    import craftbar.app as appmod
    path = tmp_path / "craftbar_settings.json"
    path.write_text('{"tutorial_done": true}', encoding="utf-8")
    monkeypatch.setattr(appmod, "SETTINGS", path)


def _st(layers):
    return DocState(index=0, width=100, height=100, has_selection=False, selection_bounds=None, active_layer=1,
                    layer_ids=layers, canvas_area=None, image_rect=None, foreground=True, tool=None,
                    crop_rect=None, crop_angle=0.0, task_bar_rect=None)


class Session:
    doc = 0
    anchors = [1]
    layer_id = 2
    index = 0
    count = 3


class StalePoll:
    """Returns a state read mid-swap (old layer already gone, new one not listed yet);
    the variation change finishes while that read is in flight."""

    def __init__(self, app):
        self.app = app

    def state(self):
        self.app.session.layer_id = 5      # the swap completes...
        self.app.busy = False              # ...and the action ends
        return _st([1])                    # but this read predates the new layer


def test_session_survives_a_state_read_taken_during_a_variation_swap():
    app = App()
    app.session = Session()
    app.busy = True
    app.poll_pc = StalePoll(app)
    app.tick()
    assert app.session is not None


def test_session_dropped_when_layer_deleted_by_user():
    app = App()
    app.session = Session()
    app.poll_pc = type("P", (), {"state": lambda self: _st([1])})()
    app.tick()
    assert app.session is None


def _poll(state_fn):
    return type("P", (), {"state": lambda self: state_fn()})()


def test_session_kept_while_user_looks_at_another_document():
    app = App()
    app.session = Session()
    app.poll_pc = _poll(lambda: _st([10, 11]))   # another document is active
    app.tick()
    assert app.session is not None


def test_result_mode_back_on_the_session_document_even_if_its_index_changed():
    app = App()
    s = Session()
    s.doc = 3                                     # stale index (a tab before it was closed)
    app.session = s
    pushed = []
    app.js = pushed.append
    app.poll_pc = _poll(lambda: _st_active([1, 2], active=2))   # the generated layer 2 is selected
    app.tick()
    assert pushed and pushed[-1]["mode"] == "result"


def test_session_dropped_when_photocraft_connection_is_lost():
    from craftbar.pc import PhotoCraftUnavailable
    app = App()
    app.session = Session()

    def boom():
        raise PhotoCraftUnavailable("x")
    app.poll_pc = _poll(boom)
    app.poll_once()
    assert app.session is None


def test_message_when_photocraft_in_front_but_channel_down(monkeypatch):
    from craftbar.pc import PhotoCraftUnavailable
    import craftbar.app as appmod
    app = App()
    pushed = []
    app.js = pushed.append

    def boom():
        raise PhotoCraftUnavailable("PhotoCraft n'est pas joignable (lancez « PhotoCraft CraftBar.bat »)")
    app.poll_pc = _poll(boom)
    monkeypatch.setattr(appmod, "photocraft_in_front", lambda: True)
    app.poll_once()
    assert pushed and pushed[-1]["mode"] == "message" and "PhotoCraft CraftBar.bat" in pushed[-1]["message"]


def test_pythonw_without_console_gets_a_log_file(monkeypatch, tmp_path):
    """Under pythonw sys.stderr is None: traceback.print_exc() would raise and kill the poll thread."""
    import sys
    import craftbar.app as appmod
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "stdout", None)
    appmod.ensure_console_streams(tmp_path / "craftbar.log")
    import traceback
    try:
        raise ValueError("boom")
    except ValueError:
        traceback.print_exc()
    sys.stderr.flush()
    assert "boom" in (tmp_path / "craftbar.log").read_text(encoding="utf-8")


def test_late_progress_after_the_action_ended_is_ignored():
    """A progress message delivered after the end would leave the bar stuck on 'busy 3/3'."""
    app = App()
    sent = []
    app.js = sent.append
    app.busy = False
    app._progress(1.0, "Arrière-plan 3/3")
    assert sent == []


def test_bar_state_is_resent_periodically_so_a_stale_display_recovers(monkeypatch):
    import craftbar.app as appmod
    app = App()
    sent = []
    app.js = sent.append
    s = Session()
    app.session = s
    app.poll_pc = _poll(lambda: _st_active([1, 2], active=2))   # the generated layer 2 is selected
    now = [1000.0]
    monkeypatch.setattr(appmod.time, "time", lambda: now[0])
    app.tick()
    app.tick()
    assert len([p for p in sent if p.get("mode") == "result"]) == 1     # not re-sent at every tick…
    now[0] += 2.5
    app.tick()
    assert len([p for p in sent if p.get("mode") == "result"]) == 2     # …but re-sent after 2 s


def test_any_message_sent_marks_the_display_as_changed():
    """A busy/progress message replaces what the bar shows: the next tick must push the real state."""
    app = App()
    sent = []
    app.js = sent.append
    app.session = Session()
    app.poll_pc = _poll(lambda: _st_active([1, 2], active=2))   # the generated layer 2 is selected
    app.tick()
    app.busy = True
    app._progress(1.0, "Arrière-plan 3/3")
    app.busy = False
    app.busy_until = 0
    app.tick()
    assert sent[-1].get("mode") == "result"


# ---- coming back to the variants of an earlier generated layer ----------------------------
def _st_active(layers, active):
    st = _st(layers)
    st.active_layer = active
    return st


class S2(Session):
    def __init__(self, layer_id, anchors=(1,)):
        self.layer_id, self.anchors, self.index, self.count, self.doc = layer_id, list(anchors), 0, 3, 0


def test_selecting_a_generated_layer_brings_its_variants_back():
    app = App()
    sent = []
    app.js = sent.append
    old = S2(5)
    app.sessions = [old]
    app.session = None
    app.poll_pc = _poll(lambda: _st_active([1, 5], active=5))
    app.tick()
    assert app.session is old
    assert sent[-1] == {"mode": "result", "index": 0, "count": 3}


def test_closing_hides_the_variants_until_the_layer_is_selected_again():
    app = App()
    sent = []
    app.js = sent.append
    s = S2(5)
    app.sessions = [s]
    app.session = s
    active = [5]
    app.poll_pc = _poll(lambda: _st_active([1, 5], active=active[0]))
    app.tick()
    Api(app).close_result()
    app.tick()
    assert app.session is None                        # ✕ closes it, even though the layer is still selected
    active[0] = 1
    app.tick()
    active[0] = 5
    app.tick()
    assert app.session is s                            # selecting it again reopens it
    assert s in app.sessions


def test_a_new_result_does_not_forget_the_earlier_ones():
    from craftbar.actions import ActionResult
    app = App()
    a, b = S2(5), S2(9)
    for s in (a, b):
        app.run_action(lambda progress=None, s=s: ActionResult(True, "", s), needs_comfy=False)
        while app.busy:
            import time
            time.sleep(0.01)
    assert app.session is b and a in app.sessions and b in app.sessions
    app.js = lambda p: None
    app.poll_pc = _poll(lambda: _st_active([1, 5, 9], active=5))
    app.tick()
    assert app.session is a


def test_variants_only_show_while_their_layer_is_selected():
    app = App()
    sent = []
    app.js = sent.append
    s = S2(5)
    app.sessions = [s]
    app.session = s
    app.poll_pc = _poll(lambda: _st_active([1, 5], active=1))      # the subject is selected, not layer 5
    app.tick()
    assert sent[-1]["mode"] != "result"
    assert s in app.sessions                                        # kept for later


class FakeUser32:
    def __init__(self, visible):
        self.visible = visible
        self.calls = []

    def IsWindowVisible(self, h):
        return self.visible

    def ShowWindow(self, h, cmd):
        self.calls.append(cmd)
        self.visible = cmd != 0

    def SetWindowPos(self, *a):
        pass

    def SetWindowLongPtrW(self, *a):
        return 0

    def GetWindowRect(self, h, rect):
        pass


def test_a_window_shown_behind_the_apps_back_is_hidden_again(monkeypatch):
    """Resizing the hidden bar can show it again without the app knowing: the bar then stayed frozen
    on its last display (e.g. 'Extension 3/3'). The window's real visibility decides."""
    import craftbar.app as appmod
    fake = FakeUser32(visible=True)
    monkeypatch.setattr(appmod, "user32", fake)
    app = App()
    app.hwnd = 1
    app.shown = False                           # the app believes it hid the bar
    st = _st([1])
    st.foreground = False                       # PhotoCraft is not in front: the bar must be hidden
    app.poll_pc = _poll(lambda: st)
    app.tick()
    assert fake.visible is False


def test_resize_does_not_reveal_a_hidden_bar(monkeypatch):
    import craftbar.app as appmod
    fake = FakeUser32(visible=False)
    monkeypatch.setattr(appmod, "user32", fake)
    app = App()
    app.hwnd = 1
    app.shown = False

    class Win:
        def resize(self, w, h):
            fake.visible = True                 # what pywebview's resize does to a hidden window
    app.window = Win()
    Api(app).resize(300, 48)
    assert fake.visible is False


def test_variant_count_is_remembered_between_launches(tmp_path, monkeypatch):
    import craftbar.app as appmod
    monkeypatch.setattr(appmod, "SETTINGS", tmp_path / "barre.json")
    app = App()
    assert app.variants == 3                     # first launch: default
    Api(app).set_variations(1)
    assert App().variants == 1                   # next launch: the user's choice



def test_the_bar_belongs_to_photocraft_window(monkeypatch):
    """Owned by PhotoCraft's window, the bar follows it (above it, minimised with it, under other apps)
    instead of floating over all of Windows."""
    import craftbar.app as appmod
    fake = FakeUser32(visible=False)
    owners = []
    fake.SetWindowLongPtrW = lambda h, idx, val: owners.append((h, idx, val)) or 0
    monkeypatch.setattr(appmod, "user32", fake)
    monkeypatch.setattr(appmod, "photocraft_hwnd", lambda: 777)
    app = App()
    app.hwnd = 1
    app.poll_pc = _poll(lambda: _st([1]))
    app.tick()
    app.tick()
    assert owners == [(1, -8, 777)]                  # GWLP_HWNDPARENT = owner, set once


# ---- update notice ----------------------------------------------------------------------------
def test_app_pushes_the_update_notice():
    app = App()
    sent = []
    app.js = sent.append
    app.update_info = {"version": "0.2.0", "title": "x"}
    app.poll_pc = _poll(lambda: _st([1]))
    app.tick()
    assert sent[-1]["update"] == {"version": "0.2.0", "title": "x"}


def test_no_update_key_without_a_known_update():
    app = App()
    sent = []
    app.js = sent.append
    app.poll_pc = _poll(lambda: _st([1]))
    app.tick()
    assert "update" not in sent[-1]


def test_check_update_once_stores_a_newer_release(monkeypatch):
    import craftbar.app as appmod
    monkeypatch.setattr(appmod.update, "latest_release", lambda: {"version": "9.9.9", "title": "t", "url": "u"})
    app = App()
    app.check_update_once()
    assert app.update_info == {"version": "9.9.9", "title": "t"}
    monkeypatch.setattr(appmod.update, "latest_release", lambda: {"version": "0.0.1", "title": "t", "url": "u"})
    app.update_info = None
    app.check_update_once()
    assert app.update_info is None


def test_update_now_closes_the_bar_after_launching(monkeypatch):
    import craftbar.app as appmod
    app = App()
    calls = []
    monkeypatch.setattr(appmod.update, "start_update", lambda paths, progress=None: calls.append("go") or True)
    closed = []
    app.window = type("W", (), {"destroy": lambda self: closed.append(1)})()
    app.run_action = lambda fn, *a, **k: fn(progress=lambda f, l: None)
    Api(app).update_now()
    assert calls == ["go"] and closed == [1]


def test_update_now_failure_keeps_the_bar(monkeypatch):
    import craftbar.app as appmod
    app = App()

    def fail(paths, progress=None):
        raise appmod.update.UpdateError("Téléchargement impossible")
    monkeypatch.setattr(appmod.update, "start_update", fail)
    closed = []
    app.window = type("W", (), {"destroy": lambda self: closed.append(1)})()
    out = []
    app.run_action = lambda fn, *a, **k: out.append(fn(progress=lambda f, l: None))
    Api(app).update_now()
    assert closed == [] and out[0].ok is False and "Téléchargement" in out[0].message_fr


# ---- first-launch tutorial ---------------------------------------------------------------------
def _count_tutorial(app, monkeypatch):
    calls = []
    monkeypatch.setattr(app, "open_tutorial", lambda: calls.append(1))
    return calls


def _fresh_settings(tmp_path, monkeypatch):
    import craftbar.app as appmod
    path = tmp_path / "first_run.json"          # no tutorial_done: a first launch
    monkeypatch.setattr(appmod, "SETTINGS", path)
    return path


def test_tutorial_opens_once_on_first_launch(tmp_path, monkeypatch):
    _fresh_settings(tmp_path, monkeypatch)
    app = App()
    calls = _count_tutorial(app, monkeypatch)
    app.poll_pc = _poll(lambda: _st([1]))
    app.tick()
    app.tick()
    assert calls == [1]


def test_tutorial_waits_for_photocraft_in_front(tmp_path, monkeypatch):
    _fresh_settings(tmp_path, monkeypatch)
    app = App()
    calls = _count_tutorial(app, monkeypatch)

    def behind():
        st = _st([1])
        st.foreground = False
        return st
    app.poll_pc = _poll(behind)
    app.tick()
    app.tick()
    assert calls == []
    app.poll_pc = _poll(lambda: _st([1]))
    app.tick()
    assert calls == [1]


def test_tutorial_not_shown_again_once_done(tmp_path, monkeypatch):
    path = _fresh_settings(tmp_path, monkeypatch)
    path.write_text('{"tutorial_done": true}', encoding="utf-8")
    app = App()
    calls = _count_tutorial(app, monkeypatch)
    app.poll_pc = _poll(lambda: _st([1]))
    app.tick()
    assert calls == []


def test_menu_reopens_the_tutorial(monkeypatch):
    app = App()                                  # tutorial_done is already saved (fixture)
    calls = _count_tutorial(app, monkeypatch)
    Api(app).show_tutorial()
    assert calls == [1]


def test_tutorial_done_is_saved_and_closes_the_window(monkeypatch):
    import craftbar.app as appmod
    app = App()
    appmod._save_settings(tutorial_done=False)
    closed = []
    app.tutorial = type("W", (), {"destroy": lambda self: closed.append(1)})()
    Api(app).tutorial_done()
    assert appmod._load_settings()["tutorial_done"] is True and closed == [1]


def test_only_one_tutorial_window_at_a_time(monkeypatch):
    import craftbar.app as appmod
    app = App()
    made = []
    monkeypatch.setattr(appmod.webview, "create_window", lambda *a, **k: made.append(a) or object())
    monkeypatch.setattr(appmod.threading, "Thread", lambda *a, **k: type("T", (), {"start": lambda self: None})())
    app.open_tutorial()
    app.open_tutorial()
    assert len(made) == 1 and made[0][0] == "CraftBar · Tutoriel"


def test_centred_on_the_owner_window():
    import craftbar.app as appmod
    assert appmod.centered((100, 100, 1100, 900), (560, 440)) == (320, 280)


def test_closing_the_tutorial_window_any_way_counts_as_seen(monkeypatch):
    """Alt+F4 or PhotoCraft closing destroys the window without the page's JS: the closed event saves it."""
    import craftbar.app as appmod
    appmod._save_settings(tutorial_done=False)

    class Ev:
        def __init__(self):
            self.handlers = []

        def __iadd__(self, h):
            self.handlers.append(h)
            return self
    win = type("W", (), {})()
    win.events = type("E", (), {"closed": Ev(), "loaded": type("L", (), {"wait": lambda self, t: True})()})()
    monkeypatch.setattr(appmod, "user32", FakeUser32(visible=False))
    app = App()
    app.tutorial = win
    app._place_tutorial(win)
    for h in win.events.closed.handlers:
        h()
    assert appmod._load_settings()["tutorial_done"] is True and app.tutorial is None
    Api(app).tutorial_done()                      # idempotent after the closed event
    assert appmod._load_settings()["tutorial_done"] is True


class StuckComfy:
    """A job that ignores /interrupt (one long GPU call): only a restart ends it."""

    def __init__(self, app):
        self.app, self.calls = app, []

    def interrupt(self):
        self.calls.append("interrupt")

    def restart(self, timeout=180):
        self.calls.append("restart")
        self.app.busy = False   # the killed job's action ends


class PoliteComfy(StuckComfy):
    def interrupt(self):
        self.calls.append("interrupt")
        self.app.busy = False


def _wait(pred, t=3.0):
    import time
    end = time.time() + t
    while time.time() < end and not pred():
        time.sleep(0.02)


def test_cancel_restarts_comfyui_when_the_job_ignores_the_interrupt():
    app = App()
    app.comfy, app.busy, app.cancel_grace = StuckComfy(app), True, 0.2
    Api(app).cancel()
    _wait(lambda: "restart" in app.comfy.calls)
    assert app.comfy.calls == ["interrupt", "restart"]


def test_cancel_does_not_restart_when_the_job_stops():
    import time
    app = App()
    app.comfy, app.busy, app.cancel_grace = PoliteComfy(app), True, 0.2
    Api(app).cancel()
    time.sleep(0.5)
    assert app.comfy.calls == ["interrupt"]


def test_bar_style_has_no_taskbar_button():
    from craftbar.app import WS_EX_APPWINDOW, WS_EX_TOOLWINDOW, without_taskbar_button
    ex = without_taskbar_button(WS_EX_APPWINDOW | 0x100)
    assert ex & WS_EX_TOOLWINDOW and not ex & WS_EX_APPWINDOW and ex & 0x100


def test_cancel_on_desktop_server_only_warns():
    app = App()
    app.comfy, app.busy, app.cancel_grace = StuckComfy(app), True, 0.2
    app.comfy.owned = False
    messages = []
    app._message = lambda text, error=False: messages.append(text)
    Api(app).cancel()
    _wait(lambda: messages)
    assert app.comfy.calls == ["interrupt"]
    assert any("Comfy Desktop" in m for m in messages)
