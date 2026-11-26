"""Phase 2 negative & security tests: Path traversal, upload disk floor, byte cap, CDR quarantine, and rights gate."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from autoclipper.config import Config


@pytest.fixture(scope="module")
def client():
    from autoclipper.webapp import app

    return TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)


def _bootstrap_auth(client: TestClient) -> tuple[dict[str, str], dict[str, str]]:
    from autoclipper.webapp import issue_bootstrap_otp

    otp = issue_bootstrap_otp()
    res = client.post(
        "/api/session/bootstrap",
        json={"otp": otp},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert res.status_code == 200, f"Bootstrap failed: {res.status_code} {res.text}"
    csrf_token = res.json()["csrf_token"]
    return dict(res.cookies), {"X-CSRF-Token": csrf_token, "Sec-Fetch-Site": "same-origin"}


def _valid_mp4_header() -> bytes:
    # Minimal ISO BMFF ftyp box header (12+ bytes)
    return b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 64


def test_upload_filename_traversal_rejected(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """F1/F2: Upload with traversal/disallowed filename like '../../evil.py' must be rejected (400/422)."""
    cookies, headers = _bootstrap_auth(client)
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr("autoclipper.webapp._get_config", lambda: cfg)

    res = client.post(
        "/api/run",
        cookies=cookies,
        headers=headers,
        files={"file": ("../../evil.py", _valid_mp4_header(), "video/mp4")},
        data={"rights_attested": "true"},
    )
    assert res.status_code in (400, 415, 422), f"Expected rejection for '../../evil.py', got {res.status_code}: {res.text}"
    assert not (tmp_path / "evil.py").exists()
    assert not (cfg.resolved_work_dir / "evil.py").exists()


def test_preset_import_name_traversal_rejected(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """F1/F2: Preset import with name='../../evil' must be rejected and never write outside presets dir."""
    cookies, headers = _bootstrap_auth(client)
    presets_dir = tmp_path / "presets"
    presets_dir.mkdir()
    monkeypatch.setattr("autoclipper.presets._resolve_presets_dir", lambda: presets_dir)

    res = client.post(
        "/api/preset/import",
        cookies=cookies,
        headers=headers,
        json={
            "preset_data": {
                "name": "../../evil",
                "aspect_ratio": "9:16",
            }
        },
    )
    assert res.status_code in (400, 422), f"Expected 400/422 for traversal preset name, got {res.status_code}: {res.text}"
    assert not (tmp_path / "evil.json").exists()


def test_upload_oversized_returns_413_and_cleans_partial(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """R5: Streaming upload exceeding max_upload_bytes must abort with 413 and delete partial file."""
    cookies, headers = _bootstrap_auth(client)
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr(cfg, "max_upload_bytes", 128, raising=False)
    monkeypatch.setattr("autoclipper.webapp._get_config", lambda: cfg)

    big_payload = _valid_mp4_header() + (b"A" * 512)
    res = client.post(
        "/api/run",
        cookies=cookies,
        headers=headers,
        files={"file": ("big_clip.mp4", big_payload, "video/mp4")},
        data={"rights_attested": "true"},
    )
    assert res.status_code == 413, f"Expected 413 for oversized upload, got {res.status_code}: {res.text}"
    upload_dir = cfg.resolved_work_dir / "_uploads"
    quarantine_dir = cfg.resolved_work_dir / "quarantine"
    if upload_dir.exists():
        assert list(upload_dir.iterdir()) == []
    if quarantine_dir.exists():
        assert list(quarantine_dir.iterdir()) == []


def test_upload_bad_magic_bytes_returns_415_without_subprocess(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """F3: Bad magic bytes must be rejected with 415 before spawning ffprobe/ffmpeg and log quarantine_rejected."""
    cookies, headers = _bootstrap_auth(client)
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr("autoclipper.webapp._get_config", lambda: cfg)

    proc_called = False

    def _fail_if_called(*args, **kwargs):
        nonlocal proc_called
        proc_called = True
        raise AssertionError("Subprocess must not be spawned on bad magic bytes")

    monkeypatch.setattr("autoclipper.security.proc.run", _fail_if_called)
    monkeypatch.setattr("autoclipper.security.proc.launch_sandboxed", _fail_if_called)

    res = client.post(
        "/api/run",
        cookies=cookies,
        headers=headers,
        files={"file": ("fake.mp4", b"MZ\x90\x00NOT_A_VIDEO_FILE_AT_ALL", "video/mp4")},
        data={"rights_attested": "true"},
    )
    assert res.status_code == 415, f"Expected 415 for bad magic bytes, got {res.status_code}: {res.text}"
    assert not proc_called
    assert "quarantine_rejected" in caplog.text


def test_upload_low_disk_returns_507(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """R4: Upload when disk space is below min_free_gb must fail with 507 Insufficient Storage."""
    cookies, headers = _bootstrap_auth(client)
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output", min_free_gb=15.0)
    monkeypatch.setattr("autoclipper.webapp._get_config", lambda: cfg)

    Usage = shutil._ntuple_diskusage
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: Usage(100 * 1024**3, 99 * 1024**3, 1 * 1024**3))

    res = client.post(
        "/api/run",
        cookies=cookies,
        headers=headers,
        files={"file": ("clip.mp4", _valid_mp4_header(), "video/mp4")},
        data={"rights_attested": "true"},
    )
    assert res.status_code == 507, f"Expected 507 for low disk, got {res.status_code}: {res.text}"


def test_upload_ffprobe_failure_returns_422_no_stderr_leak(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """F3: ffprobe failure must return 422, delete quarantine file, log quarantine_rejected, and never leak stderr."""
    cookies, headers = _bootstrap_auth(client)
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr("autoclipper.webapp._get_config", lambda: cfg)

    secret_stderr = "SECRET_FFPROBE_STDERR_C:\\Users\\victim\\internal.mp4"

    def _mock_proc_run(cmd, *args, **kwargs):
        return subprocess.CompletedProcess(cmd, returncode=1, stdout="", stderr=secret_stderr)

    monkeypatch.setattr("autoclipper.security.proc.run", _mock_proc_run)
    monkeypatch.setattr("autoclipper.security.proc.launch_sandboxed", _mock_proc_run)

    res = client.post(
        "/api/run",
        cookies=cookies,
        headers=headers,
        files={"file": ("corrupt.mp4", _valid_mp4_header(), "video/mp4")},
        data={"rights_attested": "true"},
    )
    assert res.status_code == 422, f"Expected 422 on ffprobe failure, got {res.status_code}: {res.text}"
    assert secret_stderr not in res.text
    assert "SECRET_FFPROBE_STDERR" not in res.text
    assert "quarantine_rejected" in caplog.text
    quarantine_dir = cfg.resolved_work_dir / "quarantine"
    if quarantine_dir.exists():
        assert list(quarantine_dir.iterdir()) == []


def test_upload_cdr_ffmpeg_failure_returns_422_no_stderr_leak(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """F3: CDR transcode failure must return 422, clean temp files, log quarantine_rejected, and not leak stderr."""
    cookies, headers = _bootstrap_auth(client)
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr("autoclipper.webapp._get_config", lambda: cfg)

    probe_json = json.dumps({
        "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": 1280, "height": 720},
            {"codec_type": "audio", "codec_name": "aac"},
        ],
        "format": {"duration": "12.5"},
    })
    secret_ffmpeg_stderr = "SECRET_FFMPEG_INTERNAL_ERROR_XYZ"

    def _mock_proc_run(cmd, *args, **kwargs):
        exe = Path(cmd[0]).stem.lower()
        if "ffprobe" in exe:
            return subprocess.CompletedProcess(cmd, returncode=0, stdout=probe_json, stderr="")
        return subprocess.CompletedProcess(cmd, returncode=1, stdout="", stderr=secret_ffmpeg_stderr)

    monkeypatch.setattr("autoclipper.security.proc.run", _mock_proc_run)
    monkeypatch.setattr("autoclipper.security.proc.launch_sandboxed", _mock_proc_run)

    res = client.post(
        "/api/run",
        cookies=cookies,
        headers=headers,
        files={"file": ("cdr_fail.mp4", _valid_mp4_header(), "video/mp4")},
        data={"rights_attested": "true"},
    )
    assert res.status_code == 422, f"Expected 422 on CDR failure, got {res.status_code}: {res.text}"
    assert "SECRET_FFMPEG_INTERNAL_ERROR_XYZ" not in res.text
    assert "quarantine_rejected" in caplog.text
    quarantine_dir = cfg.resolved_work_dir / "quarantine"
    if quarantine_dir.exists():
        assert list(quarantine_dir.iterdir()) == []


def test_unapproved_url_returns_403_before_network(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """X1: Unapproved sources.yaml URL on POST /api/run must fail closed with 403 before any network request."""
    cookies, headers = _bootstrap_auth(client)
    sources_yaml = tmp_path / "sources.yaml"
    sources_yaml.write_text("sources:\n  - channel_id: UC_APPROVED_ONLY\n    name: Approved\n", encoding="utf-8")
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr("autoclipper.webapp._get_config", lambda: cfg)

    with patch("yt_dlp.YoutubeDL") as mock_ydl:
        res = client.post(
            "/api/run",
            cookies=cookies,
            headers=headers,
            data={"source": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
        )
        assert res.status_code == 403, f"Expected 403 for unapproved URL, got {res.status_code}: {res.text}"
        mock_ydl.assert_not_called()


def test_housekeeping_sweep_preserves_uploads_and_active_jobs(tmp_path: Path):
    """F1/F4: housekeeping.sweep() must never delete _uploads/ or active job directories."""
    from autoclipper import housekeeping
    from autoclipper.job_queue import JobQueue

    work_root = tmp_path / "work"
    uploads_dir = work_root / "_uploads"
    active_dir = work_root / "active_vid_123"
    stale_dir = work_root / "stale_vid_999"
    for d in (uploads_dir, active_dir, stale_dir):
        d.mkdir(parents=True)
        (d / "data.bin").write_bytes(b"X" * 1024)

    # Set stale_dir older than active_dir
    os.utime(uploads_dir, (1000, 1000))
    os.utime(active_dir, (2000, 2000))
    os.utime(stale_dir, (3000, 3000))

    jq = JobQueue(db_path=work_root / "jobs.db")
    jq.enqueue("job_active_1", source="https://youtube.com/watch?v=active_vid_123", config={}, video_id="active_vid_123")
    jq.update_job_status("job_active_1", "running")

    with patch("autoclipper.housekeeping.free_gb", side_effect=[1.0, 1.0, 20.0]):
        housekeeping.evict_oldest_work(work_root, roots=[work_root], min_free_gb=15.0, queue=jq)

    assert uploads_dir.exists(), "_uploads must never be evicted"
    assert active_dir.exists(), "Active job directory must never be evicted"
    assert not stale_dir.exists(), "Stale inactive directory should be evicted"


def test_ingest_local_no_symlink(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """F2/F4: ingest() local file must never call os.symlink."""
    from autoclipper.ingest import ingest

    sources_yaml = tmp_path / "sources.yaml"
    sources_yaml.write_text("sources:\n  - name: LocalTest\n", encoding="utf-8")
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work")
    video_file = tmp_path / "sample.mp4"
    video_file.write_bytes(_valid_mp4_header())

    def _no_symlink(*args, **kwargs):
        raise AssertionError("os.symlink must not be called")

    monkeypatch.setattr(os, "symlink", _no_symlink)
    with patch("autoclipper.ingest.get_duration", return_value=10.0):
        ingested = ingest(str(video_file), cfg, source_name="LocalTest")
    assert ingested.source_path.exists()
    assert not ingested.source_path.is_symlink()


def test_cta_upload_rejects_disallowed_extensions_and_traversal(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """H2: cta_image/cta_media must reject .exe/.html and traversal filenames (400/415)."""
    cookies, headers = _bootstrap_auth(client)
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr("autoclipper.webapp._get_config", lambda: cfg)

    for fname, field in [("payload.exe", "cta_image"), ("page.html", "cta_media"), ("../../evil.png", "cta_image")]:
        res = client.post(
            "/api/run",
            cookies=cookies,
            headers=headers,
            files={field: (fname, b"MZ\x90\x00evil", "application/octet-stream")},
            data={"source": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "rights_attested": "true"},
        )
        assert res.status_code in (400, 415), f"Expected 400/415 for {field}={fname}, got {res.status_code}: {res.text}"
        assert not (tmp_path / "evil.png").exists()


def test_cta_image_bad_magic_bytes_returns_415(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """H2: Fake PNG magic bytes on cta_image must return 415 and log quarantine_rejected."""
    cookies, headers = _bootstrap_auth(client)
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr("autoclipper.webapp._get_config", lambda: cfg)

    res = client.post(
        "/api/run",
        cookies=cookies,
        headers=headers,
        files={"cta_image": ("logo.png", b"MZ\x90\x00NOT_A_PNG", "image/png")},
        data={"source": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "rights_attested": "true"},
    )
    assert res.status_code == 415, f"Expected 415 for fake PNG, got {res.status_code}: {res.text}"
    assert "quarantine_rejected" in caplog.text


def test_cta_upload_oversized_returns_413(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """H2: Oversized CTA image upload returns 413 and cleans up quarantine files."""
    cookies, headers = _bootstrap_auth(client)
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr(cfg, "max_upload_bytes", 128, raising=False)
    monkeypatch.setattr("autoclipper.webapp._get_config", lambda: cfg)

    big_png = b"\x89PNG\r\n\x1a\n" + (b"\x00" * 512)
    res = client.post(
        "/api/run",
        cookies=cookies,
        headers=headers,
        files={"cta_image": ("big.png", big_png, "image/png")},
        data={"source": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "rights_attested": "true"},
    )
    assert res.status_code == 413, f"Expected 413 for oversized CTA upload, got {res.status_code}"
    q_dir = cfg.resolved_work_dir / "quarantine"
    if q_dir.exists():
        assert list(q_dir.iterdir()) == []


def test_cta_image_disarm_strips_exif_and_text_chunks(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """H2: Valid CTA image is Pillow-disarmed, stripped of EXIF/text metadata, and saved to UUID filename."""
    import io

    from PIL import Image, PngImagePlugin

    cookies, headers = _bootstrap_auth(client)
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr("autoclipper.webapp._get_config", lambda: cfg)

    captured_cta_paths: list[Path | None] = []

    def _fake_pipeline(*args, **kwargs):
        # cta_image_path is arg index 15 in _run_pipeline
        captured_cta_paths.append(args[15])

    monkeypatch.setattr("autoclipper.webapp._run_pipeline", _fake_pipeline)

    img = Image.new("RGBA", (32, 32), (255, 0, 0, 255))
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Comment", "SECRET_EXIF_PAYLOAD")
    buf = io.BytesIO()
    img.save(buf, format="PNG", pnginfo=meta)

    res = client.post(
        "/api/run",
        cookies=cookies,
        headers=headers,
        files={"cta_image": ("brand.png", buf.getvalue(), "image/png")},
        data={"source": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "rights_attested": "true"},
    )
    assert res.status_code == 200, res.text
    import time as _time

    for _ in range(40):
        if captured_cta_paths:
            break
        _time.sleep(0.05)
    assert captured_cta_paths and captured_cta_paths[0] is not None
    disarmed_path = captured_cta_paths[0]
    assert disarmed_path.is_file()
    assert "brand" not in disarmed_path.name
    raw_bytes = disarmed_path.read_bytes()
    assert b"SECRET_EXIF_PAYLOAD" not in raw_bytes
    q_dir = cfg.resolved_work_dir / "quarantine"
    if q_dir.exists():
        assert list(q_dir.iterdir()) == []


def test_preset_import_rejects_extra_keys_with_422(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """N3: Preset(extra='forbid') must reject unknown extra keys inside preset_data with 422."""
    cookies, headers = _bootstrap_auth(client)
    presets_dir = tmp_path / "presets"
    presets_dir.mkdir()
    monkeypatch.setattr("autoclipper.presets._resolve_presets_dir", lambda: presets_dir)

    res = client.post(
        "/api/preset/import",
        cookies=cookies,
        headers=headers,
        json={
            "preset_data": {
                "name": "valid_kit",
                "label": "Valid Kit",
                "unexpected_evil_key": "injected",
            }
        },
    )
    assert res.status_code == 422, f"Expected 422 for extra key in preset_data, got {res.status_code}: {res.text}"
    assert not (presets_dir / "valid_kit.json").exists()


def test_cta_image_and_video_served_after_jobs_cleared(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """N3/H2: api_cta_image and api_cta_video must serve quarantined <upload_dir>/<uuid>/<uuid>.* even after _JOBS reset."""
    import uuid

    from autoclipper import webapp as webapp_mod
    from autoclipper.job_queue import JobQueue

    cookies, headers = _bootstrap_auth(client)
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr("autoclipper.webapp._get_config", lambda: cfg)

    q = JobQueue(db_path=cfg.resolved_work_dir / "jobs.db")
    monkeypatch.setattr(webapp_mod, "_QUEUE", q)

    upload_dir = cfg.resolved_work_dir / "_uploads"
    img_dir = upload_dir / uuid.uuid4().hex
    vid_dir = upload_dir / uuid.uuid4().hex
    img_dir.mkdir(parents=True)
    vid_dir.mkdir(parents=True)
    img_path = img_dir / f"{uuid.uuid4().hex}.png"
    vid_path = vid_dir / f"{uuid.uuid4().hex}.mp4"
    img_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    vid_path.write_bytes(_valid_mp4_header())

    job_id = webapp_mod._new_job("cta_restart_vid", source="local.mp4")
    q.record_artifact(job_id, "upload", "cta_image", img_path)
    q.record_artifact(job_id, "upload", "cta_video", vid_path)

    # Simulate cold server restart by clearing in-memory _JOBS
    with webapp_mod._JOBS_LOCK:
        webapp_mod._JOBS.clear()

    r_img = client.get(f"/api/cta-image/{job_id}", cookies=cookies, headers=headers)
    assert r_img.status_code == 200, f"Expected 200 for CTA image after restart, got {r_img.status_code}: {r_img.text}"

    r_vid = client.get(f"/api/cta-video/{job_id}", cookies=cookies, headers=headers)
    assert r_vid.status_code == 200, f"Expected 200 for CTA video after restart, got {r_vid.status_code}: {r_vid.text}"
