import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "comfy_nodes" / "barre_ia_matting"))
from plan import BG, FG, UNKNOWN, make_trimap, merge_tiles, tile_plan  # noqa: E402


def _disc(size=400, r=120):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).ellipse((size // 2 - r, size // 2 - r, size // 2 + r, size // 2 + r), fill=255)
    return np.asarray(m)


def test_trimap_has_a_band_of_unknown_around_the_edge_only():
    m = _disc()
    t = make_trimap(m, band=10)
    assert set(np.unique(t)) == {BG, UNKNOWN, FG}
    assert t[200, 200] == FG and t[5, 5] == BG
    assert t[200, 200 + 120] == UNKNOWN                     # on the edge
    assert t[200, 200 + 120 + 30] == BG and t[200, 200 + 120 - 30] == FG


def test_soft_model_pixels_are_always_unknown():
    m = _disc().copy()
    m[50:60, 50:60] = 120                                   # a wispy bit of hair, far from the disc
    t = make_trimap(m, band=6)
    assert (t[50:60, 50:60] == UNKNOWN).all()


def test_tiles_cover_every_unknown_pixel_and_skip_empty_areas():
    m = _disc(size=1200, r=200)
    t = make_trimap(m, band=12)
    tiles = tile_plan(t, tile=256, overlap=32)
    covered = np.zeros(t.shape, bool)
    for y0, x0, y1, x1 in tiles:
        assert y1 - y0 <= 256 and x1 - x0 <= 256
        covered[y0:y1, x0:x1] = True
    assert covered[t == UNKNOWN].all()
    assert not covered[:150, :150].any()                    # far corner (edge starts at 400): no tile there


def test_merge_keeps_sure_regions_and_uses_the_model_in_the_band():
    m = _disc()
    t = make_trimap(m, band=10)
    tiles = tile_plan(t, tile=256, overlap=32)
    results = [np.full((y1 - y0, x1 - x0), 0.5, np.float32) for y0, x0, y1, x1 in tiles]
    a = merge_tiles(t, tiles, results)
    assert a.dtype == np.uint8
    assert a[200, 200] == 255 and a[5, 5] == 0
    assert a[200, 320] in (127, 128)                        # band pixel = model's 0.5
