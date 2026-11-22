"""Unit tests for single-source-of-truth geometry calculations.

Governed by AutoClipper Framing, Fidelity and Problem Catalog (v3) §3, §10 (Step 1).
"""

import json
from pathlib import Path

from autoclipper.geometry import (
    caption_zone_rect,
    cover_zoom,
    expand_facecam_crop,
    facecam_panel_rect,
    fg_rect,
    hook_banner_zone_rect,
    scene_panel_rect,
)

VECTORS_PATH = Path("tests/vectors/geometry.json")


def test_geometry_test_vectors():
    """Verify all shared geometry test vectors in tests/vectors/geometry.json."""
    assert VECTORS_PATH.exists(), f"Missing vectors file: {VECTORS_PATH}"
    with open(VECTORS_PATH, encoding="utf-8") as f:
        data = json.load(f)

    for v in data["vectors"]:
        sw, sh = v["source"]
        cw, ch = v["canvas"]
        zoom = v["zoom"]
        pan_x = v["pan_x"]
        pan_y = v["pan_y"]

        rect = fg_rect(sw, sh, cw, ch, zoom=zoom, pan_x=pan_x, pan_y=pan_y)
        exp_rect = tuple(v["expected_fg_rect"])
        # w and h must match expected
        assert (rect[2], rect[3]) == (exp_rect[2], exp_rect[3]), f"Size mismatch for {v['name']}: {rect} vs {exp_rect}"
        # x and y within 1px rounding tolerance
        assert abs(rect[0] - exp_rect[0]) <= 1, f"X mismatch for {v['name']}: {rect[0]} vs {exp_rect[0]}"
        assert abs(rect[1] - exp_rect[1]) <= 1, f"Y mismatch for {v['name']}: {rect[1]} vs {exp_rect[1]}"

        # Even dimensions guarantee
        assert rect[2] % 2 == 0, f"Width not even in {v['name']}"
        assert rect[3] % 2 == 0, f"Height not even in {v['name']}"

        # Cover zoom check
        cz = cover_zoom(sw, sh, cw, ch)
        assert abs(cz - v["expected_cover_zoom"]) <= 0.001, f"Cover zoom mismatch in {v['name']}: {cz} vs {v['expected_cover_zoom']}"


def test_layout_invariants_arithmetic_guarantees():
    """Verify Section 11 arithmetic guarantees: sum(panel heights) <= canvas and even dimensions."""
    cw, ch = 1080, 1920

    # 1. FACECAM_STACK
    fc_panel = facecam_panel_rect(cw, ch)
    scene_panel_stack = scene_panel_rect(cw, ch, layout="FACECAM_STACK")
    caption_zone_stack = caption_zone_rect(cw, ch, layout="FACECAM_STACK")

    # Dimensions must be even
    for rect in (fc_panel, scene_panel_stack, caption_zone_stack):
        assert rect[2] % 2 == 0
        assert rect[3] % 2 == 0

    # Facecam is 0..672 (672 px tall)
    assert fc_panel == (0, 0, 1080, 672)
    # Scene panel starts directly beneath it at y=672 and is 608 px tall (ends at 1280)
    assert scene_panel_stack == (0, 672, 1080, 608)
    assert scene_panel_stack[1] == fc_panel[1] + fc_panel[3]
    # Caption zone starts at 1280 and is 160 px tall (ends at 1440, safe above platform UI)
    assert caption_zone_stack == (0, 1280, 1080, 160)
    assert caption_zone_stack[1] == scene_panel_stack[1] + scene_panel_stack[3]

    # Total height of panels in upper zone: 672 + 608 + 160 = 1440 <= 1920
    total_stack_h = fc_panel[3] + scene_panel_stack[3] + caption_zone_stack[3]
    assert total_stack_h == 1440
    assert total_stack_h <= ch

    # 2. FULL_FIT
    scene_panel_fit = scene_panel_rect(cw, ch, layout="FULL_FIT", pan_y=0.45)
    caption_zone_fit = caption_zone_rect(cw, ch, layout="FULL_FIT")
    hook_banner = hook_banner_zone_rect(cw, ch, layout="FULL_FIT")

    assert scene_panel_fit == (0, 590, 1080, 608)
    assert caption_zone_fit == (0, 1198, 1080, 242)

    # Invariant: Caption zone starts after scene panel ends (590 + 608 = 1198)
    assert caption_zone_fit[1] >= scene_panel_fit[1] + scene_panel_fit[3]
    # Invariant: Hook banner sits completely above scene panel (220 + 100 = 320 < 590)
    assert hook_banner[1] + hook_banner[3] <= scene_panel_fit[1]


def test_overlay_rule_zero_overlap():
    """Verify Fidelity Contract F4: Nothing is ever drawn over the scene panel."""
    cw, ch = 1080, 1920

    for layout in ("FULL_FIT", "FACECAM_STACK"):
        scene = scene_panel_rect(cw, ch, layout=layout)
        captions = caption_zone_rect(cw, ch, layout=layout)
        banner = hook_banner_zone_rect(cw, ch, layout=layout)

        scene_y_range = range(scene[1], scene[1] + scene[3])
        caption_y_range = range(captions[1], captions[1] + captions[3])
        banner_y_range = range(banner[1], banner[1] + banner[3])

        # Assert disjoint sets
        scene_set = set(scene_y_range)
        caption_set = set(caption_y_range)
        banner_set = set(banner_y_range)

        assert scene_set.isdisjoint(caption_set), f"Scene panel overlaps with captions in {layout}"
        assert scene_set.isdisjoint(banner_set), f"Scene panel overlaps with hook banner in {layout}"


def test_expand_facecam_crop():
    """Verify expand_facecam_crop expands outward without trimming camera contents."""
    sw, sh = 1920, 1080
    # Square facecam 300x300 at top right (1500, 50, 300, 300)
    cam = (1500, 50, 300, 300)
    expanded = expand_facecam_crop(cam, sw=sw, sh=sh, target_aspect=1080.0 / 672.0)

    x, y, w, h = expanded
    # Even dimensions
    assert w % 2 == 0
    assert h % 2 == 0
    # Must fully contain the original box
    assert x <= cam[0]
    assert y <= cam[1]
    assert x + w >= cam[0] + cam[2]
    assert y + h >= cam[1] + cam[3]
    # Must stay within source dimensions
    assert x >= 0 and y >= 0
    assert x + w <= sw
    assert y + h <= sh
    # Aspect ratio should match target within rounding tolerance
    assert abs((w / h) - (1080.0 / 672.0)) <= 0.05
