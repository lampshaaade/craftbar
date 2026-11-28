from assistant.controller import BAR_SIZE, layout
from assistant.pc import DocState


def _st(**kw):
    base = dict(index=0, width=1600, height=1200, has_selection=False, selection_bounds=None, active_layer=1,
                layer_ids=[1], canvas_area=(100, 100, 1100, 900), image_rect=(200, 150, 1000, 750),
                foreground=True, tool="Lasso", crop_rect=None, crop_angle=0.0, task_bar_rect=None)
    base.update(kw)
    return DocState(**base)


def test_hidden_without_document():
    assert layout(None, bar_focused=False).visible is False


def test_hidden_when_photocraft_not_in_front():
    assert layout(_st(foreground=False), bar_focused=False).visible is False


def test_visible_when_bar_itself_has_focus():
    assert layout(_st(foreground=False), bar_focused=True).visible is True


def test_idle_without_selection():
    l = layout(_st(), bar_focused=False)
    assert l.mode == "idle" and l.pos is not None


def test_selection_mode_under_selection():
    l = layout(_st(has_selection=True, selection_bounds=(400, 400, 800, 600)), bar_focused=False)
    assert l.mode == "selection"
    assert l.pos[1] == 450 + 11


def test_expand_mode_beside_crop_bar():
    l = layout(_st(tool="Crop", crop_rect=[-200, 0, 1600, 1200], task_bar_rect=[300, 800, 700, 840]),
               bar_focused=False)
    assert l.mode == "expand"
    assert l.pos == (708, 800 + (40 - BAR_SIZE[1]) // 2)


def test_crop_inside_image_is_not_expand():
    l = layout(_st(tool="Crop", crop_rect=[10, 10, 1500, 1100]), bar_focused=False)
    assert l.mode == "idle"


def test_busy_and_result_win():
    s = _st(has_selection=True, selection_bounds=(0, 0, 10, 10))
    assert layout(s, bar_focused=False, busy=True).mode == "busy"
    assert layout(s, bar_focused=False, result=True).mode == "result"


def test_pinned_position_kept():
    l = layout(_st(), bar_focused=False, pinned_at=(42, 43))
    assert l.pos == (42, 43)


def test_no_geometry_falls_back_to_none_pos():
    l = layout(_st(canvas_area=None, image_rect=None), bar_focused=False)
    assert l.visible and l.pos is None


def test_expand_mode_when_crop_pending_without_frame_rect():
    """PhotoCraft 0.23.1 does not report crop_rect: a pending crop (Crop tool + its task bar) is enough."""
    l = layout(_st(tool="Crop", crop_rect=None, task_bar_rect=[300, 800, 700, 840]), bar_focused=False)
    assert l.mode == "expand"
    assert l.pos[0] == 708


def test_crop_tool_without_task_bar_is_idle():
    assert layout(_st(tool="Crop", crop_rect=None, task_bar_rect=None), bar_focused=False).mode == "idle"
