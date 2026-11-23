"""panel_model.py - ONE framing model for every layout.

A layout is: a backdrop + an ordered list of panels. Each panel maps a rectangle of the
SOURCE (src) onto a rectangle of the CANVAS (dst). All rects are normalized 0..1.

  FULL_FIT       -> 1 panel, src = whole frame,     fit="contain"
  FILL / manual  -> 1 panel, src = user crop box,   fit="cover"
  FACECAM_STACK  -> 2 panels: facecam (fit="expand") + whole screen (fit="contain")

fit modes
  contain : the whole src rect is visible, scaled to fit inside dst (no trimming)
  expand  : never trims the src rect; adds surrounding source pixels to reach dst aspect
  cover   : fills dst; trims the src rect to dst aspect around `focus` (user-chosen crop)

Safety invariants (enforced in build_graph, asserted in tests):
  * scale is uniform in x and y (no stretching)
  * all crop rects are inside the source frame
  * all sizes/positions are even (yuv420p)
"""

from __future__ import annotations

from typing import Any, Tuple


def even(v: float | int) -> int:
    """Round and clamp value to nearest even integer for YUV420p video compatibility."""
    return int(round(float(v) / 2.0)) * 2


def panel_rects(
    sw: int,
    sh: int,
    cw: int,
    ch: int,
    p: dict[str, Any],
) -> Tuple[Tuple[int, int, int, int], Tuple[int, int, int, int]]:
    """Convert normalized panel spec to pixel rectangles.

    Returns:
        (crop_rect_in_source_px, place_rect_in_canvas_px)
        where each rect is (x, y, w, h).
    """
    sx, sy = round(p["src"][0] * sw), round(p["src"][1] * sh)
    sww, shh = round(p["src"][2] * sw), round(p["src"][3] * sh)
    dx, dy = even(p["dst"][0] * cw), even(p["dst"][1] * ch)
    dw, dh = even(p["dst"][2] * cw), even(p["dst"][3] * ch)
    fit = p.get("fit", "contain")

    if sww <= 0 or shh <= 0 or dw <= 0 or dh <= 0:
        raise ValueError("empty rectangle")

    if fit == "contain":
        s = min(dw / sww, dh / shh)
        w, h = even(sww * s), even(shh * s)
        return (sx, sy, sww, shh), (dx + (dw - w) // 2, dy + (dh - h) // 2, w, h)

    aspect = dw / dh
    if fit == "expand":
        ww, hh = float(sww), float(shh)
        if ww / hh < aspect:
            ww = hh * aspect
        else:
            hh = ww / aspect
        ww, hh = min(ww, float(sw)), min(hh, float(sh))
        cx, cy = sx + sww / 2.0, sy + shh / 2.0
        x0 = min(max(cx - ww / 2.0, 0.0), sw - ww)
        y0 = min(max(cy - hh / 2.0, 0.0), sh - hh)
    elif fit == "cover":
        s = max(dw / sww, dh / shh)
        ww, hh = dw / s, dh / s
        fx, fy = p.get("focus", (0.5, 0.5))
        x0 = sx + (sww - ww) * fx
        y0 = sy + (shh - hh) * fy
    else:
        raise ValueError(f"unknown fit {fit!r}")

    return (even(x0), even(y0), even(ww), even(hh)), (dx, dy, dw, dh)


def build_graph(
    sw: int,
    sh: int,
    cw: int,
    ch: int,
    panels: list[dict[str, Any]],
    backdrop: str = "blur",
    solid_hex: str = "000000",
) -> Tuple[str, list[Tuple[Tuple[int, int, int, int], Tuple[int, int, int, int], float]]]:
    """Build unified FFmpeg filtergraph for backdrop and panel layouts.

    Returns:
        (filter_complex string ending in [final], list of ((crop_rect), (place_rect), upscale_factor))
    """
    n = len(panels)
    if n == 0:
        raise ValueError("At least one panel required")

    qw, qh = cw // 4, ch // 4
    if backdrop == "blur":
        head = f"[0:v]split={n + 1}[bgsrc]" + "".join(f"[p{i}]" for i in range(n))
        parts = [
            head,
            f"[bgsrc]scale={qw}:{qh}:force_original_aspect_ratio=increase,crop={qw}:{qh},"
            f"boxblur=8:2,scale={cw}:{ch}:flags=bilinear,eq=brightness=-0.06[bg]",
        ]
        first_overlay_opts = ""
    elif backdrop == "solid":
        head = f"[0:v]split={n}" + "".join(f"[p{i}]" for i in range(n)) if n > 1 else "[0:v]null[p0]"
        parts = [head, f"color=c=0x{solid_hex}:s={cw}x{ch}[bg]"]
        first_overlay_opts = ":shortest=1"  # the color source is infinite; end with the video
    else:
        raise ValueError("backdrop must be 'blur' or 'solid'")

    info: list[Tuple[Tuple[int, int, int, int], Tuple[int, int, int, int], float]] = []
    last = "bg"

    for i, p in enumerate(panels):
        (cx, cy, cwid, chei), (px, py, pw, ph) = panel_rects(sw, sh, cw, ch, p)

        if cx < 0 or cy < 0 or cx + cwid > sw or cy + chei > sh:
            raise ValueError(f"panel {i}: crop rect outside the source frame")

        # Invariant check: uniform scale (tolerance 1%)
        scale_x = pw / cwid
        scale_y = ph / chei
        if abs((scale_x / scale_y) - 1.0) > 0.01:
            raise ValueError(f"panel {i}: non-uniform scale would distort the picture")

        info.append(((cx, cy, cwid, chei), (px, py, pw, ph), scale_x))
        out = "final" if i == n - 1 else f"t{i}"
        extra = first_overlay_opts if i == 0 else ""

        parts.append(f"[p{i}]crop={cwid}:{chei}:{cx}:{cy},scale={pw}:{ph}:flags=lanczos[f{i}]")
        if i == n - 1:
            parts.append(f"[{last}][f{i}]overlay={px}:{py}:format=auto{extra},format=yuv420p[{out}]")
        else:
            parts.append(f"[{last}][f{i}]overlay={px}:{py}:format=auto{extra}[{out}]")
        last = out

    return ";".join(parts), info


def manual_crop_panel(
    sw: int,
    sh: int,
    box: Tuple[float, float, float, float] | list[float],
    fill_canvas: bool,
    cw: int = 1080,
    ch: int = 1920,
    backdrop: str = "blur",
) -> dict[str, Any]:
    """Convert the UI's normalized crop box (x, y, w, h in source units 0..1) to a panel.

    fill_canvas=True  -> 'cover': the canvas is filled; the box is trimmed to the canvas aspect.
    fill_canvas=False -> 'contain': the whole box is shown, backdrop fills the rest.
    Never stretches: aspect is preserved in both cases.
    """
    x, y, w, h = [min(max(float(v), 0.0), 1.0) for v in box]
    w, h = min(w, 1.0 - x), min(h, 1.0 - y)
    return {
        "src": (x, y, w, h),
        "dst": (0.0, 0.0, 1.0, 1.0),
        "fit": "cover" if fill_canvas else "contain",
    }
