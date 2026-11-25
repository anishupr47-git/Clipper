import struct
from pathlib import Path

from PIL import Image

from scripts.generate_icon import (
    ICO_SIZES,
    build_master_icon,
    draw_geometric_fallback_mark,
    generate_icon,
)


def test_repo_icon_asset_exists_and_valid():
    """Verify that the repository-committed autoclipper.ico is valid and multi-layered."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    ico_path = repo_root / "assets" / "icons" / "autoclipper.ico"

    assert ico_path.is_file(), f"Expected icon file at {ico_path}"
    assert ico_path.stat().st_size > 1000, "ICO file is unexpectedly small"

    # Verify binary Windows ICO header (magic: 0, type: 1)
    with ico_path.open("rb") as f:
        magic, ico_type, count = struct.unpack("<HHH", f.read(6))
        assert magic == 0, "Invalid ICO magic header"
        assert ico_type == 1, "Header does not indicate Windows ICO format"
        assert count == 6, f"Expected 6 layers, got {count}"

    # Verify Pillow can open and parse all 6 layer sizes
    im = Image.open(ico_path)
    sizes = im.info.get("sizes", set())
    expected_sizes = {(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}
    assert sizes == expected_sizes, f"Sizes mismatch: {sizes} vs {expected_sizes}"


def test_generate_icon_creates_valid_ico(tmp_path: Path):
    """Test full synthesis pipeline to a temporary destination."""
    out_ico = tmp_path / "custom.ico"
    out_png = tmp_path / "custom.png"

    res = generate_icon(out_ico, output_png_path=out_png)
    assert res == out_ico
    assert out_ico.is_file()
    assert out_png.is_file()

    # Assert ICO sizes
    ico = Image.open(out_ico)
    assert ico.info.get("sizes") == set(ICO_SIZES)

    # Assert PNG dimensions
    png = Image.open(out_png)
    assert png.size == (256, 256)
    assert png.mode == "RGBA"


def test_fallback_geometric_rendering_without_logo():
    """Verify that when logo.png is missing, procedural geometry renders cleanly."""
    fallback_mark = draw_geometric_fallback_mark(size=320)
    assert fallback_mark.size == (320, 320)
    assert fallback_mark.mode == "RGBA"

    # Verify master canvas compositing with no source logo
    master = build_master_icon(size=512, source_logo=None)
    assert master.size == (512, 512)
    assert master.mode == "RGBA"

    # Check that pixels are not completely blank
    extrema = master.getextrema()
    # Alpha channel should have both 0 and 255
    assert extrema[3][1] == 255, "Alpha channel must contain visible content"


def test_idempotent_regeneration(tmp_path: Path):
    """Verify that regenerating the icon produces deterministic file output."""
    ico_1 = tmp_path / "icon1.ico"
    ico_2 = tmp_path / "icon2.ico"

    generate_icon(ico_1)
    generate_icon(ico_2)

    assert ico_1.stat().st_size == ico_2.stat().st_size
    assert ico_1.read_bytes() == ico_2.read_bytes()
