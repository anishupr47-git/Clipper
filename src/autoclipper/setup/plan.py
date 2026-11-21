"""AutoClipper Guided Setup Action Plan Generator.

Generates an ordered, dependency-aware checklist of setup actions derived from
ReviewReport and RecommendedConfiguration. Highlights 'Do this first'.
Governed by V3_PLAN.md §4.0 Step 4 and Phase 1A Task 1.4.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from autoclipper.hardware.profiler import SystemProfile
from autoclipper.hardware.recommend import RecommendedConfiguration, recommend
from autoclipper.hardware.review import ReviewReport, VerdictStatus, review

# Allowlisted source URLs for automated downloads
YUNET_MODEL_URL = "https://raw.githubusercontent.com/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
MONTSERRAT_FONT_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/montserrat/Montserrat-ExtraBold.ttf"
OLLAMA_DOWNLOAD_URL = "https://ollama.com/download"
FFMPEG_GYAN_URL = "https://www.gyan.dev/ffmpeg/builds/"


class ActionStatus(str, Enum):
    ALREADY_OK = "already_ok"
    PENDING = "pending"
    MANUAL_ONLY = "manual_only"

    @property
    def symbol(self) -> str:
        if self == ActionStatus.ALREADY_OK:
            return "✅"
        if self == ActionStatus.PENDING:
            return "⏳"
        return "⚙️"


@dataclass
class ActionItem:
    id: str
    title: str
    why: str
    status: ActionStatus
    blocking: bool
    est_download_size_mb: float
    source_url: str = ""
    exact_command: str = ""
    fallback: str = ""
    destination_path: str = ""
    expected_sha256: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "why": self.why,
            "status": self.status.value,
            "blocking": self.blocking,
            "est_download_size_mb": self.est_download_size_mb,
            "source_url": self.source_url,
            "exact_command": self.exact_command,
            "fallback": self.fallback,
            "destination_path": self.destination_path,
            "expected_sha256": self.expected_sha256,
        }


@dataclass
class SetupActionPlan:
    items: list[ActionItem] = field(default_factory=list)
    recommended_mode: str = "balanced"
    do_this_first: ActionItem | None = None

    @property
    def pending_count(self) -> int:
        return sum(1 for item in self.items if item.status == ActionStatus.PENDING)

    @property
    def manual_count(self) -> int:
        return sum(1 for item in self.items if item.status == ActionStatus.MANUAL_ONLY)

    @property
    def blocking_count(self) -> int:
        return sum(1 for item in self.items if item.blocking and item.status != ActionStatus.ALREADY_OK)

    @property
    def total_download_mb(self) -> float:
        return sum(item.est_download_size_mb for item in self.items if item.status == ActionStatus.PENDING)

    def to_dict(self) -> dict[str, Any]:
        return {
            "recommended_mode": self.recommended_mode,
            "pending_count": self.pending_count,
            "manual_count": self.manual_count,
            "blocking_count": self.blocking_count,
            "total_download_mb": round(self.total_download_mb, 1),
            "do_this_first": self.do_this_first.to_dict() if self.do_this_first else None,
            "items": [item.to_dict() for item in self.items],
        }

    def format_console(self) -> str:
        lines = [
            "------------------------------------------------",
            "AutoClipper Setup Action Plan                   ",
            "------------------------------------------------",
        ]

        if self.do_this_first:
            lines.append(">>> DO THIS FIRST:")
            lines.append(f"    {self.do_this_first.title}")
            lines.append(f"    Why:     {self.do_this_first.why}")
            if self.do_this_first.exact_command:
                lines.append(f"    Command: {self.do_this_first.exact_command}")
            elif self.do_this_first.source_url:
                lines.append(f"    Link:    {self.do_this_first.source_url}")
            lines.append("------------------------------------------------")

        lines.append("All Setup Actions:")
        for idx, item in enumerate(self.items, start=1):
            block_flag = " [BLOCKING]" if item.blocking and item.status != ActionStatus.ALREADY_OK else ""
            lines.append(f"  {idx}. {item.status.symbol} {item.title}{block_flag}")
            lines.append(f"     Why:     {item.why}")
            if item.exact_command and item.status != ActionStatus.ALREADY_OK:
                lines.append(f"     Command: {item.exact_command}")
            if item.source_url and item.status != ActionStatus.ALREADY_OK:
                lines.append(f"     URL:     {item.source_url}")
            if item.est_download_size_mb > 0 and item.status == ActionStatus.PENDING:
                lines.append(f"     Size:    ~{item.est_download_size_mb:.1f} MB")

        lines.append("------------------------------------------------")
        lines.append(
            f"Summary: {self.pending_count} pending automated, {self.manual_count} manual, "
            f"~{self.total_download_mb:.1f} MB total download"
        )
        lines.append("------------------------------------------------")
        return "\n".join(lines)


def generate_plan(
    target: SystemProfile | dict[str, Any],
    report: ReviewReport | None = None,
    recommendation: RecommendedConfiguration | None = None,
    selected_mode: str = "balanced",
) -> SetupActionPlan:
    """Generate ordered setup checklist with highlighted 'Do this first' action."""
    profile_data = target.to_dict() if isinstance(target, SystemProfile) else target
    if report is None:
        report = review(profile_data)
    if recommendation is None:
        recommendation = recommend(profile_data, report=report)

    items: list[ActionItem] = []
    os_name = profile_data.get("os", {}).get("system", "")

    # 1. Windows Long Paths check
    disk_info = profile_data.get("disk", {})
    if os_name == "Windows" and not disk_info.get("long_paths_enabled", True):
        items.append(
            ActionItem(
                id="sys_long_paths",
                title="Enable Win32 Long Path support in Windows",
                why="Prevents deep cache and temporary video render directory path overflows",
                status=ActionStatus.MANUAL_ONLY,
                blocking=False,
                est_download_size_mb=0.0,
                exact_command="reg add HKLM\\SYSTEM\\CurrentControlSet\\Control\\FileSystem /v LongPathsEnabled /t REG_DWORD /d 1 /f",
                fallback="Open Group Policy Editor -> Computer Configuration -> Administrative Templates -> System -> Filesystem -> Enable Win32 long paths",
            )
        )

    # 2. Python Environment Check
    py_verdict = report.verdicts.get("python")
    if py_verdict and py_verdict.status == VerdictStatus.BLOCKING:
        items.append(
            ActionItem(
                id="install_python",
                title="Install Python 3.11 or 3.12",
                why="Required runtime environment for AutoClipper",
                status=ActionStatus.MANUAL_ONLY,
                blocking=True,
                est_download_size_mb=0.0,
                source_url="https://www.python.org/downloads/",
                fallback="Install Python 3.11/3.12 through Windows Store or brew/apt package manager",
            )
        )

    # 3. FFmpeg Check
    ff_verdict = report.verdicts.get("ffmpeg")
    if ff_verdict and ff_verdict.status == VerdictStatus.BLOCKING:
        cmd = "winget install Gyan.FFmpeg" if os_name == "Windows" else "sudo apt install ffmpeg"
        items.append(
            ActionItem(
                id="install_ffmpeg",
                title="Install FFmpeg with libass support",
                why="Required to decode audio, cut video segments, and render burned-in subtitle typography",
                status=ActionStatus.MANUAL_ONLY,
                blocking=True,
                est_download_size_mb=80.0,
                source_url=FFMPEG_GYAN_URL,
                exact_command=cmd,
                fallback="Download FFmpeg 7+ full release zip and add the bin folder to system PATH",
            )
        )

    # 4. Ollama Installation & Service Check
    ol_info = profile_data.get("ollama", {})
    ol_installed = ol_info.get("installed", False)
    ol_running = ol_info.get("running", False)

    if not ol_installed:
        cmd = "winget install Ollama.Ollama" if os_name == "Windows" else "curl -fsSL https://ollama.com/install.sh | sh"
        items.append(
            ActionItem(
                id="install_ollama",
                title="Install Ollama local model server",
                why="Required to run open-weight AI models locally on your GPU/CPU with zero cloud fees",
                status=ActionStatus.PENDING if os_name != "Windows" else ActionStatus.MANUAL_ONLY,
                blocking=True,
                est_download_size_mb=450.0,
                source_url=OLLAMA_DOWNLOAD_URL,
                exact_command=cmd,
                fallback="Download installer directly from https://ollama.com/download",
            )
        )
    elif not ol_running:
        items.append(
            ActionItem(
                id="start_ollama",
                title="Start Ollama local service",
                why="Ollama daemon must be running to process transcript reasoning and title generation",
                status=ActionStatus.PENDING,
                blocking=True,
                est_download_size_mb=0.0,
                exact_command="ollama serve",
                fallback="Launch the Ollama desktop application from your applications menu",
            )
        )

    # 5. LLM Model Pull
    active_profile = getattr(recommendation, selected_mode, recommendation.balanced)
    target_llm = active_profile.ollama_model
    installed_models = [m.get("name") for m in ol_info.get("installed_models", [])]
    # Check if target model tag is present (handling prefix matching like qwen2.5:7b-instruct-q4_K_M)
    is_model_installed = any(target_llm in m or m in target_llm for m in installed_models if m)

    items.append(
        ActionItem(
            id="pull_llm",
            title=f"Pull LLM model '{target_llm}' via Ollama",
            why=f"Required for candidate detection and viral hook generation in {selected_mode.capitalize()} mode",
            status=ActionStatus.ALREADY_OK if is_model_installed else ActionStatus.PENDING,
            blocking=True,
            est_download_size_mb=active_profile.download_size_gb * 1024,
            exact_command=f"ollama pull {target_llm}",
            fallback=f"Run command manually in terminal: ollama pull {target_llm}",
        )
    )

    # 6. OpenCV YuNet Face Detection Model
    assets_info = profile_data.get("assets", {})
    has_face_model = assets_info.get("has_face_model", False) or Path("assets/models/face_detection_yunet_2023mar.onnx").is_file()
    items.append(
        ActionItem(
            id="download_face_model",
            title="Download OpenCV YuNet Face Detection Model",
            why="Required for vertical 9:16 dynamic speaker auto-framing and face crop tracking",
            status=ActionStatus.ALREADY_OK if has_face_model else ActionStatus.PENDING,
            blocking=False,
            est_download_size_mb=0.3,
            source_url=YUNET_MODEL_URL,
            destination_path="assets/models/face_detection_yunet_2023mar.onnx",
            fallback="Save face_detection_yunet_2023mar.onnx from OpenCV Zoo to assets/models/",
        )
    )

    # 7. Subtitle Typography Font (Montserrat-ExtraBold)
    has_font = assets_info.get("has_font", False) or Path("assets/fonts/Montserrat-ExtraBold.ttf").is_file()
    items.append(
        ActionItem(
            id="download_font",
            title="Download Montserrat-ExtraBold Subtitle Font",
            why="Required for crisp animated karaoke subtitle overlay rendering via libass",
            status=ActionStatus.ALREADY_OK if has_font else ActionStatus.PENDING,
            blocking=False,
            est_download_size_mb=0.3,
            source_url=MONTSERRAT_FONT_URL,
            destination_path="assets/fonts/Montserrat-ExtraBold.ttf",
            fallback="Place Montserrat-ExtraBold.ttf into assets/fonts/ directory",
        )
    )

    # 8. Smoke Verification
    items.append(
        ActionItem(
            id="smoke_tests",
            title="Run System Calibration & Smoke Verification",
            why="Validates FFmpeg libass encoding, Whisper ASR, LLM JSON extraction, and face tracking end-to-end",
            status=ActionStatus.PENDING,
            blocking=False,
            est_download_size_mb=0.0,
            exact_command="autoclipper setup --verify",
            fallback="Run: python -m autoclipper setup --verify",
        )
    )

    # Determine "Do this first"
    do_first: ActionItem | None = None
    # 1. Any blocking non-already-ok item
    blocking_candidates = [i for i in items if i.blocking and i.status != ActionStatus.ALREADY_OK]
    if blocking_candidates:
        do_first = blocking_candidates[0]
    else:
        # 2. Any pending item
        pending_candidates = [i for i in items if i.status == ActionStatus.PENDING]
        if pending_candidates:
            do_first = pending_candidates[0]

    return SetupActionPlan(
        items=items,
        recommended_mode=selected_mode,
        do_this_first=do_first,
    )
