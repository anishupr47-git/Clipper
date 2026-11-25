"""REST API router for non-destructive multi-segment timeline editing.
"""
from __future__ import annotations

import json
import re
import threading
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict

from autoclipper.safety import TokenBucket as RateLimiter
from autoclipper.trim.autotrim import apply_auto_trim_suggestions, detect_auto_trim_suggestions
from autoclipper.trim.editor import (
    create_session,
    delete_segment,
    redo,
    set_in_point,
    set_out_point,
    split_segment,
    undo,
)
from autoclipper.trim.models import AutoTrimSuggestion, TrimEditSession

trim_router = APIRouter(prefix="/api/trim", tags=["trim"])

# In-memory session store: key = "{video_id}:{clip_idx}"
_SESSIONS: Dict[str, TrimEditSession] = {}
# Stored auto-trim suggestions per session
_SUGGESTIONS: Dict[str, List[AutoTrimSuggestion]] = {}


class SessionRateLimiter:
    """Enforces rate limits strictly per x-session-token rather than per IP (127.0.0.1)."""

    def __init__(self, rate_per_s: float = 10.0, capacity: int = 30) -> None:
        self.rate_per_s = rate_per_s
        self.capacity = capacity
        self._limiters: dict[str, RateLimiter] = {}
        self._lock = threading.Lock()

    def check(self, token: str) -> bool:
        t = token.strip() if token else "local_default_session"
        with self._lock:
            if t not in self._limiters:
                self._limiters[t] = RateLimiter(
                    rate_per_s=self.rate_per_s,
                    capacity=self.capacity,
                )
            return self._limiters[t].try_acquire()


trim_limiter = SessionRateLimiter(rate_per_s=10.0, capacity=30)


def _session_to_dict(session: TrimEditSession) -> dict[str, Any]:
    return {
        "video_id": session.video_id,
        "clip_idx": session.clip_idx,
        "source_duration_s": session.source_duration_s,
        "total_duration_s": round(session.total_duration_s, 3),
        "is_over_limit": session.is_over_limit(60.0),
        "is_modified": session.is_modified,
        "can_undo": len(session.history_undo) > 0,
        "can_redo": len(session.history_redo) > 0,
        "segments": [
            {
                "segment_id": s.segment_id,
                "source_start_s": round(s.source_start_s, 3),
                "source_end_s": round(s.source_end_s, 3),
                "duration_s": round(s.duration_s, 3),
                "order_idx": s.order_idx,
            }
            for s in session.segments
        ],
    }


def _suggestion_to_dict(s: AutoTrimSuggestion) -> dict[str, Any]:
    return {
        "suggestion_id": s.suggestion_id,
        "start_s": round(s.start_s, 3),
        "end_s": round(s.end_s, 3),
        "duration_s": round(s.duration_s, 3),
        "reason": s.reason,
        "confidence": s.confidence,
    }


class InitSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    video_id: str
    clip_idx: int = 0
    source_duration_s: float = 120.0
    start_s: float = 0.0
    end_s: Optional[float] = None


class SplitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    video_id: str
    clip_idx: int = 0
    split_time_s: float


class DeleteSegmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    video_id: str
    clip_idx: int = 0
    segment_id: str


class BoundaryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    video_id: str
    clip_idx: int = 0
    time_s: float


class AutoTrimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    video_id: str
    clip_idx: int = 0
    min_pause_s: float = 0.7


class ApplyAutoTrimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    video_id: str
    clip_idx: int = 0
    suggestion_ids: Optional[List[str]] = None


class DeleteWordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    video_id: str
    clip_idx: int = 0
    word_start_s: float
    word_end_s: float


def _check_rate_limit(x_session_token: Optional[str]) -> None:
    token = x_session_token or "anonymous_local"
    if not trim_limiter.check(token):
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded for timeline editing operations.",
        )


@trim_router.post("/session")
async def get_or_init_session(
    req: InitSessionRequest,
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    _check_rate_limit(x_session_token)
    key = f"{req.video_id}:{req.clip_idx}"
    if key not in _SESSIONS:
        session = create_session(
            video_id=req.video_id,
            clip_idx=req.clip_idx,
            source_duration_s=req.source_duration_s,
            start_s=req.start_s,
            end_s=req.end_s,
        )
        _SESSIONS[key] = session
    return {"ok": True, "session": _session_to_dict(_SESSIONS[key])}


@trim_router.post("/split")
async def split_timeline(
    req: SplitRequest,
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    _check_rate_limit(x_session_token)
    key = f"{req.video_id}:{req.clip_idx}"
    if key not in _SESSIONS:
        raise HTTPException(status_code=404, detail=f"No active session for {key}")

    session = _SESSIONS[key]
    session = split_segment(session, req.split_time_s)
    _SESSIONS[key] = session
    return {"ok": True, "session": _session_to_dict(session)}


@trim_router.post("/delete")
async def delete_timeline_segment(
    req: DeleteSegmentRequest,
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    _check_rate_limit(x_session_token)
    key = f"{req.video_id}:{req.clip_idx}"
    if key not in _SESSIONS:
        raise HTTPException(status_code=404, detail=f"No active session for {key}")

    session = _SESSIONS[key]
    session = delete_segment(session, req.segment_id)
    _SESSIONS[key] = session
    return {"ok": True, "session": _session_to_dict(session)}


@trim_router.post("/in_point")
async def set_timeline_in_point(
    req: BoundaryRequest,
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    _check_rate_limit(x_session_token)
    key = f"{req.video_id}:{req.clip_idx}"
    if key not in _SESSIONS:
        raise HTTPException(status_code=404, detail=f"No active session for {key}")

    session = _SESSIONS[key]
    session = set_in_point(session, req.time_s)
    _SESSIONS[key] = session
    return {"ok": True, "session": _session_to_dict(session)}


@trim_router.post("/out_point")
async def set_timeline_out_point(
    req: BoundaryRequest,
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    _check_rate_limit(x_session_token)
    key = f"{req.video_id}:{req.clip_idx}"
    if key not in _SESSIONS:
        raise HTTPException(status_code=404, detail=f"No active session for {key}")

    session = _SESSIONS[key]
    session = set_out_point(session, req.time_s)
    _SESSIONS[key] = session
    return {"ok": True, "session": _session_to_dict(session)}


@trim_router.post("/undo")
async def undo_timeline(
    req: InitSessionRequest,
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    _check_rate_limit(x_session_token)
    key = f"{req.video_id}:{req.clip_idx}"
    if key not in _SESSIONS:
        raise HTTPException(status_code=404, detail=f"No active session for {key}")

    session = undo(_SESSIONS[key])
    _SESSIONS[key] = session
    return {"ok": True, "session": _session_to_dict(session)}


@trim_router.post("/redo")
async def redo_timeline(
    req: InitSessionRequest,
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    _check_rate_limit(x_session_token)
    key = f"{req.video_id}:{req.clip_idx}"
    if key not in _SESSIONS:
        raise HTTPException(status_code=404, detail=f"No active session for {key}")

    session = redo(_SESSIONS[key])
    _SESSIONS[key] = session
    return {"ok": True, "session": _session_to_dict(session)}


@trim_router.post("/autotrim")
async def get_autotrim_suggestions(
    req: AutoTrimRequest,
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    _check_rate_limit(x_session_token)
    key = f"{req.video_id}:{req.clip_idx}"
    session = _SESSIONS.get(key)
    if not session or not session.segments:
        return {"ok": True, "suggestions": []}

    clip_start = session.segments[0].source_start_s
    clip_end = session.segments[-1].source_end_s

    # Validate video_id strictly before resolving transcript path inside work_dir
    from autoclipper.config import load_config
    from autoclipper.security.paths import PathSecurityError, safe_join

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", req.video_id):
        raise HTTPException(status_code=400, detail="Invalid video_id")

    cfg = load_config()
    try:
        words_file = safe_join(cfg.resolved_work_dir, req.video_id, "transcribe.json")
    except PathSecurityError:
        raise HTTPException(status_code=400, detail="Invalid video_id path")
    words: list[dict] = []
    if words_file.exists():
        try:
            words = json.loads(words_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    suggestions = detect_auto_trim_suggestions(
        words=words,
        clip_start_s=clip_start,
        clip_end_s=clip_end,
        min_pause_s=req.min_pause_s,
    )
    _SUGGESTIONS[key] = suggestions
    return {
        "ok": True,
        "count": len(suggestions),
        "suggestions": [_suggestion_to_dict(s) for s in suggestions],
    }


@trim_router.post("/autotrim/apply")
async def apply_autotrim(
    req: ApplyAutoTrimRequest,
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    _check_rate_limit(x_session_token)
    key = f"{req.video_id}:{req.clip_idx}"
    session = _SESSIONS.get(key)
    if not session:
        raise HTTPException(status_code=404, detail=f"No active session for {key}")

    available = _SUGGESTIONS.get(key, [])
    if req.suggestion_ids:
        to_apply = [s for s in available if s.suggestion_id in req.suggestion_ids]
    else:
        to_apply = available

    session = apply_auto_trim_suggestions(session, to_apply)
    _SESSIONS[key] = session
    _SUGGESTIONS[key] = []
    return {"ok": True, "session": _session_to_dict(session)}


@trim_router.post("/delete_word")
async def delete_word_interval(
    req: DeleteWordRequest,
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    """Transcript word-click delete: splits at word boundaries and ripple deletes."""
    _check_rate_limit(x_session_token)
    key = f"{req.video_id}:{req.clip_idx}"
    session = _SESSIONS.get(key)
    if not session:
        raise HTTPException(status_code=404, detail=f"No active session for {key}")

    sugg = AutoTrimSuggestion(
        suggestion_id=uuid4().hex[:8],
        start_s=req.word_start_s,
        end_s=req.word_end_s,
        reason="dead_air",
        confidence=1.0,
    )
    session = apply_auto_trim_suggestions(session, [sugg])
    _SESSIONS[key] = session
    return {"ok": True, "session": _session_to_dict(session)}
