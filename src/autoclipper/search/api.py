"""REST API endpoints for Ask Your Stream ("Natural-Language Speech Retrieval").

Governed by FINAL_PLAN.md Section 2, Section 4, and User Security Requirements:
- Per-session-token rate limiting (never per-IP 127.0.0.1)
- Query expansion, dense + BM25 retrieval, audio boost, and optional rerank
- Coverage track status endpoint
- Clean JSON responses.
"""

from __future__ import annotations

import json
import logging
import threading

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse

from autoclipper.config import load_config
from autoclipper.safety import TokenBucket as RateLimiter
from autoclipper.search.core import Sent
from autoclipper.search.embed import OllamaEmbedder
from autoclipper.search.engine import SearchEngine, SearchRequest
from autoclipper.search.index import (
    build_search_index,
    load_search_index,
    validate_index,
)
from autoclipper.security.paths import resolve_video_dir, safe_join

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ask", tags=["ask"])


# --------------------------------------------------------------------------- #
# Per-Session-Token Rate Limiting (Security Invariant: Fix #7)
# --------------------------------------------------------------------------- #
class SessionRateLimiter:
    """Enforces rate limits strictly per x-session-token rather than per IP (127.0.0.1)."""

    def __init__(self, rate_per_s: float = 5.0, capacity: int = 15) -> None:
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


session_limiter = SessionRateLimiter(rate_per_s=5.0, capacity=15)


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@router.get("")
@router.post("")
async def api_ask_stream(
    request: Request,
    video_id: str = Query(..., description="Video ID to search within"),
    q: str = Query(..., description="Natural language search query"),
    mode: str = Query("find", description="'find' (top-K) or 'all' (cutoff)"),
    top: int = Query(5, description="Number of moments to retrieve"),
    audio_intent: str = Query("none", description="Audio intent: none|loud|laugh|quiet"),
    rerank: bool = Query(False, description="Apply listwise LLM judge"),
    x_session_token: str | None = Header(None, alias="x-session-token"),
) -> JSONResponse:
    """Search video transcript with hybrid semantic + keyword retrieval."""
    # 1. Enforce Per-Session-Token Rate Limit
    token = x_session_token or request.query_params.get("session_token") or "session_default"
    if not session_limiter.check(token):
        return JSONResponse(
            status_code=429,
            content={
                "ok": False,
                "error": "Rate limit exceeded for this session. Please slow down queries.",
            },
        )

    query_str = q.strip()
    if not query_str:
        return JSONResponse({"ok": True, "video_id": video_id, "hits": [], "coverage": []})

    cfg = load_config()
    work_base = cfg.resolved_work_dir
    vid_dir = resolve_video_dir(work_base, video_id)
    index_dir = safe_join(vid_dir, "search_index")

    embedder = OllamaEmbedder(profile="nomic-embed-text")

    # 2. Check or Build Index
    if not index_dir.exists() or not validate_index(index_dir, embedder.model_name, embedder.dim):
        s_file = vid_dir / "sentences.json"
        if not s_file.is_file():
            return JSONResponse(
                status_code=404,
                content={
                    "ok": False,
                    "error": f"No transcript or search index found for video '{video_id}'",
                },
            )

        try:
            raw_sents = json.loads(s_file.read_text(encoding="utf-8"))
            sents = [
                Sent(
                    start_s=float(s.get("s", 0.0)),
                    end_s=float(s.get("e", 0.0)),
                    text=str(s.get("text", "")),
                )
                for s in raw_sents
            ]
            build_search_index(index_dir, sents, embedder)
        except Exception as e:
            logger.error("Failed to build search index for %s: %s", video_id, e)
            return JSONResponse(
                status_code=500,
                content={"ok": False, "error": "Failed to build search index"},
            )

    try:
        search_idx = load_search_index(index_dir)
        engine = SearchEngine(search_idx, embedder)

        from typing import Literal, cast

        mode_val = cast(Literal["find", "all"], "all" if mode.lower() == "all" else "find")
        intent_val = cast(
            Literal["none", "loud", "laugh", "quiet"],
            audio_intent if audio_intent in ("none", "loud", "laugh", "quiet") else "none",
        )

        req = SearchRequest(
            query=query_str,
            mode=mode_val,
            top_k=max(1, min(50, top)),
            rerank=rerank,
            audio_intent=intent_val,
        )

        resp = engine.search(req)

        return JSONResponse({
            "ok": True,
            "video_id": video_id,
            "query": query_str,
            "mode": mode_val,
            "hits": [h.to_dict() for h in resp.hits],
            "coverage": resp.coverage,
            "partial": resp.partial,
            "timings_ms": resp.timings_ms,
        })
    except Exception as e:
        logger.error("Search execution failed for %s: %s", video_id, e)
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "Search execution failed"},
        )


@router.get("/coverage")
async def api_ask_coverage(
    video_id: str = Query(..., description="Video ID to inspect coverage for")
) -> JSONResponse:
    """Return coverage intervals and index status for a video."""
    cfg = load_config()
    vid_dir = resolve_video_dir(cfg.resolved_work_dir, video_id)
    index_dir = safe_join(vid_dir, "search_index")
    meta_path = index_dir / "meta.json"

    if not meta_path.is_file():
        return JSONResponse({
            "ok": False,
            "video_id": video_id,
            "indexed": False,
            "coverage": [],
            "num_passages": 0,
        })

    try:
        meta_data = json.loads(meta_path.read_text(encoding="utf-8"))
        return JSONResponse({
            "ok": True,
            "video_id": video_id,
            "indexed": True,
            "coverage": meta_data.get("coverage", []),
            "num_passages": meta_data.get("num_passages", 0),
            "embed_model": meta_data.get("embed_model", ""),
            "created_at": meta_data.get("created_at", ""),
        })
    except Exception as e:
        logger.error("Failed to read search coverage for %s: %s", video_id, e)
        return JSONResponse(status_code=500, content={"ok": False, "error": "Failed to read search coverage"})
