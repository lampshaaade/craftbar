import numpy as np
import pytest

from assistant.color import lab_to_rgb, rgb_to_lab, transfer

ALL = dict(density=True, definition=True, wb=True, saturation=True)


def _img(rgb, h=40, w=40, noise=12, seed=0):
    rng = np.random.default_rng(seed)
    a = np.ones((h, w, 3)) * np.array(rgb, float) + rng.normal(0, noise, (h, w, 3))
    return np.clip(a, 0, 255).astype(np.uint8)


def test_lab_roundtrip():
    a = _img((120, 80, 200))
    back = lab_to_rgb(rgb_to_lab(a))
    assert np.abs(back.astype(int) - a.astype(int)).max() <= 1


def _mean_lab(a, m=None):
    lab = rgb_to_lab(a)
    m = np.ones(a.shape[:2], bool) if m is None else m
    return lab[m].mean(0), lab[m].std(0)


def test_white_balance_moves_colour_cast_to_the_reference():
    target = _img((90, 110, 170))          # cold, blue cast
    ref = _img((200, 150, 90), seed=1)     # warm
    out = transfer(target, None, ref, None, strength=1.0, density=False, definition=False, wb=True, saturation=False)
    (tl, ta, tb), _ = _mean_lab(out)
    (rl, ra, rb), _ = _mean_lab(ref)
    (ol, _, _), _ = _mean_lab(target)
    assert abs(ta - ra) < 2 and abs(tb - rb) < 2      # a/b means follow the reference
    assert abs(tl - ol) < 2                           # brightness untouched (density off)


def test_density_only_changes_brightness():
    target = _img((60, 60, 60))
    ref = _img((180, 180, 180), seed=2)
    out = transfer(target, None, ref, None, strength=1.0, density=True, definition=False, wb=False, saturation=False)
    (tl, ta, tb), _ = _mean_lab(out)
    (rl, _, _), _ = _mean_lab(ref)
    (_, oa, ob), _ = _mean_lab(target)
    assert abs(tl - rl) < 2 and abs(ta - oa) < 1.5 and abs(tb - ob) < 1.5


def test_definition_matches_contrast():
    target = _img((128, 128, 128), noise=4)
    ref = _img((128, 128, 128), noise=30, seed=3)
    out = transfer(target, None, ref, None, strength=1.0, density=False, definition=True, wb=False, saturation=False)
    _, (tsd, _, _) = _mean_lab(out)
    _, (rsd, _, _) = _mean_lab(ref)
    assert abs(tsd - rsd) / rsd < 0.15


def test_strength_zero_is_identity_and_half_is_half_way():
    target = _img((60, 60, 60))
    ref = _img((180, 180, 180), seed=2)
    assert np.array_equal(transfer(target, None, ref, None, strength=0.0, **ALL), target)
    half = transfer(target, None, ref, None, strength=0.5, density=True, definition=False, wb=False, saturation=False)
    (hl, _, _), _ = _mean_lab(half)
    (tl, _, _), _ = _mean_lab(target)
    (rl, _, _), _ = _mean_lab(ref)
    assert abs(hl - (tl + rl) / 2) < 3


def test_masks_select_the_statistics_and_the_pixels_changed():
    target = _img((60, 60, 60))
    target[:, :20] = (250, 0, 0)                  # left half is not part of the subject
    tmask = np.zeros((40, 40), bool)
    tmask[:, 20:] = True
    ref = _img((180, 180, 180), seed=2)
    ref[:20] = (0, 0, 255)                        # top half of the reference is excluded
    rmask = np.zeros((40, 40), bool)
    rmask[20:] = True
    out = transfer(target, tmask, ref, rmask, strength=1.0, density=True, definition=False, wb=False, saturation=False)
    assert np.array_equal(out[:, :20], target[:, :20])          # outside the target mask: untouched
    (tl, _, _), _ = _mean_lab(out, tmask)
    (rl, _, _), _ = _mean_lab(ref, rmask)
    assert abs(tl - rl) < 2


def test_empty_reference_raises():
    with pytest.raises(ValueError):
        transfer(_img((1, 2, 3)), None, _img((4, 5, 6)), np.zeros((40, 40), bool), strength=1.0, **ALL)


def test_natural_limits_keep_the_subject_colour():
    """A ginger cat in a blue scene gets a cool cast, it does not turn blue: half the cast gap,
    bounded contrast and saturation changes."""
    from assistant.color import NATURAL
    target = _img((210, 130, 60))          # ginger
    ref = _img((60, 90, 170), seed=4)      # blue scene
    out = transfer(target, None, ref, None, strength=1.0, **ALL, **NATURAL)
    (_, ta, tb), (_, tsa, tsb) = _mean_lab(out)
    (_, oa, ob), (_, osa, osb) = _mean_lab(target)
    (_, ra, rb), _ = _mean_lab(ref)
    assert abs(tb - (ob + (rb - ob) * 0.5)) < 3     # half-way on the yellow-blue axis
    assert tb > rb + 10                              # still clearly warmer than the scene
