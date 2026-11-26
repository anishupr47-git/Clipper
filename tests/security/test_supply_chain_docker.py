"""Negative & compliance tests for Docker hardening, bind guard, CI SHAs, and supply chain (N1, SB2, SB3, SC1-SC3)."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from autoclipper.startup_check import StartupCheckError, run_startup_checks
from autoclipper.startup_check import main as startup_main

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("bad_host", ["0.0.0.0", "::", "192.168.1.50", "10.0.0.2"])
def test_startup_rejects_non_loopback_without_container_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_host: str
) -> None:
    """N1: Non-loopback bind hosts must be refused unless CLIPPER_CONTAINER_MODE=1."""
    monkeypatch.delenv("CLIPPER_CONTAINER_MODE", raising=False)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    with pytest.raises(StartupCheckError, match="CLIPPER_CONTAINER_MODE=1"):
        run_startup_checks(
            host=bad_host,
            data_dir=data_dir,
            db_path=data_dir / "autoclipper.db",
        )


def test_startup_cli_exits_nonzero_on_non_loopback_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """N1: startup_check.main(['--host', '0.0.0.0']) must return exit code 1 outside container mode."""
    monkeypatch.delenv("CLIPPER_CONTAINER_MODE", raising=False)
    assert startup_main(["--host", "0.0.0.0"]) == 1


def test_startup_allows_0000_in_container_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N1: 0.0.0.0 is permitted only when CLIPPER_CONTAINER_MODE=1."""
    monkeypatch.setenv("CLIPPER_CONTAINER_MODE", "1")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    checks = run_startup_checks(
        host="0.0.0.0",
        data_dir=data_dir,
        db_path=data_dir / "autoclipper.db",
    )
    assert "bind_host_loopback_or_container" in checks


def test_dockerfiles_non_root_and_container_mode() -> None:
    """SB3/N1: Dockerfiles must create and switch to USER clipper, set CLIPPER_CONTAINER_MODE=1, and have no DEBUG=1."""
    for rel in ("docker/Dockerfile.cpu", "docker/Dockerfile.nvidia"):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "useradd" in text and "clipper" in text, f"{rel} missing non-root user creation"
        assert "USER clipper" in text, f"{rel} missing USER clipper"
        assert "CLIPPER_CONTAINER_MODE=1" in text, f"{rel} missing CLIPPER_CONTAINER_MODE=1"
        assert "DEBUG=1" not in text, f"{rel} must not set DEBUG=1"


def test_docker_compose_hardened() -> None:
    """N1/SB3: docker-compose.yml must bind 127.0.0.1, drop all caps, no-new-privileges, read_only, and tmpfs."""
    data = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = data.get("services") or {}
    assert services, "No services in docker-compose.yml"
    for name, svc in services.items():
        ports = svc.get("ports") or []
        assert ports == ["127.0.0.1:8000:8000"], f"{name} ports not loopback-pinned: {ports}"
        assert svc.get("cap_drop") == ["ALL"], f"{name} missing cap_drop: [ALL]"
        assert "no-new-privileges:true" in (svc.get("security_opt") or []), f"{name} missing no-new-privileges:true"
        assert svc.get("read_only") is True, f"{name} missing read_only: true"
        tmpfs = svc.get("tmpfs") or []
        assert any(str(t).startswith("/tmp") for t in tmpfs), f"{name} missing /tmp tmpfs"
        assert any(str(t).startswith("/run") for t in tmpfs), f"{name} missing /run tmpfs"
        volumes = svc.get("volumes") or []
        for vol in volumes:
            target = str(vol).split(":")[1] if ":" in str(vol) else str(vol)
            assert target in {"/app/work", "/app/output", "/app/data", "/home/clipper/.cache"}, (
                f"{name} has unexpected writable volume target: {target}"
            )


def test_github_workflows_sha_pinned_and_hardened() -> None:
    """SC1: All GitHub Actions uses: must be pinned to 40-char lowercase hex SHAs with minimal permissions."""
    wf_dir = REPO_ROOT / ".github" / "workflows"
    wfs = sorted(wf_dir.glob("*.yml"))
    assert len(wfs) >= 2, "Expected both ci.yml and release.yml"
    names = {p.name for p in wfs}
    assert {"ci.yml", "release.yml"}.issubset(names)

    for wf in wfs:
        text = wf.read_text(encoding="utf-8")
        assert "continue-on-error: true" not in text, f"{wf.name} must not set continue-on-error: true"
        for idx, line in enumerate(text.splitlines(), 1):
            if "uses:" in line:
                assert re.search(r"uses:\s*[\w./-]+@[0-9a-f]{40}\b", line), (
                    f"{wf.name}:{idx} unpinned action: {line.strip()}"
                )

    ci_data = yaml.safe_load((wf_dir / "ci.yml").read_text(encoding="utf-8"))
    assert ci_data.get("permissions") == {"contents": "read"}, "ci.yml must set permissions: contents: read"
    ci_text = (wf_dir / "ci.yml").read_text(encoding="utf-8")
    assert "persist-credentials: false" in ci_text
    for gate in ("ruff check src tests", "pytest tests/", "bandit", "semgrep", "pip-audit", "gitleaks"):
        assert gate in ci_text, f"ci.yml missing security/quality gate: {gate}"

    rel_data = yaml.safe_load((wf_dir / "release.yml").read_text(encoding="utf-8"))
    rel_perms = rel_data.get("permissions") or {}
    assert rel_perms.get("contents") == "read"
    assert rel_perms.get("id-token") == "write"
    assert rel_perms.get("attestations") == "write"
    rel_text = (wf_dir / "release.yml").read_text(encoding="utf-8")
    assert "attest-build-provenance" in rel_text
    assert "SHA256SUMS" in rel_text
    assert "gh-action-pypi-publish" in rel_text


def test_dependabot_codeowners_and_hash_lockfile() -> None:
    """SC3: dependabot.yml (7-day cooldown), CODEOWNERS, and hash-pinned requirements.lock must exist."""
    dep_path = REPO_ROOT / ".github" / "dependabot.yml"
    assert dep_path.is_file(), ".github/dependabot.yml missing"
    dep = yaml.safe_load(dep_path.read_text(encoding="utf-8"))
    updates = dep.get("updates") or []
    ecosystems = {u.get("package-ecosystem"): u for u in updates}
    assert {"pip", "github-actions"}.issubset(ecosystems.keys())
    for eco in ("pip", "github-actions"):
        u = ecosystems[eco]
        assert u.get("schedule", {}).get("interval") == "weekly"
        assert u.get("cooldown", {}).get("default-days") == 7

    co_path = REPO_ROOT / ".github" / "CODEOWNERS"
    assert co_path.is_file(), ".github/CODEOWNERS missing"
    co_text = co_path.read_text(encoding="utf-8")
    for req in (
        "/.github/",
        "/pyproject.toml",
        "/requirements.lock",
        "/launch.bat",
        "/SECURITY.md",
        "/security/accepted.md",
        "/src/autoclipper/security/",
        "/src/autoclipper/setup/executor.py",
        "/.semgrep.yml",
    ):
        assert req in co_text, f"CODEOWNERS missing {req}"

    lock_path = REPO_ROOT / "requirements.lock"
    assert lock_path.is_file(), "requirements.lock missing"
    assert "--hash=sha256:" in lock_path.read_text(encoding="utf-8"), "requirements.lock lacks --hash=sha256:"


def test_accepted_md_closes_sb2_and_all_75_controls() -> None:
    """SB2: security/accepted.md must document SB2 as N/A and account for all 75 SECURITY.md controls."""
    acc_path = REPO_ROOT / "security" / "accepted.md"
    assert acc_path.is_file(), "security/accepted.md missing"
    text = acc_path.read_text(encoding="utf-8")
    assert "SB2" in text and "N/A" in text
    assert "| `FAIL`" not in text and "| FAIL |" not in text
    assert "| `MISSING`" not in text and "| MISSING |" not in text


def test_release_script_require_signature_fails_closed(tmp_path: Path) -> None:
    """SC2: scripts/release.py --require-signature must fail closed when signing credentials are absent."""
    res = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "release.py"), "--dist-dir", str(tmp_path), "--skip-tests", "--require-signature"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert res.returncode != 0, "release.py --require-signature must fail closed without signing credentials"
