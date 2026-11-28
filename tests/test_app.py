from assistant.app import App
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
    app.poll_pc = _poll(lambda: _st([1, 2]))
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
