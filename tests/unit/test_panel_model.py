import re
import subprocess
from pathlib import Path

from autoclipper import framing_engine as pm

SW, SH, CW, CH = 1920, 1080, 1080, 1920


def test_contain_full_frame():
    (c, p) = pm.panel_rects(SW, SH, CW, CH, {"src": (0, 0, 1, 1), "dst": (0, 590 / CH, 1, 608 / CH), "fit": "contain"})
    assert c == (0, 0, 1920, 1080) and p[2:] == (1080, 608)


def test_expand_never_trims_facecam():
    p = {"src": (40 / SW, 760 / SH, 480 / SW, 270 / SH), "dst": (0, 0, 1, 672 / CH), "fit": "expand"}
    (x, y, w, h), _ = pm.panel_rects(SW, SH, CW, CH, p)
    assert x <= 40 and y <= 760 and x + w >= 520 and y + h >= 1030


def test_cover_trims_and_is_uniform():
    p = {"src": (40 / SW, 760 / SH, 480 / SW, 270 / SH), "dst": (0, 0, 1, 672 / CH), "fit": "cover"}
    (x, y, w, h), _ = pm.panel_rects(SW, SH, CW, CH, p)
    assert x > 40 or x + w < 520  # side trimmed: this is what 'expand' exists to avoid


def test_fill_9_16_from_16_9_is_608x1080_window():
    panel = pm.manual_crop_panel(SW, SH, (0, 0, 1, 1), fill_canvas=True)
    (x, y, w, h), (px, py, pw, ph) = pm.panel_rects(SW, SH, CW, CH, panel)
    assert (w, h) == (608, 1080) and (pw, ph) == (1080, 1920)


def test_no_stretch_for_odd_box():
    panel = pm.manual_crop_panel(SW, SH, (0.1, 0.1, 0.42, 0.65), fill_canvas=True)  # not 9:16
    (x, y, w, h), (px, py, pw, ph) = pm.panel_rects(SW, SH, CW, CH, panel)
    assert abs((pw / w) / (ph / h) - 1.0) < 0.01


def test_out_of_range_box_is_clamped():
    panel = pm.manual_crop_panel(SW, SH, (0.9, 0.9, 0.5, 0.5), fill_canvas=False)
    g, info = pm.build_graph(SW, SH, CW, CH, [panel])
    (x, y, w, h), _, _ = info[0]
    assert x + w <= SW and y + h <= SH


def test_all_even():
    panel = pm.manual_crop_panel(SW, SH, (0.123, 0.071, 0.377, 0.611), fill_canvas=True)
    (c, p) = pm.panel_rects(SW, SH, CW, CH, panel)
    assert all(v % 2 == 0 for v in c + p)


def test_contain_never_distorts():
    bad = {"src": (0, 0, 1, 1), "dst": (0, 0, 1, 1), "fit": "contain"}
    pm.build_graph(SW, SH, CW, CH, [bad])  # contain never distorts -> OK


def test_real_render_solid_and_blur(tmp_path: Path):
    src_mp4 = tmp_path / "src.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=30", "-t", "1", "-c:v", "libx264", str(src_mp4)],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
    )
    for backdrop in ("blur", "solid"):
        out_mp4 = tmp_path / f"out_{backdrop}.mp4"
        panels = [pm.manual_crop_panel(SW, SH, (0.15, 0, 0.5, 1), fill_canvas=False)]
        g, _ = pm.build_graph(SW, SH, CW, CH, panels, backdrop=backdrop)
        r = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src_mp4), "-filter_complex", g,
             "-map", "[final]", "-t", "1", "-c:v", "libx264", "-preset", "ultrafast", str(out_mp4)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stderr
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(out_mp4)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        ).stdout.strip()
        assert probe.startswith("1080,1920")


def test_real_two_panel_ssim(tmp_path: Path):
    src_mp4 = tmp_path / "src.mp4"
    two_mp4 = tmp_path / "two.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=30", "-t", "1", "-c:v", "libx264", str(src_mp4)],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
    )
    panels = [
        {"src": (40 / SW, 760 / SH, 480 / SW, 270 / SH), "dst": (0, 0, 1, 672 / CH), "fit": "expand"},
        {"src": (0, 0, 1, 1), "dst": (0, 672 / CH, 1, 608 / CH), "fit": "contain"},
    ]
    g, info = pm.build_graph(SW, SH, CW, CH, panels)
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src_mp4), "-filter_complex", g,
         "-map", "[final]", "-c:v", "libx264", "-crf", "12", "-preset", "ultrafast", str(two_mp4)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    (_, sp, _) = info[1]
    res = subprocess.run(
        ["ffmpeg", "-nostdin", "-i", str(two_mp4), "-i", str(src_mp4), "-filter_complex",
         f"[0:v]crop={sp[2]}:{sp[3]}:{sp[0]}:{sp[1]}[a];[1:v]scale={sp[2]}:{sp[3]}:flags=lanczos[b];[a][b]ssim",
         "-f", "null", "-"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    v = float(re.search(r"All:([0-9.]+)", res.stderr).group(1))
    assert v > 0.99, v
