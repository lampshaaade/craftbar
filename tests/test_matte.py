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


def _hairy_disc():
    """A solid head with a soft fringe of hair: curls (alpha ~160) linked to the head by faint strands
    (alpha ~40), with gaps of background between them."""
    m = _disc(size=300, r=70, c=(150, 150)).astype(np.float64)
    y, x = np.mgrid[0:300, 0:300]
    r = np.hypot(y - 150, x - 150)
    fringe = (r > 70) & (r < 110)
    m[fringe] = 40                                            # faint strands everywhere in the fringe
    m[fringe & (np.hypot(y - 150, x - 245) < 9)] = 160       # a curl, separate above 128
    m[fringe & (np.abs(x - 150) < 6) & (y < 80)] = 0         # a gap between strands, enclosed by hair
    return m.astype(np.uint8)


def test_clean_keeps_curls_linked_to_the_subject_by_faint_strands():
    m = _hairy_disc()
    out = clean_islands(m)
    assert out[150, 245] == 160                               # the curl is hair, not a speck
    assert np.array_equal(out[m < 255], m[m < 255]) or (out != m).sum() < 20


def test_clean_does_not_fill_background_gaps_inside_hair():
    """A gap of background ringed by semi-opaque curls (alpha 128-230) is real background, not a pinhole."""
    m = _hairy_disc().copy()
    y, x = np.mgrid[0:300, 0:300]
    ring = np.hypot(y - 40, x - 150)
    m[(ring >= 6) & (ring < 12)] = 180                        # a curl drawn as a ring
    m[ring < 6] = 0                                            # the background seen through it
    out = clean_islands(m)
    assert out[40, 150] == 0


def test_clean_drops_specks_without_blocky_squares():
    m = _disc(size=1600, r=400, c=(800, 800)).copy()          # big image: cleaning works on a reduced grid
    m[100:103, 1400:1403] = 255                               # a far 3x3 speck
    out = clean_islands(m)
    assert out[101, 1401] == 0
    changed = out != m
    assert changed.sum() <= 9                                 # only the speck, not a block around it


def _synthetic_hair(seed=0, size=400):
    """Blond strands over a light studio background with a slight gradient. Returns image, true alpha,
    and what the model gives: right overall, blurred, with a haze of false alpha around the hair."""
    rng = np.random.default_rng(seed)
    hi = Image.new("L", (size * 4, size * 4), 0)
    d = ImageDraw.Draw(hi)
    d.ellipse((-size * 2, size, size * 2, size * 5), fill=255)            # the head, bottom-left
    for _ in range(140):
        t = rng.uniform(0, np.pi / 2)
        x, y = size * 2 * np.cos(t) * 4 / 4, size * 3 - size * 2 * np.sin(t)
        pts = []
        ang = rng.uniform(-0.3, 1.8)
        for k in range(40):
            ang += rng.normal(0, 0.5)
            x += 14 * np.cos(ang); y -= 14 * np.sin(ang)
            pts.append((x, y))
        d.line(pts, fill=255, width=int(rng.integers(3, 7)))
    alpha = np.asarray(hi.resize((size, size), Image.LANCZOS), np.float64) / 255
    y, x = np.mgrid[0:size, 0:size]
    B = np.stack([238 - 0.03 * x, 238 - 0.02 * y, 242 - 0.02 * y], -1)
    tone = rng.uniform(0.75, 1.0, (size, size))[..., None]
    F = np.array([210.0, 165, 105]) * tone
    img = np.clip(alpha[..., None] * F + (1 - alpha[..., None]) * B + rng.normal(0, 1.5, (size, size, 3)), 0, 255)
    blur = np.asarray(Image.fromarray((alpha * 255).astype(np.uint8)).resize((size // 4, size // 4), Image.BILINEAR)
                      .resize((size, size), Image.BICUBIC), np.float64) / 255
    haze = np.asarray(Image.fromarray((alpha * 255).astype(np.uint8)).resize((size // 16, size // 16), Image.BILINEAR)
                      .resize((size, size), Image.BICUBIC), np.float64) / 255
    model = np.clip(np.maximum(blur, 0.45 * haze), 0, 1)
    return img.astype(np.uint8), alpha, (model * 255).astype(np.uint8)


def test_colour_alpha_removes_haze_and_recovers_strands_on_a_plain_background():
    from assistant.matte import colour_alpha
    img, truth, model = _synthetic_hair()
    fixed = colour_alpha(img, model).astype(np.float64) / 255
    band = (truth > 0.02) & (truth < 0.98) | ((model > 5) & (truth < 0.02))
    err_model = np.abs(model / 255 - truth)[band].mean()
    err_fixed = np.abs(fixed - truth)[band].mean()
    assert err_fixed < 0.6 * err_model
    haze = (truth < 0.01) & (model > 40)
    assert (fixed[haze] < 0.08).mean() > 0.8                  # the false smoke is gone


def test_colour_alpha_leaves_busy_backgrounds_to_the_model():
    from assistant.matte import colour_alpha
    img, truth, model = _synthetic_hair(seed=1)
    rng = np.random.default_rng(5)
    busy = img.astype(np.int16) + rng.integers(-60, 60, img.shape[:2] + (1,)) * (truth[..., None] < 0.02)
    busy = np.clip(busy, 0, 255).astype(np.uint8)
    assert np.abs(colour_alpha(busy, model).astype(int) - model).mean() < 2

