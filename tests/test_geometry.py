import numpy as np
import pytest

from assistant.geometry import (
    bar_beside, bar_position, context_rect, expand_mask, expand_plan, expand_preset,
    feather_px, gen_size,
)


# ---- context_rect ---------------------------------------------------------
def test_context_rect_basic():
    assert context_rect((400, 400, 600, 500), (2000, 2000)) == (272, 272, 456, 356)


def test_context_rect_large_sel():
    assert context_rect((500, 500, 1500, 900), (2000, 2000)) == (0, 0, 2000, 1400)


def test_context_rect_clamps_at_edges():
    assert context_rect((0, 0, 100, 100), (1000, 800)) == (0, 0, 228, 228)


def test_context_rect_full_canvas():
    assert context_rect((0, 0, 1000, 800), (1000, 800)) == (0, 0, 1000, 800)


# ---- gen_size -------------------------------------------------------------
def test_gen_size_square():
    assert gen_size(1000, 1000) == (1024, 1024)


@pytest.mark.parametrize("w,h", [(10, 10), (2000, 40), (40, 2000), (3000, 1000)])
def test_gen_size_tiny_and_elongated(w, h):
    gw, gh = gen_size(w, h)
    assert gw % 16 == 0 and gh % 16 == 0
    assert min(gw, gh) >= 256
    assert gw * gh <= 1.1 * 1_048_576


def test_gen_size_keeps_aspect():
    gw, gh = gen_size(3000, 1000)
    assert abs(gw / gh - 3.0) < 0.1


# ---- feather ----------------------------------------------------------------
def test_feather():
    assert feather_px((0, 0, 100, 50)) == 4
    assert feather_px((0, 0, 1000, 300)) == 20


# ---- expand -----------------------------------------------------------------
def test_expand_plan_none_inside():
    assert expand_plan((1000, 800), (10, 10, 900, 700)) is None


def test_expand_plan_left_top():
    p = expand_plan((1000, 800), (-100, -50, 1000, 800))
    assert p.new_size == (1100, 850)
    assert p.offset == (100, 50)


def test_expand_plan_rounds_fractional_frame():
    p = expand_plan((1000, 800), (-99.6, 0, 1000.4, 800))
    assert p.new_size == (1100, 800)
    assert p.offset == (100, 0)


def test_expand_preset_25():
    p = expand_preset((1000, 800), "+25")
    assert p.new_size == (1500, 1200)
    assert p.offset == (250, 200)


def test_expand_preset_ratio():
    p = expand_preset((1000, 1000), "16:9")
    assert p.new_size == (1778, 1000)
    assert p.offset == (389, 0)


def test_expand_preset_ratio_tall():
    p = expand_preset((1000, 1000), "9:16")
    assert p.new_size == (1000, 1778)
    assert p.offset == (0, 389)


def test_expand_mask_overlap():
    p = expand_plan((100, 100), (-50, 0, 100, 100))  # 50 px added on the left
    m = expand_mask(p, overlap=8)
    assert m.shape == (100, 150) and m.dtype == np.uint8
    assert m[50, 10] == 255          # added area
    assert m[50, 50 + 4] == 255      # 4 px inside the old edge (overlap)
    assert m[50, 50 + 30] == 0       # deep inside the old image


# ---- bar placement ----------------------------------------------------------
VIEW = (100, 100, 1100, 900)          # screen rect of the canvas area
IMAGE = (200, 150, 1000, 750)         # screen rect of the 1600x1200 document (zoom 0.5)


def test_bar_position_under_selection():
    # selection 400..800 x 400..600 doc px -> screen x 400..600, bottom y 450
    x, y = bar_position(VIEW, IMAGE, (1600, 1200), (400, 400, 800, 600), (300, 40))
    assert (x, y) == (500 - 150, 450 + 11)


def test_bar_position_no_selection_clamped():
    x, y = bar_position(VIEW, IMAGE, (1600, 1200), None, (300, 40))
    assert x == 600 - 150
    assert y + 40 <= 900 and y == 750 - 24 - 40


def test_bar_position_selection_at_bottom_stays_inside_view():
    x, y = bar_position(VIEW, IMAGE, (1600, 1200), (0, 1100, 1600, 1200), (300, 40))
    assert y + 40 <= 900 - 8


def test_bar_beside():
    assert bar_beside((300, 500, 700, 540), (400, 40)) == (708, 500)
