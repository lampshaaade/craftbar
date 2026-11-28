"""Pure decision: which mode the bar shows and where it goes, from PhotoCraft's state."""
from __future__ import annotations

from dataclasses import dataclass

from .geometry import bar_beside, bar_position, expand_plan
from .pc import DocState

BAR_SIZE = (720, 52)


@dataclass
class Layout:
    visible: bool
    mode: str = "idle"          # idle | selection | expand | busy | result
    pos: tuple | None = None    # screen (x, y); None = leave where it is


def _is_crop(tool) -> bool:
    return bool(tool) and "crop" in str(tool).lower()


def layout(st: DocState | None, bar_focused: bool, busy: bool = False, result: bool = False,
           pinned_at: tuple | None = None) -> Layout:
    if st is None or not (st.foreground or bar_focused):
        return Layout(False)
    if _is_crop(st.tool) and st.crop_rect:
        crop_expands = expand_plan((st.width, st.height), st.crop_rect) is not None
    else:  # no frame rect reported (PhotoCraft 0.23.1): a pending crop shows its task bar
        crop_expands = _is_crop(st.tool) and bool(st.task_bar_rect)
    if busy:
        mode = "busy"
    elif result:
        mode = "result"
    elif crop_expands:
        mode = "expand"
    elif st.has_selection:
        mode = "selection"
    else:
        mode = "idle"

    if pinned_at:
        return Layout(True, mode, tuple(pinned_at))
    if mode == "expand" and st.task_bar_rect:
        return Layout(True, mode, bar_beside(st.task_bar_rect, BAR_SIZE))
    if st.canvas_area and st.image_rect:
        sel = st.selection_bounds if st.has_selection else None
        return Layout(True, mode, bar_position(st.canvas_area, st.image_rect, (st.width, st.height), sel, BAR_SIZE))
    return Layout(True, mode, None)
