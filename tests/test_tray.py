from craftbar import tray


class FakeComfy:
    def __init__(self):
        self.calls = []

    def stop(self, **kw):
        self.calls.append("stop")

    def restart(self, **kw):
        self.calls.append("restart")


class FakeApp:
    def __init__(self):
        self.comfy = FakeComfy()
        self.window = None
        self.messages = []

    def _message(self, text, error=False):
        self.messages.append(text)


def _tray():
    app, launched, exits = FakeApp(), [], []
    t = tray.Tray(app, popen=lambda cmd, **kw: launched.append(cmd), exit=exits.append, background=lambda f: f())
    return t, app, launched, exits


def test_menu_offers_the_four_actions():
    t, *_ = _tray()
    assert [label for label, _ in t.items()] == ["Relancer ComfyUI", "Relancer la barre", "Relancer les deux",
                                                  "Tout quitter"]


def test_restart_comfyui_keeps_the_bar():
    t, app, launched, exits = _tray()
    t.restart_comfy()
    assert app.comfy.calls == ["restart"] and not launched and not exits


def test_restart_bar_starts_a_new_bar_then_quits_this_one():
    t, app, launched, exits = _tray()
    t.restart_bar()
    assert app.comfy.calls == []                       # ComfyUI keeps running for the new bar
    assert launched and launched[0][-2:] == ["-m", "craftbar.launch"]
    assert exits == [0]


def test_restart_both_stops_comfyui_first():
    t, app, launched, exits = _tray()
    t.restart_all()
    assert app.comfy.calls == ["stop"] and launched and exits == [0]


def test_quit_all_stops_comfyui_and_the_bar_but_not_photocraft():
    t, app, launched, exits = _tray()
    t.quit_all()
    assert app.comfy.calls == ["stop"] and not launched and exits == [0]


def test_icon_image_is_square_rgba():
    im = tray.icon_image(64)
    assert im.size == (64, 64) and im.mode == "RGBA"
