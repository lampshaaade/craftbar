from assistant.app import App
from assistant.pc import DocState


def _st(layers):
    return DocState(index=0, width=100, height=100, has_selection=False, selection_bounds=None, active_layer=1,
                    layer_ids=layers, canvas_area=None, image_rect=None, foreground=True, tool=None,
                    crop_rect=None, crop_angle=0.0, task_bar_rect=None)


class Session:
    doc = 0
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
