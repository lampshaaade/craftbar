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


# ---- locate_offset (expand from a committed crop) ----------------------------
from PIL import Image as _Image
from assistant.geometry import locate_offset


def _noise(w, h, seed=1):
    rng = np.random.default_rng(seed)
    return _Image.fromarray(rng.integers(0, 255, (h, w, 3), dtype=np.uint8))


def test_locate_offset_added_on_left_and_top():
    old = _noise(200, 150)
    new = _Image.new("RGB", (300, 200), (255, 255, 255))
    new.paste(old, (70, 30))
    assert locate_offset(old, new) == (70, 30)


def test_locate_offset_left_cut_right_added():
    old = _noise(200, 150, seed=2)
    new = _Image.new("RGB", (260, 150), (255, 255, 255))
    new.paste(old, (-30, 0))     # 30 px cut on the left, 90 px added on the right
    assert locate_offset(old, new) == (-30, 0)


def test_locate_offset_on_a_smooth_photo_like_image():
    y, x = np.mgrid[0:300, 0:400]
    arr = np.stack([(x * 0.5 + y * 0.2) % 255, (y * 0.7) % 255, (x * y * 0.001) % 255], -1).astype(np.uint8)
    old = _Image.fromarray(arr)
    new = _Image.new("RGB", (520, 300), (255, 255, 255))
    new.paste(old, (120, 0))
    assert locate_offset(old, new) == (120, 0)


def test_match_error_zero_on_exact_and_high_on_rotated():
    from assistant.geometry import match_error
    old = _noise(200, 150, seed=4)
    new = _Image.new("RGB", (260, 150), (255, 255, 255))
    new.paste(old, (60, 0))
    assert match_error(old, new, (60, 0)) < 1
    rot = old.rotate(180)
    new2 = _Image.new("RGB", (260, 150), (255, 255, 255))
    new2.paste(rot, (60, 0))
    off = locate_offset(old, new2)
    assert match_error(old, new2, off) > 20


def test_locate_offset_narrow_strip_extended_up():
    """Review: crop keeps x 600..1000 of a 1000 px image and adds 100 px on top (no central patch kept)."""
    old = _noise(1000, 600, seed=5)
    new = _Image.new("RGB", (400, 700), (255, 255, 255))
    new.paste(old, (-600, 100))
    off = locate_offset(old, new)
    assert off == (-600, 100)


def test_locate_offset_cut_left_extend_right():
    old = _noise(1000, 600, seed=6)
    new = _Image.new("RGB", (700, 600), (255, 255, 255))
    new.paste(old, (-600, 0))
    off = locate_offset(old, new)
    assert off == (-600, 0)
    from assistant.geometry import match_error
    assert match_error(old, new, off) < 1
