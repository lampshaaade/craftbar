"""Closed-loop harmonisation with editable adjustment layers, against a fake PhotoCraft whose
adjustment formulas are deliberately unknown to the code (odd gains), as PhotoCraft's are."""
import numpy as np
from PIL import Image

from assistant.adjust import (CB_NAME, CURVES_NAME, SAT_NAME, chroma, harmonize_with_layers, lum, zone_casts)


def _noise(rgb, h=60, w=60, sd=18, seed=0):
    rng = np.random.default_rng(seed)
    a = np.ones((h, w, 3)) * np.array(rgb, float) + rng.normal(0, sd, (h, w, 3))
    return np.clip(a, 0, 255)


class FakeAdjPC:
    """Subject = left half, background = right half of one composite. Adjustment layers clipped to
    the target act on the target half only, with formulas the harmoniser cannot see."""

    CB_GAIN = 0.37       # pixel levels per Color Balance slider unit
    SAT_GAIN = 0.6       # chroma change per Hue/Saturation unit (/100)

    def __init__(self, subj_rgb, bg_rgb, target="subject"):
        self.base = np.concatenate([_noise(subj_rgb, seed=1), _noise(bg_rgb, seed=2)], axis=1)
        self.target = target
        self.layers = {}          # id -> (kind, params, name, above)
        self.order = []
        self.next_id = 100
        self.calls = []

    # adjustments are applied in creation order to the target half
    def _render(self):
        img = self.base.copy()
        half = slice(0, 60) if self.target == "subject" else slice(60, 120)
        t = img[:, half]
        for lid in self.order:
            kind, p, _, _ = self.layers[lid]
            if kind == "curves":
                xs, ys = zip(*p["points"])
                t = np.interp(t, xs, ys)
            elif kind == "colorBalance":
                g = t.mean(-1)
                zones = {"shadows": g < 85, "midtones": (g >= 85) & (g < 170), "highlights": g >= 170}
                for z, m in zones.items():
                    t[m] = t[m] + np.array(p[z]) * self.CB_GAIN
            elif kind == "hueSaturation":
                g = t.mean(-1, keepdims=True)
                t = g + (t - g) * (1 + p["saturation"] / 100 * self.SAT_GAIN)
            t = np.clip(t, 0, 255)
        img[:, half] = t
        return img

    def export_composite(self, doc, crop=None):
        return Image.fromarray(self._render().round().astype(np.uint8))

    def add_adjustment(self, doc, kind, params, above_layer, name):
        self.next_id += 1
        self.layers[self.next_id] = (kind, dict(params), name, above_layer)
        self.order.append(self.next_id)
        self.calls.append(("add", kind, name, above_layer))
        return self.next_id

    def set_adjustment(self, layer_id, params):
        kind, p, name, above = self.layers[layer_id]
        p.update(params)
        self.calls.append(("set", kind))


def _masks():
    subj = np.zeros((60, 120), bool)
    subj[:, :60] = True
    return subj, ~subj


def _run(pc, direction="subject", **kw):
    subj, bg = _masks()
    opts = dict(density=True, definition=True, wb=True, saturation=True, strength=1.0)
    opts.update(kw)
    tmask, rmask = (subj, bg) if direction == "subject" else (bg, subj)
    return harmonize_with_layers(pc, doc=0, target_layer=7, target_mask=tmask, ref_mask=rmask, **opts)


def test_creates_three_clipped_layers_in_order():
    pc = FakeAdjPC((200, 120, 60), (70, 90, 150))
    created = _run(pc)
    names = [c[2] for c in pc.calls if c[0] == "add"]
    assert names == [CURVES_NAME, CB_NAME, SAT_NAME]
    first_above = [c[3] for c in pc.calls if c[0] == "add"][0]
    assert first_above == 7                      # stacked on the target layer
    assert len(created) == 3


def test_only_the_ticked_aspects_create_layers():
    pc = FakeAdjPC((200, 120, 60), (70, 90, 150))
    _run(pc, density=False, definition=False, saturation=False)
    assert [c[2] for c in pc.calls if c[0] == "add"] == [CB_NAME]


def test_closed_loop_reaches_the_brightness_and_contrast_targets():
    pc = FakeAdjPC((90, 90, 90), (180, 180, 180))
    subj, bg = _masks()
    before = pc.export_composite(0)
    t0, r0 = lum(np.asarray(before))[subj], lum(np.asarray(before))[bg]
    _run(pc, wb=False, saturation=False)
    after = lum(np.asarray(pc.export_composite(0)))[subj]
    assert abs(after.mean() - r0.mean()) < 2.5
    k = np.clip(r0.std() / t0.std(), 0.6, 1.6)
    assert abs(after.std() - t0.std() * k) / (t0.std() * k) < 0.1


def test_closed_loop_reaches_the_white_balance_target_despite_unknown_gain():
    pc = FakeAdjPC((150, 120, 100), (90, 110, 170))
    subj, bg = _masks()
    a0 = np.asarray(pc.export_composite(0)).astype(float)
    cast_t0, cast_r = zone_casts(a0, subj), zone_casts(a0, bg)
    _run(pc, density=False, definition=False, saturation=False)
    a1 = np.asarray(pc.export_composite(0)).astype(float)
    cast_t1 = zone_casts(a1, subj)
    for z in cast_t0:
        if z in cast_r:
            want = cast_t0[z] + 0.5 * (cast_r[z] - cast_t0[z])          # half the cast gap (natural)
            assert np.abs(cast_t1[z] - want).max() < 2.5, z


def test_closed_loop_reaches_the_saturation_target():
    pc = FakeAdjPC((200, 110, 60), (140, 130, 125))      # saturated subject, dull background
    subj, bg = _masks()
    a0 = np.asarray(pc.export_composite(0)).astype(float)
    want = np.clip(chroma(a0, bg) / chroma(a0, subj), 0.7, 1.4)
    _run(pc, density=False, definition=False, wb=False)
    a1 = np.asarray(pc.export_composite(0)).astype(float)
    assert abs(chroma(a1, subj) / chroma(a0, subj) - want) < 0.05


def test_strength_scales_the_correction():
    pc = FakeAdjPC((90, 90, 90), (180, 180, 180))
    subj, bg = _masks()
    a0 = lum(np.asarray(pc.export_composite(0)))
    _run(pc, wb=False, saturation=False, definition=False, strength=0.5)
    a1 = lum(np.asarray(pc.export_composite(0)))
    assert abs(a1[subj].mean() - (a0[subj].mean() + a0[bg].mean()) / 2) < 2.5


def test_background_direction_adjusts_the_background_half():
    pc = FakeAdjPC((200, 120, 60), (70, 90, 150), target="background")
    subj, bg = _masks()
    a0 = lum(np.asarray(pc.export_composite(0)))
    _run(pc, direction="background", wb=False, saturation=False, definition=False)
    a1 = lum(np.asarray(pc.export_composite(0)))
    assert np.allclose(a1[subj], a0[subj], atol=1)          # subject untouched
    assert abs(a1[bg].mean() - a0[subj].mean()) < 2.5
