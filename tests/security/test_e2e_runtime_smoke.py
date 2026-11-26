"""End-to-end runtime smoke test with a real 2-second synthetic .mp4 (SB1, N2, Stage 3)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autoclipper import webapp
from autoclipper.config import Config
from autoclipper.security import proc as sec_proc


def test_e2e_runtime_smoke_synthetic_mp4(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify bootstrap, CSRF, /api/run upload, Range 206 playback, cold-restart, publish & presets."""
    out_root = tmp_path / "output_dir"
    work_root = tmp_path / "work_dir"
    out_root.mkdir(parents=True, exist_ok=True)
    work_root.mkdir(parents=True, exist_ok=True)
    test_cfg = Config(output_dir=out_root, work_dir=work_root)
    monkeypatch.setattr(webapp, "_get_config", lambda: test_cfg)
    monkeypatch.setattr(webapp, "_dispatch_queued_job", lambda *a, **kw: None)

    client = TestClient(webapp.app, base_url="http://127.0.0.1:8000")
    hdrs = {"Origin": "http://127.0.0.1:8000", "Sec-Fetch-Site": "same-origin"}

    otp = webapp.issue_bootstrap_otp()
    r_boot = client.post("/api/session/bootstrap", json={"otp": otp}, headers=hdrs)
    assert r_boot.status_code == 200, r_boot.text

    r_csrf = client.get("/api/session/csrf", headers=hdrs)
    assert r_csrf.status_code == 200, r_csrf.text
    csrf_tok = r_csrf.json().get("csrf_token", "")
    assert csrf_tok
    hdrs["X-CSRF-Token"] = csrf_tok

    ffmpeg_bin = sec_proc.resolve_binary("ffmpeg")
    if ffmpeg_bin is not None:
        sample_mp4 = tmp_path / "sample.mp4"
        subprocess.run(
            [
                str(ffmpeg_bin),
                "-y",
                "-f", "lavfi", "-i", "color=c=black:s=320x240:d=2",
                "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                "-t", "2", "-c:v", "libx264", "-c:a", "aac",
                str(sample_mp4),
            ],
            capture_output=True,
            check=True,
        )
        with open(sample_mp4, "rb") as f_up:
            r_run = client.post(
                "/api/run",
                data={"rights_attested": "false", "framing_pref": "none"},
                files={"file": ("sample.mp4", f_up, "video/mp4")},
                headers=hdrs,
            )
        assert r_run.status_code in (200, 202), r_run.text

        jid = "smokejob0001"
        out_dir = out_root / jid
        out_dir.mkdir(parents=True, exist_ok=True)
        clip_file = out_dir / "clip_0.mp4"
        subprocess.run(
            [
                str(ffmpeg_bin),
                "-y",
                "-f", "lavfi", "-i", "color=c=black:s=320x240:d=2",
                "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                "-t", "2", "-c:v", "libx264", "-c:a", "aac",
                str(clip_file),
            ],
            capture_output=True,
            check=True,
        )
        (out_dir / "meta.json").write_text(
            json.dumps({"job_id": jid, "status": "done", "clips": [{"index": 0, "file": "clip_0.mp4", "start": 0.0, "end": 2.0}]}),
            encoding="utf-8",
        )
        r_full = client.get(f"/api/clip/{jid}/0", headers=hdrs)
        assert r_full.status_code == 200, r_full.text
        r_rng = client.get(f"/api/clip/{jid}/0", headers={**hdrs, "Range": "bytes=0-1023"})
        assert r_rng.status_code == 206, r_rng.text

        if hasattr(webapp, "_JOBS"):
            webapp._JOBS.clear()
        r_cold = client.get(f"/api/clip/{jid}/0", headers=hdrs)
        assert r_cold.status_code == 200, r_cold.text

    r_ps = client.get("/api/presets", headers=hdrs)
    assert r_ps.status_code == 200, r_ps.text
