import numpy as np
from PIL import Image, ImageDraw

from craftbar.matte import clean_islands, decontaminate, refine_alpha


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
    from craftbar.matte import colour_alpha
    img, truth, model = _synthetic_hair()
    fixed = colour_alpha(img, model).astype(np.float64) / 255
    band = (truth > 0.02) & (truth < 0.98) | ((model > 5) & (truth < 0.02))
    err_model = np.abs(model / 255 - truth)[band].mean()
    err_fixed = np.abs(fixed - truth)[band].mean()
    assert err_fixed < 0.6 * err_model
    haze = (truth < 0.01) & (model > 40)
    assert (fixed[haze] < 0.08).mean() > 0.8                  # the false smoke is gone


def test_colour_alpha_leaves_busy_backgrounds_to_the_model():
    from craftbar.matte import colour_alpha
    img, truth, model = _synthetic_hair(seed=1)
    rng = np.random.default_rng(5)
    busy = img.astype(np.int16) + rng.integers(-60, 60, img.shape[:2] + (1,)) * (truth[..., None] < 0.02)
    busy = np.clip(busy, 0, 255).astype(np.uint8)
    assert np.abs(colour_alpha(busy, model).astype(int) - model).mean() < 2



def test_clean_keeps_a_hole_that_shows_something_else_than_the_subject_around_it():
    """Background seen between two fingers is a real hole; a hole showing the same fur is a model miss."""
    size = 300
    img = np.full((size, size, 3), 235, np.uint8)              # light studio background
    m = _disc(size=size, r=100, c=(150, 150)).copy()
    img[m > 0] = (120, 80, 50)                                  # skin
    img[140:160, 140:160] = (225, 225, 228)                     # background seen through a gap
    m[140:160, 140:160] = 0
    img[60:70, 140:150] = (120, 80, 50)                         # a model miss inside skin
    m[60:70, 140:150] = 0
    out = clean_islands(m, img=img)
    assert out[150, 150] == 0
    assert out[65, 145] == 255


def _bracelet_scene():
    h, w = 400, 400
    img = np.full((h, w, 3), 236, np.uint8)
    alpha = np.zeros((h, w), np.uint8)
    alpha[:, 200:] = 255
    img[:, 200:] = (110, 75, 50)                                # arm
    y, x = np.mgrid[0:h, 0:w]
    gaps = []
    for k, cy in enumerate(range(40, 360, 40)):                 # a chain hanging off the arm, links with gaps
        cx = 170
        ring = (np.hypot(y - cy, x - cx) < 18)
        hole = (np.hypot(y - cy, x - cx) < 9)
        img[ring & ~hole] = (190, 150, 70) if k % 2 else (90, 70, 40)   # gold / shadowed gold
        alpha[ring] = 255                                       # the model calls the whole link solid
        gaps.append((cy, cx))
    pearl = np.hypot(y - 300, x - 260) < 16                     # a pearl on the arm, with a highlight
    img[pearl] = (215, 213, 205)
    img[np.hypot(y - 296, x - 256) < 5] = (236, 236, 237)
    img[60:160, 250:380] = (234, 234, 236)                      # a big white garment on the arm
    return img, alpha, gaps


def test_background_seen_through_jewellery_is_opened():
    from craftbar.matte import open_background_gaps
    img, alpha, gaps = _bracelet_scene()
    out = open_background_gaps(img, alpha)
    assert all(out[cy, cx] < 40 for cy, cx in gaps)
    assert out[296, 256] == 255                                 # pearl highlight kept
    assert (out[60:160, 250:380] == 255).all()                  # white garment kept
    assert (out[:, 205:250] == 255).all()                       # arm kept


def test_local_mean_has_no_seams_where_it_widens():
    """Far from any weighted pixel the mean widens its window; the switch must not draw a visible edge."""
    from craftbar.matte import _local_mean
    h, w = 60, 400
    I = np.tile(np.linspace(100, 250, w), (h, 1))[..., None]
    weight = np.zeros((h, w))
    weight[:, :12] = 1
    weight[:, 140:170] = 1                                    # within the widest reach
    M, reach = _local_mean(I, weight, 8)
    covered = reach[30] > 0
    row = M[30, :, 0]
    jumps = np.abs(np.diff(row))[covered[1:] & covered[:-1]]
    assert covered[:250].all() and jumps.max() < 3


def test_opened_gaps_have_true_soft_edges_without_a_light_rim():
    """Edge pixels of a gap mix gold and background: their alpha must follow that mix, else a light
    rim of background stays around every hole."""
    from PIL import ImageFilter
    from craftbar.matte import open_background_gaps
    h, w = 300, 300
    y, x = np.mgrid[0:h, 0:w]
    bgc, gold = np.array([236.0, 236, 237]), np.array([150.0, 115, 55])
    hard = (np.hypot(y - 150, x - 100) < 18).astype(np.uint8) * 255           # the hole in a link
    truth = 1 - np.asarray(Image.fromarray(hard).filter(ImageFilter.GaussianBlur(1.5)), float) / 255
    link = np.hypot(y - 150, x - 100) < 40
    truth = np.where(link, truth, 0.0)
    truth[:, 180:] = 1.0                                                       # the arm
    colour = np.where(link[..., None] | (x[..., None] >= 180), gold, bgc)
    img = (truth[..., None] * colour + (1 - truth[..., None]) * bgc).round().astype(np.uint8)
    alpha = np.where(link | (x >= 180), 255, 0).astype(np.uint8)              # the model: link solid
    out = open_background_gaps(img, alpha).astype(float) / 255
    edge = link & (truth > 0.05) & (truth < 0.95)
    assert np.abs(out[edge] - truth[edge]).mean() < 0.12
    assert out[150, 100] < 0.05


def test_a_shaded_pearl_highlight_is_not_a_hole():
    """In shadow the pearl's body is darker (far from the background colour), but it stays a pale,
    neutral body: its highlight is not background seen through the bracelet."""
    from craftbar.matte import open_background_gaps
    img, alpha, gaps = _bracelet_scene()
    y, x = np.mgrid[0:400, 0:400]
    pearl = np.hypot(y - 340, x - 300) < 14
    img[np.hypot(y - 340, x - 300) < 22] = (150, 110, 50)                    # gold setting around it
    img[pearl] = (175, 172, 168)                                             # shaded pearl body
    img[np.hypot(y - 337, x - 297) < 5] = (236, 236, 237)                    # its highlight
    out = open_background_gaps(img, alpha)
    assert out[337, 297] == 255
    assert all(out[cy, cx] < 40 for cy, cx in gaps)


def test_an_eye_catchlight_is_not_a_hole():
    """A catchlight is the subject's own light: brighter than the studio background, on a near-black
    pupil. It must stay opaque, while the bracelet's real gaps still open."""
    from craftbar.matte import open_background_gaps
    img, alpha, gaps = _bracelet_scene()
    y, x = np.mgrid[0:400, 0:400]
    img[np.hypot(y - 330, x - 300) < 30] = (190, 140, 110)                   # skin around the eye
    img[np.hypot(y - 330, x - 300) < 20] = (4, 3, 3)                         # the pupil (and dark iris)
    img[np.hypot(y - 327, x - 297) < 4] = (247, 247, 247)                    # its catchlight, just above the backdrop
    out = open_background_gaps(img, alpha)
    assert out[327, 297] == 255
    assert all(out[cy, cx] < 40 for cy, cx in gaps)
