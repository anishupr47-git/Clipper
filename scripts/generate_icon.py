#!/usr/bin/env python3
"""
Swiss Brand Icon Asset Synthesizer for AutoClipper.

Synthesizes the minimalist Swiss geometric Clipper mark:
- Stark Obsidian (#0A0A0A) monoline geometric C mark
- International Signal Vermilion (#FF3B00) precision registration dot
- Warm Alabaster (#F7F6F2) rounded squircle with Hairline Stone (#DCDAD2) border
- Exports a multi-layer Windows .ico containing 16, 32, 48, 64, 128, 256px layers.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

import numpy as np
from PIL import Image, ImageDraw


ICO_SIZES: list[tuple[int, int]] = [
    (16, 16),
    (32, 32),
    (48, 48),
    (64, 64),
    (128, 128),
    (256, 256),
]


def extract_mark_from_logo(logo_path: Path) -> Image.Image | None:
    """Extract transparent authentic Clipper mark from logo.png if present."""
    if not logo_path.is_file():
        return None

    try:
        im = Image.open(logo_path).convert("RGBA")
        arr = np.array(im)
        bg = arr[0, 0][:3].astype(int)

        # Detect non-background pixels with smooth anti-aliasing
        diff = np.linalg.norm(arr[:, :, :3].astype(int) - bg, axis=2)
        alpha = np.clip((diff - 8) / 10 * 255, 0, 255).astype(np.uint8)
        arr[:, :, 3] = alpha

        # Isolate icon portion (left of wordmark, typically x < 372)
        mask = arr[:, :, 3] > 20
        icon_mask = mask.copy()
        cut_x = min(372, arr.shape[1])
        icon_mask[:, cut_x:] = False

        y_idx, x_idx = np.where(icon_mask)
        if len(x_idx) == 0 or len(y_idx) == 0:
            return None

        x0, y0, x1, y1 = int(x_idx.min()), int(y_idx.min()), int(x_idx.max()), int(y_idx.max())
        return Image.fromarray(arr).crop((x0, y0, x1 + 1, y1 + 1))
    except Exception:
        return None


def draw_geometric_fallback_mark(size: int = 320) -> Image.Image:
    """Procedurally render the Swiss geometric Clipper mark if logo asset is missing."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Coordinates for geometric stylized C with 45-degree chamfers
    pad = int(size * 0.08)
    w = size - 2 * pad
    thick = int(w * 0.22)
    chamfer = int(w * 0.24)

    # Outer polygon outline of the mark
    p1 = (pad + chamfer, pad)
    p2 = (pad + w, pad)
    p3 = (pad + w - chamfer, pad + chamfer)
    p4 = (pad + thick, pad + chamfer)
    p5 = (pad + thick, pad + w - chamfer)
    p6 = (pad + w - chamfer, pad + w - chamfer)
    p7 = (pad + w, pad + w)
    p8 = (pad + chamfer, pad + w)
    p9 = (pad, pad + w - chamfer)
    p10 = (pad, pad + chamfer)

    draw.polygon([p1, p2, p3, p4, p5, p6, p7, p8, p9, p10], fill=(10, 10, 10, 255))

    # Precision Signal Vermilion registration dot (#FF3B00)
    dot_radius = int(thick * 0.38)
    dot_cx = int(pad + w * 0.62)
    dot_cy = int(pad + w * 0.50)
    draw.ellipse(
        [dot_cx - dot_radius, dot_cy - dot_radius, dot_cx + dot_radius, dot_cy + dot_radius],
        fill=(255, 59, 0, 255),
    )
    return img


def build_master_icon(
    size: int = 512,
    source_logo: Path | None = None,
) -> Image.Image:
    """Compose the complete master 512x512 icon on a Warm Alabaster squircle."""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    # 1. Warm Alabaster squircle (#F7F6F2) with Hairline Stone border (#DCDAD2)
    margin = int(size * 0.035)
    radius = int(size * 0.22)
    border_w = max(2, int(size * 0.006))
    rect = [margin, margin, size - margin, size - margin]

    draw.rounded_rectangle(
        rect,
        radius=radius,
        fill=(247, 246, 242, 255),
        outline=(220, 218, 210, 255),
        width=border_w,
    )

    # 2. Extract or draw mark
    mark = None
    if source_logo and source_logo.is_file():
        mark = extract_mark_from_logo(source_logo)

    if mark is None:
        mark = draw_geometric_fallback_mark(size=int(size * 0.64))
    else:
        # Scale extracted mark smoothly to ~64% of squircle canvas
        target_span = float(size * 0.64)
        scale = target_span / float(max(mark.size))
        new_w = max(1, int(mark.width * scale))
        new_h = max(1, int(mark.height * scale))
        mark = mark.resize((new_w, new_h), Image.Resampling.LANCZOS)

    # 3. Center mark onto squircle
    off_x = (size - mark.width) // 2
    off_y = (size - mark.height) // 2
    canvas.alpha_composite(mark, (off_x, off_y))

    return canvas


def generate_icon(
    output_ico_path: Path | str,
    output_png_path: Path | str | None = None,
    source_logo: Path | str | None = None,
    sizes: Sequence[tuple[int, int]] = ICO_SIZES,
) -> Path:
    """Synthesize master icon and export multi-layer Windows .ico file."""
    ico_p = Path(output_ico_path).resolve()
    ico_p.parent.mkdir(parents=True, exist_ok=True)

    src_logo_p = Path(source_logo).resolve() if source_logo else None
    if src_logo_p is None:
        default_logo = Path(__file__).resolve().parent.parent / "assets" / "logo.png"
        if default_logo.is_file():
            src_logo_p = default_logo

    master = build_master_icon(size=512, source_logo=src_logo_p)

    # Save multi-layer Windows ICO
    # Pillow embeds layers based on the sizes parameter
    master.save(ico_p, format="ICO", sizes=list(sizes))

    if output_png_path:
        png_p = Path(output_png_path).resolve()
        png_p.parent.mkdir(parents=True, exist_ok=True)
        master.resize((256, 256), Image.Resampling.LANCZOS).save(png_p, format="PNG", optimize=True)

    return ico_p


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate AutoClipper Swiss Brand Windows .ico asset.")
    repo_root = Path(__file__).resolve().parent.parent
    default_ico = repo_root / "assets" / "icons" / "autoclipper.ico"
    default_png = repo_root / "assets" / "icons" / "autoclipper.png"
    default_logo = repo_root / "assets" / "logo.png"

    parser.add_argument("--output", "-o", type=Path, default=default_ico, help="Output .ico path")
    parser.add_argument("--png", type=Path, default=default_png, help="Output 256px .png path")
    parser.add_argument("--source", "-s", type=Path, default=default_logo, help="Source logo.png")

    args = parser.parse_args()
    out = generate_icon(args.output, output_png_path=args.png, source_logo=args.source)
    print(f"[OK] Generated Windows icon asset: {out}")
    if args.png:
        print(f"[OK] Generated PNG asset: {args.png}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
