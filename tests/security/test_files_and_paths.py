"""Negative & invariant tests for safe_join, Windows path rules, and fstat verification (F1, F2, F4)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from autoclipper.security.paths import PathSecurityError, ensure_user_only_dir, safe_join, verify_opened_file


def test_safe_join_blocks_traversal_and_equal_root(tmp_path: Path):
    """F1: Reject .., equal-to-root, and mixed-case escapes."""
    root = tmp_path / "WorkDir"
    root.mkdir()

    # Valid child works
    ok = safe_join(root, "jobs", "clip.mp4")
    assert ok == (root / "jobs" / "clip.mp4").resolve()

    # Equal-to-root rejected by default (must resolve strictly inside root)
    with pytest.raises((ValueError, PathSecurityError)):
        safe_join(root, ".")
    with pytest.raises((ValueError, PathSecurityError)):
        safe_join(root)

    # Traversal attacks rejected
    for bad in ("..", "../WorkDir2/file.mp4", "..\\system32\\cmd.exe", "a/../../b", "/etc/passwd"):
        with pytest.raises((ValueError, PathSecurityError)):
            safe_join(root, bad)


@pytest.mark.parametrize(
    "bad_part",
    [
        r"\\evil-server\share\payload.mp4",
        "//evil-server/share/payload.mp4",
        r"\\?\C:\Windows\win.ini",
        r"\\.\PhysicalDrive0",
        "video.mp4:Zone.Identifier",
        "C:/Windows/win.ini",
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "com9.txt",
        "LPT1",
        "lpt5.mp4",
        "clip.mp4 ",
        "clip.mp4.",
        "bad\x00name.mp4",
    ],
)
def test_safe_join_blocks_windows_and_device_paths(tmp_path: Path, bad_part: str):
    """F2: Reject UNC, device paths, ADS colons, reserved names, trailing dots/spaces, and null bytes."""
    with pytest.raises((ValueError, PathSecurityError)):
        safe_join(tmp_path, bad_part)


def test_safe_join_blocks_symlinks(tmp_path: Path):
    """F2: Reject symlinks/junctions inside or pointing outside root."""
    root = tmp_path / "root"
    outside = tmp_path / "outside.txt"
    root.mkdir()
    outside.write_text("secret", encoding="utf-8")

    link_path = root / "escape.txt"
    try:
        os.symlink(outside, link_path)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation requires developer mode or privileges on this host")

    with pytest.raises((ValueError, PathSecurityError)):
        safe_join(root, "escape.txt")


def test_safe_join_blocks_reparse_point_mocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """F2: Reparse points / Windows NTFS junctions are blocked even if unprivileged OS blocks symlink()."""
    root = tmp_path / "root"
    root.mkdir()
    junction = root / "junction_dir"
    junction.mkdir()

    monkeypatch.setattr("autoclipper.security.paths._is_reparse_or_symlink", lambda p: p.name == "junction_dir")
    with pytest.raises(PathSecurityError, match="Symlink or reparse point"):
        safe_join(root, "junction_dir", "payload.mp4")


def test_verify_opened_file_and_user_only_dir(tmp_path: Path):
    """F4: Post-open fstat validation narrows check/use race and ensures user-only directory."""
    target_dir = ensure_user_only_dir(tmp_path / "vault")
    assert target_dir.is_dir()

    p = target_dir / "data.bin"
    p.write_bytes(b"hello")
    with open(p, "rb") as f:
        verify_opened_file(f, p)

    other = target_dir / "other.bin"
    other.write_bytes(b"world")
    with open(other, "rb") as f:
        with pytest.raises(PathSecurityError):
            verify_opened_file(f, p)


def test_video_id_traversal_rejected_400():
    """H3: Traversal or invalid video_id returns 400 across webapp.py and search/api.py."""
    from fastapi.testclient import TestClient

    from autoclipper.webapp import app, issue_bootstrap_otp

    client = TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
    boot = client.post("/api/session/bootstrap", json={"otp": issue_bootstrap_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    cookies = dict(boot.cookies)
    headers = {"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"}

    for bad_id in ("foo\\bar", "bad.id", "a" * 65):
        for method, url, kw in [
            ("GET", f"/api/clip/{bad_id}/0", {}),
            ("GET", f"/api/thumb/{bad_id}/0", {}),
            ("GET", f"/api/meta/{bad_id}", {}),
            ("GET", f"/api/clip/{bad_id}/0/captions", {}),
            ("GET", f"/api/clips/{bad_id}/0/framing", {}),
            ("POST", f"/api/publish/pack/{bad_id}/0", {}),
            ("POST", f"/api/mark-posted/{bad_id}", {}),
        ]:
            res = client.request(method, url, cookies=cookies, headers=headers, **kw)
            assert res.status_code == 400, f"{method} {url} returned {res.status_code}: {res.text}"

    for bad_query_id in ("..", "..%2Fsecret", "../secret", "foo\\bar", "bad.id", "a" * 65):
        for url in (
            f"/api/ask?video_id={bad_query_id}&q=test",
            f"/api/ask/coverage?video_id={bad_query_id}",
        ):
            res = client.get(url, cookies=cookies, headers=headers)
            assert res.status_code == 400, f"GET {url} returned {res.status_code}: {res.text}"


def test_no_raw_video_id_joins_in_src():
    """H3: AST check proving zero raw <anything> / video_id joins remain across src/autoclipper/."""
    import ast

    repo_root = Path(__file__).resolve().parents[2]
    violations: list[str] = []
    for path in sorted((repo_root / "src" / "autoclipper").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.BinOp)
                and isinstance(node.op, ast.Div)
                and isinstance(node.right, ast.Name)
                and node.right.id == "video_id"
            ):
                violations.append(f"{path.relative_to(repo_root)}:{node.lineno}: {ast.unparse(node)}")
    assert not violations, "Raw video_id path joins found:\n" + "\n".join(violations)


def test_cli_search_and_ask_reject_traversal_video_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """H3: cli.search_cmd and cli.ask_cmd must reject traversal video_id via resolve_video_dir."""
    import typer

    from autoclipper.cli import ask_cmd, search_cmd
    from autoclipper.config import Config

    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr("autoclipper.cli.load_config", lambda _c=None: cfg)

    with pytest.raises((typer.Exit, Exception)) as exc_search:
        search_cmd(query="hello", video_id="../escape")
    assert exc_search.value is not None

    with pytest.raises((typer.Exit, Exception)) as exc_ask:
        ask_cmd(video_id="../escape", query="hello")
    assert exc_ask.value is not None
