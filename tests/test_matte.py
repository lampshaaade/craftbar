import numpy as np
from PIL import Image, ImageDraw

from assistant.matte import clean_islands, decontaminate, refine_alpha


def _disc(size=200, r=60, c=(100, 100)):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), fill=255)
    return np.asarray(m)


def test_refine_snaps_a_blurry_low_res_mask_to_the_image_edges():
    truth = _disc()
    img = np.where(truth[..., None] > 0, np.array([200, 120, 40]), np.array([40, 90, 200])).astype(np.uint8)
    # what an upscaled 1024-px model mask looks like: right place, soft and imprecise edges
    rough = np.asarray(Image.fromarray(truth).resize((50, 50), Image.BILINEAR).resize((200, 200), Image.BICUBIC))
    refined = refine_alpha(img, rough, model_size=50)   # the mask was computed at 50 px
    err_rough = np.abs(rough.astype(float) - truth).mean()
    err_refined = np.abs(refined.astype(float) - truth).mean()
    assert err_refined < 0.5 * err_rough
    assert refined.dtype == np.uint8 and refined.shape == truth.shape


def test_clean_removes_far_specks_and_fills_small_holes():
    m = _disc().copy()
    m[10:16, 180:186] = 255          # a speck of old background, far from the subject
    m[95:99, 95:99] = 0              # a pinhole inside the subject
    out = clean_islands(m)
    assert out[12, 182] == 0
    assert out[97, 97] == 255
    assert out[100, 100] == 255 and out[5, 5] == 0


def test_clean_keeps_big_second_parts():
    m = _disc(size=300, r=60, c=(80, 150)).copy()
    m = np.maximum(m, _disc(size=300, r=45, c=(230, 150)))   # two real subjects (two pets)
    out = clean_islands(m)
    assert out[150, 230] == 255 and out[150, 80] == 255


def test_decontaminate_removes_the_old_background_colour_from_edges():
    h, w = 60, 120
    alpha = np.tile(np.clip((np.arange(w) - 30) / 60, 0, 1), (h, 1))        # 0 on the left -> 1 on the right
    F, B = np.array([220, 40, 40]), np.array([30, 200, 60])                 # red subject over green background
    img = (alpha[..., None] * F + (1 - alpha[..., None]) * B).round().astype(np.uint8)
    out = decontaminate(img, (alpha * 255).astype(np.uint8))
    edge = (alpha > 0.2) & (alpha < 0.9)
    assert np.abs(out[edge].astype(float) - F).max() < 12          # green spill gone
    assert np.array_equal(out[alpha >= 0.99], img[alpha >= 0.99])  # solid subject untouched


def test_refine_leaves_the_mask_alone_when_the_image_is_close_to_model_size():
    """At 1500 px from a 1024-px model the mask is already sharp enough; refining only softens edges."""
    truth = _disc()
    img = np.where(truth[..., None] > 0, np.array([200, 120, 40]), np.array([40, 90, 200])).astype(np.uint8)
    soft = np.asarray(Image.fromarray(truth).resize((150, 150), Image.BILINEAR).resize((200, 200), Image.BICUBIC))
    assert np.array_equal(refine_alpha(img, soft, model_size=150), soft)
