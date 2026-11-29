from assistant.app import Api, App
from assistant.pc import DocState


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
    from assistant.pc import PhotoCraftUnavailable
    app = App()
    app.session = Session()

    def boom():
        raise PhotoCraftUnavailable("x")
    app.poll_pc = _poll(boom)
    app.poll_once()
    assert app.session is None


def test_message_when_photocraft_in_front_but_channel_down(monkeypatch):
    from assistant.pc import PhotoCraftUnavailable
    import assistant.app as appmod
    app = App()
    pushed = []
    app.js = pushed.append

    def boom():
        raise PhotoCraftUnavailable("PhotoCraft n'est pas joignable (lancez « PhotoCraft IA.bat »)")
    app.poll_pc = _poll(boom)
    monkeypatch.setattr(appmod, "photocraft_in_front", lambda: True)
    app.poll_once()
    assert pushed and pushed[-1]["mode"] == "message" and "PhotoCraft IA.bat" in pushed[-1]["message"]


def test_pythonw_without_console_gets_a_log_file(monkeypatch, tmp_path):
    """Under pythonw sys.stderr is None: traceback.print_exc() would raise and kill the poll thread."""
    import sys
    import assistant.app as appmod
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "stdout", None)
    appmod.ensure_console_streams(tmp_path / "barre.log")
    import traceback
    try:
        raise ValueError("boom")
    except ValueError:
        traceback.print_exc()
    sys.stderr.flush()
    assert "boom" in (tmp_path / "barre.log").read_text(encoding="utf-8")


def test_late_progress_after_the_action_ended_is_ignored():
    """A progress message delivered after the end would leave the bar stuck on 'busy 3/3'."""
    app = App()
    sent = []
    app.js = sent.append
    app.busy = False
    app._progress(1.0, "Arrière-plan 3/3")
    assert sent == []


def test_bar_state_is_resent_periodically_so_a_stale_display_recovers(monkeypatch):
    import assistant.app as appmod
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
    from assistant.actions import ActionResult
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


def test_a_window_shown_behind_the_apps_back_is_hidden_again(monkeypatch):
    """Resizing the hidden bar can show it again without the app knowing: the bar then stayed frozen
    on its last display (e.g. 'Extension 3/3'). The window's real visibility decides."""
    import assistant.app as appmod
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
    import assistant.app as appmod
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
    import assistant.app as appmod
    monkeypatch.setattr(appmod, "SETTINGS", tmp_path / "barre.json")
    app = App()
    assert app.variants == 3                     # first launch: default
    Api(app).set_variations(1)
    assert App().variants == 1                   # next launch: the user's choice


class FinishSession(Session):
    def __init__(self):
        self.needs_finish = True
        self.finalized = []

    def finalize(self, on_progress=None, keep_selected=None):
        self.finalized.append(keep_selected)
        self.needs_finish = False


def _run_now(app):
    ran = []

    def run_action(fn, *a, needs_comfy=True, **kw):
        ran.append(fn)
        fn(progress=None)
    app.run_action = run_action
    return ran


def test_leaving_a_generated_background_finishes_the_kept_variant():
    app = App()
    s = FinishSession()
    app.sessions = [s]
    app.session = s
    ran = _run_now(app)
    st = _st([1, 2])
    st.active_layer = 1                          # the user selected another layer
    app.poll_pc = _poll(lambda: st)
    app.tick()
    assert s.finalized == [1] and len(ran) == 1


def test_browsing_the_variants_does_not_finish_them():
    app = App()
    s = FinishSession()
    app.sessions = [s]
    app.session = s
    _run_now(app)
    st = _st([1, 2])
    st.active_layer = 2                          # the generated layer is still selected
    app.poll_pc = _poll(lambda: st)
    app.tick()
    assert s.finalized == []


def test_closing_the_variants_finishes_the_kept_one():
    app = App()
    s = FinishSession()
    app.sessions = [s]
    app.session = s
    _run_now(app)
    Api(app).close_result()
    assert s.finalized == [None]


def test_variants_stay_closed_after_the_finishing_swap():
    app = App()
    s = FinishSession()

    def finalize(on_progress=None, keep_selected=None):
        s.finalized.append(keep_selected)
        s.needs_finish = False
        s.layer_id = 9                           # the finished layer replaced the old one
    s.finalize = finalize
    app.sessions = [s]
    app.session = s
    _run_now(app)
    Api(app).close_result()
    st = _st([1, 9])
    st.active_layer = 9                          # the finished layer is now selected
    app.poll_pc = _poll(lambda: st)
    app.tick()
    assert app.session is None                   # ✕ meant closed: the variants do not pop back
