import numpy as np
from PIL import Image, ImageDraw

from assistant.remove import erase_mask, grain_match, prompt_points


def _ellipse(size, box):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).ellipse(box, fill=255)
    return np.asarray(m) > 127


def test_prompt_points_put_the_object_in_the_middle_and_background_on_the_rim():
    sel = _ellipse((400, 300), (50, 40, 350, 260))
    pos, neg = prompt_points(sel)
    assert len(pos) == 1 and 180 <= pos[0]["x"] <= 220 and 130 <= pos[0]["y"] <= 170
    assert len(neg) >= 6
    for p in neg:                                   # on the selection, close to its edge
        assert sel[p["y"], p["x"]]
        cx, cy = 200, 150
        assert ((p["x"] - cx) / 150) ** 2 + ((p["y"] - cy) / 110) ** 2 > 0.5


def test_erase_uses_the_found_object_plus_a_margin_inside_a_rough_selection():
    sel = np.zeros((300, 400), bool)
    sel[40:260, 40:360] = True                     # rough rectangle
    obj = _ellipse((400, 300), (150, 110, 250, 190))  # the object found inside it
    m, used = erase_mask(sel, obj)
    assert used == "objet"
    assert m[150, 200] and m[150, 150 - 6]          # object + margin
    assert not m[60, 60]                            # the rest of the rough selection is kept


def test_erase_falls_back_to_the_selection_when_detection_is_not_credible():
    sel = np.zeros((300, 400), bool)
    sel[40:260, 40:360] = True
    whole_plane = sel.copy()                        # SAM picked the surface around everything
    m, used = erase_mask(sel, whole_plane)
    assert used == "sélection" and m[60, 60]
    tiny = np.zeros_like(sel)
    tiny[150:152, 200:202] = True
    assert erase_mask(sel, tiny)[1] == "sélection"
    assert erase_mask(sel, None)[1] == "sélection"


def test_grain_match_restores_the_noise_of_the_surroundings():
    rng = np.random.default_rng(0)
    orig = np.clip(150 + rng.normal(0, 6, (200, 200, 3)), 0, 255).astype(np.uint8)
    filled = orig.copy()
    mask = np.zeros((200, 200), bool)
    mask[60:140, 60:140] = True
    filled[mask] = 150                                # a perfectly smooth patch
    out = grain_match(filled, orig, mask)
    from assistant.remove import _highpass
    assert abs(_highpass(out)[mask].std() - _highpass(orig)[~mask].std()) < 1.0
    assert np.array_equal(out[~mask], orig[~mask])
    assert abs(out[mask].astype(float).mean() - 150) < 1.5   # adds grain, not a colour shift


def test_first_credible_candidate_wins():
    from assistant.remove import choose_erase
    sel = np.zeros((300, 400), bool)
    sel[40:260, 40:360] = True
    full_obj = _ellipse((400, 300), (150, 110, 250, 190))
    half_obj = full_obj.copy()
    half_obj[:, 200:] = False
    plane = sel.copy()
    # centre point alone found the whole object: it wins over the (cut) result with rim points
    m, used = choose_erase(sel, [full_obj, half_obj])
    assert used == "objet" and m[150, 240]
    # centre point alone grabbed the whole plane: the rim-point result is used
    m, used = choose_erase(sel, [plane, full_obj])
    assert used == "objet" and not m[60, 60]
    # nothing credible: the whole selection
    assert choose_erase(sel, [plane, None])[1] == "sélection"


def test_shadow_next_to_the_object_is_found_but_distant_dark_things_are_not():
    from assistant.remove import shadow_region
    h, w = 300, 400
    img = np.full((h, w, 3), 200, np.uint8)
    obj = _ellipse((w, h), (160, 80, 240, 180))
    shadow = _ellipse((w, h), (150, 170, 270, 210)) & ~obj
    img[shadow] = 130                                  # cast shadow under the object
    far_dark = np.zeros((h, w), bool)
    far_dark[20:40, 20:60] = True
    img[far_dark] = 60                                 # a dark detail far from the object
    sel = np.ones((h, w), bool)
    fill = np.full((h, w, 3), 200, np.uint8)           # what the surface looks like without them
    s = shadow_region(img, fill, sel, obj)
    assert s[190, 210] and not s[30, 40]
    assert not s[100, 200]                             # the object itself is not "shadow"


def test_tone_match_removes_a_tint_step_at_the_border_of_the_fill():
    from assistant.remove import tone_match
    rng = np.random.default_rng(1)
    y, x = np.mgrid[0:300, 0:300]
    orig = np.stack([150 + 0.1 * x, 120 + 0.05 * y, 100 + 0 * x], -1) + rng.normal(0, 1, (300, 300, 3))
    mask = _ellipse((300, 300), (90, 90, 210, 210))
    filled = orig.copy()
    filled[mask] += np.array([6.0, -4.0, 3.0])           # the fill came out slightly off in tone
    out = tone_match(np.clip(filled, 0, 255).astype(np.uint8), np.clip(orig, 0, 255).astype(np.uint8), mask)
    border = mask & ~(_ellipse((300, 300), (100, 100, 200, 200)))
    assert np.abs(out[border].astype(float) - orig[border]).mean(0).max() < 1.5
    assert np.abs(out[150, 150].astype(float) - orig[150, 150]).max() < 4
    assert np.array_equal(out[~mask], np.clip(orig, 0, 255).astype(np.uint8)[~mask])


def _lamp_scene():
    """Flat ceiling 180, a small dark lamp, a bright glow around it and thin flare rays, plus an
    unrelated dark object elsewhere in the selection."""
    h, w = 400, 400
    y, x = np.mgrid[0:h, 0:w]
    cy, cx = 200, 200
    r = np.hypot(y - cy, x - cx)
    lum = np.full((h, w), 180.0)
    lum += 70 * np.exp(-(r / 40) ** 2)                              # glow
    ang = np.arctan2(y - cy, x - cx)
    rays = (np.abs(np.sin(6 * ang)) < 0.04) & (r < 150)
    lum[rays] += 40 * np.exp(-r[rays] / 120)                        # flare rays fading out
    obj = r < 18
    lum[obj] = 60                                                   # the lamp body
    other = (np.abs(y - 340) < 12) & (np.abs(x - 330) < 30)
    lum[other] = 70                                                 # an unrelated dark object
    img = np.clip(np.stack([lum] * 3, -1), 0, 255).astype(np.uint8)
    fill = np.full((h, w, 3), 180, np.uint8)
    return img, fill, obj, other, rays


def test_light_effects_attached_to_the_object_are_taken_with_it():
    from assistant.remove import effect_region
    img, fill, obj, other, rays = _lamp_scene()
    sel = np.ones(obj.shape, bool)
    e = effect_region(img, fill, sel, obj)
    assert e[200, 235]                              # glow next to the lamp (brighter than the ceiling)
    assert e[rays & (np.hypot(*np.mgrid[0:400, 0:400] - 200) > 60)].mean() > 0.6   # most of the rays
    assert not e[other].any()                       # the unrelated object is kept
    assert not e[obj].any()                         # the object itself is handled separately


def test_effect_region_still_catches_cast_shadows():
    from assistant.remove import effect_region
    h, w = 300, 400
    img = np.full((h, w, 3), 200, np.uint8)
    obj = _ellipse((w, h), (160, 80, 240, 180))
    shadow = _ellipse((w, h), (150, 170, 270, 210)) & ~obj
    img[shadow] = 130
    e = effect_region(img, np.full((h, w, 3), 200, np.uint8), np.ones((h, w), bool), obj)
    assert e[190, 210]


def test_a_small_lamp_in_a_big_selection_for_its_flare_is_still_the_object():
    sel = _ellipse((1000, 800), (50, 50, 950, 750))          # big selection drawn around the rays
    lamp = _ellipse((1000, 800), (480, 380, 520, 420))       # ~0.2 % of it
    m, used = erase_mask(sel, lamp)
    assert used == "objet"


def test_bright_differences_are_ignored_when_the_object_does_not_emit_light():
    """A cat is not a lamp: where the first fill is a bit off (lighter), nothing bright gets attached."""
    from assistant.remove import effect_region
    h, w = 300, 400
    img = np.full((h, w, 3), 150, np.uint8)
    obj = _ellipse((w, h), (170, 100, 230, 200))
    img[obj] = 90
    fill = np.full((h, w, 3), 150, np.uint8)
    fill[:, 225:] = 120                         # the fill guessed darker on the right (touching the cat)
    e = effect_region(img, fill, np.ones((h, w), bool), obj)
    assert not e[150, 300]


def test_membrane_removes_a_colour_blob_in_the_middle_of_a_big_fill():
    from assistant.remove import membrane_fill
    rng = np.random.default_rng(3)
    y, x = np.mgrid[0:400, 0:400]
    orig = np.stack([170 + 0.08 * x, 140 + 0.05 * y, 120 + 0 * x], -1) + rng.normal(0, 1.5, (400, 400, 3))
    mask = _ellipse((400, 400), (80, 80, 320, 320))
    filled = orig.copy()
    blob = np.exp(-((x - 200) ** 2 + (y - 200) ** 2) / (2 * 50 ** 2))
    filled += (blob[..., None] * np.array([-15.0, 0.0, 12.0])) * mask[..., None]   # a bluish blob (LaMa)
    o8, f8 = (np.clip(a, 0, 255).astype(np.uint8) for a in (orig, filled))
    out = membrane_fill(f8, o8, mask)
    assert np.abs(out[200, 200].astype(float) - orig[200, 200]).max() < 5         # blob gone
    assert abs(out[mask].astype(float).std(0).mean() - o8[mask].astype(float).std(0).mean()) < 4   # detail kept
    assert np.array_equal(out[~mask], o8[~mask])


def test_smooth_surroundings_are_told_apart_from_structured_ones():
    from assistant.remove import surround_is_smooth
    rng = np.random.default_rng(4)
    y, x = np.mgrid[0:300, 0:300]
    ceiling = np.stack([170 + 0.05 * x] * 3, -1) + rng.normal(0, 1.2, (300, 300, 3))
    floor = ceiling.copy()
    floor[(y // 20) % 2 == 0] -= 30                          # parquet boards: lots of edges
    mask = _ellipse((300, 300), (100, 100, 200, 200))
    as8 = lambda a: np.clip(a, 0, 255).astype(np.uint8)       # noqa: E731
    assert surround_is_smooth(as8(ceiling), mask)
    assert not surround_is_smooth(as8(floor), mask)


def test_membrane_can_drop_the_fill_detail_on_plain_surfaces():
    from assistant.remove import membrane_fill
    y, x = np.mgrid[0:300, 0:300]
    orig = np.stack([160 + 0.05 * x] * 3, -1)
    mask = _ellipse((300, 300), (80, 80, 220, 220))
    filled = orig.copy()
    filled[mask] += (10 * np.sin(x / 2.0))[mask][:, None]       # LaMa's vertical stripes
    o8, f8 = (np.clip(a, 0, 255).astype(np.uint8) for a in (orig, filled))
    kept = membrane_fill(f8, o8, mask, detail=1.0)
    dropped = membrane_fill(f8, o8, mask, detail=0.2)
    stripes = lambda out: (out[mask].astype(float) - orig[mask]).std()   # noqa: E731  (left after the fill)
    assert stripes(kept) > 3 * stripes(dropped)
