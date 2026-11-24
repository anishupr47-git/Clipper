"""AutoClipper Guided Setup Executor.

Executes the SetupActionPlan with user consent, safe subprocess isolation,
allowlisted HTTPS downloads with SHA-256 verification and atomic renaming,
dry-run preview, and offline mode.
Governed by V3_PLAN.md §4.0 Step 5 and Phase 1A Task 1.5.
"""

from __future__ import annotations

import hashlib
import logging
import shlex
import shutil
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from autoclipper.safety import run as safe_run
from autoclipper.setup.plan import ActionItem, ActionStatus, SetupActionPlan

logger = logging.getLogger(__name__)

ALLOWLISTED_DOWNLOAD_DOMAINS = frozenset({
    "raw.githubusercontent.com",
    "github.com",
    "ollama.com",
    "www.gyan.dev",
})


@dataclass
class ExecutionResult:
    item_id: str
    success: bool
    skipped: bool
    message: str
    details: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "success": self.success,
            "skipped": self.skipped,
            "message": self.message,
            "details": self.details,
        }


class SetupExecutor:
    """Executes setup action plan with strict safety, consent, and auditability."""

    def __init__(
        self,
        *,
        dry_run: bool = False,
        auto_yes: bool = False,
        offline: bool = False,
        state_path: Path | str = "setup_state.json",
        on_event: Callable[[dict[str, Any]], None] | None = None,
        confirm_fn: Callable[[str], bool] | None = None,
    ) -> None:
        self.dry_run = dry_run
        self.auto_yes = auto_yes
        self.offline = offline
        self.state_path = Path(state_path)
        self.on_event = on_event
        self.confirm_fn = confirm_fn or self._default_confirm

    def _load_state(self) -> dict[str, Any]:
        if not self.dry_run and self.state_path.is_file():
            try:
                import json
                return json.loads(self.state_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"completed": []}

    def _save_state(self, state: dict[str, Any]) -> None:
        if self.dry_run:
            return
        try:
            import json
            import time
            state["last_updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning("Could not persist setup_state.json: %s", e)

    def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        if self.on_event:
            try:
                self.on_event({"type": event_type, **data})
            except Exception as e:
                logger.debug("Error in setup event callback: %s", e)

    def _default_confirm(self, prompt: str) -> bool:
        if self.auto_yes:
            return True
        try:
            resp = input(f"{prompt} [y/N]: ").strip().lower()
            return resp in ("y", "yes")
        except (EOFError, KeyboardInterrupt):
            return False

    def validate_download_url(self, url: str) -> None:
        """Verify URL uses HTTPS and belongs to an allowlisted domain."""
        parsed = urlparse(url)
        if parsed.scheme.lower() != "https":
            raise ValueError(f"Insecure download scheme '{parsed.scheme}'. Only HTTPS is permitted.")
        host = (parsed.hostname or "").lower()
        if host not in ALLOWLISTED_DOWNLOAD_DOMAINS:
            raise ValueError(f"Domain '{host}' is not in allowlisted download hosts: {sorted(ALLOWLISTED_DOWNLOAD_DOMAINS)}")

    def download_file(
        self,
        url: str,
        dest_path: Path | str,
        expected_sha256: str = "",
        chunk_size: int = 65536,
    ) -> bool:
        """Stream HTTPS download to .part file, verify SHA-256, and atomically rename."""
        self.validate_download_url(url)
        dest = Path(dest_path).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        part_path = dest.with_suffix(dest.suffix + ".part")

        req = urllib.request.Request(
            url,
            headers={"User-Agent": "AutoClipper-Setup/1.0"},
        )

        hasher = hashlib.sha256()
        bytes_read = 0

        try:
            with urllib.request.urlopen(req, timeout=30) as resp, open(part_path, "wb") as f:
                total_len = int(resp.headers.get("Content-Length", 0))
                while True:
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    f.write(chunk)
                    hasher.update(chunk)
                    bytes_read += len(chunk)
                    if total_len > 0:
                        pct = round((bytes_read / total_len) * 100, 1)
                        self._emit("download_progress", {
                            "dest": str(dest),
                            "bytes": bytes_read,
                            "total": total_len,
                            "percent": pct,
                        })

            computed_sha = hasher.hexdigest().lower()
            if expected_sha256 and computed_sha != expected_sha256.lower():
                part_path.unlink(missing_ok=True)
                raise ValueError(
                    f"SHA-256 checksum mismatch for {dest.name}: "
                    f"expected {expected_sha256}, got {computed_sha}"
                )

            # Atomic replace
            if dest.is_file():
                dest.unlink()
            part_path.rename(dest)
            return True

        except Exception as e:
            part_path.unlink(missing_ok=True)
            logger.error("Download failed for %s: %s", url, e)
            raise

    def execute_item(self, item: ActionItem) -> ExecutionResult:
        """Execute a single setup checklist item."""
        self._emit("item_start", {"item_id": item.id, "title": item.title})

        if item.status == ActionStatus.ALREADY_OK:
            res = ExecutionResult(
                item_id=item.id,
                success=True,
                skipped=True,
                message=f"Already satisfied: {item.title}",
            )
            self._emit("item_complete", res.to_dict())
            return res

        if item.status == ActionStatus.MANUAL_ONLY:
            res = ExecutionResult(
                item_id=item.id,
                success=False,
                skipped=True,
                message=f"Manual step required: {item.title}. Command/Link: {item.exact_command or item.source_url}",
            )
            self._emit("item_complete", res.to_dict())
            return res

        # Offline Mode handling
        if self.offline:
            if item.source_url or "pull" in item.exact_command:
                res = ExecutionResult(
                    item_id=item.id,
                    success=False,
                    skipped=True,
                    message=f"[OFFLINE] Skipped network operation. Please place pre-downloaded file at: {item.destination_path or 'Ollama models'}",
                )
                self._emit("item_complete", res.to_dict())
                return res

        # Dry Run handling
        if self.dry_run:
            cmd_preview = item.exact_command or f"download({item.source_url} -> {item.destination_path})"
            res = ExecutionResult(
                item_id=item.id,
                success=True,
                skipped=True,
                message=f"[DRY-RUN] Would execute: {cmd_preview}",
            )
            self._emit("item_complete", res.to_dict())
            return res

        # User Consent Check
        prompt = f"Execute setup action '{item.title}'?"
        if not self.confirm_fn(prompt):
            res = ExecutionResult(
                item_id=item.id,
                success=False,
                skipped=True,
                message=f"Skipped by user: {item.title}",
            )
            self._emit("item_complete", res.to_dict())
            return res

        # 1. Download action
        if item.source_url and item.destination_path:
            try:
                self.download_file(
                    url=item.source_url,
                    dest_path=item.destination_path,
                    expected_sha256=item.expected_sha256,
                )
                res = ExecutionResult(
                    item_id=item.id,
                    success=True,
                    skipped=False,
                    message=f"Successfully downloaded {item.destination_path}",
                )
                self._emit("item_complete", res.to_dict())
                return res
            except Exception as e:
                res = ExecutionResult(
                    item_id=item.id,
                    success=False,
                    skipped=False,
                    message=f"Failed to download {item.title}: {e}",
                    details=str(e),
                )
                self._emit("item_complete", res.to_dict())
                return res

        # 2. Subprocess command execution
        if item.exact_command:
            try:
                cmd_args = shlex.split(item.exact_command, posix=(sys.platform != "win32"))
                if cmd_args:
                    if cmd_args[0] == "autoclipper":
                        cmd_args = [sys.executable, "-m", "autoclipper"] + cmd_args[1:]
                    elif cmd_args[0] in ("python", "python3"):
                        cmd_args = [sys.executable] + cmd_args[1:]
                    elif not shutil.which(cmd_args[0]):
                        venv_bin = Path(sys.executable).parent
                        cand = venv_bin / cmd_args[0]
                        cand_exe = venv_bin / f"{cmd_args[0]}.exe"
                        if cand.is_file():
                            cmd_args[0] = str(cand)
                        elif cand_exe.is_file():
                            cmd_args[0] = str(cand_exe)

                proc = safe_run(cmd_args, timeout=1800)
                if proc.returncode == 0:
                    res = ExecutionResult(
                        item_id=item.id,
                        success=True,
                        skipped=False,
                        message=f"Executed successfully: {item.exact_command}",
                        details=proc.stdout[:500] if proc.stdout else "",
                    )
                else:
                    res = ExecutionResult(
                        item_id=item.id,
                        success=False,
                        skipped=False,
                        message=f"Command exited with code {proc.returncode}",
                        details=proc.stderr[:500] if proc.stderr else proc.stdout[:500],
                    )
                self._emit("item_complete", res.to_dict())
                return res
            except Exception as e:
                res = ExecutionResult(
                    item_id=item.id,
                    success=False,
                    skipped=False,
                    message=f"Execution failed for {item.title}: {e}",
                    details=str(e),
                )
                self._emit("item_complete", res.to_dict())
                return res

        res = ExecutionResult(
            item_id=item.id,
            success=True,
            skipped=True,
            message=f"No automated action needed for {item.title}",
        )
        self._emit("item_complete", res.to_dict())
        return res

    def execute_plan(self, plan: SetupActionPlan) -> list[ExecutionResult]:
        """Execute all pending items in the setup plan in order with idempotent resume."""
        state = self._load_state()
        completed_set = set(state.get("completed", []))

        results: list[ExecutionResult] = []
        for item in plan.items:
            # Check if previously completed in setup_state.json
            if item.id in completed_set and (not item.destination_path or Path(item.destination_path).is_file()):
                res = ExecutionResult(
                    item_id=item.id,
                    success=True,
                    skipped=True,
                    message=f"Already completed (from setup_state.json): {item.title}",
                )
                self._emit("item_complete", res.to_dict())
            else:
                res = self.execute_item(item)
                if res.success and not res.skipped:
                    completed_set.add(item.id)

            results.append(res)
            # If a blocking item failed, halt execution
            if item.blocking and not res.success and not res.skipped:
                logger.warning("Haulting setup: blocking item '%s' failed", item.title)
                break

        state["completed"] = sorted(completed_set)
        self._save_state(state)
        return results
